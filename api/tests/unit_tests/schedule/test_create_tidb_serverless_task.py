"""Unit tests for the TiDB serverless cluster provisioning schedule task."""

import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from sqlalchemy import Engine, event, select, text
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import IntegrityError, UnboundExecutionError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from repositories.knowledge.embedding.tidb_binding_repository import SQLAlchemyTidbBindingRepository
from schedule.create_tidb_serverless_task import create_tidb_serverless_task
from services.knowledge.embedding.tidb import ProvisionedTidbCluster, TidbBindingService
from tests.helpers.unit.config_override import config_overrides_context


@dataclass
class _ConnectionCounter:
    count: int = 0


@dataclass
class _CreatorCall:
    batch_size: int
    project_id: str
    api_url: str
    iam_url: str
    public_key: str
    private_key: str
    region: str
    checked_out_connections: int


@dataclass
class _RecordingClusterCreator:
    batches: list[list[ProvisionedTidbCluster]] = field(default_factory=list)
    error: Exception | None = None
    active_connections_counter: _ConnectionCounter | None = None
    calls: list[_CreatorCall] = field(default_factory=list)

    def __call__(
        self,
        *,
        batch_size: int,
        project_id: str,
        api_url: str,
        iam_url: str,
        public_key: str,
        private_key: str,
        region: str,
    ) -> Sequence[ProvisionedTidbCluster]:
        checked_out = self.active_connections_counter.count if self.active_connections_counter is not None else 0
        self.calls.append(
            _CreatorCall(
                batch_size=batch_size,
                project_id=project_id,
                api_url=api_url,
                iam_url=iam_url,
                public_key=public_key,
                private_key=private_key,
                region=region,
                checked_out_connections=checked_out,
            )
        )
        if self.error is not None:
            raise self.error
        return self.batches.pop(0)


def _seed_binding(
    session_maker: sessionmaker[Session],
    *,
    cluster_id: str,
    active: bool,
    status: TidbAuthBindingStatus = TidbAuthBindingStatus.CREATING,
) -> None:
    with session_maker.begin() as session:
        session.add(
            TidbAuthBinding(
                tenant_id="tenant-1" if active else None,
                cluster_id=cluster_id,
                cluster_name=f"name-{cluster_id}",
                account="root",
                password="secret",
                qdrant_endpoint=None,
                active=active,
                status=status,
            )
        )


def test_task_import_does_not_bootstrap_flask_application() -> None:
    api_directory = Path(__file__).resolve().parents[3]
    source = f"""
import sys
sys.path.insert(0, {str(api_directory)!r})
sys.modules['app'] = None
from schedule.create_tidb_serverless_task import create_tidb_serverless_task
assert create_tidb_serverless_task.name == 'schedule.create_tidb_serverless_task.create_tidb_serverless_task'
assert create_tidb_serverless_task.queue == 'dataset'
"""
    result = subprocess.run([sys.executable, "-c", source], capture_output=True, text=True, timeout=15, check=False)

    assert result.returncode == 0, result.stdout + result.stderr


def test_provisioned_tidb_cluster_parses_boundary_payload() -> None:
    with_endpoint = ProvisionedTidbCluster.model_validate(
        {
            "cluster_id": "cluster-1",
            "cluster_name": "name-1",
            "account": "root",
            "password": "pw-1",
            "qdrant_endpoint": "https://qdrant-1.example",
        }
    )
    without_endpoint = ProvisionedTidbCluster.model_validate(
        {
            "cluster_id": "cluster-2",
            "cluster_name": "name-2",
            "account": "root",
            "password": "pw-2",
        }
    )

    assert with_endpoint == ProvisionedTidbCluster(
        cluster_id="cluster-1",
        cluster_name="name-1",
        account="root",
        password="pw-1",
        qdrant_endpoint="https://qdrant-1.example",
    )
    assert without_endpoint.qdrant_endpoint is None


