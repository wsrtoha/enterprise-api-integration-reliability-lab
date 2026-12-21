# enterprise-api-integration-reliability-lab

An offline lab for one integration problem: a client reads records from an API, sends change events to it, and then has to decide whether its copy is right. The lab shows how a reply lost after a stored write differs from a failed write, and why the client compares final records even when every request succeeded.

Version 0.1.0. Python 3.11 to 3.13, standard library only, Linux. The client and an invented fixture API run in one process and talk real HTTP/1.1 bytes over private Unix socket pairs. Nothing listens on a port or a path, and nothing leaves the process.

## Quick start

From the repository root:

```
python3 -B -m integration_lab sync < demo/inputs/T03.json
```

Output:

```
{"differences":[],"duplicates":1,"replica":{"A":4,"B":2,"C":1},"requests":5,"status":"SYNCED","wait":1}
```

The exit code is 0. In that run the fixture stored event E1 and then closed the connection without replying. The client waited one logical second, sent the identical event again, got 200 for a replay and counted one duplicate. The final snapshot matched the client's copy.

## Input

One UTF-8 JSON document of at most 4096 bytes with exactly three keys:

| Key | Values |
|---|---|
| `profile` | `operator`, `reader`, `expired`, `revoked`, `foreign` or `wrong_audience` |
| `fault` | `none`, `limited`, `busy`, `outage`, `denied`, `broken_page`, `loop`, `lost_ack` or `drift` |
| `events` | an array of 0 to 8 objects, each with exactly `id` (`E1` to `E8`), `item` (`A`, `B` or `C`) and `rev` (an integer from 1 to 9) |

Strings are exact and case-sensitive. Repeated event IDs are valid input. Only JSON integers count as integers: `4.0`, `true` and `"4"` are rejected. Any invalid part rejects the whole document before a socket is opened.

## What a run does

The fixture's source records start at A=1, B=2, C=1. The client:

1. Reads two pages: `GET /items` returns A and B with cursor `p2`, and `GET /items?cursor=p2` returns C with no cursor. These pages seed the client's separate copy, the replica.
2. Sends each event in order as `POST /events`. The fixture keeps a ledger of event IDs for the run. A first event is stored and moves its item to the higher of the current and the event revision (201). The same ID with the same payload is a replay (200). The same ID with a different payload is a conflict (409) and changes nothing. On 201 or 200 the client applies the same rule to the replica.
3. Reads `GET /snapshot` and compares it with the replica, item by item.

Every exchange counts toward `requests`, including refused requests, dropped replies and retries. `wait` counts logical seconds. The program never sleeps. A run stops at the first failure and is capped at 12 exchanges.

The profile selects a synthetic identity record. The fixture checks issuer, audience, expiry, revocation and the scope for the operation on every request, before any injected fault. See [docs/identity-model.md](docs/identity-model.md) and [ADR 0001](docs/adr/0001-mock-is-not-an-authentication-boundary.md).

| Fault | Effect |
|---|---|
| `none` | normal |
| `limited` | the first authorized `GET /items` returns 429 with `Retry-After: 2`; one retry, wait 2 |
| `busy` | the first authorized page-two GET returns 503 without a hint; one retry, wait 1 |
| `outage` | both `GET /items` attempts return 503; wait 1, then RETRY_EXHAUSTED |
| `denied` | the first authorized GET returns 403 |
| `broken_page` | the first page has a boolean revision for A; SCHEMA_ERROR |
| `loop` | page two points at `p2` again; CURSOR_ERROR |
| `lost_ack` | the first authorized POST is stored, then the connection closes without a reply; one identical retry, wait 1 |
| `drift` | the source moves B one step (9 wraps to 1) just before the final snapshot; DRIFT |

Only the two page reads are retried on 429 or 503. The client follows a retry hint only when it is 1 or 2 seconds; any other value counts as 1. It never retries a retry, a permanent error or a malformed reply. Three cases count as unplanned failures and end with IO_ERROR: a 429 or 503 on an event or the snapshot, an event reply whose body does not match its status, and a run that would need a 13th exchange. The fixture never produces them. Only test instrumentation can reach them.

## Output

The program writes one line of compact JSON with sorted keys to standard output.

