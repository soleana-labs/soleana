"""Private ledger, signed transactions and closed proof terms for the SLN3 experiment."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns, process_time_ns

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from wire import (
    ABSENT, DEPTH, EMPTY, ENTRY, HEADER, MESSAGE, RECEIPT, ZERO,
    Cell, Message, Tip, block_id, keys, leaf, parent, signable,
)

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = sha256((ROOT / "lean/Soleana/Counter.lean").read_bytes()).digest()


def key(index):
    return Ed25519PrivateKey.from_private_bytes(bytes([index]) * 32)


def public(secret):
    return secret.public_key().public_bytes_raw()


STAKE = Cell(4, sha256(b"SLN3/stake" + public(key(4)) + bytes([60]) + public(key(6))
                       + public(key(5)) + bytes([40]) + ZERO).digest(), 100)


def genesis():
    return {
        0: Cell(1, ZERO, 5),
        1: Cell(1, public(key(1)), 1_000_000),
        2: Cell(2, PROGRAM, 254),
        3: Cell(3, PROGRAM, 1),
        4: STAKE,
        5: Cell(1, public(key(2)), 100),
        6: Cell(1, public(key(3)), 25),
    }


def tree(state):
    levels = [{k: leaf(k, v) for k, v in state.items()}]
    for depth in range(DEPTH):
        level = levels[-1]
        levels.append({k: parent(level.get(k * 2, EMPTY[depth]), level.get(k * 2 + 1, EMPTY[depth]))
                       for k in {i >> 1 for i in level}})
    return levels


def frontier(levels, touched):
    current = set(touched)
    result = []
    for level in levels[:-1]:
        for k in sorted(current):
            if k ^ 1 not in current:
                result.append(level.get(k ^ 1))
        current = {k >> 1 for k in current}
    return result


def encode_frontier(siblings):
    return b"".join(b"\x00" if x is None else b"\x01" + x for x in siblings)


def view(state, touched):
    return [(k, state.get(k, ABSENT)) for k in touched]


def encode_view(entries):
    return bytes([len(entries)]) + b"".join(ENTRY.pack(i, *a) for i, a in entries)


def tx(secret, src, dst, amount, kind=0, owner=ZERO, nonce=0):
    return secret, Message(kind, src, dst, amount, owner, public(secret), nonce)


def execute(state, msg):
    a, b = state[msg.src], state.get(msg.dst, ABSENT)
    if a.kind != 1 or a.owner != msg.signer or not a.value or msg.src == msg.dst:
        raise ValueError("payer")
    state = state.copy()
    state[0] = state[0]._replace(value=state[0].value + 1)
    state[msg.src] = a._replace(value=a.value - 1)
    if msg.kind == 0 and msg.dst and b.kind == 1 and msg.amount and msg.owner == ZERO:
        if msg.amount >= a.value:
            return state, 1
        state[msg.src] = a._replace(value=a.value - 1 - msg.amount)
        state[msg.dst] = b._replace(value=b.value + msg.amount)
    elif (msg.kind == 1 and msg.dst >= 7 and b == ABSENT and msg.owner != ZERO
          and 0 < msg.amount < a.value):
        state[msg.src] = a._replace(value=a.value - 1 - msg.amount)
        state[msg.dst] = Cell(1, msg.owner, msg.amount)
    elif (msg.kind == 2 and msg.src >= 7 and msg.dst and b.kind == 1
          and b.owner == a.owner and msg.amount == 0 and msg.owner == ZERO):
        del state[msg.src]
        state[msg.dst] = b._replace(value=b.value + a.value - 1)
    elif (msg.kind == 3 and msg.dst == 2 and msg.amount == 1 and msg.owner == ZERO
          and b.kind == 2 and b.owner == PROGRAM and state[3] == Cell(3, PROGRAM, 1)):
        if b.value == 255:
            return state, 2
        state[2] = b._replace(value=b.value + 1)
    else:
        raise ValueError("instruction")
    return state, 0


@dataclass
class Block:
    state: dict
    tip: Tip
    subject: bytes
    witness: bytes
    proof: bytes
    receipts: list
    metrics: dict

    def packet(self):
        return self.subject + self.witness + self.proof


def encode_proof(mode, subject, steps):
    if mode == "genesis":
        return b"G" + subject[:HEADER.size] + b"R"
    if mode == "direct":
        return b"D" + subject + b"RR"
    if mode != "reuse":
        raise ValueError("proof mode")
    parts = [b"T", subject, b"R"]
    for op, intermediate in steps:
        parts.append(op)
        if intermediate is not None:
            parts.append(encode_view(intermediate))
    return b"".join(parts) + b"R"


def sign(slot, prefix, calls):
    header = HEADER.pack(b"SLN3", slot, *prefix, ZERO)
    signed = []
    for i, (secret, msg) in enumerate(calls):
        body = MESSAGE.pack(*msg)
        signed.append((body, secret.sign(signable(header, i, body))))
    return signed


def payload(slot, prefix, root, before, signed, receipts, after):
    rows = b"".join(body + RECEIPT.pack(sig, *receipt)
                    for (body, sig), receipt in zip(signed, receipts, strict=True))
    return (HEADER.pack(b"SLN3", slot, *prefix, root) + encode_view(before) + bytes([len(signed)])
            + rows + encode_view(after))


def produce(previous=None, calls=(), mode="reuse"):
    cpu = process_time_ns()
    start = perf_counter_ns()
    if previous is None:
        if calls:
            raise ValueError("genesis")
        mode = "genesis"
        slot = 0
        prefix = (0, ZERO, ZERO)
        state = genesis()
        old = None
    else:
        slot = previous.tip.slot + 1
        prefix = previous.tip
        state = previous.state
        old = tree(state)
    signed = sign(slot, prefix, calls)
    signed_at = perf_counter_ns()
    history, receipts = [], []
    for _, msg in calls:
        state, code = execute(state, msg)
        if (sum(a.value for a in state.values() if a.kind == 1) != 1_000_130
                or state[0] != Cell(1, ZERO, previous.state[0].value + len(history) + 1)
                or state[4] != STAKE):
            raise AssertionError("ledger accounting")
        history.append(state)
        receipts.append([code, 1])
    root = tree(state)[-1][0]
    executed_at = perf_counter_ns()
    touched = keys(msg for _, msg in calls)
    before = view(previous.state, touched) if previous else []
    after = view(state, touched if previous else sorted(state))
    siblings = frontier(old, touched) if touched else []
    witnessed_at = perf_counter_ns()
    steps = []
    if mode == "reuse":
        for i, (_, msg) in enumerate(calls):
            mid = view(history[i], touched) if i + 1 < len(calls) else None
            steps.append((b"P" if msg.kind == 0 else b"R", mid))
    proved_at = perf_counter_ns()
    subject = payload(slot, prefix, root, before, signed, receipts, after)
    witness = encode_frontier(siblings)
    body_at = perf_counter_ns()
    proof = encode_proof(mode, subject, steps)
    proof_at = perf_counter_ns()
    packet = subject + witness + proof
    serialized_at = perf_counter_ns()
    tip = Tip(slot, block_id(packet), root)
    metrics = dict(mode=mode, prepare_sign_ns=signed_at-start, execute_root_ns=executed_at-signed_at,
                   witness_ns=witnessed_at-executed_at, proof_plan_ns=proved_at-witnessed_at,
                   proof_encode_ns=proof_at-body_at, serialize_ns=serialized_at-proved_at,
                   producer_ns=perf_counter_ns()-start, producer_cpu_ns=process_time_ns()-cpu,
                   producer_peak_kib=getrusage(RUSAGE_SELF).ru_maxrss,
                   packet_bytes=len(packet), prestate_bytes=1+ENTRY.size*len(before))
    return Block(state, tip, subject, witness, proof, receipts, metrics)
