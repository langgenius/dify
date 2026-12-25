"""SQLAlchemy inner query repository for the app domain (parallel to console_repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.enums import EndUserType
from models.model import ApiToken, App, AppModelConfig, EndUser, Message, Site
from repositories.inner_query_helpers import chunked_in, chunked_not_in, icontains, order_by
from services.app.inner_end_user_service import (
    InnerEndUserAppNotFoundError,
    InnerEndUserGetOrCreateInput,
    InnerEndUserRecord,
)
from services.app.inner_query_service import (
    AppSortField,
    InnerApiTokenRecord,
    InnerAppModelConfigRecord,
    InnerAppModelConfigSearchParams,
    InnerAppRecord,
    InnerAppSearchParams,
    InnerMessageEffectiveStatus,
    InnerMessageKeysetResult,
    InnerMessageRecord,
    InnerMessageSearchParams,
    InnerSiteListParams,
    InnerSiteRecord,
)
from services.inner_query_types import PageResult, SortOrder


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


def _to_app_model_config_record(
    row: AppModelConfig, *, include_configs: bool = False, include_agent_mode: bool = False
) -> InnerAppModelConfigRecord:
    return InnerAppModelConfigRecord(
        id=row.id,
        app_id=row.app_id,
        provider=row.provider,
        model_id=row.model_id,
        model=row.model,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        configs=row.configs if include_configs else None,
        agent_mode=row.agent_mode if include_agent_mode else None,
    )


def _to_message_record(row: Message) -> InnerMessageRecord:
    return InnerMessageRecord(
        id=row.id,
        app_id=row.app_id,
        conversation_id=row.conversation_id,
        workflow_run_id=row.workflow_run_id,
        app_mode=_opt_str(row.app_mode),
        invoke_from=_opt_str(row.invoke_from),
        status=str(row.status),
        error=row.error,
        from_source=str(row.from_source),
        from_account_id=row.from_account_id,
        from_end_user_id=row.from_end_user_id,
        message_tokens=row.message_tokens,
        answer_tokens=row.answer_tokens,
        provider_response_latency=row.provider_response_latency,
        created_at=row.created_at,
        updated_at=row.updated_at,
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

    def search_app_model_configs(
        self, params: InnerAppModelConfigSearchParams
    ) -> PageResult[InnerAppModelConfigRecord]:
        """Search app model configs with optional large-field projection."""
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(AppModelConfig.id, params.id_in))
        if params.app_id is not None:
            conditions.append(AppModelConfig.app_id == params.app_id)
        if params.provider is not None:
            conditions.append(AppModelConfig.provider == params.provider)
        if params.model_id is not None:
            conditions.append(AppModelConfig.model_id == params.model_id)
        if params.agent_mode_contains is not None:
            conditions.append(icontains(AppModelConfig.agent_mode, params.agent_mode_contains))

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(AppModelConfig.id)).where(*conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(AppModelConfig)
                .where(*conditions)
                .order_by(AppModelConfig.created_at.desc(), AppModelConfig.id.asc())
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            items = tuple(
                _to_app_model_config_record(
                    row,
                    include_configs=params.include_configs,
                    include_agent_mode=params.include_agent_mode,
                )
                for row in rows
            )
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def search_messages(self, params: InnerMessageSearchParams) -> InnerMessageKeysetResult:
        """Search messages with keyset cursor pagination."""
        base_conditions: list[ColumnElement[bool]] = []
        if params.app_id_in is not None:
            base_conditions.append(chunked_in(Message.app_id, params.app_id_in))
        if params.tenant_id_in is not None or params.app_name_icontains is not None or params.exclude_deleted_apps:
            app_predicates: list[ColumnElement[bool]] = [App.id == Message.app_id]
            if params.tenant_id_in is not None:
                app_predicates.append(chunked_in(App.tenant_id, params.tenant_id_in))
            if params.app_name_icontains is not None:
                app_predicates.append(icontains(App.name, params.app_name_icontains))
            base_conditions.append(exists(select(App.id).where(*app_predicates)))
        if params.workflow_run_id_in is not None:
            base_conditions.append(chunked_in(Message.workflow_run_id, params.workflow_run_id_in))
        if params.workflow_run_id_is_null is not None:
            base_conditions.append(
                Message.workflow_run_id.is_(None)
                if params.workflow_run_id_is_null
                else Message.workflow_run_id.is_not(None)
            )
        if params.app_mode_in is not None:
            base_conditions.append(chunked_in(Message.app_mode, params.app_mode_in))
        if params.invoke_from_in is not None:
            base_conditions.append(chunked_in(Message.invoke_from, params.invoke_from_in))
        if params.status is not None:
            base_conditions.append(Message.status == params.status)
        if params.status_in is not None:
            base_conditions.append(chunked_in(Message.status, params.status_in))
        if params.has_error is not None:
            if params.has_error:
                base_conditions.append(and_(Message.error.is_not(None), Message.error != ""))
            else:
                base_conditions.append(or_(Message.error.is_(None), Message.error == ""))
        if params.effective_error is not None:
            if params.effective_error:
                base_conditions.append(
                    or_(
                        Message.status == "error",
                        and_(Message.error.is_not(None), Message.error != ""),
                    )
                )
            else:
                base_conditions.append(
                    and_(
                        Message.status != "error",
                        or_(Message.error.is_(None), Message.error == ""),
                    )
                )
        if params.effective_status_in is not None:
            if not params.effective_status_in:
                base_conditions.append(Message.id.is_(None))
            else:
                no_error = or_(Message.error.is_(None), Message.error == "")
                status_clauses: list[ColumnElement[bool]] = []
                for eff in params.effective_status_in:
                    if eff == InnerMessageEffectiveStatus.FAILED:
                        status_clauses.append(
                            or_(Message.status == "error", and_(Message.error.is_not(None), Message.error != ""))
                        )
                    elif eff == InnerMessageEffectiveStatus.PAUSED:
                        status_clauses.append(and_(Message.status == "paused", no_error))
                    elif eff == InnerMessageEffectiveStatus.SUCCEEDED:
                        status_clauses.append(and_(Message.status != "error", Message.status != "paused", no_error))
                if status_clauses:
                    base_conditions.append(or_(*status_clauses))
        if params.from_account_id is not None:
            base_conditions.append(Message.from_account_id == params.from_account_id)
        if params.from_end_user_id is not None:
            base_conditions.append(Message.from_end_user_id == params.from_end_user_id)
        if params.actor_id_in is not None:
            base_conditions.append(
                or_(
                    chunked_in(Message.from_account_id, params.actor_id_in),
                    chunked_in(Message.from_end_user_id, params.actor_id_in),
                )
            )
        if params.created_at_gte is not None:
            base_conditions.append(Message.created_at >= params.created_at_gte)
        if params.created_at_lt is not None:
            base_conditions.append(Message.created_at < params.created_at_lt)

        page_conditions = list(base_conditions)
        if params.cursor_created_at is not None and params.cursor_id is not None:
            if params.sort_order == SortOrder.ASC:
                page_conditions.append(
                    or_(
                        Message.created_at > params.cursor_created_at,
                        and_(Message.created_at == params.cursor_created_at, Message.id > params.cursor_id),
                    )
                )
            else:
                page_conditions.append(
                    or_(
                        Message.created_at < params.cursor_created_at,
                        and_(Message.created_at == params.cursor_created_at, Message.id < params.cursor_id),
                    )
                )

        order_exprs = (
            (Message.created_at.asc(), Message.id.asc())
            if params.sort_order == SortOrder.ASC
            else (Message.created_at.desc(), Message.id.desc())
        )

        with self._session_factory() as session:
            total = (
                int(session.scalar(select(func.count(Message.id)).where(*base_conditions)) or 0)
                if params.include_count
                else None
            )
            rows = session.scalars(
                select(Message).where(*page_conditions).order_by(*order_exprs).limit(params.limit)
            ).all()
            items = tuple(_to_message_record(row) for row in rows)
        return InnerMessageKeysetResult(items=items, total=total, limit=params.limit)

    @staticmethod
    def _to_end_user_record(row: EndUser) -> InnerEndUserRecord:
        return InnerEndUserRecord(
            id=row.id,
            tenant_id=row.tenant_id,
            app_id=row.app_id,
            type=str(row.type),
            external_user_id=row.external_user_id,
            name=row.name,
            is_anonymous=row._is_anonymous,
            session_id=row.session_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _find_end_user(session: Session, data: InnerEndUserGetOrCreateInput) -> EndUser | None:
        return session.scalar(
            select(EndUser)
            .where(
                EndUser.tenant_id == data.tenant_id,
                EndUser.app_id == data.app_id,
                EndUser.type == EndUserType(data.type),
                EndUser.session_id == data.session_id,
            )
            .order_by(EndUser.created_at.asc(), EndUser.id.asc())
            .limit(1)
        )

    def get_end_user(self, end_user_id: str) -> InnerEndUserRecord | None:
        """Fetch one end user by primary key."""
        with self._session_factory() as session:
            row = session.get(EndUser, end_user_id)
            return None if row is None else self._to_end_user_record(row)

    def batch_get_end_users(self, ids: Sequence[str]) -> tuple[InnerEndUserRecord, ...]:
        """Batch-fetch end users by primary keys."""
        with self._session_factory() as session:
            rows = session.scalars(select(EndUser).where(chunked_in(EndUser.id, ids))).all()
            return tuple(self._to_end_user_record(row) for row in rows)

    def get_or_create_end_user(self, data: InnerEndUserGetOrCreateInput) -> tuple[InnerEndUserRecord, bool]:
        """Find or atomically create an end user serialized by locking the parent ``apps`` row."""
        with self._session_factory() as session:
            existing = self._find_end_user(session, data)
            if existing is not None:
                return (self._to_end_user_record(existing), False)

        with self._session_factory.begin() as session:
            locked_app_id = session.scalar(
                select(App.id).where(App.id == data.app_id, App.tenant_id == data.tenant_id).with_for_update()
            )
            if locked_app_id is None:
                raise InnerEndUserAppNotFoundError("app not found")

            existing = self._find_end_user(session, data)
            if existing is not None:
                return (self._to_end_user_record(existing), False)

            end_user = EndUser(
                tenant_id=data.tenant_id,
                app_id=data.app_id,
                type=EndUserType(data.type),
                session_id=data.session_id,
                name=data.name,
                external_user_id=data.external_user_id,
                _is_anonymous=data.is_anonymous,
            )
            session.add(end_user)
            session.flush()
            session.refresh(end_user)
            return (self._to_end_user_record(end_user), True)
