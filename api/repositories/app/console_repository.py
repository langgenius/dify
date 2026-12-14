"""Console app persistence, reusing the established app queries and write operations.

Console operations own short Sessions and materialize response records before
closing them. Shared model queries accept an explicit caller-owned Session for
existing use cases that still need attached models.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol, cast, override
from uuid import UUID

import sqlalchemy as sa
from pydantic import TypeAdapter
from sqlalchemy import delete, select
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from constants.trigger import TRIGGER_NODE_TYPES
from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from core.app.public_runtime import published_app_filter
from enums.agent import WorkflowAgentBindingType
from libs.datetime_utils import naive_utc_now
from libs.pagination import PaginatedResult, paginate_query
from machinery.context import AppRequestContext, RequestContext
from models.account import Account, AccountStatus, Tenant
from models.account_webapp import AccountWebApp
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentIconType,
    AgentScope,
    AgentStatus,
    AgentWorkspaceBinding,
    WorkflowAgentNodeBinding,
)
from models.api_based_extension import APIBasedExtension
from models.enums import AppStatus, EndUserType, TagType
from models.evaluation import EvaluationTargetType
from models.model import App, AppMode, AppModelConfig, AppStar, EndUser, IconType, Site, Tag, TagBinding
from models.skill import AgentSkillBinding
from models.workflow import Workflow
from models.workflow_conversion import ConversionExtension, ConvertedWorkflow, WorkflowConversionSource
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.app.response import app_record, app_summary
from repositories.app_definition_query_repository import load_app_parameter_config
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.tag_repository import TagRepository
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from services.agent.errors import (
    AgentAccessNotReadyError,
    AgentNameConflictError,
)
from services.app.console_service import ConsoleAppNotFoundError, ConsoleApps
from services.app.draft_definition_contracts import DraftDefinitionApps
from services.app.query_service import AppDescription, DiscoveryApps, RelatedApps
from services.app_creation_records import create_installed_app_record, create_site_record
from services.app_tracing_config_service import AppTraceSettings
from services.consumer_service import (
    CONSUMER_APP_MODES,
    ConsumerApp,
    ConsumerAppNotFoundError,
    ConsumerAppsQuery,
    ConsumerIdentity,
)
from services.entities.app_entities import (
    RECENT_APP_MODES,
    SUPPORTED_APP_TYPES,
    AgentAppPublicationCounts,
    AppAgentBinding,
    AppChange,
    AppCreationSettings,
    AppDeletion,
    AppEvent,
    AppFieldChanges,
    AppListBaseParams,
    AppListParams,
    AppListSortBy,
    AppPage,
    AppRecord,
    AppReference,
    AppSummary,
    AppUpdateArguments,
    CreateAppParams,
    RecentAppListItem,
    RecentAppMode,
    StarredAppListParams,
    UpdateAppParams,
)
from services.errors.app import AppDiscoveryNotFoundError
from services.errors.base import NoPermissionError
from services.errors.workflow_service import WorkflowConversionError
from services.openapi.visibility import apply_openapi_gate
from services.retention.log_export_command import AppLogExportTarget
from services.workflow.contracts import PreparedDraftSync
from services.workflow.draft_variables.contracts import DraftOwnerReader

logger = logging.getLogger(__name__)

type ConsumerAppRow = tuple[App, str | None, datetime | None, datetime | None, datetime | None]

_app_trace_settings_adapter = TypeAdapter(AppTraceSettings)

# Modes whose apps own a draft workflow; only chatflows also hold conversation variables.
_DRAFT_APP_MODES = frozenset({AppMode.ADVANCED_CHAT, AppMode.WORKFLOW})
_CONVERSATION_VARIABLE_APP_MODES = frozenset({AppMode.ADVANCED_CHAT})


class StageTargetEvaluationCleanup(Protocol):
    """Stage target evaluation cleanup in an existing transaction, deferring external effects until commit."""

    def __call__(self, *, session: Session, tenant_id: str, target_type: str, target_id: str) -> None:
        """Delete evaluation records in the caller's session without committing it."""
        ...


def find_normal_app(
    session: Session, *, workspace_id: str, app_id: str, refresh: bool = False, for_update: bool = False
) -> App | None:
    """Shared owner-scoped lookup; imports explicitly refresh an attached target."""
    statement = (
        select(App)
        .where(
            App.id == app_id,
            App.tenant_id == workspace_id,
            App.status == AppStatus.NORMAL,
        )
        .limit(1)
        .execution_options(populate_existing=refresh)
    )
    return session.scalar(statement.with_for_update() if for_update else statement)


def find_console_app(session: Session, *, workspace_id: str, app_id: str) -> App | None:
    """Shared normal-app lookup, including the hidden workflow backing-app gate."""
    app = find_normal_app(session, workspace_id=workspace_id, app_id=app_id)
    if app is not None:
        binding = app.agent_app_binding_with_session(session=session, include_archived=True)
        if binding is not None and binding.scope == AgentScope.WORKFLOW_ONLY:
            return None
    return app


def require_console_app(session: Session, context: RequestContext, app_id: str) -> App:
    app = find_console_app(session, workspace_id=context.active_workspace_id, app_id=app_id)
    if app is None:
        raise ConsoleAppNotFoundError("App not found")
    return app


def _require_app_of_mode(session: Session, *, workspace_id: str, app_id: str, modes: frozenset[AppMode]) -> App:
    """Load a visible app of one of ``modes``; an app of another mode is reported as not found."""
    app = find_console_app(session, workspace_id=workspace_id, app_id=app_id)
    if app is None:
        raise ConsoleAppNotFoundError("App not found.")
    if app.mode not in modes:
        supported = {mode.value for mode in modes}
        raise ConsoleAppNotFoundError(f"App mode is not in the supported list: {supported}")
    return app


def console_app_actor(session: Session, context: RequestContext) -> Account:
    account = session.get(Account, context.account_id)
    tenant = session.get(Tenant, context.active_workspace_id)
    if account is None or tenant is None:
        raise NoPermissionError("Workspace membership not found")
    account.set_current_tenant_with_session(tenant, session=session)
    if account.current_tenant_id != context.active_workspace_id:
        raise NoPermissionError("Workspace membership not found")
    return account


