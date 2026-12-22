"""Adapters for app permissions, existing DSL operations and package exporters."""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from typing import Any, BinaryIO, Final, Literal, override
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from configs import dify_config
from core.rbac import RBACPermission, RBACResourceScope
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from events.app_event import app_was_updated
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.entities.llm_entities import LLMMode
from graphon.model_runtime.entities.message_entities import PromptMessageRole
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.account import Account
from models.agent import AgentIconType
from models.model import App, AppMode
from models.tools import WorkflowToolProvider
from repositories.agent.agent_runtime_app import create_backing_agent_for_app
from repositories.app.console_repository import (
    ConsoleAppRepository,
    StageTargetEvaluationCleanup,
    console_app_actor,
    require_console_app,
)
from repositories.app.console_visibility import find_console_app
from repositories.app.response import app_record
from repositories.app_quota_repository import lock_tenant_app_quota
from services.agent.agent_app_contracts import AgentAppDetail, AgentAppNameConflictError
from services.agent.roster_package import RosterAgentPackageExporter, RosterAgentPackageImporter
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.agent.workspace_skills import WorkspaceSkillReader
from services.app.access import AppAccessFilter, resolve_app_access_filter
from services.app.console_service import (
    AppExportAgentNotFoundError,
    AppLifecycle,
    AppPermissions,
    AppTransfers,
    ConsoleAppAccess,
    InvalidAppAccessModesError,
)
from services.app.import_service import AppDefinitionImports
from services.app.initial_access import start_like_source, start_private
from services.app.response_gateway import AppResponseGateway
from services.app_dsl_service import AppDslService, initialize_imported_app_creator_access
from services.app_import_source import download_app_import_source, try_read_yaml
from services.app_package_service import AppPackageService
from services.app_quota_service import AppQuotaService
from services.app_service import AppService
from services.enterprise import rbac_service
from services.enterprise.enterprise_service import EnterpriseService
from services.entities.app_entities import (
    AppCreationSettings,
    AppDeletion,
    AppEvent,
    AppExportOptions,
    AppListParams,
    AppRecord,
    CreateAppParams,
    ImportedAppPackage,
)
from services.entities.dsl_entities import (
    AppImportPackage,
    AppImportParams,
    CheckDependenciesResult,
    DraftGuardedImportParams,
    Import,
    ImportStatus,
    PackagedWorkflowTool,
)
from services.errors.app import AppDeploymentCheckError, AppStillDeployedError, WorkflowHashNotEqualError
from services.errors.base import NoPermissionError
from services.errors.enterprise import EnterpriseServiceError
from services.feature_service import FeatureService
from services.rbac import contracts as rbac_contracts
from services.rbac.members import MemberService
from services.recommended_app_package_service import RecommendedAppPackageService
from services.system_feature_service import SystemFeatureService
from services.tools.workflow_tools_manage_service import WorkflowToolManageService
from services.workflow_service import WorkflowService
from services.workflow_tool_references import WorkflowToolTarget
from tasks.initialize_created_app_rbac_access_task import initialize_created_app_rbac_access_task

# Positions as the console editor lays out its templates (START_INITIAL_POSITION and
# NODE_WIDTH_X_OFFSET in web/app/components/workflow/constants.ts).
_START_POSITION: Final = (80, 282)
_NODE_X_STEP: Final = 300
_DISCARDED_IMPORT_STATUSES: Final = frozenset({ImportStatus.FAILED})
# A copy that waits for version confirmation keeps nothing.
_DISCARDED_COPY_STATUSES: Final = frozenset({ImportStatus.FAILED, ImportStatus.PENDING})


def load_console_app_model(session: Session | scoped_session, *, workspace_id: str, app_id: str) -> App | None:
    """Keep the ORM row attached for legacy Console operations using a caller-owned session."""
    return find_console_app(session, workspace_id=workspace_id, app_id=app_id)