def test_create_tidb_serverless_clusters_skips_when_idle_target_already_met(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="active-1", active=True, status=TidbAuthBindingStatus.ACTIVE)
    _seed_binding(sqlite_session_factory, cluster_id="idle-1", active=False)
    _seed_binding(sqlite_session_factory, cluster_id="idle-2", active=False)

    creator = _RecordingClusterCreator(error=AssertionError("creator should not be called"))

    TidbBindingService(SQLAlchemyTidbBindingRepository(sqlite_session_factory)).replenish_idle(
        2, batch_size=2, cluster_creator=creator
    )

    assert creator.calls == []
    with sqlite_session_factory() as session:
        bindings = session.scalars(select(TidbAuthBinding).order_by(TidbAuthBinding.cluster_id)).all()
    assert [binding.cluster_id for binding in bindings] == ["active-1", "idle-1", "idle-2"]


def test_create_tidb_serverless_clusters_releases_read_session_before_external_calls_and_persists_batches(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _seed_binding(sqlite_session_factory, cluster_id="active-1", active=True, status=TidbAuthBindingStatus.ACTIVE)
    _seed_binding(sqlite_session_factory, cluster_id="idle-0", active=False)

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

    creator = _RecordingClusterCreator(
        batches=[
            [
                ProvisionedTidbCluster(
                    cluster_id="cluster-1",
                    cluster_name="name-1",
                    account="root",
                    password="pw-1",
                    qdrant_endpoint="https://qdrant-1.example",
                ),
                ProvisionedTidbCluster(
                    cluster_id="cluster-2",
                    cluster_name="name-2",
                    account="root",
                    password="pw-2",
                ),
            ],
            [
                ProvisionedTidbCluster(
                    cluster_id="cluster-3",
                    cluster_name="name-3",
                    account="root",
                    password="pw-3",
                    qdrant_endpoint=None,
                ),
                ProvisionedTidbCluster(
                    cluster_id="cluster-4",
                    cluster_name="name-4",
                    account="root",
                    password="pw-4",
                    qdrant_endpoint="https://qdrant-4.example",
                ),
            ],
        ],
        active_connections_counter=checked_out,
    )

    try:
        with config_overrides_context(
            TIDB_PROJECT_ID="proj-1",
            TIDB_API_URL="https://tidb-api.example",
            TIDB_IAM_API_URL="https://tidb-iam.example",
            TIDB_PUBLIC_KEY="pub-key",
            TIDB_PRIVATE_KEY="priv-key",
            TIDB_REGION="us-east-1",
        ):
            TidbBindingService(SQLAlchemyTidbBindingRepository(sqlite_session_factory)).replenish_idle(
                5, batch_size=2, cluster_creator=creator
            )
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)
        event.remove(sqlite_engine, "checkin", _on_checkin)

    assert len(creator.calls) == 2
    for call in creator.calls:
        assert call.batch_size == 2
        assert call.project_id == "proj-1"
        assert call.api_url == "https://tidb-api.example"
        assert call.iam_url == "https://tidb-iam.example"
        assert call.public_key == "pub-key"
        assert call.private_key == "priv-key"
        assert call.region == "us-east-1"
        assert call.checked_out_connections == 0
    assert checked_out.count == 0

    with sqlite_session_factory() as session:
        bindings = session.scalars(select(TidbAuthBinding).order_by(TidbAuthBinding.cluster_id)).all()

    assert [binding.cluster_id for binding in bindings] == [
        "active-1",
        "cluster-1",
        "cluster-2",
        "cluster-3",
        "cluster-4",
        "idle-0",
    ]
    by_cluster_id = {binding.cluster_id: binding for binding in bindings}
    assert by_cluster_id["active-1"].active is True
    assert by_cluster_id["active-1"].tenant_id == "tenant-1"
    assert by_cluster_id["cluster-1"].tenant_id is None
    assert by_cluster_id["cluster-1"].active is False
    assert by_cluster_id["cluster-1"].status == TidbAuthBindingStatus.CREATING
    assert by_cluster_id["cluster-1"].password == "pw-1"
    assert by_cluster_id["cluster-1"].qdrant_endpoint == "https://qdrant-1.example"
    assert by_cluster_id["cluster-2"].qdrant_endpoint is None
    assert by_cluster_id["cluster-3"].qdrant_endpoint is None
    assert by_cluster_id["cluster-4"].qdrant_endpoint == "https://qdrant-4.example"


