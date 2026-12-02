from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import pytest
from flask import Flask

from services.agent.deletion_service import AgentDeletionService
from tasks.collect_agent_resources_task import (
    collect_agent_resources,
    enqueue_agent_resource_collection,
)


@runtime_checkable
class _TaskWithQueue(Protocol):
    queue: str


@dataclass
class _CollectionRecorder:
    """Record task dispatches and raise any queued failures for a resource."""

    calls: list[tuple[str, str, str]] = field(default_factory=list)
    failures: dict[str, list[Exception]] = field(default_factory=dict)

    def collect_retired_workspace(self, *, tenant_id: str, workspace_id: str) -> None:
        self._record("workspace", tenant_id, workspace_id)

    def collect_retired_binding(self, *, tenant_id: str, binding_id: str) -> None:
        self._record("binding", tenant_id, binding_id)

    def collect_retired_home_snapshot(self, *, tenant_id: str, home_snapshot_id: str) -> None:
        self._record("home_snapshot", tenant_id, home_snapshot_id)

    def _record(self, resource_type: str, tenant_id: str, resource_id: str) -> None:
        self.calls.append((resource_type, tenant_id, resource_id))
        if failures := self.failures.get(resource_id):
            raise failures.pop(0)


@dataclass(frozen=True)
class _Services:
    agent_resource_collection: _CollectionRecorder


@pytest.fixture
def collection() -> Iterator[_CollectionRecorder]:
    """Bind the recorder through the Flask extension resolved by workers."""
    app = Flask(__name__)
    recorder = _CollectionRecorder()
    app.extensions["application_services"] = _Services(agent_resource_collection=recorder)
    with app.app_context():
        yield recorder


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
    collection: _CollectionRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def purge(*, tenant_id: str, agent_ids: list[str]) -> None:
        collection.calls.extend(("purge", tenant_id, agent_id) for agent_id in agent_ids)

    monkeypatch.setattr(AgentDeletionService, "purge_archived_agents", purge)

    collect_agent_resources.run(
        tenant_id="tenant-1",
        workspace_ids=["workspace-1"],
        binding_ids=["binding-1"],
        home_snapshot_ids=["home-1"],
        purge_agent_ids=["agent-1"],
    )

    assert collection.calls == [
        ("workspace", "tenant-1", "workspace-1"),
        ("binding", "tenant-1", "binding-1"),
        ("home_snapshot", "tenant-1", "home-1"),
        ("purge", "tenant-1", "agent-1"),
    ]


def test_collection_failure_propagates_after_attempting_remaining_resources(
    collection: _CollectionRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_error = RuntimeError("workspace-1 failed")
    collection.failures.update(
        {
            "workspace-1": [first_error],
            "workspace-2": [RuntimeError("workspace-2 failed")],
            "binding-1": [RuntimeError("binding-1 failed")],
            "home-2": [RuntimeError("home-2 failed")],
        }
    )
    logged_exceptions: list[tuple[str, dict[str, object]]] = []

    def log_exception(message: str, *, extra: dict[str, object]) -> None:
        logged_exceptions.append((message, extra))

    monkeypatch.setattr("tasks.collect_agent_resources_task.logger.exception", log_exception)
    purge_calls: list[tuple[str, list[str]]] = []

    def purge(*, tenant_id: str, agent_ids: list[str]) -> None:
        purge_calls.append((tenant_id, agent_ids))

    monkeypatch.setattr(AgentDeletionService, "purge_archived_agents", purge)

    with pytest.raises(RuntimeError) as exc_info:
        collect_agent_resources.run(
            tenant_id="tenant-1",
            workspace_ids=["workspace-1", "workspace-2", "workspace-3"],
            binding_ids=["binding-1", "binding-2"],
            home_snapshot_ids=["home-1", "home-2", "home-3"],
            purge_agent_ids=["agent-1"],
        )

    assert exc_info.value.__cause__ is first_error
    assert str(exc_info.value) == (
        "Failed to collect 4 retired Agent resource(s): "
        "workspace:workspace-1, workspace:workspace-2, binding:binding-1, home_snapshot:home-2"
    )
    assert collection.calls == [
        ("workspace", "tenant-1", "workspace-1"),
        ("workspace", "tenant-1", "workspace-2"),
        ("workspace", "tenant-1", "workspace-3"),
        ("binding", "tenant-1", "binding-1"),
        ("binding", "tenant-1", "binding-2"),
        ("home_snapshot", "tenant-1", "home-1"),
        ("home_snapshot", "tenant-1", "home-2"),
        ("home_snapshot", "tenant-1", "home-3"),
    ]
    assert purge_calls == []
    assert logged_exceptions == [
        (
            "Failed to collect retired Agent resource",
            {
                "tenant_id": "tenant-1",
                "resource_type": resource_type,
                "resource_id": resource_id,
            },
        )
        for resource_type, resource_id in (
            ("workspace", "workspace-1"),
            ("workspace", "workspace-2"),
            ("binding", "binding-1"),
            ("home_snapshot", "home-2"),
        )
    ]


def test_collection_retries_transient_workspace_failure(
    collection: _CollectionRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    collection.failures["workspace-1"] = [RuntimeError("sandbox gateway unavailable") for _ in range(2)]
    purged: list[str] = []

    def purge(*, tenant_id: str, agent_ids: list[str]) -> None:
        assert tenant_id == "tenant-1"
        purged.extend(agent_ids)

    monkeypatch.setattr(AgentDeletionService, "purge_archived_agents", purge)
    result = collect_agent_resources.apply(
        kwargs={
            "tenant_id": "tenant-1",
            "workspace_ids": ["workspace-1"],
            "binding_ids": [],
            "home_snapshot_ids": [],
            "purge_agent_ids": ["agent-1"],
        },
        throw=False,
    )

    assert result.successful()
    assert collection.calls == [("workspace", "tenant-1", "workspace-1")] * 3
    assert purged == ["agent-1"]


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
