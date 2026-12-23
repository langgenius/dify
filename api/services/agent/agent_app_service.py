"""Application services for Agent App workflow references and presentation features."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any, Protocol

from domain.app_quota import UNLIMITED_APP_QUOTA, AppQuotaAllowance, ResourceKind
from machinery.context import RequestContext
from services.agent.agent_app_contracts import (
    AgentApiAccess,
    AgentApiAccessChange,
    AgentAppCopied,
    AgentAppCopy,
    AgentAppDetail,
    AgentAppListPage,
    AgentAppNotFoundError,
    AgentAppReference,
    AgentReferencingWorkflow,
)
from services.agent.agent_config_contracts import AgentConfigSelection
from services.agent.invite_options import AgentListVisibility
from services.app.console_service import ConsoleResourceQuotaDisabledError
from services.entities.app_entities import (
    AppCreationSettings,
    AppDeletion,
    AppListParams,
    AppRecord,
    CreateAppParams,
    UpdateAppParams,
)
from services.rbac.contracts import ResourcePermissionSnapshot


class AgentAppAccessStore(Protocol):
    """Resolve Agent App targets, configuration versions, and referencing workflows."""

    def resolve_config_selection(
        self, context: RequestContext, agent_id: str, *, version_id: str | None, build: bool, for_write: bool
    ) -> AgentConfigSelection:
        """Select config from the admitted Agent, preparing the write draft when needed."""
        ...

    def resolve_workflow_config_selection(
        self,
        context: RequestContext,
        app_id: str,
        *,
        node_id: str | None,
        version_id: str | None,
        build: bool,
        for_write: bool,
    ) -> AgentConfigSelection:
        """Select the config of a tenant workflow node."""
        ...

    def resolve_existing_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str:
        """Return the tenant's existing runtime App ID without creating it."""
        ...

    def resolve_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str:
        """Return the tenant's runtime App ID and materialize it for inline Agents if needed."""
        ...

    def list_calling_apps(
        self, *, tenant_id: str, agent_id: str, accessible_agent_ids: set[str] | None
    ) -> list[AgentAppReference]: ...

    def list_referencing_workflows(self, *, tenant_id: str, agent_id: str) -> list[AgentReferencingWorkflow]: ...


class AgentAppFeatures(Protocol):
    def resolve_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str: ...

    def update_features(self, *, tenant_id: str, app_id: str, account_id: str, config: dict[str, Any]) -> None: ...


class AgentFeatureValidator(Protocol):
    def validate_features(self, tenant_id: str, config: dict[str, Any]) -> dict[str, Any]: ...


class AgentApiAccessStore(Protocol):
    """Read and update API access within the Agent App's tenant scope."""

    def get_api_access(self, *, tenant_id: str, agent_id: str) -> AgentApiAccess:
        """Return access state, or raise AgentAppNotFoundError for an inaccessible Agent."""
        ...

    def set_api_access(self, *, tenant_id: str, agent_id: str, account_id: str, enabled: bool) -> AgentApiAccessChange:
        """Commit the setting and state together; reject enabling an unpublished Agent."""
        ...


class AgentApiAccessService:
    """Manage Agent API access and notify listeners only after a successful change."""

    def __init__(self, *, store: AgentApiAccessStore, notify_updated: Callable[[str, str], None]) -> None:
        self._store = store
        self._notify_updated = notify_updated

    def get(self, context: RequestContext, agent_id: str) -> AgentApiAccess:
        """Return the admitted workspace's Agent access state, or raise if absent."""
        return self._store.get_api_access(tenant_id=context.active_workspace_id, agent_id=agent_id)

    def set_enabled(self, context: RequestContext, agent_id: str, enabled: bool) -> AgentApiAccess:
        """Commit the setting and emit an update only when its value changes."""
        result = self._store.set_api_access(
            tenant_id=context.active_workspace_id, agent_id=agent_id, account_id=context.account_id, enabled=enabled
        )
        if result.changed:
            self._notify_updated(context.active_workspace_id, result.access.app_id)
        return result.access


