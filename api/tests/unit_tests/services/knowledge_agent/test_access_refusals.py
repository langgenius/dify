"""Knowledge-agent connections: what each request is refused for, and what a refusal leaves behind."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import TypedDict

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountRole
from models.account import TenantAccountJoin
from models.oauth import OAuthAccessToken, OAuthGrant
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.contracts import ClientMetadataFetcher, ConsentSection, is_loopback_url
from services.authorization_server.errors import AuthorizationServerError, OAuthError
from services.authorization_server.oauth import (
    is_client_metadata_url,
    redirect_uri_matches,
    validate_redirect_uri,
)
from services.knowledge_agent.contracts import (
    GrantAccount,
    KnowledgeAgentPrincipal,
    PersonalToken,
    WorkspaceConnections,
)
from services.knowledge_agent.errors import AgentAccessDisabledError, InvalidBearerError, KnowledgeAgentError
from services.knowledge_agent.oauth import PERSONAL_TOKEN_DEFAULT_DAYS
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    MCP_URL,
    SETTINGS,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    authorize,
    bearer_refusal,
    client_registry,
    code_form,
    console,
    exchange,
    http_status,
    knowledge_agent_world,
    openapi_server,
    pkce,
    register,
    token_request,
)

METADATA_URL = "https://agent.example/oauth/client.json"

_HANDBOOK = {ConsentSection.KNOWLEDGE_BASES: {"knowledge_base_ids": ["kb-handbook"]}}


class ConsentView(TypedDict):
    agent_access_enabled: bool
    client: dict[str, str]
    scopes: list[str]


class MovableClock:
    """The services' clock: starts now and moves only when a test says so."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, by: timedelta) -> None:
        self.now += by


@pytest.fixture
def clock() -> MovableClock:
    return MovableClock()


@pytest.fixture
def openapi() -> DeploymentSwitch:
    return DeploymentSwitch()


@pytest.fixture
def world(
    sqlite_session_factory: sessionmaker[Session], clock: MovableClock, openapi: DeploymentSwitch
) -> Iterator[World]:
    redis = FakeRedis()
    server = openapi_server(switch=openapi)
    with knowledge_agent_world(sqlite_session_factory, redis, clock=clock, other_resources=[server]) as built:
        yield built


def _request(client_id: object, **overrides: object) -> dict[str, object]:
    """A valid authorization request of ``client_id``, with the given parameters replaced."""
    _, challenge = pkce()
    return {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        **overrides,
    }


def _describe(world: World, params: dict[str, object]) -> ConsentView:
    described = world.authorization.describe(account_id=world.member, tenant_id=world.tenant, params=params, urls=URLS)
    return {
        "agent_access_enabled": described["sections"][ConsentSection.KNOWLEDGE_BASES]["agent_access_enabled"],
        "client": described["client"],
        "scopes": described["scopes"],
    }


def _refused_request(world: World, params: dict[str, object]) -> AuthorizationServerError:
    with pytest.raises(AuthorizationServerError) as error:
        _describe(world, params)
    return error.value


def _token_error(world: World, form: Mapping[str, object]) -> OAuthError:
    with pytest.raises(OAuthError) as error:
        world.authorization.exchange_token(dict(form), URLS)
    return error.value


def _personal_token(
    world: World,
    *,
    name: str = "CI",
    knowledge_base_ids: tuple[str, ...] = ("kb-handbook",),
    expires_in_days: int | None = PERSONAL_TOKEN_DEFAULT_DAYS,
) -> PersonalToken:
    return world.agent_connections.create_personal_token(
        console(world), token_request(*knowledge_base_ids, name=name, expires_in_days=expires_in_days)
    )


def _refused_token(
    world: World,
    *,
    name: str = "CI",
    knowledge_base_ids: tuple[str, ...] = ("kb-handbook",),
    expires_in_days: int | None = PERSONAL_TOKEN_DEFAULT_DAYS,
) -> KnowledgeAgentError:
    with pytest.raises(KnowledgeAgentError) as error:
        _personal_token(world, name=name, knowledge_base_ids=knowledge_base_ids, expires_in_days=expires_in_days)
    return error.value


def _live_grants(world: World) -> list[str]:
    with world.sessions() as session:
        return list(session.scalars(select(OAuthGrant.id).where(OAuthGrant.revoked_at.is_(None))))


# -- The authorization request -----------------------------------------------------------------------


