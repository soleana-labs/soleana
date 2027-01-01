"""Public replay inputs for two developers, two users and the admission boundaries."""

from dataclasses import replace
from functools import cache
import json
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
import sys

from codec import FAUCET, HEADER, MESSAGE, ZERO, frame, source
from producer import (
    BANK, HERE, Call, Ed25519PrivateKey, Program, build, evidence, execute, produce, public, view,
)


def require(ok, name):
    if not ok:
        raise AssertionError(name)


@cache
def compiled(code):
    return build(source(code))


def flip(data, index):
    return data[:index] + bytes([data[index] ^ 1]) + data[index+1:]


def scenarios(paths=()):
    cases = {}

    def save(name, prev, packet, expected, producer_ns=None):
        require(name not in cases, name)
        cases[name] = dict(request_hex=frame(prev.tip if prev else None, packet).hex(),
                           expected=expected, producer_ns=producer_ns)

    def reject(name, prev, block, reason="kernel"):
        packet = block if isinstance(block, bytes) else block.packet()
        save(name, prev, packet, dict(verdict="reject", reason=reason))

    def accept(name, prev, *calls, receipts=None):
        block = produce(prev, calls)
        if receipts is None:
            receipts = [[0, int(q.entry in (1, 2, 4))] for q in calls]
        require(receipts == block.receipts, name)
        expected = dict(verdict="accept", slot=block.tip.slot, block=block.tip.block.hex(),
                        root=block.tip.root.hex(), receipts=receipts, proof_bytes=len(block.evidence))
        save(name, prev, block.packet(), expected, block.producer_ns)
        return block

    def check_balance(block, user, program, wallet, claim):
        opening = view(block.state, Call(user, 3, program).request())
        require((opening.wallet, opening.escrow) == (wallet, claim), "entitlement")

    def fund(name, prev, key, amount):
        return accept(name, prev, Call(BANK, 0, owner=public(key), amount=amount))

    def publish(key, app):
        return Call(key, 1, app)

    def fresh():
        return Ed25519PrivateKey.generate()

    developer, other, alice, bob = fresh(), fresh(), fresh(), fresh()
    files = paths or [HERE/"First.lean", HERE/"Second.lean"]
    first, second = (Program(public(developer), build(path.read_bytes())) for path in files)
    genesis = Program(FAUCET, compiled(bytes([1, 2, 3, 5, 10])))
    g = accept("genesis", None, Call(BANK, 5, genesis))
    d = fund("fund-developer", g, developer, 100)
    v1 = accept("deploy-first", d, publish(developer, first))
    if paths:
        require(first.id != second.id, "use two different programs")
        a = fund("fund-alice", v1, alice, 300)
        b = fund("fund-bob", a, bob, 300)
        keep = first.code[3]
        common = sorted(set(first.code[3:]) & set(second.code[3:]))
        amount = common[0] if common else keep
        stored = accept("alice-deposit", b, Call(alice, 2, first, keep))
        both = accept("bob-deposit", stored, Call(bob, 2, first, amount))
        v2 = accept("deploy-second", both, publish(developer, second))
        moved = accept("bob-requests-migration", v2, Call(bob, 4, first, target=second),
                       receipts=[[0 if common else 1, 1]])
        check_balance(moved, alice, first, 299-keep, keep)
        check_balance(moved, bob, second if common else first, 298-amount, amount)
        stayed = accept("alice-exits-first", moved, Call(alice, 3, first))
        paid = accept("bob-exits", stayed, Call(bob, 3, second if common else first))
        check_balance(paid, alice, first, 299, 0)
        check_balance(paid, bob, second, 298, 0)
        new = accept("second-deposit", paid, Call(bob, 2, second, second.code[3]))
        accept("second-withdraw", new, Call(bob, 3, second))
        return cases
    a = fund("fund-alice", v1, alice, 22)
    b = fund("fund-bob", a, bob, 12)
    stored = accept("alice-deposit", b, Call(alice, 2, first, 20))
    both = accept("bob-deposit", stored, Call(bob, 2, first, 10))
    v2 = accept("deploy-second", both, publish(developer, second))
    require(first.id != second.id, "immutable identity")
    check_balance(v2, alice, first, 1, 20)
    check_balance(v2, bob, first, 1, 10)
    check_balance(v2, bob, second, 1, 0)
    migrate = Call(bob, 4, first, target=second)
    moved = accept("bob-consents", v2, migrate)
    check_balance(moved, bob, first, 0, 0)
    check_balance(moved, bob, second, 0, 10)
    check_balance(moved, alice, first, 1, 20)
    stayed = accept("alice-stays", moved, Call(alice, 3, first))
    check_balance(stayed, alice, first, 21, 0)
    paid = accept("bob-exits", stayed, Call(bob, 3, second))
    check_balance(paid, bob, second, 10, 0)
    use_again = accept("first-still-open", paid, Call(alice, 2, first, 20))
    check_balance(use_again, alice, first, 0, 20)
    accept("empty-wallet-exit", use_again, Call(alice, 3, first))
    v2_open = accept("second-deposit", paid, Call(developer, 2, second, 30))
    accept("second-withdraw", v2_open, Call(developer, 3, second))
    failed = accept("migration-rollback", v2, Call(alice, 4, first, target=second), receipts=[[1, 1]])
    check_balance(failed, alice, first, 0, 20)
    check_balance(failed, alice, second, 0, 0)
    accept("exit-after-rollback", failed, Call(alice, 3, first))
    accept("unsupported-deposit", paid, Call(alice, 2, second, 20), receipts=[[1, 1]])
    reject("migration-replay", moved, moved, "parent")
    forged = Call(other, 4, first, target=second, owner=public(bob))
    reject("forged-consent", v2, produce(v2, [forged], transition=lambda _, s: execute(migrate, s)))
    reject("wrong-destination", v2, flip(moved.packet(), 4+HEADER.size+97), "signature")
    diverted = replace(migrate, target=genesis)
    redirected = produce(v2, [diverted], transition=lambda _, s: (s._replace(
        wallet=0, fees=s.fees+1, escrow=0, destination=10), 0, 1))
    offset = 4 + HEADER.size + MESSAGE.size
    stolen = moved.packet()[offset:offset+64]
    reject("reused-consent", v2, redirected.packet()[:offset] + stolen + redirected.packet()[offset+64:],
           "signature")
    reject("false-rollback", v2, produce(v2, [migrate], transition=lambda _, s: (
        s._replace(wallet=0, fees=s.fees+1), 1, 1)))
    reject("second-payout", paid, produce(paid, [Call(bob, 3, second)],
                                          transition=lambda _, s: (s, 0, 0)))
    reject("withdrawal-refused", moved, produce(moved, [Call(alice, 3, first)],
                                               transition=lambda _, s: (s, 1, 0)))

    def pretend_deploy(_, s):
        return s._replace(wallet=s.wallet-1, fees=s.fees+1, registered=1), 0, 1

    def forged_deployment(prev, key, app, entry=1):
        return produce(prev, [Call(key, entry, app)], transition=pretend_deploy)

    reject("publisher-replaces", v1, forged_deployment(v1, developer, first))
    reject("publisher-closes", v1, produce(v1, [Call(developer, 6, first)],
                                           transition=lambda _, s: (s._replace(registered=0), 0, 0)))
    funded_other = fund("fund-second-developer", d, other, 10)
    reject("takeover", funded_other, forged_deployment(funded_other, other, first))
    reject("close-and-reuse", v1, produce(v1, [publish(developer, first)],
           transition=lambda _, s: (s._replace(registered=0, wallet=98, fees=2), 0, 1)))
    reject("duplicate-in-pair", d, produce(d, [publish(developer, first)]*2, transition=pretend_deploy))
    reject("inflate-supply", g, produce(g, [Call(BANK, 0, owner=public(developer), amount=100)],
           transition=lambda _, s: (s._replace(wallet=101, pool=s.pool-100), 0, 0)))
    different = Program(public(other), first.code)
    other_block = accept("independent-publisher", funded_other, publish(other, different))
    reused = evidence(other_block.body, [(first.certificate(), b"")])
    reject("cross-publisher-proof", funded_other, replace(other_block, evidence=reused))
    reject("old-version-proof", both, replace(v2, evidence=evidence(v2.body, [(first.certificate(), b"")])))
    reject("unrelated-proof", both, replace(v2, evidence=evidence(v2.body, [(genesis.certificate(), b"")])))
    reject("swapped-block-proof", both, replace(v2, evidence=v1.evidence))
    reject("code-swap", d, v1.packet().replace(first.package, second.package, 1), "program identity")
    reject("source-swap", d, forged_deployment(d, developer, replace(first, text=source(second.code))),
           "source")
    injected = source(first.code) + b"\naxiom unchecked : False\n"
    try:
        build(injected)
    except ValueError as exc:
        require(str(exc) == "source", "compiler rejection")
    else:
        raise AssertionError("extra declaration")
    reject("extra-declaration", d, forged_deployment(d, developer, replace(first, text=injected)),
           "source")
    reject("unknown-dependency", d, forged_deployment(d, developer, replace(first, dependencies=b"x")),
           "dependency")
    reject("unregistered-program", d, produce(d, [Call(developer, 2, first, 10)],
        transition=lambda _, s: (s._replace(wallet=89, escrow=10, fees=1), 0, 1)))
    reject("unregistered-destination", both, produce(both, [migrate], transition=lambda _, s: (
        s._replace(wallet=0, escrow=0, destination=10, fees=s.fees+1), 0, 1)))
    reject("mismatched-prestate", d, flip(v1.packet(), 4+HEADER.size+MESSAGE.size+64
                                         + len(first.package)+7), "parent opening")
    reject("bad-parent-root", d, flip(v1.packet(), 4+HEADER.size-34), "parent")
    reject("no-genesis-proof", None, replace(g, evidence=b""), "proof size")
    reject("genesis-wrong-proof", None, replace(g, evidence=evidence(g.body, [(first.certificate(), b"")])))
    reject("late-genesis", d, produce(d, [Call(BANK, 5, genesis)], transition=lambda _, s: (s, 0, 0)), "genesis only")
    reject("bad-activation", d, produce(d, [publish(developer, first)],
                                       transition=lambda _, s: (s, 0, 0)))
    reject("trailing-term", d, v1.packet()+b"R")
    reject("truncated", d, v1.packet()[:30], "truncated")
    reject("format-version", d, flip(v1.packet(), 7), "version")

    bank_funded = fund("fund-genesis-publisher", g, BANK, 100)
    for prefix, key, prev in (("genesis-key", BANK, bank_funded), ("fresh-key", developer, d)):
        def program(code):
            return Program(public(key), bytes(code))

        for label, tags in [("refuse-exit", [1, 0, 3]), ("handover", [1, 4, 3]),
                            ("wrapper-spend", [1, 2, 5]), ("mint", [6, 2, 3]),
                            ("burn", [7, 2, 3]), ("loader", [8, 2, 3]),
                            ("intrinsic", [255, 2, 3]), ("no-label", [1, 0, 0])]:
            reject(f"{prefix}-{label}", prev, forged_deployment(prev, key, program(tags+[10])))

        for count in (1, 7, 8):
            app = program(compiled(bytes([1, 2, 3, *range(1, count+1)])))
            trial = accept(f"{prefix}-sizes-{count}", prev, publish(key, app))
            require(len(app.certificate()) == 36+count, "certificate size")
            bad = app.certificate()[:-1] + b"\x00"
            reject(f"{prefix}-broken-{count}", prev,
                   replace(trial, evidence=evidence(trial.body, [(bad, b"")])))
            unsafe = program([1, 2, 3, *range(1, count), 0])
            reject(f"{prefix}-invalid-{count}", prev, forged_deployment(prev, key, unsafe))
        for count in (0, 9):
            app = program([1, 2, 3, *range(1, count+1)])
            reject(f"{prefix}-size-{count}", prev, forged_deployment(prev, key, app), "executable size")
            reject(f"{prefix}-term-{count}", prev,
                   replace(trial, evidence=evidence(trial.body, [(app.certificate(), b"")])))
        top = program(compiled(bytes([1, 2, 3, *range(10, 18)])))
        for count in (7, 8):
            app = program(compiled(bytes([1, 2, 3, *range(1, count+1)])))
            pair = accept(f"{prefix}-pair-{count}", prev, publish(key, app), publish(key, top))
            require(len(pair.evidence) == 119+count, "pair limit")
            reject(f"{prefix}-pair-invalid-{count}", prev,
                   replace(pair, evidence=flip(pair.evidence, len(pair.evidence)-3)))
        reject(f"{prefix}-pair-over", prev, pair.packet()+b"R", "proof size")
        over = program([1, 2, 3, *range(1, 10)])
        extra = evidence(pair.body, [(over.certificate(), b""), (top.certificate(), b"")])
        reject(f"{prefix}-pair-extra-amount", prev, replace(pair, evidence=extra), "proof size")
        reject(f"{prefix}-three", prev, produce(prev, [publish(key, app), publish(key, top),
               publish(key, program([1, 2, 3, 77]))], transition=pretend_deploy), "proof size")
        reject(f"{prefix}-row-limit", prev, flip(pair.packet(), 4+HEADER.size-1), "row count")
    return cases


if __name__ == "__main__":
    print(json.dumps(dict(cases=scenarios(list(map(Path, sys.argv[1:]))),
                          producer_peak_kib=getrusage(RUSAGE_SELF).ru_maxrss)))
