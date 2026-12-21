# Security

## What this tool is

An offline lab. It reads at most 4097 bytes from standard input and writes one line to standard output. Its only sockets are private Unix socket pairs created inside the process, one per exchange, with no filesystem path and no address. It binds nothing, listens on nothing, resolves no name and connects to nothing outside the process. It writes no file, starts no process, reads no clock or environment variable for policy and keeps no state between runs.

## What it is not

It is not an HTTP client for real services, a proxy, an identity provider or an authentication library. The profile label in each request is a fixed word from a closed list, not a credential. The fixture trusts it only because both sides run in the same process. There are no tokens, signatures, keys, grants or sessions. See [ADR 0001](docs/adr/0001-mock-is-not-an-authentication-boundary.md) and [docs/threat-boundaries.md](docs/threat-boundaries.md).

A SYNCED answer describes this invented run only. It is not evidence that any real integration is correct or safe.

## Handling of untrusted input

- Input is capped at 4096 bytes. The program never asks for more than 4097 bytes in total.
- Decoding is strict: one JSON document, no duplicate keys, no non-finite numbers, no unpaired surrogates and at most six nested containers, counted before the parser runs.
- Numbers stay as source text until the schema check, which converts only integers of at most two digits. Longer digit strings and fractions are rejected without conversion.
- The whole document is validated before the first socket is opened. Raw input never becomes a header, a route or a host. Every request is built from fixed values, the validated event fields and the profile word, which is sent as `X-Lab-Profile` only after it matched the closed list.
- Output never contains input text, paths, environment values or tracebacks.

## Reporting a problem

Open an issue in this repository. Please do not include real endpoints, tokens, account names or traffic captures in a report. Use invented examples like the ones in `demo/inputs/`.
