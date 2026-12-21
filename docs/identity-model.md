# Identity model

## Authentication and delegated access

Authentication answers "who is this?". Delegated access answers "what may this caller do on someone's behalf?". A real integration usually gets the first from an identity provider that issues a signed assertion. It gets the second from an access token whose scopes a resource owner or administrator granted. The two are checked separately: a caller can be correctly identified and still lack the permission for an operation.

The lab keeps that separation in its answers. A failed identity check returns 401 and becomes UNAUTHORIZED. A valid identity without the needed scope returns 403 and becomes FORBIDDEN. Both are decided before any injected fault and before any change to the fixture's records.

## The synthetic records

Each profile name selects a fixed record held in memory by `integration_lab/identity.py`. The fixture checks every request against the record:

| Field | Operator value | Checked against | Concept it stands for |
|---|---|---|---|
| `issuer` | `lab-issuer` | the one expected issuer | the issuer of an OpenID Connect ID token or a SAML 2.0 assertion |
| `audience` | `lab-items-api` | this fixture's own name | the audience restriction in the same assertions, or the resource a token is meant for |
| `expires_at` | 2000 | the fixed logical instant 1000 | an expiry time; the lab never reads a clock |
| `revoked` | false | must be false | revocation of a session or a token |
| `scopes` | `items.read`, `events.write` | `items.read` for GET, `events.write` for POST | OAuth 2.0 scope (RFC 6749 section 3.3) |
| `subject` | an invented label | not checked | the subject identifier of the authenticated party |

The other profiles differ from `operator` only in the named condition. `reader` has its own subject and `items.read` alone, `expired` expires at 999, `revoked` is revoked, `foreign` has the wrong issuer and `wrong_audience` names another audience. A profile name outside the closed list is never trusted. The input schema rejects it, and the fixture answers 400 or 401 if one arrives anyway.

## What is not modeled

There are no tokens, signatures, keys, grants, consent screens, sessions, discovery documents, federation or single sign-on. The lab makes no claim of conformance with OAuth 2.0, OpenID Connect or SAML 2.0. It models only the decisions those systems feed: whether the caller is accepted, and whether it may perform this operation.
