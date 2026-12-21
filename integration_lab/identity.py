"""A local test identity provider: each closed profile maps to one fixed synthetic identity record.

The record only models the decisions a real service makes. There are no tokens, signatures or keys, and a
profile label is not proof of identity. See docs/adr/0001-mock-is-not-an-authentication-boundary.md.
"""
from types import MappingProxyType

ISSUER = "lab-issuer"
AUDIENCE = "lab-items-api"
LOGICAL_NOW = 1000
READ = "items.read"
WRITE = "events.write"

_OPERATOR = MappingProxyType({"subject": "svc-operator", "issuer": ISSUER, "audience": AUDIENCE, "expires_at": 2000,
                              "revoked": False, "scopes": frozenset({READ, WRITE})})


def _variant(**changes):
    record = dict(_OPERATOR)
    record.update(changes)
    return MappingProxyType(record)


IDENTITIES = MappingProxyType({
    "operator": _OPERATOR,
    "reader": _variant(subject="svc-reader", scopes=frozenset({READ})),
    "expired": _variant(expires_at=LOGICAL_NOW - 1),
    "revoked": _variant(revoked=True),
    "foreign": _variant(issuer="other-issuer"),
    "wrong_audience": _variant(audience="another-api"),
})


def authorize(profile, scope):
    """Return None when allowed, 401 for an invalid identity or 403 for a missing permission."""
    record = IDENTITIES.get(profile)
    if record is None:
        return 401
    if (record["issuer"] != ISSUER or record["audience"] != AUDIENCE or record["expires_at"] <= LOGICAL_NOW
            or record["revoked"]):
        return 401
    if scope not in record["scopes"]:
        return 403
    return None
