"""Application service for reading and updating the current account profile."""

from typing import Protocol

from enums.account import TenantAccountJoinStatus
from machinery.context import AccountRequestContext, RequestContext
from services.account_errors import AccountNotFoundError
from services.entities.account_entities import AccountProfile, AccountProfileChanges, AccountSnapshot


class AccountProfileStore(Protocol):
    def profile_seat_status(self, account_id: str, *, workspace_id: str | None) -> TenantAccountJoinStatus | None: ...

    def get_profile(self, account_id: str, *, workspace_id: str | None = None) -> AccountProfile | None:
        """Read the Account, membership flags, and optional workspace seat status in one snapshot."""
        ...

    def get(self, account_id: str) -> AccountSnapshot | None: ...

    def update_profile(self, account_id: str, changes: AccountProfileChanges) -> AccountSnapshot | None: ...


class AccountProfileService:
    def __init__(self, *, accounts: AccountProfileStore) -> None:
        self._accounts = accounts

    def console_seat_status(self, context: RequestContext) -> TenantAccountJoinStatus | None:
        """Return the signed-in editor's effective seat, or None if absent, without switching workspaces."""
        return self._accounts.profile_seat_status(context.account_id, workspace_id=context.active_workspace_id or None)

    def get(self, context: AccountRequestContext | RequestContext) -> AccountProfile:
        """Read the admitted Account profile and, for workspace contexts, its current seat status.

        Preconditions: ``context`` identifies an authenticated Account; ``RequestContext`` may
        also supply ``active_workspace_id``.
        Postconditions: returns ``AccountProfile`` without mutating state or querying Billing.
        Raises ``AccountNotFoundError`` when the Account no longer exists.
        """
        workspace_id = context.active_workspace_id or None if isinstance(context, RequestContext) else None
        account = self._accounts.get_profile(context.account_id, workspace_id=workspace_id)
        if account is None:
            raise AccountNotFoundError
        return account

    def update(
        self, context: AccountRequestContext | RequestContext, changes: AccountProfileChanges
    ) -> AccountSnapshot:
        """Apply submitted fields to the admitted Account, without requiring a workspace.

        Empty changes are a read-only no-op. A missing Account raises
        AccountNotFoundError and cannot cause creation or membership changes.
        """
        if changes.has_changes():
            account = self._accounts.update_profile(context.account_id, changes)
        else:
            account = self._accounts.get(context.account_id)
        if account is None:
            raise AccountNotFoundError
        return account
