"""Strict JSON decoding: one document, no duplicate keys, no lossy numbers, at most six nested containers."""
import json

MAX_DEPTH = 6
_BOM = b"\xef\xbb\xbf"


class InvalidJSON(Exception):
    """The bytes are not one strict JSON document."""


class JsonInt:
    """An integer kept as its exact source text; converting it is the validator's job."""

    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text


class JsonFraction:
    """A finite number written with a fraction or an exponent; never converted."""

    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text


def _pairs(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise InvalidJSON()
        seen.add(key)
    return dict(pairs)


def _refuse_constant(_name):
    raise InvalidJSON()


def _depth_ok(text):
    """Count open containers outside strings. The root counts as one; at most MAX_DEPTH may be open at once."""
    depth = 0
    in_string = escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return False
        elif char in "]}":
            depth -= 1
    return True


def _has_lone_surrogate(value):
    if isinstance(value, str):
        return any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    if isinstance(value, list):
        return any(_has_lone_surrogate(item) for item in value)
    if isinstance(value, dict):
        return any(_has_lone_surrogate(k) or _has_lone_surrogate(v) for k, v in value.items())
    return False


def decode(data):
    """Return the decoded document or raise InvalidJSON."""
    if data.startswith(_BOM):
        raise InvalidJSON()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InvalidJSON() from None
    if not _depth_ok(text):
        raise InvalidJSON()
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_refuse_constant,
                           parse_int=JsonInt, parse_float=JsonFraction)
    except (ValueError, RecursionError):
        raise InvalidJSON() from None
    if _has_lone_surrogate(value):
        raise InvalidJSON()
    return value
