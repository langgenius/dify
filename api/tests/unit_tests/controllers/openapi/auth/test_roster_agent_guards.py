"""Guards of the standalone Agent operations: which app they serve, and the jobs of an Agent whose API is off."""

from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, NotFound

from constants.oauth_bearer import Scope, TokenType
from controllers.common.rbac import RBAC_CHECKS_ATTR, RBACPermission
from controllers.console.agent import composer, roster
from controllers.console.app import app as console_app
from controllers.console.app import completion
from controllers.openapi._errors import AppModeMismatch, ServiceApiDisabled
from controllers.openapi.app_run import RosterAgentDraftRunApi
from controllers.openapi.auth.requirements import (
    EDITOR_ROLES,
    CheckAppApiEnabled,
    CheckJobAppApi,
    CheckRBACPermission,
    CheckRosterAgent,
    CheckWorkspaceRole,
    roster_agent_guards,
)
from controllers.openapi.auth.spec import spec_of
from controllers.openapi.auth.subjects import Subject
from controllers.openapi.roster_agent_package import (
    RosterAgentPackageCheckApi,
    RosterAgentPackageExportApi,
    RosterAgentPackageImportApi,
)
from controllers.openapi.roster_agents import RosterAgentPublishApi, RosterAgentsApi
from models.account import TenantAccountRole
from models.agent import AgentScope, AgentSource, AgentStatus
from models.model import AppMode
from tests.helpers.unit.agent_model_factories import make_test_agent
from tests.helpers.unit.controllers.openapi.auth._world import (
    APP_ID,
    TENANT_ID,
    account_subject,
    make_account,
    make_app,
    make_ctx,
    make_membership,
    make_tenant,
    persist,
    sso_subject,
)

TEST_GUARDS = roster_agent_guards(RBACPermission.AGENT_TEST_AND_RUN, scope=Scope.APPS_RUN, roles=EDITOR_ROLES)


@dataclass(frozen=True)
class Owner:
    """An Agent row on the app, and whether it makes the app a standalone Agent's."""

    accepted: bool
    scope: AgentScope = AgentScope.ROSTER
    source: AgentSource = AgentSource.AGENT_APP
    status: AgentStatus = AgentStatus.ACTIVE
    tenant_id: str = field(default=TENANT_ID)


@pytest.mark.parametrize(
    "owner",
    [
        pytest.param(Owner(accepted=True), id="standalone"),
        pytest.param(Owner(accepted=False, status=AgentStatus.ARCHIVED), id="archived"),
        pytest.param(
            Owner(accepted=False, scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW), id="inside a workflow"
        ),
        pytest.param(Owner(accepted=False, tenant_id="another-workspace"), id="another workspace"),
        pytest.param(None, id="no agent"),
    ],
)
def test_only_an_active_standalone_agent_of_the_workspace_is_served(
    sqlite_session: Session, owner: Owner | None
) -> None:
    persist(sqlite_session, make_app(mode=AppMode.AGENT))
    if owner is not None:
        agent = make_test_agent(tenant_id=owner.tenant_id, scope=owner.scope, source=owner.source, app_id=APP_ID)
        agent.status = owner.status
        persist(sqlite_session, agent)
    subject = account_subject()
    ctx = make_ctx(sqlite_session, subject=subject, app_id=APP_ID)

    if owner is not None and owner.accepted:
        CheckRosterAgent().run(subject, ctx, sqlite_session)
        return
    with pytest.raises(NotFound):
        CheckRosterAgent().run(subject, ctx, sqlite_session)


def test_an_app_of_another_mode_answers_the_mode(sqlite_session: Session) -> None:
    persist(sqlite_session, make_app(mode=AppMode.WORKFLOW))
    subject = account_subject()

    with pytest.raises(AppModeMismatch):
        CheckRosterAgent().run(subject, make_ctx(sqlite_session, subject=subject, app_id=APP_ID), sqlite_session)


