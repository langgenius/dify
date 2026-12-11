"""The authorization server: what each sign-in, token and client request is refused for, and what a refusal leaves."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import delete, update
from sqlalchemy.orm import Session, sessionmaker

from models.account import TenantAccountJoin
from models.oauth import OAuthGrant
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.contracts import (
    AuthorizationRequest,
    ClientKind,
    ClientMetadataFetcher,
    ConsentClient,
    ConsentPage,
    is_loopback_url,
)
from services.authorization_server.errors import (
    AuthorizationServerError,
    InvalidAuthorizationRequestError,
    OAuthError,
)
from services.authorization_server.oauth import (
    is_client_metadata_url,
    redirect_uri_matches,
    validate_redirect_uri,
)
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import InvalidBearerError
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    MCP_URL,
    SETTINGS,
    URLS,
    DeploymentSwitch,
    FakeRedis,
    MovableClock,
    World,
    authorize,
    bearer_refusal,
    client_registry,
    code_form,
    consent_answer,
    console,
    exchange,
    knowledge_agent_world,
    live_grants,
    openapi_server,
    register,
    sign_in_request,
    token_error,
)

METADATA_URL = "https://agent.example/oauth/client.json"


@pytest.fixture
def clock() -> MovableClock:
    return MovableClock()


@pytest.fixture
def world(
    sqlite_session_factory: sessionmaker[Session], clock: MovableClock, openapi: DeploymentSwitch
) -> Iterator[World]:
    with knowledge_agent_world(
        sqlite_session_factory, FakeRedis(), clock=clock, other_resources=[openapi_server(switch=openapi)]
    ) as built:
        yield built


def _describe(world: World, request: AuthorizationRequest) -> ConsentPage:
    return world.authorization.describe(console(world), request, urls=URLS)


def _refused_request(world: World, request: AuthorizationRequest) -> AuthorizationServerError:
    with pytest.raises(AuthorizationServerError) as error:
        _describe(world, request)
    return error.value


# -- The authorization request -----------------------------------------------------------------------


def test_an_authorization_request_must_ask_for_a_code_and_name_a_known_client(world: World) -> None:
    client_id = register(world)
    implicit = _refused_request(world, sign_in_request(client_id, response_type="token"))
    assert (type(implicit), implicit.code) == (InvalidAuthorizationRequestError, "unsupported_response_type")
    for missing in ("", None):
        absent = _refused_request(world, sign_in_request(missing))
        assert (type(absent), absent.code, absent.message) == (
            InvalidAuthorizationRequestError,
            "invalid_client",
            "client_id is required",
        )
    unknown = _refused_request(world, sign_in_request("dfokc_never_registered"))
    assert (type(unknown), unknown.code, unknown.message) == (
        InvalidAuthorizationRequestError,
        "invalid_client",
        "Unknown client",
    )
    # A plain-HTTP URL is not a metadata document address, so it is looked up as a registered id.
    assert _refused_request(world, sign_in_request("http://agent.example/client.json")).message == "Unknown client"


def test_state_is_echoed_when_it_is_given_and_refused_when_it_is_too_long(world: World) -> None:
    client_id = register(world)

    def decide(state: str | None) -> str:
        request = sign_in_request(client_id, state=state)
        return world.authorization.decide(console(world), request, consent_answer(approve=False), urls=URLS).redirect_to

    assert "state=" + "s" * 1024 in decide("s" * 1024)
    # Nothing to echo, and the request is otherwise fine.
    for ignored in ("", None):
        redirect = decide(ignored)
        assert "state=" not in redirect
        assert redirect.startswith(f"{CALLBACK}?iss=")
        assert redirect.endswith("error=access_denied")
    with pytest.raises(AuthorizationServerError) as error:
        decide("s" * 1025)
    assert (type(error.value), error.value.code, error.value.message) == (
        InvalidAuthorizationRequestError,
        "invalid_request",
        "state is too long",
    )


def test_an_empty_resource_and_this_servers_own_resource_are_accepted(world: World) -> None:
    client_id = register(world)
    for resource in ("", None, MCP_URL, f"{MCP_URL}/"):
        assert _describe(world, sign_in_request(client_id, resource=resource)).scopes == ("knowledge:read",)
    foreign = _refused_request(world, sign_in_request(client_id, resource="https://other.example/mcp/knowledge"))
    assert (type(foreign), foreign.code) == (InvalidAuthorizationRequestError, "invalid_target")
    asked = _describe(world, sign_in_request(client_id, scope="knowledge:read profile"))
    assert asked.scopes == ("knowledge:read",)


# -- The token endpoint ------------------------------------------------------------------------------


def test_the_token_endpoint_refuses_unknown_grant_types_and_incomplete_code_requests(world: World) -> None:
    flow = authorize(world, client_id=register(world), spaces=["kb-handbook"])
    for grant_type in ("password", "client_credentials", None, ["authorization_code"]):
        unsupported = token_error(world, {**code_form(flow), "grant_type": grant_type})
        assert unsupported.code == "unsupported_grant_type"
    incomplete: list[dict[str, object]] = [
        {key: value for key, value in code_form(flow).items() if key != "code"},
        {**code_form(flow), "code": ""},
        {**code_form(flow), "code": ["x"]},
        {key: value for key, value in code_form(flow).items() if key != "client_id"},
        {**code_form(flow), "client_id": 7},
    ]
    for form in incomplete:
        missing = token_error(world, form)
        assert (missing.code, missing.message) == ("invalid_request", "code and client_id are required")
    assert live_grants(world) == []
    # None of these refusals spent the code.
    assert exchange(world, flow).access_token.startswith("dfoa_")


def test_the_token_endpoint_is_closed_while_the_deployment_switch_is_off(world: World) -> None:
    client_id = register(world)
    flow = authorize(world, client_id=client_id, spaces=["kb-handbook"])
    world.deployment.on = False
    closed = token_error(world, code_form(flow))
    assert (closed.code, closed.message) == ("invalid_request", "MCP connections are not enabled")
    assert live_grants(world) == []
    world.deployment.on = True
    tokens = exchange(world, flow)
    world.deployment.on = False
    refresh = {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}
    assert token_error(world, refresh).message == "MCP connections are not enabled"
    world.deployment.on = True
    # The refusal did not rotate the refresh token.
    assert world.authorization.exchange_token(refresh, URLS).refresh_token != tokens.refresh_token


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
    refused = token_error(world, form)
    assert (refused.code, refused.message) == (error, description)
    assert live_grants(world) == []
    # The code is gone for the rightful client too, and nothing is left to revoke on a replay.
    again = token_error(world, code_form(flow))
    assert (again.code, again.message) == ("invalid_grant", "The authorization code is invalid or expired")
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]


def test_a_redirect_uri_that_is_not_a_string_does_not_match_the_authorization(world: World) -> None:
    flow = authorize(world, client_id=register(world), spaces=["kb-handbook"])
    refused = token_error(world, {**code_form(flow), "redirect_uri": [CALLBACK]})
    assert (refused.code, refused.message) == ("invalid_grant", "redirect_uri does not match the authorization")


def test_a_code_is_redeemed_with_the_redirect_uri_it_was_issued_for(world: World) -> None:
    flow = authorize(world, client_id=register(world), spaces=["kb-handbook"])
    tokens = world.authorization.exchange_token({**code_form(flow), "redirect_uri": CALLBACK, "resource": ""}, URLS)
    principal = world.authentication.authenticate(tokens.access_token)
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

    for foreign in (tokens.access_token, "", None, "dfokr_never_issued"):
        invalid = token_error(world, refresh(foreign))
        assert (invalid.code, invalid.message) == ("invalid_grant", "The refresh token is invalid")
    assert isinstance(world.authentication.authenticate(tokens.access_token), KnowledgeAgentPrincipal)

    clock.advance(SETTINGS.refresh_token_ttl)
    expired = token_error(world, refresh(tokens.refresh_token))
    assert (expired.code, expired.message) == ("invalid_grant", "The refresh token is no longer valid")
    # Expiry is not reuse: the connection is left alone and nothing was rotated.
    assert len(live_grants(world)) == 1
    clock.advance(-timedelta(seconds=1))
    assert world.authorization.exchange_token(refresh(tokens.refresh_token), URLS).access_token.startswith("dfoa_")


def test_a_member_who_left_the_workspace_cannot_refresh(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == world.member))
    gone = token_error(
        world, {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}
    )
    assert (gone.code, gone.message) == ("invalid_grant", "The refresh token is no longer valid")
    assert bearer_refusal(world, tokens.access_token) is InvalidBearerError


def test_a_grant_of_another_resource_cannot_be_refreshed_here(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    with world.sessions.begin() as session:
        session.execute(update(OAuthGrant).values(resource="/openapi/v1"))
    foreign = token_error(
        world, {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}
    )
    assert (foreign.code, foreign.message) == ("invalid_grant", "The refresh token is invalid")
    assert len(live_grants(world)) == 1


def test_revocation_needs_a_token_and_an_access_token_ends_the_connection_too(world: World) -> None:
    tokens = exchange(world, authorize(world, client_id=register(world), spaces=["kb-handbook"]))
    forms: list[dict[str, object]] = [{}, {"token": ""}, {"token": ["dfok_x"]}, {"token_type_hint": "access_token"}]
    for form in forms:
        with pytest.raises(OAuthError) as error:
            world.authorization.revoke_token(form)
        assert (error.value.code, error.value.message) == ("invalid_request", "token is required")
    assert isinstance(world.authentication.authenticate(tokens.access_token), KnowledgeAgentPrincipal)
    world.authorization.revoke_token({"token": tokens.access_token})
    assert bearer_refusal(world, tokens.access_token) is InvalidBearerError
    assert live_grants(world) == []


# -- Clients -----------------------------------------------------------------------------------------


def test_registration_requires_the_authorization_code_grant_and_cleans_the_client_name(world: World) -> None:
    uris = ["http://127.0.0.1/callback"]
    refused_grant_types: list[object] = [["refresh_token"], list[str](), "authorization_code"]
    for grant_types in refused_grant_types:
        with pytest.raises(OAuthError) as error:
            world.authorization.register_client(
                {"redirect_uris": uris, "grant_types": grant_types}, ip_address="10.0.0.1"
            )
        assert error.value.code == "invalid_client_metadata"
        assert error.value.retry_after is None

    def name_of(raw: object) -> str:
        return world.authorization.register_client(
            {"redirect_uris": uris, "client_name": raw, "grant_types": ["authorization_code", "refresh_token"]},
            ip_address="10.0.0.2",
        ).name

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
    assert registered.redirect_uris == tuple(many)

    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": many}
    described = _describe(world, sign_in_request(METADATA_URL, redirect_uri=many[-1]))
    assert described.client.kind is ClientKind.CIMD


def test_a_metadata_document_is_reused_for_a_day_then_refreshed_and_survives_an_outage(
    world: World, clock: MovableClock
) -> None:
    def name_now() -> ConsentClient:
        return _describe(world, sign_in_request(METADATA_URL, redirect_uri="http://localhost:61000/callback")).client

    def shown(name: str) -> ConsentClient:
        return ConsentClient(kind=ClientKind.CIMD, name=name, redirect_host="localhost:61000")

    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": ["http://localhost/callback"]}
    # No client_name in the document: the host the document lives on is shown instead.
    assert name_now() == shown("agent.example")

    world.documents[METADATA_URL] = {
        "client_id": METADATA_URL,
        "client_name": "Example Agent",
        "redirect_uris": ["http://localhost/callback"],
    }
    clock.advance(timedelta(hours=23, minutes=59))
    assert name_now() == shown("agent.example")
    clock.advance(timedelta(minutes=1))
    assert name_now() == shown("Example Agent")

    # The metadata host is down when the copy goes stale: the known client keeps working.
    del world.documents[METADATA_URL]
    clock.advance(timedelta(days=2))
    assert name_now() == shown("Example Agent")
    # A client nobody has seen cannot be vouched for by a host that is down.
    unknown = _refused_request(world, sign_in_request("https://agent.example/other.json"))
    assert (unknown.code, unknown.message) == ("invalid_client", "The client metadata document could not be fetched")


@pytest.mark.parametrize(
    "redirect_uris",
    [None, [], "http://localhost/callback", ["http://evil.example/cb"], [7]],
)
def test_a_metadata_document_must_list_usable_redirect_uris(world: World, redirect_uris: object) -> None:
    world.documents[METADATA_URL] = {"client_id": METADATA_URL, "redirect_uris": redirect_uris}
    refused = _refused_request(world, sign_in_request(METADATA_URL))
    assert (type(refused), refused.code) == (InvalidAuthorizationRequestError, "invalid_client")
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
        assert (type(error.value), error.value.code, error.value.message) == (
            InvalidAuthorizationRequestError,
            "invalid_client",
            message,
        )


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
