"""Exercise both block readers and compare the kernel's results with the reference ledger."""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import subprocess

import reader
from reference import Message, State, encode, public, start, successor

SEND = Message(0, 2, 0, 1, 2, 40)
OVERDRAFT = replace(SEND, nonce=1, amount=80)
REGISTER = Message(1, 7)
MOVE = Message(2, 4, target=2)
WITHDRAW = Message(2, 4)


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def prepare():
    reader.check_installation()
    subprocess.run(["lake", "build", "--wfail", "Soleana.Protocol"], cwd=reader.ROOT / "lean", check=True)


def epoch_pair(genesis):
    left = right = genesis
    for slot in range(1, 66):
        changes = {
            1: [REGISTER, MOVE, Message(2, 5, source=1, target=1)],
            32: [WITHDRAW, Message(2, 5, source=1, target=2)],
        }.get(slot, [])
        faucet = Message(0, 1, slot, 0, 1, 100)
        first = successor(left, *changes, faucet)
        second = successor(right, *changes)
        require(first.state.schedule() == second.state.schedule(), "funds changed voting weights")
        schedule = first.state.schedule()
        top, weight, other = schedule[:32], schedule[32], schedule[65]
        expected = (public(6), 60, 0) if slot < 32 else (
            (public(7), 60, 40) if slot < 64 else (public(7), 40, 0))
        require((top, weight, other) == expected, f"activation at slot {slot}")
        yield f"funded {slot}", first, left.tip()
        yield f"control {slot}", second, right.tip()
        left, right = first, second


def transfer_routes(genesis):
    for src, balance in enumerate(genesis.state.coins[:3]):
        for dst in range(3):
            if dst == src:
                continue
            for amount in (1, balance - 1, balance, 2**64 - 1):
                msg = Message(0, src + 1, 0, src, dst, amount)
                block = successor(genesis, msg)
                yield f"transfer {src} to {dst} amount {amount}", block, genesis.tip()


def replace_byte(data, pos, value):
    return data[:pos] + bytes([value]) + data[pos + 1:]


def rejections(g, paid):
    tip = g.tip()
    # Re-sign both orders. The two independent transfers commute.
    a = Message(0, 1, 0, 0, 1, 10)
    b = Message(0, 1, 1, 0, 2, 15)
    ab, ba = successor(g, a, b), successor(g, b, a)
    require(ab.state == ba.state, "order control")
    yield "order", ba.payload + ab.proof
    failed = successor(g, replace(SEND, amount=200))
    redirected = successor(g, replace(SEND, amount=200, target=0))
    require(failed.state == redirected.state, "recipient control")
    yield "recipient", redirected.payload + failed.proof
    for label, pos in [("chain", 4), ("rules", 5), ("program", 6), ("slot", 14),
                       ("parent slot", 22), ("parent", 23), ("pre root", 55), ("post root", 87),
                       ("pre balance", 126), ("post balance", 260), ("voting weight", 353),
                       ("nonce", 428), ("amount", 438), ("receipt", 439), ("fee", 440)]:
        yield label, replace_byte(paid.wire, pos, paid.wire[pos] ^ 1)
    for label, proof in [("absent", b""), ("truncated", paid.proof[:-1]),
                         ("trailing", paid.proof + b"R"), ("weaker", b"True.intro"),
                         ("admitted", b"sorryAx"), ("unknown axiom", b"Producer.trust"),
                         ("wrong constructor", g.proof), ("unchecked premise", paid.proof[:-1] + b"A")]:
        yield label, paid.payload + proof
    yield "unknown declaration", replace_byte(paid.wire, len(paid.payload), 255)
    yield "excess rows", replace_byte(paid.wire, 387, 9)
    yield "excess proof rows", replace_byte(paid.wire, len(paid.payload) + 252, 9)
    yield "genesis allocation", encode(None, State(), [], State(coins=(0, 100, 25, 5)), []).wire
    # Change the result and its proof together. Only execution exposes these errors.
    shifted = replace(paid.state, coins=(1_000_000, 60, 64, 6))
    yield "balanced mispayment", encode(tip, g.state, [SEND], shifted, [(0, 1)]).wire
    yield "waived failure fee", encode(paid.tip(), paid.state, [OVERDRAFT], paid.state, [(1, 0)]).wire
    yield "wrong success code", encode(tip, g.state, [SEND], paid.state, [(1, 1)]).wire
    yield "duplicate nonce", encode(tip, g.state, [SEND, SEND],
                                    State(coins=(1_000_000, 18, 105, 7)), [(0, 1)] * 2).wire
    yield "stolen funds", encode(tip, g.state, [replace(SEND, key_index=3)], paid.state, [(0, 1)]).wire
    registered = successor(g, REGISTER)
    scheduled = successor(registered, MOVE)
    early = replace(scheduled.state, active=scheduled.state.pending)
    yield "early activation", encode(registered.tip(), registered.state, [MOVE], early, [(0, 0)]).wire
    yield "wrong holder", encode(registered.tip(), registered.state,
                                [replace(MOVE, key_index=2)], scheduled.state, [(0, 0)]).wire
    yield "duplicate identity", encode(tip, g.state, [replace(REGISTER, key_index=6)],
                                      State(second=public(6)), [(0, 0)]).wire
    yield "replace registered key", encode(registered.tip(), registered.state,
                                          [Message(1, 8)], State(second=public(8)), [(0, 0)]).wire
    yield "unregistered target", encode(tip, g.state, [MOVE], State(pending=(2, 0)), [(0, 0)]).wire
    yield "token to stake", encode(tip, g.state, [replace(SEND, target=4)], paid.state, [(0, 1)]).wire
    for name, message in [("zero amount", replace(SEND, amount=0)),
                          ("self transfer", replace(SEND, target=1)),
                          ("fee account debit", replace(SEND, source=3))]:
        yield name, encode(tip, g.state, [message], State(coins=(1_000_000, 99, 25, 6)), [(0, 1)]).wire
    for kind in range(3, 12):
        yield f"unsupported instruction {kind}", encode(tip, g.state, [Message(kind, 1)],
                                                       g.state, [(0, 0)]).wire


