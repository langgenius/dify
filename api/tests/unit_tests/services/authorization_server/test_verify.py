"""One bearer check for every MCP server: a token works only on the server it was issued for."""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update

from constants.oauth_bearer import SubjectType, TokenType
from libs.datetime_utils import utc_now
from libs.helper import sha256_hex
from models.oauth import OAuthAccessToken
from repositories.oauth_token_repository import TOKEN_CACHE_KEY_FMT
from services.authorization_server.contracts import BearerVerifier, InvalidToken
from tests.helpers.unit.knowledge_agent import DeploymentSwitch, World, revoke_form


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
        ("device_dfoe", "/openapi/v1/mcp/knowledge"),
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


@pytest.mark.parametrize("token_type", [TokenType.OAUTH_ACCOUNT, TokenType.OAUTH_EXTERNAL_SSO])
def test_a_row_whose_account_binding_disagrees_with_its_type_is_refused(
    verifier: BearerVerifier, world: World, token_type: TokenType
) -> None:
    token = token_type.prefix + secrets.token_urlsafe(32)
    with world.sessions.begin() as session:
        session.add(
            OAuthAccessToken(
                subject_email="m@acme.test",
                client_id="difyctl",
                device_label="laptop",
                prefix=token_type.prefix,
                expires_at=utc_now() + timedelta(days=1),
                subject_issuer="https://idp.example.test",
                account_id=None if token_type.subject.bound_to_account else world.member,
                token_hash=sha256_hex(token),
            )
        )
    with pytest.raises(InvalidToken):
        verifier.verify(token, resource="/openapi/v1/mcp")


def test_a_grant_token_stops_while_its_server_is_off_and_a_device_token_does_not(
    tokens: dict[str, str], verifier: BearerVerifier, openapi: DeploymentSwitch
) -> None:
    openapi.on = False
    with pytest.raises(InvalidToken):
        verifier.verify(tokens["openapi_dfoa"], resource="/openapi/v1/mcp")
    assert verifier.verify(tokens["device_dfoa"], resource="/openapi/v1/mcp").token_id
    assert verifier.verify(tokens["knowledge_dfoa"], resource="/openapi/v1/mcp/knowledge").grant_id


def test_a_grant_on_a_row_with_no_account_is_refused(
    tokens: dict[str, str], verifier: BearerVerifier, world: World
) -> None:
    sso = TokenType.OAUTH_EXTERNAL_SSO.prefix + tokens["openapi_dfoa"].removeprefix(TokenType.OAUTH_ACCOUNT.prefix)
    with world.sessions.begin() as session:
        session.execute(
            update(OAuthAccessToken)
            .where(OAuthAccessToken.token_hash == sha256_hex(tokens["openapi_dfoa"]))
            .values(
                prefix=TokenType.OAUTH_EXTERNAL_SSO.prefix,
                token_hash=sha256_hex(sso),
                account_id=None,
                subject_issuer="https://idp.example.test",
            )
        )
    with pytest.raises(InvalidToken):
        verifier.verify(sso, resource="/openapi/v1/mcp")
