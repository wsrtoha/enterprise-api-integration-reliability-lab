"""Bounded input: never ask the reader for more than the cap plus one byte in total."""

CAP = 4096


class InputTooLarge(Exception):
    """The input is longer than CAP bytes."""


def read_bounded(read, cap=CAP):
    """Read until end of input or until cap + 1 bytes have arrived.

    `read(n)` must return at most n bytes and an empty result at end of input. Each request ends at or before
    byte cap + 1, so no byte past that limit is ever asked for. Returns the bytes, or raises InputTooLarge
    once cap + 1 bytes have arrived, without waiting for end of input.
    """
    data = bytearray()
    while len(data) <= cap:
        chunk = read(cap + 1 - len(data))
        if not chunk:
            return bytes(data)
        data += chunk
    raise InputTooLarge()
