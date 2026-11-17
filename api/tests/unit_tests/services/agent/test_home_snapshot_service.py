from contextlib import nullcontext

import pytest
from pytest_mock import MockerFixture
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from models.agent import (
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentHomeSnapshot,
    AgentWorkingResourceStatus,
)
from models.agent_config_entities import AgentSoulConfig
from services.agent.home_snapshot_service import AgentHomeSnapshotService
from tests.helpers.unit.config_override import apply_config_overrides


def _build_draft(*, home_snapshot_id: str | None = "home-old") -> AgentConfigDraft:
    return AgentConfigDraft(
        id="build-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        account_id="account-1",
        draft_owner_key="account-1",
        home_snapshot_id=home_snapshot_id,
        agent_workspace_binding_id="binding-1",
        config_snapshot=AgentSoulConfig(),
    )


def test_home_snapshot_client_outlasts_the_gateway_snapshot_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, AGENT_BACKEND_BASE_URL="http://agent.example")

    client = AgentHomeSnapshotService._client()

    assert client._timeout == 45.0


def test_home_snapshot_collection_database_failure_propagates(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory() as session:
        session.execute(text(f"DROP TABLE {AgentHomeSnapshot.__tablename__}"))
        session.commit()
    monkeypatch.setattr(
        "services.agent.home_snapshot_service.session_factory.create_session",
        sqlite_session_factory,
    )

    with pytest.raises(OperationalError, match="no such table"):
        AgentHomeSnapshotService.collect_retired_home_snapshot(
            tenant_id="tenant-1",
            home_snapshot_id="home-1",
        )


@pytest.mark.parametrize("snapshot_state", ["missing", "active"])
def test_home_snapshot_collection_non_retired_target_is_idempotent_noop(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    sqlite_session_factory: sessionmaker[Session],
    snapshot_state: str,
) -> None:
    if snapshot_state == "active":
        with sqlite_session_factory() as session:
            session.add(
                AgentHomeSnapshot(
                    id="home-1",
                    tenant_id="tenant-1",
                    agent_id="agent-1",
                    snapshot_ref="snapshot-ref-1",
                    status=AgentWorkingResourceStatus.ACTIVE,
                )
            )
            session.commit()
    monkeypatch.setattr(
        "services.agent.home_snapshot_service.session_factory.create_session",
        sqlite_session_factory,
    )
    delete_spy = mocker.spy(AgentHomeSnapshotService, "delete")

    AgentHomeSnapshotService.collect_retired_home_snapshot(
        tenant_id="tenant-1",
        home_snapshot_id="home-1",
    )

    delete_spy.assert_not_called()
    with sqlite_session_factory() as session:
        rows = session.scalars(select(AgentHomeSnapshot).where(AgentHomeSnapshot.id == "home-1")).all()
        if snapshot_state == "active":
            assert [row.status for row in rows] == [AgentWorkingResourceStatus.ACTIVE]
            assert rows[0].retired_at is None
        else:
            assert rows == []


def test_home_snapshot_collection_backend_failure_propagates_and_preserves_retired_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    snapshot = AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        snapshot_ref="snapshot-ref-1",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    with sqlite_session_factory() as session:
        session.add(snapshot)
        session.commit()
    error = RuntimeError("Agent backend unavailable")

    class _FailingClient:
        def delete_home_snapshot_sync(self, snapshot_ref: str) -> None:
            del snapshot_ref
            raise error

    monkeypatch.setattr(
        "services.agent.home_snapshot_service.session_factory.create_session",
        sqlite_session_factory,
    )
    monkeypatch.setattr(AgentHomeSnapshotService, "_client", lambda: nullcontext(_FailingClient()))
    delete_spy = mocker.spy(AgentHomeSnapshotService, "delete")

    with pytest.raises(RuntimeError) as exc_info:
        AgentHomeSnapshotService.collect_retired_home_snapshot(
            tenant_id="tenant-1",
            home_snapshot_id=snapshot.id,
        )

    assert exc_info.value is error
    delete_spy.assert_called_once_with(snapshot_ref=snapshot.snapshot_ref)
    with sqlite_session_factory() as session:
        stored_snapshot = session.get(AgentHomeSnapshot, snapshot.id)
        assert stored_snapshot is not None
        assert stored_snapshot.status is AgentWorkingResourceStatus.RETIRED


def test_home_snapshot_collection_ignores_config_references(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    snapshot = AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        snapshot_ref="snapshot-ref-1",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    draft = _build_draft(home_snapshot_id=snapshot.id)
    config_snapshot = AgentConfigSnapshot(
        id="config-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        home_snapshot_id=snapshot.id,
        config_snapshot=AgentSoulConfig(),
    )
    with sqlite_session_factory() as session:
        session.add_all([snapshot, draft, config_snapshot])
        session.commit()

    class _Client:
        def delete_home_snapshot_sync(self, snapshot_ref: str) -> None:
            del snapshot_ref

    monkeypatch.setattr(
        "services.agent.home_snapshot_service.session_factory.create_session",
        sqlite_session_factory,
    )
    monkeypatch.setattr(AgentHomeSnapshotService, "_client", lambda: nullcontext(_Client()))
    delete_spy = mocker.spy(AgentHomeSnapshotService, "delete")

    AgentHomeSnapshotService.collect_retired_home_snapshot(
        tenant_id="tenant-1",
        home_snapshot_id=snapshot.id,
    )

    delete_spy.assert_called_once_with(snapshot_ref=snapshot.snapshot_ref)
    with sqlite_session_factory() as session:
        assert session.get(AgentHomeSnapshot, snapshot.id) is None
        assert session.get(AgentConfigDraft, draft.id) is not None
        assert session.get(AgentConfigSnapshot, config_snapshot.id) is not None


def test_home_snapshot_collection_final_delete_failure_propagates(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    snapshot = AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        snapshot_ref="snapshot-ref-1",
        status=AgentWorkingResourceStatus.RETIRED,
    )
    with sqlite_session_factory() as session:
        session.add(snapshot)
        session.commit()

    def _block_home_snapshot_delete(mapper: object, connection: object, target: object) -> None:
        del mapper, connection
        if isinstance(target, AgentHomeSnapshot):
            raise IntegrityError("home snapshot delete blocked", params=None, orig=Exception())

    event.listen(AgentHomeSnapshot, "before_delete", _block_home_snapshot_delete)

    class _Client:
        def delete_home_snapshot_sync(self, snapshot_ref: str) -> None:
            del snapshot_ref

    monkeypatch.setattr(
        "services.agent.home_snapshot_service.session_factory.create_session",
        sqlite_session_factory,
    )
    monkeypatch.setattr(AgentHomeSnapshotService, "_client", lambda: nullcontext(_Client()))
    delete_spy = mocker.spy(AgentHomeSnapshotService, "delete")

    try:
        with pytest.raises(IntegrityError, match="home snapshot delete blocked"):
            AgentHomeSnapshotService.collect_retired_home_snapshot(
                tenant_id="tenant-1",
                home_snapshot_id="home-1",
            )
    finally:
        event.remove(AgentHomeSnapshot, "before_delete", _block_home_snapshot_delete)

    delete_spy.assert_called_once_with(snapshot_ref="snapshot-ref-1")
    with sqlite_session_factory() as session:
        assert session.scalar(select(AgentHomeSnapshot).where(AgentHomeSnapshot.id == "home-1")) is not None


def test_home_snapshot_service_delete_delegates_to_backend_client(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    class _Client:
        def delete_home_snapshot_sync(self, snapshot_ref: str) -> None:
            del snapshot_ref

    client = _Client()
    client_spy = mocker.spy(client, "delete_home_snapshot_sync")
    monkeypatch.setattr(AgentHomeSnapshotService, "_client", lambda: nullcontext(client))

    AgentHomeSnapshotService.delete(snapshot_ref="snapshot-ref-test")

    client_spy.assert_called_once_with("snapshot-ref-test")
