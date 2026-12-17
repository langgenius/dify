"""Tests for the interrupted-session reconciler beat sweeper (Task 5).

The reconciler is a backstop/notifier, not the mechanism that sets
``interrupted`` -- that is already derived on read (Task 3's
``get_session_view``: ``is_working(state) and not session_lock.exists(sid)``).
This task finds sessions stuck in a working state with no live advance lock
past ``DIFY_BUILDER_MAX_ADVANCE_SECONDS`` of staleness, publishes an
``interrupted`` signal to the progress bus for any live SSE to re-sync, and
logs. It must NOT mutate committed session state and must NOT re-enqueue.

Uses the same SQLite-backed ``SqlDifyBuilderRepository`` seed pattern as
``test_engine_on_sql_repo.py``/``test_advance_task.py``, using the configured
``session_factory`` and patching the task module's outbound seams
(``naive_utc_now``, ``session_lock.exists``, ``progress_bus.publish``).
"""

from datetime import timedelta

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

import schedule.dify_builder_reconcile_task as mod
from configs import dify_config
from core.dify_builder.models import ConversationItem, DifyBuilderContext, EntryMode, Session
from core.dify_builder.state import PcState
from libs.datetime_utils import naive_utc_now
from services.dify_builder.repository import SqlDifyBuilderRepository

TENANT_ID = "11111111-1111-1111-1111-111111111111"
APP_ID = "22222222-2222-2222-2222-222222222222"
ACCOUNT_ID = "33333333-3333-3333-3333-333333333333"


def _seed(repo: SqlDifyBuilderRepository, state: PcState) -> Session:
    s = Session(
        app_id=APP_ID,
        tenant_id=TENANT_ID,
        owner_account_id=ACCOUNT_ID,
        entry_mode=EntryMode.FIX,
        current_state=state,
    )
    repo.create_session(s, DifyBuilderContext(), [ConversationItem(kind="run-context", seq=0)])
    return s


def test_reconcile_flags_stale_working_session_with_no_live_lock(
    monkeypatch: pytest.MonkeyPatch, repo: SqlDifyBuilderRepository
) -> None:
    a = _seed(repo, PcState.FIX_VERIFY)  # working, no lock -> flagged
    b = _seed(repo, PcState.FIX_VERIFY)  # working, live lock -> skipped
    c = _seed(repo, PcState.FIX_AWAIT_VERIFY)  # waiting -> never considered

    real_now = naive_utc_now()
    monkeypatch.setattr(
        mod,
        "naive_utc_now",
        lambda: real_now + timedelta(seconds=2 * dify_config.DIFY_BUILDER_MAX_ADVANCE_SECONDS),
    )
    monkeypatch.setattr(mod.session_lock, "exists", lambda sid: sid == b.id)

    published: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(mod.progress_bus, "publish", lambda sid, ev: published.append((sid, ev)))

    count = mod.reconcile_interrupted_sessions()

    assert count == 1
    assert published == [(a.id, {"kind": "error", "error": "interrupted"})]
    assert c.id  # sanity: C was seeded (and never touched)


def test_reconcile_empty_sweep_when_nothing_stale(
    monkeypatch: pytest.MonkeyPatch, repo: SqlDifyBuilderRepository
) -> None:
    _seed(repo, PcState.FIX_VERIFY)  # working, freshly seeded -> not stale

    monkeypatch.setattr(mod.session_lock, "exists", lambda _sid: False)

    published: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(mod.progress_bus, "publish", lambda sid, ev: published.append((sid, ev)))

    count = mod.reconcile_interrupted_sessions()

    assert count == 0
    assert published == []


def test_reconcile_uses_configured_session_factory_and_releases_connection(
    sqlite_engine: Engine, repo: SqlDifyBuilderRepository
) -> None:
    _seed(repo, PcState.FIX_VERIFY)

    checkouts = 0
    checked_out = 0

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        nonlocal checkouts, checked_out
        checkouts += 1
        checked_out += 1

    def _on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        nonlocal checked_out
        checked_out -= 1

    event.listen(sqlite_engine, "checkout", _on_checkout)
    event.listen(sqlite_engine, "checkin", _on_checkin)
    try:
        count = mod.reconcile_interrupted_sessions()
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)
        event.remove(sqlite_engine, "checkin", _on_checkin)

    assert count == 0
    assert checkouts == 1
    assert checked_out == 0
