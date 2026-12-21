"""Persist workspace installations with independently scoped operations."""

from datetime import datetime
from itertools import starmap
from typing import cast, override

from sqlalchemy import ColumnElement, UnaryExpression, and_, case, exists, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import InstrumentedAttribute, Session, sessionmaker

from libs.helper import escape_like_pattern
from models.account import TenantAccountJoin
from models.enums import AppStatus
from models.model import App, AppMode, AppModelConfig, InstalledApp
from models.workflow import Workflow
from repositories.app.availability import available_app
from repositories.workspace.workspace_repository import active_member_query
from services.account_errors import AccountNotFoundError
from services.entities.app_list_entities import AppListSortBy
from services.installed_app_access_service import InstalledAppAccessStore, InstalledAppNotFoundError, InstalledAppRef
from services.installed_app_generation_service import InstalledAppUsageRecorder
from services.installed_app_service import (
    InstalledAppInfo,
    InstalledAppListMode,
    InstalledAppPageCursor,
    InstalledAppRecord,
    InstalledAppSortCursor,
    InstalledAppStore,
)


def find_installed_target(
    session: Session, *, installation_id: str, tenant_id: str, app_id: str, account_id: str
) -> App | None:
    """Recheck the original installation and active member. Return only a target available under its quota."""
    row = session.execute(
        active_member_query(tenant_id, account_id)
        .outerjoin(
            InstalledApp,
            and_(
                InstalledApp.tenant_id == TenantAccountJoin.tenant_id,
                InstalledApp.id == installation_id,
                InstalledApp.app_id == app_id,
            ),
        )
        .outerjoin(App, and_(App.id == InstalledApp.app_id, available_app()))
        .with_only_columns(InstalledApp.id, App)
    ).one_or_none()
    if row is None:
        raise AccountNotFoundError(f"Account {account_id} is unavailable in this workspace")
    installation, app = row
    if installation is None:
        raise InstalledAppNotFoundError("Installed app not found")
    return app


def _published_app_filter() -> ColumnElement[bool]:
    """Match the model configuration used by installed-app parameters.

    Keep the existing publication reference policy: workflow version, public
    visibility and site settings do not decide whether an installation is listed.
    """
    workflow_app_modes = (AppMode.ADVANCED_CHAT, AppMode.WORKFLOW)
    has_published_workflow = exists(select(Workflow.id).where(Workflow.id == App.workflow_id))
    has_published_model_config = exists(select(AppModelConfig.id).where(AppModelConfig.id == App.app_model_config_id))
    return and_(
        App.mode != AppMode.AGENT,
        or_(
            and_(App.mode.in_(workflow_app_modes), App.workflow_id.isnot(None), has_published_workflow),
            and_(~App.mode.in_(workflow_app_modes), App.app_model_config_id.isnot(None), has_published_model_config),
        ),
    )


def _installed_app_sort_column(sort_by: AppListSortBy) -> InstrumentedAttribute[datetime]:
    """Resolve a validated Studio sort option to its app timestamp without I/O."""
    return App.updated_at if sort_by == "last_modified" else App.created_at


