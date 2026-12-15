"""Unit tests for the TiDB serverless status update schedule task."""

import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import dify_vdb_tidb_on_qdrant.tidb_service as tidb_service_module
import httpx
import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from schedule.update_tidb_serverless_status_task import (
    update_clusters,
    update_tidb_serverless_status_task,
    update_tidb_serverless_statuses,
)
from tests.helpers.unit.config_override import config_overrides_context


@dataclass
class _ConnectionCounter:
    count: int = 0


@dataclass
class _UpdaterCall:
    cluster_ids: list[str]
    project_id: str
    api_url: str
    iam_url: str
    public_key: str
    private_key: str
    session_maker: sessionmaker[Session]
    checked_out_connections: int


@dataclass
class _RecordingStatusUpdater:
    error: Exception | None = None
    active_connections_counter: _ConnectionCounter | None = None
    calls: list[_UpdaterCall] = field(default_factory=list)

    def __call__(
        self,
        *,
        tidb_serverless_list: Sequence[TidbAuthBinding],
        project_id: str,
        api_url: str,
        iam_url: str,
        public_key: str,
        private_key: str,
        session_maker: sessionmaker[Session],
    ) -> None:
        checked_out = self.active_connections_counter.count if self.active_connections_counter is not None else 0
        self.calls.append(
            _UpdaterCall(
                cluster_ids=[binding.cluster_id for binding in tidb_serverless_list],
                project_id=project_id,
                api_url=api_url,
                iam_url=iam_url,
                public_key=public_key,
                private_key=private_key,
                session_maker=session_maker,
                checked_out_connections=checked_out,
            )
        )
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class _RecordedHttpGet:
    url: str
    auth: object
    params: object
    timeout: object


class _FakeTidbHttpClient:
    def __init__(self, responses: list[httpx.Response], counter: _ConnectionCounter) -> None:
        self._responses = list(responses)
        self._counter = counter
        self.checked_out_on_request: list[int] = []
        self.requests: list[_RecordedHttpGet] = []

    def get(self, url: str, *, auth: object, params: object = None, timeout: object = None) -> httpx.Response:
        self.checked_out_on_request.append(self._counter.count)
        self.requests.append(_RecordedHttpGet(url=url, auth=auth, params=params, timeout=timeout))
        response = self._responses.pop(0)
        response.request = httpx.Request("GET", url)
        return response


def _seed_binding(
    session_maker: sessionmaker[Session],
    *,
    cluster_id: str,
    active: bool,
    status: TidbAuthBindingStatus = TidbAuthBindingStatus.CREATING,
    qdrant_endpoint: str | None = None,
) -> None:
    with session_maker.begin() as session:
        session.add(
            TidbAuthBinding(
                tenant_id="tenant-1" if active else None,
                cluster_id=cluster_id,
                cluster_name=f"name-{cluster_id}",
                account="root",
                password="secret",
                qdrant_endpoint=qdrant_endpoint,
                active=active,
                status=status,
            )
        )


def test_task_import_does_not_bootstrap_flask_application() -> None:
    api_directory = Path(__file__).resolve().parents[3]
    expected_name = "schedule.update_tidb_serverless_status_task.update_tidb_serverless_status_task"
    source = f"""
import sys
sys.path.insert(0, {str(api_directory)!r})
sys.modules['app'] = None
from schedule.update_tidb_serverless_status_task import update_tidb_serverless_status_task
assert update_tidb_serverless_status_task.name == {expected_name!r}
assert update_tidb_serverless_status_task.queue == 'dataset'
"""
    result = subprocess.run([sys.executable, "-c", source], capture_output=True, text=True, timeout=15, check=False)

    assert result.returncode == 0, result.stdout + result.stderr


def test_update_tidb_serverless_statuses_skips_when_no_idle_creating_clusters(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="active-creating", active=True)
    _seed_binding(sqlite_session_factory, cluster_id="idle-active", active=False, status=TidbAuthBindingStatus.ACTIVE)

    updater = _RecordingStatusUpdater(error=AssertionError("updater should not be called"))

    ran = update_tidb_serverless_statuses(
        session_maker=sqlite_session_factory,
        batch_size=2,
        status_updater=updater,
    )

    assert ran is False
    assert updater.calls == []


def test_update_tidb_serverless_statuses_releases_read_session_before_external_calls_and_batches(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="active-creating", active=True)
    _seed_binding(sqlite_session_factory, cluster_id="idle-active", active=False, status=TidbAuthBindingStatus.ACTIVE)
    _seed_binding(sqlite_session_factory, cluster_id="idle-creating-1", active=False)
    _seed_binding(sqlite_session_factory, cluster_id="idle-creating-2", active=False)
    _seed_binding(sqlite_session_factory, cluster_id="idle-creating-3", active=False)

    checked_out = _ConnectionCounter()

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        checked_out.count += 1

    def _on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        checked_out.count -= 1

    event.listen(sqlite_engine, "checkout", _on_checkout)
    event.listen(sqlite_engine, "checkin", _on_checkin)

    updater = _RecordingStatusUpdater(active_connections_counter=checked_out)

    try:
        with config_overrides_context(
            TIDB_PROJECT_ID="proj-1",
            TIDB_API_URL="https://tidb-api.example",
            TIDB_IAM_API_URL="https://tidb-iam.example",
            TIDB_PUBLIC_KEY="pub-key",
            TIDB_PRIVATE_KEY="priv-key",
        ):
            ran = update_tidb_serverless_statuses(
                session_maker=sqlite_session_factory,
                batch_size=2,
                status_updater=updater,
            )
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)
        event.remove(sqlite_engine, "checkin", _on_checkin)

    assert ran is True
    assert len(updater.calls) == 2
    assert [len(call.cluster_ids) for call in updater.calls] == [2, 1]
    assert sorted(cid for call in updater.calls for cid in call.cluster_ids) == [
        "idle-creating-1",
        "idle-creating-2",
        "idle-creating-3",
    ]
    for call in updater.calls:
        assert call.project_id == "proj-1"
        assert call.api_url == "https://tidb-api.example"
        assert call.iam_url == "https://tidb-iam.example"
        assert call.public_key == "pub-key"
        assert call.private_key == "priv-key"
        assert call.session_maker is sqlite_session_factory
        assert call.checked_out_connections == 0
    assert checked_out.count == 0


