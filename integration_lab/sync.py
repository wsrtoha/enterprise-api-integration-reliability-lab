"""The client protocol: two pages, event delivery, final comparison. Counters only; no clock, no sleeping."""
import json

from . import httpwire, service as fixture, transport
from .strictjson import InvalidJSON, JsonInt, decode

MAX_EXCHANGES = 12
MAX_RETRY_AFTER = 2
ITEMS = ("A", "B", "C")
PAGE_ITEMS = {"/items": ("A", "B"), "/items?cursor=p2": ("C",)}
EXPECTED_NEXT = {"/items": "p2", "/items?cursor=p2": None}
EVENT_REPLIES = {201: {"result": "created"}, 200: {"result": "duplicate"}, 409: {"result": "conflict"}}


class Stop(Exception):
    """End the run with a status; counters keep what happened up to here."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Run:
    def __init__(self, profile, fault, observer=None, service=None):
        self.profile = profile
        self.service = service if service is not None else fixture.FixtureService(fault)
        self.observer = observer
        self.requests = 0
        self.wait = 0
        self.duplicates = 0

    def send(self, method, target, body=b""):
        """One attempt: count it, exchange real bytes, parse the reply strictly."""
        if self.requests >= MAX_EXCHANGES:
            raise transport.TransportError()
        self.requests += 1
        raw = transport.exchange(self.service, httpwire.request(method, target, self.profile, body), self.observer)
        try:
            return httpwire.parse_response(raw)
        except httpwire.WireError as error:
            raise transport.TransportError() from error

    def send_with_policy(self, method, target, body=b"", retry_lost_reply=False):
        """Send once, retrying once on 429 (bounded hint) or 503 (wait 1) for a page read, or a POST whose reply
        never came. A 429 or 503 on any other request is not retried: it is an unplanned failure."""
        try:
            status, retry_after, payload = self.send(method, target, body)
        except transport.NoReply:
            if not retry_lost_reply:
                raise transport.TransportError() from None
            self.wait += 1
            try:
                return self.send(method, target, body)
            except transport.NoReply:
                raise transport.TransportError() from None
        if status in (429, 503) and target not in PAGE_ITEMS:
            raise transport.TransportError()
        if status == 429:
            hint = int(retry_after) if retry_after and retry_after.isdigit() and len(retry_after) <= 2 else 0
            self.wait += hint if 1 <= hint <= MAX_RETRY_AFTER else 1
            return self._retry(method, target, body)
        if status == 503:
            self.wait += 1
            return self._retry(method, target, body)
        return status, retry_after, payload

    def _retry(self, method, target, body):
        """The single retry. A second 429 or 503 ends the run; a retry is never retried."""
        try:
            status, retry_after, payload = self.send(method, target, body)
        except transport.NoReply:
            raise transport.TransportError() from None
        if status in (429, 503):
            raise Stop("RETRY_EXHAUSTED")
        return status, retry_after, payload


def _refusal(status):
    if status == 401:
        raise Stop("UNAUTHORIZED")
    if status == 403:
        raise Stop("FORBIDDEN")
    if status in (429, 503):
        raise Stop("RETRY_EXHAUSTED")


def _decode(payload):
    try:
        return decode(payload)
    except InvalidJSON:
        raise Stop("SCHEMA_ERROR") from None


def _page(run, target):
    status, _, payload = run.send_with_policy("GET", target)
    _refusal(status)
    if status != 200:
        raise transport.TransportError()
    page = _decode(payload)
    if not isinstance(page, dict) or set(page) != {"items", "next"} or not isinstance(page["items"], list):
        raise Stop("SCHEMA_ERROR")
    names = []
    values = {}
    for entry in page["items"]:
        if not isinstance(entry, dict) or set(entry) != {"item", "rev"}:
            raise Stop("SCHEMA_ERROR")
        item, rev = entry["item"], entry["rev"]
        if not isinstance(item, str) or not isinstance(rev, JsonInt) or not rev.text.isdigit() or len(rev.text) > 1:
            raise Stop("SCHEMA_ERROR")
        names.append(item)
        values[item] = int(rev.text)
    if tuple(names) != PAGE_ITEMS[target] or not all(1 <= v <= 9 for v in values.values()):
        raise Stop("SCHEMA_ERROR")
    if page["next"] is not None and not isinstance(page["next"], str):
        raise Stop("SCHEMA_ERROR")
    if page["next"] != EXPECTED_NEXT[target]:
        raise Stop("CURSOR_ERROR")
    return values


def _deliver(run, replica, event_id, item, rev):
    body = json.dumps({"id": event_id, "item": item, "rev": rev}, separators=(",", ":"), sort_keys=True)
    status, _, payload = run.send_with_policy("POST", "/events", body.encode("ascii"), retry_lost_reply=True)
    _refusal(status)
    try:
        reply = decode(payload)
    except InvalidJSON:
        raise transport.TransportError() from None
    if status not in EVENT_REPLIES or reply != EVENT_REPLIES[status]:
        raise transport.TransportError()
    if status == 409:
        raise Stop("CONFLICT")
    if status == 200:
        run.duplicates += 1
    elif status != 201:
        raise transport.TransportError()
    replica[item] = max(replica[item], rev)


def _snapshot(run):
    status, _, payload = run.send_with_policy("GET", "/snapshot")
    _refusal(status)
    if status != 200:
        raise transport.TransportError()
    values = _decode(payload)
    if not isinstance(values, dict) or set(values) != set(ITEMS):
        raise Stop("SCHEMA_ERROR")
    result = {}
    for item in ITEMS:
        rev = values[item]
        if not isinstance(rev, JsonInt) or not rev.text.isdigit() or len(rev.text) > 1 or rev.text == "0":
            raise Stop("SCHEMA_ERROR")
        result[item] = int(rev.text)
    return result


def run(profile, fault, events, observer=None, service=None):
    """Return the result object. Raises transport.TransportError for unplanned transport failure.

    `observer` and `service` are test instrumentation: an observer sees every exchange's bytes and the receiver
    state before each reply is sent; a replacement service stands in for the fixture. The CLI passes neither.
    """
    state = Run(profile, fault, observer, service)
    replica = None
    try:
        first = _page(state, "/items")
        second = _page(state, "/items?cursor=p2")
        replica = dict(first)
        replica.update(second)
        for event_id, item, rev in events:
            _deliver(state, replica, event_id, item, rev)
        source = _snapshot(state)
    except Stop as stop:
        return {"differences": [], "duplicates": state.duplicates, "replica": None, "requests": state.requests,
                "status": stop.status, "wait": state.wait}
    differences = [item for item in ITEMS if source[item] != replica[item]]
    return {"differences": differences, "duplicates": state.duplicates, "replica": dict(replica),
            "requests": state.requests, "status": "DRIFT" if differences else "SYNCED", "wait": state.wait}
