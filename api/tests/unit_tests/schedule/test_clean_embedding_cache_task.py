"""Unit tests for the embedding cache cleanup task, on the shared SQLite database."""

import importlib.util
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Embedding
from tests.helpers.unit.config_override import apply_config_overrides

CLEAN_DAYS = 30


class _CeleryStub:
    def task(self, *_args: object, **_kwargs: object) -> Callable[[Callable[..., object]], Callable[..., object]]:
        def decorator[**P, R](func: Callable[P, R]) -> Callable[P, R]:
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


def test_cleanup_drains_old_embeddings_across_batches(
    task_module: ModuleType, sqlite_session_factory: sessionmaker[Session]
) -> None:
    now = datetime.now()
    old = now - timedelta(days=CLEAN_DAYS + 1)
    with sqlite_session_factory.begin() as session:
        session.add_all([_embedding(f"old-{index}", created_at=old - timedelta(minutes=index)) for index in range(5)])
        session.add(_embedding("recent", created_at=now - timedelta(days=1)))

    # 5 old rows with a batch size of 2 take batches of 2, 2 and 1, then an empty probe.
    deleted = task_module.clean_embedding_cache(
        sqlite_session_factory, cutoff=now - timedelta(days=CLEAN_DAYS), batch_size=2
    )

    assert deleted == 5
    assert _remaining_ids(sqlite_session_factory) == {"recent"}
