"""The in-process fixture service. It sees only request bytes and answers with response bytes, or with
nothing when the planned lost-acknowledgment fault drops a reply. All state belongs to one run."""
import json

from . import httpwire, identity

PAGES = {"/items": ([("A", 0), ("B", 0)], "p2"), "/items?cursor=p2": ([("C", 0)], None)}


def _json(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode("ascii")


class FixtureService:
    def __init__(self, fault):
        self.fault = fault
        self.source = {"A": 1, "B": 2, "C": 1}
        self.ledger = {}
        self.authorized_item_gets = 0
        self.authorized_page_two_gets = 0
        self.authorized_posts = 0

    def snapshot_state(self):
        """A copy of the receiver state for tests; never a reference."""
        return {"source": dict(self.source), "ledger": dict(self.ledger)}

    def handle(self, raw):
        """Return response bytes, or None to close the connection without any reply."""
        try:
            method, target, profile, body = httpwire.parse_request(raw)
        except httpwire.WireError:
            return httpwire.response(400)
        scope = identity.WRITE if method == "POST" else identity.READ
        refusal = identity.authorize(profile, scope)
        if refusal is not None:
            return httpwire.response(refusal)
        if target in PAGES:
            return self._page(target)
        if target == "/snapshot":
            return self._snapshot()
        return self._event(body)

    def _page(self, target):
        if target == "/items":
            self.authorized_item_gets += 1
            first = self.authorized_item_gets == 1
            if self.fault == "limited" and first:
                return httpwire.response(429, retry_after=2)
            if self.fault == "outage" and self.authorized_item_gets <= 2:
                return httpwire.response(503)
            if self.fault == "denied" and first:
                return httpwire.response(403)
        else:
            self.authorized_page_two_gets += 1
            if self.fault == "busy" and self.authorized_page_two_gets == 1:
                return httpwire.response(503)
        names, next_cursor = PAGES[target]
        items = [{"item": n, "rev": self.source[n]} for n, _ in names]
        if self.fault == "broken_page" and target == "/items":
            items[0]["rev"] = True
        if self.fault == "loop" and target != "/items":
            next_cursor = "p2"
        return httpwire.response(200, _json({"items": items, "next": next_cursor}))

    def _event(self, body):
        try:
            event = json.loads(body.decode("ascii"))
            event_id, item, rev = event["id"], event["item"], event["rev"]
            if set(event) != {"id", "item", "rev"} or item not in self.source or type(rev) is not int:
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            return httpwire.response(400)
        payload = (item, rev)
        self.authorized_posts += 1
        if event_id in self.ledger:
            if self.ledger[event_id] == payload:
                return httpwire.response(200, _json({"result": "duplicate"}))
            return httpwire.response(409, _json({"result": "conflict"}))
        self.ledger[event_id] = payload
        self.source[item] = max(self.source[item], rev)
        if self.fault == "lost_ack" and self.authorized_posts == 1:
            return None
        return httpwire.response(201, _json({"result": "created"}))

    def _snapshot(self):
        values = dict(self.source)
        if self.fault == "drift":
            values["B"] = values["B"] % 9 + 1
        return httpwire.response(200, _json(values))
