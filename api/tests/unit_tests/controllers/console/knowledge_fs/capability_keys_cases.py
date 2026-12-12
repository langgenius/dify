"""Requests the public-key route is checked with, for each way the issuer can be configured."""

from __future__ import annotations

from services.knowledge_fs_capability import KnowledgeFSCapabilityConfigurationError
from tests.helpers.unit.knowledge_fs_console_engines import PUBLIC_JWK
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase

RESOURCES: tuple[tuple[str, str], ...] = (("KnowledgeFSJWKSApi", "/knowledge-fs/.well-known/jwks.json"),)

JWKS = "/console/api/knowledge-fs/.well-known/jwks.json"

CASES: dict[str, RouteCase] = {
    "published": RouteCase("GET", JWKS),
    "disabled": RouteCase("GET", JWKS, enabled=False),
    "rate_limited": RouteCase("GET", JWKS, rate_limited=True),
    "not_configured": RouteCase("GET", JWKS, engine={"keys.create": lambda: None}),
    "misconfigured": RouteCase(
        "GET", JWKS, engine={"keys.create": lambda: KnowledgeFSCapabilityConfigurationError("missing key")}
    ),
    "two_keys": RouteCase(
        "GET",
        JWKS,
        engine={"keys.public_jwks": lambda: {"keys": [dict(PUBLIC_JWK), {**PUBLIC_JWK, "kid": "kid-2"}]}},
    ),
    "no_keys": RouteCase("GET", JWKS, engine={"keys.public_jwks": lambda: {"keys": []}}),
}
