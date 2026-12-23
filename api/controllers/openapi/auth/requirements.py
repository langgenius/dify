"""Self-contained authorization requirements.

Requirements are process-lifetime singletons: built once at import, shared by
every request and every thread. Config belongs in `__init__`, and `run` must
neither cache nor mutate — a cache here would outlive the fact it recorded.
Per-request caching belongs in `loaders.py`, which stores into `Context`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Sequence
from enum import IntEnum
from typing import ClassVar, Final, override

from flask import request
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, NotFound, ServiceUnavailable

from configs import dify_config
from constants.oauth_bearer import Scope, TokenType
from controllers.common.errors import PaidPlanRequiredError
from controllers.common.rbac import (
    AgentBehindApp,
    PlainApp,
    RBACCheck,
    RBACPermission,
    ResourceLocator,
    Workspace,
    enforce_rbac_checks,
)
from controllers.openapi._audit import emit_wrong_surface
from controllers.openapi._errors import (
    AppModeMismatch,
    KnowledgeBaseAgentAccessBlockedError,
    MemberLicenseExceeded,
    MemberLimitExceeded,
    PluginInstallForbidden,
    PrivateAppAccessDenied,
    ServiceApiDisabled,
    SkillsDisabled,
    WebAppAccessRequiresEE,
    WorkspaceAgentAccessDisabledError,
)
from controllers.openapi._models import Hint
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.loaders import (
    PathParam,
    load_app,
    load_caller,
    load_path_param,
    load_workspace,
    load_workspace_role,
    route_has_app,
    route_has_workspace,
)
from controllers.openapi.auth.subjects import AccountSubject, ExternalSsoSubject, Subject
from enums import CloudPlan, DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from models import AppMode
from models.account import TenantAccountRole, TenantPluginInstallPermission
from services.app.run_access import (
    AppLogin,
    AppTarget,
    MemberAppAccessRefusedError,
    OutsideAppAccessRefusedError,
)
from services.entities.feature_entities import LicenseStatus
from services.errors.billing import BillingError
from services.errors.workspace import WorkspaceInvitationQuotaError, WorkspaceMemberLicenseQuotaError
from services.feature_service import FeatureService
from services.knowledge_agent.errors import AgentAccessDisabledError, KnowledgeBasesBlockedError
from services.knowledge_rate_limit_service import KnowledgeRateLimitExceededError, enforce_knowledge_rate_limit
from services.plugin.plugin_permission_service import PluginPermissionService, may_install_plugins
from services.system_feature_service import SystemFeatureService
from services.webapp_access_query_service import WebAppAccessUnavailableError

_DEAD_LICENSE_STATUSES = frozenset({LicenseStatus.INACTIVE, LicenseStatus.EXPIRED, LicenseStatus.LOST})


class Rank(IntEnum):
    """Five bands, coarsest first. Ties fall back to declaration order —
    endpoint-declared ahead of pipeline-fixed — so `Pipeline.run`'s sort stays
    stable rather than needing every requirement in its own band.
    """

    FIRST = 0  # reject the caller before anything touches data
    EARLY = 10  # must precede permission checks
    NORMAL = 20  # default - declared order decides
    # From here on a requirement leaves something behind, so it runs only when the operation does, not when a caller
    # is only checked (see `Pipeline.run`).
    CALLER = 25  # resolves the caller, which may create an end user
    LAST = 30  # spends a budget, so it runs after every check that refuses without spending


class Requirement(ABC):
    rank: ClassVar[Rank] = Rank.NORMAL

    @abstractmethod
    def run(self, subject: Subject, ctx: Context, session: Session) -> None: ...

    def admits(self, token_type: TokenType) -> bool:
        """Whether a token of this kind can ever pass, before any request: true unless the requirement refuses the
        kind itself."""
        return True


class CheckSubject(Requirement):
    rank = Rank.FIRST

    def __init__(self, *, allowed: Sequence[type[Subject]]) -> None:
        self.allowed = tuple(allowed)

    @override
    def admits(self, token_type: TokenType) -> bool:
        return any(subject.subject_type == token_type.subject for subject in self.allowed)

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if isinstance(subject, self.allowed):
            return
        emit_wrong_surface(
            subject_type=subject.subject_type.value,
            attempted_path=request.path,
            client_id=subject.client_id,
            token_id=str(subject.token_id) if subject.token_id else None,
        )
        raise Forbidden("unsupported_token_type")


def assert_license_valid() -> None:
    """The router's deployment-wide gate, answered before `extract_bearer_token`."""
    if SystemFeatureService.get_public_system_features().license.status in _DEAD_LICENSE_STATUSES:
        raise Forbidden("license_invalid")