def test_an_authorization_request_must_ask_for_a_code_and_name_a_known_client(world: World) -> None:
    client_id = register(world)
    implicit = _refused_request(world, _request(client_id, response_type="token"))
    assert (http_status(implicit), implicit.code) == (422, "unsupported_response_type")
    absent = _refused_request(world, {key: value for key, value in _request(client_id).items() if key != "client_id"})
    assert (http_status(absent), absent.code, absent.message) == (422, "invalid_client", "client_id is required")
    for missing in ("", 7, None):
        assert _refused_request(world, _request(missing)).message == "client_id is required"
    unknown = _refused_request(world, _request("dfokc_never_registered"))
    assert (http_status(unknown), unknown.code, unknown.message) == (422, "invalid_client", "Unknown client")
    # A plain-HTTP URL is not a metadata document address, so it is looked up as a registered id.
    assert _refused_request(world, _request("http://agent.example/client.json")).message == "Unknown client"


def test_state_is_echoed_when_it_is_a_string_and_refused_when_it_is_too_long(world: World) -> None:
    client_id = register(world)

    def decide(state: object) -> str:
        return world.authorization.decide(
            account_id=world.member,
            tenant_id=world.tenant,
            body={**_request(client_id, state=state), "approve": False},
            urls=URLS,
        )["redirect_to"]

    assert "state=" + "s" * 1024 in decide("s" * 1024)
    # Not a string: there is nothing to echo, and the request is otherwise fine.
    for ignored in (42, "", None):
        redirect = decide(ignored)
        assert "state=" not in redirect
        assert redirect.startswith(f"{CALLBACK}?iss=")
        assert redirect.endswith("error=access_denied")
    with pytest.raises(AuthorizationServerError) as error:
        decide("s" * 1025)
    assert (http_status(error.value), error.value.code, error.value.message) == (
        422,
        "invalid_request",
        "state is too long",
    )


def test_an_empty_resource_and_this_servers_own_resource_are_accepted(world: World) -> None:
    client_id = register(world)
    for resource in ("", None, MCP_URL, f"{MCP_URL}/"):
        assert _describe(world, _request(client_id, resource=resource))["scopes"] == ["knowledge:read"]
    for foreign in ("https://other.example/mcp/knowledge", ["https://dify.test/mcp/knowledge"]):
        assert _refused_request(world, _request(client_id, resource=foreign)).code == "invalid_target"
    asked = _describe(world, _request(client_id, scope="knowledge:read profile"))
    assert asked["scopes"] == ["knowledge:read"]
    assert _describe(world, _request(client_id, scope=["knowledge:read"]))["scopes"] == ["knowledge:read"]


# -- The token endpoint ------------------------------------------------------------------------------


def test_the_token_endpoint_refuses_unknown_grant_types_and_incomplete_code_requests(world: World) -> None:
    flow = authorize(world, client_id=register(world), spaces=["kb-handbook"])
    for grant_type in ("password", "client_credentials", None, ["authorization_code"]):
        unsupported = _token_error(world, {**code_form(flow), "grant_type": grant_type})
        assert (unsupported.code, http_status(unsupported)) == ("unsupported_grant_type", 400)
    incomplete: list[dict[str, object]] = [
        {key: value for key, value in code_form(flow).items() if key != "code"},
        {**code_form(flow), "code": ""},
        {**code_form(flow), "code": ["x"]},
        {key: value for key, value in code_form(flow).items() if key != "client_id"},
        {**code_form(flow), "client_id": 7},
    ]
    for form in incomplete:
        missing = _token_error(world, form)
        assert (missing.code, missing.message) == ("invalid_request", "code and client_id are required")
    assert _live_grants(world) == []
    # None of these refusals spent the code.
    assert exchange(world, flow)["access_token"].startswith("dfoa_")


def test_the_token_endpoint_is_closed_while_the_deployment_switch_is_off(world: World) -> None:
    client_id = register(world)
    flow = authorize(world, client_id=client_id, spaces=["kb-handbook"])
    world.deployment.on = False
    closed = _token_error(world, code_form(flow))
    assert (closed.code, closed.message, http_status(closed)) == (
        "invalid_request",
        "MCP connections are not enabled",
        400,
    )
    assert _live_grants(world) == []
    world.deployment.on = True
    tokens = exchange(world, flow)
    world.deployment.on = False
    refresh = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}
    assert _token_error(world, refresh).message == "MCP connections are not enabled"
    world.deployment.on = True
    # The refusal did not rotate the refresh token.
    assert world.authorization.exchange_token(refresh, URLS)["refresh_token"] != tokens["refresh_token"]


