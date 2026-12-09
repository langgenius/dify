"""Exercise the primary-database transaction, not mocked status writers."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from domain.app_quota import AppQuotaAllowance
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.app_quota import AppQuotaTransition
from models.enums import AppStatus
from models.model import App, AppMode
from repositories import app_quota_repository
from repositories.app import quota_transition_repository
from repositories.app.quota_transition_repository import AppQuotaTransitionRepository
from repositories.app_quota_repository import admit_app_quota_growth, count_app_quota_resources
from services.app.quota_transition import (
    AppQuotaTransitionService,
    CapacityChange,
    CapacityResult,
    ChangeConflictError,
    ChangeOutcome,
)
from services.app_quota_service import AppQuotaService
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.errors.base import NoPermissionError
from services.feature_service import FeatureService
from tests.helpers.unit.model_factories import make_app, make_tenant

AT = datetime(2026, 12, 1, 12)


def _id(i: int) -> str:
    return str(UUID(int=i))


def _agent(
    tenant: str,
    n: int,
    *,
    scope: AgentScope = AgentScope.ROSTER,
    backing_app_id: str | None = None,
    agent_kind: AgentKind = AgentKind.DIFY_AGENT,
    status: AgentStatus = AgentStatus.ACTIVE,
) -> Agent:
    return Agent(
        id=_id(n),
        tenant_id=tenant,
        name=f"agent-{n}",
        scope=scope,
        source=AgentSource.ROSTER,
        agent_kind=agent_kind,
        backing_app_id=backing_app_id,
        status=status,
    )


def _seed(factory: sessionmaker[Session]) -> CapacityChange:
    tenant, other = str(uuid4()), str(uuid4())
    kept = make_app(app_id=_id(11), tenant_id=tenant, mode=AppMode.WORKFLOW)
    runner = _agent(tenant, 12)
    loser = make_app(app_id=_id(13), tenant_id=tenant, mode=AppMode.AGENT_CHAT)
    backing = make_app(app_id=_id(14), tenant_id=tenant, mode=AppMode.AGENT)
    backed = _agent(tenant, 15, backing_app_id=backing.id)
    external = _agent(tenant, 16, agent_kind=AgentKind.EXTERNAL_A2A)
    # The three never-run rows have identical edit and create times, so id 13 wins slot three.
    for row in (kept, runner, loser, backed, external):
        row.created_at = AT
        row.updated_at = AT
    kept.last_run_at = AT - timedelta(days=2)
    runner.last_run_at = AT - timedelta(days=1)
    with factory.begin() as s:
        s.add_all(
            [
                make_tenant(tenant_id=tenant),
                make_tenant(tenant_id=other),
                kept,
                runner,
                loser,
                backing,
                backed,
                external,
                _agent(tenant, 17, scope=AgentScope.WORKFLOW_ONLY),
                _agent(tenant, 18, status=AgentStatus.ARCHIVED),
                make_app(app_id=_id(19), tenant_id=tenant, is_universal=True),
                make_app(app_id=_id(20), tenant_id=other),
                make_app(app_id=_id(21), tenant_id=tenant, status=AppStatus.DISABLED),
            ]
        )
    return CapacityChange(tenant, str(uuid4()), 5, AT, 2, True)


def test_shared_pool_and_replay_after_confirmation(sqlite_session_factory: sessionmaker[Session]) -> None:
    factory = sqlite_session_factory
    c = _seed(factory)
    repo = AppQuotaTransitionRepository(factory)
    preview = repo.reconcile(replace(c, target_limit=3), preview=True)
    assert (preview.disabled_apps, preview.disabled_agents, preview.adjustment_deadline) == (0, 2, None)
    with factory() as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(AppQuotaTransition)) == 0
        assert s.get_one(Agent, _id(16)).status == AgentStatus.ACTIVE
    result = repo.reconcile(c, preview=False)
    assert (result.disabled_apps, result.disabled_agents, result.adjustment_deadline) == (1, 2, AT + timedelta(days=7))
    with factory.begin() as s:
        assert count_app_quota_resources(s, tenant_id=c.tenant_id) == 6
        apps = {a.id: a for a in s.scalars(sa.select(App))}
        agents = {a.id: a for a in s.scalars(sa.select(Agent))}
        assert {k for k, a in apps.items() if a.status == AppStatus.DISABLED} == {_id(13), _id(21)}
        assert {k for k, a in agents.items() if a.status == AgentStatus.DISABLED} == {_id(15), _id(16)}
        assert agents[_id(18)].status == AgentStatus.ARCHIVED
        assert apps[_id(13)].updated_at == agents[_id(15)].updated_at == AT
        assert apps[_id(13)].enable_site
        assert apps[_id(13)].enable_api
        assert agents[_id(15)].backing_app_id == _id(14)
        assert agents[_id(15)].archived_at is None
        # Stand in for the future confirmed selection, sharing this transaction boundary.
        s.get_one(AppQuotaTransition, (c.tenant_id, c.transition_id)).confirmed_at = AT + timedelta(days=6)
        apps[_id(11)].status, apps[_id(13)].status = AppStatus.DISABLED, AppStatus.NORMAL
    eighth_day = AppQuotaTransitionService(repo, lambda: True, lambda: True, lambda: AT + timedelta(days=8))
    assert eighth_day.reconcile(c, preview=False) == result
    with factory() as s:
        assert s.get_one(App, _id(13)).status == AppStatus.NORMAL
        assert s.get_one(AppQuotaTransition, (c.tenant_id, c.transition_id)).confirmed_at == AT + timedelta(days=6)
    with pytest.raises(ChangeConflictError):
        repo.reconcile(replace(c, target_limit=4), preview=False)


def test_edit_then_creation_time_break_never_run_ties(sqlite_session_factory: sessionmaker[Session]) -> None:
    c = _seed(sqlite_session_factory)
    with sqlite_session_factory.begin() as s:
        # The ordinary App has the newest creation time but was edited before either Agent.
        s.execute(sa.update(App).where(App.id == _id(13)).values(created_at=AT, updated_at=AT))
        s.execute(sa.update(Agent).where(Agent.id.in_([_id(15), _id(16)])).values(updated_at=AT + timedelta(days=1)))
        s.execute(
            sa.update(Agent)
            .where(Agent.id == _id(15))
            .values(created_at=AT - timedelta(days=2), updated_at=Agent.updated_at)
        )
        s.execute(
            sa.update(Agent)
            .where(Agent.id == _id(16))
            .values(created_at=AT - timedelta(days=1), updated_at=Agent.updated_at)
        )
    result = AppQuotaTransitionRepository(sqlite_session_factory).reconcile(replace(c, target_limit=3), preview=False)
    assert (result.disabled_apps, result.disabled_agents) == (1, 1)
    with sqlite_session_factory() as s:
        assert s.scalar(sa.select(Agent.status).where(Agent.id == _id(16))) == AgentStatus.ACTIVE


def test_concurrent_delivery_and_supersession(sqlite_session_factory: sessionmaker[Session]) -> None:
    factory = sqlite_session_factory
    c = _seed(factory)
    repo = AppQuotaTransitionRepository(factory)
    barrier = Barrier(2)

    def apply(_: int) -> CapacityResult:
        barrier.wait(timeout=5)
        return repo.reconcile(c, preview=False)

    with ThreadPoolExecutor(2) as workers:
        first, second = workers.map(apply, range(2))
    assert first == second
    assert first.disabled_apps + first.disabled_agents == 3
    larger = replace(c, transition_id=str(uuid4()), revision=7, target_limit=10, disable_excess=False)
    assert repo.reconcile(larger, preview=False).adjustment_deadline is None
    old = replace(c, transition_id=str(uuid4()), revision=6, target_limit=1)
    assert repo.reconcile(old, preview=False).outcome == ChangeOutcome.SUPERSEDED
    with factory() as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(AppQuotaTransition)) == 2
        assert s.get_one(Agent, _id(12)).status == AgentStatus.ACTIVE


def test_admission_rechecks_even_an_unlimited_allowance(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = _seed(sqlite_session_factory)
    config_overrides(DEPLOYMENT_EDITION="CLOUD", ENABLE_APP_QUOTA_DOWNGRADE_WRITES=True)
    monkeypatch.setattr(
        FeatureService, "get_features", lambda *_a, **_kw: FeatureModel(apps=LimitationModel(size=6, limit=0))
    )
    allowance = AppQuotaService.resolve_quota(c.tenant_id)
    assert allowance == AppQuotaAllowance(None, guard_transitions=True)
    repo = AppQuotaTransitionRepository(sqlite_session_factory)
    # No rows need disabling at the exact limit, but the transaction still fences stale admissions.
    assert repo.reconcile(replace(c, target_limit=6), preview=False).adjustment_deadline is None
    with sqlite_session_factory.begin() as s, pytest.raises(NoPermissionError):
        admit_app_quota_growth(s, tenant_id=c.tenant_id, quota=allowance)
    repo.reconcile(
        replace(c, transition_id=str(uuid4()), revision=6, target_limit=None, disable_excess=False), preview=False
    )
    with sqlite_session_factory.begin() as s:
        admit_app_quota_growth(s, tenant_id=c.tenant_id, quota=allowance)


@pytest.mark.parametrize("create_first", [True, False])
def test_creation_and_downgrade_serialize_with_stale_unlimited_quota(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, create_first: bool
) -> None:
    c = _seed(sqlite_session_factory)
    stale = AppQuotaAllowance(None, guard_transitions=True)
    first_locked, second_waiting = Event(), Event()
    real_lock = app_quota_repository.lock_tenant_app_quota

    def racing_lock(first: bool) -> Callable[..., bool]:
        def lock(session: Session, *, tenant_id: str) -> bool:
            if first:
                locked = real_lock(session, tenant_id=tenant_id)
                first_locked.set()
                assert second_waiting.wait(5)
                return locked
            assert first_locked.wait(5)
            second_waiting.set()
            return real_lock(session, tenant_id=tenant_id)

        return lock

    monkeypatch.setattr(app_quota_repository, "lock_tenant_app_quota", racing_lock(create_first))
    monkeypatch.setattr(quota_transition_repository, "lock_tenant_app_quota", racing_lock(not create_first))

    def create() -> bool:
        try:
            with sqlite_session_factory.begin() as s:
                app_quota_repository.create_app_record(
                    s,
                    tenant_id=c.tenant_id,
                    app_id=_id(99),
                    name="racing-app",
                    mode=AppMode.WORKFLOW,
                    enable_api=True,
                    enable_site=True,
                    quota=stale,
                )
        except NoPermissionError:
            return False
        return True

    with ThreadPoolExecutor(2) as workers:
        created = workers.submit(create)
        applied = workers.submit(AppQuotaTransitionRepository(sqlite_session_factory).reconcile, c, preview=False)
        assert applied.result(timeout=10).disabled_apps == (2 if create_first else 1)
        assert created.result(timeout=10) is create_first
    with sqlite_session_factory() as s:
        assert s.scalar(sa.select(App.status).where(App.id == _id(99))) == (
            AppStatus.DISABLED if create_first else None
        )


def test_rollback_cannot_publish_partial_disablements(sqlite_session_factory: sessionmaker[Session]) -> None:
    c = _seed(sqlite_session_factory)
    with sqlite_session_factory.begin() as s:
        s.execute(
            sa.text(
                "CREATE TRIGGER fail_receipt BEFORE INSERT ON app_quota_transitions "
                "BEGIN SELECT RAISE(ABORT, 'failed receipt'); END"
            )
        )
    repo = AppQuotaTransitionRepository(sqlite_session_factory)
    with pytest.raises(IntegrityError, match="failed receipt"):
        repo.reconcile(c, preview=False)
    with sqlite_session_factory.begin() as s:
        assert s.get_one(App, _id(13)).status == AppStatus.NORMAL
        assert s.get_one(Agent, _id(16)).status == AgentStatus.ACTIVE
        s.execute(sa.text("DROP TRIGGER fail_receipt"))
    assert repo.reconcile(c, preview=False).disabled_agents == 2
