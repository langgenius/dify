"""Exercise physical Agent resource collection through SQLite and the real backend SDK."""

from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from dify_agent.client import Client, DifyAgentHTTPError
from dify_agent.protocol import DeleteHomeSnapshotRequest, DestroyExecutionBindingRequest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from clients.agent_backend.resource_cleanup import AgentResourceCleanupGateway
from models.agent import (
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentHomeSnapshot,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
)
from models.agent_config_entities import AgentSoulConfig
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from services.agent.resource_collection_service import AgentResourceCollectionService
from services.agent.resource_collection_store import AgentResourceCollectionError
from tests.unit_tests.services.agent.test_workspace_service import _binding, _workspace

_RETIRED = AgentWorkingResourceStatus.RETIRED
_ACTIVE = AgentWorkingResourceStatus.ACTIVE


@dataclass
class _CleanupBackend:
    """Record real backend SDK requests and make remote failures deterministic."""

    requests: list[str] = field(default_factory=list)
    bindings: list[DestroyExecutionBindingRequest] = field(default_factory=list)
    snapshots: list[str] = field(default_factory=list)
    failing_refs: set[str] = field(default_factory=set)
    before_delete: Callable[[], None] | None = None

    def handle(self, path: str, body: bytes) -> int:
        """Validate destruction requests before acknowledging or returning an HTTP error."""
        if path == "/execution-bindings/destroy":
            binding = DestroyExecutionBindingRequest.model_validate_json(body)
            self.bindings.append(binding)
            backend_ref = binding.binding_ref
        else:
            assert path == "/home-snapshots/delete"
            backend_ref = DeleteHomeSnapshotRequest.model_validate_json(body).snapshot_ref
            self.snapshots.append(backend_ref)
        self.requests.append(backend_ref)
        if self.before_delete is not None:
            self.before_delete()
        return 503 if backend_ref in self.failing_refs else 204


