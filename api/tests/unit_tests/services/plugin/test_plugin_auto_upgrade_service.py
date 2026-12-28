import logging
from typing import override
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.plugin.impl.plugin import PluginInstaller
from models import Tenant
from models.account import (
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategy,
    TenantPluginAutoUpgradeStrategySetting,
    TenantPluginDebugPermission,
    TenantPluginInstallPermission,
    TenantPluginPermission,
)
from services.plugin.plugin_auto_upgrade_service import PluginAutoUpgradeService
from services.plugin.plugin_permission_service import PluginPermissionService
from tests.helpers.unit.plugin_auto_upgrade_fixtures import (
    build_daemon_plugin_payload,
    track_active_transactions,
)

MODULE = "services.plugin.plugin_auto_upgrade_service"
_Mode = TenantPluginAutoUpgradeMode
_PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY = TenantPluginAutoUpgradeCategory.TOOL


def _strategy(
    tenant_id: str,
    *,
    category: TenantPluginAutoUpgradeCategory = _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY,
    setting: TenantPluginAutoUpgradeStrategySetting = TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
    mode: TenantPluginAutoUpgradeMode = TenantPluginAutoUpgradeMode.EXCLUDE,
    exclude: list[str] | None = None,
    include: list[str] | None = None,
    upgrade_time: int = 0,
) -> TenantPluginAutoUpgradeStrategy:
    return TenantPluginAutoUpgradeStrategy(
        tenant_id=tenant_id,
        category=category,
        strategy_setting=setting,
        upgrade_time_of_day=upgrade_time,
        upgrade_mode=mode,
        exclude_plugins=exclude or [],
        include_plugins=include or [],
    )


def _values(
    strategy: TenantPluginAutoUpgradeStrategy,
) -> tuple[
    str,
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeStrategySetting,
    int,
    TenantPluginAutoUpgradeMode,
    list[str],
    list[str],
]:
    return (
        strategy.tenant_id,
        strategy.category,
        strategy.strategy_setting,
        strategy.upgrade_time_of_day,
        strategy.upgrade_mode,
        strategy.exclude_plugins,
        strategy.include_plugins,
    )


def _assert_only_committed_strategy(
    session: Session, expected: TenantPluginAutoUpgradeStrategy
) -> TenantPluginAutoUpgradeStrategy:
    session.rollback()
    session.expire_all()
    stored = session.scalars(select(TenantPluginAutoUpgradeStrategy)).one()
    assert _values(stored) == _values(expected)
    return stored