def _installed_app_cursor_filter(cursor: InstalledAppPageCursor) -> ColumnElement[bool]:
    """Match rows strictly after a validated cursor in its ordering, including availability and ID ties.

    Preconditions: ``cursor`` was validated for the query's ``sort_by`` mode.
    Postconditions: rows with ``AppStatus.NORMAL`` precede disabled rows; within each status group,
    rows strictly follow the cursor's pin/usage or timestamp key and ``InstalledApp.id``.
    """
    if isinstance(cursor, InstalledAppSortCursor):
        column = _installed_app_sort_column(cursor.sort_by)
        later_timestamp = (
            column > cursor.timestamp if cursor.sort_by == "earliest_created" else column < cursor.timestamp
        )
        later_in_status_group: ColumnElement[bool] = or_(
            later_timestamp, and_(column == cursor.timestamp, InstalledApp.id > cursor.installed_app_id)
        )
    else:
        same_pin_group = InstalledApp.is_pinned == cursor.is_pinned
        if cursor.last_used_at is None:
            later_in_pin_group: ColumnElement[bool] = and_(
                InstalledApp.last_used_at.is_(None),
                InstalledApp.id > cursor.installed_app_id,
            )
        else:
            later_in_pin_group = or_(
                InstalledApp.last_used_at < cursor.last_used_at,
                InstalledApp.last_used_at.is_(None),
                and_(
                    InstalledApp.last_used_at == cursor.last_used_at,
                    InstalledApp.id > cursor.installed_app_id,
                ),
            )
        if cursor.is_pinned:
            later_in_status_group = or_(InstalledApp.is_pinned.is_(False), and_(same_pin_group, later_in_pin_group))
        else:
            later_in_status_group = and_(same_pin_group, later_in_pin_group)

    if cursor.is_available:
        return or_(
            App.status != AppStatus.NORMAL,
            and_(App.status == AppStatus.NORMAL, later_in_status_group),
        )
    return and_(App.status != AppStatus.NORMAL, later_in_status_group)


def _installed_app_order_by(
    sort_by: AppListSortBy | None,
) -> tuple[
    UnaryExpression[int]
    | UnaryExpression[bool]
    | UnaryExpression[datetime]
    | UnaryExpression[datetime | None]
    | UnaryExpression[str],
    ...,
]:
    """Return stable ordering placing normal apps before disabled ones, then the selected sort.

    Preconditions: ``sort_by`` is ``None`` or a validated Studio list sort key.
    Postconditions: uses dialect-portable keys without ``NULLS LAST`` so SQLite, PostgreSQL,
    and MySQL produce identical page order.
    """
    availability_order = case((App.status == AppStatus.NORMAL, 0), else_=1).asc()
    if sort_by is not None:
        column = _installed_app_sort_column(sort_by)
        return (
            availability_order,
            column.asc() if sort_by == "earliest_created" else column.desc(),
            InstalledApp.id.asc(),
        )
    # Sort null dates last with a boolean key: MySQL has no NULLS LAST.
    return (
        availability_order,
        InstalledApp.is_pinned.desc(),
        InstalledApp.last_used_at.is_(None).asc(),
        InstalledApp.last_used_at.desc(),
        InstalledApp.id.asc(),
    )


def _to_record(installed_app: InstalledApp, app: App) -> InstalledAppRecord:
    """Detach loaded installation/app fields, including status and pagination timestamps, without further I/O."""
    return InstalledAppRecord(
        id=installed_app.id,
        app=InstalledAppInfo(
            id=app.id,
            name=app.name,
            description=app.description,
            mode=app.mode,
            status=app.status,
            icon_type=app.icon_type,
            icon=app.icon,
            icon_background=app.icon_background,
            use_icon_as_answer_icon=app.use_icon_as_answer_icon,
        ),
        app_owner_tenant_id=installed_app.app_owner_tenant_id,
        is_pinned=installed_app.is_pinned,
        last_used_at=installed_app.last_used_at,
        app_created_at=app.created_at,
        app_updated_at=app.updated_at,
    )


