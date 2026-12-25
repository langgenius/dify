"""SQLAlchemy inner query repository for the app domain (parallel to console_repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session, sessionmaker

from models.model import ApiToken, App, Site
from repositories.inner_query_helpers import chunked_in, chunked_not_in, icontains, order_by
from services.app.inner_query_service import (
    AppSortField,
    InnerApiTokenRecord,
    InnerAppRecord,
    InnerAppSearchParams,
    InnerSiteListParams,
    InnerSiteRecord,
)
from services.inner_query_types import PageResult


def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _to_app_record(row: App) -> InnerAppRecord:
    return InnerAppRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        description=row.description,
        mode=str(row.mode),
        icon_type=_opt_str(row.icon_type),
        icon=row.icon,
        icon_background=row.icon_background,
        enable_site=row.enable_site,
        enable_api=row.enable_api,
        app_model_config_id=row.app_model_config_id,
        workflow_id=row.workflow_id,
        status=str(row.status),
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_site_record(row: Site) -> InnerSiteRecord:
    return InnerSiteRecord(
        id=row.id,
        app_id=row.app_id,
        title=row.title,
        code=row.code,
        status=str(row.status),
        icon_type=_opt_str(row.icon_type),
        icon=row.icon,
        icon_background=row.icon_background,
        description=row.description,
        copyright=row.copyright,
        privacy_policy=row.privacy_policy,
        custom_disclaimer=row.custom_disclaimer,
        default_language=row.default_language,
        show_workflow_steps=row.show_workflow_steps,
        use_icon_as_answer_icon=row.use_icon_as_answer_icon,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_api_token_record(row: ApiToken) -> InnerApiTokenRecord:
    return InnerApiTokenRecord(
        id=row.id,
        type=str(row.type),
        app_id=row.app_id,
        tenant_id=row.tenant_id,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
    )


class SQLAlchemyInnerAppQueryRepository:
    """SQLAlchemy implementation of ``InnerAppQueryRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search_apps(self, params: InnerAppSearchParams) -> PageResult[InnerAppRecord]:
        """Search apps matching ``params`` with deterministic ordering."""
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(App.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(App.id, params.id_not_in))
        if params.tenant_id_in is not None:
            conditions.append(chunked_in(App.tenant_id, params.tenant_id_in))
        if params.status is not None:
            conditions.append(App.status == params.status)
        if params.mode_in is not None:
            conditions.append(chunked_in(App.mode, params.mode_in))
        if params.name_icontains is not None:
            conditions.append(icontains(App.name, params.name_icontains))
        if params.enable_site is not None:
            conditions.append(App.enable_site.is_(params.enable_site))
        if params.has_workflow is not None:
            conditions.append(App.workflow_id.is_not(None) if params.has_workflow else App.workflow_id.is_(None))
        if params.has_app_model_config is not None:
            conditions.append(
                App.app_model_config_id.is_not(None)
                if params.has_app_model_config
                else App.app_model_config_id.is_(None)
            )
        if params.app_model_config_id is not None:
            conditions.append(App.app_model_config_id == params.app_model_config_id)

        sort_columns: dict[AppSortField, Any] = {
            AppSortField.CREATED_AT: App.created_at,
            AppSortField.NAME: App.name,
            AppSortField.ID: App.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], App.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(App.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(App).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(_to_app_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get_apps(self, ids: Sequence[str]) -> tuple[InnerAppRecord, ...]:
        """Fetch apps matching ``ids``."""
        with self._session_factory() as session:
            rows = session.scalars(select(App).where(chunked_in(App.id, ids))).all()
            return tuple(_to_app_record(row) for row in rows)

    def get_app(self, app_id: str) -> InnerAppRecord | None:
        """Fetch one app by primary key."""
        with self._session_factory() as session:
            row = session.get(App, app_id)
            return None if row is None else _to_app_record(row)

    def list_sites(self, params: InnerSiteListParams) -> tuple[InnerSiteRecord, ...]:
        """List sites matching optional ``app_ids``, ``code``, and ``status`` filters."""
        conditions: list[ColumnElement[bool]] = []
        if params.app_ids:
            conditions.append(chunked_in(Site.app_id, params.app_ids))
        if params.code is not None:
            conditions.append(Site.code == params.code)
        if params.status is not None:
            conditions.append(Site.status == params.status)

        with self._session_factory() as session:
            rows = session.scalars(
                select(Site).where(*conditions).order_by(Site.created_at.desc(), Site.id.asc()).limit(params.limit)
            ).all()
            return tuple(_to_site_record(row) for row in rows)

    def get_site(self, site_id: str) -> InnerSiteRecord | None:
        """Fetch one site by primary key."""
        with self._session_factory() as session:
            row = session.get(Site, site_id)
            return None if row is None else _to_site_record(row)

    def lookup_api_token(self, token: str) -> InnerApiTokenRecord | None:
        """Find one API token by exact secret token string."""
        with self._session_factory() as session:
            row = session.scalar(select(ApiToken).where(ApiToken.token == token))
            return None if row is None else _to_api_token_record(row)

    def get_api_token(self, token_id: str) -> InnerApiTokenRecord | None:
        """Fetch one API token by primary key."""
        with self._session_factory() as session:
            row = session.get(ApiToken, token_id)
            return None if row is None else _to_api_token_record(row)