| Exit | Status | Content |
|---|---|---|
| 0 | SYNCED | the replica equals the final snapshot |
| 1 | DRIFT | every request succeeded, but the snapshot differs; `differences` lists the items in A, B, C order |
| 1 | UNAUTHORIZED, FORBIDDEN | the fixture answered 401 or 403 |
| 1 | CONFLICT | the fixture answered 409 |
| 1 | SCHEMA_ERROR, CURSOR_ERROR | a page or snapshot broke the fixed schema, or a cursor was not the expected one |
| 1 | RETRY_EXHAUSTED | the single retry failed too |
| 2 | USAGE | the arguments were not exactly `sync`; input is not read |
| 2 | INVALID | the input was too large, not strict JSON, or outside the schema |
| 3 | IO_ERROR | an unplanned transport failure or a failed read; the line is written to standard output when it can be |
| 130 | none | interrupted (Ctrl-C); nothing further is written |

Exits 0 and 1 carry exactly `status`, `requests`, `wait`, `duplicates`, `replica` and `differences`. A run that fails before a valid snapshot reports `replica` as `null` and `differences` as `[]`, with the counters as they stood after the failing exchange. USAGE, INVALID and IO_ERROR carry only the status. Standard error stays empty, and the program never echoes input.

## Architecture

```mermaid
flowchart LR
    cli["cli: arguments must be exactly sync"] -->|other arguments| usage["USAGE, exit 2, input not read"]
    cli --> read["boundedio: read at most 4097 bytes"]
    read --> decode["strictjson: one strict JSON document"]
    decode --> schema["schema: closed profile, fault and events"]
    schema --> client["sync: client, pages, events, snapshot, replica"]
    client -->|one request per pair| wire["transport: fresh Unix socket pair, HTTP/1.1 bytes"]
    wire --> fixture["service: fixture items API, event ledger, one fault"]
    fixture --> idp["identity: synthetic profile records, scope check"]
    client --> render["render: one sorted JSON line, exit 0 or 1"]
    read -->|over 4096 bytes| invalid["INVALID, exit 2, no socket opened"]
    decode -->|not strict JSON| invalid
    schema -->|outside the schema| invalid
    wire -.->|unplanned transport failure| ioerr["IO_ERROR on stdout, exit 3"]
    cli -.->|Ctrl-C| stop["exit 130, no output"]
```

`sync.py` is the client. `service.py` is the fixture API and `identity.py` its synthetic identity records. `httpwire.py` builds and parses the small, strict HTTP subset both sides use, and `transport.py` carries one request and one reply over a fresh socket pair. Tests observe each exchange through an optional observer argument; the command line has no flag for it.

## Demonstration

```
python3 -B demo/run_demo.py
```

This runs eight labeled scenarios, T01 to T08, through the real command, checks each output line and exit code, and traces the lost acknowledgment in T03 exchange by exchange. The committed results are in `demo/results/`. See [docs/demo-guide.md](docs/demo-guide.md).

## Testing

```
python3 -B -W always::ResourceWarning -m unittest discover -s tests
python3 tests/privacy_scan.py --self-test
python3 tests/privacy_scan.py
```

The credential gate needs `detect-secrets` 1.5.0: `python3 tests/credential_gate.py` and `python3 tests/credential_gate.py --unfiltered`. The tests run the 119 frozen acceptance cases and the additional checks listed in [docs/requirements-to-tests.md](docs/requirements-to-tests.md).

## Layout

- `integration_lab/`: the program (`boundedio`, `strictjson`, `schema`, `identity`, `httpwire`, `service`, `transport`, `sync`, `render`, `cli`).
- `demo/`: eight invented batches, their expected answers and the committed results.
- `tests/`: the frozen oracle, the additional checks, the privacy scan and the credential gate.
- `docs/`: identity model, threat boundaries, decisions, requirements to tests, test coverage, limitations, demo guide and review history.

## Provenance

This is personal work. The implementation is AI-assisted: an AI model wrote the code, tests and documents from a written specification, and the author directed and checked the work. Every identity, record, event and fault is invented, and no real API, identity provider or traffic was used. Review by a second AI provider had not happened when this candidate was built.

## License

Apache License 2.0. See `LICENSE`.
