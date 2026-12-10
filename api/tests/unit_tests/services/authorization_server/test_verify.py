"""One bearer check for every MCP server: a token works only on the server it was issued for."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from constants.oauth_bearer import TOKEN_CACHE_KEY_FMT, SubjectType
from services.authorization_server.contracts import BearerVerifier, InvalidToken, sha256_hex
from tests.helpers.unit.knowledge_agent import World, revoke_form


@pytest.mark.parametrize("token_of", ["knowledge_dfoa", "knowledge_dfok"])
def test_a_cache_entry_that_does_not_state_its_grant_is_read_from_the_database(
    tokens: dict[str, str], verifier: BearerVerifier, world: World, token_of: str
) -> None:
    token = tokens[token_of]
    # Shaped as the Go server and pre-change Dify write it: no grant_id key.
    world.redis.setex(
        TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(token)),
        60,
        json.dumps(
            {
                "subject_email": "m@acme.test",
                "subject_issuer": "dify:account",
                "account_id": world.member,
                "token_id": str(uuid4()),
                "expires_at": None,
            }
        ),
    )
    with pytest.raises(InvalidToken):
        verifier.verify(token, resource="/openapi/v1/mcp")
    assert verifier.verify(token, resource="/openapi/v1/mcp/knowledge").grant_id


@pytest.mark.parametrize(
    ("token_of", "resource"),
    [
        ("knowledge_dfoa", "/openapi/v1/mcp/knowledge"),
        ("knowledge_dfoa", "/mcp/knowledge"),
        ("knowledge_dfok", "/mcp/knowledge"),
        ("openapi_dfoa", "/openapi/v1/mcp"),
        ("device_dfoe", "/openapi/v1/mcp"),
        ("device_dfoa", "/openapi/v1/mcp"),
    ],
)
def test_a_token_works_on_the_server_it_was_issued_for(
    tokens: dict[str, str], verifier: BearerVerifier, token_of: str, resource: str
) -> None:
    assert verifier.verify(tokens[token_of], resource=resource).token_id


@pytest.mark.parametrize(
    ("token_of", "resource"),
    [
        ("knowledge_dfok", "/openapi/v1/mcp"),
        ("knowledge_dfoa", "/openapi/v1/mcp"),
        ("openapi_dfoa", "/openapi/v1/mcp/knowledge"),
        ("device_dfoa", "/mcp/knowledge"),
        ("personal_dpat", "/mcp/knowledge"),
        ("refresh_dfor", "/openapi/v1/mcp/knowledge"),
    ],
)
def test_a_token_fails_on_any_other_server(
    tokens: dict[str, str], verifier: BearerVerifier, token_of: str, resource: str
) -> None:
    with pytest.raises(InvalidToken):
        verifier.verify(tokens[token_of], resource=resource)


def test_a_grant_token_carries_its_grant_and_a_device_token_its_subject(
    tokens: dict[str, str], verifier: BearerVerifier, world: World
) -> None:
    granted = verifier.verify(tokens["openapi_dfoa"], resource="/openapi/v1/mcp")
    assert (granted.scopes, granted.tenant_ids) == (frozenset({"openapi:read"}), frozenset({world.tenant}))
    device = verifier.verify(tokens["device_dfoa"], resource="/openapi/v1/mcp")
    assert (device.grant_id, device.tenant_ids, device.scopes) == (None, None, SubjectType.ACCOUNT.scopes)


def test_revoking_the_grant_ends_its_token_at_once(
    tokens: dict[str, str], verifier: BearerVerifier, world: World
) -> None:
    assert verifier.verify(tokens["openapi_dfoa"], resource="/openapi/v1/mcp").grant_id
    world.authorization.revoke_token(revoke_form(tokens["openapi_dfoa"]))
    with pytest.raises(InvalidToken):
        verifier.verify(tokens["openapi_dfoa"], resource="/openapi/v1/mcp")


def test_a_grant_token_never_leaves_a_positive_cache_entry(
    tokens: dict[str, str], verifier: BearerVerifier, world: World
) -> None:
    verifier.verify(tokens["openapi_dfoa"], resource="/openapi/v1/mcp")
    verifier.verify(tokens["knowledge_dfoa"], resource="/openapi/v1/mcp/knowledge")
    for token_of in ("openapi_dfoa", "knowledge_dfoa"):
        assert world.redis.get(TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex(tokens[token_of]))) is None
