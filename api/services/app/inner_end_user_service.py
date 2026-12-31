"""Generic inner API service and contracts for end users in the app domain.

Invariant:
    ``get_or_create`` serializes creation against the parent ``apps`` row (``FOR UPDATE``)
    so concurrent requests for the same ``(tenant_id, app_id, type, session_id)`` do not
    create duplicate end-user rows.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from services.inner_query_types import dedupe_ids


class InnerEndUserAppNotFoundError(Exception):
    """Raised when the target app does not exist in the specified tenant."""


@dataclass(frozen=True, slots=True)
class InnerEndUserRecord:
    """Read/write projection of a Dify end user."""

    id: str
    tenant_id: str
    app_id: str | None
    type: str
    external_user_id: str | None
    name: str | None
    is_anonymous: bool
    session_id: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerEndUserGetOrCreateInput:
    """Validated input for idempotently resolving or creating an app-scoped end user."""

    tenant_id: str
    app_id: str
    type: str
    session_id: str
    name: str = ""
    external_user_id: str | None = None
    is_anonymous: bool = True


class InnerEndUserRepository(Protocol):
    """Persistence port for inner end-user read and get-or-create operations."""

    def get_end_user(self, end_user_id: str) -> InnerEndUserRecord | None: ...

    def batch_get_end_users(self, ids: Sequence[str]) -> tuple[InnerEndUserRecord, ...]: ...

    def get_or_create_end_user(self, data: InnerEndUserGetOrCreateInput) -> tuple[InnerEndUserRecord, bool]: ...


class InnerEndUserService:
    """Thin application service for inner end-user operations."""

    def __init__(self, *, repository: InnerEndUserRepository) -> None:
        self._repository = repository

    def get(self, end_user_id: str) -> InnerEndUserRecord | None:
        """Fetch a single end user by UUID."""
        return self._repository.get_end_user(end_user_id)

    def batch_get(self, ids: Sequence[str]) -> tuple[InnerEndUserRecord, ...]:
        """Batch-fetch end users by deduplicated UUIDs."""
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_end_users(unique_ids)

    def get_or_create(self, data: InnerEndUserGetOrCreateInput) -> tuple[InnerEndUserRecord, bool]:
        """Idempotently find or create an app-scoped end user.

        Preconditions:
            ``data.app_id`` belongs to ``data.tenant_id``.
        Postconditions:
            Returns ``(record, created)``; raises ``InnerEndUserAppNotFoundError`` if the
            app does not exist in ``data.tenant_id``.
        """
        return self._repository.get_or_create_end_user(data)
