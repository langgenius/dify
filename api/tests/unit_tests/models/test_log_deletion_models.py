"""Persistence model and Alembic migration checks for app log deletion."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from models import App, AppLogDeletionTask, AppMode

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_OTHER_APP_ID = "33333333-3333-3333-3333-333333333333"
_ACCOUNT_ID = "44444444-4444-4444-4444-444444444444"


@pytest.fixture
def sqlite_session_factory() -> Iterator[sessionmaker[Session]]:
    engine = sa.create_engine("sqlite:///:memory:")
    cast(sa.Table, App.__table__).create(engine)
    cast(sa.Table, AppLogDeletionTask.__table__).create(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _make_task(*, app_id: str = _APP_ID, status: str = "pending") -> AppLogDeletionTask:
    return AppLogDeletionTask(
        id=str(uuid4()),
        tenant_id=_TENANT_ID,
        app_id=app_id,
        log_kind="workflow",
        actor_type="service_api_token",
        requested_by=_ACCOUNT_ID,
        status=status,
        filters_snapshot={"created_at__after": "2026-01-01T00:00:00Z", "created_at__before": "2026-06-01T00:00:00Z"},
        cutoff_at=datetime(2026, 6, 1, 0, 0, 0),
    )


def test_app_enable_api_log_deletion_defaults_to_false(sqlite_session_factory: sessionmaker[Session]) -> None:
    app = App(
        tenant_id=_TENANT_ID,
        name="Test App",
        mode=AppMode.WORKFLOW,
        enable_site=False,
        enable_api=True,
    )
    app.id = _APP_ID
    with sqlite_session_factory.begin() as session:
        session.add(app)

    with sqlite_session_factory() as session:
        loaded = session.get(App, _APP_ID)
        assert loaded is not None
        assert loaded.enable_api_log_deletion is False


def test_active_app_partial_unique_index_enforces_single_active_task(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_APP_ID, status="pending"))

    # A second active task for the same app is blocked by the partial unique index.
    with pytest.raises(IntegrityError):
        with sqlite_session_factory.begin() as session:
            session.add(_make_task(app_id=_APP_ID, status="processing"))

    # A concurrent active task for a different app in the same workspace is allowed.
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_OTHER_APP_ID, status="pending"))

    # Terminal tasks do not block creating a new active task for the same app.
    with sqlite_session_factory.begin() as session:
        session.execute(
            sa.update(AppLogDeletionTask).where(AppLogDeletionTask.app_id == _APP_ID).values(status="completed")
        )
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_APP_ID, status="pending"))


def test_alembic_has_single_head_pointing_to_log_deletion_migration() -> None:
    api_dir = Path(__file__).resolve().parents[3]
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(api_dir / "migrations"))
    script = ScriptDirectory.from_config(alembic_cfg)

    heads = script.get_heads()
    assert heads == ["9f4e2c1a7b38"]
