"""The closed input schema: the whole document is validated before any exchange."""
import json
import subprocess
import sys
import unittest

from integration_lab import schema, strictjson
from support import INVALID, ROOT, answer, document, environment, run_cli

COUNT_SOCKETS = r"""
import os, runpy, sys
count = [0]
def hook(event, args):
    if event == "socket.__new__":
        count[0] += 1
sys.addaudithook(hook)
sys.argv = ["integration_lab", "sync"]
try:
    runpy.run_module("integration_lab", run_name="__main__", alter_sys=True)
finally:
    os.write(2, b"sockets=%d" % count[0])
"""


class Schema(unittest.TestCase):
    def test_invalid_input_opens_no_socket(self):
        for raw in (b'{"events":[],"fault":"none","profile":"root"}', document(events=[("E9", "A", 1)]),
                    document(events=[("E1", "A", 1)] * 9), b"{}"):
            proc = subprocess.run([sys.executable, "-B", "-c", COUNT_SOCKETS], input=raw, capture_output=True,
                                  cwd=ROOT, env=environment(), timeout=20)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (2, INVALID, b"sockets=0"), raw)
        proc = subprocess.run([sys.executable, "-B", "-c", COUNT_SOCKETS], input=document(), capture_output=True,
                              cwd=ROOT, env=environment(), timeout=20)
        self.assertEqual(proc.stderr, b"sockets=6")

    def test_an_invalid_last_event_rejects_everything(self):
        good = [("E1", "A", 4), ("E2", "B", 5)]
        for last in ('{"id":"E3","item":"D","rev":1}', '{"id":"E3","item":"A","rev":10}', '{"id":"E3","item":"A"}',
                     '{"id":"E3","item":"A","rev":1,"x":0}', "null", '"E3"'):
            head = document(events=good).decode()
            raw = head.replace("]", "," + last + "]", 1).encode()
            self.assertEqual(run_cli(["sync"], raw), (2, INVALID, b""), last)

    def test_repeated_event_ids_are_valid_input(self):
        out = run_cli(["sync"], document(events=[("E3", "C", 5), ("E3", "C", 5)]))
        self.assertEqual(out, (0, answer("SYNCED", requests=5, duplicates=1, replica={"A": 1, "B": 2, "C": 5}), b""))

    def test_limits_zero_and_eight_events(self):
        self.assertEqual(run_cli(["sync"], document())[0], 0)
        eight = [("E%d" % n, "ABC"[n % 3], n) for n in range(1, 9)]
        self.assertEqual(run_cli(["sync"], document(events=eight))[0], 0)
        self.assertEqual(run_cli(["sync"], document(events=eight + [("E1", "A", 1)])), (2, INVALID, b""))

    def test_numbers_are_never_coerced(self):
        for text in ("4.0", "4e0", "true", "-0", "0", "10", '"4"', "9" * 300):
            raw = ('{"events":[{"id":"E1","item":"A","rev":%s}],"fault":"none","profile":"operator"}' % text).encode()
            self.assertEqual(run_cli(["sync"], raw), (2, INVALID, b""), text)

    def test_long_digit_strings_are_rejected_without_conversion(self):
        # Python's int() refuses more than 4300 digits with ValueError; the schema must refuse first.
        with self.assertRaises(schema.InvalidInput):
            schema.document({"profile": "operator", "fault": "none",
                             "events": [{"id": "E1", "item": "A", "rev": strictjson.JsonInt("9" * 5000)}]})


if __name__ == "__main__":
    unittest.main()
