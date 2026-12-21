# ADR 0003: An event ID ledger, then a final comparison

Status: accepted for version 0.1.0.

## Context

When a write's reply is lost, the client cannot tell whether the write was stored. A blind retry can apply a change twice, and no retry can lose it. Even when every request succeeds, the source can change for other reasons before the client finishes.

## Decision

- Every event carries a client-chosen ID. The fixture keeps a ledger of IDs for the run. A first event is stored (201). The same ID with the same payload is a replay (200). The same ID with a different payload is a conflict (409) and changes nothing.
- Applying an event moves an item to the higher of its current and the event revision, so a stale event is accepted but cannot move a record backward.
- The client applies the same rule to its own copy on 201 or 200, then compares the copy with a final snapshot by value and reports every difference.

POST is treated as webhook-style delivery inside this closed lab. RFC 9110 section 9.2.2 does not make POST idempotent. The ledger is what makes the retry safe here.

## Consequences

A lost acknowledgment costs one extra exchange and shows up as one duplicate, not as a second change. The lab does not provide exactly-once delivery, durable ledgers, ordering across clients or rollback. DRIFT is reported, not repaired.