@pytest.mark.parametrize(
    ("change", "error", "description"),
    [
        ({"client_id": "other"}, "invalid_grant", "The authorization code is invalid"),
        (
            {"redirect_uri": "http://127.0.0.1:33418/elsewhere"},
            "invalid_grant",
            "redirect_uri does not match the authorization",
        ),
        ({"resource": "https://other.example/mcp"}, "invalid_target", "resource does not match the authorization"),
        ({"code_verifier": "v" * 43}, "invalid_grant", "PKCE verification failed"),
    ],
)
def test_a_code_presented_with_the_wrong_details_is_burnt_and_issues_nothing(
    world: World, change: dict[str, str], error: str, description: str
) -> None:
    client_id = register(world)
    other = register(world, "Another client")
    flow = authorize(world, client_id=client_id, spaces=["kb-handbook"])
    form = {**code_form(flow), **change}
    if form["client_id"] == "other":
        form["client_id"] = other
    refused = _token_error(world, form)
    assert (refused.code, refused.message, http_status(refused)) == (error, description, 400)
    assert _live_grants(world) == []
    # The code is gone for the rightful client too, and nothing is left to revoke on a replay.
    again = _token_error(world, code_form(flow))
    assert (again.code, again.message) == ("invalid_grant", "The authorization code is invalid or expired")
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]


def test_a_code_is_redeemed_with_the_redirect_uri_it_was_issued_for(world: World) -> None:
    flow = authorize(world, client_id=register(world), spaces=["kb-handbook"])
    tokens = world.authorization.exchange_token({**code_form(flow), "redirect_uri": CALLBACK, "resource": ""}, URLS)
    principal = world.authentication.authenticate(tokens["access_token"])
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert principal.control_space_ids == ("kb-handbook",)
    assert principal.client_name == "Claude Code"


def test_only_a_refresh_token_this_server_issued_and_still_holds_can_be_rotated(
    world: World, clock: MovableClock
) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))

    def refresh(token: object) -> dict[str, object]:
        return {"grant_type": "refresh_token", "refresh_token": token, "client_id": client_id}

    for foreign in (tokens["access_token"], "", None, "dfokr_never_issued"):
        invalid = _token_error(world, refresh(foreign))
        assert (invalid.code, invalid.message) == ("invalid_grant", "The refresh token is invalid")
    assert isinstance(world.authentication.authenticate(tokens["access_token"]), KnowledgeAgentPrincipal)

    clock.advance(SETTINGS.refresh_token_ttl)
    expired = _token_error(world, refresh(tokens["refresh_token"]))
    assert (expired.code, expired.message) == ("invalid_grant", "The refresh token is no longer valid")
    # Expiry is not reuse: the connection is left alone and nothing was rotated.
    assert len(_live_grants(world)) == 1
    clock.advance(-timedelta(seconds=1))
    assert world.authorization.exchange_token(refresh(tokens["refresh_token"]), URLS)["access_token"].startswith(
        "dfoa_"
    )


def test_a_member_who_left_the_workspace_cannot_refresh(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == world.member))
    gone = _token_error(
        world, {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}
    )
    assert (gone.code, gone.message) == ("invalid_grant", "The refresh token is no longer valid")
    assert bearer_refusal(world, tokens["access_token"]) is InvalidBearerError


