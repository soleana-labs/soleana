import copy
import json
import tempfile
import unittest
from pathlib import Path

from compare import REFERENCE, ROOT, address_bits, check_inputs, compare, parse_result, version_id


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.replay = {"genesis": REFERENCE["genesis"], "banks": ["2" * 32] * 34}

    def test_virtual_address_width(self):
        for width in ("48", "57"):
            cpu = f"address sizes\t: 36 bits physical, {width} bits virtual"
            self.assertEqual(address_bits(cpu), width)
        for cpu in ("", "address sizes: 36 bits physical, 0 bits virtual"):
            with self.assertRaises(ValueError):
                address_bits(cpu)

    def test_pinned_files(self):
        check_inputs(ROOT)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Cargo.lock").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Cargo.lock"):
                check_inputs(root)

    def test_validator_provenance(self):
        base = REFERENCE["agave"]
        version = f"agave-validator {REFERENCE['version']} (src:{base[:8]}; feat:abcdef12, client:Agave)"
        self.assertEqual(version_id(version, base), "abcdef12")
        with self.assertRaises(ValueError):
            version_id(version, "0" * 40)

    def test_incomplete_or_ambiguous_replay(self):
        line = "test timing_and_recovery ... SOLEANA " + json.dumps(self.replay)
        self.assertEqual(parse_result(line), self.replay)
        short = {**self.replay, "banks": self.replay["banks"][:-1]}
        changed = {**self.replay, "genesis": "1" * 32}
        for output in ["", line + "\n" + line, "SOLEANA " + json.dumps(short),
                       "SOLEANA " + json.dumps(changed)]:
            with self.assertRaises(ValueError):
                parse_result(output)

    def test_divergence(self):
        baseline = {"feature_set": "abcdef12", "replay": self.replay, "revision": "a"}
        fork = copy.deepcopy(baseline)
        fork["revision"] = "b"
        compare(baseline, fork)
        with self.assertRaisesRegex(ValueError, "feature_set"):
            compare(baseline, {**fork, "feature_set": "abcdef34"})
        fork["replay"]["banks"][32] = "3" * 32
        with self.assertRaisesRegex(ValueError, "replay"):
            compare(baseline, fork)


if __name__ == "__main__":
    unittest.main()
