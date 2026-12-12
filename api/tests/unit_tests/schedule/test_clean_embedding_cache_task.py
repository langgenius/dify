"""Unit tests for the embedding cache cleanup task, on the shared SQLite database."""

import importlib.util
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from models.dataset import Embedding
from tests.helpers.unit.config_override import apply_config_overrides

CLEAN_DAYS = 30


class _CeleryStub:
    def task(self, *_args: object, **_kwargs: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
        def decorator(func: Callable[..., object]) -> Callable[..., object]:
            return func

        return decorator


class _AppStub(ModuleType):
    celery = _CeleryStub()


@pytest.fixture
def task_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # ``import app`` builds the whole Flask app; load a private copy against a Celery stub instead,
    # so the stub cannot leak through the schedule package's import cache.
    path = Path(__file__).resolve().parents[3] / "schedule" / "clean_embedding_cache_task.py"
    spec = importlib.util.spec_from_file_location("_test_clean_embedding_cache_task", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "app", _AppStub("app"))
        spec.loader.exec_module(module)
    apply_config_overrides(monkeypatch, PLAN_SANDBOX_CLEAN_DAY_SETTING=CLEAN_DAYS)
    return module


def _embedding(embedding_id: str, *, created_at: datetime) -> Embedding:
    embedding = Embedding(
        model_name="text-embedding-3-small",
        # One hash per row, so rows never collide on the (model_name, hash, provider_name) unique index.
        hash=f"hash-{embedding_id}",
        embedding=b"\x00",
        provider_name="openai",
    )
    embedding.id = embedding_id
    embedding.created_at = created_at
    return embedding


def _remaining_ids(session_maker: sessionmaker[Session]) -> set[str]:
    with session_maker() as session:
        return set(session.scalars(select(Embedding.id)).all())


def test_task_deletes_old_embeddings_and_keeps_recent_ones(
    task_module: ModuleType,
    sqlite_session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The task compares against a naive local ``datetime.now()``, so the fixtures use the same clock.
    now = datetime.now()
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _embedding("old-1", created_at=now - timedelta(days=CLEAN_DAYS + 1)),
                _embedding("old-2", created_at=now - timedelta(days=CLEAN_DAYS + 90)),
                _embedding("recent", created_at=now - timedelta(days=1)),
                _embedding("almost-old", created_at=now - timedelta(days=CLEAN_DAYS - 1)),
            ]
        )

    task_module.clean_embedding_cache_task()

    assert _remaining_ids(sqlite_session_factory) == {"recent", "almost-old"}
    assert "Cleaned embedding cache from db success latency" in capsys.readouterr().out


def test_task_drains_old_embeddings_in_batches_with_one_short_session_each(
    task_module: ModuleType,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(task_module, "DELETE_BATCH_SIZE", 2)
    now = datetime.now()
    old = now - timedelta(days=CLEAN_DAYS + 1)
    with sqlite_session_factory.begin() as session:
        session.add_all([_embedding(f"old-{index}", created_at=old - timedelta(minutes=index)) for index in range(5)])
        session.add(_embedding("recent", created_at=now - timedelta(days=1)))

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    deletes: list[str] = []
    checked_out_at_commit: list[int] = []

    def record_delete(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if statement.lstrip().upper().startswith("DELETE"):
            deletes.append(statement)

    def record_commit(_conn: object) -> None:
        checked_out_at_commit.append(pool.checkedout())

    event.listen(sqlite_engine, "before_cursor_execute", record_delete)
    event.listen(sqlite_engine, "commit", record_commit)
    try:
        task_module.clean_embedding_cache_task()
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_delete)
        event.remove(sqlite_engine, "commit", record_commit)

    assert _remaining_ids(sqlite_session_factory) == {"recent"}
    # The raw SQL deletes one row per statement: 5 old rows means 5 DELETE statements.
    assert len(deletes) == 5
    # 5 old rows with a batch size of 2: batches of 2, 2 and 1 each commit on their own single
    # connection, then an empty probe writes nothing, and nothing stays checked out afterwards.
    assert checked_out_at_commit == [1, 1, 1]
    assert pool.checkedout() == 0
