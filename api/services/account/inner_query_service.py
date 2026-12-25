"""Generic inner API read service and contracts for the account domain.

Invariant:
    Read projections in this module never expose ``password`` or ``password_salt``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.inner_query_types import PageResult, SortOrder, dedupe_ids


class AccountSortField(StrEnum):
    CREATED_AT = "created_at"
    ID = "id"
    NAME = "name"
    EMAIL = "email"


@dataclass(frozen=True, slots=True)
class InnerAccountRecord:
    """Read projection of a Dify account without password hash or salt."""

    id: str
    name: str
    email: str
    normalized_email: str | None
    avatar: str | None
    interface_language: str | None
    interface_theme: str | None
    timezone: str | None
    status: str
    last_login_at: datetime | None
    last_login_ip: str | None
    last_active_at: datetime
    initialized_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerAccountSearchParams:
    """Filter, sort, and pagination parameters for inner account search."""

    id_in: tuple[str, ...] | None = None
    id_not_in: tuple[str, ...] | None = None
    email: str | None = None
    email_match: str | None = None
    email_icontains: str | None = None
    name_icontains: str | None = None
    keyword: str | None = None
    status: str | None = None
    workspace_id: str | None = None
    sort_by: AccountSortField = AccountSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = 0
    limit: int = 20
    include_count: bool = True


class InnerAccountQueryRepository(Protocol):
    """Read-only persistence port for inner account queries."""

    def search_accounts(self, params: InnerAccountSearchParams) -> PageResult[InnerAccountRecord]: ...

    def batch_get_accounts(self, ids: Sequence[str]) -> tuple[InnerAccountRecord, ...]: ...

    def get_account_record(self, account_id: str) -> InnerAccountRecord | None: ...


class InnerAccountQueryService:
    """Thin read-only application service for inner account queries."""

    def __init__(self, *, repository: InnerAccountQueryRepository) -> None:
        self._repository = repository

    def search(self, params: InnerAccountSearchParams) -> PageResult[InnerAccountRecord]:
        """Search accounts with generic filters, sorting, and offset pagination.

        Preconditions:
            ``params.offset >= 0`` and ``params.limit >= 1``.
        Postconditions:
            Returns a ``PageResult`` of ``InnerAccountRecord`` without credential fields.
        """
        return self._repository.search_accounts(params)

    def batch_get(self, ids: Sequence[str]) -> tuple[InnerAccountRecord, ...]:
        """Fetch accounts matching the deduplicated ``ids`` sequence.

        Preconditions:
            ``ids`` contains canonical UUID strings.
        Postconditions:
            Returns matching ``InnerAccountRecord`` items; empty input avoids persistence I/O.
        """
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_accounts(unique_ids)

    def get(self, account_id: str) -> InnerAccountRecord | None:
        """Fetch a single account by ID.

        Preconditions:
            ``account_id`` is a canonical UUID string.
        Postconditions:
            Returns the ``InnerAccountRecord`` if found, otherwise ``None``.
        """
        return self._repository.get_account_record(account_id)