def _editor_node(node_id: str, column: int, data: dict[str, Any]) -> dict[str, Any]:
    """A node as the editor's generateNewNode shapes it."""
    x, y = _START_POSITION
    return {
        "id": node_id,
        "type": "custom",
        "data": data,
        "position": {"x": x + _NODE_X_STEP * column, "y": y},
        "targetPosition": "left",
        "sourcePosition": "right",
    }


def _editor_edge(source: str, target: str) -> dict[str, Any]:
    return {
        "id": f"{source}-{target}",
        "source": source,
        "sourceHandle": "source",
        "target": target,
        "targetHandle": "target",
    }


# The Chatflow template the console editor saves on first open (use-workflow-template.ts).
_CHATFLOW_STARTER_GRAPH: Final[dict[str, Any]] = {
    "nodes": [
        _editor_node("start", 0, {"type": BuiltinNodeTypes.START, "title": "Start", "variables": []}),
        _editor_node(
            "llm",
            1,
            {
                "type": BuiltinNodeTypes.LLM,
                "title": "LLM",
                "model": {"provider": "", "name": "", "mode": LLMMode.CHAT, "completion_params": {}},
                "prompt_template": [{"role": PromptMessageRole.SYSTEM, "text": ""}],
                "context": {"enabled": False, "variable_selector": []},
                "vision": {"enabled": False},
                "memory": {
                    "window": {"enabled": False, "size": 10},
                    "query_prompt_template": "{{#sys.query#}}\n\n{{#sys.files#}}",
                },
            },
        ),
        _editor_node(
            "answer",
            2,
            {"type": BuiltinNodeTypes.ANSWER, "title": "Answer", "variables": [], "answer": "{{#llm.text#}}"},
        ),
    ],
    "edges": [_editor_edge("start", "llm"), _editor_edge("llm", "answer")],
}

# The draft a new app starts with. A workflow starts empty: its entry (Start or a trigger) is chosen while building.
_STARTER_DRAFT_GRAPHS: Final[dict[AppMode, dict[str, Any]]] = {
    AppMode.WORKFLOW: {"nodes": [], "edges": []},
    AppMode.ADVANCED_CHAT: _CHATFLOW_STARTER_GRAPH,
}
_STARTER_DRAFT_FEATURES: Final[dict[str, Any]] = {"retriever_resource": {"enabled": True}}


@dataclass(frozen=True)
class ConsoleAppPermissions(AppPermissions):
    snapshot: rbac_contracts.MyPermissionsResponse
    access_filter: AppAccessFilter

    @override
    def filter_list(self, params: AppListParams) -> AppListParams:
        params = params.model_copy(deep=True)
        self.access_filter.apply_to_params(params)
        return params

    @override
    def keys_for(self, app_ids: list[str]) -> dict[str, list[str]]:
        return self.snapshot.app.permission_keys_by_resource_ids(app_ids)


def _can_export_disabled_agent(members: MemberService, context: RequestContext, agent_id: str) -> bool:
    if not dify_config.RBAC_ENABLED:
        role = members.member_role(context.active_workspace_id, context.account_id)
        return TenantAccountRole.is_editing_role(role)
    return rbac_service.RBACService.CheckAccess.check(
        context.active_workspace_id,
        context.account_id,
        scene=RBACPermission.AGENT_IMPORT_EXPORT_DSL,
        resource_type=RBACResourceScope.AGENT,
        resource_id=agent_id,
    )


def require_undeployed_app(app_id: str) -> None:
    """Return when no environment runs the app, so deleting it takes no deployment's source away.

    Raises:
        AppStillDeployedError: The app is deployed, or being deployed, to an environment.
        AppDeploymentCheckError: Whether it is deployed could not be determined.
    """
    if not SystemFeatureService.can_deploy_apps():
        return
    try:
        deletable = EnterpriseService.is_app_deletable(app_id)
    except (EnterpriseServiceError, httpx.HTTPError, ValueError) as error:
        raise AppDeploymentCheckError from error
    if not deletable:
        raise AppStillDeployedError


