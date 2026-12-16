"""
Scheduled task to batch-update API token last_used_at timestamps.

Instead of updating the database on every request, token usage is recorded
in Redis as lightweight SET keys (api_token_active:{scope}:{token}).
This task runs periodically (default every 30 minutes) to flush those
records into the database in a single batch operation.
"""

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import click
from celery import shared_task
from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory
from extensions.ext_redis import redis_client
from models.model import ApiToken
from services.api_token_service import ACTIVE_TOKEN_KEY_PREFIX

logger = logging.getLogger(__name__)


class ActiveTokenStore(Protocol):
    def scan_iter(self, *, match: str, count: int) -> Iterable[str | bytes]: ...

    def get(self, name: str | bytes) -> str | bytes | None: ...

    def delete(self, *names: str | bytes) -> int: ...


class _RedisActiveTokenStore:
    def scan_iter(self, *, match: str, count: int) -> Iterable[str | bytes]:
        return redis_client.scan_iter(match=match, count=count)

    def get(self, name: str | bytes) -> str | bytes | None:
        return redis_client.get(name)

    def delete(self, *names: str | bytes) -> int:
        return int(redis_client.delete(*names))


@dataclass(frozen=True, slots=True)
class _ActiveTokenUsage:
    token: str
    scope: str | None
    usage_time: datetime


@dataclass(frozen=True, slots=True)
class ApiTokenLastUsedUpdateResult:
    scanned: int
    updated: int
    had_entries: bool


def update_api_token_last_used(
    session_maker: sessionmaker[Session],
    *,
    active_token_store: ActiveTokenStore | None = None,
) -> ApiTokenLastUsedUpdateResult:
    """Scan active API token keys and flush their ``last_used_at`` timestamps in short transactions."""
    store = active_token_store if active_token_store is not None else _RedisActiveTokenStore()
    updated_count = 0
    scanned_count = 0

    try:
        # Collect all active token keys and their values (the actual usage timestamps)
        token_entries: list[_ActiveTokenUsage] = []
        keys_to_delete: list[str | bytes] = []

        for key in store.scan_iter(match=f"{ACTIVE_TOKEN_KEY_PREFIX}*", count=200):
            if isinstance(key, bytes):
                key = key.decode("utf-8")
            scanned_count += 1

            # Read the value (ISO timestamp recorded at actual request time)
            value = store.get(key)
            if not value:
                keys_to_delete.append(key)
                continue

            if isinstance(value, bytes):
                value = value.decode("utf-8")

            try:
                usage_time = datetime.fromisoformat(value)
            except (ValueError, TypeError):
                logger.warning("Invalid timestamp in key %s: %s", key, value)
                keys_to_delete.append(key)
                continue

            # Parse token info from key: api_token_active:{scope}:{token}
            suffix = key[len(ACTIVE_TOKEN_KEY_PREFIX) :]
            parts = suffix.split(":", 1)
            if len(parts) == 2:
                scope_str, token = parts
                scope = None if scope_str == "None" else scope_str
                token_entries.append(_ActiveTokenUsage(token=token, scope=scope, usage_time=usage_time))
            keys_to_delete.append(key)

        if not token_entries:
            click.echo(click.style("batch_update_api_token_last_used: no active tokens found.", fg="yellow"))
            # Still clean up any invalid keys
            if keys_to_delete:
                store.delete(*keys_to_delete)
            return ApiTokenLastUsedUpdateResult(scanned=scanned_count, updated=updated_count, had_entries=False)

        # Update each token in its own short transaction to avoid long transactions
        for entry in token_entries:
            with session_maker.begin() as session:
                stmt = (
                    update(ApiToken)
                    .where(
                        ApiToken.token == entry.token,
                        ApiToken.type == entry.scope,
                        (ApiToken.last_used_at.is_(None) | (ApiToken.last_used_at < entry.usage_time)),
                    )
                    .values(last_used_at=entry.usage_time)
                )
                result = session.execute(stmt)
                if isinstance(result, CursorResult) and result.rowcount > 0:
                    updated_count += 1

        # Delete processed keys from Redis
        if keys_to_delete:
            store.delete(*keys_to_delete)

    except Exception:
        logger.exception("batch_update_api_token_last_used failed")

    return ApiTokenLastUsedUpdateResult(scanned=scanned_count, updated=updated_count, had_entries=True)


@shared_task(queue="api_token")
def batch_update_api_token_last_used() -> None:
    """
    Batch update last_used_at for all recently active API tokens.

    Scans Redis for api_token_active:* keys, parses the token and scope
    from each key, and performs a batch database update.
    """
    click.echo(click.style("batch_update_api_token_last_used: start.", fg="green"))
    start_at = time.perf_counter()

    result = update_api_token_last_used(session_maker=session_factory.get_session_maker())
    if not result.had_entries:
        return

    elapsed = time.perf_counter() - start_at
    click.echo(
        click.style(
            f"batch_update_api_token_last_used: done. "
            f"scanned={result.scanned}, updated={result.updated}, elapsed={elapsed:.2f}s",
            fg="green",
        )
    )