@contextmanager
def _serve_collection_backend(
    sessions: sessionmaker[Session],
) -> Generator[tuple[AgentResourceCollectionService, _CleanupBackend]]:
    """Wire the real collection adapters to SQLite and a local HTTP backend."""
    backend = _CleanupBackend()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            """Decode one SDK request and return the configured cleanup result."""
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(backend.handle(self.path, body))
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        base_url = f"http://127.0.0.1:{server.server_port}"

        def client() -> Client:
            """Open an SDK client over the test server's loopback socket."""
            return Client(base_url=base_url)

        collector = AgentResourceCollectionService(
            store=AgentResourceCollectionRepository(session_factory=sessions),
            backend=AgentResourceCleanupGateway(binding_client_factory=client, snapshot_client_factory=client),
        )
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield collector, backend
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def collection(
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[tuple[AgentResourceCollectionService, _CleanupBackend]]:
    """Yield the service with an HTTP backend and a real SQLite ledger."""
    with _serve_collection_backend(sqlite_session_factory) as service:
        yield service


def _snapshot(*, status: AgentWorkingResourceStatus = _RETIRED) -> AgentHomeSnapshot:
    """Create one Home ledger entry with a known backend reference."""
    return AgentHomeSnapshot(
        id="home-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        snapshot_ref="snapshot-ref-1",
        status=status,
    )


def _collect(collector: AgentResourceCollectionService, resource: str, *, tenant_id: str = "tenant-1") -> None:
    """Collect the parameterized fixture resource through its public service entry point."""
    if resource == "binding":
        collector.collect_retired_binding(tenant_id=tenant_id, binding_id="binding-1")
    elif resource == "workspace":
        collector.collect_retired_workspace(tenant_id=tenant_id, workspace_id="workspace-1")
    else:
        assert resource == "snapshot"
        collector.collect_retired_home_snapshot(tenant_id=tenant_id, home_snapshot_id="home-1")


def test_collect_binding_without_retired_workspace_destroys_binding_only(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session
) -> None:
    """Collect the exact retired binding and leave its active workspace in place."""
    collector, backend = collection
    workspace, binding = _workspace(), _binding(status=_RETIRED)
    sqlite_session.add_all([workspace, binding])
    sqlite_session.commit()

    collector.collect_retired_binding(tenant_id="tenant-1", binding_id=binding.id)

    assert backend.bindings == [
        DestroyExecutionBindingRequest(binding_ref=binding.backend_binding_ref, destroy_workspace=False)
    ]
    sqlite_session.expire_all()
    assert sqlite_session.get(AgentWorkspaceBinding, "binding-1") is None
    assert sqlite_session.get_one(AgentWorkspace, workspace.id).status is _ACTIVE


@pytest.mark.parametrize("through_binding", [False, True])
def test_collect_workspace_destroys_workspace_then_remaining_bindings(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend],
    sqlite_session: Session,
    through_binding: bool,
) -> None:
    """Destroy the retired workspace exactly once using its earliest retired binding."""
    collector, backend = collection
    workspace = _workspace(status=_RETIRED)
    earliest = _binding(status=_RETIRED)
    remaining = _binding(binding_id="binding-2", agent_id="agent-2", status=_RETIRED)
    earliest.created_at = datetime(2026, 7, 23, 10)
    remaining.created_at = earliest.created_at + timedelta(minutes=1)
    sqlite_session.add_all([workspace, earliest, remaining])
    sqlite_session.commit()

    if through_binding:
        collector.collect_retired_binding(tenant_id="tenant-1", binding_id=remaining.id)
    else:
        collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id=workspace.id)

    assert backend.bindings == [
        DestroyExecutionBindingRequest(
            binding_ref=earliest.backend_binding_ref,
            workspace_ref=workspace.backend_workspace_ref,
            destroy_workspace=True,
        ),
        DestroyExecutionBindingRequest(binding_ref=remaining.backend_binding_ref, destroy_workspace=False),
    ]
    sqlite_session.expire_all()
    assert sqlite_session.get(AgentWorkspace, "workspace-1") is None
    assert sqlite_session.get(AgentWorkspaceBinding, "binding-1") is None
    assert sqlite_session.get(AgentWorkspaceBinding, "binding-2") is None


def test_collect_workspace_remaining_failure_preserves_ledgers_and_replay_converges(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session
) -> None:
    """Attempt all destroys after an intermediate error and retain the ledger until retry succeeds."""
    collector, backend = collection
    bindings = [
        _binding(binding_id=f"binding-{index}", agent_id=f"agent-{index}", status=_RETIRED) for index in range(1, 4)
    ]
    for index, binding in enumerate(bindings):
        binding.created_at = datetime(2026, 7, 23, 10) + timedelta(minutes=index)
    sqlite_session.add_all([_workspace(status=_RETIRED), *bindings])
    sqlite_session.commit()
    backend.failing_refs.add("binding-2-ref")

    with pytest.raises(DifyAgentHTTPError) as exc_info:
        collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")

    assert exc_info.value.status_code == 503
    assert [request.binding_ref for request in backend.bindings] == ["binding-1-ref", "binding-2-ref", "binding-3-ref"]
    assert [request.destroy_workspace for request in backend.bindings] == [True, False, False]
    sqlite_session.expire_all()
    assert sqlite_session.get_one(AgentWorkspace, "workspace-1").status is _RETIRED
    assert all(sqlite_session.get_one(AgentWorkspaceBinding, binding.id).status is _RETIRED for binding in bindings)
    sqlite_session.rollback()

    backend.failing_refs.clear()
    collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")
    assert backend.bindings[:3] == backend.bindings[3:]
    assert sqlite_session.get(AgentWorkspace, "workspace-1") is None
    assert all(sqlite_session.get(AgentWorkspaceBinding, f"binding-{index}") is None for index in range(1, 4))