# The routes live in `app_info`, which imports this module, so the op ids are spelled out; a test pins them.
SET_SERVICE_API_OP: Final = "set.service_api"
SET_AGENT_SERVICE_API_OP: Final = "set.service_api.agent"
# The web-access routes live in `app_webapp`, which imports this module, so their op ids are defined here.
SET_WEBAPP_ACCESS_OP: Final = "set.webapp_access"
SET_AGENT_WEBAPP_ACCESS_OP: Final = "set.webapp_access.agent"
PRIVATE_APP_ACCESS_HINT: Final = (
    f"An editor of the app can let this login in with {SET_WEBAPP_ACCESS_OP}, "
    f"or {SET_AGENT_WEBAPP_ACCESS_OP} for an agent app."
)


class CheckAppApiEnabled(Requirement):
    rank = Rank.EARLY

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        app = load_app(ctx)
        if not app.enable_api:
            op, summary = SET_SERVICE_API_OP, "Turn the Service API on"
            if app.mode == AppMode.AGENT:
                op = SET_AGENT_SERVICE_API_OP
                summary = "Turn the Service API on; an Agent never published gets it by publishing it"
            hint = Hint(summary=summary, op=op, input={"app_id": app.id, "enabled": True})
            raise ServiceApiDisabled(hints=[hint])


class CheckAppApiOrTester(CheckAppApiEnabled):
    """`CheckAppApiEnabled` for what a draft test needs too, such as its files and its job. A draft is tested with the
    API off, so an account that may test the app is admitted."""

    def __init__(self, *, test_app: tuple[Requirement, ...], test_agent: tuple[Requirement, ...]) -> None:
        self.test_app = test_app
        self.test_agent = test_agent

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        app = load_app(ctx)
        if app.enable_api:
            return
        if not isinstance(subject, AccountSubject):
            super().run(subject, ctx, session)
            return
        for requirement in self.test_agent if app.mode == AppMode.AGENT else self.test_app:
            requirement.run(subject, ctx, session)


class CheckWorkspaceMember(Requirement):
    """Resolving the role *is* the check: `load_workspace_role` 404s a non-member.

    Which workspace that is follows from the route — the app's on an app-scoped
    one, the path or query parameter otherwise — so this one requirement serves
    both. A request that addresses no workspace (`get.console_app` without
    `workspace_id`) is not checked. An external SSO login belongs to no
    workspace, so a workspace it names is refused as a non-member's is.
    """

    rank = Rank.EARLY

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not route_has_workspace(ctx):
            return
        if isinstance(subject, ExternalSsoSubject):
            if not route_has_app(ctx):
                raise NotFound("workspace not found")
        if subject.caller_role is not CreatorUserRole.ACCOUNT:
            return
        load_workspace_role(ctx)


class CheckScope(Requirement):
    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    @override
    def admits(self, token_type: TokenType) -> bool:
        scopes = token_type.subject.scopes
        return Scope.FULL in scopes or self.scope in scopes

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if subject.auth.token_type is TokenType.PERSONAL_ACCESS:
            # PAT domains are checked separately; OAuth scopes grant nothing to PATs.
            return
        if Scope.FULL in subject.scopes or self.scope in subject.scopes:
            return
        raise Forbidden("insufficient_scope")


