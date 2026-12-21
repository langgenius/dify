"""Account administration requested by a trusted operator such as Dify Enterprise.

Dify Enterprise applies its own admission (licensed seats, single sign-on registration policy,
provisioning protocol rules) before it calls these use cases. They therefore never consult the
self-service registration switch, seat policy, email freeze, default-workspace join or deletion
synchronization, so an administrator's request never calls back into Dify Enterprise.

Invariants every use case keeps:
- Dify derives all stored account state: password digests, normalized email, defaults, timestamps
  and the account-backed contact. Callers supply intent only.
- A new or changed email is refused when another account already holds its identity (exact
  address, normalized value, or a letter-case variant on a row whose normalized value is missing).
  The check runs inside the write transaction; concurrent claims of one identity are not
  serialized.
- An account's changes in one request commit together or not at all.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from domain.accounts.account_status import ManagedStatusTarget
from domain.accounts.errors import InvalidStatusTransitionError
from services.account.contracts import AccountCreation
from services.account_email import normalize_email
from services.account_errors import (
    AccountBannedError,
    AccountClosedError,
    AccountNotFoundError,
    AccountStatusTransitionError,
    InvalidManagedAccountFieldError,
)
from services.account_ports import AccountPasswordGenerator, AccountPasswordHasher
from services.entities.account_entities import AccountPasswordDigest

MAX_ACCOUNT_NAME_LENGTH = 255
MAX_ACCOUNT_EMAIL_LENGTH = 255


@dataclass(frozen=True, slots=True)
class ManagedAccountRecord:
    """The committed state of an account as administrators see it.

    ``interface_language`` and ``timezone`` are None only for legacy rows that never stored them.
    ``initialized_at``, ``last_login_at`` and ``last_login_ip`` are None until the account
    finishes onboarding or first signs in.
    """

    id: str
    name: str
    email: str
    status: str
    interface_language: str | None
    timezone: str | None
    created_at: datetime
    updated_at: datetime
    last_active_at: datetime
    initialized_at: datetime | None
    last_login_at: datetime | None
    last_login_ip: str | None


@dataclass(frozen=True, slots=True)
class SuppliedPassword:
    """Use the administrator's password; Dify validates and hashes it."""

    value: str = field(repr=False)
    kind: Literal["supplied"] = "supplied"


@dataclass(frozen=True, slots=True)
class GeneratedPassword:
    """Let Dify generate a password; ``reveal`` returns it once to the caller, otherwise it stays unknown."""

    reveal: bool
    kind: Literal["generated"] = "generated"


@dataclass(frozen=True, slots=True)
class NoPassword:
    """Create the account without a local password."""

    kind: Literal["none"] = "none"


type InitialPassword = SuppliedPassword | GeneratedPassword | NoPassword
type ReplacementPassword = SuppliedPassword | GeneratedPassword


class ManagedInitialStatus(StrEnum):
    ACTIVE = "active"
    PENDING = "pending"
    BANNED = "banned"


@dataclass(frozen=True, slots=True)
class ManagedAccountProvision:
    """A new account. A None language becomes the default language; a None timezone follows the language."""

    email: str
    name: str
    password: InitialPassword
    status: ManagedInitialStatus
    interface_language: str | None
    timezone: str | None


@dataclass(frozen=True, slots=True)
class ManagedAccountChanges:
    """Changes to one account. A None field stays unchanged."""

    name: str | None = None
    email: str | None = None
    status: ManagedStatusTarget | None = None
    interface_language: str | None = None
    timezone: str | None = None
    password: ReplacementPassword | None = None


@dataclass(frozen=True, slots=True)
class ManagedAccountWrite:
    """Validated changes for the store; ``password`` is already hashed. A None field stays unchanged."""

    name: str | None
    email: str | None
    status: ManagedStatusTarget | None
    interface_language: str | None
    timezone: str | None
    password: AccountPasswordDigest | None


@dataclass(frozen=True, slots=True)
class ManagedAccountChange:
    """The committed account and the email it had before the change."""

    account: ManagedAccountRecord
    previous_email: str


@dataclass(frozen=True, slots=True)
class ManagedAccountResult:
    """An account and, only when the caller asked to see it, the password Dify generated for it."""

    account: ManagedAccountRecord
    generated_password: str | None = field(default=None, repr=False)


