"""Pure OAuth helpers: PKCE, redirect URIs, scopes, resources and metadata document URLs."""

from __future__ import annotations

import base64
import hashlib

from services.authorization_server.oauth import (
    is_client_metadata_url,
    parse_requested_scopes,
    redirect_uri_matches,
    same_resource,
    validate_redirect_uri,
    verify_pkce,
)
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE


def test_pkce_s256_only() -> None:
    verifier = "a" * 43
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert verify_pkce(verifier, challenge)
    assert not verify_pkce("b" * 43, challenge)
    assert not verify_pkce("short", challenge)
    assert not verify_pkce(None, challenge)


def test_redirect_uris_are_https_or_loopback_and_loopback_ports_may_vary() -> None:
    assert validate_redirect_uri("https://app.example/cb") == "https://app.example/cb"
    assert validate_redirect_uri("http://127.0.0.1:4000/cb") == "http://127.0.0.1:4000/cb"
    assert validate_redirect_uri("http://app.example/cb") is None
    assert validate_redirect_uri("https://app.example/cb#x") is None
    assert validate_redirect_uri("myapp://cb") is None
    registered = ["http://127.0.0.1/callback", "https://app.example/cb"]
    assert redirect_uri_matches(registered, "http://127.0.0.1:51234/callback")
    assert not redirect_uri_matches(registered, "http://127.0.0.1:51234/other")
    assert not redirect_uri_matches(registered, "http://localhost:51234/callback")
    assert not redirect_uri_matches(registered, "https://app.example:8443/cb")


def test_scopes_resources_and_metadata_urls() -> None:
    scopes, default = KNOWLEDGE_RESOURCE.scopes, KNOWLEDGE_RESOURCE.default_scope
    assert parse_requested_scopes("knowledge:read workspace:write", scopes, default) == ["knowledge:read"]
    assert parse_requested_scopes(None, scopes, default) == ["knowledge:read"]
    assert same_resource("https://dify.test/mcp/knowledge/", "https://dify.test/mcp/knowledge")
    assert is_client_metadata_url("https://claude.ai/oauth/client.json")
    assert not is_client_metadata_url("https://claude.ai/")
    assert not is_client_metadata_url("dfokc_abc")