class CheckWorkspaceInvitationQuota(Requirement):
    """Run after workspace membership and permission checks, before the handler."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        try:
            application_services().workspaces.invitations.check_invitation_quota(ctx.request_context)
        except WorkspaceMemberLicenseQuotaError as error:
            raise MemberLicenseExceeded() from error
        except WorkspaceInvitationQuotaError as error:
            raise MemberLimitExceeded() from error


class CheckRBACPermission(Requirement):
    """The same check bundles the console's `rbac_permission_required` takes.
    Inert wherever RBAC is off; a route that needs a check there declares a
    `CheckWorkspaceRole` beside this.
    """

    def __init__(self, *checks: RBACCheck) -> None:
        if not checks:
            raise ValueError("CheckRBACPermission requires at least one RBACCheck")
        self.checks = checks

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if subject.caller_role is not CreatorUserRole.ACCOUNT:
            return
        if not dify_config.RBAC_ENABLED:
            return
        enforce_rbac_checks(
            tenant_id=load_workspace(ctx).id,
            account_id=str(subject.account_id),
            checks=self.checks,
            path_args=dict(ctx.view_args),
        )


EDITOR_ROLES: Final = frozenset({TenantAccountRole.EDITOR, TenantAccountRole.ADMIN, TenantAccountRole.OWNER})
ADMIN_ROLES: Final = frozenset({TenantAccountRole.ADMIN, TenantAccountRole.OWNER})


class CheckAppMode(Requirement):
    """Ranked ahead of RBAC so a mode mismatch answers 422 whether RBAC is on or off."""

    rank = Rank.EARLY

    def __init__(self, *modes: AppMode) -> None:
        self.modes = frozenset(modes)

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if load_app(ctx).mode not in self.modes:
            raise AppModeMismatch()


class CheckRosterAgent(Requirement):
    """The app belongs to an active standalone Agent, not to one that lives inside a workflow step."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        app = load_app(ctx)
        if app.mode != AppMode.AGENT:
            raise AppModeMismatch()
        if not application_services().agent_apps.access.is_roster_app(tenant_id=app.tenant_id, app_id=app.id):
            raise NotFound("Agent not found")


class CheckWebAppAuthEnterprise(Requirement):
    @staticmethod
    def available() -> bool:
        return SystemFeatureService.is_webapp_auth_enabled()

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not self.available():
            raise WebAppAccessRequiresEE()


class CheckAppQuota(Requirement):
    """The console's `billing_resource="apps"` gate."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
            return
        apps = FeatureService.get_features(load_workspace(ctx).id, exclude_vector_space=True).apps
        if 0 < apps.limit <= apps.size:
            raise Forbidden("The number of apps has reached the limit of your subscription.")


class CheckKnowledgeRateLimit(Requirement):
    """The cloud knowledge-base request rate limit the service API applies to
    dataset and document writes and to a comparison of two entries. Inert outside Cloud. Each check counts a
    request against the workspace, so it ranks last."""

    rank = Rank.LAST

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not FeatureService.has_knowledge_subscription_limits():
            return
        try:
            enforce_knowledge_rate_limit(load_workspace(ctx).id)
        except KnowledgeRateLimitExceededError as error:
            raise Forbidden(str(error)) from error


class CheckVectorSpaceQuota(Requirement):
    """The cloud vector-space capacity gate the service API applies before
    creating or replacing a document."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not FeatureService.has_knowledge_subscription_limits():
            return
        workspace_id = load_workspace(ctx).id
        vector_space = application_services().feature_queries.get_workspace_vector_space(workspace_id)
        if vector_space.usage_unknown:
            if FeatureService.get_workspace_plan(workspace_id) == CloudPlan.SANDBOX:
                raise ServiceUnavailable("Unable to verify vector space usage right now. Please try again later.")
        if 0 < vector_space.limit <= vector_space.size:
            raise Forbidden("The capacity of the vector space has reached the limit of your subscription.")


