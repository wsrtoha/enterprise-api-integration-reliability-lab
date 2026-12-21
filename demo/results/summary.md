# Demonstration summary

Each row ran the real command once. Status is the tool's answer; check says whether it matched the expected answer.

| Case | Scenario | Status | Counters | Replica | Exit | Check |
|---|---|---|---|---|---|---|
| T01 | Normal sync, no events | SYNCED | requests 3, wait 0, duplicates 0 | A=1 B=2 C=1 | 0 | PASS |
| T02 | Rate limit with a retry hint | SYNCED | requests 5, wait 2, duplicates 0 | A=4 B=2 C=1 | 0 | PASS |
| T03 | Lost acknowledgment after a stored event | SYNCED | requests 5, wait 1, duplicates 1 | A=4 B=2 C=1 | 0 | PASS |
| T04 | Read-only profile tries to write | FORBIDDEN | requests 3, wait 0, duplicates 0 | none | 1 | PASS |
| T05 | Same event ID, different payload | CONFLICT | requests 4, wait 0, duplicates 0 | none | 1 | PASS |
| T06 | Source changes after delivery | DRIFT | requests 4, wait 0, duplicates 0 | A=1 B=7 C=1 | 1 | PASS |
| T07 | Page two repeats its cursor | CURSOR_ERROR | requests 2, wait 0, duplicates 0 | none | 1 | PASS |
| T08 | Outage outlasts the single retry | RETRY_EXHAUSTED | requests 2, wait 1, duplicates 0 | none | 1 | PASS |

Checks: 8 PASS, 0 FAIL. Statuses: 3 SYNCED, 1 DRIFT, 1 FORBIDDEN, 1 CONFLICT, 1 CURSOR_ERROR, 1 RETRY_EXHAUSTED.

## What the answers mean

- T01 Normal sync, no events: Every read and write succeeded and the replica matches the final source snapshot.
- T02 Rate limit with a retry hint: Every read and write succeeded and the replica matches the final source snapshot.
- T03 Lost acknowledgment after a stored event: Every read and write succeeded and the replica matches the final source snapshot.
- T04 Read-only profile tries to write: The identity was valid but lacked the permission for this operation (403).
- T05 Same event ID, different payload: An event ID was reused with a different payload (409). The stored payload was kept.
- T06 Source changes after delivery: Every request succeeded, but the final source snapshot differs from the replica.
- T07 Page two repeats its cursor: A page returned a cursor the client does not follow. No further request was made.
- T08 Outage outlasts the single retry: The single allowed retry failed too. The run stopped.

## Lost acknowledgment trace (T03)

| Exchange | Request | Reply |
|---|---|---|
| 1 | GET /items | 200 |
| 2 | GET /items?cursor=p2 | 200 |
| 3 | POST /events | none (connection closed) |
| 4 | POST /events | 200 |
| 5 | GET /snapshot | 200 |

Totals: SYNCED with requests 5, wait 1, duplicates 1. The first POST was stored before the connection closed, so the identical retry received 200 and counted as a duplicate.

## Limitations

- LIMITATION invented-data-only: Every identity, item, event and fault is invented. Nothing here describes a real API or provider.
- LIMITATION not-an-auth-boundary: The profile label is not proof of identity. The client and the fixture share one trust domain.
- LIMITATION no-exactly-once: Retry with an event ID ledger avoids a second change here. It does not give exactly-once delivery.
