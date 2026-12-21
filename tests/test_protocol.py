"""Transport, trust boundary, pagination, retry, event delivery and reconciliation, checked in process with an
observer on the real socket-pair exchanges. Every expectation is written out by hand."""
import itertools
import json
import os
import socket
import unittest
from unittest import mock

from integration_lab import httpwire, identity, service as fixture, sync, transport

OPERATOR_GET = (b"GET /items HTTP/1.1\r\nHost: lab.invalid\r\nX-Lab-Profile: operator\r\nContent-Length: 0\r\n"
                b"Connection: close\r\n\r\n")


class Recorder:
    """Collects (request bytes, reply bytes) per exchange and the receiver state seen before each reply."""

    def __init__(self):
        self.exchanges = []
        self.served = []

    def __call__(self, phase, request, reply, state):
        if phase == "served":
            self.served.append((request, reply, state))
        else:
            self.exchanges.append((request, reply))

    def lines(self):
        out = []
        for request, reply in self.exchanges:
            first = request.split(b"\r\n", 1)[0].decode()
            status = reply.split(b" ", 2)[1].decode() if reply else "no reply"
            out.append("%s -> %s" % (first, status))
        return out


def open_fds():
    return len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else None


class LocalHttp(unittest.TestCase):
    def test_real_http_bytes_on_each_exchange(self):
        rec = Recorder()
        result = sync.run("operator", "none", (("E1", "A", 4),), observer=rec)
        self.assertEqual(result["status"], "SYNCED")
        self.assertEqual(rec.lines(), ["GET /items HTTP/1.1 -> 200", "GET /items?cursor=p2 HTTP/1.1 -> 200",
                                       "POST /events HTTP/1.1 -> 201", "GET /snapshot HTTP/1.1 -> 200"])
        self.assertEqual(rec.exchanges[0][0], OPERATOR_GET)
        self.assertEqual(rec.exchanges[2][0], b"POST /events HTTP/1.1\r\nHost: lab.invalid\r\nX-Lab-Profile: operator\r\n"
                                              b"Content-Length: 30\r\nConnection: close\r\n\r\n"
                                              b'{"id":"E1","item":"A","rev":4}')
        first_reply = rec.exchanges[0][1]
        self.assertEqual(first_reply, b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 65\r\n"
                                      b"Connection: close\r\n\r\n"
                                      b'{"items":[{"item":"A","rev":1},{"item":"B","rev":2}],"next":"p2"}')

    def test_sockets_are_closed_on_success_and_failure(self):
        before = open_fds()
        if before is None:
            self.skipTest("no /proc/self/fd on this platform")
        for fault in ("none", "lost_ack", "outage", "broken_page", "loop", "drift"):
            sync.run("operator", fault, (("E1", "A", 4),))
        sync.run("expired", "none", ())
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", (), service=Exploding())
        self.assertEqual(open_fds(), before)

    def test_an_oversize_reply_fails_closed(self):
        body = b'{"items":[],"next":"' + b"x" * 4100 + b'"}'
        raw = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
               % len(body)) + body
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", (), service=Scripted("/items", raw=raw))

    def test_both_ends_get_the_deadline_and_are_closed(self):
        made = []
        real = transport.socket.socketpair

        def recording(*args):
            pair = real(*args)
            made.extend(pair)
            return pair

        with mock.patch.object(transport.socket, "socketpair", recording):
            sync.run("operator", "none", ())
        self.assertEqual(len(made), 6)
        self.assertTrue(all(s.family == socket.AF_UNIX for s in made))
        self.assertTrue(all(s.fileno() == -1 for s in made))
        self.assertEqual({s.gettimeout() for s in made}, {5.0})
        self.assertEqual(transport.DEADLINE, 5.0)

    def test_the_run_never_exceeds_twelve_exchanges(self):
        class DropsFirstReply(fixture.FixtureService):
            def handle(self, raw):
                reply = super().handle(raw)
                if raw.startswith(b"POST") and httpwire.parse_response(reply)[0] == 201:
                    return None
                return reply

        rec = Recorder()
        events = tuple(("E%d" % n, "ABC"[n % 3], n) for n in range(1, 9))
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", events, observer=rec, service=DropsFirstReply("none"))
        self.assertEqual(len(rec.exchanges), 12)

    def test_a_second_lost_reply_is_not_retried(self):
        class DropsEveryPostReply(fixture.FixtureService):
            def handle(self, raw):
                reply = super().handle(raw)
                return None if raw.startswith(b"POST") else reply

        rec = Recorder()
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", (("E1", "A", 4),), observer=rec, service=DropsEveryPostReply("none"))
        self.assertEqual([line.split(" HTTP")[0] for line in rec.lines()],
                         ["GET /items", "GET /items?cursor=p2", "POST /events", "POST /events"])

    def test_retries_never_sleep(self):
        with mock.patch("time.sleep", side_effect=AssertionError("slept")):
            for fault in ("limited", "busy", "outage", "lost_ack"):
                sync.run("operator", fault, (("E1", "A", 4),))

    def test_a_dropped_reply_on_a_read_is_not_retried(self):
        rec = Recorder()
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", (), observer=rec, service=Silent())
        self.assertEqual(len(rec.exchanges), 1)


