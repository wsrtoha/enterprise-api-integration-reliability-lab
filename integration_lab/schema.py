"""The closed input schema. The whole document is validated before any exchange."""
import re

from .strictjson import JsonInt

PROFILES = ("operator", "reader", "expired", "revoked", "foreign", "wrong_audience")
FAULTS = ("none", "limited", "busy", "outage", "denied", "broken_page", "loop", "lost_ack", "drift")
ITEMS = ("A", "B", "C")
_EVENT_ID = re.compile(r"E[1-8]")
_SMALL_INT = re.compile(r"-?0|[1-9][0-9]?")


class InvalidInput(Exception):
    """Valid JSON that is outside the closed schema."""


def _keys(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise InvalidInput()


def _choice(value, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise InvalidInput()
    return value


def _rev(value):
    """A JSON integer from 1 to 9. Booleans, fractions and long digit strings never qualify."""
    if not isinstance(value, JsonInt) or not _SMALL_INT.fullmatch(value.text):
        raise InvalidInput()
    number = int(value.text)
    if not 1 <= number <= 9:
        raise InvalidInput()
    return number


def document(value):
    """Return (profile, fault, events) where events is a tuple of (id, item, rev). Repeated IDs are allowed."""
    _keys(value, ("profile", "fault", "events"))
    profile = _choice(value["profile"], PROFILES)
    fault = _choice(value["fault"], FAULTS)
    events = value["events"]
    if not isinstance(events, list) or len(events) > 8:
        raise InvalidInput()
    parsed = []
    for event in events:
        _keys(event, ("id", "item", "rev"))
        event_id = event["id"]
        if not isinstance(event_id, str) or not _EVENT_ID.fullmatch(event_id):
            raise InvalidInput()
        parsed.append((event_id, _choice(event["item"], ITEMS), _rev(event["rev"])))
    return profile, fault, tuple(parsed)
