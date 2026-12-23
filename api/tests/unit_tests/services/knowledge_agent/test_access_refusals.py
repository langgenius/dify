"""Knowledge-agent connections: what each request is refused for, and what a refusal leaves behind."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import delete, event, update
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountJoinStatus, TenantAccountRole
from models.account import TenantAccountJoin
from models.oauth import OAuthAccessToken
from services.authorization_server.contracts import AuthorizationRequest
from services.authorization_server.errors import (
    AuthorizationServerError,
    ResourceUnavailableError,
)
from services.knowledge_agent.contracts import (
    GrantAccount,
    KnowledgeAgentPrincipal,
    PersonalToken,
    WorkspaceConnections,
)
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    ConnectionPermissionDeniedError,
    GrantNotFoundError,
    InvalidBearerError,
    InvalidKnowledgeBasesError,
    InvalidTokenExpiryError,
    InvalidTokenNameError,
    KnowledgeAgentError,
    KnowledgeBasesBlockedError,
    WorkspaceMemberDisabledError,
)
from services.knowledge_agent.oauth import PERSONAL_TOKEN_DEFAULT_DAYS
from tests.helpers.unit.knowledge_agent import (
    URLS,
    DeploymentSwitch,
    FakeRedis,
    World,
    authorize,
    bearer_refusal,
    code_form,
    consent_answer,
    console,
    exchange,
    knowledge_agent_world,
    live_grants,
    openapi_server,
    register,
    set_role,
    sign_in_request,
    token_error,
    token_request,
)

_HANDBOOK = {"knowledge_base_ids": ["kb-handbook"]}


@pytest.fixture
def openapi() -> DeploymentSwitch:
    return DeploymentSwitch()


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session], openapi: DeploymentSwitch) -> Iterator[World]:
    server = openapi_server(switch=openapi)
    with knowledge_agent_world(sqlite_session_factory, FakeRedis(), other_resources=[server]) as built:
        yield built


def _refused_request(world: World, request: AuthorizationRequest) -> AuthorizationServerError:
    with pytest.raises(AuthorizationServerError) as error:
        world.authorization.describe(console(world), request, urls=URLS)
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
) -> AuthorizationServerError:
    with pytest.raises(AuthorizationServerError) as error:
        _personal_token(world, name=name, knowledge_base_ids=knowledge_base_ids, expires_in_days=expires_in_days)
    return error.value


def test_disabled_workspace_member_is_refused_on_bearer_refresh_and_code_exchange(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    pending_flow = authorize(world, client_id=client_id, spaces=["kb-handbook"])

    with world.sessions.begin() as session:
        session.execute(
            update(TenantAccountJoin)
            .where(TenantAccountJoin.tenant_id == world.tenant, TenantAccountJoin.account_id == world.member)
            .values(status=TenantAccountJoinStatus.DISABLED)
        )

    assert bearer_refusal(world, tokens.access_token) is WorkspaceMemberDisabledError
    assert live_grants(world)
    refresh_error = token_error(
        world, {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}
    )
    assert refresh_error.code == "invalid_grant"
    assert token_error(world, code_form(pending_flow)).code == "invalid_grant"


# -- Personal tokens and the switches ----------------------------------------------------------------


# spec: knowledge-agent-access/lifetime-out-of-range
@pytest.mark.parametrize("name", ["   ", "n" * 101])
def test_a_personal_token_needs_a_name_of_at_most_100_characters(world: World, name: str) -> None:
    refused = _refused_token(world, name=name)
    assert (type(refused), refused.code) == (InvalidTokenNameError, "invalid_name")
    assert live_grants(world) == []


# spec: knowledge-agent-access/lifetime-out-of-range
# spec: knowledge-agent-access/name-and-expiration-choices
def test_a_personal_token_name_is_trimmed_and_its_lifetime_is_bounded(world: World) -> None:
    created = _personal_token(world, name="  Laptop  ", expires_in_days=365)
    assert created.grant.name == "Laptop"
    for days in (-1, 0, 366):
        refused = _refused_token(world, expires_in_days=days)
        assert (type(refused), refused.code) == (InvalidTokenExpiryError, "invalid_expiry")
    assert len(live_grants(world)) == 1


@pytest.mark.parametrize(
    ("chosen", "message"),
    [
        ([], "Choose between 1 and 100 knowledge bases"),
        ("kb-handbook", "Choose between 1 and 100 knowledge bases"),
        ([f"kb-{number}" for number in range(101)], "Choose between 1 and 100 knowledge bases"),
        (["kb-handbook", 7], "Knowledge base ids must be strings"),
    ],
)
# spec: knowledge-agent-access/more-than-100-knowledge-bases
def test_the_chosen_knowledge_bases_must_be_one_to_a_hundred_ids(world: World, chosen: object, message: str) -> None:
    # The consent page hands the policy the member's answer as it arrived.
    with pytest.raises(KnowledgeAgentError) as error:
        world.policy.check_knowledge_bases(account_id=world.member, tenant_id=world.tenant, raw=chosen)
    refused = error.value
    assert (type(refused), refused.code, refused.message) == (
        InvalidKnowledgeBasesError,
        "invalid_knowledge_bases",
        message,
    )
    # Malformed choices are refused before anyone's permissions are looked up.
    assert world.spaces.calls == []
    assert live_grants(world) == []


# spec: knowledge-agent-access/a-chosen-knowledge-base-became-unavailable
def test_a_choice_names_the_bases_that_are_unavailable_and_repeats_are_chosen_once(world: World) -> None:
    refused = _refused_token(world, knowledge_base_ids=("kb-handbook", "kb-unshared", "kb-gone"))
    assert (type(refused), refused.code) == (InvalidKnowledgeBasesError, "invalid_knowledge_bases")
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
    assert (type(unavailable), unavailable.code) == (ResourceUnavailableError, "agent_access_unavailable")
    with pytest.raises(AuthorizationServerError) as required:
        world.authorization.require_enabled()
    assert type(required.value) is ResourceUnavailableError
    assert _refused_request(world, sign_in_request(client_id)).code == "agent_access_unavailable"
    answer = consent_answer(world, knowledge_bases=_HANDBOOK)
    with pytest.raises(AuthorizationServerError) as decided:
        world.authorization.decide(console(world), sign_in_request(client_id), answer, urls=URLS)
    assert (type(decided.value), decided.value.code) == (ResourceUnavailableError, "agent_access_unavailable")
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


# spec: knowledge-agent-access/non-admin
def test_only_workspace_admins_see_and_set_the_workspace_switch(world: World) -> None:
    for role in (TenantAccountRole.NORMAL, TenantAccountRole.EDITOR, None):
        set_role(world, world.admin, role)
        with pytest.raises(KnowledgeAgentError) as read:
            world.agent_connections.workspace_settings(console(world, world.admin))
        assert (type(read.value), read.value.code) == (ConnectionPermissionDeniedError, "permission_denied")
        with pytest.raises(KnowledgeAgentError) as write:
            world.agent_connections.update_workspace_settings(console(world, world.admin), enabled=False)
        assert (type(write.value), write.value.code) == (ConnectionPermissionDeniedError, "permission_denied")
    set_role(world, world.admin, TenantAccountRole.ADMIN)
    assert world.agent_connections.workspace_settings(console(world, world.admin)) == WorkspaceConnections(
        agent_access_enabled=True, grants=()
    )


# spec: knowledge-agent-access/new-connection-while-the-workspace-switch-is-off
# spec: knowledge-agent-access/switch-the-workspace-off-and-on
# spec: knowledge-agent-access/workspace-switched-off-during-consent
def test_the_workspace_switch_stops_new_and_existing_connections_until_it_is_turned_back_on(world: World) -> None:
    client_id = register(world)
    token = _personal_token(world, name="Laptop").token

    def switch(enabled: bool) -> WorkspaceConnections:
        return world.agent_connections.update_workspace_settings(console(world, world.admin), enabled=enabled)

    off = switch(False)
    assert off.agent_access_enabled is False
    # The admin view names every member's connection and whose it is.
    assert [(grant.name, grant.account) for grant in off.grants] == [
        ("Laptop", GrantAccount(id=world.member, name="Mia", email="mia@example.com"))
    ]
    assert bearer_refusal(world, token) is AgentAccessDisabledError
    disabled = _refused_token(world)
    assert (type(disabled), disabled.code) == (AgentAccessDisabledError, "agent_access_disabled")
    # The consent page still opens, and says the switch is off; approving is what is refused.
    page = world.authorization.describe(console(world), sign_in_request(client_id), urls=URLS)
    assert page.resource_field is not None
    assert page.resource_field["agent_access_enabled"] is False
    answer = consent_answer(world, knowledge_bases=_HANDBOOK)
    with pytest.raises(AuthorizationServerError) as approved:
        world.authorization.decide(console(world), sign_in_request(client_id), answer, urls=URLS)
    assert (type(approved.value), approved.value.code) == (AgentAccessDisabledError, "agent_access_disabled")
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
            world.agent_connections.revoke_grant(console(world, world.admin), grant_id)

    # An admin disconnects the member between the write and the answer that would describe it.
    event.listen(world.sessions, "after_commit", disconnect_once)
    try:
        with pytest.raises(KnowledgeAgentError) as error:
            world.agent_connections.update_grant(console(world), grant_id, knowledge_base_ids=("kb-finance",))
    finally:
        event.remove(world.sessions, "after_commit", disconnect_once)
    assert (type(error.value), error.value.code) == (GrantNotFoundError, "agent_grant_not_found")
    assert pending == []
    assert live_grants(world) == []


# -- Bearers -----------------------------------------------------------------------------------------


def test_disabled_workspace_member_is_refused_on_bearer_refresh_and_code_exchange(world: World) -> None:
    client_id = register(world)
    tokens = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    original = live_grants(world)
    pending_flow = authorize(world, client_id=client_id, spaces=["kb-handbook"])
    membership = update(TenantAccountJoin).where(
        TenantAccountJoin.tenant_id == world.tenant,
        TenantAccountJoin.account_id == world.member,
    )
    with world.sessions.begin() as session:
        session.execute(membership.values(status=TenantAccountJoinStatus.DISABLED))

    assert bearer_refusal(world, tokens.access_token) is WorkspaceMemberDisabledError
    refresh = {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}
    assert token_error(world, refresh).code == "invalid_grant"
    refused = token_error(world, code_form(pending_flow))
    assert (refused.code, refused.message) == ("invalid_grant", "The workspace membership is no longer active")
    assert live_grants(world) == original

    with world.sessions.begin() as session:
        session.execute(membership.values(status=TenantAccountJoinStatus.ACTIVE))
    assert isinstance(world.authentication.authenticate(tokens.access_token), KnowledgeAgentPrincipal)
    assert world.authorization.exchange_token(refresh, URLS).access_token != tokens.access_token
    assert token_error(world, code_form(pending_flow)).code == "invalid_grant"


# spec: knowledge-agent-access/revoked-personal-token
def test_a_bearer_whose_row_is_gone_is_refused_even_while_it_is_still_cached(world: World) -> None:
    created = _personal_token(world)
    assert isinstance(world.authentication.authenticate(created.token), KnowledgeAgentPrincipal)
    with world.sessions.begin() as session:
        session.execute(delete(OAuthAccessToken).where(OAuthAccessToken.grant_id == created.grant.id))
    assert bearer_refusal(world, created.token) is InvalidBearerError


# spec: knowledge-agent-access/a-change-applies-to-the-next-request
# spec: knowledge-agent-access/condition-restored
# spec: knowledge-agent-access/personal-agents-turned-off-for-one-knowledge-base
# spec: knowledge-agent-access/sharing-is-withdrawn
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


# -- An agent signed in as the member, with no connection of its own ------------------------------------


@pytest.mark.parametrize(
    ("workspace_on", "knowledge_base", "refusal"),
    [
        (True, "kb-handbook", None),
        (True, "kb-board", KnowledgeBasesBlockedError),
        (False, "kb-handbook", AgentAccessDisabledError),
        # Not refused as blocked: that would tell the member a base they cannot see exists.
        (True, "kb-hidden-and-blocked", None),
        (True, "kb-unknown", None),
    ],
)
def test_a_signed_in_agent_follows_the_workspace_and_knowledge_base_switches(
    world: World, workspace_on: bool, knowledge_base: str, refusal: type[KnowledgeAgentError] | None
) -> None:
    world.spaces.blocked_ids.add("kb-hidden-and-blocked")
    world.agent_connections.update_workspace_settings(console(world, world.admin), enabled=workspace_on)

    def ask() -> None:
        world.policy.require_open_to_agents(
            tenant_id=world.tenant, account_id=world.member, control_space_id=knowledge_base
        )

    if refusal is None:
        ask()
        return
    with pytest.raises(refusal):
        ask()


def test_the_deployment_switch_only_covers_connections_not_a_signed_in_agent(world: World) -> None:
    world.deployment.on = False
    world.policy.require_open_to_agents(tenant_id=world.tenant, account_id=world.member, control_space_id="kb-handbook")
