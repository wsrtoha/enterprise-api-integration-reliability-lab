"""The frozen acceptance oracle: 119 cases, run against the real program, bytes compared exactly."""
import hashlib
import unittest

from support import ORACLE, load_oracle, run_cli, stdin_of

ORACLE_SHA256 = "0315e908b55a171fee3c2583c0b013543228f22588fc10cde14e95a21b89f1c3"


class OracleTests(unittest.TestCase):
    def test_oracle_file_is_the_frozen_bytes(self):
        self.assertEqual(hashlib.sha256(ORACLE.read_bytes()).hexdigest(), ORACLE_SHA256)
        cases = load_oracle()
        self.assertEqual([c["id"] for c in cases], ["T%02d" % n for n in range(1, 120)])
        for case in cases:
            self.assertEqual(sorted(case), ["args", "exit", "id", "stderr", "stdin_bytes", "stdout"])
            self.assertEqual(case["stderr"], "")
            stdin_of(case)
        for bad in ([True], [256], [-1], [1.0], "abc", [None]):
            with self.assertRaises(ValueError):
                stdin_of({"stdin_bytes": bad})

    def test_every_oracle_case(self):
        for case in load_oracle():
            with self.subTest(case=case["id"]):
                code, out, err = run_cli(case["args"], stdin_of(case))
                self.assertEqual(out, case["stdout"].encode("ascii"))
                self.assertEqual(err, b"")
                self.assertEqual(code, case["exit"])


if __name__ == "__main__":
    unittest.main()