class Exploding:
    def handle(self, raw):
        raise RuntimeError("fixture bug")

    def snapshot_state(self):
        return {}


class Silent:
    def handle(self, raw):
        return None

    def snapshot_state(self):
        return {}


class Scripted(fixture.FixtureService):
    """The real fixture with one reply replaced by hand-written bytes or JSON."""

    def __init__(self, target, body=None, raw=None, fault="none"):
        super().__init__(fault)
        self.target, self.body, self.raw = target, body, raw

    def handle(self, raw):
        method, target, profile, body = httpwire.parse_request(raw)
        if target == self.target:
            if self.raw is not None:
                return self.raw
            return httpwire.response(200, self.body)
        return super().handle(raw)


class TrustBoundary(unittest.TestCase):
    def refuse(self, raw):
        service = fixture.FixtureService("none")
        self.assertEqual(httpwire.parse_response(service.handle(raw))[0], 400, raw)
        self.assertEqual(service.ledger, {})

    def test_unknown_method_route_header_and_length_are_refused(self):
        self.refuse(OPERATOR_GET.replace(b"GET", b"PUT", 1))
        self.refuse(OPERATOR_GET.replace(b"/items", b"/admin", 1))
        self.refuse(OPERATOR_GET.replace(b"/items", b"/items?cursor=p3", 1))
        self.refuse(OPERATOR_GET.replace(b"lab.invalid", b"example.org", 1))
        self.refuse(OPERATOR_GET.replace(b"Content-Length: 0", b"Content-Length: 5", 1))
        self.refuse(OPERATOR_GET.replace(b"Content-Length: 0", b"Content-Length: -1", 1))
        self.refuse(OPERATOR_GET.replace(b"Content-Length: 0", b"Content-Length: 00", 1))
        self.refuse(OPERATOR_GET.replace(b"Connection: close\r\n", b"Connection: close\r\nCookie: a=b\r\n", 1))
        self.refuse(OPERATOR_GET.replace(b"HTTP/1.1", b"HTTP/1.0", 1))
        self.refuse(OPERATOR_GET[:-2])
        self.refuse(OPERATOR_GET + b"x")
        self.refuse(OPERATOR_GET[:-4] + b"\r\nX-Pad: " + b"a" * 4100 + b"\r\n\r\n")
        self.refuse(OPERATOR_GET.replace(b"Connection: close", b"Transfer-Encoding: chunked", 1))

    def test_an_unknown_profile_is_never_trusted(self):
        service = fixture.FixtureService("none")
        for label in (b"root", b"Operator", b"operator "):
            raw = OPERATOR_GET.replace(b"operator", label, 1)
            status = httpwire.parse_response(service.handle(raw))[0]
            self.assertIn(status, (400, 401), label)

    def test_identity_is_checked_before_any_mutation(self):
        body = b'{"id":"E1","item":"A","rev":4}'
        for profile, expected in (("expired", 401), ("revoked", 401), ("foreign", 401), ("wrong_audience", 401),
                                  ("reader", 403), ("operator", 201)):
            service = fixture.FixtureService("none")
            raw = httpwire.request("POST", "/events", profile, body)
            self.assertEqual(httpwire.parse_response(service.handle(raw))[0], expected, profile)
            self.assertEqual(service.ledger, {} if expected != 201 else {"E1": ("A", 4)}, profile)
            self.assertEqual(service.source["A"], 4 if expected == 201 else 1, profile)

    def test_identity_records_differ_from_operator_only_in_the_named_condition(self):
        base = dict(identity.IDENTITIES["operator"])
        changed = {name: {k for k in base if identity.IDENTITIES[name][k] != base[k]}
                   for name in identity.IDENTITIES if name != "operator"}
        self.assertEqual(changed, {"reader": {"subject", "scopes"}, "expired": {"expires_at"}, "revoked": {"revoked"},
                                   "foreign": {"issuer"}, "wrong_audience": {"audience"}})
        self.assertEqual(identity.authorize("nobody", identity.READ), 401)

    def test_expiry_at_exactly_the_logical_instant_is_refused(self):
        operator = identity.IDENTITIES["operator"]
        for expires_at, expected in ((identity.LOGICAL_NOW - 1, 401), (identity.LOGICAL_NOW, 401),
                                     (identity.LOGICAL_NOW + 1, None)):
            records = {"operator": dict(operator, expires_at=expires_at)}
            with mock.patch.object(identity, "IDENTITIES", records):
                self.assertEqual(identity.authorize("operator", identity.READ), expected, expires_at)

    def test_unexpected_reply_shapes_fail_closed(self):
        for raw in (b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
                    b"HTTP/1.1 302 Found\r\nLocation: /x\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 9\r\nConnection: close\r\n\r\n{}",
                    b"garbage"):
            with self.assertRaises(transport.TransportError, msg=raw):
                sync.run("operator", "none", (), service=Scripted("/items", raw=raw))