def test_a_grant_of_another_resource_cannot_be_refreshed_here(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.execute(update(OAuthGrant).values(resource="/openapi/v1"))
    foreign = _token_error(
        world, {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}
    )
    assert (foreign.code, foreign.message) == ("invalid_grant", "The refresh token is invalid")
    assert len(_live_grants(world)) == 1


def test_revocation_needs_a_token_and_an_access_token_ends_the_connection_too(world: World) -> None:
    tokens = exchange(world, authorize(world, client_id=register(world), spaces=["kb-handbook"]))
    forms: list[dict[str, object]] = [{}, {"token": ""}, {"token": ["dfok_x"]}, {"token_type_hint": "access_token"}]
    for form in forms:
        with pytest.raises(OAuthError) as error:
            world.authorization.revoke_token(form)
        assert (error.value.code, error.value.message) == ("invalid_request", "token is required")
    assert isinstance(world.authentication.authenticate(tokens["access_token"]), KnowledgeAgentPrincipal)
    world.authorization.revoke_token({"token": tokens["access_token"]})
    assert bearer_refusal(world, tokens["access_token"]) is InvalidBearerError
    assert _live_grants(world) == []


# -- Clients -----------------------------------------------------------------------------------------


def test_registration_requires_the_authorization_code_grant_and_cleans_the_client_name(world: World) -> None:
    uris = ["http://127.0.0.1/callback"]
    refused_grant_types: list[object] = [["refresh_token"], list[str](), "authorization_code"]
    for grant_types in refused_grant_types:
        with pytest.raises(OAuthError) as error:
            world.authorization.register_client(
                {"redirect_uris": uris, "grant_types": grant_types}, ip_address="10.0.0.1"
            )
        assert (error.value.code, http_status(error.value)) == ("invalid_client_metadata", 400)
        assert error.value.retry_after is None

    def name_of(raw: object) -> str:
        registered = world.authorization.register_client(
            {"redirect_uris": uris, "client_name": raw, "grant_types": ["authorization_code", "refresh_token"]},
            ip_address="10.0.0.2",
        )
        assert registered["grant_types"] == ["authorization_code", "refresh_token"]
        return registered["client_name"]

    assert name_of(" Claude\x00 Code\n") == "Claude Code"
    assert name_of("\x1b\x7f  ") == "MCP client"
    assert name_of(None) == "MCP client"
    assert name_of(["Claude"]) == "MCP client"
    assert name_of("n" * 300) == "n" * 120
    with pytest.raises(OAuthError) as error:
        world.authorization.register_client({"redirect_uris": []}, ip_address="10.0.0.3")
    assert error.value.code == "invalid_redirect_uri"


def test_a_client_may_list_any_number_of_redirect_uris(world: World) -> None:
    """Regression: a client listing more than 10 (MCPJam lists 18) was refused; only the size is capped."""
    many = [f"https://app{n}.agent.example/callback" for n in range(18)]
    registered = world.authorization.register_client({"redirect_uris": many}, ip_address="10.0.0.4")
    assert registered["redirect_uris"] == many

    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": many}
    described = _describe(world, _request(METADATA_URL, redirect_uri=many[-1]))
    assert described["client"]["kind"] == "cimd"


def test_a_metadata_document_is_reused_for_a_day_then_refreshed_and_survives_an_outage(
    world: World, clock: MovableClock
) -> None:
    def name_now() -> object:
        described = _describe(world, _request(METADATA_URL, redirect_uri="http://localhost:61000/callback"))
        return described["client"]

    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": ["http://localhost/callback"]}
    # No client_name in the document: the host the document lives on is shown instead.
    assert name_now() == {"kind": "cimd", "name": "agent.example", "redirect_host": "localhost:61000"}

    world.documents[METADATA_URL] = {
        "client_id": METADATA_URL,
        "client_name": "Example Agent",
        "redirect_uris": ["http://localhost/callback"],
    }
    clock.advance(timedelta(hours=23, minutes=59))
    assert name_now() == {"kind": "cimd", "name": "agent.example", "redirect_host": "localhost:61000"}
    clock.advance(timedelta(minutes=1))
    assert name_now() == {"kind": "cimd", "name": "Example Agent", "redirect_host": "localhost:61000"}

    # The metadata host is down when the copy goes stale: the known client keeps working.
    del world.documents[METADATA_URL]
    clock.advance(timedelta(days=2))
    assert name_now() == {"kind": "cimd", "name": "Example Agent", "redirect_host": "localhost:61000"}
    # A client nobody has seen cannot be vouched for by a host that is down.
    unknown = _refused_request(world, _request("https://agent.example/other.json"))
    assert (unknown.code, unknown.message) == ("invalid_client", "The client metadata document could not be fetched")


@pytest.mark.parametrize(
    "redirect_uris",
    [None, [], "http://localhost/callback", ["http://evil.example/cb"], [7]],
)
def test_a_metadata_document_must_list_usable_redirect_uris(world: World, redirect_uris: object) -> None:
    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": redirect_uris}
    refused = _refused_request(world, _request(METADATA_URL))
    assert (http_status(refused), refused.code) == (422, "invalid_client")
    assert refused.message == "The client metadata document has invalid redirect URIs"


def _boom(_url: str) -> tuple[int, bytes]:
    raise TimeoutError("metadata host did not answer")


@pytest.mark.parametrize(
    ("fetcher", "message"),
    [
        (None, "Client metadata documents are not supported"),
        (_boom, "The client metadata document could not be fetched"),
        (lambda _url: (503, b"{}"), "The client metadata document could not be fetched"),
        (
            lambda _url: (200, b" " * (CLIENT_METADATA_MAX_BYTES + 1)),
            "The client metadata document could not be fetched",
        ),
        (lambda _url: (200, b"<html>not json</html>"), "The client metadata document is not valid JSON"),
        (
            lambda _url: (200, json.dumps([{"client_id": METADATA_URL}]).encode()),
            "The client metadata document names a different client",
        ),
    ],
    ids=["unsupported", "fetch-raises", "status-503", "oversized", "not-json", "not-an-object"],
)
def test_a_metadata_document_that_cannot_be_trusted_is_an_invalid_client_and_is_not_stored(
    sqlite_session_factory: sessionmaker[Session], fetcher: ClientMetadataFetcher | None, message: str
) -> None:
    registry = client_registry(sqlite_session_factory, fetch_client_metadata=fetcher)
    for _ in range(2):
        with pytest.raises(AuthorizationServerError) as error:
            registry.resolve(METADATA_URL)
        assert (http_status(error.value), error.value.code, error.value.message) == (422, "invalid_client", message)


# -- URL rules ---------------------------------------------------------------------------------------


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
    ):
        assert validate_redirect_uri(refused) is None, refused
    for accepted in ("http://[::1]:8080/cb", "http://localhost/cb", "https://app.example/cb?x=1"):
        assert validate_redirect_uri(accepted) == accepted


