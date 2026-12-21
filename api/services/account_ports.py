"""Ports used by account application services."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from services.entities.account_access_entities import (
    AccountSessionRevocation,
    AccountSessionSnapshot,
    AccountWorkspaceSnapshot,
)
from services.entities.account_entities import (
    AccountAuthenticationSnapshot,
    AccountCredentials,
    AccountDeletionChallenge,
    AccountEmailResetResult,
    AccountInitialization,
    AccountInitializationResult,
    AccountIntegrationSnapshot,
    AccountPasswordDigest,
    AccountProfileChanges,
    AccountSnapshot,
)


class AccountSnapshotQuery(Protocol):
    def get(self, account_id: str) -> AccountSnapshot | None: ...


class AccountRepository(Protocol):
    def get(self, account_id: str) -> AccountSnapshot | None: ...

    def find_by_email(self, email: str) -> AccountSnapshot | None: ...

    def activate_pending(self, account_id: str, *, initialized_at: datetime) -> None: ...

    def get_credentials(self, account_id: str) -> AccountCredentials | None: ...

    def find_for_authentication(self, email: str) -> AccountAuthenticationSnapshot | None: ...

    def update_profile(self, account_id: str, changes: AccountProfileChanges) -> AccountSnapshot | None: ...

    def update_password(self, account_id: str, password: AccountPasswordDigest) -> AccountSnapshot | None: ...

    def reset_forgotten_password(
        self, account_id: str, password: AccountPasswordDigest, *, expected_email: str
    ) -> AccountSnapshot | None:
        """Replace the password only while the account still has ``expected_email`` in any letter case.

        Returns None without writing when the account is gone or its email changed after the reset
        was verified, so a verified address can no longer reset an account that moved away from it.
        """
        ...

    def initialize(
        self,
        account_id: str,
        initialization: AccountInitialization,
        *,
        invitation_code: str | None,
        workspace_id: str | None,
    ) -> AccountInitializationResult: ...

    def email_in_use(self, email: str, *, account_id: str) -> bool: ...

    def has_active_email(self, email: str) -> bool: ...

    def reset_email(self, account_id: str, *, expected_old_email: str, new_email: str) -> AccountEmailResetResult: ...


class AccountIntegrationRepository(Protocol):
    def find_account_id(self, *, provider: str, open_id: str) -> str | None: ...

    def list_for_account(self, account_id: str) -> list[AccountIntegrationSnapshot]: ...

    def link(self, account_id: str, *, expected_email: str, provider: str, open_id: str) -> bool:
        """Bind the identity while the account still has ``expected_email``, under its row lock.

        Returns False without writing when the account is gone or its email changed after the caller
        resolved it, so a binding an email change removed is never recreated.
        """
        ...


class AccountWorkspaceMembershipQuery(Protocol):
    def list_ids_for_account(self, account_id: str) -> Sequence[str]: ...

    def has_active_membership(self, account_id: str) -> bool: ...


class AccountWorkspaceSnapshotQuery(Protocol):
    def list_account_access_workspaces(self, account_id: str) -> Sequence[AccountWorkspaceSnapshot]: ...


class AccountSessionRepository(Protocol):
    def list_active(
        self,
        *,
        account_id: str,
        active_at: datetime,
        offset: int,
        limit: int,
    ) -> tuple[int, Sequence[AccountSessionSnapshot]]: ...

    def revoke(
        self,
        *,
        account_id: str,
        token_id: str,
        revoked_at: datetime,
    ) -> AccountSessionRevocation: ...


class AccountTokenCacheInvalidator(Protocol):
    def __call__(self, token_hash: str) -> None: ...


class AccountAvatarQuery(Protocol):
    def get_owned_avatar_file_id(self, *, account_id: str, upload_file_id: str) -> str | None:
        """Return the canonical ID of an eligible raster upload owned by the account, if any."""
        ...

    def get_current_avatar_references(self, *, account_ids: Sequence[str]) -> dict[str, str]:
        """Map the supplied IDs to eligible canonical upload IDs or external URLs.

        Omit accounts with missing or ineligible avatars, and apply any active file access scope to uploads.
        """
        ...


class AccountPasswordHasher(Protocol):
    def verify(self, password: str, *, password_hash: str, password_salt: str) -> bool: ...

    def hash(self, password: str) -> AccountPasswordDigest: ...


class AccountPasswordGenerator(Protocol):
    def generate(self) -> str:
        """Return a new random password that ``AccountPasswordHasher.hash`` accepts."""
        ...


class AccountDeletionVerificationGateway(Protocol):
    def create(self, *, account_id: str, email: str) -> AccountDeletionChallenge: ...

    def verify(self, *, account_id: str, token: str, code: str) -> bool: ...


class AccountDeletionVerificationNotifier(Protocol):
    def send(self, *, email: str, code: str, language: str) -> None:
        """Enqueue the verification code with the recipient's selected locale."""
        ...


class AccountDeletionSyncGateway(Protocol):
    def sync(self, *, account_id: str, workspace_ids: Sequence[str]) -> bool: ...


class AccountDeletionScheduler(Protocol):
    def schedule(self, account_id: str) -> None: ...
