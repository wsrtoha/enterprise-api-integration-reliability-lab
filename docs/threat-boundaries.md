# Threat boundaries

| Boundary | Inside | Outside | What the lab does at the boundary |
|---|---|---|---|
| Standard input | the validated document | everything else the caller sends | reads at most 4097 bytes, decodes strictly, validates the whole document before any socket exists, never echoes input |
| Client to fixture | one Unix socket pair per exchange, inside one process | ports, paths, names, other processes | creates the pair with no address, sends one request, closes both ends on every path, applies a 5-second deadline |
| HTTP subset | fixed methods, targets, host `lab.invalid` and four request headers | any other method, target, header, version or framing | the fixture answers 400; the client treats any unexpected reply shape, including an event reply whose body does not match its status, as an unplanned failure and stops with IO_ERROR |
| Identity decision | the six synthetic records | real identities and credentials | checks issuer, audience, expiry, revocation and scope on every request before any fault or change; see ADR 0001, it is not an authentication boundary |
| Fixture state | source records and event ledger for one run | anything that outlives the run | discards all state when the run ends, on success or failure |
| Standard output | one sorted ASCII line | tracebacks, input text, environment values | maps every handled outcome to a status; a failed write exits 3 |

Out of scope: hostile code in the same process, a hostile Python installation, resource exhaustion by the operating system, and any real network.