class SQLAlchemyInstalledAppRepository(InstalledAppAccessStore, InstalledAppUsageRecorder, InstalledAppStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory: sessionmaker[Session] = session_factory

    @override
    def resolve(self, *, installed_app_id: str, tenant_id: str) -> InstalledAppRef | None:
        with self._session_factory() as session:
            installed_app = session.scalar(
                select(InstalledApp)
                .where(InstalledApp.id == installed_app_id, InstalledApp.tenant_id == tenant_id)
                .limit(1)
            )
            if installed_app is None:
                return None

            # An installed public app can belong to another workspace. Admission
            # preserves the existence check; publication policy belongs to its callers.
            app = session.execute(
                select(App.id, App.tenant_id, App.mode, available_app().label("available"))
                .where(App.id == installed_app.app_id)
                .limit(1)
            ).first()
            if app is None:
                session.delete(installed_app)
                session.commit()
                return None
            if not app.available:
                # A temporary quota restriction does not uninstall the App.
                return None

            return InstalledAppRef(
                id=installed_app.id,
                app_id=app.id,
                tenant_id=installed_app.tenant_id,
                app_owner_tenant_id=app.tenant_id,
                app_mode=app.mode.value,
            )

    @override
    def record(self, *, installed_app: InstalledAppRef, used_at: datetime) -> None:
        """Commit usage independently so generation failures do not roll it back."""
        with self._session_factory.begin() as session:
            result = session.execute(
                update(InstalledApp)
                .where(
                    InstalledApp.id == installed_app.id,
                    InstalledApp.tenant_id == installed_app.tenant_id,
                    InstalledApp.app_id == installed_app.app_id,
                )
                .values(last_used_at=used_at)
            )
            if cast(CursorResult, result).rowcount == 0:
                raise InstalledAppNotFoundError(f"Installed app {installed_app.id} no longer exists")

    @override
    def get_candidates(
        self,
        *,
        tenant_id: str,
        cursor: InstalledAppPageCursor | None,
        limit: int,
        app_id: str | None,
        name: str | None,
        mode: InstalledAppListMode,
        sort_by: AppListSortBy | None = None,
    ) -> tuple[InstalledAppRecord, ...]:
        """Read tenant-scoped published candidates with validated filters and a limit.

        Apply exact mode and optional app ID/literal name filters before cursor
        pagination. None retains pin/usage/ID ordering; explicit sorts order by app
        timestamps with installation ID ties. The cursor must match that ordering.
        Return detached records without writes, retaining publication restrictions.
        """
        statement = (
            select(InstalledApp, App)
            .join(App, App.id == InstalledApp.app_id)
            .where(InstalledApp.tenant_id == tenant_id, _published_app_filter())
        )
        if app_id:
            statement = statement.where(InstalledApp.app_id == app_id)
        if name and (normalized_name := name.strip()):
            escaped_name = escape_like_pattern(normalized_name)
            statement = statement.where(App.name.ilike(f"%{escaped_name}%", escape="\\"))
        if mode != InstalledAppListMode.ALL:
            statement = statement.where(App.mode == mode.value)
        if cursor is not None:
            statement = statement.where(_installed_app_cursor_filter(cursor))
        with self._session_factory() as session:
            rows = session.execute(statement.order_by(*_installed_app_order_by(sort_by)).limit(limit))
            return tuple(starmap(_to_record, rows))

    @override
    def get_published(self, *, installed_app: InstalledAppRef) -> InstalledAppRecord | None:
        with self._session_factory() as session:
            row = session.execute(
                select(InstalledApp, App)
                .join(App, App.id == InstalledApp.app_id)
                .where(
                    InstalledApp.id == installed_app.id,
                    InstalledApp.tenant_id == installed_app.tenant_id,
                    InstalledApp.app_id == installed_app.app_id,
                    _published_app_filter(),
                )
                .limit(1)
            ).first()
            return None if row is None else _to_record(row[0], row[1])

    @override
    def set_pinned(self, *, installed_app: InstalledAppRef, is_pinned: bool) -> None:
        with self._session_factory.begin() as session:
            result = session.execute(
                update(InstalledApp)
                .where(
                    InstalledApp.id == installed_app.id,
                    InstalledApp.tenant_id == installed_app.tenant_id,
                    InstalledApp.app_id == installed_app.app_id,
                )
                .values(is_pinned=is_pinned)
            )
            if cast(CursorResult, result).rowcount == 0:
                raise InstalledAppNotFoundError(f"Installed app {installed_app.id} no longer exists")