class EnterpriseConsoleAppAccess(ConsoleAppAccess):
    @override
    def require_import(self, context: RequestContext, kind: Literal["url", "dsl", "agent"]) -> None:
        if not dify_config.RBAC_ENABLED:
            return
        permissions = (
            (RBACPermission.AGENT_CREATE, RBACPermission.AGENT_IMPORT_EXPORT_DSL)
            if kind == "agent"
            else (RBACPermission.APP_IMPORT_EXPORT_DSL, RBACPermission.AGENT_IMPORT_EXPORT_DSL)
            if kind == "url"
            else (RBACPermission.APP_IMPORT_EXPORT_DSL,)
        )
        checks = (
            rbac_service.RBACService.CheckAccess.check(
                context.active_workspace_id, context.account_id, scene=permission, resource_type=None, resource_id=None
            )
            for permission in permissions
        )
        allowed = any(checks) if kind == "url" else all(checks)
        if not allowed:
            raise NoPermissionError("You do not have permission to import this App")

    @override
    def imported_permissions(self, context: RequestContext, app_id: str) -> list[str]:
        return self.created_permissions(context, app_id) if dify_config.RBAC_ENABLED else []

    @override
    def inherit_access(self, source_app_id: str, app_id: str) -> None:
        start_like_source(source_app_id, app_id)

    def __init__(self, *, members: MemberService) -> None:
        self._members = members

    @override
    def permissions(self, context: RequestContext, *, app_id: str | None = None) -> ConsoleAppPermissions:
        permissions = self._members.permissions(context.active_workspace_id, context.account_id, app_id=app_id)
        access_filter = AppAccessFilter.unrestricted()
        if dify_config.RBAC_ENABLED and app_id is None:
            access_filter = resolve_app_access_filter(
                context.active_workspace_id, context.account_id, permissions=permissions
            )
        return ConsoleAppPermissions(permissions, access_filter)

    @override
    def require_disabled_app_identity_access(
        self,
        context: RequestContext,
        app_id: str,
        *,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
        bound_agent_creator: str | None = None,
    ) -> None:
        if not dify_config.RBAC_ENABLED:
            return
        if bound_agent_id is not None:
            if bound_agent_creator == context.account_id:
                return
            allowed = rbac_service.RBACService.CheckAccess.check(
                context.active_workspace_id,
                context.account_id,
                scene=RBACPermission.AGENT_PREVIEW,
                resource_type=RBACResourceScope.AGENT,
                resource_id=bound_agent_id,
            )
            if not allowed:
                raise NoPermissionError("You do not have permission to access this Agent.")
            return
        access_filter = self.permissions(context).access_filter
        if not access_filter.is_app_accessible(app_id, maintainer, context.account_id):
            raise NoPermissionError("You do not have permission to access this App.")

    @override
    def can_export_disabled_app(
        self,
        context: RequestContext,
        app_id: str,
        *,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
    ) -> bool:
        if not dify_config.RBAC_ENABLED:
            role = self._members.member_role(context.active_workspace_id, context.account_id)
            return TenantAccountRole.is_editing_role(role)
        if bound_agent_id is not None:
            return _can_export_disabled_agent(self._members, context, bound_agent_id)
        if maintainer is not None and maintainer == context.account_id:
            return True
        return rbac_service.RBACService.CheckAccess.check(
            context.active_workspace_id,
            context.account_id,
            scene=RBACPermission.APP_IMPORT_EXPORT_DSL,
            resource_type=RBACResourceScope.APP,
            resource_id=app_id,
        )

    @override
    def created_permissions(self, context: RequestContext, app_id: str) -> list[str]:
        keys = self._members.resource_permissions(
            context.active_workspace_id, context.account_id, rbac_contracts.RBACResourceType.APP, [app_id]
        )
        return keys.get(app_id, [])

    @override
    def initialize_created_app(self, context: RequestContext, app_id: str) -> None:
        if not dify_config.RBAC_ENABLED:
            return
        auto_include = dify_config.RBAC_APP_AUTO_INCLUDE_WORKSPACE_MEMBERS
        rbac_service.RBACService.AppAccess.replace_whitelist(
            context.active_workspace_id,
            context.account_id,
            app_id,
            rbac_contracts.ReplaceMemberBindings(automatic_include_workspace_members=auto_include),
        )
        if auto_include:
            initialize_created_app_rbac_access_task.delay(
                context.active_workspace_id, context.account_id, app_id=app_id
            )
        else:
            rbac_service.try_sync_creator_access_policy_member_bindings(
                context.active_workspace_id,
                context.account_id,
                rbac_contracts.RBACResourceType.APP,
                app_id,
            )

    @override
    def access_modes(self, app_ids: list[str]) -> dict[str, str]:
        if not SystemFeatureService.is_webapp_auth_enabled():
            return {}
        settings = EnterpriseService.WebAppAuth.batch_get_app_access_mode_by_id(app_ids=app_ids)
        if len(settings) != len(app_ids):
            raise InvalidAppAccessModesError("Invalid app id in webapp auth")
        return {app_id: setting.access_mode for app_id, setting in settings.items()}

    @override
    def access_mode(self, app_id: str) -> str | None:
        if not SystemFeatureService.is_webapp_auth_enabled():
            return None
        return EnterpriseService.WebAppAuth.get_app_access_mode_by_id(app_id=app_id).access_mode

    @override
    def require_undeployed(self, app_id: str) -> None:
        require_undeployed_app(app_id)

    @override
    def can_export_version(self, workspace_id: str) -> bool:
        return dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD or (
            (plan := FeatureService.get_workspace_plan(workspace_id)) is not None and plan.is_paid
        )