class TestPluginAutoUpgradeServiceCases:
    class TestGetStrategy:
        def test_returns_strategy_when_found(self, sqlite_session: Session) -> None:
            tenant_id = str(uuid4())
            strategy = _strategy(tenant_id)
            sqlite_session.add(strategy)
            sqlite_session.commit()

            result = PluginAutoUpgradeService.get_strategy(
                tenant_id, _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY, session=sqlite_session
            )

            assert result is strategy

        def test_returns_none_when_not_found(self, sqlite_session: Session) -> None:
            assert (
                PluginAutoUpgradeService.get_strategy(
                    str(uuid4()), _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY, session=sqlite_session
                )
                is None
            )

        def test_matches_both_tenant_and_category(self, sqlite_session: Session) -> None:
            tenant_id = str(uuid4())
            other_tenant_id = str(uuid4())
            tool = _strategy(tenant_id)
            model = _strategy(tenant_id, category=TenantPluginAutoUpgradeCategory.MODEL)
            other_tool = _strategy(other_tenant_id)
            sqlite_session.add_all([tool, model, other_tool])
            sqlite_session.commit()

            found = [
                PluginAutoUpgradeService.get_strategy(owner_id, category, session=sqlite_session)
                for owner_id, category in (
                    (tenant_id, TenantPluginAutoUpgradeCategory.TOOL),
                    (tenant_id, TenantPluginAutoUpgradeCategory.MODEL),
                    (other_tenant_id, TenantPluginAutoUpgradeCategory.TOOL),
                    (other_tenant_id, TenantPluginAutoUpgradeCategory.MODEL),
                )
            ]

            assert found == [tool, model, other_tool, None]

    class TestChangeStrategy:
        @pytest.mark.parametrize(
            ("setting", "upgrade_time", "mode", "exclude", "include"),
            [
                (TenantPluginAutoUpgradeStrategySetting.FIX_ONLY, 3, _Mode.ALL, [], []),
                (TenantPluginAutoUpgradeStrategySetting.LATEST, 3, _Mode.ALL, [], []),
                (TenantPluginAutoUpgradeStrategySetting.FIX_ONLY, 0, _Mode.EXCLUDE, ["existing"], []),
                (TenantPluginAutoUpgradeStrategySetting.FIX_ONLY, 0, _Mode.PARTIAL, [], ["p1", "p2"]),
            ],
        )
        def test_creates_new_strategy(
            self,
            sqlite_session: Session,
            setting: TenantPluginAutoUpgradeStrategySetting,
            upgrade_time: int,
            mode: TenantPluginAutoUpgradeMode,
            exclude: list[str],
            include: list[str],
        ) -> None:
            tenant_id = str(uuid4())

            result = PluginAutoUpgradeService.change_strategy(
                tenant_id,
                setting,
                upgrade_time,
                mode,
                list(exclude),
                list(include),
                category=_PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY,
                session=sqlite_session,
            )

            assert result is True
            _assert_only_committed_strategy(
                sqlite_session,
                _strategy(
                    tenant_id, setting=setting, mode=mode, exclude=exclude, include=include, upgrade_time=upgrade_time
                ),
            )

        @pytest.mark.parametrize(
            ("initial_mode", "upgrade_time", "exclude", "include"),
            [
                (TenantPluginAutoUpgradeMode.EXCLUDE, 5, ["p1"], ["p2"]),
                (TenantPluginAutoUpgradeMode.ALL, 12, [], ["plugin-a"]),
            ],
        )
        def test_updates_existing_strategy(
            self,
            sqlite_session: Session,
            initial_mode: TenantPluginAutoUpgradeMode,
            upgrade_time: int,
            exclude: list[str],
            include: list[str],
        ) -> None:
            tenant_id = str(uuid4())
            existing = _strategy(tenant_id, mode=initial_mode)
            sqlite_session.add(existing)
            sqlite_session.commit()

            result = PluginAutoUpgradeService.change_strategy(
                tenant_id,
                strategy_setting=TenantPluginAutoUpgradeStrategySetting.LATEST,
                upgrade_time_of_day=upgrade_time,
                upgrade_mode=TenantPluginAutoUpgradeMode.PARTIAL,
                exclude_plugins=list(exclude),
                include_plugins=list(include),
                category=_PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY,
                session=sqlite_session,
            )

            assert result is True
            stored = _assert_only_committed_strategy(
                sqlite_session,
                _strategy(
                    tenant_id,
                    setting=TenantPluginAutoUpgradeStrategySetting.LATEST,
                    mode=TenantPluginAutoUpgradeMode.PARTIAL,
                    exclude=exclude,
                    include=include,
                    upgrade_time=upgrade_time,
                ),
            )
            assert stored is existing

    class TestExcludePlugin:
        @pytest.mark.parametrize("plugin_id", ["plugin-1", "my-plugin"])
        def test_creates_default_strategy_when_none_exists(self, sqlite_session: Session, plugin_id: str) -> None:
            tenant_id = str(uuid4())

            result = PluginAutoUpgradeService.exclude_plugin(
                tenant_id, plugin_id, _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY, session=sqlite_session
            )

            assert result is True
            sqlite_session.rollback()
            sqlite_session.expire_all()
            strategy = sqlite_session.scalars(select(TenantPluginAutoUpgradeStrategy)).one()
            assert strategy.tenant_id == tenant_id
            assert strategy.category == _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY
            assert strategy.upgrade_mode == TenantPluginAutoUpgradeMode.EXCLUDE
            assert strategy.exclude_plugins == [plugin_id]
            assert strategy.include_plugins == []

        @pytest.mark.parametrize(
            ("mode", "exclude", "include", "plugin_id", "expected_mode", "expected_exclude", "expected_include"),
            [
                (_Mode.EXCLUDE, ["p-existing"], [], "p-new", _Mode.EXCLUDE, ["p-existing", "p-new"], []),
                (_Mode.EXCLUDE, ["existing"], [], "new-plugin", _Mode.EXCLUDE, ["existing", "new-plugin"], []),
                (_Mode.EXCLUDE, ["p1"], [], "p1", _Mode.EXCLUDE, ["p1"], []),
                (_Mode.EXCLUDE, ["same-plugin"], [], "same-plugin", _Mode.EXCLUDE, ["same-plugin"], []),
                (_Mode.PARTIAL, [], ["p1", "p2"], "p1", _Mode.PARTIAL, [], ["p2"]),
                (_Mode.ALL, [], [], "p1", _Mode.EXCLUDE, ["p1"], []),
                (_Mode.ALL, [], [], "excluded-plugin", _Mode.EXCLUDE, ["excluded-plugin"], []),
            ],
        )
        @pytest.mark.parametrize(
            "setting",
            [TenantPluginAutoUpgradeStrategySetting.FIX_ONLY, TenantPluginAutoUpgradeStrategySetting.LATEST],
        )
        def test_updates_the_lists_of_an_existing_strategy(
            self,
            sqlite_session: Session,
            setting: TenantPluginAutoUpgradeStrategySetting,
            mode: TenantPluginAutoUpgradeMode,
            exclude: list[str],
            include: list[str],
            plugin_id: str,
            expected_mode: TenantPluginAutoUpgradeMode,
            expected_exclude: list[str],
            expected_include: list[str],
        ) -> None:
            tenant_id = str(uuid4())
            existing = _strategy(
                tenant_id, setting=setting, mode=mode, exclude=list(exclude), include=list(include), upgrade_time=2700
            )
            sqlite_session.add(existing)
            sqlite_session.commit()

            result = PluginAutoUpgradeService.exclude_plugin(
                tenant_id, plugin_id, _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY, session=sqlite_session
            )

            assert result is True
            stored = _assert_only_committed_strategy(
                sqlite_session,
                _strategy(
                    tenant_id,
                    setting=setting,
                    mode=expected_mode,
                    exclude=expected_exclude,
                    include=expected_include,
                    upgrade_time=2700,
                ),
            )
            assert stored is existing

        def test_follows_changes_made_through_the_service(self, sqlite_session: Session) -> None:
            tenant_id = str(uuid4())
            category = _PLUGIN_AUTO_UPGRADE_SERVICE_PLUGIN_CATEGORY
            latest = TenantPluginAutoUpgradeStrategySetting.LATEST

            PluginAutoUpgradeService.change_strategy(
                tenant_id,
                TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
                0,
                _Mode.PARTIAL,
                [],
                ["p1", "p2"],
                category=category,
                session=sqlite_session,
            )
            PluginAutoUpgradeService.exclude_plugin(tenant_id, "p1", category, session=sqlite_session)
            stored = _assert_only_committed_strategy(
                sqlite_session, _strategy(tenant_id, mode=_Mode.PARTIAL, include=["p2"])
            )
            assert PluginAutoUpgradeService.get_strategy(tenant_id, category, session=sqlite_session) is stored

            PluginAutoUpgradeService.change_strategy(
                tenant_id, latest, 12, _Mode.ALL, [], [], category=category, session=sqlite_session
            )
            _assert_only_committed_strategy(
                sqlite_session, _strategy(tenant_id, setting=latest, mode=_Mode.ALL, upgrade_time=12)
            )
            assert PluginAutoUpgradeService.get_strategy(tenant_id, category, session=sqlite_session) is stored

            for plugin_id in ("p3", "p3", "p4"):
                PluginAutoUpgradeService.exclude_plugin(tenant_id, plugin_id, category, session=sqlite_session)
            _assert_only_committed_strategy(
                sqlite_session, _strategy(tenant_id, setting=latest, exclude=["p3", "p4"], upgrade_time=12)
            )
            assert PluginAutoUpgradeService.get_strategy(tenant_id, category, session=sqlite_session) is stored

    class TestBackfillStrategyCategories:
        def test_creates_default_missing_categories_without_fetching_daemon(
            self,
            sqlite_session_factory: sessionmaker[Session],
            sqlite_engine: Engine,
        ) -> None:
            tenant_id = str(uuid4())
            with sqlite_session_factory.begin() as session:
                session.add(_strategy(tenant_id))

            pool = sqlite_engine.pool
            assert isinstance(pool, QueuePool)
            daemon_calls = 0

            def fail_on_daemon_call(request: httpx.Request) -> httpx.Response:
                nonlocal daemon_calls
                daemon_calls += 1
                raise AssertionError(f"Unexpected daemon call: {request.url}")

            with httpx.Client(transport=httpx.MockTransport(fail_on_daemon_call)) as client:
                result = PluginAutoUpgradeService.backfill_strategy_categories(
                    tenant_id,
                    session_maker=sqlite_session_factory,
                    plugin_installer=PluginInstaller(httpx_client=client),
                )
            expected_time = PluginAutoUpgradeService.default_upgrade_time_of_day(tenant_id)

            assert result.created_count == len(TenantPluginAutoUpgradeCategory) - 1
            assert result.normalized is False
            assert daemon_calls == 0
            assert pool.checkedout() == 0

            with sqlite_session_factory() as session:
                strategies = {
                    strategy.category: strategy for strategy in session.scalars(select(TenantPluginAutoUpgradeStrategy))
                }
            assert len(strategies) == len(TenantPluginAutoUpgradeCategory)
            assert strategies[TenantPluginAutoUpgradeCategory.TOOL].upgrade_time_of_day == expected_time
            model_strategy = strategies[TenantPluginAutoUpgradeCategory.MODEL]
            assert model_strategy.strategy_setting == TenantPluginAutoUpgradeStrategySetting.LATEST
            assert model_strategy.upgrade_time_of_day == expected_time

        def test_default_upgrade_time_is_aligned_to_fifteen_minutes(self) -> None:
            default_time = PluginAutoUpgradeService.default_upgrade_time_of_day(str(uuid4()))
            assert default_time % (15 * 60) == 0
            assert 0 <= default_time < 24 * 60 * 60

        def test_creates_missing_categories_and_splits_known_plugins(
            self,
            sqlite_session_factory: sessionmaker[Session],
            sqlite_engine: Engine,
            caplog: pytest.LogCaptureFixture,
        ) -> None:
            tenant_id = str(uuid4())
            with sqlite_session_factory.begin() as session:
                session.add_all(
                    [
                        _strategy(
                            tenant_id,
                            exclude=["tool-plugin", "model-plugin", "unknown-plugin"],
                            include=["model-plugin", "tool-plugin"],
                        ),
                        _strategy(
                            tenant_id,
                            category=TenantPluginAutoUpgradeCategory.MODEL,
                            exclude=["tool-plugin", "model-plugin", "unknown-plugin"],
                            include=["model-plugin", "tool-plugin"],
                        ),
                    ]
                )

            pool = sqlite_engine.pool
            assert isinstance(pool, QueuePool)
            daemon_calls = 0

            with track_active_transactions(sqlite_engine) as active_transactions:

                def handler(_request: httpx.Request) -> httpx.Response:
                    nonlocal daemon_calls
                    assert pool.checkedout() == 0
                    assert active_transactions() == 0
                    daemon_calls += 1
                    return httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "message": "",
                            "data": {
                                "list": [
                                    build_daemon_plugin_payload(
                                        "tool-plugin",
                                        tenant_id=tenant_id,
                                        category=TenantPluginAutoUpgradeCategory.TOOL,
                                    ),
                                    build_daemon_plugin_payload(
                                        "model-plugin",
                                        tenant_id=tenant_id,
                                        category=TenantPluginAutoUpgradeCategory.MODEL,
                                    ),
                                ],
                                "total": 2,
                            },
                        },
                    )

                with (
                    httpx.Client(transport=httpx.MockTransport(handler)) as client,
                    caplog.at_level(logging.WARNING, logger=MODULE),
                ):
                    result = PluginAutoUpgradeService.backfill_strategy_categories(
                        tenant_id,
                        session_maker=sqlite_session_factory,
                        plugin_installer=PluginInstaller(httpx_client=client),
                    )
                assert active_transactions() == 0

            assert result.created_count == len(TenantPluginAutoUpgradeCategory) - 2
            assert result.normalized is True
            assert daemon_calls == 1
            assert pool.checkedout() == 0
            assert (
                "Skipped unknown plugin IDs while backfilling plugin auto-upgrade strategies: "
                f"tenant_id={tenant_id}, field=exclude_plugins, plugin_ids=['unknown-plugin']" in caplog.messages
            )

            with sqlite_session_factory() as session:
                strategies = {
                    strategy.category: strategy for strategy in session.scalars(select(TenantPluginAutoUpgradeStrategy))
                }
            assert len(strategies) == len(TenantPluginAutoUpgradeCategory)
            assert strategies[TenantPluginAutoUpgradeCategory.TOOL].exclude_plugins == ["tool-plugin"]
            assert strategies[TenantPluginAutoUpgradeCategory.TOOL].include_plugins == ["tool-plugin"]
            assert strategies[TenantPluginAutoUpgradeCategory.MODEL].exclude_plugins == ["model-plugin"]
            assert strategies[TenantPluginAutoUpgradeCategory.MODEL].include_plugins == ["model-plugin"]

        def test_retries_metadata_fetch_outside_session_when_lists_become_nonempty(
            self,
            sqlite_session_factory: sessionmaker[Session],
            sqlite_engine: Engine,
        ) -> None:
            tenant_id = str(uuid4())
            with sqlite_session_factory.begin() as session:
                session.add(_strategy(tenant_id))

            pool = sqlite_engine.pool
            assert isinstance(pool, QueuePool)
            mutation_events: list[str] = []
            daemon_calls = 0

            class _MutateAfterFirstCloseSession(Session):
                @override
                def close(self) -> None:
                    super().close()
                    if not mutation_events:
                        mutation_events.append("updated")
                        with sqlite_session_factory.begin() as update_session:
                            row = update_session.scalar(
                                select(TenantPluginAutoUpgradeStrategy).where(
                                    TenantPluginAutoUpgradeStrategy.tenant_id == tenant_id,
                                    TenantPluginAutoUpgradeStrategy.category == TenantPluginAutoUpgradeCategory.TOOL,
                                )
                            )
                            assert row is not None
                            row.exclude_plugins = ["tool-plugin"]

            class _MutateOnceSessionMaker(sessionmaker[Session]):
                @override
                def __call__(self, **local_kw: object) -> Session:
                    return _MutateAfterFirstCloseSession(bind=sqlite_engine, expire_on_commit=False)

            racing_session_maker = _MutateOnceSessionMaker(bind=sqlite_engine, expire_on_commit=False)

            with track_active_transactions(sqlite_engine) as active_transactions:

                def handler(_request: httpx.Request) -> httpx.Response:
                    nonlocal daemon_calls
                    assert pool.checkedout() == 0
                    assert active_transactions() == 0
                    daemon_calls += 1
                    return httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "message": "",
                            "data": {
                                "list": [
                                    build_daemon_plugin_payload(
                                        "tool-plugin",
                                        tenant_id=tenant_id,
                                        category=TenantPluginAutoUpgradeCategory.TOOL,
                                    ),
                                ],
                                "total": 1,
                            },
                        },
                    )

                with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                    result = PluginAutoUpgradeService.backfill_strategy_categories(
                        tenant_id,
                        session_maker=racing_session_maker,
                        plugin_installer=PluginInstaller(httpx_client=client),
                    )
                assert active_transactions() == 0

            assert mutation_events == ["updated"]
            assert daemon_calls == 1
            assert result.created_count == len(TenantPluginAutoUpgradeCategory) - 1
            assert result.normalized is True
            assert pool.checkedout() == 0

            with sqlite_session_factory() as session:
                strategies = {
                    strategy.category: strategy for strategy in session.scalars(select(TenantPluginAutoUpgradeStrategy))
                }
            assert len(strategies) == len(TenantPluginAutoUpgradeCategory)
            assert strategies[TenantPluginAutoUpgradeCategory.TOOL].exclude_plugins == ["tool-plugin"]
            for category, strategy in strategies.items():
                if category != TenantPluginAutoUpgradeCategory.TOOL:
                    assert strategy.exclude_plugins == []


