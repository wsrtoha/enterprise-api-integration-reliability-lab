"""Regression tests for behavior that an audit found untested or wrong."""
import os
import subprocess
import time
import unittest

from integration_lab import httpwire, service as fixture, sync, transport
from support import ROOT, answer, command, document, environment

VALID = document()


class AuditRegressions(unittest.TestCase):
    def test_non_blocking_input_waits_for_data_instead_of_failing(self):
        # Carried from an earlier repository's audit: a non-blocking input pipe with no data yet must not make
        # the first read fail with EAGAIN. The program waits for the input instead of exiting 3.
        read_end, write_end = os.pipe()
        os.set_blocking(read_end, False)
        try:
            proc = subprocess.Popen(command(["sync"]), stdin=read_end, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, cwd=ROOT, env=environment())
        finally:
            os.close(read_end)
        try:
            time.sleep(0.3)
            os.write(write_end, VALID[:40])
            time.sleep(0.1)
            os.write(write_end, VALID[40:])
        except BrokenPipeError:
            pass
        finally:
            os.close(write_end)
        try:
            out, err = proc.communicate(timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual((proc.returncode, out, err), (0, answer("SYNCED", requests=3, replica={"A": 1, "B": 2, "C": 1}), b""))


if __name__ == "__main__":
    unittest.main()


class Audit15Regressions(unittest.TestCase):
    """Findings from the v0.1.0 author audit. Each test failed on the tree before its fix."""

    def test_an_event_reply_with_the_wrong_body_fails_closed(self):
        for status, body in ((201, b'"x"'), (201, b'{"result":"conflict"}'), (201, b"[1,2"), (200, b'{"result":"created"}'),
                             (201, b'{"result":"created","x":1}')):
            class Wrong(fixture.FixtureService):
                def handle(self, raw):
                    if raw.startswith(b"POST"):
                        return httpwire.response(status, body)
                    return super().handle(raw)

            with self.assertRaises(transport.TransportError, msg=(status, body)):
                sync.run("operator", "none", (("E1", "A", 4),), service=Wrong("none"))

    def test_a_cursor_of_the_wrong_type_is_a_schema_error(self):
        for target, body in (("/items", b'{"items":[{"item":"A","rev":1},{"item":"B","rev":2}],"next":["p2"]}'),
                             ("/items?cursor=p2", b'{"items":[{"item":"C","rev":1}],"next":2}'),
                             ("/items?cursor=p2", b'{"items":[{"item":"C","rev":1}],"next":false}')):
            result = sync.run("operator", "none", (), service=Scripted(target, body))
            self.assertEqual(result["status"], "SCHEMA_ERROR", body)

    def test_status_retry_applies_only_to_the_two_page_reads(self):
        for target in (b"POST /events", b"GET /snapshot"):
            for status in (429, 503):
                class Busy(fixture.FixtureService):
                    hit = False

                    def handle(self, raw):
                        if raw.startswith(target) and not Busy.hit:
                            Busy.hit = True
                            return httpwire.response(status)
                        return super().handle(raw)

                rec = Recorder()
                with self.assertRaises(transport.TransportError, msg=(target, status)):
                    sync.run("operator", "none", (("E1", "A", 4),), observer=rec, service=Busy("none"))
                self.assertEqual(sum(r.startswith(target) for r, _ in rec.exchanges), 1, (target, status))


class Scripted(fixture.FixtureService):
    def __init__(self, target, body):
        super().__init__("none")
        self.target, self.body = target, body

    def handle(self, raw):
        if raw.split(b" ", 2)[1].decode() == self.target:
            return httpwire.response(200, self.body)
        return super().handle(raw)


class Recorder:
    def __init__(self):
        self.exchanges = []

    def __call__(self, phase, request, reply, state):
        if phase == "received":
            self.exchanges.append((request, reply))
