"""Generic inner API write service and contracts for the account domain.

Invariants:
    - Creating an account always checks case-insensitive email uniqueness and provisions
      its matching ``human_input_contact_identities`` row in the same database transaction.
    - Deleting an account removes its workspace memberships and external integrations
      atomically in the same database transaction.
    - Returned projections never expose ``password`` or ``password_salt``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from services.account.inner_query_service import InnerAccountRecord


class InnerAccountCommandError(Exception):
    """Base application error for inner account write operations."""


class InnerAccountNotFoundError(InnerAccountCommandError):
    """Raised when a target account does not exist."""


class InnerAccountEmailConflictError(InnerAccountCommandError):
    """Raised when an email address is already taken by another account."""


@dataclass(frozen=True, slots=True)
class InnerAccountCreateInput:
    """Validated input for creating a Dify account via inner API."""

    name: str
    email: str
    status: str = "active"
    password: str | None = None
    password_salt: str | None = None
    interface_language: str = "en-US"
    interface_theme: str = "light"
    timezone: str = "UTC"


@dataclass(frozen=True, slots=True)
class InnerAccountUpdateInput:
    """Validated partial update for an existing Dify account.

    ``None`` leaves the corresponding column unchanged.
    """

    name: str | None = None
    email: str | None = None
    status: str | None = None
    password: str | None = None
    password_salt: str | None = None
    interface_language: str | None = None
    timezone: str | None = None


class InnerAccountCommandRepository(Protocol):
    """Write persistence port for inner account lifecycle operations."""

    def create_account_record(self, data: InnerAccountCreateInput) -> InnerAccountRecord: ...

    def update_account_record(self, account_id: str, data: InnerAccountUpdateInput) -> InnerAccountRecord: ...

    def delete_account_record(self, account_id: str) -> tuple[str, ...]: ...


class InnerAccountCommandService:
    """Thin write application service for inner account lifecycle operations."""

    def __init__(
        self,
        *,
        repository: InnerAccountCommandRepository,
        invalidate_token_cache: Callable[[str], None] | None = None,
    ) -> None:
        self._repository = repository
        self._invalidate_token_cache = invalidate_token_cache

    def create(self, data: InnerAccountCreateInput) -> InnerAccountRecord:
        """Create an account and its account-backed human-input contact identity atomically.

        Preconditions:
            ``data.email`` is non-empty and not already used by an existing account.
        Postconditions:
            Persists both rows in one transaction and returns ``InnerAccountRecord`` without
            password fields; raises ``InnerAccountEmailConflictError`` on duplicate email.
        """
        return self._repository.create_account_record(data)

    def update(self, account_id: str, data: InnerAccountUpdateInput) -> InnerAccountRecord:
        """Apply partial updates to an existing account.

        Preconditions:
            ``account_id`` is a canonical UUID string; if ``data.email`` is set it must not
            belong to another account.
        Postconditions:
            Commits updated fields (keeping ``normalized_email`` synchronized when ``email``
            changes) and returns the updated ``InnerAccountRecord``.
        """
        return self._repository.update_account_record(account_id, data)

    def delete(self, account_id: str) -> None:
        """Atomically delete an account, its workspace memberships, and its integrations.

        Preconditions:
            ``account_id`` is a canonical UUID string referring to an existing account.
        Postconditions:
            Removes the account and dependent join/integration rows in one transaction;
            raises ``InnerAccountNotFoundError`` if the account does not exist.
        """
        revoked_hashes = self._repository.delete_account_record(account_id)
        if self._invalidate_token_cache is not None:
            for token_hash in revoked_hashes:
                self._invalidate_token_cache(token_hash)
