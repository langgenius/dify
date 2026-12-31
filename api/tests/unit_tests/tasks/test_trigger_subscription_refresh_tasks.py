"""Configured trigger refresh thresholds keep freshly renewed 1-hour tokens and
leases from being re-selected as due."""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from configs import dify_config
from repositories.trigger.subscription_repository import TriggerSubscriptionRepository
from services.trigger.subscription_service import TriggerSubscriptionSnapshot
from tests.unit_tests.repositories.trigger.test_subscription_repository import _persist, _snapshot

NOW = 1_700_000_000


def _due_ids(
    sqlite_session_factory: sessionmaker[Session],
    subscriptions: list[TriggerSubscriptionSnapshot],
) -> set[str]:
    _persist(sqlite_session_factory, *subscriptions)
    repository = TriggerSubscriptionRepository(session_factory=sqlite_session_factory)
    rows = repository.list_due_for_refresh(
        credential_due_at=NOW + dify_config.TRIGGER_PROVIDER_CREDENTIAL_THRESHOLD_SECONDS,
        subscription_due_at=NOW + dify_config.TRIGGER_PROVIDER_SUBSCRIPTION_THRESHOLD_SECONDS,
        after_id=None,
        limit=50,
    )
    return {row.subscription_id for row in rows}


def test_configured_thresholds_do_not_reselect_freshly_renewed_one_hour_rows(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    fresh_oauth = replace(_snapshot(), credential_expires_at=NOW + 3600, expires_at=-1)
    due_oauth = replace(_snapshot(), credential_expires_at=NOW + 200, expires_at=-1)
    never_oauth = replace(_snapshot(), credential_expires_at=-1, expires_at=-1)
    fresh_lease = replace(_snapshot(), credential_expires_at=-1, expires_at=NOW + 3600)
    due_lease = replace(_snapshot(), credential_expires_at=-1, expires_at=NOW + 200)
    never_lease = replace(_snapshot(), credential_expires_at=-1, expires_at=-1)

    due = _due_ids(
        sqlite_session_factory,
        [fresh_oauth, due_oauth, never_oauth, fresh_lease, due_lease, never_lease],
    )

    assert due == {due_oauth.id, due_lease.id}

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0