def _check_job(session: Session, subject: Subject) -> None:
    CheckJobAppApi(test_agent=tuple(guard for guard in TEST_GUARDS if isinstance(guard, CheckWorkspaceRole))).run(
        subject, make_ctx(session, subject=subject, app_id=APP_ID), session
    )


@pytest.mark.parametrize(
    ("role", "admitted"),
    [(TenantAccountRole.EDITOR, True), (TenantAccountRole.OWNER, True), (TenantAccountRole.NORMAL, False)],
)
def test_the_right_to_test_an_agent_opens_its_jobs_while_its_api_is_off(
    sqlite_session: Session, role: TenantAccountRole, admitted: bool
) -> None:
    persist(
        sqlite_session,
        make_app(mode=AppMode.AGENT, enable_api=False),
        make_account(),
        make_tenant(),
        make_membership(role),
    )

    if admitted:
        _check_job(sqlite_session, account_subject())
        return
    with pytest.raises(Forbidden, match="insufficient workspace role"):
        _check_job(sqlite_session, account_subject())


@pytest.mark.parametrize(
    ("mode", "subject"),
    [
        pytest.param(AppMode.AGENT, sso_subject(), id="an external login never tests a draft"),
        pytest.param(AppMode.WORKFLOW, account_subject(), id="other apps keep the rule"),
    ],
)
def test_jobs_of_every_other_app_with_its_api_off_stay_closed(
    sqlite_session: Session, mode: AppMode, subject: Subject
) -> None:
    persist(sqlite_session, make_app(mode=mode, enable_api=False), make_tenant(), make_membership())

    with pytest.raises(ServiceApiDisabled):
        _check_job(sqlite_session, subject)


def test_testing_an_agent_is_for_accounts_and_does_not_ask_for_its_api() -> None:
    assert not any(isinstance(guard, CheckAppApiEnabled) for guard in TEST_GUARDS)
    assert TEST_GUARDS[0].admits(TokenType.OAUTH_ACCOUNT)
    assert not TEST_GUARDS[0].admits(TokenType.OAUTH_EXTERNAL_SSO)


@pytest.mark.parametrize(
    ("operation", "console_views", "console_roles"),
    [
        (RosterAgentDraftRunApi.post, [completion.AgentChatMessageApi.post], completion._AGENT_EDIT_ROLES),
        (RosterAgentPackageExportApi.get, [console_app.AppExportApi.get], console_app._EDIT_ROLES),
        (RosterAgentPackageCheckApi.post, [console_app.AppExportApi.get], console_app._EDIT_ROLES),
        (
            RosterAgentPackageImportApi.post,
            [console_app.AppExportApi.get, composer.AgentComposerApi.put],
            composer._COMPOSER_EDIT_ROLES,
        ),
        (RosterAgentsApi.post, [roster.AgentAppListApi.post], EDITOR_ROLES),
        (RosterAgentPublishApi.post, [roster.AgentPublishApi.post], roster._EDIT_ROLES),
    ],
    ids=[
        "test.roster_agent",
        "export.roster_agent.package",
        "check.roster_agent.package",
        "import.roster_agent.package",
        "create.roster_agent",
        "publish.roster_agent",
    ],
)
def test_an_operation_asks_for_the_rights_the_console_asks_for_the_same_acts(
    operation: Callable[..., object],
    console_views: list[Callable[..., object]],
    console_roles: frozenset[TenantAccountRole],
) -> None:
    spec = spec_of(operation)
    assert spec is not None
    asked = [guard for guard in spec.requirements if isinstance(guard, CheckRBACPermission)]
    roles = [guard.allowed_roles for guard in spec.requirements if isinstance(guard, CheckWorkspaceRole)]

    # A console route shared with other apps asks for their right beside the Agent's.
    console_checks = [
        check
        for view in console_views
        for check in vars(view)[RBAC_CHECKS_ATTR]
        if check.scene.value.startswith("agent")
    ]
    # One guard per right: several checks inside one guard would admit whoever holds any of them.
    assert [[check.scene for check in guard.checks] for guard in asked] == [[check.scene] for check in console_checks]
    assert roles == [console_roles]
