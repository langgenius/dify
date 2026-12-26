from collections.abc import Callable
from threading import Thread

import pytest
from click.testing import CliRunner
from flask import Flask, request
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool
from werkzeug.serving import make_server

from commands.vector import add_qdrant_index
from models.dataset import DatasetCollectionBinding
from models.enums import CollectionBindingType


def test_add_qdrant_index_without_bindings(sqlite_engine: Engine) -> None:
    result = CliRunner().invoke(add_qdrant_index)
    assert result.exit_code == 0, result.exception
    assert "No dataset collection bindings found." in result.output
    assert isinstance(sqlite_engine.pool, QueuePool)
    assert sqlite_engine.pool.checkedout() == 0


def test_add_qdrant_index_releases_connection_before_request(
    sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    pytest.importorskip("dify_vdb_qdrant.qdrant_vector")
    with sqlite_session_factory.begin() as session:
        session.add(
            DatasetCollectionBinding(
                provider_name="provider", model_name="model", type=CollectionBindingType.DATASET, collection_name="docs"
            )
        )

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    calls: list[tuple[str, int]] = []
    app = Flask(__name__)

    @app.put("/collections/docs/index")
    def create_index() -> dict[str, object]:
        calls.append((request.get_json()["field_name"], pool.checkedout()))
        return {"result": {"operation_id": 1, "status": "completed"}, "status": "ok", "time": 0.001}

    with make_server("127.0.0.1", 0, app) as server:
        config_overrides(
            QDRANT_URL=f"http://127.0.0.1:{server.server_port}", QDRANT_API_KEY=None, QDRANT_GRPC_ENABLED=False
        )
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            result = CliRunner().invoke(add_qdrant_index, ["--field", "metadata.source"])
        finally:
            server.shutdown()
            thread.join()

    assert result.exit_code == 0, result.exception
    assert calls == [("metadata.source", 0)]
    assert "Created 1 collection indexes." in result.output
