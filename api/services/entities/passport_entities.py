"""Framework-neutral data contracts for web passport issuance."""

from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from enums import WebAppAccessMode
from services.entities.account_login_entities import LoginMode


@dataclass(frozen=True, slots=True)
class WebAppGrant:
    """Verified passport claims needed to check current Enterprise access."""

    access_mode: WebAppAccessMode
    user_id: str | None
    granted_at: datetime | None


@dataclass(frozen=True, slots=True)
class WebPassportIdentity[T]:
    """Fields used to verify the passport, paired with the caller's opaque identity."""

    app_id: str
    app_code: str
    session_id: str
    account_id: str | None
    value: T = field(repr=False)
    grant: WebAppGrant | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class WebAppRecord:
    site_id: str
    app_id: str
    tenant_id: str
    app_code: str


@dataclass(frozen=True, slots=True)
class EndUserRecord:
    id: str


@dataclass(frozen=True, slots=True)
class WebPassportEndUserResolution:
    app_active: bool
    end_user: EndUserRecord | None


@dataclass(frozen=True, slots=True)
class WebPassportRequest:
    app_code: str
    user_session_id: str | None
    access_token: str | None
    mode: LoginMode = LoginMode.CONSOLE


@dataclass(frozen=True, slots=True)
class WebPassportResult:
    access_token: str


class WebAppLoginClaims(BaseModel):
    sub: str | None = None
    token_source: str | None = None
    user_id: str | None = None
    end_user_id: str | None = None
    session_id: str | None = None
    auth_type: str | None = None
    exp: int | None = None

    model_config = ConfigDict(extra="ignore")

    @property
    def account_id(self) -> str | None:
        return self.user_id if self.token_source is None or self.auth_type == "internal" else None
