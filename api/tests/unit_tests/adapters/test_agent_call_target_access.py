"""Exercise Console target capabilities through actual membership and RBAC owners."""

from collections.abc import Callable

import pytest
from sqlalchemy import delete

from adapters.agent_call_target_access import ConsoleAgentCallTargetAccess
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import TenantAccountJoin
from models.agent import Agent, AgentScope, AgentSource
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent_call_targets.contracts import CandidateVisibility, TargetAccessUnavailableError
from services.agent_calls.contracts import Target, TargetKind
from services.rbac.agent_list_gateway import AgentListVisibilityGateway
from tests.helpers.unit.rbac_fakes import RBACDomain

CONTEXT = RequestContext("candidate-access-test", None, "acct-1", "tenant-1")
TARGET_ID = "aaaaaaaa-1111-2222-3333-aaaaaaaaaaaa"
NATIVE = Target(TargetKind.DIFY, TARGET_ID)
EXTERNAL = Target(TargetKind.EXTERNAL, TARGET_ID)


def _access(rbac_domain: RBACDomain, *, external_enabled: bool = True) -> ConsoleAgentCallTargetAccess:
    """Compose real local membership and Enterprise gateway adapters with recorded transport."""
    return ConsoleAgentCallTargetAccess(
        workspaces=WorkspaceRepository(rbac_domain.sessions),
        visibility=AgentListVisibilityGateway(members=rbac_domain.rbac.members),
        queries=rbac_domain.rbac.queries,
        external_enabled=external_enabled,
    )


def _member(rbac_domain: RBACDomain, role: TenantAccountRole) -> None:
    """Persist the actual role observed by each subsequent capability read."""
    with rbac_domain.sessions.begin() as session:
        session.add(TenantAccountJoin(tenant_id=CONTEXT.active_workspace_id, account_id=CONTEXT.account_id, role=role))


@pytest.mark.parametrize("role", list(TenantAccountRole))
def test_legacy_selection_edit_and_connect_are_distinct(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None], role: TenantAccountRole
) -> None:
    config_overrides(RBAC_ENABLED=False)
    rbac_domain.transport.failure = AssertionError("CE candidate permissions must not contact Enterprise.")
    _member(rbac_domain, role)
    access = _access(rbac_domain)
    editing = role in {TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR}
    managing = role in {TenantAccountRole.OWNER, TenantAccountRole.ADMIN}
    assert access.visibility(CONTEXT) == CandidateVisibility(dify_ids=None, external_ids=None if editing else ())
    assert access.can_edit(CONTEXT, NATIVE) is editing
    assert access.can_edit(CONTEXT, EXTERNAL) is managing
    assert access.can_connect_external(CONTEXT) is managing
    assert rbac_domain.transport.requests == []


@pytest.mark.parametrize("external_enabled", [False, True])
def test_enterprise_selection_uses_existing_preview_whitelist_before_pagination(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None], external_enabled: bool
) -> None:
    config_overrides(RBAC_ENABLED=True)
    _member(rbac_domain, TenantAccountRole.EDITOR)
    rbac_domain.transport.responses = {
        "/rbac/my-permissions": {"agent": {"default_permission_keys": ["agent.acl.preview"]}},
        "/rbac/agents/whitelist/resources": {"unrestricted": False, "resource_ids": ["z", "a"]},
    }
    access = _access(rbac_domain, external_enabled=external_enabled)
    assert access.visibility(CONTEXT) == CandidateVisibility(
        dify_ids=("a", "z"), external_ids=("a", "z") if external_enabled else ()
    )
    assert [call.endpoint for call in rbac_domain.transport.requests] == [
        "/rbac/my-permissions",
        "/rbac/agents/whitelist/resources",
    ]
    assert all(call.account_id == CONTEXT.account_id for call in rbac_domain.transport.requests)
    assert all(call.tenant_id == CONTEXT.active_workspace_id for call in rbac_domain.transport.requests)