def test_collect_retired_workspace_without_retired_binding_raises(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session
) -> None:
    """Leave an invalid retired workspace ledger intact for diagnosis."""
    collector, backend = collection
    sqlite_session.add(_workspace(status=_RETIRED))
    sqlite_session.commit()

    with pytest.raises(AgentResourceCollectionError, match="tenant_id=tenant-1, workspace_id=workspace-1"):
        collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")

    assert backend.bindings == []
    assert sqlite_session.get_one(AgentWorkspace, "workspace-1").status is _RETIRED


@pytest.mark.parametrize("resource", ["binding", "snapshot"])
def test_collection_database_failure_propagates_before_backend_io(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session, resource: str
) -> None:
    """Propagate a real lookup failure without issuing a destructive request."""
    collector, backend = collection
    table = AgentWorkspaceBinding.__tablename__ if resource == "binding" else AgentHomeSnapshot.__tablename__
    sqlite_session.execute(text(f"DROP TABLE {table}"))
    sqlite_session.commit()

    with pytest.raises(OperationalError, match="no such table"):
        _collect(collector, resource)

    assert backend.bindings == []
    assert backend.snapshots == []


@pytest.mark.parametrize("resource", ["binding", "workspace", "snapshot"])
def test_collection_backend_failure_preserves_the_ledger(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session, resource: str
) -> None:
    """Leave retired database rows available after the backend rejects their deletion."""
    collector, backend = collection
    workspace = _workspace(status=_RETIRED if resource == "workspace" else _ACTIVE)
    sqlite_session.add_all([workspace, _binding(status=_RETIRED), _snapshot()])
    sqlite_session.commit()
    backend.failing_refs.update(["binding-1-ref", "snapshot-ref-1"])

    with pytest.raises(DifyAgentHTTPError) as exc_info:
        _collect(collector, resource)

    assert exc_info.value.status_code == 503
    sqlite_session.expire_all()
    assert sqlite_session.get_one(AgentWorkspaceBinding, "binding-1").status is _RETIRED
    assert sqlite_session.get_one(AgentHomeSnapshot, "home-1").status is _RETIRED
    assert sqlite_session.get_one(AgentWorkspace, "workspace-1").status == workspace.status


@pytest.mark.parametrize("resource", ["binding", "workspace"])
def test_collection_commit_failure_preserves_ledgers_and_replay_converges(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    resource: str,
) -> None:
    """Retain ledger rows after a failed commit and remove only the affected rows on retry."""
    collector, backend = collection
    workspace = _workspace(status=_RETIRED if resource == "workspace" else _ACTIVE)
    anchor = _binding(status=_RETIRED)
    unrelated_workspace = _workspace(workspace_id="unrelated-workspace", owner_id="unrelated-conversation")
    unrelated_binding = _binding(binding_id="unrelated-binding", workspace_id=unrelated_workspace.id)
    sqlite_session.add_all([workspace, anchor, unrelated_workspace, unrelated_binding])
    sqlite_session.commit()

    def fail_commit(_session: Session) -> None:
        """Reject the final ledger commit after the real SQL deletes have executed."""
        raise RuntimeError("ledger commit failed")

    event.listen(sqlite_session_factory, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="ledger commit failed"):
            _collect(collector, resource)
    finally:
        event.remove(sqlite_session_factory, "before_commit", fail_commit)

    with sqlite_session_factory() as observer:
        assert observer.get_one(AgentWorkspaceBinding, "binding-1").status is _RETIRED
        assert observer.get_one(AgentWorkspace, "workspace-1").status == workspace.status
    assert len(backend.bindings) == 1

    _collect(collector, resource)
    _collect(collector, resource)
    assert len(backend.bindings) == 2
    assert backend.bindings[0] == backend.bindings[1]
    with sqlite_session_factory() as observer:
        assert observer.get(AgentWorkspaceBinding, "binding-1") is None
        stored_workspace = observer.get(AgentWorkspace, "workspace-1")
        if resource == "workspace":
            assert stored_workspace is None
        else:
            assert stored_workspace is not None
            assert stored_workspace.status is _ACTIVE
        assert observer.get_one(AgentWorkspace, unrelated_workspace.id).status is _ACTIVE
        assert observer.get_one(AgentWorkspaceBinding, unrelated_binding.id).status is _ACTIVE