class ConsoleAppRepository(ConsoleApps, DiscoveryApps, RelatedApps, DraftOwnerReader, DraftDefinitionApps):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def maintainers(self, context: RequestContext, app_ids: list[str]) -> dict[str, str | None]:
        """Requested normal apps scoped to the admitted workspace."""
        if not app_ids:
            return {}
        with self._session_factory() as session:
            rows = session.execute(
                select(App.id, App.maintainer).where(
                    App.id.in_(app_ids), App.tenant_id == context.active_workspace_id, App.status == AppStatus.NORMAL
                )
            )
            return dict(rows.tuples().all())

    @override
    def require_draft_owner(self, *, workspace_id: str, owner_id: str) -> None:
        """Require a chatflow or workflow app inside the workspace."""
        with self._session_factory() as session:
            _require_app_of_mode(session, workspace_id=workspace_id, app_id=owner_id, modes=_DRAFT_APP_MODES)

    @override
    def find_draft_workflow_id(self, *, workspace_id: str, owner_id: str) -> str | None:
        with self._session_factory() as session:
            app = _require_app_of_mode(session, workspace_id=workspace_id, app_id=owner_id, modes=_DRAFT_APP_MODES)
            return find_draft_workflow_id(session, tenant_id=workspace_id, owner_id=app.id)

    @override
    def find_conversation_variable_app(self, *, workspace_id: str, app_id: str) -> str:
        with self._session_factory() as session:
            return _require_app_of_mode(
                session, workspace_id=workspace_id, app_id=app_id, modes=_CONVERSATION_VARIABLE_APP_MODES
            ).id

    @override
    def find_environment_variable_app(self, *, workspace_id: str, app_id: str) -> str:
        with self._session_factory() as session:
            return _require_app_of_mode(session, workspace_id=workspace_id, app_id=app_id, modes=_DRAFT_APP_MODES).id

    def get_log_export_target(self, app_id: str) -> AppLogExportTarget:
        """Load a trusted server operator's visible App and any bound Agent in its actual workspace."""
        with self._session_factory() as session:
            workspace_id = session.scalar(select(App.tenant_id).where(App.id == app_id))
            if workspace_id is None:
                raise ConsoleAppNotFoundError("App not found.")
            app = find_console_app(session, workspace_id=workspace_id, app_id=app_id)
            if app is None:
                raise ConsoleAppNotFoundError("App not found.")
            agent_id = app.bound_agent_id_with_session(session=session)
            if app.mode == AppMode.AGENT and agent_id is None:
                raise ConsoleAppNotFoundError("The app's bound Agent was not found.")
            return AppLogExportTarget(app_id=app.id, tenant_id=app.tenant_id, mode=app.mode, agent_id=agent_id)

    @staticmethod
    def _consumer_query(identity: ConsumerIdentity, *, require_relation: bool) -> sa.Select[ConsumerAppRow]:
        """Build published WebApp candidates for an admitted Account without executing SQL.

        Personal state is owner-scoped; callers must still enforce access policy.
        Only supported modes with an active Site and publication can be returned.
        """
        stmt = (
            select(App, Site.code, AccountWebApp.favorited_at, AccountWebApp.last_used_at, AccountWebApp.removed_at)
            .join(Site, Site.app_id == App.id)
            .join(
                AccountWebApp,
                sa.and_(
                    AccountWebApp.tenant_id == App.tenant_id,
                    AccountWebApp.app_id == App.id,
                    AccountWebApp.account_id == identity.account_id,
                ),
                isouter=not require_relation,
            )
            .where(
                App.status == AppStatus.NORMAL,
                App.mode.in_(CONSUMER_APP_MODES),
                App.enable_site.is_(True),
                Site.status == AppStatus.NORMAL,
                Site.code.is_not(None),
                Site.code != "",
                published_app_filter(),
            )
        )
        return stmt

    @staticmethod
    def _consumer_app(identity: ConsumerIdentity, row: Row[ConsumerAppRow], view: str) -> ConsumerApp:
        app, code, favorited_at, last_used, removed_at = row
        if not code:
            raise ValueError("A published consumer WebApp must have a site code.")
        timestamp = last_used if view == "recent" else favorited_at if view == "favorites" else None
        continuation = base64.urlsafe_b64encode(
            json.dumps(
                [
                    identity.account_id,
                    view,
                    timestamp.isoformat() if timestamp is not None else None,
                    app.id,
                ]
            ).encode()
        ).decode()
        return ConsumerApp(
            id=app.id,
            name=app.name,
            description=app.description,
            mode=app.mode,
            icon_type=app.icon_type,
            icon=app.icon,
            icon_background=app.icon_background,
            app_code=code,
            is_favorite=favorited_at is not None and removed_at is None,
            last_used_at=last_used,
            continuation=continuation,
        )

    def candidates(
        self,
        identity: ConsumerIdentity,
        query: ConsumerAppsQuery,
        *,
        after: str | None,
        limit: int,
        shared_ids: Sequence[str] | None,
    ) -> tuple[ConsumerApp, ...]:
        stmt = self._consumer_query(identity, require_relation=query.view != "shared")
        timestamp = None
        if query.view == "recent":
            timestamp = stmt.selected_columns.last_used_at
            stmt = stmt.where(timestamp.is_not(None), AccountWebApp.removed_at.is_(None))
        elif query.view == "favorites":
            stmt = stmt.where(AccountWebApp.favorited_at.is_not(None), AccountWebApp.removed_at.is_(None))
            timestamp = AccountWebApp.favorited_at
        else:
            stmt = stmt.where(App.id.in_(shared_ids or ()))
        if query.name:
            stmt = stmt.where(App.name.icontains(query.name, autoescape=True))
        if after is not None:
            try:
                owner, view, time_value, app_id = json.loads(base64.b64decode(after, altchars=b"-_", validate=True))
                if owner != identity.account_id or view != query.view:
                    raise ValueError
                app_id = str(UUID(app_id))
                if timestamp is None:
                    stmt = stmt.where(App.id > app_id)
                else:
                    moment = datetime.fromisoformat(time_value)
                    stmt = stmt.where(sa.or_(timestamp < moment, sa.and_(timestamp == moment, App.id > app_id)))
            except (ValueError, TypeError):
                raise ValueError("Invalid consumer App cursor.") from None
        if timestamp is not None:
            stmt = stmt.order_by(timestamp.desc())
        stmt = stmt.order_by(App.id).limit(limit)
        with self._session_factory() as session:
            return tuple(self._consumer_app(identity, row, query.view) for row in session.execute(stmt))

    def by_ids(self, identity: ConsumerIdentity, app_ids: Sequence[str]) -> tuple[ConsumerApp, ...]:
        if not app_ids:
            return ()
        with self._session_factory() as session:
            return tuple(
                self._consumer_app(identity, row, "shared")
                for row in session.execute(
                    self._consumer_query(identity, require_relation=False).where(App.id.in_(app_ids)).order_by(App.id)
                )
            )

    @staticmethod
    def _active_consumer_account(session: Session, identity: ConsumerIdentity) -> bool:
        return (
            session.scalar(
                select(Account.id).where(
                    Account.id == identity.account_id,
                    Account.status.in_((AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED)),
                )
            )
            is not None
        )

    @staticmethod
    def _locked_webapp_state(
        session: Session, identity: ConsumerIdentity, *, tenant_id: str, app_id: str
    ) -> AccountWebApp:
        scope = (
            AccountWebApp.account_id == identity.account_id,
            AccountWebApp.tenant_id == tenant_id,
            AccountWebApp.app_id == app_id,
        )
        # Avoid locking a missing row: concurrent MySQL inserts would share a gap lock.
        if session.scalar(select(AccountWebApp.id).where(*scope)) is None:
            try:
                with session.begin_nested():
                    session.add(AccountWebApp(account_id=identity.account_id, tenant_id=tenant_id, app_id=app_id))
                    session.flush()
            except IntegrityError:
                # A concurrent first use or favorite may have created the relation.
                state = session.scalar(select(AccountWebApp).where(*scope).with_for_update())
                if state is None:
                    raise
                return state
        state = session.scalar(select(AccountWebApp).where(*scope).with_for_update())
        if state is None:
            raise ConsumerAppNotFoundError()
        return state

    def favorite(self, identity: ConsumerIdentity, app_id: str, *, enabled: bool) -> None:
        with self._session_factory.begin() as session:
            if not self._active_consumer_account(session, identity):
                raise ConsumerAppNotFoundError()
            if not enabled:
                session.execute(
                    sa.update(AccountWebApp)
                    .where(
                        AccountWebApp.account_id == identity.account_id,
                        AccountWebApp.app_id == app_id,
                        AccountWebApp.tenant_id == select(App.tenant_id).where(App.id == app_id).scalar_subquery(),
                    )
                    .values(favorited_at=None)
                )
                return
            row = session.execute(
                self._consumer_query(identity, require_relation=False).where(App.id == app_id)
            ).first()
            if row is None:
                raise ConsumerAppNotFoundError()
            app = row[0]
            state = self._locked_webapp_state(session, identity, tenant_id=app.tenant_id, app_id=app.id)
            if state.favorited_at is None:
                state.favorited_at = naive_utc_now()
            state.removed_at = None

    def record_consumer_usage(
        self, identity: ConsumerIdentity, *, tenant_id: str, app_id: str, end_user_id: str, used_at: datetime
    ) -> None:
        """Persist accepted supported WebApp use for the complete Browser owner chain.

        Invalid owners and modes are no-ops. A bounded transaction preserves the
        latest App use and explicit removal ordering.
        """
        with self._session_factory.begin() as session:
            if not self._active_consumer_account(session, identity):
                return
            exists = session.scalar(
                select(EndUser.id)
                .join(App, sa.and_(App.id == EndUser.app_id, App.tenant_id == EndUser.tenant_id))
                .where(
                    EndUser.id == end_user_id,
                    EndUser.account_id == identity.account_id,
                    EndUser.tenant_id == tenant_id,
                    EndUser.app_id == app_id,
                    EndUser.type == EndUserType.BROWSER,
                    App.mode.in_(CONSUMER_APP_MODES),
                )
            )
            if exists is None:
                return
            state = self._locked_webapp_state(session, identity, tenant_id=tenant_id, app_id=app_id)
            if state.last_used_at is None or state.last_used_at < used_at:
                state.last_used_at = used_at
            # A request accepted before removal must not resurrect a hidden entry.
            if state.removed_at is not None and used_at > state.removed_at:
                state.removed_at = None

    def remove(self, identity: ConsumerIdentity, app_id: str) -> None:
        """Hide an active Account's personal entry without deleting execution data.

        An owned supported Browser identity can seed a removal before first use.
        Unknown Apps are no-ops; inactive Accounts raise ConsumerAppNotFoundError.
        """
        removed_at = naive_utc_now()
        with self._session_factory.begin() as session:
            if not self._active_consumer_account(session, identity):
                raise ConsumerAppNotFoundError()
            tenant_id = session.scalar(
                select(AccountWebApp.tenant_id)
                .join(App, sa.and_(App.id == AccountWebApp.app_id, App.tenant_id == AccountWebApp.tenant_id))
                .where(AccountWebApp.account_id == identity.account_id, AccountWebApp.app_id == app_id)
            )
            if tenant_id is None:
                tenant_id = session.scalar(
                    select(EndUser.tenant_id)
                    .join(App, sa.and_(App.id == EndUser.app_id, App.tenant_id == EndUser.tenant_id))
                    .where(
                        EndUser.account_id == identity.account_id,
                        EndUser.app_id == app_id,
                        EndUser.type == EndUserType.BROWSER,
                        App.mode.in_(CONSUMER_APP_MODES),
                    )
                )
            if tenant_id is None:
                return
            # Preserve removal even when the first accepted usage write is still in flight.
            state = self._locked_webapp_state(session, identity, tenant_id=tenant_id, app_id=app_id)
            state.removed_at = removed_at
            state.favorited_at = None

    def get_agent_binding(self, workspace_id: str, app_id: str) -> AppAgentBinding | None:
        with self._session_factory() as session:
            app = session.scalar(select(App).where(App.id == app_id, App.tenant_id == workspace_id))
            if app is None:
                return None
            binding = app.agent_app_binding_with_session(session=session, include_archived=True)
            return AppAgentBinding(binding.id, binding.scope == AgentScope.WORKFLOW_ONLY) if binding else None

    def get_agent_creator_id(self, workspace_id: str, agent_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(
                select(Agent.created_by).where(
                    Agent.id == agent_id,
                    Agent.tenant_id == workspace_id,
                    Agent.status == AgentStatus.ACTIVE,
                )
            )

    def get_maintainer_id(self, workspace_id: str, resource_id: str, *, normal_only: bool = False) -> str | None:
        statement = select(App.maintainer).where(App.id == resource_id, App.tenant_id == workspace_id)
        if normal_only:
            statement = statement.where(App.status == AppStatus.NORMAL)
        with self._session_factory() as session:
            return session.scalar(statement)

    @override
    def describe(self, context: AppRequestContext, *, include_config: bool) -> AppDescription:
        with self._session_factory() as session:
            app = self.get_visible_app_by_id(context.app_id, session, tenant_id=context.tenant_id)
            if app is None:
                raise AppDiscoveryNotFoundError("app not found")
            config = load_app_parameter_config(app, session=session) if include_config else None
            return AppDescription(app_summary(app), bool(app.enable_api), config)

    def list_workspace_app_ids(self, tenant_id: str) -> list[str]:
        """List every App row in the workspace, ignoring console visibility and status."""
        with self._session_factory() as session:
            return list(session.scalars(select(App.id).where(App.tenant_id == tenant_id)).all())

    @override
    def find_visible_app(self, app_id: str, tenant_id: str) -> AppSummary | None:
        with self._session_factory() as session:
            app = self.get_visible_app_by_id(app_id, session, tenant_id=tenant_id)
            return app_summary(app) if app is not None else None

    @override
    def find_visible_apps(self, app_ids: Sequence[str]) -> list[AppSummary]:
        with self._session_factory() as session:
            return [app_summary(app) for app in self.find_visible_apps_by_ids(app_ids, session)]

    @override
    def query_apps(self, user_id: str, tenant_id: str, params: AppListParams) -> PaginatedResult[AppSummary] | None:
        with self._session_factory() as session:
            page = self.get_paginate_apps(user_id, tenant_id, params, session)
            if page is None:
                return None
            return PaginatedResult(
                items=[app_summary(app) for app in page.items],
                total=page.total,
                page=page.page,
                per_page=page.per_page,
            )

    @override
    def related_apps(self, tenant_id: str, app_ids: Sequence[str]) -> list[AppRecord]:
        if not app_ids:
            return []
        with self._session_factory() as session:
            apps = session.scalars(select(App).where(App.tenant_id == tenant_id, App.id.in_(app_ids))).all()
            records = {app.id: app_record(app, session=session) for app in apps}
            return [records[app_id] for app_id in app_ids if app_id in records]

    @override
    def list_apps(self, context: RequestContext, params: AppListParams | StarredAppListParams) -> AppPage:
        with self._session_factory() as session:
            if isinstance(params, StarredAppListParams):
                page = self.get_paginate_starred_apps(
                    context.account_id,
                    context.active_workspace_id,
                    params,
                    session,
                )
            else:
                page = self.get_paginate_apps(
                    context.account_id,
                    context.active_workspace_id,
                    params,
                    session,
                )
            if page is None:
                return AppPage(page=params.page, limit=params.limit, total=0, has_more=False, data=[])
            if isinstance(params, AppListParams) and params.for_selection:
                return AppPage(
                    page=page.page,
                    limit=page.per_page,
                    total=page.total,
                    has_more=page.has_next,
                    data=[
                        AppRecord(
                            id=app.id,
                            name=app.name,
                            mode_compatible_with_agent=app.mode,
                            maintainer=app.maintainer,
                            enable_api=app.enable_api,
                        )
                        for app in page.items
                    ],
                )
            trigger_app_ids = self._draft_trigger_app_ids(session, context.active_workspace_id, page.items)
            return AppPage(
                page=page.page,
                limit=page.per_page,
                total=page.total,
                has_more=page.has_next,
                data=[
                    replace(
                        app_record(app, session=session),
                        has_draft_trigger=app.id in trigger_app_ids,
                    )
                    for app in page.items
                ],
            )

    @override
    def recent(self, context: RequestContext, params: AppListParams) -> list[RecentAppListItem]:
        with self._session_factory() as session:
            return self.get_recent_apps(context.account_id, context.active_workspace_id, params, session)

    @override
    def get(self, context: RequestContext, app_id: str) -> AppRecord:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            return app_record(app, session=session, projection="detail-with-site")

    @override
    def update(self, context: RequestContext, app_id: str, params: UpdateAppParams) -> AppRecord:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            changes: AppUpdateArguments = {
                "name": params.name,
                "description": params.description,
                "icon_type": params.icon_type,
                "icon": params.icon,
                "icon_background": params.icon_background,
                "use_icon_as_answer_icon": params.use_icon_as_answer_icon,
                "max_active_requests": params.max_active_requests,
                "role": params.role,
            }
            app = self.update_app(app, changes, account_id=context.account_id, session=session)
            return app_record(app, session=session, projection="detail-with-site")

    @override
    def update_fields(self, context: RequestContext, app_id: str, changes: AppFieldChanges) -> AppRecord:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            app = self.update_app_fields(app, changes, account_id=context.account_id, session=session)
            return app_record(app, session=session, projection="detail-with-site")

    @override
    def rename(self, context: RequestContext, app_id: str, name: str) -> AppRecord:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            app = self.update_app_name(app, name, account_id=context.account_id, session=session)
            return app_record(app, session=session, projection="detail")

    @override
    def update_icon(
        self, context: RequestContext, app_id: str, *, icon: str, icon_background: str, icon_type: str | None
    ) -> AppRecord:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            app = self.update_app_icon(
                app,
                icon,
                icon_background,
                icon_type,
                account_id=context.account_id,
                session=session,
            )
            return app_record(app, session=session, projection="detail")

    @override
    def set_site_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppChange:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            changed = app.enable_site != enabled
            app = self.update_app_site_status(app, enabled, account_id=context.account_id, session=session)
            return AppChange(app_record(app, session=session, projection="detail"), changed)

    @override
    def set_api_enabled(self, context: RequestContext, app_id: str, enabled: bool) -> AppChange:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            changed = app.enable_api != enabled
            app = self.update_app_api_status(app, enabled, account_id=context.account_id, session=session)
            return AppChange(app_record(app, session=session, projection="detail"), changed)

    @override
    def access_ready(self, context: RequestContext, app_id: str) -> bool:
        with self._session_factory() as session:
            return self.is_agent_app_access_ready(require_console_app(session, context, app_id), session=session)

    @override
    def agent_role(self, context: RequestContext, app_id: str) -> str | None:
        with self._session_factory() as session:
            agent = self._get_backing_agent(require_console_app(session, context, app_id), session=session)
            return agent.role if agent is not None else None

    @override
    def set_starred(self, context: RequestContext, app_id: str, starred: bool) -> None:
        with self._session_factory.begin() as session:
            app = require_console_app(session, context, app_id)
            if starred:
                self.star_app(app=app, account_id=context.account_id, session=session)
            else:
                self.unstar_app(app=app, account_id=context.account_id, session=session)

    @override
    def get_reference(self, context: RequestContext, app_id: str) -> AppReference:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            return AppReference(
                id=app.id, name=app.name, mode=app.mode, bound_agent_id=app.bound_agent_id_with_session(session=session)
            )

    @override
    def get_trace(self, context: RequestContext, app_id: str) -> AppTraceSettings:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            return _app_trace_settings_adapter.validate_json(app.tracing) if app.tracing else AppTraceSettings()

    @staticmethod
    def _draft_trigger_app_ids(session: Session, workspace_id: str, apps: list[App]) -> set[str]:
        workflow_app_ids = [app.id for app in apps if app.mode in {"workflow", "advanced-chat"}]
        result: set[str] = set()
        if not workflow_app_ids:
            return result
        workflows = session.scalars(
            select(Workflow).where(
                Workflow.version == Workflow.VERSION_DRAFT,
                Workflow.app_id.in_(workflow_app_ids),
                Workflow.tenant_id == workspace_id,
            )
        )
        for workflow in workflows:
            _node_id = None
            try:
                for _node_id, node_data in workflow.walk_nodes():
                    if node_data.get("type") in TRIGGER_NODE_TYPES:
                        result.add(workflow.app_id)
                        break
            except Exception:
                logger.exception("error while walking nodes, workflow_id=%s, node_id=%s", workflow.id, _node_id)
        return result

    @staticmethod
    def _agent_app_exists_filter(tenant_id: str, *, is_published: bool | None = None) -> sa.Exists:
        agent_filters = [
            Agent.tenant_id == tenant_id,
            Agent.app_id == App.id,
            Agent.scope == AgentScope.ROSTER,
            Agent.source.in_(APP_BACKED_AGENT_SOURCES),
            Agent.status == AgentStatus.ACTIVE,
        ]
        if is_published is not None:
            has_published_config = sa.and_(
                Agent.active_config_snapshot_id.is_not(None),
                Agent.active_config_is_published.is_(True),
            )
            agent_filters.append(has_published_config if is_published else sa.not_(has_published_config))

        return sa.exists().where(*agent_filters).correlate(App)

    @staticmethod
    def _build_app_list_filters(
        user_id: str, tenant_id: str, params: AppListBaseParams, session: Session
    ) -> list[sa.ColumnElement[bool]]:
        """Build tenant-owned filters, matching all tags in the resource's own pool.

        Preconditions: params is transport-validated and session is caller-owned.
        Postconditions: an explicit mode matches only that mode. Agent tags
        match roster IDs while App tags match App IDs.
        An unknown, foreign or wrong-type selected tag yields an empty result.
        Both Studio lists match a publication filter only for workflow and
        advanced-chat apps, using the snapshot returned on the app record.
        """
        filters = [App.tenant_id == tenant_id, App.is_universal.is_(False)]

        if params.mode == "all":
            filters.append(App.mode != AppMode.AGENT)
        else:
            filters.append(App.mode == AppMode(params.mode))
            if params.mode == "agent":
                publication_filter = params.agent_is_published if isinstance(params, AppListParams) else None
                filters.append(
                    ConsoleAppRepository._agent_app_exists_filter(tenant_id, is_published=publication_filter)
                )

        if isinstance(params, AppListParams):
            if params.resource_ids is not None:
                filters.append(App.id.in_(params.resource_ids))
            if params.for_selection:
                filters.append(App.mode.in_(SUPPORTED_APP_TYPES))
            if params.status:
                filters.append(App.status == params.status)
            # OpenAPI surface visibility gate. Pushed into the query so
            # `pagination.total` reflects only apps the openapi caller can
            # actually reach; post-filtering by enable_api after the page
            # arrives would make `total` page-dependent.
            if params.openapi_visible:
                filters.append(App.enable_api.is_(True))

        if params.published is not None:
            has_snapshot = sa.exists().where(Workflow.id == App.workflow_id)
            filters.extend(
                (
                    App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
                    has_snapshot if params.published else ~has_snapshot,
                )
            )

        if params.is_created_by_me:
            filters.append(App.created_by == user_id)
        elif params.accessible_app_ids is not None:
            filters.append(sa.or_(App.maintainer == user_id, App.id.in_(params.accessible_app_ids)))
        if params.resource_app_ids is not None:
            filters.append(App.id.in_(params.resource_app_ids))
        if params.creator_ids:
            filters.append(App.created_by.in_(params.creator_ids))
        if params.name:
            from libs.helper import escape_like_pattern

            selection = isinstance(params, AppListParams) and params.for_selection
            name = params.name if selection else params.name[:30]
            escaped_name = escape_like_pattern(name)
            name_filter = App.name.ilike(f"%{escaped_name}%", escape="\\")
            filters.append(
                sa.or_(name_filter, sa.cast(App.id, sa.String).ilike(f"%{escaped_name}%", escape="\\"))
                if selection
                else name_filter
            )
        if params.tag_ids and len(params.tag_ids) > 0:
            target_ids = TagRepository.get_target_ids_by_tag_ids(
                "agent" if params.mode == "agent" else "app", tenant_id, params.tag_ids, session, match_all=True
            )
            if target_ids and len(target_ids) > 0:
                if params.mode == "agent":
                    # Agent tags bind canonical roster IDs, independently of Studio App tags.
                    filters.append(
                        App.id.in_(
                            select(Agent.app_id).where(
                                Agent.tenant_id == tenant_id,
                                Agent.scope == AgentScope.ROSTER,
                                Agent.status == AgentStatus.ACTIVE,
                                Agent.id.in_(target_ids),
                            )
                        )
                    )
                else:
                    filters.append(App.id.in_(target_ids))
            else:
                return []

        return filters

    @staticmethod
    def _build_app_list_order_by(sort_by: AppListSortBy) -> sa.ColumnElement[Any]:
        return {
            "last_modified": App.updated_at.desc(),
            "recently_created": App.created_at.desc(),
            "earliest_created": App.created_at.asc(),
        }[sort_by]

    @staticmethod
    def get_starred_app_ids(
        session: Session,
        *,
        tenant_id: str,
        account_id: str,
        app_ids: Sequence[str],
    ) -> set[str]:
        """Return app IDs starred by this account within the tenant."""
        if not app_ids:
            return set()

        starred_app_ids = session.scalars(
            select(AppStar.app_id).where(
                AppStar.tenant_id == tenant_id,
                AppStar.account_id == account_id,
                AppStar.app_id.in_(list(app_ids)),
            )
        ).all()
        return set(starred_app_ids)

    @staticmethod
    def get_console_app_by_id(app_id: str, workspace_id: str, session: Session) -> App | None:
        return find_console_app(session, workspace_id=workspace_id, app_id=app_id)

    @staticmethod
    def get_visible_app_by_id(
        app_id: str,
        session: Session,
        *,
        tenant_id: str,
    ) -> App | None:
        """Find a visible normal app within the admitted tenant."""
        statement = apply_openapi_gate(
            select(App).where(App.id == app_id, App.tenant_id == tenant_id, App.status == AppStatus.NORMAL)
        )
        return session.scalar(statement)

    @staticmethod
    def find_visible_apps_by_ids(
        app_ids: Sequence[str],
        session: Session,
    ) -> list[App]:
        if not app_ids:
            return []
        return list(session.execute(apply_openapi_gate(select(App).where(App.id.in_(list(app_ids))))).scalars().all())

    @classmethod
    def get_paginate_apps(
        cls,
        user_id: str,
        tenant_id: str,
        params: AppListParams,
        session: Session,
    ) -> PaginatedResult | None:
        """
        Get app list with pagination, filters, and explicit sort order.
        :param user_id: user id
        :param tenant_id: tenant id
        :param params: query parameters
        :return:
        """
        filters = cls._build_app_list_filters(user_id, tenant_id, params, session)
        if not filters:
            return None

        order_by = (
            App.name.collate(
                {"sqlite": "BINARY", "postgresql": "C", "mysql": "utf8mb4_bin"}[session.get_bind().dialect.name]
            )
            if params.for_selection
            else cls._build_app_list_order_by(params.sort_by)
        )

        app_models = paginate_query(
            sa.select(App).where(*filters).order_by(order_by, App.id),
            page=params.page,
            per_page=params.limit,
            session=session,
        )

        if params.for_selection:
            return app_models

        app_ids = [str(app.id) for app in app_models.items]
        starred_app_ids = cls.get_starred_app_ids(
            session=session,
            tenant_id=tenant_id,
            account_id=user_id,
            app_ids=app_ids,
        )
        for app in app_models.items:
            app.is_starred = str(app.id) in starred_app_ids

        return app_models

    @classmethod
    def get_agent_publication_counts(
        cls,
        user_id: str,
        tenant_id: str,
        params: AppListParams,
        session: Session,
    ) -> AgentAppPublicationCounts:
        """Count visible Agent Apps by publication state before the publication filter."""
        unfiltered_params = params.model_copy(update={"agent_is_published": None})
        filters = cls._build_app_list_filters(user_id, tenant_id, unfiltered_params, session)
        if not filters:
            return AgentAppPublicationCounts(published=0, drafts=0)

        published_filter = cls._agent_app_exists_filter(tenant_id, is_published=True)
        draft_filter = cls._agent_app_exists_filter(tenant_id, is_published=False)
        published_count, draft_count = session.execute(
            sa.select(
                sa.func.coalesce(sa.func.sum(sa.case((published_filter, 1), else_=0)), 0),
                sa.func.coalesce(sa.func.sum(sa.case((draft_filter, 1), else_=0)), 0),
            )
            .select_from(App)
            .where(*filters)
        ).one()

        return AgentAppPublicationCounts(published=int(published_count), drafts=int(draft_count))

    @classmethod
    def get_recent_apps(
        cls,
        user_id: str,
        tenant_id: str,
        params: AppListParams,
        session: Session,
    ) -> list[RecentAppListItem]:
        """Return recently modified apps as one lightweight, non-paginated projection."""
        filters = cls._build_app_list_filters(user_id, tenant_id, params, session)
        if not filters:
            return []

        stmt = (
            sa.select(
                App.id,
                App.name,
                App.icon_type,
                App.icon,
                App.icon_background,
                App.mode,
                Account.name.label("author_name"),
                App.updated_at,
                App.maintainer,
            )
            .outerjoin(Account, Account.id == App.created_by)
            .where(*filters, App.mode.in_(RECENT_APP_MODES))
            .order_by(App.updated_at.desc())
            .limit(params.limit)
        )
        rows = session.execute(stmt).all()

        return [
            RecentAppListItem(
                id=str(app_id),
                name=name,
                icon_type=icon_type,
                icon=icon,
                icon_background=icon_background,
                mode=cast(RecentAppMode, mode),
                author_name=author_name,
                updated_at=updated_at,
                maintainer=maintainer,
            )
            for (
                app_id,
                name,
                icon_type,
                icon,
                icon_background,
                mode,
                author_name,
                updated_at,
                maintainer,
            ) in rows
        ]

    @classmethod
    def get_paginate_starred_apps(
        cls,
        user_id: str,
        tenant_id: str,
        params: StarredAppListParams,
        session: Session,
    ) -> PaginatedResult | None:
        """
        Get apps starred by the current account with pagination, filters, and explicit sort order.
        """
        filters = cls._build_app_list_filters(user_id, tenant_id, params, session)
        if not filters:
            return None

        order_by = cls._build_app_list_order_by(params.sort_by)
        app_models = paginate_query(
            sa.select(App)
            .join(
                AppStar,
                sa.and_(
                    AppStar.tenant_id == App.tenant_id,
                    AppStar.app_id == App.id,
                    AppStar.account_id == user_id,
                ),
            )
            .where(AppStar.tenant_id == tenant_id, *filters)
            .order_by(order_by),
            page=params.page,
            per_page=params.limit,
            session=session,
        )

        for app in app_models.items:
            app.is_starred = True

        return app_models

    @staticmethod
    def star_app(*, app: App, account_id: str, session: Session) -> None:
        """Create the account's app star if it does not already exist."""
        existing_star = session.scalar(
            select(AppStar)
            .where(
                AppStar.tenant_id == app.tenant_id,
                AppStar.app_id == app.id,
                AppStar.account_id == account_id,
            )
            .limit(1)
        )
        if existing_star:
            return

        session.add(AppStar(tenant_id=app.tenant_id, app_id=app.id, account_id=account_id))

    @staticmethod
    def unstar_app(*, app: App, account_id: str, session: Session) -> None:
        """Remove the account's app star if present."""
        existing_star = session.scalar(
            select(AppStar)
            .where(
                AppStar.tenant_id == app.tenant_id,
                AppStar.app_id == app.id,
                AppStar.account_id == account_id,
            )
            .limit(1)
        )
        if not existing_star:
            return

        session.delete(existing_star)

    def conversion_source(self, context: RequestContext, app_id: str) -> WorkflowConversionSource:
        with self._session_factory() as session:
            app = require_console_app(session, context, app_id)
            config = (
                session.scalar(
                    select(AppModelConfig).where(
                        AppModelConfig.id == app.app_model_config_id, AppModelConfig.app_id == app.id
                    )
                )
                if app.app_model_config_id
                else None
            )
            return WorkflowConversionSource(
                id=app.id,
                tenant_id=app.tenant_id,
                mode=AppMode(app.mode),
                name=app.name,
                icon_type=app.icon_type,
                icon=app.icon,
                icon_background=app.icon_background,
                enable_site=app.enable_site,
                enable_api=app.enable_api,
                api_rpm=app.api_rpm,
                api_rph=app.api_rph,
                is_public=app.is_public,
                model_config_id=config.id if config else None,
                # Annotation replies are not carried into the converted workflow.
                model_config=config.to_dict(annotation_reply={"enabled": False}) if config else None,
            )

    def conversion_extensions(self, context: RequestContext, ids: set[str]) -> list[ConversionExtension]:
        if not ids:
            return []
        with self._session_factory() as session:
            records = [
                ConversionExtension(row.id, row.name, row.api_endpoint, row.api_key)
                for row in session.scalars(
                    select(APIBasedExtension).where(
                        APIBasedExtension.tenant_id == context.active_workspace_id, APIBasedExtension.id.in_(ids)
                    )
                )
            ]
        if missing := ids - {record.id for record in records}:
            raise WorkflowConversionError(f"API Based Extension not found, id: {min(missing)}")
        return records

    def create_converted(
        self,
        context: RequestContext,
        source_id: str,
        params: CreateAppParams,
        settings: AppCreationSettings,
        workflow: ConvertedWorkflow,
    ) -> AppEvent:
        from repositories.workflow.definition_repository import WorkflowDefinitionStore

        with self._session_factory.begin() as session:
            require_console_app(session, context, source_id)
            account = console_app_actor(session, context)
            app = self.insert_app_record(context.active_workspace_id, params, account, settings, session=session)
            WorkflowDefinitionStore.sync_draft_workflow(
                app_model=app,
                graph=workflow.graph,
                features=workflow.features,
                account_id=context.account_id,
                prepared=PreparedDraftSync(source=None, environment=None),
                conversation_variables=[],
                session=session,
            )
            return AppEvent(app.id, app.tenant_id, app.mode)

    @staticmethod
    def insert_app_record(
        tenant_id: str, params: CreateAppParams, account: Account, settings: AppCreationSettings, *, session: Session
    ) -> App:
        """Persist the App aggregate and required records before any external creation hooks."""
        app_mode = AppMode.value_of(params.mode)
        app = App(**settings.app)
        app.name = params.name
        app.description = params.description or ""
        app.mode = app_mode
        app.icon_type = IconType(params.icon_type) if params.icon_type else IconType.EMOJI
        app.icon = params.icon
        app.icon_background = params.icon_background
        app.tenant_id = tenant_id
        app.api_rph = params.api_rph
        app.api_rpm = params.api_rpm
        app.max_active_requests = params.max_active_requests
        app.created_by = account.id
        app.maintainer = account.id
        app.updated_by = account.id

        session.add(app)
        session.flush()
        if app.icon_type == IconType.IMAGE and app.icon:
            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=tenant_id,
                upload_file_ids=(app.icon,),
            )

        if settings.model_config:
            app_model_config = AppModelConfig(
                **settings.model_config, app_id=app.id, created_by=account.id, updated_by=account.id
            )
            session.add(app_model_config)
            session.flush()

            app.app_model_config_id = app_model_config.id
        elif app_mode == AppMode.AGENT:
            # An Agent App keeps its model / prompt / tools in the bound Agent
            # Soul, so the app_model_config row carries no model — only the
            # app-level presentation features the PRD requires (conversation
            # opener, follow-up suggestions, citations, moderation, annotation).
            # They default to disabled/empty here and are read by both the
            # webapp /parameters endpoint and the chat pipeline. agent_mode is
            # left unset so App.is_agent stays False (this is the new Agent App
            # type, not a legacy function-call/react agent).
            agent_app_model_config = AppModelConfig(app_id=app.id, created_by=account.id, updated_by=account.id)
            session.add(agent_app_model_config)
            session.flush()

            app.app_model_config_id = agent_app_model_config.id

        create_site_record(app=app, interface_language=account.interface_language, session=session)
        create_installed_app_record(app=app, session=session)
        return app

    @staticmethod
    def _get_backing_agent(app: App, *, session: Session) -> Agent | None:
        if app.mode != AppMode.AGENT:
            return None
        return session.scalar(
            select(Agent).where(
                Agent.tenant_id == app.tenant_id,
                Agent.app_id == app.id,
                Agent.scope == AgentScope.ROSTER,
                Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                Agent.status == AgentStatus.ACTIVE,
            )
        )

    @staticmethod
    def _to_agent_icon_type(icon_type: IconType | str | None) -> AgentIconType | None:
        if icon_type is None:
            return None
        value = icon_type.value if isinstance(icon_type, IconType) else icon_type
        return AgentIconType(value)

    @classmethod
    def _sync_backing_agent_identity(
        cls,
        app: App,
        *,
        name: str | None = None,
        description: str | None = None,
        role: str | None = None,
        icon_type: IconType | str | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
        account_id: str | None = None,
        updated_at: datetime | None = None,
        session: Session,
    ) -> None:
        """Keep the Roster identity aligned with its Agent App shell.

        Agent Soul remains versioned through Composer. This helper only mirrors
        user-facing identity fields, including the roster role/persona label,
        so Roster and Agent Console do not drift.

        Role omission is intentional: ``role=None`` preserves the backing
        Agent's current role, while ``role=""`` explicitly clears it.
        """
        agent = cls._get_backing_agent(app, session=session)
        if agent is None:
            return

        if name is not None:
            agent.name = name
        if description is not None:
            agent.description = description
        if role is not None:
            agent.role = role
        if icon_type is not None:
            agent.icon_type = cls._to_agent_icon_type(icon_type)
        if icon is not None:
            agent.icon = icon
        if icon_background is not None:
            agent.icon_background = icon_background
        agent.updated_by = account_id
        if updated_at is not None:
            agent.updated_at = updated_at

    @staticmethod
    def _commit_app_identity_update(app: App, *, session: Session) -> None:
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            if app.mode == AppMode.AGENT:
                raise AgentNameConflictError() from exc
            raise

    @classmethod
    def update_app(cls, app: App, args: AppUpdateArguments, *, account_id: str, session: Session) -> App:
        """
        Update app
        :param app: App instance
        :param args: request args
        :return: App instance
        """
        app = cls._lock_app_for_update(app, session=session)
        previous_icon_id = app.icon if app.icon_type == IconType.IMAGE else None
        app.name = args["name"]
        app.description = args["description"]
        icon_type = args.get("icon_type")
        resolved_icon_type = app.icon_type if icon_type is None else IconType(icon_type)

        app.icon_type = resolved_icon_type
        app.icon = args["icon"]
        cls._lock_new_image_icon(app, previous_icon_id=previous_icon_id, session=session)
        app.icon_background = args["icon_background"]
        app.use_icon_as_answer_icon = args.get("use_icon_as_answer_icon", False)
        app.max_active_requests = args.get("max_active_requests")
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        cls._sync_backing_agent_identity(
            app,
            name=app.name,
            description=app.description,
            # Omitted role must stay omitted here: None means "preserve current
            # backing-agent role", while an empty string is an explicit clear.
            role=args.get("role"),
            icon_type=app.icon_type,
            icon=app.icon,
            icon_background=app.icon_background,
            account_id=account_id,
            updated_at=app.updated_at,
            session=session,
        )
        cls._commit_app_identity_update(app, session=session)

        return app

    @classmethod
    def update_app_fields(cls, app: App, changes: AppFieldChanges, *, account_id: str, session: Session) -> App:
        """Write only the fields in `changes`; the others keep their stored values."""
        app = cls._lock_app_for_update(app, session=session)
        previous_icon_id = app.icon if app.icon_type == IconType.IMAGE else None
        app.name = changes.get("name", app.name)
        app.description = changes.get("description", app.description)
        app.icon_type = changes.get("icon_type", app.icon_type)
        app.icon = changes.get("icon", app.icon)
        cls._lock_new_image_icon(app, previous_icon_id=previous_icon_id, session=session)
        app.icon_background = changes.get("icon_background", app.icon_background)
        app.use_icon_as_answer_icon = changes.get("use_icon_as_answer_icon", app.use_icon_as_answer_icon)
        app.max_active_requests = changes.get("max_active_requests", app.max_active_requests)
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        cls._sync_backing_agent_identity(
            app,
            name=changes.get("name"),
            description=changes.get("description"),
            role=changes.get("role"),
            icon_type=changes.get("icon_type"),
            icon=changes.get("icon"),
            icon_background=changes.get("icon_background"),
            account_id=account_id,
            updated_at=app.updated_at,
            session=session,
        )
        cls._commit_app_identity_update(app, session=session)
        return app

    @classmethod
    def update_app_name(cls, app: App, name: str, *, account_id: str, session: Session) -> App:
        """
        Update app name
        :param app: App instance
        :param name: new name
        :return: App instance
        """
        app.name = name
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        cls._sync_backing_agent_identity(
            app,
            name=app.name,
            account_id=account_id,
            updated_at=app.updated_at,
            session=session,
        )
        cls._commit_app_identity_update(app, session=session)

        return app

    @classmethod
    def update_app_icon(
        cls,
        app: App,
        icon: str,
        icon_background: str,
        icon_type: IconType | str | None = None,
        *,
        account_id: str,
        session: Session,
    ) -> App:
        """
        Update app icon
        :param app: App instance
        :param icon: new icon
        :param icon_background: new icon_background
        :param icon_type: new icon type
        :return: App instance
        """
        app = cls._lock_app_for_update(app, session=session)
        previous_icon_id = app.icon if app.icon_type == IconType.IMAGE else None
        app.icon = icon
        app.icon_background = icon_background
        if icon_type is not None:
            app.icon_type = icon_type if isinstance(icon_type, IconType) else IconType(icon_type)
        cls._lock_new_image_icon(app, previous_icon_id=previous_icon_id, session=session)
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        cls._sync_backing_agent_identity(
            app,
            icon_type=app.icon_type,
            icon=app.icon,
            icon_background=app.icon_background,
            account_id=account_id,
            updated_at=app.updated_at,
            session=session,
        )
        session.commit()

        return app

    @staticmethod
    def _lock_app_for_update(app: App, *, session: Session) -> App:
        locked = session.scalar(
            select(App)
            .where(App.id == app.id, App.tenant_id == app.tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None:
            raise ConsoleAppNotFoundError("App not found")
        return locked

    @staticmethod
    def _lock_new_image_icon(app: App, *, previous_icon_id: str | None, session: Session) -> None:
        current_icon_id = app.icon if app.icon_type == IconType.IMAGE else None
        if not current_icon_id or current_icon_id == previous_icon_id:
            return
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=app.tenant_id,
            upload_file_ids=(current_icon_id,),
        )

    @staticmethod
    def is_agent_app_access_ready(app: App, *, session: Session) -> bool:
        """Return whether an Agent App has a publish-visible active snapshot."""

        if app.mode != AppMode.AGENT:
            return True
        agent = session.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == app.tenant_id,
                Agent.app_id == app.id,
                Agent.scope == AgentScope.ROSTER,
                Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                Agent.status == AgentStatus.ACTIVE,
            )
            .limit(1)
        )
        return bool(agent and agent_has_workflow_callable_active_snapshot(session=session, agent=agent))

    @classmethod
    def ensure_agent_app_access_ready(cls, app: App, *, session: Session) -> None:
        if not cls.is_agent_app_access_ready(app, session=session):
            raise AgentAccessNotReadyError()

    @classmethod
    def update_app_site_status(cls, app: App, enable_site: bool, *, account_id: str, session: Session) -> App:
        """
        Update app site status
        :param app: App instance
        :param enable_site: enable site status
        :return: App instance
        """
        if enable_site:
            cls.ensure_agent_app_access_ready(app, session=session)
        if enable_site == app.enable_site:
            return app
        app.enable_site = enable_site
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        session.commit()

        return app

    @classmethod
    def update_app_api_status(cls, app: App, enable_api: bool, *, account_id: str, session: Session) -> App:
        """
        Update app api status
        :param app: App instance
        :param enable_api: enable api status
        :return: App instance
        """
        if enable_api:
            cls.ensure_agent_app_access_ready(app, session=session)
        if enable_api == app.enable_api:
            return app

        app.enable_api = enable_api
        app.updated_by = account_id
        app.updated_at = naive_utc_now()
        session.commit()

        return app

    @classmethod
    def delete_app_record(
        cls,
        app: App,
        *,
        account_id: str | None,
        session: Session,
        stage_evaluation_cleanup: StageTargetEvaluationCleanup,
    ) -> AppDeletion:
        """Stage App deletion, evaluation cleanup and resource retirement together.

        Preconditions: app belongs to the admitted tenant's write transaction
        and the caller supplies its evaluation cleanup adapter. Postconditions:
        archived Agents retain no Agent tag bindings, target evaluation records
        are staged for cleanup and resources are retired in this transaction.
        Independent Studio tags and other Agents' bindings remain unchanged.
        Never commits or performs external effects before the caller commits.
        """
        app_event = AppEvent(app.id, app.tenant_id, str(app.mode))
        backing_agent = cls._get_backing_agent(app, session=session)
        if backing_agent is not None:
            # Binding writes lock this same row before validating the active
            # target, so archival cannot miss a concurrently inserted binding.
            backing_agent = session.scalar(
                select(Agent)
                .where(Agent.tenant_id == app.tenant_id, Agent.id == backing_agent.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        if backing_agent is not None:
            stage_evaluation_cleanup(
                session=session,
                tenant_id=app.tenant_id,
                target_type=EvaluationTargetType.AGENTS.value,
                target_id=backing_agent.id,
            )
        workflow_agent_ids = set(
            session.scalars(
                select(Agent.id).where(
                    Agent.tenant_id == app.tenant_id,
                    Agent.app_id == app.id,
                    Agent.scope == AgentScope.WORKFLOW_ONLY,
                    Agent.status == AgentStatus.ACTIVE,
                )
            ).all()
        )
        if app.mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT):
            workflow_agent_ids.update(
                agent_id
                for agent_id in session.scalars(
                    select(WorkflowAgentNodeBinding.agent_id).where(
                        WorkflowAgentNodeBinding.tenant_id == app.tenant_id,
                        WorkflowAgentNodeBinding.app_id == app.id,
                        WorkflowAgentNodeBinding.binding_type == WorkflowAgentBindingType.INLINE_AGENT,
                        WorkflowAgentNodeBinding.agent_id.is_not(None),
                    )
                ).all()
                if agent_id
            )
            session.execute(
                delete(WorkflowAgentNodeBinding).where(
                    WorkflowAgentNodeBinding.tenant_id == app.tenant_id,
                    WorkflowAgentNodeBinding.app_id == app.id,
                )
            )
        agent_ids_to_unbind = set(workflow_agent_ids)
        if backing_agent is not None:
            agent_ids_to_unbind.add(backing_agent.id)
        if agent_ids_to_unbind:
            session.execute(
                delete(AgentSkillBinding).where(
                    AgentSkillBinding.tenant_id == app.tenant_id,
                    AgentSkillBinding.agent_id.in_(agent_ids_to_unbind),
                )
            )
        if backing_agent is not None:
            session.execute(
                delete(TagBinding).where(
                    TagBinding.tenant_id == app.tenant_id,
                    TagBinding.target_id == backing_agent.id,
                    TagBinding.tag_id.in_(
                        select(Tag.id).where(Tag.tenant_id == app.tenant_id, Tag.type == TagType.AGENT)
                    ),
                )
            )
            now = naive_utc_now()
            backing_agent.status = AgentStatus.ARCHIVED
            backing_agent.archived_by = account_id
            backing_agent.archived_at = now
            backing_agent.updated_by = account_id
            backing_agent.updated_at = now

        retired_binding_ids: list[str] = []
        if backing_agent is not None:
            bindings = session.scalars(
                select(AgentWorkspaceBinding).where(
                    AgentWorkspaceBinding.tenant_id == app.tenant_id,
                    AgentWorkspaceBinding.agent_id == backing_agent.id,
                )
            ).all()
            retired_binding_ids = [binding.id for binding in bindings]

        session.delete(app)
        resources = AgentWorkspaceRepository(session=session)
        for binding_id in retired_binding_ids:
            resources.retire_binding(tenant_id=app.tenant_id, binding_id=binding_id)
        retired_snapshot_ids = (
            resources.retire_home_snapshots_for_agent(tenant_id=app.tenant_id, agent_id=backing_agent.id)
            if backing_agent is not None
            else []
        )
        retired_workspace_ids = resources.retire_all_for_app(tenant_id=app.tenant_id, app_id=app.id)
        return AppDeletion(
            app=app_event,
            workflow_agent_ids=workflow_agent_ids,
            workspace_ids=retired_workspace_ids,
            binding_ids=retired_binding_ids,
            home_snapshot_ids=retired_snapshot_ids,
            backing_agent_id=backing_agent.id if backing_agent else None,
        )
