"""Produce public test inputs and reference answers. Only the request bytes enter the sandbox."""

import json
from pathlib import Path
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from producer import (
    STAKE, encode_frontier, encode_proof, frontier, key, payload, produce, public,
    sign, tree, tx, view,
)
from wire import ENTRY, HEADER, LIMIT, MESSAGE, ZERO, Cell, keys, request


def require(ok, name):
    if not ok:
        raise AssertionError(name)


def flip(data, i):
    return data[:i] + bytes([data[i] ^ 1]) + data[i+1:]


def claim(prev, calls, state, receipts, touched=None):
    # Give a false claim valid signatures, a matching post-root and its own term.
    slot = prev.tip.slot + 1
    if touched is None:
        touched = keys(m for _, m in calls)
    body = payload(slot, prev.tip, tree(state)[-1][0], view(prev.state, touched),
                   sign(slot, prev.tip, calls), receipts, view(state, touched))
    witness = encode_frontier(frontier(tree(prev.state), touched))
    return body + witness + encode_proof("direct", body, [])


def cases(directory):
    index = {}

    def save(name, previous, packet, expected, metrics=None):
        require(name not in index, name)
        tip = previous.tip if previous else None
        (directory / f"{name}.bin").write_bytes(request(tip, packet))
        index[name] = dict(expected=expected, producer=metrics)

    def accept(name, prev, calls, balances, codes):
        first = None
        for mode in (("direct", "reuse") if prev else ("genesis",)):
            b = produce(prev, calls, mode)
            s = b.state
            require([r[0] for r in b.receipts] == codes and len(codes) == len(calls), name)
            require(all(s[k].value == v for k, v in balances.items()), name)
            require(s[4] == STAKE and sum(a.value for a in s.values() if a.kind == 1) == 1_000_130, name)
            require(s[0].value == (prev.state[0].value + len(calls) if prev else 5), name)
            require(first is None or (first.subject == b.subject and first.witness == b.witness), name)
            first = b
            expected = dict(verdict="accept", slot=b.tip.slot, block=b.tip.block.hex(),
                            root=b.tip.root.hex(), receipts=b.receipts, proof_bytes=len(b.proof),
                            frontier_bytes=len(b.witness))
            save(f"{name}-{mode}", prev, b.packet(), expected, b.metrics)
        return b

    def reject(name, prev, packet, reason="kernel"):
        save(name, prev, packet, dict(verdict="reject", reason=reason))

    g = accept("start", None, [], {0: 5, 1: 1_000_000, 2: 254, 4: 100, 5: 100, 6: 25}, [])
    require(g.tip.root.hex() == "b5c8f30fc0506edb60f91151fbcf83e3bbd756f49d370440543b5817ee627440",
            "genesis root")
    inflated = dict(g.state)
    inflated[1] = inflated[1]._replace(value=1_000_001)
    body = payload(0, (0, ZERO, ZERO), tree(inflated)[-1][0], [], [], [], view(inflated, range(7)))
    reject("inflated-genesis", None, body + encode_proof("genesis", body, []))
    empty = accept("empty", g, [], {}, [])
    require(empty.tip.root == g.tip.root, "empty root")
    pay = [tx(key(2), 5, 6, 40)]
    paid = accept("payment", g, pay, {0: 6, 5: 59, 6: 65}, [0])
    failed = accept("overdraft", paid, [tx(key(2), 5, 6, 80)], {0: 7, 5: 58, 6: 65}, [1])
    calls = [tx(key(1), 1, 5, 10), tx(key(2), 5, 6, 12)]
    left = accept("left", g, calls, {1: 999989, 5: 97, 6: 37}, [0, 0])
    right = accept("right", g, calls[::-1], {1: 999989, 5: 97, 6: 37}, [0, 0])
    require(left.tip.root == right.tip.root and left.tip.block != right.tip.block, "fork")
    reject("right-term", g, left.subject + left.witness + right.proof)
    reject("left-term", g, right.subject + right.witness + left.proof)
    reject("wrong-intermediate", g, left.subject + left.witness + flip(left.proof, len(left.proof)-3))
    other = accept("other-recipient", g, [tx(key(2), 5, 1, 40)], {1: 1000040, 5: 59}, [0])
    reject("redirect", g, other.subject + other.witness + paid.proof)

    a, b = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    fund = [tx(key(1), 1, 100, 100, 1, public(a))]
    one = accept("fund-first", failed, fund, {1: 999899, 100: 100}, [0])
    two = accept("fund-second", one, [tx(key(1), 1, 49152, 25, 1, public(b))],
                 {1: 999873, 49152: 25}, [0])
    sent = accept("fresh-transfer", two, [tx(a, 100, 49152, 40)], {100: 59, 49152: 65}, [0])
    temp = accept("open", sent, [tx(a, 100, 65535, 20, 1, public(a))], {100: 38, 65535: 20}, [0])
    closed = accept("refund", temp, [tx(a, 65535, 100, 0, 2)], {100: 57}, [0])
    require(65535 not in closed.state, "account deletion")
    reopened = accept("reopen", closed, [tx(b, 49152, 65535, 2, 1, public(b))],
                      {49152: 62, 65535: 2}, [0])
    counter = [tx(a, 100, 2, 1, 3), tx(a, 100, 2, 1, 3, nonce=1)]
    counted = accept("overflow", reopened, counter, {100: 55, 2: 255}, [0, 2])
    dry = accept("drain", counted, [tx(key(1), 1, 49152, 999872)],
                 {1: 0, 49152: 999934}, [0])

    no_funds = [tx(key(1), 1, 5, 1)]
    reject("depleted", dry, claim(dry, no_funds, dry.state, [[1, 0]]))
    reject("duplicate", reopened, claim(reopened, counter[:1] * 2, counted.state, counted.receipts))
    reject("missing-approval", reopened, claim(reopened, counter, counted.state, counted.receipts,
                                              [0, 2, 100]), "access set")
    reject("false-success", reopened, claim(reopened, counter, counted.state, [[0, 1], [0, 1]]))
    reject("missing-absence", failed, claim(failed, fund, one.state, one.receipts, [0, 1]), "access set")
    overwrite = dict(one.state)
    overwrite[0] = Cell(1, ZERO, one.state[0].value + 1)
    overwrite[1] = one.state[1]._replace(value=999798)
    overwrite[100] = Cell(1, public(b), 200)
    replace_owner = [tx(key(1), 1, 100, 100, 1, public(b))]
    reject("overwrite", one, claim(one, replace_owner, overwrite, one.receipts))
    diverted = dict(closed.state)
    diverted[100] = temp.state[100]
    diverted[49152] = temp.state[49152]._replace(value=84)
    reject("foreign-refund", temp, claim(temp, [tx(a, 65535, 49152, 0, 2)], diverted, closed.receipts))
    reject("wrong-key", g, claim(g, [tx(key(3), 5, 6, 40)], paid.state, paid.receipts))
    stake = dict(g.state)
    stake.update({0: paid.state[0], 5: paid.state[5], 4: STAKE._replace(value=140)})
    reject("stake-deposit", g, claim(g, [tx(key(2), 5, 4, 40)], stake, [[0, 1]]))
    reject("forged-fee", g, claim(g, pay, paid.state, [[0, 0]]))
    reject("forged-status", g, claim(g, pay, paid.state, [[1, 1]]))
    shifted = paid.state.copy()
    shifted[5] = shifted[5]._replace(value=60)
    shifted[6] = shifted[6]._replace(value=64)
    reject("balanced-lie", g, claim(g, pay, shifted, paid.receipts))
    reject("wrong-anchor", empty, paid.packet(), "parent")
    reject("altered-post-root", g, flip(paid.packet(), HEADER.size-1), "state proof")
    reject("altered-read", g, flip(paid.packet(), HEADER.size + ENTRY.size), "state proof")
    reject("signature", g, flip(paid.packet(), HEADER.size+2+3*ENTRY.size+MESSAGE.size), "signature")
    reject("altered-frontier", g, flip(paid.packet(), len(paid.subject)+1), "state proof")
    reject("bad-tag", g, paid.subject + b"\xff" + paid.witness[1:] + paid.proof, "witness tag")
    reject("unproved-parent", None, paid.packet(), "genesis anchor")
    reject("bad-counter", reopened, flip(counted.packet(), HEADER.size + 3*ENTRY.size), "state proof")
    reject("no-proof", g, paid.subject + paid.witness, "term size")
    reject("unknown-rule", g, flip(paid.packet(), 3), "version")
    reject("unknown-term", g, paid.subject + paid.witness + b"axiom")
    reject("truncated-term", g, paid.packet()[:-1])
    reject("trailing", g, paid.packet() + b"R")
    reject("oversize", g, bytes(LIMIT+1), "packet size")
    reject("too-many-rows", g, paid.subject[:HEADER.size+1+3*ENTRY.size] + b"\x03", "row count")
    reject("term-limit", g, paid.packet() + bytes(2400), "term size")
    reject("view-limit", g, paid.subject[:HEADER.size] + b"\x08", "view size")
    return index


if __name__ == "__main__":
    print(json.dumps(cases(Path(sys.argv[1]))))