class AgentAppDeletionStore(Protocol):
    """Persist deletion of a tenant-owned Agent App."""

    def resolve_roster_app_id(self, *, tenant_id: str, agent_id: str, include_disabled: bool) -> str:
        """Return the Agent's App ID or raise AgentAppNotFoundError."""
        ...

    def delete_agent(self, context: RequestContext, agent_id: str, *, backfill: bool) -> AppDeletion:
        """Commit deletion and optional Cloud backfill or raise AgentAppNotFoundError for an absent target."""
        ...


class AgentAppDeletionService:
    """Coordinate Agent App deletion and post-commit cleanup."""

    def __init__(
        self,
        *,
        store: AgentAppDeletionStore,
        require_undeployed: Callable[[str], None],
        notify_deleted: Callable[[RequestContext, AppDeletion], None],
        backfill: bool,
    ) -> None:
        self._store = store
        self._require_undeployed = require_undeployed
        self._notify_deleted = notify_deleted
        self._backfill = backfill

    def delete(self, context: RequestContext, agent_id: str) -> None:
        """Delete the admitted workspace's Agent App that no environment runs, then publish its cleanup."""
        self._require_undeployed(
            self._store.resolve_roster_app_id(
                tenant_id=context.active_workspace_id, agent_id=agent_id, include_disabled=True
            )
        )
        deleted = self._store.delete_agent(context, agent_id, backfill=self._backfill)
        self._notify_deleted(context, deleted)


class AgentAppDetailStore(Protocol):
    """Materialize Agent runtime details and commit changes in bounded transactions."""

    def get_agent_detail(self, context: RequestContext, agent_id: str) -> AgentAppDetail: ...

    def get_agent_build_conversation(
        self, context: RequestContext, agent_id: str, *, app_id: str
    ) -> tuple[str, int]: ...

    def update_agent(self, context: RequestContext, agent_id: str, params: UpdateAppParams) -> str: ...


class AgentAppDetailPresentation(Protocol):
    def present(self, context: RequestContext, detail: AgentAppDetail) -> AgentAppDetail:
        """Resolve external metadata without holding a database transaction."""
        ...

    def can_export_disabled_agent(self, context: RequestContext, agent_id: str) -> bool:
        """Check whether the admitted caller may export a quota-disabled Roster Agent."""
        ...


class AgentAppDetailService:
    """Coordinate Agent App updates, external metadata and editor Build conversations."""

    def __init__(
        self,
        *,
        store: AgentAppDetailStore,
        presentation: AgentAppDetailPresentation,
        notify_updated: Callable[[str, str], None],
    ) -> None:
        self._store = store
        self._presentation = presentation
        self._notify_updated = notify_updated

    def get(self, context: RequestContext, agent_id: str) -> AgentAppDetail:
        """Return a detached detail for an admitted Agent and ensure its Build conversation exists."""
        try:
            detail = self._store.get_agent_detail(context, agent_id)
        except ConsoleResourceQuotaDisabledError as error:
            if error.resource_type == ResourceKind.ROSTER_AGENT and error.resource is not None:
                can_export = self._presentation.can_export_disabled_agent(context, agent_id)
                raise ConsoleResourceQuotaDisabledError(
                    error.resource_type,
                    resource=replace(error.resource, can_export=can_export),
                    maintainer=error.maintainer,
                    bound_agent_id=error.bound_agent_id,
                    bound_agent_creator=error.bound_agent_creator,
                ) from error
            raise
        detail = self._presentation.present(context, detail)
        conversation_id, count = self._store.get_agent_build_conversation(context, agent_id, app_id=detail.app.id)
        return replace(detail, debug_conversation_id=conversation_id, debug_conversation_message_count=count)

    def update(self, context: RequestContext, agent_id: str, params: UpdateAppParams) -> AgentAppDetail:
        """Commit an Agent App update, send its update event, and return the current detail."""
        app_id = self._store.update_agent(context, agent_id, params)
        self._notify_updated(context.active_workspace_id, app_id)
        return self.get(context, agent_id)


