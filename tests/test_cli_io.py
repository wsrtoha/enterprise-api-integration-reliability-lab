"""Input limits, argument handling and input/output failures."""
import os
import subprocess
import tempfile
import time
import unittest

from integration_lab import boundedio, cli
from support import INVALID, USAGE, answer, document, command, environment, ROOT, run_cli

IO_ERROR = answer("IO_ERROR")


def wait_until_reading(pid, limit=10.0):
    """Wait until the child is blocked in read() on descriptor 0, so the interrupt cannot land during start-up.

    Uses /proc/PID/syscall where Linux exposes it (read is syscall 0 on x86-64 and 63 on arm64). Where it is
    not readable, the test falls back to a fixed one-second pause.
    """
    path = "/proc/%d/syscall" % pid
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            with open(path, encoding="ascii") as handle:
                parts = handle.read().split()
        except OSError:
            break
        if len(parts) >= 2 and parts[0] in ("0", "63") and parts[1] == "0x0":
            return
        time.sleep(0.01)
    time.sleep(1.0)


class RecordingReader:
    """Fake input that records every size requested."""

    def __init__(self, chunks, endless=False):
        self.chunks = list(chunks)
        self.endless = endless
        self.requests = []
        self.offset = 0

    def __call__(self, n):
        self.requests.append((self.offset, n))
        if self.chunks:
            chunk = self.chunks.pop(0)[:n]
        else:
            chunk = b"x" * n if self.endless else b""
        self.offset += len(chunk)
        return chunk


class BoundedRead(unittest.TestCase):
    def test_no_byte_past_4097_is_ever_requested(self):
        for chunks, endless in (([], True), ([b"a"] * 5000, False), ([b"b" * 4000, b"c" * 4000], False),
                                ([b"d" * 4097], False), ([b" " * 4096], False)):
            reader = RecordingReader(chunks, endless)
            try:
                data = boundedio.read_bounded(reader)
            except boundedio.InputTooLarge:
                data = None
            with self.subTest(chunks=len(chunks), endless=endless):
                self.assertTrue(all(n >= 1 and offset + n <= 4097 for offset, n in reader.requests))
                self.assertLessEqual(reader.offset, 4097)
                if data is not None:
                    self.assertLessEqual(len(data), 4096)

    def test_exactly_4096_bytes_is_read_completely_and_4097_is_refused(self):
        self.assertEqual(len(boundedio.read_bounded(RecordingReader([b"x" * 4096]))), 4096)
        with self.assertRaises(boundedio.InputTooLarge):
            boundedio.read_bounded(RecordingReader([b"x" * 2048, b"x" * 2049]))

    def test_wrong_arguments_never_touch_input(self):
        def refuse(_n):
            raise AssertionError("input was read")
        for args in ([], ["--help"], ["sync", "x"], ["run"], ["SYNC"], ["sync", ""], ["-B", "sync"], ["help"]):
            self.assertEqual(cli.decide(args, refuse), (2, USAGE))


class ChildProcessLimits(unittest.TestCase):
    def _popen(self, args, **kwargs):
        kwargs.setdefault("stdin", subprocess.PIPE)
        kwargs.setdefault("stdout", subprocess.PIPE)
        kwargs.setdefault("stderr", subprocess.PIPE)
        return subprocess.Popen(command(args), cwd=ROOT, env=environment(), **kwargs)

    def _finish(self, proc, timeout=20):
        try:
            out, err = proc.communicate(timeout=timeout)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        return proc.returncode, out, err

    def test_wrong_arguments_answer_with_input_left_open(self):
        proc = self._popen(["run"])
        try:
            code = proc.wait(timeout=20)
            out, err = proc.stdout.read(), proc.stderr.read()
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual((code, out, err), (2, USAGE, b""))

    def test_oversize_input_is_refused_without_waiting_for_end_of_input(self):
        proc = self._popen(["sync"])
        try:
            proc.stdin.write(b" " * 5000)
            proc.stdin.flush()
            code = proc.wait(timeout=20)
            out, err = proc.stdout.read(), proc.stderr.read()
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    stream.close()
                except BrokenPipeError:
                    pass
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual((code, out, err), (2, INVALID, b""))

    def test_failing_read_exits_3_with_io_error_on_stdout(self):
        read_end, fd = os.pipe()
        os.close(read_end)
        try:
            proc = self._popen(["sync"], stdin=fd)
            code, out, err = self._finish(proc)
        finally:
            os.close(fd)
        self.assertEqual((code, out, err), (3, IO_ERROR, b""))

    def test_failing_write_exits_3_and_writes_nothing_more(self):
        if not os.path.exists("/dev/full"):
            self.skipTest("no /dev/full on this platform")
        for args, stdin in ((["run"], b""), (["sync"], document()), (["sync"], b"[]")):
            with open("/dev/full", "wb") as full:
                proc = self._popen(args, stdin=subprocess.PIPE, stdout=full)
                code, _, err = self._finish_with_input(proc, stdin)
            self.assertEqual((code, err), (3, b""), (args, stdin))

    def test_early_closed_pipe_exits_3_without_traceback(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        try:
            proc = self._popen(["sync"], stdin=subprocess.PIPE, stdout=write_end)
        finally:
            os.close(write_end)
        code, _, err = self._finish_with_input(proc, b"[]")
        self.assertEqual((code, err), (3, b""))

    def test_both_outputs_failing_still_exits_3(self):
        if not os.path.exists("/dev/full"):
            self.skipTest("no /dev/full on this platform")
        with open("/dev/full", "wb") as full:
            proc = subprocess.run(command(["sync"]), input=b"[]", stdout=full, stderr=full, cwd=ROOT,
                                  env=environment(), timeout=20)
        self.assertEqual(proc.returncode, 3)

    def _finish_with_input(self, proc, data):
        try:
            _, err = proc.communicate(input=data, timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        return proc.returncode, None, err

    def test_interrupt_during_a_blocked_read_ends_quickly_and_quietly(self):
        proc = self._popen(["sync"])
        try:
            wait_until_reading(proc.pid)
            proc.send_signal(2)
            code = proc.wait(timeout=10)
            out, err = proc.stdout.read(), proc.stderr.read()
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertEqual((code, out, err), (130, b"", b""))


if __name__ == "__main__":
    unittest.main()
