"""Cloud deletion backfill through the real App and Agent write transactions."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.app_quota_repository import count_available_app_slots, set_app_quota_status
from services.app.console_gateway import AppLifecycleGateway
from services.app.console_service import ConsoleAppNotFoundError
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.errors.app import AppQuotaCheckError
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_tenant

TENANT = "tenant-1"
ACTOR = RequestContext("request", None, "editor", TENANT)


@pytest.fixture
def gateway(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> AppLifecycleGateway:
    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    _billing(monkeypatch, limit=2)
    return AppLifecycleGateway(
        session_factory=sqlite_session_factory,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )


def _billing(monkeypatch: pytest.MonkeyPatch, *, limit: int) -> None:
    # Billing usage deliberately disagrees with the database.
    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(limit=limit, size=99)),
    )


def _agent(name: str, status: AgentStatus = AgentStatus.DISABLED) -> Agent:
    return Agent(
        id=name, name=name, tenant_id=TENANT, scope=AgentScope.ROSTER, source=AgentSource.ROSTER, status=status
    )


# spec: agent-v2-lifecycle/restore-across-resource-kinds
def test_delete_uses_one_pool_and_does_not_reorder_survivors(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session]
) -> None:
    edited = datetime(2026, 1, 15) - timedelta(days=5)
    winner = _agent("unbacked")
    winner.updated_at = edited
    winner.last_run_at = edited + timedelta(days=1)
    winner.active_config_is_published = True
    other = make_app(app_id="legacy", mode=AppMode.AGENT_CHAT, status=AppStatus.DISABLED)
    other.last_run_at = edited
    external = _agent("external")
    external.agent_kind = AgentKind.EXTERNAL_A2A
    inline = _agent("inline")
    inline.scope = AgentScope.WORKFLOW_ONLY
    active_external = _agent("active-external", AgentStatus.ACTIVE)
    active_external.agent_kind = AgentKind.EXTERNAL_A2A
    excluded = [
        external,
        inline,
        _agent("archived", AgentStatus.ARCHIVED),
        make_app(app_id="foreign", tenant_id="other", status=AppStatus.DISABLED),
        make_app(app_id="runtime", mode=AppMode.AGENT, status=AppStatus.DISABLED),
        make_app(app_id="universal", is_universal=True, status=AppStatus.DISABLED),
    ]
    for resource in excluded:
        resource.last_run_at = datetime(2026, 1, 15)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=TENANT),
                make_app(app_id="delete", mode=AppMode.WORKFLOW),
                _agent("keep", AgentStatus.ACTIVE),
                winner,
                other,
                active_external,
                *excluded,
            ]
        )
        assert count_available_app_slots(session, tenant_id=TENANT) == 2

    gateway.delete(ACTOR, "delete")
    with pytest.raises(ConsoleAppNotFoundError):
        gateway.delete(ACTOR, "delete")
    with sqlite_session_factory() as session:
        assert session.get(App, "delete") is None
        assert session.get_one(Agent, "keep").status == AgentStatus.ACTIVE
        restored = session.get_one(Agent, winner.id)
        assert restored.status == AgentStatus.ACTIVE
        assert restored.updated_at == edited
        assert restored.active_config_is_published
        assert restored.app_id is None
        assert restored.backing_app_id is None
        assert session.get_one(App, other.id).status == AppStatus.DISABLED
        assert count_available_app_slots(session, tenant_id=TENANT) == 2
        for resource in excluded:
            assert session.get_one(type(resource), resource.id).status == resource.status


def test_ranking_ties_and_status_only_restoration(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _billing(monkeypatch, limit=12)
    base = datetime(2026, 1, 15) - timedelta(days=10)
    newer = base + timedelta(days=1)
    first = _agent("same")
    legacy = make_app(
        app_id="same",
        mode=AppMode.AGENT_CHAT,
        status=AppStatus.DISABLED,
        maintainer="owner",
        enable_api=False,
        enable_site=True,
        is_public=True,
        workflow_id="version",
    )
    later_id = _agent("zzz")
    older_creation = _agent("aaa")
    older_edit = _agent("bbb")
    never_run = _agent("ccc")
    ordered = [first, legacy, later_id, older_creation, older_edit, never_run]
    for resource in ordered:
        resource.last_run_at = newer
        resource.created_at = newer
        resource.updated_at = newer
    older_creation.created_at = base
    older_edit.updated_at = base
    never_run.last_run_at = None
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [make_tenant(tenant_id=TENANT), *ordered, *(make_app(app_id=str(i)) for i in range(len(ordered)))]
        )

    for i, expected in enumerate(ordered):
        gateway.delete(ACTOR, str(i))
        with sqlite_session_factory() as session:
            row = session.get_one(type(expected), expected.id)
            assert row.status == (AppStatus.NORMAL if isinstance(row, App) else AgentStatus.ACTIVE)
            assert row.updated_at == expected.updated_at
            assert count_available_app_slots(session, tenant_id=TENANT) == len(ordered)
    with sqlite_session_factory.begin() as session:
        restored = session.get_one(App, legacy.id)
        assert restored.maintainer == "owner"
        assert restored.workflow_id == "version"
        assert restored.enable_site
        assert not restored.enable_api
        assert restored.is_public
        assert not set_app_quota_status(session, tenant_id=TENANT, app_id=restored.id, status=AppStatus.NORMAL)


@pytest.mark.parametrize(
    ("target", "limit", "expected"),
    [
        (make_app(status=AppStatus.DISABLED), 2, AppStatus.DISABLED),
        (make_app(is_universal=True), 2, AppStatus.DISABLED),
        (make_app(mode=AppMode.AGENT), 2, AppStatus.DISABLED),
        (make_app(), 1, AppStatus.DISABLED),
        (make_app(), 2, AppStatus.NORMAL),
        (make_app(), 0, AppStatus.NORMAL),
        (make_app(), -1, AppStatus.NORMAL),
    ],
)
# spec: agent-v2-lifecycle/do-not-replace-an-ineligible-deletion
def test_only_released_available_slots_with_room_are_replaced(
    gateway: AppLifecycleGateway,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    target: App,
    limit: int,
    expected: AppStatus,
) -> None:
    _billing(monkeypatch, limit=limit)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=TENANT),
                target,
                make_app(app_id="keep"),
                make_app(app_id="next", status=AppStatus.DISABLED),
            ]
        )
    gateway.delete(ACTOR, target.id)
    with sqlite_session_factory() as session:
        assert session.get(App, target.id) is None
        assert session.get_one(App, "next").status == expected


def test_non_cloud_and_compensation_do_not_backfill(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [make_tenant(tenant_id=TENANT), make_app(app_id="first"), make_app(app_id="second"), _agent("next")]
        )
    with config_overrides_context(DEPLOYMENT_EDITION="COMMUNITY"):
        gateway.delete(ACTOR, "first")
    gateway.delete(ACTOR, "second", backfill=False)
    with sqlite_session_factory() as session:
        assert session.get_one(Agent, "next").status == AgentStatus.DISABLED


# spec: agent-v2-lifecycle/restoration-fails
def test_failed_restoration_rolls_back_deletion(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([make_tenant(tenant_id=TENANT), make_app(app_id="target"), _agent("next")])
        session.execute(
            text(
                "CREATE TRIGGER reject BEFORE UPDATE OF status ON agents "
                "BEGIN SELECT RAISE(ABORT, 'restore failed'); END"
            )
        )
    with pytest.raises(IntegrityError, match="restore failed"):
        gateway.delete(ACTOR, "target")
    with sqlite_session_factory() as session:
        assert session.get_one(App, "target").status == AppStatus.NORMAL
        assert session.get_one(Agent, "next").status == AgentStatus.DISABLED


@pytest.mark.parametrize("same_target", [True, False])
def test_concurrent_deletions_replace_each_released_slot_once(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session], same_target: bool
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [make_tenant(tenant_id=TENANT), make_app(app_id="a"), make_app(app_id="b"), _agent("one"), _agent("two")]
        )
    barrier = Barrier(2)

    def delete(app_id: str) -> bool:
        barrier.wait(timeout=5)
        try:
            gateway.delete(ACTOR, app_id)
        except ConsoleAppNotFoundError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        deleted = sum(pool.map(delete, ["a", "a" if same_target else "b"]))
    assert deleted == (1 if same_target else 2)
    with sqlite_session_factory() as session:
        assert len(session.scalars(select(Agent.id).where(Agent.status == AgentStatus.ACTIVE)).all()) == deleted


# spec: agent-v2-lifecycle/unknown-capacity-during-deletion
def test_lookup_failure_cannot_partially_delete(
    gateway: AppLifecycleGateway, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Billing unavailable")

    monkeypatch.setattr(FeatureService, "get_features", unavailable)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=TENANT),
                make_app(app_id="target"),
                make_app(app_id="exempt", is_universal=True),
                make_app(app_id="disabled", status=AppStatus.DISABLED),
            ]
        )
    gateway.delete(ACTOR, "exempt")
    with pytest.raises(AppQuotaCheckError):
        gateway.delete(ACTOR, "target")
    with sqlite_session_factory() as session:
        assert session.get_one(App, "target").status == AppStatus.NORMAL
        assert session.get_one(App, "disabled").status == AppStatus.DISABLED
    gateway.delete(ACTOR, "disabled")
    gateway.delete(ACTOR, "target")
    with sqlite_session_factory() as session:
        assert session.scalar(select(App.id).where(App.tenant_id == TENANT)) is None