class LoginCompletionStatus(StrEnum):
    COMPLETED = "completed"
    NOT_FOUND = "not_found"
    BANNED = "banned"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class LoginCompletion:
    """``account`` is the committed account when ``status`` is completed, otherwise None."""

    status: LoginCompletionStatus
    account: ManagedAccountRecord | None


@dataclass(frozen=True, slots=True)
class ManagedAccountDeletion:
    """The deleted account and the workspaces it belonged to, captured in the deleting transaction."""

    account: ManagedAccountRecord
    workspace_ids: tuple[str, ...]


class ManagedAccountStore(Protocol):
    """Persistence for administrator-requested account changes.

    Every write runs in one transaction that the store owns and commits before returning, and the
    collision check for a new or changed email runs inside that transaction.
    """

    def provision(self, creation: AccountCreation) -> ManagedAccountRecord:
        """Insert the account and its contact.

        Raises ``AccountEmailAlreadyInUseError`` when another account holds the email identity.
        """
        ...

    def apply_changes(self, account_id: str, write: ManagedAccountWrite) -> ManagedAccountChange:
        """Apply every supplied field under the account's row lock, all or nothing.

        An email that differs beyond letter case also drops the account's third-party sign-in
        bindings. An unchanged email skips the collision check.
        Raises ``AccountNotFoundError``, ``AccountEmailAlreadyInUseError`` and the domain's
        ``InvalidStatusTransitionError``.
        """
        ...

    def complete_login(self, account_id: str, *, logged_in_at: datetime, ip_address: str) -> LoginCompletion:
        """Record a sign-in and activate a pending account, unless it is missing, banned or closed."""
        ...

    def delete(self, account_id: str) -> ManagedAccountDeletion:
        """Delete the account, its workspace memberships and its third-party sign-in bindings.

        In each workspace that has an owner, the owner receives the account's apps, datasets and
        KnowledgeFS Spaces and its KnowledgeFS access is revoked; in an ownerless workspace those are
        left as they are. The contact identity is kept. Raises ``AccountNotFoundError`` and
        ``AccountIsWorkspaceOwnerError``; the owner check holds the account's membership rows locked.
        """
        ...

    def resolve(self, email: str) -> ManagedAccountRecord | None:
        """The exact address first, then the oldest equivalent account, then the oldest letter-case variant."""
        ...

    def find_matching_ids(self, email: str) -> Sequence[str]:
        """Every account holding the email identity, oldest first."""
        ...


class LoginFailureReset(Protocol):
    def reset_login_failures(self, email: str) -> None: ...


