from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import pytest
from dify_agent.client import DifyAgentHTTPError
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from models.agent import (
    Agent,
    AgentHomeSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
)
from services.agent.resource_collection_service import AgentResourceCollectionService
from services.agent.resource_collection_store import AgentResourceCollectionError
from tasks.collect_agent_resources_task import (
    collect_agent_resources,
    enqueue_agent_resource_collection,
)
from tests.unit_tests.services.agent.test_resource_collection_service import (
    _CleanupBackend,
    _serve_collection_backend,
    _snapshot,
)
from tests.unit_tests.services.agent.test_workspace_service import _binding, _workspace


@runtime_checkable
class _TaskWithQueue(Protocol):
    queue: str


@dataclass(frozen=True)
class _Services:
    agent_resource_collection: AgentResourceCollectionService


@pytest.fixture
def collection(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> Iterator[_CleanupBackend]:
    """Install the real collection service with an archived Agent and retired resources."""
    retired = AgentWorkingResourceStatus.RETIRED
    sqlite_session.add_all(
        [
            Agent(
                id="agent-1",
                tenant_id="tenant-1",
                name="Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                status=AgentStatus.ARCHIVED,
            ),
            _workspace(status=retired),
            _workspace(workspace_id="active-workspace", owner_scope_key="binding"),
            _binding(binding_id="workspace-anchor", status=retired),
            _binding(workspace_id="active-workspace", status=retired),
            _snapshot(),
        ]
    )
    sqlite_session.commit()
    app = Flask(__name__)
    with _serve_collection_backend(sqlite_session_factory) as (collector, backend), app.app_context():
        app.extensions["application_services"] = _Services(agent_resource_collection=collector)
        yield backend


def test_collection_task_uses_retention_queue() -> None:
    assert isinstance(collect_agent_resources, _TaskWithQueue)
    assert collect_agent_resources.queue == "retention"


def test_enqueue_deduplicates_ids_and_skips_empty_input(monkeypatch: pytest.MonkeyPatch) -> None:
    delay_calls: list[dict[str, object]] = []

    def delay(**kwargs: object) -> None:
        delay_calls.append(kwargs)

    monkeypatch.setattr(collect_agent_resources, "delay", delay)

    enqueue_agent_resource_collection(tenant_id="tenant-1")
    enqueue_agent_resource_collection(
        tenant_id="tenant-1",
        binding_ids=["binding-2", "binding-1", "binding-2"],
        workspace_ids=["workspace-1"],
        purge_agent_ids=["agent-2", "", "agent-1", "agent-2"],
    )

    assert delay_calls == [
        {
            "tenant_id": "tenant-1",
            "binding_ids": ["binding-1", "binding-2"],
            "workspace_ids": ["workspace-1"],
            "home_snapshot_ids": [],
            "purge_agent_ids": ["agent-1", "agent-2"],
        }
    ]


def test_collection_runs_in_workspace_binding_snapshot_order(
    collection: _CleanupBackend, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Purge the Agent after every backend operation while preserving their order."""

    def assert_not_purged() -> None:
        with sqlite_session_factory() as session:
            assert session.get(Agent, "agent-1") is not None

    collection.before_delete = assert_not_purged
    collect_agent_resources.run(
        tenant_id="tenant-1",
        workspace_ids=["workspace-1"],
        binding_ids=["binding-1"],
        home_snapshot_ids=["home-1"],
        purge_agent_ids=["agent-1"],
    )

    assert collection.requests == ["workspace-anchor-ref", "binding-1-ref", "snapshot-ref-1"]
    with sqlite_session_factory() as session:
        assert session.get(Agent, "agent-1") is None


def test_collection_failure_propagates_after_attempting_remaining_resources(
    collection: _CleanupBackend, sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Retain failed resources and still delete later snapshots before reporting the batch failure."""
    collection.failing_refs.update({"workspace-anchor-ref", "snapshot-ref-1"})
    with sqlite_session_factory.begin() as session:
        session.add(
            AgentHomeSnapshot(
                id="home-2",
                tenant_id="tenant-1",
                agent_id="agent-1",
                snapshot_ref="snapshot-ref-2",
                status=AgentWorkingResourceStatus.RETIRED,
            )
        )

    with pytest.raises(AgentResourceCollectionError) as exc_info:
        collect_agent_resources.run(
            tenant_id="tenant-1",
            workspace_ids=["workspace-1"],
            binding_ids=["binding-1"],
            home_snapshot_ids=["home-1", "home-2"],
            purge_agent_ids=["agent-1"],
        )

    error = exc_info.value.__cause__
    assert isinstance(error, DifyAgentHTTPError)
    assert error.status_code == 503
    assert str(exc_info.value) == (
        "Failed to collect 2 retired Agent resource(s): workspace:workspace-1, home_snapshot:home-1"
    )
    assert collection.requests == ["workspace-anchor-ref", "binding-1-ref", "snapshot-ref-1", "snapshot-ref-2"]
    assert [
        (record.__dict__["tenant_id"], record.__dict__["resource_type"], record.__dict__["resource_id"])
        for record in caplog.records
        if record.message == "Failed to collect retired Agent resource"
    ] == [("tenant-1", "workspace", "workspace-1"), ("tenant-1", "home_snapshot", "home-1")]
    with sqlite_session_factory() as session:
        assert session.get(Agent, "agent-1") is not None
        assert session.get(AgentWorkspace, "workspace-1") is not None
        assert session.get(AgentWorkspaceBinding, "binding-1") is None
        assert session.get(AgentHomeSnapshot, "home-1") is not None
        assert session.get(AgentHomeSnapshot, "home-2") is None


def test_collection_retries_transient_workspace_failure(
    collection: _CleanupBackend, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Retry the failed workspace and purge only once all resources are collected."""
    collection.failing_refs.add("workspace-anchor-ref")

    def allow_third_attempt() -> None:
        if collection.requests.count("workspace-anchor-ref") == 3:
            collection.failing_refs.clear()

    collection.before_delete = allow_third_attempt
    result = collect_agent_resources.apply(
        kwargs={
            "tenant_id": "tenant-1",
            "workspace_ids": ["workspace-1"],
            "binding_ids": ["binding-1"],
            "home_snapshot_ids": ["home-1"],
            "purge_agent_ids": ["agent-1"],
        },
        throw=False,
    )

    assert result.successful()
    assert collection.requests == [
        "workspace-anchor-ref",
        "binding-1-ref",
        "snapshot-ref-1",
        "workspace-anchor-ref",
        "workspace-anchor-ref",
    ]
    with sqlite_session_factory() as session:
        assert session.get(Agent, "agent-1") is None


def test_enqueue_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    error = RuntimeError("queue unavailable")
    delay_calls: list[dict[str, object]] = []
    logged_exceptions: list[tuple[str, dict[str, object]]] = []

    def delay(**kwargs: object) -> None:
        delay_calls.append(kwargs)
        raise error

    def log_exception(message: str, *, extra: dict[str, object]) -> None:
        logged_exceptions.append((message, extra))

    monkeypatch.setattr(collect_agent_resources, "delay", delay)
    monkeypatch.setattr("tasks.collect_agent_resources_task.logger.exception", log_exception)

    with pytest.raises(RuntimeError) as exc_info:
        enqueue_agent_resource_collection(
            tenant_id="tenant-1",
            binding_ids=["binding-1"],
            workspace_ids=["workspace-1"],
            home_snapshot_ids=["home-1"],
            purge_agent_ids=["agent-2", "agent-1", "agent-2"],
        )

    assert exc_info.value is error
    payload = {
        "binding_ids": ["binding-1"],
        "workspace_ids": ["workspace-1"],
        "home_snapshot_ids": ["home-1"],
        "purge_agent_ids": ["agent-1", "agent-2"],
    }
    assert delay_calls == [{"tenant_id": "tenant-1", **payload}]
    assert logged_exceptions == [
        (
            "Failed to enqueue retired Agent resource collection",
            {"tenant_id": "tenant-1", **payload},
        )
    ]


def test_gray_log_deletion_overrides_the_followup_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gray retirement must not schedule work on the shared retention worker."""
    calls: list[tuple[str, dict[str, object]]] = []

    def record(*, kwargs: dict[str, object], queue: str) -> None:
        calls.append((queue, kwargs))

    monkeypatch.setattr(collect_agent_resources, "apply_async", record)
    enqueue_agent_resource_collection(tenant_id="tenant-1", workspace_ids=["ws", "ws"], queue="log_deletion_gray")
    assert len(calls) == 1
    assert calls[0][0] == "log_deletion_gray"
    assert calls[0][1]["workspace_ids"] == ["ws"]
