import csv
import io
from types import SimpleNamespace
import unittest

from run import measure, parse, summary


class BenchmarkTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(summary(range(1000, 0, -1)),
                         dict(count=1000, p50=500, p99=990, p999=999, max=1000))
        self.assertNotIn("p99", summary(range(99)))
        self.assertNotIn("p999", summary(range(999)))

    def test_early_rejection_has_no_kernel_sample(self):
        self.assertEqual(parse(b"reject 20 19 skipped\n", "reject"), (19, None, 20))
        self.assertEqual(summary([None, None]), {"count": 0})
        self.assertEqual(parse(b"reject 20 15 5\r\n", "reject"), (15, 5, 20))

    def test_bad_response_aborts_measurement(self):
        for line in (b"", b"reject 10 4 6\n", b"accept 10 4 skipped\n",
                     b"accept 10 4 7\n", b"accept 10 4 6", b"accept 10 4 6 extra\n"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse(line, "accept")
        with self.assertRaises(ValueError):
            parse(b"accept 10 4 6\n", "reject")

    def test_warmup_recorded_but_excluded(self):
        case = dict(name="transfer", expected="accept")
        report = dict(rounds=1, warmup=1, cases=[case])
        replies = b"accept 200 80 120\naccept 10 4 6\n"
        proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(replies))
        raw = io.StringIO()
        samples = measure(proc, [b"input\n"], report, csv.writer(raw))
        self.assertEqual(proc.stdin.getvalue(), b"input\ninput\n")
        self.assertEqual([row[0] for row in csv.reader(raw.getvalue().splitlines())], ["-1", "0"])
        self.assertEqual([row[:3] for row in samples["transfer"]], [(4, 6, 10)])


if __name__ == "__main__":
    unittest.main()