def test_a_redirect_matches_exactly_or_on_a_loopback_host_with_any_port() -> None:
    registered = ["https://app.example/cb", "http://localhost/callback?x=1"]
    assert redirect_uri_matches(registered, "https://app.example/cb")
    assert redirect_uri_matches(registered, "http://localhost:4000/callback?x=1")
    assert not redirect_uri_matches(registered, "http://localhost:4000/callback?x=2")
    assert not redirect_uri_matches(registered, "http://127.0.0.1:4000/callback?x=1")
    assert not redirect_uri_matches(["https://app.example/cb"], "http://localhost/cb")
    # A URL that cannot be parsed matches nothing instead of failing the request.
    assert not redirect_uri_matches(registered, "http://[::1/callback")
    assert not is_loopback_url("http://[::1/callback")
    assert not is_loopback_url("https://localhost/callback")


def test_only_https_urls_with_a_path_and_no_credentials_are_metadata_documents() -> None:
    assert is_client_metadata_url(METADATA_URL)
    for refused in (
        "https://[agent.example/client.json",
        "https://agent.example/" + "c" * 2048,
        "https://agent.example/client.json#fragment",
        "https://user:secret@agent.example/client.json",
        "https://user@agent.example/client.json",
        "https://agent.example",
    ):
        assert not is_client_metadata_url(refused), refused


# -- Personal tokens and the switches ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["", "   ", "n" * 101])
def test_a_personal_token_needs_a_name_of_at_most_100_characters(world: World, name: str) -> None:
    refused = _refused_token(world, name=name)
    assert (http_status(refused), refused.code) == (422, "invalid_name")
    assert _live_grants(world) == []


def test_a_personal_token_name_is_trimmed_and_its_lifetime_is_bounded(world: World) -> None:
    created = _personal_token(world, name="  Laptop  ", expires_in_days=365)
    assert created.grant.name == "Laptop"
    for days in (-1, 0, 366):
        refused = _refused_token(world, expires_in_days=days)
        assert (http_status(refused), refused.code) == (422, "invalid_expiry")
    assert len(_live_grants(world)) == 1


