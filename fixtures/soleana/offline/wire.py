"""Fixed-width SLN3 fields and the shared state commitment primitives."""

from hashlib import sha256
from struct import Struct
from typing import NamedTuple

HEADER = Struct(">4sQQ32s32s32s")
ENTRY = Struct(">HB32sQ")
MESSAGE = Struct(">BHHQ32s32sQ")
RECEIPT = Struct(">64sBB")
ANCHOR = Struct(">Q32s32s")
ZERO = bytes(32)
LIMIT = 6144
DEPTH = 16


class Tip(NamedTuple):
    slot: int
    block: bytes
    root: bytes


class Cell(NamedTuple):
    kind: int
    owner: bytes
    value: int


class Message(NamedTuple):
    kind: int
    src: int
    dst: int
    amount: int
    owner: bytes
    signer: bytes
    nonce: int


ABSENT = Cell(0, ZERO, 0)


def parent(left, right):
    return sha256(b"SLN3/node" + left + right).digest()


EMPTY = [sha256(b"SLN3/absent").digest()]
for _ in range(DEPTH):
    EMPTY.append(parent(EMPTY[-1], EMPTY[-1]))


def leaf(key, cell):
    if cell == ABSENT:
        return EMPTY[0]
    return sha256(b"SLN3/leaf" + ENTRY.pack(key, *cell)).digest()


def keys(messages):
    touched = set()
    for msg in messages:
        touched.update((0, msg.src, msg.dst))
        if msg.kind == 3:
            touched.add(3)
    return sorted(touched)


def signable(header, index, body):
    return b"SLN3/message" + header[:-32] + bytes([index]) + body


def block_id(packet):
    return sha256(b"SLN3/block" + packet).digest()


def request(tip, packet):
    prefix = b"\x00" if tip is None else b"\x01" + ANCHOR.pack(*tip)
    return prefix + packet
