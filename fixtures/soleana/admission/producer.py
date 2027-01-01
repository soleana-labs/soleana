"""Build local SLN4 candidates. This process is never visible inside the checker."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from codec import (
    DEPTH, EMPTY, FAUCET, FEES, HEADER, MESSAGE, POOL, SHORT, STAKE, VIEW, ZERO,
    Request, Tip, View, addresses, digest, leaf, manifest, node, program_id, signable, source,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BANK = Ed25519PrivateKey.from_private_bytes(bytes([1])*32)


def public(key):
    return key.public_key().public_bytes_raw()


def build(text):
    # Reconstruct the entire file before invoking Lean. Only decimal literals may vary.
    if len(text) > 440:
        raise ValueError("source size")
    numbers = re.search(rb"def vault : Program := .*", text)
    if not numbers:
        raise ValueError("declaration")
    code = bytes(int(s) for s in re.findall(rb"[0-9]+", numbers[0]))
    if not 4 <= len(code) <= 11 or source(code) != text:
        raise ValueError("source")
    for _ in range(2):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"Program.lean"
            path.write_bytes(text + b"#eval compile vault\n")
            out = subprocess.check_output(["lake", "env", "lean", "-DwarningAsError=true", path],
                                          cwd=ROOT/"lean", timeout=30)
            if out.strip() != str(list(code)).encode():
                raise ValueError("compiler disagreement")
    return code


@dataclass(frozen=True)
class Program:
    publisher: bytes
    code: bytes
    text: bytes | None = None
    dependencies: bytes = b""

    @property
    def package(self):
        return manifest(self.publisher, self.code, text=self.text, dependencies=self.dependencies)

    @property
    def id(self):
        return program_id(self.package)

    def certificate(self):
        return b"V" + self.id + self.code


@dataclass(frozen=True)
class Call:
    key: Ed25519PrivateKey
    entry: int
    program: Program | None = None
    amount: int = 0
    target: Program | None = None
    owner: bytes | None = None

    def request(self):
        signer = public(self.key)
        return Request(self.entry, self.owner or signer, signer,
                       self.program.id if self.program else ZERO,
                       self.target.id if self.target else ZERO, self.amount)


def tree(state):
    levels = [{k: leaf(k, v) for k, v in state.items() if v}]
    for d in range(DEPTH):
        low = levels[-1]
        levels.append({k: node(low.get(2*k, EMPTY[d]), low.get(2*k+1, EMPTY[d]))
                       for k in {i >> 1 for i in low}})
    return levels


def frontier(state, opened):
    current = set(opened)
    parts = []
    index = 0
    for level in tree(state)[:-1]:
        for k in sorted(current):
            if k ^ 1 not in current:
                if k ^ 1 in level:
                    parts.append(SHORT.pack(index) + level[k ^ 1])
                index += 1
        current = {k >> 1 for k in current}
    return SHORT.pack(len(parts)) + b"".join(parts)


def view(state, q):
    return View(*(state.get(k, 0) for k in addresses(q)))


def execute(call, s):
    q = call.request()
    if q.entry == 0 and q.signer == FAUCET and 0 < q.amount <= s.pool:
        return s._replace(pool=s.pool-q.amount, wallet=s.wallet+q.amount), 0, 0
    if q.owner != q.signer or not call.program:
        raise ValueError("authority")
    if q.entry in (1, 5):
        if s.registered or q.signer != call.program.publisher:
            raise ValueError("deployment")
        fee = int(q.entry == 1)
        if s.wallet < fee:
            raise ValueError("deployment fee")
        return s._replace(registered=1, wallet=s.wallet-fee, fees=s.fees+fee), 0, fee
    if not s.registered:
        raise ValueError("unregistered")
    if q.entry == 3 and s.escrow:
        return s._replace(wallet=s.wallet+s.escrow, escrow=0), 0, 0
    if not s.wallet:
        raise ValueError("fee")
    charged = s._replace(wallet=s.wallet-1, fees=s.fees+1)
    if q.entry == 2 and q.amount:
        if q.amount in call.program.code[3:] and not s.escrow and charged.wallet >= q.amount:
            return charged._replace(wallet=charged.wallet-q.amount, escrow=q.amount), 0, 1
        return charged, 1, 1
    if q.entry == 4 and call.target and s.target_registered:
        if s.escrow in call.target.code[3:] and not s.destination:
            return charged._replace(escrow=0, destination=s.escrow), 0, 1
        return charged, 1, 1
    raise ValueError("entry")


@dataclass
class Block:
    tip: Tip
    state: dict
    body: bytes
    evidence: bytes
    receipts: list
    producer_ns: int

    def packet(self):
        return len(self.body).to_bytes(4, "big") + self.body + self.evidence


def evidence(body, terms):
    proof = bytearray(b"B" + digest(b"statement", body))
    for a, b in terms:
        for term in (a, b):
            proof.extend(bytes([len(term)]) + term)
        proof.append(ord("R"))
    return bytes(proof)


def produce(prev, calls, *, transition=execute):
    start = perf_counter_ns()
    slot, parent, old = prev.tip if prev else (-1, ZERO, ZERO)
    state = prev.state.copy() if prev else {POOL: 1_000_000, STAKE: 100}
    header = HEADER.pack(b"SLN4", slot+1, parent, old, ZERO, len(calls))
    rows, receipts, terms = [], [], []
    for i, call in enumerate(calls):
        q = call.request()
        raw = MESSAGE.pack(*q)
        signature = call.key.sign(signable(header, i, raw))
        pre = view(state, q)
        post, code, fee = transition(call, pre)
        opened = [k for k in addresses(q) if k is not None]
        if prev is None:
            opened.append(STAKE)
        witness = frontier(state, opened)
        for key, value in zip(addresses(q), post, strict=True):
            if key is not None:
                state[key] = value
        if transition is execute:
            if (sum(pre[:5]) != sum(post[:5]) or post.fees != pre.fees + fee
                    or state[STAKE] != 100 or state[FEES] != post.fees):
                raise AssertionError("accounting")
        packages = (call.program, call.target)
        terms.append(tuple(p.certificate() if p else b"" for p in packages))
        rows.append(raw + signature + b"".join(p.package for p in packages if p)
                    + VIEW.pack(*pre) + VIEW.pack(*post) + bytes([code, fee]) + witness)
        receipts.append([code, fee])
    root = tree(state)[-1][0]
    body = HEADER.pack(b"SLN4", slot+1, parent, old, root, len(calls)) + b"".join(rows)
    proof = evidence(body, terms)
    packet = len(body).to_bytes(4, "big") + body + proof
    tip = Tip(slot+1, digest(b"block", packet), root)
    return Block(tip, state, body, proof, receipts, perf_counter_ns()-start)