class ManagedAccountService:
    """Use cases for administrator-requested account changes."""

    def __init__(
        self,
        *,
        accounts: ManagedAccountStore,
        passwords: AccountPasswordHasher,
        password_generator: AccountPasswordGenerator,
        login_failures: LoginFailureReset,
        supported_languages: Collection[str],
        default_timezones: Mapping[str, str],
        validate_email: Callable[[str], str],
        validate_timezone: Callable[[str], str],
        now: Callable[[], datetime],
    ) -> None:
        self._accounts = accounts
        self._passwords = passwords
        self._password_generator = password_generator
        self._login_failures = login_failures
        self._supported_languages = supported_languages
        self._default_timezones = default_timezones
        self._validate_email = validate_email
        self._validate_timezone = validate_timezone
        self._now = now

    def provision(self, provision: ManagedAccountProvision) -> ManagedAccountResult:
        """Create an initialized account.

        Postconditions: the account and its contact exist; the result reveals a generated password
        only for ``GeneratedPassword(reveal=True)``.
        Raises ``InvalidManagedAccountFieldError``, ``InvalidAccountPasswordError``,
        and ``AccountEmailAlreadyInUseError``; nothing is written on failure.
        """
        language = self._language(provision.interface_language) or next(iter(self._supported_languages))
        timezone = self._timezone(provision.timezone) or self._default_timezones.get(language, "UTC")
        plaintext = self._plaintext(provision.password)
        creation = AccountCreation(
            email=self._email(provision.email),
            name=self._name(provision.name),
            interface_language=language,
            interface_theme="light",
            timezone=timezone,
            password=self._passwords.hash(plaintext) if plaintext is not None else None,
            status=provision.status.value,
            initialized_at=self._now(),
        )
        account = self._accounts.provision(creation)
        reveal = isinstance(provision.password, GeneratedPassword) and provision.password.reveal
        return ManagedAccountResult(account=account, generated_password=plaintext if reveal else None)

    def apply_changes(self, account_id: str, changes: ManagedAccountChanges) -> ManagedAccountResult:
        """Apply an administrator's changes to one account atomically.

        Postconditions: every supplied field is committed together; a changed password clears the
        sign-in lockout for both the previous and the new email after the commit, best-effort: a lockout
        store failure is logged and does not fail the request.
        Raises ``InvalidManagedAccountFieldError``, ``InvalidAccountPasswordError``,
        ``AccountNotFoundError``, ``AccountEmailAlreadyInUseError`` and
        ``AccountStatusTransitionError``; nothing is written on failure.
        """
        plaintext = self._plaintext(changes.password)
        write = ManagedAccountWrite(
            name=self._name(changes.name) if changes.name is not None else None,
            email=self._email(changes.email) if changes.email is not None else None,
            status=changes.status,
            interface_language=self._language(changes.interface_language),
            timezone=self._timezone(changes.timezone),
            password=self._passwords.hash(plaintext) if plaintext is not None else None,
        )
        try:
            change = self._accounts.apply_changes(account_id, write)
        except InvalidStatusTransitionError as error:
            raise AccountStatusTransitionError(str(error)) from error
        if write.password is not None:
            for email in dict.fromkeys((change.previous_email.lower(), change.account.email.lower())):
                self._login_failures.reset_login_failures(email)
        reveal = isinstance(changes.password, GeneratedPassword) and changes.password.reveal
        return ManagedAccountResult(account=change.account, generated_password=plaintext if reveal else None)

    def complete_sso_login(self, account_id: str, *, ip_address: str) -> ManagedAccountRecord:
        """Record a trusted single sign-on and activate a pending account.

        Raises ``AccountNotFoundError``, ``AccountBannedError`` or ``AccountClosedError`` without writing.
        """
        completion = self._accounts.complete_login(account_id, logged_in_at=self._now(), ip_address=ip_address)
        if completion.status == LoginCompletionStatus.BANNED:
            raise AccountBannedError()
        if completion.status == LoginCompletionStatus.CLOSED:
            raise AccountClosedError()
        if completion.account is None:
            raise AccountNotFoundError()
        return completion.account

    def resolve(self, email: str) -> ManagedAccountRecord:
        """Resolve a single sign-on or Web app address to one account. Raises ``AccountNotFoundError``."""
        account = self._accounts.resolve(email)
        if account is None:
            raise AccountNotFoundError()
        return account

    def find_matching_ids(self, email: str) -> tuple[str, ...]:
        """Every account holding the email identity, oldest first; empty when none does."""
        return tuple(self._accounts.find_matching_ids(email))

    def delete(self, account_id: str) -> ManagedAccountDeletion:
        """Delete an account that owns no workspace.

        Raises ``AccountNotFoundError`` and ``AccountIsWorkspaceOwnerError``; nothing is deleted on failure.
        """
        return self._accounts.delete(account_id)

    def _plaintext(self, password: InitialPassword | None) -> str | None:
        match password:
            case None | NoPassword():
                return None
            case SuppliedPassword(value=value):
                return value
            case GeneratedPassword():
                return self._password_generator.generate()

    @staticmethod
    def _name(name: str) -> str:
        stripped = name.strip()
        if not stripped or len(stripped) > MAX_ACCOUNT_NAME_LENGTH:
            raise InvalidManagedAccountFieldError(
                "name", f"The name must be between 1 and {MAX_ACCOUNT_NAME_LENGTH} characters."
            )
        return stripped

    def _email(self, email: str) -> str:
        """Both the address and its normalized form must fit the stored columns."""
        try:
            valid = self._validate_email(email)
        except ValueError as error:
            raise InvalidManagedAccountFieldError("email", str(error)) from error
        if max(len(valid), len(normalize_email(valid))) > MAX_ACCOUNT_EMAIL_LENGTH:
            raise InvalidManagedAccountFieldError(
                "email", f"The email must be at most {MAX_ACCOUNT_EMAIL_LENGTH} characters."
            )
        return valid

    def _language(self, language: str | None) -> str | None:
        if language is not None and language not in self._supported_languages:
            raise InvalidManagedAccountFieldError("interface_language", f"{language} is not a supported language.")
        return language

    def _timezone(self, timezone: str | None) -> str | None:
        if timezone is None:
            return None
        try:
            return self._validate_timezone(timezone)
        except ValueError as error:
            raise InvalidManagedAccountFieldError("timezone", str(error)) from error