def test_create_clusters_handles_empty_batch_and_creator_error_cleanly(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service = TidbBindingService(SQLAlchemyTidbBindingRepository(sqlite_session_factory))
    empty_creator = _RecordingClusterCreator(batches=[[]])
    service.replenish_idle(2, cluster_creator=empty_creator)
    assert len(empty_creator.calls) == 1
    failing_creator = _RecordingClusterCreator(error=RuntimeError("tidb upstream unavailable"))
    with pytest.raises(RuntimeError, match="tidb upstream unavailable"):
        service.replenish_idle(2, cluster_creator=failing_creator)
    with sqlite_session_factory() as session:
        assert session.scalars(select(TidbAuthBinding)).all() == []


def test_create_clusters_rolls_back_partial_batch_on_write_error(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.execute(
            text(
                """
                CREATE TRIGGER fail_second_cluster
                BEFORE INSERT ON tidb_auth_bindings
                WHEN NEW.cluster_id = 'cluster-fail'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated db write failure');
                END;
                """
            )
        )

    creator = _RecordingClusterCreator(
        batches=[
            [
                ProvisionedTidbCluster(
                    cluster_id="cluster-ok",
                    cluster_name="name-ok",
                    account="root",
                    password="pw-ok",
                ),
                ProvisionedTidbCluster(
                    cluster_id="cluster-fail",
                    cluster_name="name-fail",
                    account="root",
                    password="pw-fail",
                ),
            ]
        ]
    )

    service = TidbBindingService(SQLAlchemyTidbBindingRepository(sqlite_session_factory))
    with pytest.raises(IntegrityError, match="simulated db write failure"):
        service.replenish_idle(2, batch_size=2, cluster_creator=creator)
    with sqlite_session_factory() as session:
        assert session.scalars(select(TidbAuthBinding)).all() == []


def test_create_tidb_serverless_clusters_breaks_on_database_error(
    unbound_session_factory: sessionmaker[Session],
) -> None:
    creator = _RecordingClusterCreator(error=AssertionError("creator should not be called"))

    service = TidbBindingService(SQLAlchemyTidbBindingRepository(unbound_session_factory))
    with pytest.raises(UnboundExecutionError):
        service.replenish_idle(2, cluster_creator=creator)
    assert creator.calls == []


def test_create_tidb_serverless_task_entrypoint_respects_flag_and_session_factory(
    sqlite_session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with config_overrides_context(CREATE_TIDB_SERVICE_JOB_ENABLED=False, TIDB_SERVERLESS_NUMBER=5):
        create_tidb_serverless_task()

    disabled_output = capsys.readouterr().out
    assert "Start create tidb serverless task." in disabled_output
    assert "Create tidb serverless task success latency:" not in disabled_output

    _seed_binding(sqlite_session_factory, cluster_id="idle-1", active=False)
    from unittest.mock import patch

    with (
        patch("extensions.ext_application_services.application_services") as registry,
        config_overrides_context(CREATE_TIDB_SERVICE_JOB_ENABLED=True, TIDB_SERVERLESS_NUMBER=1),
    ):
        registry.return_value.knowledge.vectors.tidb = TidbBindingService(
            SQLAlchemyTidbBindingRepository(sqlite_session_factory)
        )
        create_tidb_serverless_task()

    enabled_output = capsys.readouterr().out
    assert "Start create tidb serverless task." in enabled_output
    assert "Create tidb serverless task success latency:" in enabled_output
