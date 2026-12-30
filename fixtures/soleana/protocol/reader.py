"""Read a complete local protocol block and check its evidence in an isolated kernel."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import Struct
import subprocess

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MAX_PACKET = 2515
HEADER = Struct(">BBBQQ32s32s32s")
LEDGER = Struct(">4Q32s4B")
SCHEDULE = Struct(">32sB32sB")
MESSAGE = Struct(">B32sQBBQ")
RESULT = Struct(">BB64s")
ZERO = bytes(32)


def check_installation():
    version = subprocess.check_output(["lean", "--version"], cwd=ROOT / "lean", text=True)
    if "611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9" not in version:
        raise RuntimeError("unexpected Lean kernel")
    for entry in (HERE / "sources.sha256").read_text().splitlines():
        digest, path = entry.split()
        if sha256((ROOT / path).read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"changed input {path}")


@dataclass(frozen=True)
class Tip:
    slot: int
    block: bytes
    root: bytes


def node(name, *fields):
    args = (str(int.from_bytes(v, "big")) if isinstance(v, bytes) else str(v) for v in fields)
    return f"(Soleana.Protocol.{name} {' '.join(args)})"


def opening(packet, offset):
    coins = LEDGER.unpack_from(packet, offset)
    second, a, b, c, d = coins[4:]
    balances = "(Soleana.State.mk " + " ".join(map(str, coins[:4])) + ")"
    stake = node("Stake.mk", second, node("Choices.mk", a, b), node("Choices.mk", c, d))
    ledger = node("Ledger.mk", balances, stake)
    schedule = node("Schedule.mk", *SCHEDULE.unpack_from(packet, offset + LEDGER.size))
    end = offset + LEDGER.size + SCHEDULE.size
    root = sha256(b"SLN2/state" + packet[offset:end]).digest()
    return node("Opening.mk", ledger, schedule), root, end


def read(packet, parent):
    """The parent comes from the caller's verified chain, never from the candidate."""
    if not 388 <= len(packet) <= MAX_PACKET or packet[:4] != b"SLN2":
        raise ValueError("invalid frame")
    h = HEADER.unpack_from(packet, 4)
    chain, rules, program, slot, previous, block, before, after = h
    if (chain, rules, program) != (1, 2, 1):
        raise ValueError("unknown execution rules")
    if parent is None:
        if slot or previous or block != ZERO:
            raise ValueError("expected genesis")
    elif (slot, previous, block, before) != (parent.slot + 1, parent.slot, parent.block, parent.root):
        raise ValueError("wrong parent")
    pre, root, pos = opening(packet, 4 + HEADER.size)
    post, new_root, pos = opening(packet, pos)
    if (before, after) != (root, new_root):
        raise ValueError("state opening mismatch")
    n = packet[pos]
    pos += 1
    if n > 8 or len(packet) <= pos + n * (MESSAGE.size + RESULT.size):
        raise ValueError("invalid row count or missing evidence")
    rows = []
    context = b"SLN2/message" + packet[4:4 + HEADER.size - 32]
    for index in range(n):
        message = MESSAGE.unpack_from(packet, pos)
        end = pos + MESSAGE.size
        code, fee, signature = RESULT.unpack_from(packet, end)
        signed = context + bytes([index]) + packet[pos:end]
        try:
            Ed25519PublicKey.from_public_bytes(message[1]).verify(signature, signed)
        except InvalidSignature as exc:
            raise ValueError("invalid signature") from exc
        rows.append(node("Row.mk", node("Message.mk", *message), code, fee, signature))
        pos = end + RESULT.size
    ordered = "(List.nil Soleana.Protocol.Row)"
    for row in reversed(rows):
        ordered = f"(List.cons Soleana.Protocol.Row {row} {ordered})"
    return node("Valid", node("Header.mk", *h), pre, ordered, post), slot, after


class Unavailable(RuntimeError):
    """No verdict. Never advance a tip on an interrupted check."""


def kernel(packets, *, system_sandbox=False, timeout=90):
    if not 1 <= len(packets) <= 256:
        raise ValueError("invalid batch size")
    framed = bytearray()
    for packet in packets:
        if not 1 <= len(packet) <= MAX_PACKET:
            raise ValueError("invalid packet size")
        framed.extend(len(packet).to_bytes(2, "big"))
        framed.extend(packet)
    check_installation()
    cmd = ["sh", str(HERE / "kernel.sh")]
    if system_sandbox:
        cmd.append("--system-sandbox")
    try:
        proc = subprocess.run(cmd, input=framed, stdout=subprocess.PIPE, timeout=timeout, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise Unavailable("kernel process failed") from exc
    lines = proc.stdout.decode("ascii").splitlines()
    if len(lines) != len(packets) + 1 or lines[0] != "ready":
        raise Unavailable("incomplete kernel response")
    return lines[1:]


def match_type(expected, reply):
    if reply == "reject":
        raise ValueError("invalid evidence")
    parts = reply.split(" ", 2)
    if len(parts) != 3 or parts[0] != "accept" or not parts[1].isdigit() or parts[2] != expected:
        raise Unavailable("missing or inconsistent theorem")
    return int(parts[1])


def verify(packet, parent, *, system_sandbox=False):
    expected, slot, after = read(packet, parent)
    reply, = kernel([packet], system_sandbox=system_sandbox)
    match_type(expected, reply)
    return Tip(slot, sha256(b"SLN2/block" + packet).digest(), after)
