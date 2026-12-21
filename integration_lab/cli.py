"""Command-line flow: argument check, bounded read, strict decoding, validation, the run, one write."""
import os
import select

from . import boundedio, render, schema, strictjson, sync, transport

EXIT_SYNCED, EXIT_FINDING, EXIT_INVALID, EXIT_IO, EXIT_INTERRUPTED = 0, 1, 2, 3, 130


def decide(args, read):
    """Return (exit code, output bytes). `read(n)` is only called when the arguments are valid."""
    if list(args) != ["sync"]:
        return EXIT_INVALID, render.line({"status": "USAGE"})
    try:
        data = boundedio.read_bounded(read)
        profile, fault, events = schema.document(strictjson.decode(data))
    except (boundedio.InputTooLarge, strictjson.InvalidJSON, schema.InvalidInput):
        return EXIT_INVALID, render.line({"status": "INVALID"})
    try:
        result = sync.run(profile, fault, events)
    except transport.TransportError:
        return EXIT_IO, render.line({"status": "IO_ERROR"})
    return (EXIT_SYNCED if result["status"] == "SYNCED" else EXIT_FINDING), render.line(result)


def _read_stdin(n):
    """Read up to n bytes from standard input, waiting if the descriptor was handed over non-blocking."""
    while True:
        try:
            return os.read(0, n)
        except BlockingIOError:
            select.select([0], [], [])


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _silence(fd):
    """After a failed write, point the descriptor at the null device so shutdown cannot print a traceback."""
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, fd)
        os.close(null)
    except OSError:
        pass


def main(args):
    """Run once. Interruption (Ctrl-C) ends the run with exit 130 and writes nothing further."""
    try:
        try:
            code, output = decide(args, _read_stdin)
        except OSError:
            code, output = EXIT_IO, render.line({"status": "IO_ERROR"})
        try:
            _write_all(1, output)
        except OSError:
            _silence(1)
            return EXIT_IO
        return code
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
