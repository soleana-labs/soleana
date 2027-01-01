"""Authenticate each state opening, reconstruct the proposition and check the supplied term."""

import json
import os
import signal
from resource import RUSAGE_CHILDREN, RUSAGE_SELF, getrusage
import subprocess
import sys
from time import perf_counter_ns

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from codec import (
    DEPTH, EMPTY, HEADER, MAX_BODY, MAX_FRAME, MAX_PROOF, MESSAGE, POOL, SHORT, STAKE, TIP,
    VIEW, ZERO, Request, Tip, View, addresses, digest, genesis_id, leaf, node, program_id,
    signable, source,
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


class Cursor:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        stop = self.pos + n
        require(stop <= len(self.data), "truncated")
        result = self.data[self.pos:stop]
        self.pos = stop
        return result

    def number(self, n):
        return int.from_bytes(self.take(n), "big")

    def program(self, address):
        if address == ZERO:
            return ZERO, b""
        start = self.pos
        publisher = self.take(32)
        text = self.take(self.number(2))
        code = self.take(self.number(1))
        require(self.number(1) == 0, "dependency")
        require(4 <= len(code) <= 11, "executable size")
        require(text == source(code), "source")
        require(program_id(self.data[start:self.pos]) == address, "program identity")
        return publisher, code


def openings(q, view):
    result = {}
    for key, value in zip(addresses(q), view, strict=True):
        if key is None:
            require(value == 0, "unused field")
        else:
            require(key not in result, "aliased address")
            result[key] = value
    return result


def roots(before, after, c):
    # Number missing siblings from the leaves up, left to right within each level.
    level = {k: (leaf(k, v), leaf(k, after[k])) for k, v in before.items()}
    remaining = c.number(SHORT.size)
    require(remaining <= DEPTH * len(level), "frontier size")
    wanted = c.number(2) if remaining else None
    position = 0
    for depth in range(DEPTH):
        upper = {}
        for k in sorted(level):
            if k >> 1 in upper:
                continue
            sibling = level.get(k ^ 1)
            if sibling is None:
                h = EMPTY[depth]
                if position == wanted:
                    h = c.take(32)
                    require(h != EMPTY[depth], "default sibling")
                    remaining -= 1
                    wanted = c.number(2) if remaining else None
                sibling = (h, h)
                position += 1
            l, r = (sibling, level[k]) if k & 1 else (level[k], sibling)
            upper[k >> 1] = (node(l[0], r[0]), node(l[1], r[1]))
        level = upper
    require(not remaining, "frontier order")
    return level[0]


def term(name, *args):
    return "(" + name + " " + " ".join(
        str(int.from_bytes(x, "big")) if isinstance(x, bytes) else str(x) for x in args
    ) + ")"


def sequence(ty, values):
    acc = term("List.nil", ty)
    for x in reversed(values):
        acc = term("List.cons", ty, x, acc)
    return acc


def state(v):
    return term("Soleana.Admission.View.mk", term("Soleana.Vault.Funds.mk", *v[:4]), *v[4:])


def authenticate(frame):
    require(len(frame) <= MAX_FRAME, "frame size")
    f = Cursor(frame)
    tag = f.number(1)
    require(tag in (0, 1), "anchor")
    tip = Tip(*TIP.unpack(f.take(TIP.size))) if tag else Tip(0, ZERO, ZERO)
    packet = frame[f.pos:]
    size = f.number(4)
    require(size <= MAX_BODY, "body size")
    body = f.take(size)
    proof = frame[f.pos:]
    require(0 < len(proof) <= MAX_PROOF, "proof size")
    c = Cursor(body)
    header = c.take(HEADER.size)
    magic, slot, parent, old, new, count = HEADER.unpack(header)
    require(magic == b"SLN4", "version")
    require((slot, parent, old) == (tip.slot + tag, tip.block, tip.root), "parent")
    require(count in (1, 2) and (tag or count == 1), "row count")
    binding = digest(b"statement", body)
    statement = bytearray(binding + bytes([count]))
    root = old
    rows, receipts = [], []
    for i in range(count):
        raw = c.take(MESSAGE.size)
        q = Request(*MESSAGE.unpack(raw))
        sig = c.take(64)
        Ed25519PublicKey.from_public_bytes(q.signer).verify(sig, signable(header, i, raw))
        require((q.entry == 5) == (tag == 0), "genesis only")
        if not tag:
            require(q.source == genesis_id(), "genesis program")
        publisher, code = c.program(q.source)
        _, target = c.program(q.destination)
        if q.source != ZERO:
            require(publisher != ZERO, "publisher")
        before = View(*VIEW.unpack(c.take(VIEW.size)))
        after = View(*VIEW.unpack(c.take(VIEW.size)))
        status, fee = c.take(2)
        pre, post = openings(q, before), openings(q, after)
        if not tag:
            pre[STAKE] = post[STAKE] = 100
            require(body[c.pos:c.pos+2] == b"\x00\x00", "genesis frontier")
        initial, computed = roots(pre, post, c)
        if tag:
            require(initial == root, "parent opening")
        else:
            require(pre[POOL] == 1_000_000, "genesis supply")
        root = computed
        statement.extend(raw + publisher + bytes([len(code)]) + code + bytes([len(target)]) + target
                         + VIEW.pack(*before) + VIEW.pack(*after) + bytes([status, fee]))
        rows.append(term("Soleana.Admission.Row.mk", term("Soleana.Vault.Request.mk", *q), publisher,
                         sequence("Nat", code), sequence("Nat", target),
                         state(before), state(after), status, fee))
        receipts.append([status, fee])
    require(c.pos == len(body), "trailing body")
    require(root == new, "post root")
    expected = term("Soleana.Admission.Block", binding, sequence("Soleana.Admission.Row", rows))
    return statement + proof, expected, dict(
        slot=slot, block=digest(b"block", packet).hex(), root=new.hex(), receipts=receipts,
        packet_bytes=len(packet), proof_bytes=len(proof), kernel_input_bytes=len(statement)+len(proof),
    )


def verify(frame, worker):
    start = perf_counter_ns()
    data, expected, result = authenticate(frame)
    prepared = perf_counter_ns()
    if worker is None:
        proc = subprocess.run(["/kernel"], input=data, stdout=subprocess.PIPE, timeout=20, check=True)
        raw = proc.stdout
        peak = getrusage(RUSAGE_CHILDREN).ru_maxrss
    else:
        worker.stdin.write(SHORT.pack(len(data)) + data)
        worker.stdin.flush()
        raw = worker.stdout.readline(8192)
        with open(f"/proc/{worker.pid}/status") as status:
            peak = next(int(line.split()[1]) for line in status if line.startswith("VmHWM:"))
    reply = raw.decode("ascii").strip()
    require(reply != "reject", "kernel")
    parts = reply.split(" ", 5)
    if len(parts) != 6 or parts[0] != "accept" or parts[5] != expected:
        raise RuntimeError("kernel unavailable or statement mismatch")
    decode, load, check, nodes = map(int, parts[1:5])
    return dict(result, verdict="accept", authenticate_ns=prepared-start,
                kernel_process_ns=perf_counter_ns()-prepared, import_ns=load,
                decode_ns=decode, kernel_ns=check, proof_nodes=nodes,
                kernel_peak_kib=peak,
                reader_peak_kib=getrusage(RUSAGE_SELF).ru_maxrss)


def verdict(frame, worker=None):
    try:
        result = verify(frame, worker)
    except InvalidSignature:
        result = dict(verdict="reject", reason="signature")
    except ValueError as exc:
        result = dict(verdict="reject", reason=str(exc))
    except (RuntimeError, OSError, subprocess.SubprocessError):
        result = dict(verdict="unavailable")
    print(json.dumps(result, separators=(",", ":")), flush=True)
    return {"accept": 0, "reject": 1, "unavailable": 2}[result["verdict"]]


def deadline(*_):
    raise TimeoutError


def main():
    if os.environ.get("BATCH") != "1":
        return verdict(sys.stdin.buffer.read(MAX_FRAME + 1))
    signal.signal(signal.SIGALRM, deadline)
    with subprocess.Popen(["/kernel", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as worker:
        try:
            while True:
                header = sys.stdin.buffer.read(4)
                if not header:
                    return 0
                length = int.from_bytes(header, "big")
                if len(header) != 4 or length > MAX_FRAME:
                    return 2
                data = sys.stdin.buffer.read(length)
                if len(data) != length:
                    return 2
                signal.alarm(20)
                code = verdict(data, worker)
                signal.alarm(0)
                if code == 2:
                    return 2
        finally:
            worker.kill()


if __name__ == "__main__":
    sys.exit(main())
