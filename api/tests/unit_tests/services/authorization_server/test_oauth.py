"""Pure OAuth helpers: PKCE, redirect URIs, scopes, resources and metadata document URLs."""

from __future__ import annotations

import base64
import hashlib

from services.authorization_server.contracts import is_loopback_url
from services.authorization_server.oauth import (
    is_client_metadata_url,
    parse_requested_scopes,
    redirect_uri_matches,
    same_resource,
    validate_redirect_uri,
    verify_pkce,
)
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE


# spec: knowledge-agent-access/wrong-pkce-verifier
def test_pkce_s256_only() -> None:
    verifier = "a" * 43
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert verify_pkce(verifier, challenge)
    assert not verify_pkce("b" * 43, challenge)
    assert not verify_pkce("short", challenge)
    assert not verify_pkce(None, challenge)


# spec: knowledge-agent-access/plain-http-redirect-to-a-remote-host
def test_redirect_uris_that_are_not_plain_https_or_loopback_urls_are_refused() -> None:
    for refused in (
        None,
        7,
        "",
        "https://app.example/" + "c" * 2048,
        "http://[::1/callback",
        "https://user:secret@app.example/cb",
        "https://user@app.example/cb",
        "https:///cb",
        "ftp://127.0.0.1/cb",
        "http://app.example/cb",
        "https://app.example/cb#x",
        "myapp://cb",
    ):
        assert validate_redirect_uri(refused) is None, refused
    for accepted in ("http://[::1]:8080/cb", "http://localhost/cb", "https://app.example/cb?x=1"):
        assert validate_redirect_uri(accepted) == accepted


# spec: knowledge-agent-access/loopback-port-differs
def test_a_redirect_matches_exactly_or_on_a_loopback_host_with_any_port() -> None:
    registered = ["https://app.example/cb", "http://localhost/callback?x=1"]
    assert redirect_uri_matches(registered, "https://app.example/cb")
    assert redirect_uri_matches(registered, "http://localhost:4000/callback?x=1")
    assert not redirect_uri_matches(registered, "http://localhost:4000/callback?x=2")
    assert not redirect_uri_matches(registered, "http://127.0.0.1:4000/callback?x=1")
    assert not redirect_uri_matches(registered, "https://app.example:8443/cb")
    assert not redirect_uri_matches(["https://app.example/cb"], "http://localhost/cb")
    # A URL that cannot be parsed matches nothing instead of failing the request.
    assert not redirect_uri_matches(registered, "http://[::1/callback")
    assert not is_loopback_url("http://[::1/callback")
    assert not is_loopback_url("https://localhost/callback")


def test_only_https_urls_with_a_path_and_no_credentials_are_metadata_documents() -> None:
    assert is_client_metadata_url("https://agent.example/oauth/client.json")
    for refused in (
        "dfokc_abc",
        "https://[agent.example/client.json",
        "https://agent.example/" + "c" * 2048,
        "https://agent.example/client.json#fragment",
        "https://user:secret@agent.example/client.json",
        "https://user@agent.example/client.json",
        "https://agent.example",
    ):
        assert not is_client_metadata_url(refused), refused


def test_unknown_scopes_are_dropped_and_a_trailing_slash_names_the_same_resource() -> None:
    scopes, default = KNOWLEDGE_RESOURCE.scopes, KNOWLEDGE_RESOURCE.default_scope
    assert parse_requested_scopes("knowledge:read workspace:write", scopes, default) == ["knowledge:read"]
    assert parse_requested_scopes(None, scopes, default) == ["knowledge:read"]
    assert same_resource("https://dify.test/mcp/knowledge/", "https://dify.test/mcp/knowledge")
