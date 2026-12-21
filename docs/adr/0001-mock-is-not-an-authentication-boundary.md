# ADR 0001: The identity mock is not an authentication boundary

Status: accepted for version 0.1.0.

## Context

The lab needs 401 and 403 answers that behave like a real API's: decided on every request, before any fault and before any change. It must not handle credentials, and it must not look like something that could protect a real service.

## Decision

Each request carries one header, `X-Lab-Profile`, whose value is a fixed word from a closed list. The fixture maps that word to a synthetic identity record in memory and checks the record. No token, signature or secret exists anywhere in the program.

## Why this is not a boundary

An authentication boundary separates callers the service does not control from the service itself. It relies on something a caller cannot forge, such as a signature from an issuer the service trusts. Here the client and the fixture run in the same process, and the client chooses the profile. The label proves nothing: anyone who can send a request can name any profile. The checks show the order and the outcomes of real decisions, not their security.

## Consequences

- Nothing in this repository may be reused as an access control. SECURITY.md and the README say so.
- Tests prove the decision order and the absence of changes before a refusal. They do not, and cannot, prove resistance to a hostile caller.
- Adding real tokens would need a different design: an untrusted transport, signature checks and key handling. That is out of scope.