def test_update_tidb_serverless_statuses_persists_active_clusters_end_to_end(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="cluster-ready", active=False)
    _seed_binding(sqlite_session_factory, cluster_id="cluster-pending", active=False)

    checked_out = _ConnectionCounter()

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        checked_out.count += 1

    def _on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        checked_out.count -= 1

    fake_http = _FakeTidbHttpClient(
        responses=[
            httpx.Response(
                200,
                json={
                    "clusters": [
                        {
                            "clusterId": "cluster-ready",
                            "state": "ACTIVE",
                            "userPrefix": "pfx1",
                            "endpoints": {"public": {"host": "gw1.tidbcloud.com"}},
                        },
                        {
                            "clusterId": "cluster-pending",
                            "state": "CREATING",
                            "userPrefix": "",
                        },
                    ]
                },
            )
        ],
        counter=checked_out,
    )
    monkeypatch.setattr(tidb_service_module, "_tidb_http_client", fake_http)
    event.listen(sqlite_engine, "checkout", _on_checkout)
    event.listen(sqlite_engine, "checkin", _on_checkin)

    try:
        with config_overrides_context(
            TIDB_PROJECT_ID="proj-1",
            TIDB_API_URL="https://tidb-api.example",
            TIDB_IAM_API_URL="https://tidb-iam.example",
            TIDB_PUBLIC_KEY="pub-key",
            TIDB_PRIVATE_KEY="priv-key",
        ):
            ran = update_tidb_serverless_statuses(session_maker=sqlite_session_factory)
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)
        event.remove(sqlite_engine, "checkin", _on_checkin)

    assert ran is True
    assert fake_http.checked_out_on_request == [0]
    assert len(fake_http.requests) == 1
    assert checked_out.count == 0

    with sqlite_session_factory() as session:
        bindings = {binding.cluster_id: binding for binding in session.scalars(select(TidbAuthBinding)).all()}

    assert bindings["cluster-ready"].account == "pfx1.root"
    assert bindings["cluster-ready"].qdrant_endpoint == "https://qdrant-gw1.tidbcloud.com"
    assert bindings["cluster-ready"].status == TidbAuthBindingStatus.ACTIVE
    assert bindings["cluster-pending"].account == "root"
    assert bindings["cluster-pending"].qdrant_endpoint is None
    assert bindings["cluster-pending"].status == TidbAuthBindingStatus.CREATING


def test_update_clusters_handles_updater_error_cleanly(
    sqlite_session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="cluster-1", active=False)
    with sqlite_session_factory() as session:
        bindings = session.scalars(select(TidbAuthBinding)).all()

    failing_updater = _RecordingStatusUpdater(error=RuntimeError("tidb status api unavailable"))
    update_clusters(bindings, session_maker=sqlite_session_factory, status_updater=failing_updater)

    captured = capsys.readouterr()
    assert "Error: tidb status api unavailable" in captured.out


def test_update_tidb_serverless_statuses_handles_database_error_cleanly(
    unbound_session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    updater = _RecordingStatusUpdater(error=AssertionError("updater should not be called"))

    ran = update_tidb_serverless_statuses(
        session_maker=unbound_session_factory,
        status_updater=updater,
    )

    assert ran is True
    assert updater.calls == []
    captured = capsys.readouterr()
    assert "Error:" in captured.out


def test_update_tidb_serverless_status_task_entrypoint_uses_session_factory(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    update_tidb_serverless_status_task()
    empty_output = capsys.readouterr().out
    assert "Update tidb serverless status task." in empty_output
    assert "Update tidb serverless status task success latency:" not in empty_output

    _seed_binding(sqlite_session_factory, cluster_id="cluster-1", active=False)
    fake_http = _FakeTidbHttpClient(
        responses=[
            httpx.Response(
                200,
                json={
                    "clusters": [
                        {
                            "clusterId": "cluster-1",
                            "state": "ACTIVE",
                            "userPrefix": "pfx",
                            "endpoints": {"public": {"host": "gw.tidbcloud.com"}},
                        }
                    ]
                },
            )
        ],
        counter=_ConnectionCounter(),
    )
    monkeypatch.setattr(tidb_service_module, "_tidb_http_client", fake_http)

    with config_overrides_context(
        TIDB_PROJECT_ID="proj-1",
        TIDB_API_URL="https://tidb-api.example",
        TIDB_IAM_API_URL="https://tidb-iam.example",
        TIDB_PUBLIC_KEY="pub-key",
        TIDB_PRIVATE_KEY="priv-key",
    ):
        update_tidb_serverless_status_task()

    active_output = capsys.readouterr().out
    assert "Update tidb serverless status task." in active_output
    assert "Update tidb serverless status task success latency:" in active_output
    with sqlite_session_factory() as session:
        persisted = session.scalar(select(TidbAuthBinding).where(TidbAuthBinding.cluster_id == "cluster-1"))
    assert persisted is not None
    assert persisted.status == TidbAuthBindingStatus.ACTIVE
    assert persisted.account == "pfx.root"
    assert persisted.qdrant_endpoint == "https://qdrant-gw.tidbcloud.com"