class AgentAppCollectionStore(Protocol):
    """Read Agent App pages and persist new Apps with their backing Agents."""

    def list_apps(
        self, context: RequestContext, params: AppListParams, *, accessible_agent_ids: set[str] | None
    ) -> AgentAppListPage:
        """Return a tenant-scoped page after committing its per-account Build conversations.

        The adapter enforces one editor mapping per Agent, account and draft surface
        with a unique key. A failure rolls back the page's conversation changes.
        """
        ...

    def create_agent_app(
        self,
        context: RequestContext,
        params: CreateAppParams,
        settings: AppCreationSettings,
        *,
        default_model: tuple[str, str] | None,
        quota: AppQuotaAllowance = UNLIMITED_APP_QUOTA,
    ) -> AppRecord:
        """Commit the App, Agent and initial configuration together.

        A missing model seeds an empty Soul. The tenant's unique roster name
        constraint rejects conflicting names and the transaction rolls back.
        """
        ...

    def copy_agent_app(
        self,
        context: RequestContext,
        agent_id: str,
        overrides: AgentAppCopy,
        settings: AppCreationSettings,
        *,
        quota: AppQuotaAllowance = UNLIMITED_APP_QUOTA,
    ) -> AgentAppCopied:
        """Commit a private copy and detach the source/target identities."""
        ...


class AgentAppCollectionAccess(Protocol):
    """Resolve list visibility before starting the database work."""

    def permissions(self, context: RequestContext) -> tuple[set[str] | None, ResourcePermissionSnapshot]:
        """Return the visible Agent ids and the admitted caller's Agent permissions."""
        ...


class AgentAppCollectionService:
    """Coordinate Agent App creation and per-account collection presentation."""

    def __init__(
        self,
        *,
        store: AgentAppCollectionStore,
        access: AgentAppCollectionAccess,
        prepare_creation: Callable[[str, CreateAppParams], AppCreationSettings],
        resolve_default_model: Callable[[str], tuple[str, str] | None],
        notify_created: Callable[[RequestContext, AppRecord], None],
        detail: AgentAppDetailService,
        inherit_webapp_access: Callable[[str, str], None],
        resolve_quota: Callable[[str], AppQuotaAllowance] | None = None,
    ) -> None:
        self._store = store
        self._access = access
        self._prepare_creation = prepare_creation
        self._resolve_default_model = resolve_default_model
        self._notify_created = notify_created
        self._detail = detail
        self._inherit_webapp_access = inherit_webapp_access
        self._resolve_quota = resolve_quota

    def list_apps(self, context: RequestContext, params: AppListParams) -> AgentAppListPage:
        """Return only visible Agents with permission keys, with no open session on return."""
        agent_ids, permissions = self._access.permissions(context)
        page = self._store.list_apps(context, params, accessible_agent_ids=agent_ids)
        keys = permissions.permission_keys_by_resource_ids([item.agent_id for item in page.data if item.agent_id])
        return replace(
            page,
            data=[
                replace(item, permission_keys=keys.get(item.agent_id, [])) if item.agent_id else item
                for item in page.data
            ],
        )

    def create(self, context: RequestContext, params: CreateAppParams) -> AgentAppDetail:
        """Create an Agent App, then return the admitted creator's complete Agent detail."""
        tenant_id = context.active_workspace_id
        quota = self._resolve_quota(tenant_id) if self._resolve_quota is not None else None
        settings = self._prepare_creation(tenant_id, params)
        default_model = self._resolve_default_model(tenant_id)
        if quota is not None:
            app = self._store.create_agent_app(context, params, settings, default_model=default_model, quota=quota)
        else:
            app = self._store.create_agent_app(context, params, settings, default_model=default_model)
        self._notify_created(context, app)
        if app.bound_agent_id is None:
            raise AgentAppNotFoundError
        return self._detail.get(context, app.bound_agent_id)

    def copy(self, context: RequestContext, agent_id: str, overrides: AgentAppCopy) -> AgentAppDetail:
        """Create a private copy, initialize its access, and return the committed Agent detail."""
        tenant_id = context.active_workspace_id
        quota = self._resolve_quota(tenant_id) if self._resolve_quota is not None else None
        # Agent App template settings depend only on the mode.
        settings = self._prepare_creation(tenant_id, CreateAppParams(name=overrides.name or "Agent", mode="agent"))
        if quota is not None:
            copied = self._store.copy_agent_app(context, agent_id, overrides, settings, quota=quota)
        else:
            copied = self._store.copy_agent_app(context, agent_id, overrides, settings)
        self._notify_created(context, copied.app)
        self._inherit_webapp_access(copied.source_app_id, copied.app.id)
        if copied.app.bound_agent_id is None:
            raise AgentAppNotFoundError
        return self._detail.get(context, copied.app.bound_agent_id)