class AppTransferGateway(AppTransfers, AppDefinitionImports):
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        dsl_factory: Callable[[Session], AppDslService],
        packages: AppPackageService,
        agent_packages: RosterAgentPackageExporter,
        workspace_skills: WorkspaceSkillReader,
        agent_importer: RosterAgentPackageImporter,
        recommended_packages: RecommendedAppPackageService,
    ) -> None:
        self._session_factory = session_factory
        self._dsl_factory = dsl_factory
        self._packages = packages
        self._agent_packages = agent_packages
        self._workspace_skills = workspace_skills
        self._agent_importer = agent_importer
        self._recommended_packages = recommended_packages

    @override
    def download_import(self, url: str) -> AbstractContextManager[BinaryIO]:
        return download_app_import_source(url)

    @override
    def read_import_yaml(self, source: BinaryIO) -> str | None:
        return try_read_yaml(source)

    @override
    def read_app_package(self, source: BinaryIO) -> AppImportPackage | None:
        return self._packages.read_package(source)

    def _import_actor(self, context: RequestContext) -> Account:
        with self._session_factory() as session:
            return console_app_actor(session, context)

    @override
    def import_dsl(
        self,
        context: RequestContext,
        params: AppImportParams,
        *,
        package: AppImportPackage | None = None,
        preserve_agent_bindings: bool = False,
    ) -> Import:
        result = self._import(
            context,
            params,
            package=package,
            preserve_agent_bindings=preserve_agent_bindings,
            discarded=_DISCARDED_IMPORT_STATUSES,
        )
        if result.created_app_id:
            start_private(result.created_app_id)
        return result

    @override
    def import_copy(self, context: RequestContext, params: AppImportParams) -> Import:
        return self._import(
            context, params, package=None, preserve_agent_bindings=True, discarded=_DISCARDED_COPY_STATUSES
        )

    def _import(
        self,
        context: RequestContext,
        params: AppImportParams,
        *,
        package: AppImportPackage | None,
        preserve_agent_bindings: bool,
        discarded: frozenset[ImportStatus],
    ) -> Import:
        account = self._import_actor(context)
        with self._session_factory() as session:
            result = self._dsl_factory(session).import_app(
                account=account,
                import_mode=params.mode,
                yaml_content=params.yaml_content,
                yaml_url=params.yaml_url,
                name=params.name,
                description=params.description,
                icon_type=params.icon_type,
                icon=params.icon,
                icon_background=params.icon_background,
                app_id=params.app_id,
                package=package,
                preserve_agent_bindings=preserve_agent_bindings,
                draft_hash=params.draft_hash if isinstance(params, DraftGuardedImportParams) else None,
                list_mode=params.list_mode,
            )
            if result.status in discarded:
                session.rollback()
            else:
                session.commit()
        if result.status not in discarded and result.app_created:
            AppQuotaService.invalidate_billing_cache(context.active_workspace_id)
        initialize_imported_app_creator_access(
            result, tenant_id=context.active_workspace_id, account_id=context.account_id
        )
        return result

    @override
    def confirm_definition(self, context: RequestContext, import_id: str) -> Import:
        account = self._import_actor(context)
        with self._session_factory() as session:
            result = self._dsl_factory(session).confirm_import(import_id=import_id, account=account)
            if result.status == ImportStatus.FAILED:
                session.rollback()
            else:
                session.commit()
        if result.status != ImportStatus.FAILED and result.app_created:
            AppQuotaService.invalidate_billing_cache(context.active_workspace_id)
        initialize_imported_app_creator_access(
            result, tenant_id=context.active_workspace_id, account_id=context.account_id
        )
        if result.created_app_id:
            start_private(result.created_app_id)
        return result

    @override
    def import_agent_package(self, context: RequestContext, source: BinaryIO) -> ImportedAppPackage:
        AppQuotaService.check_preflight_quota(
            tenant_id=context.active_workspace_id,
            added_slots=1,
            session_factory=self._session_factory,
        )
        account = self._import_actor(context)
        result = self._agent_importer.import_package(
            source=source,
            tenant_id=context.active_workspace_id,
            account_id=account.id,
            interface_language=account.interface_language,
        )
        return ImportedAppPackage(result.app_id, result.agent_id, result.warnings)

    @override
    def import_agent_template(self, context: RequestContext, params: AppImportParams) -> ImportedAppPackage:
        assert params.template_id is not None
        assert params.version_id is not None
        AppQuotaService.check_preflight_quota(
            tenant_id=context.active_workspace_id,
            added_slots=1,
            session_factory=self._session_factory,
        )
        source = self._recommended_packages.get_source(app_id=str(params.template_id), version_id=params.version_id)
        account = self._import_actor(context)
        result = self._agent_importer.import_template(
            source=source,
            exporter=self._agent_packages,
            tenant_id=context.active_workspace_id,
            account_id=account.id,
            interface_language=account.interface_language,
            name=params.name,
            description=params.description,
            icon_type=params.icon_type,
            icon=params.icon,
            icon_background=params.icon_background,
        )
        return ImportedAppPackage(result.app_id, result.agent_id, result.warnings)

    @override
    def import_agent_package_url(self, context: RequestContext, params: AppImportParams) -> ImportedAppPackage:
        assert params.package_url is not None
        AppQuotaService.check_preflight_quota(
            tenant_id=context.active_workspace_id,
            added_slots=1,
            session_factory=self._session_factory,
        )
        account = self._import_actor(context)
        result = self._agent_importer.import_package_url(
            url=params.package_url,
            tenant_id=context.active_workspace_id,
            account_id=account.id,
            interface_language=account.interface_language,
            name=params.name,
            description=params.description,
            icon_type=params.icon_type,
            icon=params.icon,
            icon_background=params.icon_background,
        )
        return ImportedAppPackage(result.app_id, result.agent_id, result.warnings)

    @override
    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult:
        return AppDslService.check_app_dependencies(tenant_id=context.active_workspace_id, app_id=app_id)

    @override
    def plan_workflow_tools(
        self, context: RequestContext, tools: Sequence[PackagedWorkflowTool], *, creates_root_app: bool
    ) -> dict[str, WorkflowToolTarget]:
        """Reuse tools that already exist here, and admit, name and reserve ids for the ones to create."""
        workspace_id = context.active_workspace_id
        with self._session_factory() as session:
            account = console_app_actor(session, context)
            existing = {
                provider.id: provider.name
                for provider in session.scalars(
                    select(WorkflowToolProvider).where(
                        WorkflowToolProvider.tenant_id == workspace_id,
                        WorkflowToolProvider.id.in_([tool.provider_id for tool in tools]),
                    )
                )
            }
            taken_names = set(
                session.scalars(select(WorkflowToolProvider.name).where(WorkflowToolProvider.tenant_id == workspace_id))
            )
            can_manage_tools = account.is_admin_or_owner
        missing = [tool for tool in tools if tool.provider_id not in existing]
        if missing and dify_config.RBAC_ENABLED:
            can_manage_tools = rbac_service.RBACService.CheckAccess.check(
                workspace_id, context.account_id, scene=RBACPermission.TOOL_MANAGE, resource_type=None, resource_id=None
            )
        if missing and not can_manage_tools:
            raise NoPermissionError("You do not have permission to create the workflow tools this App calls")
        AppQuotaService.check_preflight_quota(
            tenant_id=workspace_id,
            added_slots=len(missing) + int(creates_root_app),
            session_factory=self._session_factory,
        )
        targets = {
            provider_id: WorkflowToolTarget(provider_id=provider_id, name=name, create=False)
            for provider_id, name in existing.items()
        }
        for tool in missing:
            name, suffix = tool.name, 2
            while name in taken_names:
                name, suffix = f"{tool.name}_{suffix}", suffix + 1
            taken_names.add(name)
            targets[tool.provider_id] = WorkflowToolTarget(provider_id=str(uuid4()), name=name, create=True)
        return targets

    @override
    def create_workflow_tool(
        self, context: RequestContext, *, app_id: str, tool: PackagedWorkflowTool, target: WorkflowToolTarget
    ) -> None:
        """Publish an imported workflow and expose it as the Workflow Tool its callers already reference."""
        with self._session_factory.begin() as session:
            account = console_app_actor(session, context)
            app = require_console_app(session, context, app_id)
            workflow = WorkflowService().publish_workflow(session=session, app_model=app, account=account)
            app.workflow_id = workflow.id
            app.updated_by = account.id
            app.updated_at = naive_utc_now()
        WorkflowToolManageService.create_workflow_tool(
            user_id=context.account_id,
            tenant_id=context.active_workspace_id,
            workflow_app_id=app_id,
            name=target.name,
            label=tool.label,
            icon=dict(tool.icon),
            description=tool.description,
            parameters=tool.parameters,
            privacy_policy=tool.privacy_policy,
            labels=tool.labels,
            import_id=target.provider_id,
        )

    @override
    def copy_source_dsl(self, context: RequestContext, app_id: str) -> str:
        return self._serialize_dsl(
            lambda session: require_console_app(session, context, app_id),
            AppExportOptions(include_secret=True, preserve_agent_bindings=True),
        )

    @override
    def export_dsl(self, context: RequestContext, app_id: str, options: AppExportOptions) -> str:
        return self._serialize_dsl(
            lambda session: require_console_app(session, context, app_id, include_disabled=True), options
        )

    def _serialize_dsl(self, load_source: Callable[[Session], App], options: AppExportOptions) -> str:
        """Read the operation's source and DSL in one session; serialize after releasing it."""
        with self._session_factory() as session:
            app = load_source(session)
            dsl = self._dsl_factory(session)
            prepared = dsl.load_export_data(
                app_model=app,
                session=session,
                include_secret=options.include_secret,
                workflow_id=options.workflow_id,
                version_id=options.version_id,
                preserve_agent_bindings=options.preserve_agent_bindings,
            )
        return dsl.serialize_export_data(prepared)

    @staticmethod
    def _package_agent_id(session: Session, app: App) -> str | None:
        if app.mode != AppMode.AGENT:
            return None
        agent_id = app.bound_agent_id_with_session(session=session)
        if agent_id is None:
            raise AppExportAgentNotFoundError("Agent not found")
        return agent_id

    @override
    def export_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport:
        with self._session_factory() as session:
            source = require_console_app(session, context, app_id, include_disabled=True)
            agent_id = self._package_agent_id(session, source)
        if agent_id is not None:
            return self._agent_packages.export_for_download(
                tenant_id=context.active_workspace_id, app_id=app_id, agent_id=agent_id, version_id=options.version_id
            )
        return self._package_app(context, source, options)

    @override
    def prepare_publication(self, context: RequestContext, app_id: str) -> RosterAgentPackageExport:
        with self._session_factory() as session:
            source = require_console_app(session, context, app_id)
            agent_id = self._package_agent_id(session, source)
        if agent_id is not None:
            return self._agent_packages.export(
                tenant_id=context.active_workspace_id, app_id=app_id, agent_id=agent_id, version_id=None
            )
        return self._package_app(context, source, AppExportOptions(format="ifpkg", include_secret=False))

    def _package_app(self, context: RequestContext, app: App, options: AppExportOptions) -> RosterAgentPackageExport:
        return self._packages.export_app(
            workspace_skills=self._workspace_skills,
            app_model=app,
            include_secret=options.include_secret,
            workflow_id=options.workflow_id,
            preserve_agent_bindings=options.preserve_agent_bindings,
            may_bundle=lambda called_app: self._may_export_app(context, called_app),
        )

    @staticmethod
    def _may_export_app(context: RequestContext, app: App) -> bool:
        """Apply the export endpoint's App check to a workflow the exported App calls."""
        # Without RBAC, the workspace role the endpoint admitted covers every App in the workspace.
        if not dify_config.RBAC_ENABLED or app.maintainer == context.account_id:
            return True
        return rbac_service.RBACService.CheckAccess.check(
            context.active_workspace_id,
            context.account_id,
            scene=RBACPermission.APP_IMPORT_EXPORT_DSL,
            resource_type=RBACResourceScope.APP,
            resource_id=app.id,
        )


