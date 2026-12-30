"""Independent test ledger and proof encoder. The deterministic keys are for fixtures only."""

from dataclasses import dataclass, replace
from hashlib import sha256

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from reader import Tip


def key(index):
    return Ed25519PrivateKey.from_private_bytes(bytes([index]) * 32)


def public(index):
    return key(index).public_key().public_bytes_raw()


def u64(value):
    return value.to_bytes(8, "big")


@dataclass(frozen=True)
class Message:
    kind: int
    key_index: int
    nonce: int = 0
    source: int = 0
    target: int = 0
    amount: int = 0

    def encode(self):
        return (bytes([self.kind]) + public(self.key_index) + u64(self.nonce)
                + bytes([self.source, self.target]) + u64(self.amount))


@dataclass(frozen=True)
class State:
    coins: tuple = (1_000_000, 100, 25, 5)
    second: bytes = bytes(32)
    active: tuple = (1, 0)
    pending: tuple = (1, 0)

    def ledger(self):
        return b"".join(map(u64, self.coins)) + self.second + bytes(self.active + self.pending)

    def schedule(self):
        weights = [0, 0, 0]
        for target, units in zip(self.active, (60, 40)):
            weights[target] += units
        ranks = [(public(6), weights[1]), (self.second, weights[2])]
        ranks.sort(key=lambda pair: -pair[1])
        return b"".join(identity + bytes([weight]) for identity, weight in ranks)

    def opening(self):
        return self.ledger() + self.schedule()

    def root(self):
        return sha256(b"SLN2/state" + self.opening()).digest()


def execute(before, slot, messages):
    state = replace(before, active=before.pending) if slot % 32 == 0 else before
    seen = set()
    receipts = []
    for msg in messages:
        identity = public(msg.key_index)
        request = (identity, msg.nonce)
        if request in seen:
            raise ValueError("duplicate")
        seen.add(request)
        src, dst = msg.source, msg.target
        if msg.kind == 0:
            balances = list(state.coins)
            if (src >= 3 or dst >= 3 or src == dst or msg.key_index != src + 1
                    or not msg.amount or not balances[src]):
                raise ValueError("invalid transfer")
            balances[src] -= 1
            balances[3] += 1
            failed = balances[src] < msg.amount
            if not failed:
                balances[src] -= msg.amount
                balances[dst] += msg.amount
            state = replace(state, coins=tuple(balances))
            receipts.append((int(failed), 1))
        elif msg.kind == 1:
            if any(state.second) or identity == public(6) or src or dst or msg.amount:
                raise ValueError("invalid registration")
            state = replace(state, second=identity)
            receipts.append((0, 0))
        elif msg.kind == 2:
            if (src > 1 or msg.key_index != src + 4 or msg.amount or dst > 2
                    or (dst == 2 and not any(state.second))):
                raise ValueError("invalid delegation")
            pending = list(state.pending)
            pending[src] = dst
            state = replace(state, pending=tuple(pending))
            receipts.append((0, 0))
        else:
            raise ValueError("unknown operation")
    return state, receipts


@dataclass(frozen=True)
class Block:
    payload: bytes
    proof: bytes
    state: State

    @property
    def wire(self):
        return self.payload + self.proof

    def tip(self):
        slot = int.from_bytes(self.payload[7:15], "big")
        return Tip(slot, sha256(b"SLN2/block" + self.wire).digest(), self.state.root())


def encode(parent, before, messages, after, receipts):
    slot = 0 if parent is None else parent.slot + 1
    anchor = bytes(40) if parent is None else u64(parent.slot) + parent.block
    context = bytes([1, 2, 1]) + u64(slot) + anchor + before.root()
    header = context + after.root()
    rows = bytearray([len(messages)])
    for i, (msg, receipt) in enumerate(zip(messages, receipts, strict=True)):
        body = msg.encode()
        signature = key(msg.key_index).sign(b"SLN2/message" + context + bytes([i]) + body)
        rows.extend(body + bytes(receipt) + signature)
    payload = b"SLN2" + header + before.opening() + after.opening() + rows
    if parent is None:
        proof = b"G" + header + b"R"
    else:
        proof = b"N" + header + before.ledger() + after.ledger() + rows + b"RR"
    return Block(payload, proof, after)


def start():
    return encode(None, State(), [], State(), [])


def successor(parent, *messages):
    tip = parent.tip()
    state, receipts = execute(parent.state, tip.slot + 1, messages)
    return encode(tip, parent.state, messages, state, receipts)