"""SQLite-backed coverage for plugin permissions."""


class TestPluginLifecycleSqliteCases:
    @staticmethod
    @pytest.fixture
    def tenant(sqlite_session: Session) -> str:
        tenant = Tenant(name="plugin_unit_tenant")
        sqlite_session.add(tenant)
        sqlite_session.commit()
        return tenant.id

    class TestPluginPermissionLifecycle:
        def test_get_returns_none_for_new_tenant(self, tenant: str, sqlite_session: Session) -> None:
            assert PluginPermissionService.get_permission(tenant, session=sqlite_session) is None

        def test_change_creates_row(self, tenant: str, sqlite_session: Session) -> None:
            result = PluginPermissionService.change_permission(
                tenant,
                TenantPluginInstallPermission.ADMINS,
                TenantPluginDebugPermission.EVERYONE,
                session=sqlite_session,
            )
            assert result is True

            perm = PluginPermissionService.get_permission(tenant, session=sqlite_session)
            assert perm is not None
            assert perm.install_permission == TenantPluginInstallPermission.ADMINS
            assert perm.debug_permission == TenantPluginDebugPermission.EVERYONE

        def test_change_updates_existing_row(self, tenant: str, sqlite_session: Session) -> None:
            PluginPermissionService.change_permission(
                tenant,
                TenantPluginInstallPermission.ADMINS,
                TenantPluginDebugPermission.NOBODY,
                session=sqlite_session,
            )
            PluginPermissionService.change_permission(
                tenant,
                TenantPluginInstallPermission.EVERYONE,
                TenantPluginDebugPermission.ADMINS,
                session=sqlite_session,
            )
            perm = PluginPermissionService.get_permission(tenant, session=sqlite_session)
            assert perm is not None
            assert perm.install_permission == TenantPluginInstallPermission.EVERYONE
            assert perm.debug_permission == TenantPluginDebugPermission.ADMINS

            count = sqlite_session.scalar(
                select(func.count())
                .select_from(TenantPluginPermission)
                .where(TenantPluginPermission.tenant_id == tenant)
            )
            assert count == 1

        def test_permissions_stay_separate_between_tenants(self, tenant: str, sqlite_session: Session) -> None:
            other_tenant = str(uuid4())
            PluginPermissionService.change_permission(
                tenant,
                TenantPluginInstallPermission.ADMINS,
                TenantPluginDebugPermission.NOBODY,
                session=sqlite_session,
            )
            PluginPermissionService.change_permission(
                other_tenant,
                TenantPluginInstallPermission.EVERYONE,
                TenantPluginDebugPermission.ADMINS,
                session=sqlite_session,
            )
            sqlite_session.rollback()

            saved = PluginPermissionService.get_permission(tenant, session=sqlite_session)
            other_saved = PluginPermissionService.get_permission(other_tenant, session=sqlite_session)

            assert saved is not None
            assert saved.install_permission == TenantPluginInstallPermission.ADMINS
            assert saved.debug_permission == TenantPluginDebugPermission.NOBODY
            assert other_saved is not None
            assert other_saved.install_permission == TenantPluginInstallPermission.EVERYONE
            assert other_saved.debug_permission == TenantPluginDebugPermission.ADMINS
            assert PluginPermissionService.get_permission(str(uuid4()), session=sqlite_session) is None
