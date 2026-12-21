"""A tiny, strict HTTP/1.1 subset: one request and one response per connection, every message bounded.

A request carries exactly Host, X-Lab-Profile, Content-Length and Connection. A response carries
Content-Length and Connection, Content-Type when it has a body, and Retry-After only on a 429. Anything else is
refused.
"""
import re

MAX_MESSAGE = 4096
HOST = "lab.invalid"
METHODS = ("GET", "POST")
TARGETS = {"GET": ("/items", "/items?cursor=p2", "/snapshot"), "POST": ("/events",)}
REASONS = {200: "OK", 201: "Created", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
           404: "Not Found", 409: "Conflict", 429: "Too Many Requests", 503: "Service Unavailable"}
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,31}")
_VALUE = re.compile(r"[\x21-\x7e]([\x20-\x7e]{0,62}[\x21-\x7e])?")
_LENGTH = re.compile(r"0|[1-9][0-9]{0,3}")


class WireError(Exception):
    """The bytes are not one well-formed message of the allowed subset."""


def _split(data):
    if len(data) > MAX_MESSAGE:
        raise WireError()
    head, sep, body = data.partition(b"\r\n\r\n")
    if not sep:
        raise WireError()
    try:
        lines = head.decode("ascii").split("\r\n")
    except UnicodeDecodeError:
        raise WireError() from None
    headers = {}
    for line in lines[1:]:
        name, colon, value = line.partition(": ")
        if not colon or not _TOKEN.fullmatch(name) or not _VALUE.fullmatch(value) or name.lower() in headers:
            raise WireError()
        headers[name.lower()] = value
    if not _LENGTH.fullmatch(headers.get("content-length", "")) or int(headers["content-length"]) != len(body):
        raise WireError()
    if headers.get("connection") != "close":
        raise WireError()
    return lines[0], headers, body


def parse_request(data):
    """Return (method, target, profile, body). Unknown methods, targets or headers are refused."""
    first, headers, body = _split(data)
    parts = first.split(" ")
    if len(parts) != 3 or parts[2] != "HTTP/1.1" or parts[0] not in METHODS:
        raise WireError()
    method, target = parts[0], parts[1]
    if target not in TARGETS[method]:
        raise WireError()
    if set(headers) != {"host", "x-lab-profile", "content-length", "connection"} or headers["host"] != HOST:
        raise WireError()
    if method == "GET" and body:
        raise WireError()
    return method, target, headers["x-lab-profile"], body


def parse_response(data):
    """Return (status, retry_after or None, body)."""
    first, headers, body = _split(data)
    parts = first.split(" ", 2)
    if len(parts) != 3 or parts[0] != "HTTP/1.1" or not parts[1].isdigit() or int(parts[1]) not in REASONS:
        raise WireError()
    status = int(parts[1])
    if parts[2] != REASONS[status]:
        raise WireError()
    allowed = {"content-length", "connection", "content-type"}
    if status == 429:
        allowed.add("retry-after")
    if not set(headers) <= allowed or not {"content-length", "connection"} <= set(headers):
        raise WireError()
    if body and headers.get("content-type") != "application/json":
        raise WireError()
    return status, headers.get("retry-after"), body


def request(method, target, profile, body=b""):
    lines = ["%s %s HTTP/1.1" % (method, target), "Host: " + HOST, "X-Lab-Profile: " + profile,
             "Content-Length: %d" % len(body), "Connection: close"]
    message = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
    if len(message) > MAX_MESSAGE:
        raise WireError()
    return message


def response(status, body=b"", retry_after=None):
    lines = ["HTTP/1.1 %d %s" % (status, REASONS[status])]
    if body:
        lines.append("Content-Type: application/json")
    if retry_after is not None:
        lines.append("Retry-After: %d" % retry_after)
    lines += ["Content-Length: %d" % len(body), "Connection: close"]
    message = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
    if len(message) > MAX_MESSAGE:
        raise WireError()
    return message