def notify_agent_app_updated(tenant_id: str, app_id: str) -> None:
    """Notify existing listeners after an Agent App change has committed."""
    app_was_updated.send(AppEvent(app_id, tenant_id, str(AppMode.AGENT)))


def notify_app_created(context: RequestContext, app: AppRecord) -> None:
    """Notify existing listeners and initialize access for a committed App."""
    AppService.notify_created_app(
        event=AppEvent(app.id, context.active_workspace_id, app.mode_compatible_with_agent),
        account_id=context.account_id,
        backing_agent_id=app.bound_agent_id,
    )


def notify_app_deleted(context: RequestContext, deleted: AppDeletion) -> None:
    """Publish cleanup for an already committed deletion."""
    AppService.notify_deleted_app(deleted, account_id=context.account_id)


class AppLifecycleGateway(AppLifecycle):
    """Integrate App persistence with existing Agent transaction participants.

    Agent services retain their current API. Their database-only operations join
    the App transaction; notification and resource cleanup run after it closes.
    """

    def __init__(
        self, *, session_factory: sessionmaker[Session], stage_evaluation_cleanup: StageTargetEvaluationCleanup
    ) -> None:
        """Prepare legacy App operations with transactional evaluation cleanup supplied by composition."""
        self._session_factory = session_factory
        self._stage_evaluation_cleanup = stage_evaluation_cleanup

    @override
    def create(self, context: RequestContext, params: CreateAppParams, settings: AppCreationSettings) -> AppRecord:
        quota = AppQuotaService.resolve_quota_for_app(
            context.active_workspace_id,
            is_universal=bool(settings.app.get("is_universal", False)),
        )
        with self._session_factory.begin() as session:
            account = console_app_actor(session, context)
            app = ConsoleAppRepository.insert_app_record(
                context.active_workspace_id, params, account, settings, session=session, quota=quota
            )
            if app.mode == AppMode.AGENT:
                initial_soul = AppService.prepare_agent_soul(context.active_workspace_id, session=session)
                try:
                    agent = create_backing_agent_for_app(
                        session,
                        tenant_id=context.active_workspace_id,
                        account_id=context.account_id,
                        app_id=app.id,
                        name=params.name,
                        description=params.description or "",
                        role=params.agent_role,
                        icon_type=AgentIconType(params.icon_type) if params.icon_type else None,
                        icon=params.icon,
                        icon_background=params.icon_background,
                        initial_soul=initial_soul,
                        quota=quota,
                    )
                except IntegrityError as exc:
                    raise AgentAppNameConflictError from exc
                return app_record(app, session=session, projection="detail-with-site", bound_agent_id=agent.id)
            return app_record(app, session=session, projection="detail-with-site")

    @override
    def create_draft(self, context: RequestContext, app_id: str) -> None:
        """Ensure an admitted Workflow App has a draft, keeping any competing first save."""
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            try:
                WorkflowService(self._session_factory).sync_draft_workflow(
                    app_model=app,
                    graph=copy.deepcopy(_STARTER_DRAFT_GRAPHS[AppMode(app.mode)]),
                    features=copy.deepcopy(_STARTER_DRAFT_FEATURES),
                    unique_hash=None,
                    account=console_app_actor(session, context),
                    environment_variables=[],
                    conversation_variables=[],
                    session=session,
                    serialize_creation=True,
                )
            except WorkflowHashNotEqualError:
                # A hashless save only conflicts if a draft already exists.
                return

    @override
    def delete(self, context: RequestContext, app_id: str, *, backfill: bool = True) -> AppDeletion:
        """Transfer a slot only for user deletions in Cloud, never for creation cleanup."""
        tenant_id = context.active_workspace_id
        backfill = backfill and FeatureService.has_app_subscription_limits()
        with self._session_factory.begin() as session:
            if backfill:
                lock_tenant_app_quota(session, tenant_id=tenant_id)
            app = require_console_app(session, context, app_id, include_disabled=True)
            return ConsoleAppRepository.delete_app_record(
                app,
                backfill=backfill,
                account_id=context.account_id,
                session=session,
                stage_evaluation_cleanup=self._stage_evaluation_cleanup,
            )

    @override
    def prepare_creation(self, context: RequestContext, params: CreateAppParams) -> AppCreationSettings:
        return AppService.prepare_creation(context.active_workspace_id, params)

    @override
    def created(self, context: RequestContext, app: AppRecord) -> None:
        notify_app_created(context, app)

    @override
    def updated(self, context: RequestContext, app: AppRecord) -> None:
        app_was_updated.send(AppEvent(app.id, context.active_workspace_id, app.mode_compatible_with_agent))

    @override
    def deleted(self, context: RequestContext, deleted: AppDeletion) -> None:
        notify_app_deleted(context, deleted)

    @override
    def present(self, context: RequestContext, app: AppRecord, *, mask_credentials: bool = False) -> AppRecord:
        app = replace(
            app, deleted_tools=AppResponseGateway.find_deleted_tools(context.active_workspace_id, app.tool_references)
        )
        return AppResponseGateway.mask_record(context, app) if mask_credentials else app


