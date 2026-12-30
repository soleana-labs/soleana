"""Single-candidate verifier. The sandbox supplies no ledger, producer or previous process."""

import json
from resource import RUSAGE_CHILDREN, RUSAGE_SELF, getrusage
import subprocess
import sys
from time import perf_counter_ns

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from wire import (
    ABSENT, ANCHOR, DEPTH, EMPTY, ENTRY, HEADER, LIMIT, MESSAGE, RECEIPT, ZERO,
    Cell, Message, Tip, block_id, keys, leaf, parent, signable,
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Cursor:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, count):
        end = self.pos + count
        require(end <= len(self.data), "truncated")
        part = self.data[self.pos:end]
        self.pos = end
        return part

    def byte(self):
        return self.take(1)[0]

    def view(self):
        count = self.byte()
        require(count <= 7, "view size")
        entries = {}
        previous = -1
        for _ in range(count):
            key, *fields = ENTRY.unpack(self.take(ENTRY.size))
            cell = Cell(*fields)
            require(key > previous, "key order")
            require(cell.kind != 0 or cell == ABSENT, "noncanonical absence")
            entries[key] = cell
            previous = key
        return entries


def roots(before, after, cursor):
    # Reuse the same frontier for old and new leaves, so hidden subtrees cannot change.
    level = {k: (leaf(k, before.get(k, ABSENT)), leaf(k, v)) for k, v in after.items()}
    for depth in range(DEPTH):
        upper = {}
        for key in sorted(level):
            if key >> 1 in upper:
                continue
            sibling = level.get(key ^ 1)
            if sibling is None:
                flag = cursor.byte() if cursor else 0
                require(flag in (0, 1), "witness tag")
                digest = cursor.take(32) if flag else EMPTY[depth]
                require(not flag or digest != EMPTY[depth], "redundant sibling")
                sibling = (digest, digest)
            left, right = (sibling, level[key]) if key & 1 else (level[key], sibling)
            upper[key >> 1] = (parent(left[0], right[0]), parent(left[1], right[1]))
        level = upper
    return level[0]


def term(name, fields):
    args = (str(int.from_bytes(x, "big")) if isinstance(x, bytes) else str(x) for x in fields)
    return f"(Soleana.Offline.{name}.mk {' '.join(args)})"


def sequence(name, data):
    ty = f"Soleana.Offline.{name}"
    result = f"(List.nil {ty})"
    for item in reversed(data):
        result = f"(List.cons {ty} {term(name, item)} {result})"
    return result


def accounts(view):
    return sequence("Account", [(key, *cell) for key, cell in view.items()])


def authenticate(tip, packet):
    require(0 < len(packet) <= LIMIT, "packet size")
    c = Cursor(packet)
    raw = c.take(HEADER.size)
    magic, slot, previous, block, old, new = HEADER.unpack(raw)
    require(magic == b"SLN3", "version")
    if tip is None:
        require((slot, previous, block, old) == (0, 0, ZERO, ZERO), "genesis anchor")
    else:
        require(slot == tip.slot + 1 and (previous, block, old) == tip, "parent")
    before = c.view()
    count = c.byte()
    require(count <= 2, "row count")
    rows, messages, receipts = [], [], []
    for index in range(count):
        body = c.take(MESSAGE.size)
        msg = Message(*MESSAGE.unpack(body))
        signature, code, fee = RECEIPT.unpack(c.take(RECEIPT.size))
        Ed25519PublicKey.from_public_bytes(msg.signer).verify(signature, signable(raw, index, body))
        rows.append((*msg, signature, code, fee))
        messages.append(msg)
        receipts.append([code, fee])
    after = c.view()
    subject = packet[:c.pos]
    if tip is None:
        require(not before and not count and list(after) == list(range(7)), "genesis allocation")
        require(roots({}, after, None)[1] == new, "genesis root")
    else:
        require(list(before) == list(after) == keys(messages), "access set")
        if before:
            require(roots(before, after, c) == (old, new), "state proof")
        else:
            require(old == new, "empty block write")
    proof = packet[c.pos:]
    require(0 < len(proof) and len(subject) + len(proof) <= 2400, "term size")
    header = term("Header", (slot, previous, block, old, new))
    expected = (f"(Soleana.Offline.Valid {header} {accounts(before)} "
                f"{sequence('Row', rows)} {accounts(after)})")
    return subject, proof, expected, receipts, slot, new


def verify(tip, packet):
    start = perf_counter_ns()
    subject, proof, expected, receipts, slot, root = authenticate(tip, packet)
    prepared = perf_counter_ns()
    proc = subprocess.run(["/kernel"], input=subject + proof, stdout=subprocess.PIPE,
                          timeout=30, check=True)
    checked = perf_counter_ns()
    reply = proc.stdout.decode("ascii").strip()
    require(reply != "reject", "kernel")
    fields = reply.split(" ", 5)
    if len(fields) != 6 or fields[0] != "accept" or fields[5] != expected:
        raise RuntimeError("unavailable or inconsistent kernel result")
    decode, load, reduction, nodes = map(int, fields[1:5])
    kernel, reader = getrusage(RUSAGE_CHILDREN), getrusage(RUSAGE_SELF)
    io = {}
    with open("/proc/self/io") as counters:
        for line in counters:
            key, value = line.split(":")
            if key in ("read_bytes", "write_bytes"):
                io[key] = int(value)
    return dict(verdict="accept", slot=slot, block=block_id(packet).hex(), root=root.hex(),
                receipts=receipts, proof_bytes=len(proof), proof_nodes=nodes,
                frontier_bytes=len(packet)-len(subject)-len(proof), authenticate_ns=prepared-start,
                kernel_process_ns=checked-prepared, decode_ns=decode, import_ns=load,
                kernel_ns=reduction, kernel_peak_kib=kernel.ru_maxrss,
                reader_peak_kib=reader.ru_maxrss, storage=io,
                kernel_cpu_ns=round((kernel.ru_utime + kernel.ru_stime)*1e9),
                reader_cpu_ns=round((reader.ru_utime + reader.ru_stime)*1e9))


def main():
    try:
        frame = Cursor(sys.stdin.buffer.read(ANCHOR.size + LIMIT + 2))
        mode = frame.byte()
        require(mode in (0, 1), "anchor tag")
        tip = Tip(*ANCHOR.unpack(frame.take(ANCHOR.size))) if mode else None
        result = verify(tip, frame.data[frame.pos:])
    except InvalidSignature:
        result = dict(verdict="reject", reason="signature")
    except ValueError as exc:
        result = dict(verdict="reject", reason=str(exc))
    except (RuntimeError, OSError, subprocess.SubprocessError):
        result = dict(verdict="unavailable")
    print(json.dumps(result, separators=(",", ":")))
    return {"accept": 0, "reject": 1, "unavailable": 2}[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