@pytest.mark.parametrize("unavailable", ["active", "foreign", "missing"])
def test_collection_ignores_unavailable_resources(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session, unavailable: str
) -> None:
    """Collection leaves active, missing, and foreign resources alone without contacting the backend."""
    collector, backend = collection
    status = _ACTIVE if unavailable == "active" else _RETIRED
    if unavailable != "missing":
        sqlite_session.add_all([_workspace(status=status), _binding(status=status), _snapshot(status=status)])
        sqlite_session.commit()
    tenant_id = "other-tenant" if unavailable == "foreign" else "tenant-1"

    for resource in ("binding", "workspace", "snapshot"):
        _collect(collector, resource, tenant_id=tenant_id)

    assert backend.bindings == []
    assert backend.snapshots == []
    if unavailable != "missing":
        assert sqlite_session.get_one(AgentWorkspaceBinding, "binding-1").status is status
        assert sqlite_session.get_one(AgentWorkspace, "workspace-1").status is status
        assert sqlite_session.get_one(AgentHomeSnapshot, "home-1").status is status


@pytest.mark.parametrize(
    ("resource", "changed"),
    [("binding", "binding"), ("workspace", "workspace"), ("workspace", "binding"), ("snapshot", "snapshot")],
)
def test_collection_releases_session_and_rechecks_backend_reference(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend],
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    resource: str,
    changed: str,
) -> None:
    """Close references before remote I/O and retain the ledger if a backend reference changes."""
    collector, backend = collection
    workspace = _workspace(status=_RETIRED if resource == "workspace" else _ACTIVE)
    with sqlite_session_factory.begin() as session:
        session.add_all([workspace, _binding(status=_RETIRED), _snapshot()])
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    def change_reference() -> None:
        """Simulate another transaction changing the collected reference during backend I/O."""
        assert pool.checkedout() == 0
        with sqlite_session_factory.begin() as session:
            if changed == "workspace":
                session.get_one(AgentWorkspace, "workspace-1").backend_workspace_ref = "new-workspace-ref"
            elif changed == "binding":
                session.get_one(AgentWorkspaceBinding, "binding-1").backend_binding_ref = "new-binding-ref"
            else:
                session.get_one(AgentHomeSnapshot, "home-1").snapshot_ref = "new-snapshot-ref"

    backend.before_delete = change_reference

    with pytest.raises(AgentResourceCollectionError, match="changed during collection"):
        _collect(collector, resource)

    if resource == "snapshot":
        assert backend.snapshots == ["snapshot-ref-1"]
    else:
        assert backend.bindings == [
            DestroyExecutionBindingRequest(
                binding_ref="binding-1-ref",
                workspace_ref="workspace-ref" if resource == "workspace" else None,
                destroy_workspace=resource == "workspace",
            )
        ]
    with sqlite_session_factory() as observer:
        stored_workspace = observer.get_one(AgentWorkspace, "workspace-1")
        stored_binding = observer.get_one(AgentWorkspaceBinding, "binding-1")
        stored_snapshot = observer.get_one(AgentHomeSnapshot, "home-1")
        assert stored_workspace.backend_workspace_ref == (
            "new-workspace-ref" if changed == "workspace" else "workspace-ref"
        )
        assert stored_binding.backend_binding_ref == ("new-binding-ref" if changed == "binding" else "binding-1-ref")
        assert stored_snapshot.snapshot_ref == ("new-snapshot-ref" if changed == "snapshot" else "snapshot-ref-1")