class ResponseRules(unittest.TestCase):
    """Each rule of the response subset, broken alone on an otherwise valid reply."""

    BODY = b'{"items":[{"item":"A","rev":1},{"item":"B","rev":2}],"next":"p2"}'

    def reply(self, headers, body=None):
        body = self.BODY if body is None else body
        return b"HTTP/1.1 200 OK\r\n" + b"".join(h + b"\r\n" for h in headers) + b"\r\n" + body

    def valid_headers(self):
        return [b"Content-Type: application/json", b"Content-Length: %d" % len(self.BODY), b"Connection: close"]

    def test_the_valid_reply_is_accepted(self):
        self.assertEqual(sync.run("operator", "none", (), service=Scripted("/items", raw=self.reply(self.valid_headers())))["status"],
                         "SYNCED")

    def test_each_broken_rule_fails_closed(self):
        valid = self.valid_headers()
        broken = {
            "no content type": valid[1:],
            "other content type": [b"Content-Type: text/plain"] + valid[1:],
            "keep-alive": valid[:2] + [b"Connection: keep-alive"],
            "duplicate length": valid + [valid[1]],
            "retry hint on 200": valid + [b"Retry-After: 1"],
            "unknown header": valid + [b"Set-Cookie: a=b"],
            "no length": [valid[0], valid[2]],
        }
        for name, headers in broken.items():
            with self.assertRaises(transport.TransportError, msg=name):
                sync.run("operator", "none", (), service=Scripted("/items", raw=self.reply(headers)))

    def test_a_get_with_a_body_is_refused(self):
        raw = OPERATOR_GET.replace(b"Content-Length: 0", b"Content-Length: 2", 1) + b"{}"
        self.assertEqual(httpwire.parse_response(fixture.FixtureService("none").handle(raw))[0], 400)


