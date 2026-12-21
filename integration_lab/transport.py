"""One HTTP exchange over a fresh private socket pair: no path, no address, no listener, one request.

The exchange is single-threaded. The client side writes the whole request and shuts down its write half; the
fixture reads it, answers or drops, and closes its end; the client then reads the reply to end of stream. Every
read and write is bounded in size and time, and both ends are closed on every path.
"""
import socket

from . import httpwire

DEADLINE = 5.0


class TransportError(Exception):
    """The exchange failed in a way the client does not plan for."""


class NoReply(Exception):
    """The connection closed before any reply byte arrived."""


def _read_all(sock, limit):
    chunks, total = [], 0
    while True:
        chunk = sock.recv(min(4096, limit + 1 - total))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise TransportError()


def exchange(service, request_bytes, observer=None):
    """Send one request to the service and return the raw reply bytes. Raises NoReply or TransportError."""
    client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.settimeout(DEADLINE)
        server.settimeout(DEADLINE)
        client.sendall(request_bytes)
        client.shutdown(socket.SHUT_WR)
        received = _read_all(server, httpwire.MAX_MESSAGE)
        try:
            reply = service.handle(received)
        except Exception as error:  # the fixture failing is an unplanned transport failure: fail closed
            raise TransportError() from error
        if observer is not None:
            observer("served", received, reply, service.snapshot_state())
        if reply is not None:
            server.sendall(reply)
        server.close()
        answer = _read_all(client, httpwire.MAX_MESSAGE)
    except (OSError, socket.timeout) as error:
        raise TransportError() from error
    finally:
        server.close()
        client.close()
    if observer is not None:
        observer("received", request_bytes, answer, None)
    if not answer:
        raise NoReply()
    return answer