@pytest.mark.parametrize("late_status", [_ACTIVE, _RETIRED])
def test_workspace_collection_rolls_back_if_a_binding_arrives_during_backend_io(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend],
    sqlite_session_factory: sessionmaker[Session],
    late_status: AgentWorkingResourceStatus,
) -> None:
    """Keep the workspace and the collection plan intact until a late binding can be collected."""
    collector, backend = collection
    first = _binding(status=_RETIRED)
    first.created_at = datetime(2026, 7, 23, 10)
    late = _binding(binding_id="binding-2", agent_id="agent-2", status=late_status)
    late.created_at = first.created_at + timedelta(minutes=1)
    with sqlite_session_factory.begin() as session:
        session.add_all([_workspace(status=_RETIRED), first])

    def insert_late_binding() -> None:
        """Commit another binding while the backend destroys the first binding and workspace."""
        with sqlite_session_factory.begin() as session:
            session.add(late)

    backend.before_delete = insert_late_binding
    with pytest.raises(AgentResourceCollectionError, match="changed during collection"):
        collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")
    backend.before_delete = None

    with sqlite_session_factory.begin() as session:
        assert session.get_one(AgentWorkspace, "workspace-1").status is _RETIRED
        assert session.get_one(AgentWorkspaceBinding, "binding-1").status is _RETIRED
        stored_late = session.get_one(AgentWorkspaceBinding, "binding-2")
        assert stored_late.status is late_status
        stored_late.status = _RETIRED

    collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")
    collector.collect_retired_workspace(tenant_id="tenant-1", workspace_id="workspace-1")

    assert [(request.binding_ref, request.destroy_workspace) for request in backend.bindings] == [
        ("binding-1-ref", True),
        ("binding-1-ref", True),
        ("binding-2-ref", False),
    ]
    with sqlite_session_factory() as session:
        assert session.get(AgentWorkspace, "workspace-1") is None
        assert session.get(AgentWorkspaceBinding, "binding-1") is None
        assert session.get(AgentWorkspaceBinding, "binding-2") is None


def test_home_snapshot_collection_ignores_config_references(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session
) -> None:
    """Remove an explicitly retired Home even when old Agent config rows reference it."""
    collector, backend = collection
    snapshot = _snapshot()
    draft = AgentConfigDraft(
        id="build-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        account_id="account-1",
        draft_owner_key="account-1",
        home_snapshot_id=snapshot.id,
        agent_workspace_binding_id="binding-1",
        config_snapshot=AgentSoulConfig(),
    )
    config = AgentConfigSnapshot(
        id="config-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        home_snapshot_id=snapshot.id,
        config_snapshot=AgentSoulConfig(),
    )
    sqlite_session.add_all([snapshot, draft, config])
    sqlite_session.commit()

    collector.collect_retired_home_snapshot(tenant_id="tenant-1", home_snapshot_id="home-1")

    assert backend.snapshots == ["snapshot-ref-1"]
    sqlite_session.expire_all()
    assert sqlite_session.get(AgentHomeSnapshot, "home-1") is None
    assert sqlite_session.get_one(AgentConfigDraft, "build-1").home_snapshot_id == "home-1"
    assert sqlite_session.get_one(AgentConfigSnapshot, "config-1").home_snapshot_id == "home-1"


def test_home_snapshot_collection_final_delete_failure_propagates(
    collection: tuple[AgentResourceCollectionService, _CleanupBackend], sqlite_session: Session
) -> None:
    """Surface the failed SQL delete after remote cleanup and leave the ledger for retry."""
    collector, backend = collection
    sqlite_session.add(_snapshot())
    sqlite_session.execute(
        text(
            "CREATE TRIGGER reject_home_snapshot_delete BEFORE DELETE ON agent_home_snapshots "
            "BEGIN SELECT RAISE(ABORT, 'home snapshot delete blocked'); END"
        )
    )
    sqlite_session.commit()

    with pytest.raises(IntegrityError, match="home snapshot delete blocked"):
        collector.collect_retired_home_snapshot(tenant_id="tenant-1", home_snapshot_id="home-1")

    assert backend.snapshots == ["snapshot-ref-1"]
    assert sqlite_session.get_one(AgentHomeSnapshot, "home-1").status is _RETIRED