class Pagination(unittest.TestCase):
    def test_two_distinct_pages_then_the_snapshot(self):
        rec = Recorder()
        sync.run("reader", "none", (), observer=rec)
        self.assertEqual(rec.lines(), ["GET /items HTTP/1.1 -> 200", "GET /items?cursor=p2 HTTP/1.1 -> 200",
                                       "GET /snapshot HTTP/1.1 -> 200"])

    def test_repeated_or_unknown_cursor_stops_with_no_further_request(self):
        for next_cursor in ("p2", "p3", ""):
            body = json.dumps({"items": [{"item": "C", "rev": 1}], "next": next_cursor}).encode()
            rec = Recorder()
            result = sync.run("operator", "none", (("E1", "A", 4),), observer=rec,
                              service=Scripted("/items?cursor=p2", body))
            self.assertEqual((result["status"], result["requests"], len(rec.exchanges)), ("CURSOR_ERROR", 2, 2))
        body = json.dumps({"items": [{"item": "A", "rev": 1}, {"item": "B", "rev": 2}], "next": None}).encode()
        self.assertEqual(sync.run("operator", "none", (), service=Scripted("/items", body))["status"], "CURSOR_ERROR")

    def test_bad_pages_are_schema_errors_and_nothing_is_written(self):
        bad_bodies = [
            {"items": [{"item": "B", "rev": 2}, {"item": "A", "rev": 1}], "next": "p2"},
            {"items": [{"item": "A", "rev": 1}, {"item": "A", "rev": 1}], "next": "p2"},
            {"items": [{"item": "A", "rev": 1}], "next": "p2"},
            {"items": [{"item": "A", "rev": "1"}, {"item": "B", "rev": 2}], "next": "p2"},
            {"items": [{"item": "A", "rev": 1.0}, {"item": "B", "rev": 2}], "next": "p2"},
            {"items": [{"item": "A", "rev": 0}, {"item": "B", "rev": 2}], "next": "p2"},
            {"items": [{"item": "A", "rev": 1, "x": 0}, {"item": "B", "rev": 2}], "next": "p2"},
            {"items": [{"item": "A", "rev": 1}, {"item": "B", "rev": 2}], "next": "p2", "extra": 1},
            {"items": {}, "next": "p2"},
            [],
        ]
        for body in bad_bodies:
            svc = Scripted("/items", json.dumps(body).encode())
            result = sync.run("operator", "none", (("E1", "A", 4),), service=svc)
            self.assertEqual((result["status"], result["requests"], result["replica"]), ("SCHEMA_ERROR", 1, None), body)
            self.assertEqual(svc.ledger, {})
        dup_key = b'{"items":[{"item":"A","rev":1,"rev":1},{"item":"B","rev":2}],"next":"p2"}'
        self.assertEqual(sync.run("operator", "none", (), service=Scripted("/items", dup_key))["status"], "SCHEMA_ERROR")

    def test_broken_page_fault_writes_nothing(self):
        svc = fixture.FixtureService("broken_page")
        result = sync.run("operator", "broken_page", (("E1", "A", 4),), service=svc)
        self.assertEqual((result["status"], svc.ledger, svc.source), ("SCHEMA_ERROR", {}, {"A": 1, "B": 2, "C": 1}))


