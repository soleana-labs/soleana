"""SLN4 canonical fields, program identity and state commitments."""

from hashlib import sha256
from struct import Struct
from typing import NamedTuple

ZERO = bytes(32)
HEADER = Struct(">4sQ32s32s32sB")
TIP = Struct(">Q32s32s")
MESSAGE = Struct(">B32s32s32s32sQ")
VIEW = Struct(">QQQQQBB")
SHORT = Struct(">H")
FAUCET = bytes.fromhex("8a88e3dd7409f195fd52db2d3cba5d72ca6709bf1d94121bf3748801b40f6f5c")
RULES = b"SLN4/vault/1/deposit,withdraw,migrate/one-asset/no-calls"
DEPTH = 256
# A row opens at most seven paths. Each path has at most one sibling per level.
MAX_BODY = HEADER.size + 2 * (MESSAGE.size + 64 + 2*VIEW.size + 2 + 2*512 + 2 + 7*DEPTH*34)
MAX_PROOF = 33 + 2 * (1 + 44 + 1 + 1)
MAX_FRAME = 1 + TIP.size + 4 + MAX_BODY + MAX_PROOF


class Tip(NamedTuple):
    slot: int
    block: bytes
    root: bytes


class Request(NamedTuple):
    entry: int
    owner: bytes
    signer: bytes
    source: bytes
    destination: bytes
    amount: int


class View(NamedTuple):
    wallet: int
    escrow: int
    destination: int
    fees: int
    pool: int
    registered: int
    target_registered: int


def digest(domain, data):
    return sha256(b"SLN4/" + domain + data).digest()


def source(code):
    deposit, withdraw, migrate, *amounts = code
    return (
        "import Soleana.Vault\nopen Soleana.Vault\n\n"
        f"def vault : Program := ⟨{deposit}, {withdraw}, {migrate}, {amounts}⟩\n\n"
        "theorem approved : Certified vault (compile vault) := certify vault (compile vault) rfl rfl\n"
    ).encode()


def manifest(publisher, code, *, text=None, dependencies=b""):
    src = source(code) if text is None else text
    return (publisher + SHORT.pack(len(src)) + src + bytes([len(code)]) + code
            + bytes([len(dependencies)]) + dependencies)


def program_id(package):
    return digest(b"program", RULES + package)


def genesis_id():
    return program_id(manifest(FAUCET, bytes([1, 2, 3, 5, 10])))


def signable(header, index, raw):
    return b"SLN4/sign" + header[:-33] + header[-1:] + bytes([index]) + raw


def frame(parent, packet):
    return (b"\x00" if parent is None else b"\x01" + TIP.pack(*parent)) + packet


def address(role, *args):
    return int.from_bytes(digest(role, b"".join(args)), "big")


FEES = address(b"fees")
POOL = address(b"pool")
STAKE = address(b"stake")


def addresses(q):
    return (
        address(b"wallet", q.owner),
        address(b"position", q.owner, q.source) if q.source != ZERO else None,
        address(b"position", q.owner, q.destination) if q.destination != ZERO else None,
        FEES, POOL,
        address(b"approval", q.source) if q.source != ZERO else None,
        address(b"approval", q.destination) if q.destination != ZERO else None,
    )


def leaf(key, value):
    if not value:
        return EMPTY[0]
    return digest(b"leaf", key.to_bytes(32, "big") + value.to_bytes(8, "big"))


def node(left, right):
    return digest(b"node", left + right)


EMPTY = [digest(b"empty", b"")]
for _ in range(DEPTH):
    EMPTY.append(node(EMPTY[-1], EMPTY[-1]))