@pytest.mark.parametrize("unrestricted", [False, True])
def test_enterprise_empty_and_unrestricted_cohorts_remain_distinct(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None], unrestricted: bool
) -> None:
    config_overrides(RBAC_ENABLED=True)
    _member(rbac_domain, TenantAccountRole.EDITOR)
    rbac_domain.transport.responses = {
        "/rbac/my-permissions": {"agent": {"default_permission_keys": ["agent.acl.preview"]}},
        "/rbac/agents/whitelist/resources": {"unrestricted": unrestricted, "resource_ids": []},
    }
    expected = None if unrestricted else ()
    assert _access(rbac_domain).visibility(CONTEXT) == CandidateVisibility(dify_ids=expected, external_ids=expected)


@pytest.mark.parametrize("allowed", [False, True])
def test_enterprise_edit_scene_does_not_grant_external_management_or_connect(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None], allowed: bool
) -> None:
    config_overrides(RBAC_ENABLED=True)
    _member(rbac_domain, TenantAccountRole.NORMAL)
    rbac_domain.transport.responses = {"/rbac/check-access": {"allowed": allowed}}
    access = _access(rbac_domain)
    assert access.can_edit(CONTEXT, NATIVE) is allowed
    request = rbac_domain.transport.only_request
    assert request.json == {
        "account_id": CONTEXT.account_id,
        "tenant_id": CONTEXT.active_workspace_id,
        "scene": "agent_edit",
        "resource_type": "agent",
        "resource_id": TARGET_ID,
    }
    assert access.can_edit(CONTEXT, EXTERNAL) is False
    assert access.can_connect_external(CONTEXT) is False
    assert len(rbac_domain.transport.requests) == 1


@pytest.mark.parametrize("rbac_enabled", [False, True])
def test_creator_edit_bypass_is_native_and_enterprise_only(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None], rbac_enabled: bool
) -> None:
    config_overrides(RBAC_ENABLED=rbac_enabled)
    _member(rbac_domain, TenantAccountRole.NORMAL)
    with rbac_domain.sessions.begin() as session:
        session.add(
            Agent(
                id=TARGET_ID,
                tenant_id=CONTEXT.active_workspace_id,
                name="Owned target",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                created_by=CONTEXT.account_id,
            )
        )
    rbac_domain.transport.failure = AssertionError("Creator edit bypass must not contact Enterprise.")
    access = _access(rbac_domain)
    assert access.can_edit(CONTEXT, NATIVE) is rbac_enabled
    assert access.can_edit(CONTEXT, EXTERNAL) is False
    assert access.can_connect_external(CONTEXT) is False


def test_capabilities_recheck_revoked_membership_and_never_treat_another_workspace_as_current(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None]
) -> None:
    config_overrides(RBAC_ENABLED=False)
    _member(rbac_domain, TenantAccountRole.OWNER)
    access = _access(rbac_domain)
    assert access.can_connect_external(CONTEXT) is True
    foreign = CONTEXT._replace(active_workspace_id="other-tenant")
    assert access.visibility(foreign) == CandidateVisibility(dify_ids=(), external_ids=())
    assert access.can_edit(foreign, NATIVE) is False
    with rbac_domain.sessions.begin() as session:
        session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == CONTEXT.account_id))
    assert access.visibility(CONTEXT) == CandidateVisibility(dify_ids=(), external_ids=())
    assert access.can_edit(CONTEXT, NATIVE) is False
    assert access.can_connect_external(CONTEXT) is False


def test_acl_failure_is_unavailable_instead_of_unrestricted_or_deleted(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None]
) -> None:
    config_overrides(RBAC_ENABLED=True)
    _member(rbac_domain, TenantAccountRole.EDITOR)
    rbac_domain.transport.failure = RuntimeError("RBAC transport unavailable")
    access = _access(rbac_domain)
    with pytest.raises(TargetAccessUnavailableError):
        access.visibility(CONTEXT)
    with pytest.raises(TargetAccessUnavailableError):
        access.can_edit(CONTEXT, NATIVE)
    assert access.can_connect_external(CONTEXT) is False


def test_external_feature_disabled_never_advertises_connect(
    rbac_domain: RBACDomain, config_overrides: Callable[..., None]
) -> None:
    config_overrides(RBAC_ENABLED=False)
    _member(rbac_domain, TenantAccountRole.OWNER)
    access = _access(rbac_domain, external_enabled=False)
    assert access.visibility(CONTEXT) == CandidateVisibility(dify_ids=None, external_ids=())
    assert access.can_connect_external(CONTEXT) is False