class AgentAppAccessService:
    def __init__(self, *, store: AgentAppAccessStore, visibility: AgentListVisibility) -> None:
        """Use the injected store to resolve tenant-scoped Agent App data."""
        self._store = store
        self._visibility = visibility

    def list_calling_apps(self, context: RequestContext, agent_id: str) -> list[AgentAppReference]:
        """Resolve the parent's visibility separately from access to the selected target."""
        return self._store.list_calling_apps(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            accessible_agent_ids=self._visibility.visible_ids(context),
        )

    def resolve_config_selection(
        self, context: RequestContext, agent_id: str, *, version_id: str | None, build: bool, for_write: bool
    ) -> AgentConfigSelection:
        """Return the selected asset version with no live ORM objects or session."""
        return self._store.resolve_config_selection(
            context, agent_id, version_id=version_id, build=build, for_write=for_write
        )

    def resolve_workflow_config_selection(
        self,
        context: RequestContext,
        app_id: str,
        *,
        node_id: str | None,
        version_id: str | None,
        build: bool,
        for_write: bool,
    ) -> AgentConfigSelection:
        """Select the admitted workflow configuration before opening any asset store."""
        return self._store.resolve_workflow_config_selection(
            context, app_id, node_id=node_id, version_id=version_id, build=build, for_write=for_write
        )

    def resolve_existing_runtime_app_id(self, context: RequestContext, agent_id: str) -> str:
        """Require an existing runtime App in the admitted workspace without writing."""
        return self._store.resolve_existing_runtime_app_id(tenant_id=context.active_workspace_id, agent_id=agent_id)

    def resolve_runtime_app_id(self, context: RequestContext, agent_id: str) -> str:
        """Resolve the admitted workspace's runtime App, creating a missing inline backing App if needed."""
        return self._store.resolve_runtime_app_id(tenant_id=context.active_workspace_id, agent_id=agent_id)

    def list_referencing_workflows(self, context: RequestContext, agent_id: str) -> list[AgentReferencingWorkflow]:
        return self._store.list_referencing_workflows(tenant_id=context.active_workspace_id, agent_id=agent_id)


class AgentAppFeatureConfigService:
    def __init__(self, *, features: AgentAppFeatures, validator: AgentFeatureValidator) -> None:
        self._features = features
        self._validator = validator

    def update_features(self, context: RequestContext, agent_id: str, config: dict[str, Any]) -> None:
        app_id = self._features.resolve_runtime_app_id(tenant_id=context.active_workspace_id, agent_id=agent_id)
        validated = self._validator.validate_features(context.active_workspace_id, config)
        self._features.update_features(
            tenant_id=context.active_workspace_id,
            app_id=app_id,
            account_id=context.account_id,
            config=validated,
        )
