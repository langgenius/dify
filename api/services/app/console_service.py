"""Console app use cases with explicit identity and framework-neutral ports."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass, replace
from typing import BinaryIO, Literal, Protocol
from uuid import uuid4

import yaml

from domain.app_quota import ResourceKind
from machinery.context import RequestContext
from models.model import AppMode
from services.agent.errors import InvalidRosterAgentPackageError
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app_tracing_config_service import AppTraceSettings
from services.entities.app_entities import (
    AppChange,
    AppCreationSettings,
    AppDeletion,
    AppExportOptions,
    AppFieldChanges,
    AppListParams,
    AppPage,
    AppRecord,
    AppReference,
    CopyAppParams,
    CreateAppParams,
    ImportedAppPackage,
    RecentAppListItem,
    StarredAppListParams,
    UpdateAppParams,
)
from services.entities.dsl_entities import (
    AppImportPackage,
    AppImportParams,
    CheckDependenciesResult,
    DslImportWarning,
    Import,
    ImportStatus,
    PackagedWorkflowTool,
    dsl_app_mode,
    ensure_import_listed,
)
from services.workflow_tool_references import WorkflowToolTarget, retarget_workflow_tool_dsl

logger = logging.getLogger(__name__)


class ConsoleResourceLookupError(Exception):
    """A scoped resource lookup failed before the requested operation could proceed."""


class ConsoleAppNotFoundError(ConsoleResourceLookupError):
    """The App is absent or not visible to the caller."""


@dataclass(frozen=True, slots=True)
class ConsoleDisabledResourceIdentity:
    """Minimal display identity attached to a Console quota-disabled lookup error."""

    id: str
    name: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    can_export: bool | None = None


class ConsoleResourceQuotaDisabledError(ConsoleResourceLookupError):
    """A visible resource is locked by quota rather than missing."""

    def __init__(
        self,
        resource_type: ResourceKind = ResourceKind.APP,
        *,
        resource: ConsoleDisabledResourceIdentity | None = None,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
        bound_agent_creator: str | None = None,
    ) -> None:
        self.resource_type = resource_type
        self.resource = resource
        self.maintainer = maintainer
        self.bound_agent_id = bound_agent_id
        self.bound_agent_creator = bound_agent_creator
        super().__init__(f"{resource_type.capitalize()} disabled by quota")


class AppExportAgentNotFoundError(ConsoleAppNotFoundError):
    pass


class InvalidAppExportError(ValueError):
    pass


class AppExportPaidPlanRequiredError(Exception):
    pass


class CreatorsPlatformDisabledError(Exception):
    pass


class InvalidAppAccessModesError(ValueError):
    pass


class AppPermissions(Protocol):
    def filter_list(self, params: AppListParams) -> AppListParams: ...

    def keys_for(self, app_ids: list[str]) -> dict[str, list[str]]: ...


class ConsoleAppAccess(Protocol):
    def require_import(self, context: RequestContext, kind: Literal["url", "dsl", "agent"]) -> None: ...

    def imported_permissions(self, context: RequestContext, app_id: str) -> list[str]: ...

    def initialize_import_access(self, app_id: str) -> None: ...

    def inherit_access(self, source_app_id: str, app_id: str) -> None: ...

    def permissions(self, context: RequestContext, *, app_id: str | None = None) -> AppPermissions: ...

    def created_permissions(self, context: RequestContext, app_id: str) -> list[str]: ...

    def initialize_created_app(self, context: RequestContext, app_id: str) -> None: ...

    def access_modes(self, app_ids: list[str]) -> dict[str, str]: ...

    def access_mode(self, app_id: str) -> str | None: ...

    def can_export_version(self, workspace_id: str) -> bool: ...

    def require_disabled_app_identity_access(
        self,
        context: RequestContext,
        app_id: str,
        *,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
        bound_agent_creator: str | None = None,
    ) -> None: ...

    def can_export_disabled_app(
        self,
        context: RequestContext,
        app_id: str,
        *,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
    ) -> bool: ...


class ConsoleApps(Protocol):
    def list_apps(self, context: RequestContext, params: AppListParams | StarredAppListParams) -> AppPage: ...

    def recent(self, context: RequestContext, params: AppListParams) -> list[RecentAppListItem]: ...

    def get(self, context: RequestContext, app_id: str) -> AppRecord: ...

    def update(self, context: RequestContext, app_id: str, params: UpdateAppParams) -> AppRecord: ...

    def update_fields(self, context: RequestContext, app_id: str, changes: AppFieldChanges) -> AppRecord: ...

    def rename(self, context: RequestContext, app_id: str, name: str) -> AppRecord: ...

    def update_icon(
        self, context: RequestContext, app_id: str, *, icon: str, icon_background: str, icon_type: str | None
    ) -> AppRecord: ...

    def set_site_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppChange: ...

    def set_api_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppChange: ...

    def access_ready(self, context: RequestContext, app_id: str) -> bool: ...

    def agent_role(self, context: RequestContext, app_id: str) -> str | None: ...

    def set_starred(self, context: RequestContext, app_id: str, starred: bool) -> None: ...

    def get_reference(self, context: RequestContext, app_id: str, *, for_export: bool = False) -> AppReference: ...

    def get_trace(self, context: RequestContext, app_id: str) -> AppTraceSettings: ...


class AppTransfers(Protocol):
    def download_import(self, url: str) -> AbstractContextManager[BinaryIO]: ...

    def read_import_yaml(self, source: BinaryIO) -> str | None: ...

    def read_app_package(self, source: BinaryIO) -> AppImportPackage | None: ...

    def import_dsl(
        self,
        context: RequestContext,
        params: AppImportParams,
        *,
        package: AppImportPackage | None = None,
        preserve_agent_bindings: bool = False,
    ) -> Import: ...

    def import_copy(self, context: RequestContext, params: AppImportParams) -> Import: ...

    def confirm_import(self, context: RequestContext, import_id: str) -> tuple[Import, bool]: ...

    def import_agent_package(self, context: RequestContext, source: BinaryIO) -> ImportedAppPackage: ...

    def import_agent_template(self, context: RequestContext, params: AppImportParams) -> ImportedAppPackage: ...

    def import_agent_package_url(self, context: RequestContext, params: AppImportParams) -> ImportedAppPackage: ...

    def check_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult: ...

    def plan_workflow_tools(
        self, context: RequestContext, tools: Sequence[PackagedWorkflowTool], *, creates_root_app: bool
    ) -> dict[str, WorkflowToolTarget]: ...

    def create_workflow_tool(
        self, context: RequestContext, *, app_id: str, tool: PackagedWorkflowTool, target: WorkflowToolTarget
    ) -> None: ...

    def copy_source_dsl(self, context: RequestContext, app_id: str) -> str: ...

    def export_dsl(self, context: RequestContext, app_id: str, options: AppExportOptions) -> str: ...

    def export_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport: ...

    def prepare_publication(self, context: RequestContext, app_id: str) -> RosterAgentPackageExport: ...


class CreatorsPlatform(Protocol):
    def require_enabled(self) -> None: ...

    def upload(self, source: BinaryIO, *, filename: str) -> str: ...

    def authorize(self, account_id: str) -> str | None: ...

    def redirect_url(self, claim_code: str, oauth_code: str | None) -> str: ...


class AppTracingSettings(Protocol):
    def set_trace(self, context: RequestContext, app_id: str, settings: AppTraceSettings) -> None: ...


class AppLifecycle(Protocol):
    def create(self, context: RequestContext, params: CreateAppParams, settings: AppCreationSettings) -> AppRecord: ...

    def create_draft(self, context: RequestContext, app_id: str) -> None: ...

    def delete(self, context: RequestContext, app_id: str, *, backfill: bool) -> AppDeletion:
        """Delete atomically and return cleanup details. Only user deletions can replace capacity."""
        ...

    def prepare_creation(self, context: RequestContext, params: CreateAppParams) -> AppCreationSettings: ...

    def created(self, context: RequestContext, app: AppRecord) -> None: ...

    def updated(self, context: RequestContext, app: AppRecord) -> None: ...

    def deleted(self, context: RequestContext, deleted: AppDeletion) -> None: ...

    def present(self, context: RequestContext, app: AppRecord, *, mask_credentials: bool = False) -> AppRecord: ...


class ConsoleAppService:
    def __init__(
        self,
        *,
        apps: ConsoleApps,
        access: ConsoleAppAccess,
        transfers: AppTransfers,
        creators: CreatorsPlatform,
        tracing: AppTracingSettings,
        lifecycle: AppLifecycle,
    ) -> None:
        self._apps = apps
        self._access = access
        self._transfers = transfers
        self._creators = creators
        self._tracing = tracing
        self._lifecycle = lifecycle

    def access_ready(self, context: RequestContext, app_id: str) -> bool:
        """Whether an agent app has a published version its web app and Service API can serve."""
        return self._apps.access_ready(context, app_id)

    def agent_role(self, context: RequestContext, app_id: str) -> str | None:
        """The role of an agent app's backing agent; None for other apps."""
        return self._apps.agent_role(context, app_id)

    def import_app(self, context: RequestContext, params: AppImportParams, *, source: BinaryIO | None = None) -> Import:
        if source is not None:
            return self._import_package(context, params, source)
        if params.mode == "template":
            if (
                params.template_id is None
                or params.version_id is None
                or params.app_id
                or any(value is not None for value in (params.package_url, params.yaml_content, params.yaml_url))
            ):
                raise InvalidRosterAgentPackageError(
                    "template mode requires template_id and version_id without other sources"
                )
            self._require_agent_import(context, params)
            return self._import_agent_result(self._transfers.import_agent_template(context, params))
        if params.mode == "ifpkg-url":
            if (
                not params.package_url
                or params.app_id
                or params.yaml_content is not None
                or params.yaml_url is not None
            ):
                raise InvalidRosterAgentPackageError(
                    "ifpkg-url requires package_url and does not accept YAML or app_id"
                )
            self._require_agent_import(context, params)
            return self._import_agent_result(self._transfers.import_agent_package_url(context, params))
        if params.mode == "yaml-url" and params.yaml_url:
            self._access.require_import(context, "url")
            with self._transfers.download_import(params.yaml_url) as downloaded:
                content = self._transfers.read_import_yaml(downloaded)
                if content is None:
                    return self._import_package(context, params, downloaded)
                params = params.model_copy(update={"mode": "yaml-content", "yaml_content": content, "yaml_url": None})
        return self._import_dsl(context, params)

    def _require_agent_import(self, context: RequestContext, params: AppImportParams) -> None:
        self._access.require_import(context, "agent")
        ensure_import_listed(params.list_mode, AppMode.AGENT)

    def _import_package(self, context: RequestContext, params: AppImportParams, source: BinaryIO) -> Import:
        package = self._transfers.read_app_package(source)
        if package is not None:
            with closing(package):
                if package.workflow_tools:
                    return self._import_with_workflow_tools(context, params, package)
                return self._import_dsl(
                    context,
                    params.model_copy(update={"mode": "yaml-content", "yaml_content": package.dsl, "yaml_url": None}),
                    package=package,
                )
        self._require_agent_import(context, params)
        if params.app_id:
            raise InvalidRosterAgentPackageError("Roster Agent package import does not support overwriting an App")
        result = self._transfers.import_agent_package(context, source)
        return self._import_agent_result(result)

    def _import_with_workflow_tools(
        self, context: RequestContext, params: AppImportParams, package: AppImportPackage
    ) -> Import:
        """Create the workflows a package calls as Workflow Tools, then import the App that calls them.

        Workflow Tools already in the workspace are reused. New tools get their ids up front, so a DSL can
        reference a tool that is created after it and workflows that call each other need no order. Apps
        created before a failure are deleted.
        """
        self._access.require_import(context, "dsl")
        # The root App is imported last, so reject a mismatched one before any Workflow Tool is created.
        ensure_import_listed(params.list_mode, dsl_app_mode(yaml.safe_load(package.dsl)))
        targets = self._transfers.plan_workflow_tools(
            context, package.workflow_tools, creates_root_app=not params.app_id
        )
        created_app_ids: list[str] = []
        warnings: list[DslImportWarning] = []
        try:
            for tool in package.workflow_tools:
                target = targets[tool.provider_id]
                if not target.create:
                    continue
                with closing(package.open_workflow_tool(tool)) as workflow_package:
                    imported = self._import_dsl(
                        context,
                        AppImportParams(
                            mode="yaml-content",
                            yaml_content=retarget_workflow_tool_dsl(workflow_package.dsl, targets),
                        ),
                        package=workflow_package,
                    )
                if imported.app_id and imported.app_created:
                    created_app_ids.append(imported.app_id)
                if (
                    imported.status not in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}
                    or not imported.app_id
                ):
                    raise InvalidRosterAgentPackageError(
                        f"Workflow tool {tool.name!r} could not be imported: {imported.error}"
                    )
                try:
                    self._transfers.create_workflow_tool(context, app_id=imported.app_id, tool=tool, target=target)
                except ValueError as exc:
                    # Publishing validates the workflow against this workspace, e.g. its Knowledge Bases.
                    raise InvalidRosterAgentPackageError(
                        f"Workflow tool {tool.name!r} could not be created: {exc}"
                    ) from exc
                warnings.extend(
                    warning.model_copy(update={"path": f"workflow_tools.{tool.id}.{warning.path}"})
                    for warning in imported.warnings
                )
            result = self._import_dsl(
                context,
                params.model_copy(
                    update={
                        "mode": "yaml-content",
                        "yaml_content": retarget_workflow_tool_dsl(package.dsl, targets),
                        "yaml_url": None,
                    }
                ),
                package=package,
            )
        except Exception:
            self._discard_imported_apps(context, created_app_ids)
            raise
        if result.status == ImportStatus.FAILED:
            self._discard_imported_apps(context, created_app_ids)
            return result
        result.warnings = [*warnings, *result.warnings]
        if result.warnings and result.status == ImportStatus.COMPLETED:
            result.status = ImportStatus.COMPLETED_WITH_WARNINGS
        return result

    def _discard_imported_apps(self, context: RequestContext, app_ids: list[str]) -> None:
        for app_id in reversed(app_ids):
            try:
                self._delete(context, app_id, backfill=False)
            except Exception:
                logger.exception("Failed to delete App %s left by a failed package import", app_id)

    def _import_agent_result(self, result: ImportedAppPackage) -> Import:
        return Import(
            id=str(uuid4()),
            status=ImportStatus.COMPLETED_WITH_WARNINGS if result.warnings else ImportStatus.COMPLETED,
            app_id=result.app_id,
            app_mode=AppMode.AGENT,
            warnings=result.warnings,
        )

    def _import_dsl(
        self, context: RequestContext, params: AppImportParams, *, package: AppImportPackage | None = None
    ) -> Import:
        self._access.require_import(context, "dsl")
        result = self._transfers.import_dsl(context, params, package=package)
        self._set_import_permissions(context, result, created=result.app_created)
        self._initialize_import_access(result, created=result.app_created)
        return result

    def confirm_import(self, context: RequestContext, import_id: str) -> Import:
        result, created = self._transfers.confirm_import(context, import_id)
        self._set_import_permissions(context, result, created=created)
        self._initialize_import_access(result, created=created)
        return result

    def _set_import_permissions(self, context: RequestContext, result: Import, *, created: bool) -> None:
        if app_id := self._created_app_id(result, created=created):
            result.permission_keys = self._access.imported_permissions(context, app_id)

    def _initialize_import_access(self, result: Import, *, created: bool) -> None:
        # Only newly created apps get the default access mode; overwrites keep the target app's setting.
        if app_id := self._created_app_id(result, created=created):
            self._access.initialize_import_access(app_id)

    @staticmethod
    def _created_app_id(result: Import, *, created: bool) -> str | None:
        """The app id when the import completed by creating a new app; None for overwrites and unfinished imports."""
        if (
            created
            and result.app_id
            and result.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}
        ):
            return result.app_id
        return None

    def get_reference(self, context: RequestContext, app_id: str) -> AppReference:
        """Admit an existing console app without retaining its database session."""
        return self._apps.get_reference(context, app_id)

    def check_import_dependencies(self, context: RequestContext, app_id: str) -> CheckDependenciesResult:
        self._apps.get_reference(context, app_id)
        return self._transfers.check_dependencies(context, app_id)

    def list_apps(self, context: RequestContext, params: AppListParams | StarredAppListParams) -> AppPage:
        permissions = self._access.permissions(context)
        if isinstance(params, AppListParams):
            params = permissions.filter_list(params)
        page = self._apps.list_apps(context, params)
        if not page.data or (isinstance(params, AppListParams) and params.for_selection):
            return page
        app_ids = [app.id for app in page.data]
        modes = self._access.access_modes(app_ids)
        keys = permissions.keys_for(app_ids)
        return replace(
            page,
            data=[
                replace(app, access_mode=modes.get(app.id), permission_keys=keys.get(app.id, [])) for app in page.data
            ],
        )

    def recent(self, context: RequestContext, limit: int) -> list[RecentAppListItem]:
        permissions = self._access.permissions(context)
        apps = self._apps.recent(context, permissions.filter_list(AppListParams(limit=limit)))
        keys = permissions.keys_for([app.id for app in apps])
        return [replace(app, permission_keys=keys.get(app.id, [])) for app in apps]

    def get(self, context: RequestContext, app_id: str) -> AppRecord:
        try:
            loaded = self._apps.get(context, app_id)
        except ConsoleResourceQuotaDisabledError as error:
            self._access.require_disabled_app_identity_access(
                context,
                app_id,
                maintainer=error.maintainer,
                bound_agent_id=error.bound_agent_id,
                bound_agent_creator=error.bound_agent_creator,
            )
            if error.resource is not None:
                can_export = self._access.can_export_disabled_app(
                    context,
                    app_id,
                    maintainer=error.maintainer,
                    bound_agent_id=error.bound_agent_id,
                )
                raise ConsoleResourceQuotaDisabledError(
                    error.resource_type,
                    resource=replace(error.resource, can_export=can_export),
                    maintainer=error.maintainer,
                    bound_agent_id=error.bound_agent_id,
                    bound_agent_creator=error.bound_agent_creator,
                ) from error
            raise
        app = self._lifecycle.present(context, loaded, mask_credentials=True)
        access_mode = self._access.access_mode(app.id)
        keys = self._access.permissions(context, app_id=app.id).keys_for([app.id])
        return replace(app, access_mode=access_mode, permission_keys=keys.get(app.id, []))

    def create(self, context: RequestContext, params: CreateAppParams) -> AppRecord:
        settings = self._lifecycle.prepare_creation(context, params)
        app = self._lifecycle.create(context, params, settings)
        self._lifecycle.created(context, app)
        keys = self._access.created_permissions(context, app.id)
        self._access.initialize_created_app(context, app.id)
        return self._lifecycle.present(context, replace(app, permission_keys=keys))

    def create_with_draft(self, context: RequestContext, params: CreateAppParams) -> AppRecord:
        """Create a workflow-type app with the starter draft the editor saves on first open, so it exports as DSL.
        An app whose draft could not be saved is deleted again."""
        app = self.create(context, params)
        try:
            self._lifecycle.create_draft(context, app.id)
        except Exception:
            self._delete(context, app.id, backfill=False)
            raise
        return app

    def update(self, context: RequestContext, app_id: str, params: UpdateAppParams) -> AppRecord:
        app = self._apps.update(context, app_id, params)
        self._lifecycle.updated(context, app)
        return self.get(context, app_id)

    def update_fields(self, context: RequestContext, app_id: str, changes: AppFieldChanges) -> AppRecord:
        app = self._apps.update_fields(context, app_id, changes)
        self._lifecycle.updated(context, app)
        return self.get(context, app_id)

    def rename(self, context: RequestContext, app_id: str, name: str) -> AppRecord:
        app = self._apps.rename(context, app_id, name)
        self._lifecycle.updated(context, app)
        return app

    def update_icon(
        self, context: RequestContext, app_id: str, *, icon: str, icon_background: str, icon_type: str | None
    ) -> AppRecord:
        app = self._apps.update_icon(context, app_id, icon=icon, icon_background=icon_background, icon_type=icon_type)
        self._lifecycle.updated(context, app)
        return app

    def set_site_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppRecord:
        result = self._apps.set_site_enabled(context, app_id, enabled)
        if result.changed:
            self._lifecycle.updated(context, result.app)
        return result.app

    def set_api_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppRecord:
        result = self._apps.set_api_enabled(context, app_id, enabled)
        if result.changed:
            self._lifecycle.updated(context, result.app)
        return result.app

    def delete(self, context: RequestContext, app_id: str) -> None:
        """Delete an authorized App and allow replacement of one available Cloud slot."""
        self._delete(context, app_id, backfill=True)

    def _delete(self, context: RequestContext, app_id: str, *, backfill: bool) -> None:
        """Publish cleanup for both user deletions and compensation only after a successful commit."""
        deleted = self._lifecycle.delete(context, app_id, backfill=backfill)
        self._lifecycle.deleted(context, deleted)

    def set_starred(self, context: RequestContext, app_id: str, starred: bool) -> None:
        self._apps.set_starred(context, app_id, starred)

    def copy(self, context: RequestContext, app_id: str, params: CopyAppParams) -> tuple[Import, AppRecord | None]:
        dsl = self._transfers.copy_source_dsl(context, app_id)
        result = self._transfers.import_copy(
            context, AppImportParams(mode="yaml-content", yaml_content=dsl, **params.model_dump())
        )
        if result.status in {ImportStatus.FAILED, ImportStatus.PENDING}:
            return result, None
        if result.app_id is None:
            raise ConsoleAppNotFoundError
        app = self._apps.get(context, result.app_id)
        self._access.inherit_access(app_id, app.id)
        app = replace(app, permission_keys=self._access.created_permissions(context, app.id))
        return result, self._lifecycle.present(context, app)

    def export(self, context: RequestContext, app_id: str, options: AppExportOptions) -> str | RosterAgentPackageExport:
        if options.version_id is not None:
            app = self._apps.get_reference(context, app_id, for_export=True)
            if app.mode != "agent":
                raise InvalidAppExportError("version_id is only available for Agent Apps")
            if not self._access.can_export_version(context.active_workspace_id):
                raise AppExportPaidPlanRequiredError("This feature requires a paid plan.")
        if options.format == "yaml":
            return self._transfers.export_dsl(context, app_id, options)
        return self._transfers.export_package(context, app_id, options)

    def publish(self, context: RequestContext, app_id: str) -> str:
        # Validate ownership before producing external effects, including feature rejection.
        app = self._apps.get_reference(context, app_id)
        self._creators.require_enabled()
        with self._transfers.prepare_publication(context, app.id) as package:
            claim_code = self._creators.upload(package.archive, filename=package.filename)
        code = self._creators.authorize(context.account_id)
        return self._creators.redirect_url(claim_code, code)

    def get_trace(self, context: RequestContext, app_id: str) -> AppTraceSettings:
        return self._apps.get_trace(context, app_id)

    def set_trace(self, context: RequestContext, app_id: str, settings: AppTraceSettings) -> None:
        self._apps.get_reference(context, app_id)
        self._tracing.set_trace(context, app_id, settings)
