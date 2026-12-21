# ADR 0002: One bounded retry, counted in logical seconds

Status: accepted for version 0.1.0.

## Context

Real clients retry on 429 and 503 and wait between attempts. Sleeping would make tests slow and timing-dependent, and following any `Retry-After` value lets a server stall a client for as long as it likes.

## Decision

- 429 (RFC 6585 section 4) and 503 (RFC 9110 section 15.6.4) are the only statuses retried, and only on the two page reads. Each read is retried at most once. A retry is never retried. The same statuses on an event or the snapshot are unplanned and end the run with IO_ERROR.
- The wait is a counter, not a sleep. A 429 hint of 1 or 2 adds that many seconds. Any other hint adds 1. A 503 adds 1.
- A POST whose connection closes without a reply is retried once with identical bytes. A read that gets no reply is not retried.
- A malformed reply, a permanent error (401, 403, 409) or a schema or cursor error stops the run at once.
- The run is capped at 12 exchanges. A run that would need a 13th ends with IO_ERROR and loses its counters. The fixture's own faults never reach the cap. Only test instrumentation does.

## Consequences

Results are deterministic and the counters can be checked exactly. The lab shows the policy, not real timing: a production client would also need jitter, a deadline across attempts and a circuit breaker, none of which is modeled.