class Retry(unittest.TestCase):
    def test_retry_hint_and_fallback_are_counted_not_slept(self):
        for fault, wait, lines in (
                ("limited", 2, ["GET /items HTTP/1.1 -> 429", "GET /items HTTP/1.1 -> 200"]),
                ("busy", 1, ["GET /items HTTP/1.1 -> 200", "GET /items?cursor=p2 HTTP/1.1 -> 503",
                             "GET /items?cursor=p2 HTTP/1.1 -> 200"]),
                ("outage", 1, ["GET /items HTTP/1.1 -> 503", "GET /items HTTP/1.1 -> 503"])):
            rec = Recorder()
            result = sync.run("operator", fault, (), observer=rec)
            self.assertEqual(result["wait"], wait, fault)
            self.assertEqual(rec.lines()[:len(lines)], lines, fault)
        rec = Recorder()
        self.assertEqual(sync.run("operator", "outage", (), observer=rec)["status"], "RETRY_EXHAUSTED")
        self.assertEqual(len(rec.exchanges), 2)

    def test_arbitrary_retry_values_are_not_followed(self):
        for hint, wait in ((b"3600", 1), (b"99", 1), (b"3", 1), (b"0", 1), (b"2", 2), (b"1", 1)):
            raw = (b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: " + hint +
                   b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

            class Once(fixture.FixtureService):
                sent = False

                def handle(self, request):
                    if not Once.sent:
                        Once.sent = True
                        return raw
                    return super().handle(request)

            self.assertEqual(sync.run("operator", "none", (), service=Once("none"))["wait"], wait, hint)

    def test_permanent_errors_are_not_retried(self):
        for fault, status in (("denied", "FORBIDDEN"), ("broken_page", "SCHEMA_ERROR"), ("loop", "CURSOR_ERROR")):
            rec = Recorder()
            result = sync.run("operator", fault, (), observer=rec)
            self.assertEqual(result["status"], status)
            self.assertEqual(len(set(r for r, _ in rec.exchanges)), len(rec.exchanges), fault)

    def test_a_malformed_reply_is_not_retried(self):
        rec = Recorder()
        with self.assertRaises(transport.TransportError):
            sync.run("operator", "none", (), observer=rec, service=Scripted("/items", raw=b"HTTP/1.1 200 OK\r\n\r\n"))
        self.assertEqual(len(rec.exchanges), 1)


class Snapshot(unittest.TestCase):
    def test_bad_snapshots_are_schema_errors_with_no_replica(self):
        for body in (b'{"A":1,"B":2}', b'{"A":1,"B":2,"C":1,"D":1}', b'{"A":0,"B":2,"C":1}', b'{"A":10,"B":2,"C":1}',
                     b'{"A":true,"B":2,"C":1}', b'{"A":"1","B":2,"C":1}', b'{"A":1.0,"B":2,"C":1}', b"[1,2,3]",
                     b'{"A":1,"A":1,"B":2,"C":1}'):
            result = sync.run("operator", "none", (), service=Scripted("/snapshot", body))
            self.assertEqual((result["status"], result["replica"], result["requests"]), ("SCHEMA_ERROR", None, 3), body)

    def test_a_refusal_on_the_snapshot_is_reported(self):
        for status, expected in ((401, "UNAUTHORIZED"), (403, "FORBIDDEN")):
            raw = httpwire.response(status)
            self.assertEqual(sync.run("operator", "none", (), service=Scripted("/snapshot", raw=raw))["status"], expected)


class EventDelivery(unittest.TestCase):
    def test_receiver_state_before_the_lost_reply_and_the_identical_retry(self):
        rec = Recorder()
        result = sync.run("operator", "lost_ack", (("E1", "A", 4),), observer=rec)
        posts = [(req, reply, state) for req, reply, state in rec.served if req.startswith(b"POST")]
        self.assertEqual(len(posts), 2)
        self.assertIsNone(posts[0][1])
        self.assertEqual(posts[0][2], {"source": {"A": 4, "B": 2, "C": 1}, "ledger": {"E1": ("A", 4)}})
        self.assertEqual(posts[0][0], posts[1][0])
        self.assertEqual(httpwire.parse_response(posts[1][1])[0], 200)
        self.assertEqual(posts[1][2]["ledger"], {"E1": ("A", 4)})
        self.assertEqual((result["status"], result["duplicates"], result["wait"], result["requests"]),
                         ("SYNCED", 1, 1, 5))

    def test_replay_conflict_and_stale_revision_on_the_receiver(self):
        svc = fixture.FixtureService("none")
        statuses = []
        for body in (b'{"id":"E1","item":"B","rev":7}', b'{"id":"E1","item":"B","rev":7}',
                     b'{"id":"E1","item":"B","rev":8}', b'{"id":"E2","item":"B","rev":1}'):
            statuses.append(httpwire.parse_response(svc.handle(httpwire.request("POST", "/events", "operator", body)))[0])
        self.assertEqual(statuses, [201, 200, 409, 201])
        self.assertEqual(svc.ledger, {"E1": ("B", 7), "E2": ("B", 1)})
        self.assertEqual(svc.source, {"A": 1, "B": 7, "C": 1})

    def test_a_fresh_run_starts_from_an_empty_ledger(self):
        first = sync.run("operator", "none", (("E1", "A", 4),))
        second = sync.run("operator", "none", (("E1", "A", 4),))
        self.assertEqual((first["duplicates"], second["duplicates"]), (0, 0))
        self.assertEqual(first, second)


class Reconciliation(unittest.TestCase):
    def test_replica_stays_separate_when_the_source_moves(self):
        svc = fixture.FixtureService("drift")
        result = sync.run("operator", "drift", (("E1", "B", 3),), service=svc)
        self.assertEqual((result["status"], result["replica"], result["differences"]), ("DRIFT", {"A": 1, "B": 3, "C": 1}, ["B"]))
        svc.source["A"] = 9
        self.assertEqual(result["replica"]["A"], 1)

    def test_all_event_orders_with_mixed_revisions(self):
        events = (("E1", "A", 4), ("E2", "B", 1), ("E3", "C", 9), ("E4", "A", 2))
        for order in itertools.permutations(events):
            result = sync.run("operator", "none", order)
            self.assertEqual((result["status"], result["replica"]), ("SYNCED", {"A": 4, "B": 2, "C": 9}), order)


if __name__ == "__main__":
    unittest.main()