@pytest.mark.parametrize(
    ("chosen", "message"),
    [
        (None, "Choose between 1 and 100 knowledge bases"),
        ([], "Choose between 1 and 100 knowledge bases"),
        ("kb-handbook", "Choose between 1 and 100 knowledge bases"),
        ([f"kb-{number}" for number in range(101)], "Choose between 1 and 100 knowledge bases"),
        (["kb-handbook", 7], "Knowledge base ids must be strings"),
        (["kb-handbook", ""], "Knowledge base ids must be strings"),
    ],
)
def test_the_chosen_knowledge_bases_must_be_one_to_a_hundred_ids(world: World, chosen: object, message: str) -> None:
    # The consent page hands the policy the member's answer as it arrived.
    with pytest.raises(KnowledgeAgentError) as error:
        world.policy.check_knowledge_bases(account_id=world.member, tenant_id=world.tenant, raw=chosen)
    refused = error.value
    assert (http_status(refused), refused.code, refused.message) == (422, "invalid_knowledge_bases", message)
    # Malformed choices are refused before anyone's permissions are looked up.
    assert world.spaces.calls == []
    assert _live_grants(world) == []


def test_a_choice_names_the_bases_that_are_unavailable_and_repeats_are_chosen_once(world: World) -> None:
    refused = _refused_token(world, knowledge_base_ids=("kb-handbook", "kb-unshared", "kb-gone"))
    assert (http_status(refused), refused.code) == (422, "invalid_knowledge_bases")
    assert refused.details == {"knowledge_base_ids": ["kb-unshared", "kb-gone"]}
    created = _personal_token(world, knowledge_base_ids=("kb-finance", "kb-handbook", "kb-finance"))
    assert sorted(created.grant.knowledge_base_ids) == ["kb-finance", "kb-handbook"]


def test_with_the_deployment_switch_off_nothing_can_be_created_and_bearers_are_refused(
    world: World, openapi: DeploymentSwitch
) -> None:
    client_id = register(world)
    token = _personal_token(world).token
    world.deployment.on = False
    openapi.on = False

    unavailable = _refused_token(world)
    assert (http_status(unavailable), unavailable.code) == (404, "agent_access_unavailable")
    with pytest.raises(AuthorizationServerError) as required:
        world.authorization.require_enabled()
    assert http_status(required.value) == 404
    assert _refused_request(world, _request(client_id)).code == "agent_access_unavailable"
    with pytest.raises(AuthorizationServerError) as decided:
        world.authorization.decide(
            account_id=world.member,
            tenant_id=world.tenant,
            body={**_request(client_id), "approve": True, "sections": _HANDBOOK},
            urls=URLS,
        )
    assert decided.value.code == "agent_access_unavailable"
    assert bearer_refusal(world, token) is InvalidBearerError
    # The member still sees their connection, and that the feature is off.
    mine = world.agent_connections.list_mine(console(world), urls=URLS)
    assert mine.available is False
    assert [grant.name for grant in mine.grants] == ["CI"]
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]

    world.deployment.on = True
    openapi.on = True
    world.authorization.require_enabled()
    assert isinstance(world.authentication.authenticate(token), KnowledgeAgentPrincipal)


def test_only_workspace_admins_see_and_set_the_workspace_switch(world: World) -> None:
    for role in (TenantAccountRole.NORMAL, TenantAccountRole.EDITOR, None):
        with pytest.raises(KnowledgeAgentError) as read:
            world.agent_connections.workspace_settings(console(world, world.admin), role=role)
        assert (http_status(read.value), read.value.code) == (403, "permission_denied")
        with pytest.raises(KnowledgeAgentError) as write:
            world.agent_connections.update_workspace_settings(console(world), role=role, enabled=False)
        assert (http_status(write.value), write.value.code) == (403, "permission_denied")
    assert world.agent_connections.workspace_settings(
        console(world, world.admin), role=TenantAccountRole.ADMIN
    ) == WorkspaceConnections(agent_access_enabled=True, grants=())


