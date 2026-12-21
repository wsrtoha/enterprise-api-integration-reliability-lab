# Known limitations

These are deliberate limits of version 0.1.0.

| ID | Limitation |
|---|---|
| invented-data-only | Every identity, item, event and fault is invented. Nothing here describes a real API or provider. |
| not-an-auth-boundary | The profile label is not proof of identity. The client and the fixture share one trust domain. |
| no-exactly-once | Retry with an event ID ledger avoids a second change here. It does not give exactly-once delivery. |
| logical-time-only | Waits and expiry use counters and a fixed logical instant. Real timing, jitter and clock skew are not modeled. |
| one-process | Client and fixture run single-threaded in one process. Concurrency, partial network failures and slow peers are not modeled beyond the 5-second socket deadline. |
| unplanned-failure-counters | IO_ERROR carries only the status. Counters from a run that ended in an unplanned failure, such as reaching the 12-exchange cap, are not reported. |
| open-writer | The program reads until end of input or until 4097 bytes have arrived. A writer that never closes its end and sends fewer bytes keeps the program waiting. |
| startup | Ctrl-C (SIGINT) after the program's modules have loaded ends it with exit 130 and no further output. An interrupt in the first moments, before that, is handled by Python itself: the process may end killed by the signal or with exit 1 and a traceback. If standard input or output is a directory, Python stops before the program starts, with exit 1 and its own message. |
| partial-write | Each reply is under 1 KB. A full blocking pipe can wait indefinitely for space. If a write fails, the program exits 3 and writes nothing more, so a reader may have received part of the line. Check the exit code. |
| platform | Tested on Linux only. Unix socket pairs are required. Tests that use `/dev/full` or `/proc/self/fd` are skipped on systems without them. |