class CheckDocumentsUploadQuota(Requirement):
    """The cloud documents-upload quota the service API applies before creating a document."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not FeatureService.has_knowledge_subscription_limits():
            return
        documents = FeatureService.get_features(
            load_workspace(ctx).id, exclude_vector_space=True
        ).documents_upload_quota
        if 0 < documents.limit <= documents.size:
            raise Forbidden("The number of documents has reached the limit of your subscription.")


class CheckWorkspaceRole(Requirement):
    """The workspace-role gate that predates RBAC. Inert wherever RBAC is on;
    a route that needs a check there declares a `CheckRBACPermission` beside this.
    """

    def __init__(self, allowed_roles: frozenset[TenantAccountRole]) -> None:
        self.allowed_roles = allowed_roles

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if subject.caller_role is not CreatorUserRole.ACCOUNT:
            return
        if dify_config.RBAC_ENABLED:
            return
        if load_workspace_role(ctx) not in self.allowed_roles:
            raise Forbidden("insufficient workspace role")


_PLUGIN_INSTALL_REFUSALS: Final = {
    TenantPluginInstallPermission.ADMINS: "Plugin install is limited to admins in this workspace.",
    TenantPluginInstallPermission.NOBODY: "Plugin install is turned off in this workspace.",
}


class CheckPluginInstallSetting(Requirement):
    """The console's `plugin_permission_required(install_required=True)`: the workspace's
    "who can install plugins" setting. Inert wherever RBAC is on, as in the console.
    A setting value this code does not know is refused.
    """

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if subject.caller_role is not CreatorUserRole.ACCOUNT:
            return
        if dify_config.RBAC_ENABLED:
            return
        permissions = PluginPermissionService.get_effective_permissions(load_workspace(ctx).id, session=session)
        if may_install_plugins(permissions.install, is_admin_or_owner=load_workspace_role(ctx) in ADMIN_ROLES):
            return
        raise PluginInstallForbidden(
            _PLUGIN_INSTALL_REFUSALS.get(
                permissions.install, f"Plugin install setting {permissions.install!r} is not known to this server."
            )
        )


class CheckPluginPackagePlan(Requirement):
    """The console's `local_plugin_package_paid_plan_required`: on Cloud, only a paid workspace installs a plugin
    that is not from the marketplace. Inert outside Cloud."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        try:
            allowed = FeatureService.can_install_local_plugin_package(load_workspace(ctx).id)
        except BillingError as error:
            raise ServiceUnavailable("Billing entitlement is temporarily unavailable.") from error
        if not allowed:
            raise PaidPlanRequiredError()


class CheckKnowledgeBaseOpenToAgents(Requirement):
    """The workspace's agent switch and the knowledge base's "Personal agents" switch, as on the knowledge MCP
    server. Declared after membership, so only a member learns that a switch is off."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        try:
            application_services().knowledge_agent.policy.require_open_to_agents(
                tenant_id=str(load_workspace(ctx).id),
                account_id=str(subject.account_id),
                control_space_id=load_path_param(ctx, PathParam.KNOWLEDGE_SPACE_ID),
            )
        except AgentAccessDisabledError as error:
            raise WorkspaceAgentAccessDisabledError() from error
        except KnowledgeBasesBlockedError as error:
            raise KnowledgeBaseAgentAccessBlockedError() from error


class CheckSkillEnabled(Requirement):
    """Ranked ahead of membership and permission checks so every caller gets 503 while Skills is off."""

    rank = Rank.EARLY

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not dify_config.ENABLE_SKILL:
            raise SkillsDisabled()


def _require_app_access(require: Callable[[AppLogin, AppTarget], None], subject: Subject, ctx: Context) -> None:
    """Ask the shared access rules, which pick a rule by login kind, and map their refusals."""
    app = load_app(ctx)
    login = AppLogin(kind=subject.subject_type, account_id=str(subject.account_id) if subject.account_id else None)
    try:
        require(login, AppTarget(workspace_id=str(app.tenant_id), app_id=app.id))
    except MemberAppAccessRefusedError as error:
        raise PrivateAppAccessDenied(hint=PRIVATE_APP_ACCESS_HINT) from error
    except OutsideAppAccessRefusedError as error:
        raise Forbidden("subject_not_allowed_for_access_mode") from error
    except WebAppAccessUnavailableError as error:
        raise ServiceUnavailable("Your access to the app could not be checked. Please try again later.") from error


class CheckAppAccess(Requirement):
    """Whether this login may run the app."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        _require_app_access(application_services().apps.run_access.require_run, subject, ctx)