def test_the_workspace_switch_stops_new_and_existing_connections_until_it_is_turned_back_on(world: World) -> None:
    client_id = register(world)
    token = _personal_token(world, name="Laptop").token

    def switch(enabled: bool) -> WorkspaceConnections:
        return world.agent_connections.update_workspace_settings(
            console(world, world.admin), role=TenantAccountRole.OWNER, enabled=enabled
        )

    off = switch(False)
    assert off.agent_access_enabled is False
    # The admin view names every member's connection and whose it is.
    assert [(grant.name, grant.account) for grant in off.grants] == [
        ("Laptop", GrantAccount(id=world.member, name="Mia", email="mia@example.com"))
    ]
    assert bearer_refusal(world, token) is AgentAccessDisabledError
    disabled = _refused_token(world)
    assert (http_status(disabled), disabled.code) == (403, "agent_access_disabled")
    # The consent page still opens, and says the switch is off; approving is what is refused.
    assert _describe(world, _request(client_id))["agent_access_enabled"] is False
    with pytest.raises(AuthorizationServerError) as approved:
        world.authorization.decide(
            account_id=world.member,
            tenant_id=world.tenant,
            body={**_request(client_id), "approve": True, "sections": _HANDBOOK},
            urls=URLS,
        )
    assert (http_status(approved.value), approved.value.code) == (403, "agent_access_disabled")
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]
    assert world.agent_connections.list_mine(console(world), urls=URLS).agent_access_enabled is False

    # Turning it back on changes the same setting: the connection works again without reconnecting.
    assert switch(True).agent_access_enabled is True
    assert isinstance(world.authentication.authenticate(token), KnowledgeAgentPrincipal)
    assert _personal_token(world, name="Phone").grant.name == "Phone"


def test_a_connection_ended_just_after_its_bases_were_changed_reads_as_not_found(world: World) -> None:
    grant_id = _personal_token(world).grant.id
    pending = [True]

    def disconnect_once(_session: Session) -> None:
        if pending:
            pending.clear()
            world.agent_connections.revoke_grant(console(world, world.admin), grant_id, role=TenantAccountRole.OWNER)

    # An admin disconnects the member between the write and the answer that would describe it.
    event.listen(world.sessions, "after_commit", disconnect_once)
    try:
        with pytest.raises(KnowledgeAgentError) as error:
            world.agent_connections.update_grant(console(world), grant_id, knowledge_base_ids=("kb-finance",))
    finally:
        event.remove(world.sessions, "after_commit", disconnect_once)
    assert (http_status(error.value), error.value.code) == (404, "agent_grant_not_found")
    assert pending == []
    assert _live_grants(world) == []


# -- Bearers -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("token_of", ["knowledge_dfok", "knowledge_dfoa"])
def test_a_live_knowledge_token_of_either_prefix_authenticates(
    world: World, tokens: dict[str, str], token_of: str
) -> None:
    assert isinstance(world.authentication.authenticate(tokens[token_of]), KnowledgeAgentPrincipal)


@pytest.mark.parametrize("token_of", ["openapi_dfoa", "device_dfoa", "personal_dpat"])
def test_a_token_of_another_server_is_401_on_knowledge(world: World, tokens: dict[str, str], token_of: str) -> None:
    assert bearer_refusal(world, tokens[token_of]) is InvalidBearerError


def test_a_bearer_whose_row_is_gone_is_refused_even_while_it_is_still_cached(world: World) -> None:
    created = _personal_token(world)
    assert isinstance(world.authentication.authenticate(created.token), KnowledgeAgentPrincipal)
    with world.sessions.begin() as session:
        session.execute(delete(OAuthAccessToken).where(OAuthAccessToken.grant_id == created.grant.id))
    assert bearer_refusal(world, created.token) is InvalidBearerError


def test_the_bases_of_a_connection_are_narrowed_before_anything_is_looked_up(world: World) -> None:
    created = _personal_token(world, knowledge_base_ids=("kb-handbook", "kb-finance"))
    principal = world.authentication.authenticate(created.token)
    assert isinstance(principal, KnowledgeAgentPrincipal)
    world.spaces.calls.clear()

    # A base the connection was not given is never asked about, readable or not.
    assert world.policy.knowledge_bases_for(principal, among=["kb-board", "kb-unknown"]) == set()
    assert world.policy.knowledge_bases_for(principal, among=[]) == set()
    assert world.spaces.calls == []

    assert world.policy.knowledge_bases_for(principal, among=["kb-finance", "kb-board"]) == {"kb-finance"}
    assert world.spaces.calls == [("readable", ("kb-finance",)), ("blocked", ("kb-finance",))]

    # Nothing readable any more: the per-base switches are not consulted at all.
    world.spaces.calls.clear()
    world.spaces.readable_ids.clear()
    assert world.policy.knowledge_bases_for(principal) == set()
    assert world.spaces.calls == [("readable", ("kb-finance", "kb-handbook"))]

    world.spaces.readable_ids.update({"kb-handbook", "kb-finance"})
    world.spaces.blocked_ids.add("kb-finance")
    assert world.policy.knowledge_bases_for(principal) == {"kb-handbook"}
