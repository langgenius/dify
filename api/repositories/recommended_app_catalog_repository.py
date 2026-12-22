"""Database-backed recommended app catalog adapter."""

import logging
from collections.abc import Sequence
from typing import cast, override
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.languages import languages
from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from extensions.ext_redis import RedisClientWrapper
from models.account import Tenant, TenantStatus
from models.agent import APP_BACKED_AGENT_SOURCES, Agent, AgentConfigSnapshot, AgentScope, AgentStatus
from models.model import App, AppMode, RecommendedApp, Site
from repositories.app.availability import available_app
from services.app_dsl_service import AppDslService
from services.recommended_app_package_service import RecommendedAgentPackageSource
from services.recommended_app_query_service import (
    RecommendedAppCatalogPage,
    RecommendedAppCatalogQuery,
    RecommendedAppDetailRecord,
    RecommendedAppInfoRecord,
    RecommendedAppRecord,
)

logger = logging.getLogger(__name__)

# Keep the legacy "explore" Redis key: Explore was the former UI name for this recommended-app surface.
_CATEGORY_ORDER_KEY_PREFIX = "explore:apps:category_order"
_category_order_adapter = TypeAdapter(list[object])


class DatabaseRecommendedAppCatalogRepository(RecommendedAppCatalogQuery):
    def __init__(self, session_factory: sessionmaker[Session], *, redis: RedisClientWrapper) -> None:
        self._session_factory = session_factory
        self._redis = redis

    @override
    def list_recommended(self, language: str) -> RecommendedAppCatalogPage:
        with self._session_factory() as session:
            recommended_apps = self._list_rows(language, session=session)
            if not recommended_apps:
                recommended_apps = self._list_rows(languages[0], session=session)
            records, categories = self._map_rows(recommended_apps, session=session)
        return RecommendedAppCatalogPage(
            recommended_apps=records,
            categories=tuple(self._order_categories(categories, language)),
        )

    @override
    def list_learn_dify(self, language: str) -> RecommendedAppCatalogPage:
        with self._session_factory() as session:
            recommended_apps = self._list_rows(language, session=session, is_learn_dify=True)
            if not recommended_apps and language != languages[0]:
                recommended_apps = self._list_rows(languages[0], session=session, is_learn_dify=True)
            records, _ = self._map_rows(recommended_apps, session=session)
        return RecommendedAppCatalogPage(recommended_apps=records, categories=())

    @override
    def get_detail(self, app_id: str) -> RecommendedAppDetailRecord | None:
        with self._session_factory() as session:
            return self._get_detail(app_id, session=session)

    def get_package_source(self, app_id: str, version_id: UUID) -> RecommendedAgentPackageSource | None:
        with self._session_factory() as session:
            source = self._get_agent_package_source(app_id, session=session)
            return source if source is not None and source.version_id == version_id else None

    @staticmethod
    def _get_agent_package_source(app_id: str, *, session: Session) -> RecommendedAgentPackageSource | None:
        row = session.execute(
            select(Agent.tenant_id, Agent.id, Agent.active_config_snapshot_id)
            .join(App, (App.id == Agent.app_id) & (App.tenant_id == Agent.tenant_id))
            .join(Tenant, Tenant.id == App.tenant_id)
            .join(RecommendedApp, RecommendedApp.app_id == App.id)
            .join(
                AgentConfigSnapshot,
                (AgentConfigSnapshot.id == Agent.active_config_snapshot_id)
                & (AgentConfigSnapshot.agent_id == Agent.id)
                & (AgentConfigSnapshot.tenant_id == Agent.tenant_id),
            )
            .where(
                App.id == app_id,
                App.mode == AppMode.AGENT,
                App.status == "normal",
                App.is_public.is_(True),
                RecommendedApp.is_listed.is_(True),
                Tenant.status != TenantStatus.ARCHIVE,
                Agent.scope == AgentScope.ROSTER,
                Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                Agent.status == AgentStatus.ACTIVE,
                workflow_callable_active_snapshot_filter(),
                (Agent.backing_app_id == App.id) | Agent.backing_app_id.is_(None),
            )
            .limit(1)
        ).one_or_none()
        if row is None:
            return None
        return RecommendedAgentPackageSource(tenant_id=row[0], agent_id=row[1], version_id=UUID(row[2]))

    @override
    def contains(self, app_id: str) -> bool:
        with self._session_factory() as session:
            return (
                session.scalar(
                    select(RecommendedApp.app_id)
                    .join(App, App.id == RecommendedApp.app_id)
                    .where(
                        RecommendedApp.app_id == app_id,
                        RecommendedApp.is_listed.is_(True),
                        App.is_public.is_(True),
                        available_app(),
                    )
                    .limit(1)
                )
                is not None
            )

    def _order_categories(self, categories: set[str], language: str) -> list[str]:
        """Read an optional JSON array from Redis and retain its string entries.

        Preserve configured order and duplicates. If Redis fails or its value is
        absent, unreadable UTF-8/JSON, not an array, or has no strings, return the
        supplied categories in sorted order. Never modify Redis or log its payload.
        """
        try:
            raw_categories = self._redis.get(f"{_CATEGORY_ORDER_KEY_PREFIX}:{language}")
        except Exception:
            logger.exception("Failed to read recommended app category order from Redis.")
            return sorted(categories)

        if not raw_categories:
            return sorted(categories)
        try:
            configured_order = _category_order_adapter.validate_json(raw_categories)
        except ValidationError:
            logger.warning("Invalid recommended app category order payload for language %s.", language)
            return sorted(categories)

        string_order = [category for category in configured_order if isinstance(category, str)]
        return string_order or sorted(categories)

    @staticmethod
    def _list_rows(
        language: str,
        *,
        session: Session,
        is_learn_dify: bool | None = None,
    ) -> list[RecommendedApp]:
        filters = [RecommendedApp.is_listed.is_(True), RecommendedApp.language == language]
        if is_learn_dify is not None:
            filters.append(RecommendedApp.is_learn_dify.is_(is_learn_dify))
        return list(session.scalars(select(RecommendedApp).where(*filters)).all())

    @classmethod
    def _map_rows(
        cls,
        recommended_apps: Sequence[RecommendedApp],
        *,
        session: Session,
    ) -> tuple[tuple[RecommendedAppRecord, ...], set[str]]:
        if not recommended_apps:
            return (), set()

        app_ids = [recommended_app.app_id for recommended_app in recommended_apps]
        apps_by_id = {
            app.id: app for app in session.scalars(select(App).where(App.id.in_(app_ids), available_app())).all()
        }
        sites_by_app_id = {
            site.app_id: site for site in session.scalars(select(Site).where(Site.app_id.in_(app_ids))).all()
        }

        categories: set[str] = set()
        records: list[RecommendedAppRecord] = []
        for recommended_app in recommended_apps:
            app = apps_by_id.get(recommended_app.app_id)
            if app is None or not app.is_public:
                continue

            site = sites_by_app_id.get(app.id)
            if site is None:
                continue

            app_categories = cls._as_string_tuple(recommended_app.categories or (), field="categories")
            records.append(
                RecommendedAppRecord(
                    app=RecommendedAppInfoRecord(
                        id=app.id,
                        name=app.name,
                        mode=app.mode.value,
                        icon=app.icon,
                        icon_type=app.icon_type.value if app.icon_type is not None else None,
                        icon_background=app.icon_background,
                    ),
                    app_id=recommended_app.app_id,
                    description=site.description,
                    copyright=site.copyright,
                    privacy_policy=site.privacy_policy,
                    custom_disclaimer=cast(str | None, site.custom_disclaimer),
                    categories=app_categories,
                    position=recommended_app.position,
                    is_listed=recommended_app.is_listed,
                )
            )
            categories.update(app_categories)

        return tuple(records), categories

    @staticmethod
    def _get_detail(app_id: str, *, session: Session) -> RecommendedAppDetailRecord | None:
        recommended_app = session.scalar(
            select(RecommendedApp)
            .where(
                RecommendedApp.is_listed.is_(True),
                RecommendedApp.app_id == app_id,
            )
            .limit(1)
        )
        if recommended_app is None:
            return None

        app = session.scalar(select(App).where(App.id == app_id, available_app()))
        if app is None or not app.is_public:
            return None

        version_id = None
        if app.mode == AppMode.AGENT:
            source = DatabaseRecommendedAppCatalogRepository._get_agent_package_source(app.id, session=session)
            if source is not None:
                version_id = str(source.version_id)
        return RecommendedAppDetailRecord(
            id=app.id,
            name=app.name,
            icon=app.icon,
            icon_background=app.icon_background,
            mode=app.mode.value,
            export_data="" if app.mode == AppMode.AGENT else AppDslService.export_dsl(app_model=app, session=session),
            version_id=version_id,
        )

    @staticmethod
    def _as_string_tuple(value: object, *, field: str) -> tuple[str, ...]:
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise TypeError(f"{field} must be a sequence of strings")
        items: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise TypeError(f"{field} must contain only strings")
            items.append(item)
        return tuple(items)
