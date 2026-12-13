"""Unit tests for the OAuth access token retention task, on the shared SQLite database."""

import importlib.util
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.oauth import OAuthAccessToken
from tests.helpers.unit.config_override import apply_config_overrides

RETENTION_DAYS = 30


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
    path = Path(__file__).resolve().parents[3] / "schedule" / "clean_oauth_access_tokens_task.py"
    spec = importlib.util.spec_from_file_location("_test_clean_oauth_access_tokens_task", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "app", _AppStub("app"))
        spec.loader.exec_module(module)
    return module


def _token(token_id: str, *, expires_at: datetime, revoked_at: datetime | None = None) -> OAuthAccessToken:
    token = OAuthAccessToken(
        subject_email="user@example.com",
        subject_issuer="dify:account",
        account_id="11111111-1111-1111-1111-111111111111",
        client_id="difyctl",
        # One device per row, so unrevoked rows never collide on the per-device unique index.
        device_label=f"device-{token_id}",
        prefix="dfoa_",
        token_hash=f"hash-{token_id}",
        expires_at=expires_at,
        revoked_at=revoked_at,
    )
    token.id = token_id
    return token


def _remaining_ids(session_maker: sessionmaker[Session]) -> set[str]:
    with session_maker() as session:
        return set(session.scalars(select(OAuthAccessToken.id)).all())


def test_cleanup_deletes_old_revoked_and_zombie_tokens_and_keeps_recent_ones(
    task_module: ModuleType,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    now = datetime.now(UTC)
    old = now - timedelta(days=RETENTION_DAYS + 1)
    recent = now - timedelta(days=1)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _token("old-revoked", expires_at=old, revoked_at=old),
                # Zombie: expired before the cutoff and never revoked.
                _token("old-zombie", expires_at=old),
                # Expired long ago but revoked recently: revoked_at is what counts.
                _token("recently-revoked", expires_at=old, revoked_at=recent),
                _token("recently-expired", expires_at=recent),
                _token("active", expires_at=now + timedelta(days=1)),
            ]
        )

    deleted = task_module.clean_oauth_access_tokens(sqlite_session_factory, cutoff=now - timedelta(days=RETENTION_DAYS))

    assert deleted == 2
    assert _remaining_ids(sqlite_session_factory) == {"recently-revoked", "recently-expired", "active"}


def test_cleanup_drains_candidates_across_batches(
    task_module: ModuleType,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    now = datetime.now(UTC)
    old = now - timedelta(days=RETENTION_DAYS + 1)
    with sqlite_session_factory.begin() as session:
        session.add_all([_token(f"zombie-{index}", expires_at=old) for index in range(5)])
        session.add(_token("active", expires_at=now + timedelta(days=1)))

    deleted = task_module.clean_oauth_access_tokens(
        sqlite_session_factory, cutoff=now - timedelta(days=RETENTION_DAYS), batch_size=2
    )

    assert deleted == 5
    assert _remaining_ids(sqlite_session_factory) == {"active"}


def test_task_reads_retention_from_config_and_reports_the_count(
    task_module: ModuleType,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The Celery task is a thin wrapper: the shared conftest points the global session factory at
    # SQLite, so the task runs on the same database without patching the session.
    apply_config_overrides(monkeypatch, OAUTH_ACCESS_TOKEN_RETENTION_DAYS=RETENTION_DAYS)
    now = datetime.now(UTC)
    with sqlite_session_factory.begin() as session:
        session.add(_token("old-zombie", expires_at=now - timedelta(days=RETENTION_DAYS + 1)))
        session.add(_token("active", expires_at=now + timedelta(days=1)))

    task_module.clean_oauth_access_tokens_task()

    assert _remaining_ids(sqlite_session_factory) == {"active"}
    assert f"Cleaned 1 oauth_access_tokens rows older than {RETENTION_DAYS}d" in capsys.readouterr().out
