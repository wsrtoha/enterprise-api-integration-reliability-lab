"""Strict JSON and Unicode handling, on the decoder and through the real program."""
import subprocess
import time
import unittest

from integration_lab import strictjson
from support import INVALID, ROOT, answer, command, document, environment, run_cli

VALID = document()
SYNCED = answer("SYNCED", requests=3, replica={"A": 1, "B": 2, "C": 1})


class JsonAndUnicode(unittest.TestCase):
    def test_escaped_key_names_decode_before_matching(self):
        raw = VALID.replace(b'"fault"', b'"f\\u0061ult"', 1).replace(b'"events"', b'"\\u0065vents"', 1)
        self.assertEqual(run_cli(["sync"], raw), (0, SYNCED, b""))

    def test_unpaired_surrogates_anywhere_are_invalid(self):
        for raw in (b'["\\ud800"]', b'{"\\udc00":1}', b'["\\ude00\\ud800"]', b'["a\\ud83d"]'):
            with self.assertRaises(strictjson.InvalidJSON, msg=raw):
                strictjson.decode(raw)
        self.assertEqual(strictjson.decode(b'["\\ud83d\\ude00"]'), ["\U0001f600"])
        self.assertEqual(run_cli(["sync"], VALID.replace(b'"none"', b'"\\udc00"')), (2, INVALID, b""))

    def test_json_whitespace_around_the_document_is_allowed(self):
        for padded in (b" \t\r\n" + VALID, VALID + b"\n", VALID + b" \t\r\n "):
            self.assertEqual(run_cli(["sync"], padded), (0, SYNCED, b""))
        for other in (b"\x0c" + VALID, VALID + b"\x0b", b"\xc2\xa0" + VALID):
            self.assertEqual(run_cli(["sync"], other), (2, INVALID, b""))

    def test_brackets_inside_strings_do_not_count_as_nesting(self):
        for raw in (b'["[[[[[[[["]', b'{"x":"\\"[[[[[[[[{{{{{{"}', b'[[[[[{"x":"\\\\[[[[[[[["}]]]]]'):
            self.assertIsNotNone(strictjson.decode(raw), raw)
        with self.assertRaises(strictjson.InvalidJSON):
            strictjson.decode(b'[[[[[[{"x":"]"}]]]]]]')

    def test_depth_six_parses_and_seven_is_refused_before_parsing(self):
        self.assertIsInstance(strictjson.decode(b"[[[[[[0]]]]]]"), list)
        with self.assertRaises(strictjson.InvalidJSON):
            strictjson.decode(b"[[[[[[[0]]]]]]]")
        self.assertEqual(run_cli(["sync"], b"[" * 4000), (2, INVALID, b""))

    def test_duplicate_keys_anywhere_are_invalid(self):
        for raw in (b'{"a":{"b":[{"c":1,"c":1}]}}', b'{"a":1,"\\u0061":1}', b'[[{"k":0,"k":0}]]'):
            with self.assertRaises(strictjson.InvalidJSON, msg=raw):
                strictjson.decode(raw)
        raw = document(events=[("E1", "A", 4)]).replace(b'"item":"A"', b'"item":"A","\\u0069tem":"A"', 1)
        self.assertEqual(run_cli(["sync"], raw), (2, INVALID, b""))

    def test_control_characters_and_nonstandard_numbers(self):
        self.assertEqual(run_cli(["sync"], VALID.replace(b'"none"', b'"no\x01ne"')), (2, INVALID, b""))
        for number in (b"+4", b"04", b".5", b"4.", b"0x4", b"1e", b"-", b"NaN", b"-Infinity"):
            raw = document(events=[("E1", "A", 4)]).replace(b'"rev":4', b'"rev":' + number, 1)
            self.assertEqual(run_cli(["sync"], raw), (2, INVALID, b""), number)

    def test_fragmented_input_gives_the_same_answer(self):
        proc = subprocess.Popen(command(["sync"]), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=ROOT, env=environment())
        try:
            for start in range(0, len(VALID), 5):
                proc.stdin.write(VALID[start:start + 5])
                proc.stdin.flush()
                time.sleep(0.002)
            proc.stdin.close()
            out, err = proc.stdout.read(), proc.stderr.read()
            code = proc.wait(timeout=20)
        finally:
            for stream in (proc.stdout, proc.stderr):
                stream.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual((code, out, err), (0, SYNCED, b""))


if __name__ == "__main__":
    unittest.main()