class AgentAppDetailPresentationGateway:
    """Resolve Agent detail metadata without holding the App persistence session."""

    def __init__(self, *, members: MemberService) -> None:
        self._members = members

    def can_export_disabled_agent(self, context: RequestContext, agent_id: str) -> bool:
        """Check whether the admitted caller may export a quota-disabled Roster Agent."""
        return _can_export_disabled_agent(self._members, context, agent_id)

    def present(self, context: RequestContext, detail: AgentAppDetail) -> AgentAppDetail:
        """Enrich a detached App record with access mode, permissions and tool availability."""
        access_mode = (
            EnterpriseService.WebAppAuth.get_app_access_mode_by_id(app_id=detail.app.id).access_mode
            if SystemFeatureService.is_webapp_auth_enabled()
            else None
        )
        app = replace(
            detail.app,
            access_mode=access_mode,
            deleted_tools=AppResponseGateway.find_deleted_tools(
                context.active_workspace_id, detail.app.tool_references
            ),
        )
        app = (
            AppResponseGateway.mask_agent_mode(context, app)
            if detail.should_mask_agent_mode
            else AppResponseGateway.mask_record(context, app)
        )
        permissions = self._members.permissions(
            context.active_workspace_id, context.account_id, agent_id=detail.agent_id
        )
        keys = permissions.agent.permission_keys_by_resource_ids([detail.agent_id]).get(detail.agent_id, [])
        return replace(detail, app=replace(app, permission_keys=keys))