class CheckAppDescribeAccess(Requirement):
    """Whether this login may read the app's detail."""

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        _require_app_access(application_services().apps.run_access.require_describe, subject, ctx)


class ResolveCaller(Requirement):
    rank = Rank.CALLER

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if not subject.mounts_caller(ctx):
            return
        load_caller(ctx)


Roles = frozenset[TenantAccountRole] | None
"""The pre-RBAC workspace-role gate; None declares none."""

WORKSPACE_READ_GUARDS: Final[tuple[Requirement, ...]] = (
    CheckSubject(allowed=(AccountSubject,)),
    CheckScope(Scope.WORKSPACE_READ),
    CheckWorkspaceMember(),
)


def _role_gate(roles: Roles) -> tuple[Requirement, ...]:
    return (CheckWorkspaceRole(roles),) if roles is not None else ()


def workspace_write_guards(
    permission: RBACPermission,
    *,
    roles: Roles,
    extra: tuple[Requirement, ...] = (),
    locator: ResourceLocator | None = None,
) -> tuple[Requirement, ...]:
    """Guards for an account-only write to the workspace or one of its resources."""
    return (
        CheckSubject(allowed=(AccountSubject,)),
        CheckScope(Scope.WORKSPACE_WRITE),
        CheckWorkspaceMember(),
        CheckRBACPermission(RBACCheck(permission, locator or Workspace())),
        *_role_gate(roles),
        *extra,
    )


def _app_guards(
    head: tuple[Requirement, ...], check: RBACCheck, *, scope: Scope, modes: Collection[AppMode], roles: Roles
) -> tuple[Requirement, ...]:
    return (
        *head,
        *((CheckAppMode(*modes),) if modes else ()),
        CheckScope(scope),
        CheckRBACPermission(check),
        *_role_gate(roles),
    )


def account_app_guards(
    permission: RBACPermission, *, scope: Scope, roles: Roles, modes: Collection[AppMode] = ()
) -> tuple[Requirement, ...]:
    """Guards for an account-only op on one app; `modes` limits it to apps of those modes. The app's API may be off:
    that switch is for running the app, not for building it."""
    return account_settings_guards(RBACCheck(permission, PlainApp()), scope=scope, modes=modes, roles=roles)


def roster_agent_guards(*permissions: RBACPermission, scope: Scope, roles: Roles) -> tuple[Requirement, ...]:
    """Guards for an account-only op on one standalone Agent, addressed by its app. Every one of ``permissions`` is
    needed."""
    return (
        CheckSubject(allowed=(AccountSubject,)),
        CheckWorkspaceMember(),
        CheckRosterAgent(),
        CheckScope(scope),
        *(CheckRBACPermission(RBACCheck(permission, AgentBehindApp())) for permission in permissions),
        *_role_gate(roles),
    )


def account_settings_guards(
    check: RBACCheck, *, scope: Scope, modes: Collection[AppMode], roles: Roles
) -> tuple[Requirement, ...]:
    """`account_app_guards` for a check that is not one permission on a plain app."""
    head = (CheckSubject(allowed=(AccountSubject,)), CheckWorkspaceMember())
    return _app_guards(head, check, scope=scope, modes=modes, roles=roles)


APP_API_OR_TESTER: Final = CheckAppApiOrTester(
    test_app=account_app_guards(RBACPermission.APP_TEST_AND_RUN, scope=Scope.APPS_RUN, roles=EDITOR_ROLES),
    test_agent=roster_agent_guards(RBACPermission.AGENT_TEST_AND_RUN, scope=Scope.APPS_RUN, roles=EDITOR_ROLES),
)
APP_API_OR_ACCOUNT: Final = CheckAppApiOrTester(test_app=(), test_agent=())
"""For reading an app: any account may while its API is off, an outside login may not."""
