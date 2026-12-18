"""Framework-neutral values shared by Account authentication use cases."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from constants.account_auth import LoginMode
from services.entities.account_entities import AccountPasswordDigest, AccountSessionTokens


class EmailCodeChallengeStatus(StrEnum):
    VERIFIED = "verified"
    INVALID_TOKEN = "invalid_token"
    EMAIL_MISMATCH = "email_mismatch"
    INVALID_CODE = "invalid_code"
    EXHAUSTED = "exhausted"


class RefreshAccountStatus(StrEnum):
    READY = "ready"
    NOT_FOUND = "not_found"
    BANNED = "banned"


@dataclass(frozen=True, slots=True)
class LoginAccountSnapshot:
    id: str
    email: str
    status: str
    password_hash: str | None
    password_salt: str | None


@dataclass(frozen=True, slots=True)
class LoginInvitation:
    account_id: str
    workspace_id: str
    email: str


@dataclass(frozen=True, slots=True)
class PasswordLoginCompletion:
    """``verified_password_hash`` is the stored hash the password was checked against, or None when
    an invitation sets the first password; the login completes only while it is still stored."""

    account_id: str
    verified_password_hash: str | None
    password: AccountPasswordDigest | None
    activate_pending_account: bool
    initialized_at: datetime | None

    def __post_init__(self) -> None:
        if self.activate_pending_account != (self.initialized_at is not None):
            raise ValueError("pending-account activation requires an initialization timestamp")


@dataclass(frozen=True, slots=True)
class AccountSessionPreparation:
    logged_in_at: datetime
    ip_address: str
    activate_pending_account: bool


@dataclass(frozen=True, slots=True)
class PasswordLoginCommand:
    email: str
    password: str
    invite_token: str | None
    ip_address: str
    mode: LoginMode = LoginMode.CONSOLE


@dataclass(frozen=True, slots=True)
class EmailCodeSendCommand:
    email: str
    language: str | None
    turnstile_token: str | None
    ip_address: str
    mode: LoginMode = LoginMode.CONSOLE


@dataclass(frozen=True, slots=True)
class EmailCodeLoginCommand:
    """Email-code sign-in; ``invite_token`` is the invitation link being accepted, or ``None``."""

    email: str
    code: str
    token: str
    turnstile_token: str | None
    language: str | None
    timezone: str | None
    ip_address: str
    mode: LoginMode = LoginMode.CONSOLE
    invite_token: str | None = None


@dataclass(frozen=True, slots=True)
class PasswordLoginResult:
    tokens: AccountSessionTokens | None
    # None when End User or invitation sign-in does not query workspace membership.
    workspace_found: bool | None