def check_reader(g, paid):
    tip = g.tip()
    bad = bytearray(paid.wire)
    bad[441] ^= 1
    bad[-66] ^= 1
    for label, wire, parent in [
        ("signature", bytes(bad), tip), ("no anchor", paid.wire, None),
        ("foreign parent", paid.wire, replace(tip, block=bytes(32))),
        ("unverified state", paid.wire, replace(tip, root=bytes(32))),
        ("wrong opening", replace_byte(paid.wire, 126, 1), tip),
        ("oversize", bytes(reader.MAX_PACKET + 1), tip)
    ]:
        try:
            reader.read(wire, parent)
        except ValueError:
            continue
        raise AssertionError(label)
    for reply in ["unavailable", "accept 10 True"]:
        try:
            reader.match_type("expected type", reply)
        except reader.Unavailable:
            continue
        raise AssertionError("inconsistent kernel response accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system-sandbox", action="store_true", help="use noninteractive sudo for bubblewrap")
    parser.add_argument("--out", type=Path, help="write per-case results to a new JSON file")
    args = parser.parse_args()
    prepare()
    opts = dict(system_sandbox=args.system_sandbox)
    g = start()
    paid = successor(g, SEND)
    failed = successor(paid, OVERDRAFT)
    require(paid.state.coins[1:] == (59, 65, 6), "whitepaper transfer")
    require(failed.state.coins[1:] == (58, 65, 7), "whitepaper failure")
    vectors = json.loads((reader.HERE / "vectors.json").read_bytes())
    for name, case in [("genesis", g), ("transfer", paid), ("failure", failed)]:
        tip = case.tip()
        require(vectors[name] == dict(block=tip.block.hex(), root=tip.root.hex()), f"{name} encoding")
    fresh = reader.verify(g.wire, None, **opts)
    require(fresh == g.tip(), "genesis tip")
    require(reader.verify(paid.wire, fresh, **opts) == paid.tip(), "transfer tip")
    check_reader(g, paid)
    full = successor(g, *(replace(SEND, nonce=i, amount=1) for i in range(8)))
    require(len(full.wire) == reader.MAX_PACKET, "maximum size")
    positive = [("genesis", g, None), ("transfer", paid, fresh), ("failed", failed, paid.tip()),
                ("full", full, fresh), ("ordered", successor(g, SEND, OVERDRAFT), fresh),
                *transfer_routes(g), *epoch_pair(g)]
    negative = list(rejections(g, paid))
    packets = [block.wire for _, block, _ in positive] + [wire for _, wire in negative]
    replies = reader.kernel(packets, **opts)
    report = []
    tips = {"funded": fresh, "control": fresh}
    for (name, block, parent), reply in zip(positive, replies[:len(positive)], strict=True):
        history = name.split()[0]
        if history in tips:
            require(tips[history] == parent, f"broken parent link at {name}")
        expected, _, _ = reader.read(block.wire, parent)
        require(reply.startswith("accept "), f"{name} received {reply[:40]}")
        elapsed = reader.match_type(expected, reply)
        if history in tips:
            if parent.slot == 31:
                restored = reader.verify(block.wire, tips[history], **opts)
                require(restored == block.tip(), f"restart at {name}")
            tips[history] = block.tip()
        report.append(dict(case=name, verdict="accept", kernel_ns=elapsed,
                           packet_bytes=len(block.wire), proof_bytes=len(block.proof),
                           block=block.tip().block.hex(), root=block.tip().root.hex()))
    for (name, wire), reply in zip(negative, replies[len(positive):], strict=True):
        require(reply == "reject", f"unexpected acceptance for {name}")
        report.append(dict(case=name, verdict=reply, packet_bytes=len(wire)))
    if args.out:
        with args.out.open("x") as stream:
            json.dump(report, stream, indent=2)
    print(f"PASS  {len(positive)} matching theorem types, {len(negative)} rejected packets")
    print("PASS  two epochs, signatures, parent openings and isolated kernel restarts")


if __name__ == "__main__":
    main()
