from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from enums import WebAppAccessMode
from services.entities.passport_entities import (
    EndUserRecord,
    WebAppGrant,
    WebAppRecord,
    WebPassportEndUserResolution,
    WebPassportIdentity,
    WebPassportRequest,
)
from services.web_passport_service import (
    WebAppAuthType,
    WebPassportAccessDeniedError,
    WebPassportAccountExchangeDisabledError,
    WebPassportAuthenticationRequiredError,
    WebPassportAuthGateway,
    WebPassportNotFoundError,
    WebPassportRepository,
    WebPassportService,
    WebPassportTokenGateway,
    WebPassportUnauthorizedError,
)
from tests.unit_tests.web_identity_fakes import ACCOUNT_ID, web_identities, webapp_login_claims

APP = WebAppRecord(site_id="site-1", app_id="app-1", tenant_id="tenant-1", app_code="app-code")
NOW = datetime(2026, 8, 13, 12, 0, tzinfo=UTC)


class PassportRepository(WebPassportRepository[str]):
    def __init__(self) -> None:
        self.app: WebAppRecord | None = APP
        self.active = True
        self.resolution = WebPassportEndUserResolution(app_active=True, end_user=EndUserRecord(id="end-user-1"))
        self.account_calls: list[tuple[WebAppRecord, str]] = []
        self.standard_calls: list[tuple[WebAppRecord, str | None]] = []
        self.authenticated_calls: list[tuple[WebAppRecord, str | None, str | None]] = []
        self.events: list[str] = []

    def get_identity(self, app_id: str, app_code: str, end_user_id: str | None) -> WebPassportIdentity[str] | None:
        if (app_id, app_code) != (APP.app_id, APP.app_code) or not end_user_id:
            return None
        return WebPassportIdentity(app_id, app_code, "session", None, end_user_id)

    def is_app_quota_disabled(self, *, tenant_id: str, app_id: str, app_code: str) -> bool:
        assert (tenant_id, app_id, app_code) == (APP.tenant_id, APP.app_id, APP.app_code)
        return False

    def get_active_web_app(self, app_code: str) -> WebAppRecord | None:
        assert app_code == "app-code"
        return self.app

    def is_web_app_active(self, app: WebAppRecord) -> bool:
        assert app == APP
        self.events.append("active")
        return self.active

    def resolve_account_end_user(self, app: WebAppRecord, account_id: str) -> WebPassportEndUserResolution:
        self.account_calls.append((app, account_id))
        return self.resolution

    def resolve_standard_end_user(self, app: WebAppRecord, session_id: str | None) -> WebPassportEndUserResolution:
        self.standard_calls.append((app, session_id))
        return self.resolution

    def resolve_authenticated_end_user(
        self, app: WebAppRecord, *, end_user_id: str | None, session_id: str | None
    ) -> WebPassportEndUserResolution:
        self.authenticated_calls.append((app, end_user_id, session_id))
        return self.resolution


class PassportAuth(WebPassportAuthGateway):
    def __init__(self) -> None:
        self.allowed = True
        self.enabled = False
        self.auth_type = WebAppAuthType.INTERNAL
        self.enabled_calls = 0
        self.auth_type_calls: list[str] = []
        self.events: list[str] = []

    def get_access_mode(self, *, app_id: str | None, app_code: str | None) -> WebAppAccessMode:
        assert app_code == APP.app_code
        return self.get_configured_access_mode(app_id=app_id or APP.app_id)

    def require_passport_user(self, *, app_id: str, grant: WebAppGrant) -> None:
        assert app_id == APP.app_id
        if not self.allowed and grant.access_mode != WebAppAccessMode.PUBLIC:
            raise WebPassportAccessDeniedError()

    def is_user_allowed(self, *, app_id: str, user_id: str) -> bool:
        assert app_id == APP.app_id
        assert user_id == ACCOUNT_ID
        return self.allowed

    def is_webapp_auth_enabled(self) -> bool:
        self.enabled_calls += 1
        return self.enabled

    def get_configured_access_mode(self, *, app_id: str) -> WebAppAccessMode:
        self.auth_type_calls.append(app_id)
        self.events.append("auth_type")
        return {
            WebAppAuthType.INTERNAL: WebAppAccessMode.PRIVATE,
            WebAppAuthType.EXTERNAL: WebAppAccessMode.SSO_VERIFIED,
            WebAppAuthType.PUBLIC: WebAppAccessMode.PUBLIC,
        }[self.auth_type]


class PassportTokens(WebPassportTokenGateway):
    def __init__(self) -> None:
        self.claims: dict[str, object] = {}
        self.token = "issued-token"
        self.rejected = False
        self.verify_calls: list[str] = []
        self.issue_calls: list[dict[str, object]] = []

    def verify(self, token: str) -> Mapping[str, object]:
        self.verify_calls.append(token)
        if self.rejected:
            raise WebPassportUnauthorizedError("Invalid token.")
        return self.claims

    def issue(self, payload: Mapping[str, object]) -> str:
        self.issue_calls.append(dict(payload))
        return self.token


def _service(
    *,
    repository: PassportRepository | None = None,
    auth: PassportAuth | None = None,
    tokens: PassportTokens | None = None,
    account_passports_enabled: bool = True,
) -> tuple[WebPassportService[str], PassportRepository, PassportAuth, PassportTokens]:
    if repository is None:
        repository = PassportRepository()
    if auth is None:
        auth = PassportAuth()
    if tokens is None:
        tokens = PassportTokens()
    service = WebPassportService(
        passports=repository,
        auth=auth,
        tokens=tokens,
        identities=web_identities(),
        account_passports_enabled=account_passports_enabled,
        now=lambda: NOW,
        access_token_expire_minutes=60,
    )
    return service, repository, auth, tokens


def _request(*, user_session_id: str | None = None, access_token: str | None = None) -> WebPassportRequest:
    return WebPassportRequest(app_code="app-code", user_session_id=user_session_id, access_token=access_token)


def test_issue_creates_anonymous_user_and_standard_passport() -> None:
    service, repository, _auth, tokens = _service()

    result = service.issue(_request())

    assert result.access_token == "issued-token"
    assert repository.standard_calls == [(APP, None)]
    assert tokens.issue_calls == [
        {
            "iss": "app-1",
            "sub": "Web API Passport",
            "app_id": "app-1",
            "app_code": "app-code",
            "end_user_id": "end-user-1",
        }
    ]


def test_issue_preserves_legacy_anonymous_session_restoration() -> None:
    service, repository, _auth, _tokens = _service()

    service.issue(_request(user_session_id="existing-session"))

    assert repository.standard_calls == [(APP, "existing-session")]


def test_issue_returns_not_found_for_inactive_app() -> None:
    repository = PassportRepository()
    repository.app = None
    service, _repository, auth, _tokens = _service(repository=repository)

    with pytest.raises(WebPassportNotFoundError):
        service.issue(_request())

    assert auth.enabled_calls == 0


def test_issue_revalidates_app_after_enterprise_io() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.INTERNAL
    tokens = PassportTokens()
    tokens.claims = {
        "token_source": "webapp_login_token",
        "sub": "Web API Passport",
        "user_id": ACCOUNT_ID,
        "exp": 2_000_000_000,
        "auth_type": "internal",
        "session_id": "session-1",
    }
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    repository.active = False
    repository.events = auth.events

    with pytest.raises(WebPassportNotFoundError):
        service.issue(_request(access_token="login-token"))

    assert auth.auth_type_calls == [APP.app_id]
    assert auth.events == ["auth_type", "active"]
    assert repository.authenticated_calls == []
    assert tokens.issue_calls == []


def test_issue_returns_not_found_when_app_becomes_inactive_before_user_creation() -> None:
    service, repository, _auth, tokens = _service()
    repository.resolution = WebPassportEndUserResolution(
        app_active=False,
        end_user=None,
    )

    with pytest.raises(WebPassportNotFoundError):
        service.issue(_request())

    assert tokens.issue_calls == []


@pytest.mark.parametrize("auth_type", [WebAppAuthType.INTERNAL, WebAppAuthType.EXTERNAL])
def test_issue_requires_login_for_private_webapp(auth_type: WebAppAuthType) -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = auth_type
    service, _repository, _auth, _tokens = _service(auth=auth)

    with pytest.raises(WebPassportAuthenticationRequiredError):
        service.issue(_request())


def test_issue_rejects_wrong_login_token_source() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.INTERNAL
    tokens = PassportTokens()
    tokens.claims = {"token_source": "other"}
    service, _repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    with pytest.raises(WebPassportUnauthorizedError, match="token source"):
        service.issue(_request(access_token="login-token"))


@pytest.mark.parametrize("auth_type", [WebAppAuthType.INTERNAL, WebAppAuthType.EXTERNAL])
def test_private_webapp_rejects_valid_account_login_token(auth_type: WebAppAuthType) -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = auth_type
    tokens = PassportTokens()
    tokens.claims = webapp_login_claims()
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    with pytest.raises(WebPassportUnauthorizedError, match="Invalid web app login token source."):
        service.issue(_request(access_token="account-login-token"))

    assert repository.account_calls == repository.authenticated_calls == []
    assert tokens.issue_calls == []


def test_issue_rejects_auth_type_mismatch() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.EXTERNAL
    tokens = PassportTokens()
    tokens.claims = {
        "token_source": "webapp_login_token",
        "sub": "Web API Passport",
        "user_id": ACCOUNT_ID,
        "exp": 2_000_000_000,
        "auth_type": "internal",
        "session_id": "session-1",
    }
    service, _repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    with pytest.raises(WebPassportAuthenticationRequiredError, match="external"):
        service.issue(_request(access_token="login-token"))


def test_issue_exchanges_enterprise_token_after_user_resolution() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.EXTERNAL
    tokens = PassportTokens()
    tokens.claims = {
        "token_source": "webapp_login_token",
        "user_id": "external-user",
        "end_user_id": "stale-end-user",
        "session_id": "session-1",
        "sub": "Web API Passport",
        "auth_type": "external",
        "exp": 2_000_000_000,
    }
    tokens.token = "enterprise-token"
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)
    repository.resolution = WebPassportEndUserResolution(
        app_active=True,
        end_user=EndUserRecord(id="end-user-by-session"),
    )

    result = service.issue(_request(access_token="login-token"))

    assert result.access_token == "enterprise-token"
    assert repository.authenticated_calls == [(APP, "stale-end-user", "session-1")]
    assert tokens.issue_calls == [
        {
            "iss": "site-1",
            "sub": "Web API Passport",
            "app_id": "app-1",
            "app_code": "app-code",
            "user_id": "external-user",
            "end_user_id": "end-user-by-session",
            "auth_type": "external",
            "granted_at": int(NOW.timestamp()),
            "token_source": "webapp",
            "exp": 2_000_000_000,
        }
    ]


def test_issue_requires_session_id_when_enterprise_user_is_missing() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.EXTERNAL
    tokens = PassportTokens()
    tokens.claims = {
        "token_source": "webapp_login_token",
        "sub": "Web API Passport",
        "user_id": "external-user",
        "exp": 2_000_000_000,
        "auth_type": "external",
    }
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)
    repository.resolution = WebPassportEndUserResolution(
        app_active=True,
        end_user=None,
    )

    with pytest.raises(WebPassportNotFoundError, match="Missing session_id"):
        service.issue(_request(access_token="login-token"))


def test_public_webapp_does_not_use_incidental_login_to_switch_identity() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.PUBLIC
    tokens = PassportTokens()
    tokens.claims = {
        "token_source": "webapp_login_token",
        "sub": "Web API Passport",
        "auth_type": "internal",
        "user_id": ACCOUNT_ID,
        "exp": 2_000_000_000,
    }
    tokens.token = "public-token"
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    service.issue(_request(access_token="login-token"))

    assert tokens.verify_calls == []
    assert repository.account_calls == []
    assert tokens.issue_calls[0]["iss"] == "app-1"


@pytest.mark.parametrize("rejected", [True, False], ids=["unverifiable-token", "account-login-token"])
def test_public_webapp_ignores_foreign_bearer_token(rejected: bool) -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = WebAppAuthType.PUBLIC
    tokens = PassportTokens()
    tokens.rejected = rejected
    tokens.claims = webapp_login_claims()
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    result = service.issue(_request(user_session_id="session-1", access_token="proxy-token"))

    assert result.access_token == "issued-token"
    assert tokens.verify_calls == []
    assert repository.standard_calls == [(APP, "session-1")]
    assert "token_source" not in tokens.issue_calls[0]


@pytest.mark.parametrize("auth_type", [WebAppAuthType.INTERNAL, WebAppAuthType.EXTERNAL])
def test_private_webapp_rejects_unverifiable_bearer_token(auth_type: WebAppAuthType) -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = auth_type
    tokens = PassportTokens()
    tokens.rejected = True
    service, repository, _auth, _tokens = _service(auth=auth, tokens=tokens)

    with pytest.raises(WebPassportUnauthorizedError, match="Invalid token"):
        service.issue(_request(access_token="proxy-token"))

    assert repository.standard_calls == repository.authenticated_calls == []
    assert tokens.issue_calls == []


def test_internal_account_issuance_never_exposes_account_identity() -> None:
    service, repository, _, tokens = _service()
    tokens.claims = webapp_login_claims(exp=int(NOW.timestamp()) + 120)
    service.issue_for_account(app_code=APP.app_code, access_token="webapp-login")
    assert repository.account_calls == [(APP, ACCOUNT_ID)]
    assert repository.standard_calls == []
    payload = tokens.issue_calls[0]
    assert payload["token_source"] == "webapp_account"
    assert payload["exp"] == tokens.claims["exp"]
    assert "account_id" not in payload
    assert "user_id" not in payload
    assert ACCOUNT_ID not in payload.values()


def test_account_passport_expiration_is_bounded_by_passport_lifetime() -> None:
    service, _, _, tokens = _service()
    tokens.claims = webapp_login_claims()
    service.issue_for_account(app_code=APP.app_code, access_token="webapp-login")
    assert tokens.issue_calls[0]["exp"] == int(NOW.timestamp()) + 3600


def test_private_app_rejects_account_before_creating_mapping() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.allowed = False
    service, repository, _, tokens = _service(auth=auth)
    tokens.claims = webapp_login_claims()
    with pytest.raises(WebPassportAccessDeniedError, match="cannot access"):
        service.issue_for_account(app_code=APP.app_code, access_token="webapp-login")
    assert repository.account_calls == []
    assert tokens.issue_calls == []


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("access_token", [None, "account-login", "expired-account-login"])
def test_public_passport_keeps_session_hint_independently_of_account_feature(
    enabled: bool,
    access_token: str | None,
) -> None:
    service, repository, _, tokens = _service(account_passports_enabled=enabled)
    service.issue(_request(user_session_id="legacy-session", access_token=access_token))
    assert repository.standard_calls == [(APP, "legacy-session")]
    assert repository.account_calls == []
    assert tokens.verify_calls == []
    assert "token_source" not in tokens.issue_calls[0]


def test_disabled_account_issuance_rejects_internal_exchange_without_falling_back_to_guest() -> None:
    service, repository, _, tokens = _service(account_passports_enabled=False)
    with pytest.raises(WebPassportAccountExchangeDisabledError):
        service.issue_for_account(app_code=APP.app_code, access_token="account-login")
    assert repository.account_calls == repository.standard_calls == []
    assert tokens.verify_calls == tokens.issue_calls == []


@pytest.mark.parametrize("auth_type", [WebAppAuthType.INTERNAL, WebAppAuthType.EXTERNAL])
@pytest.mark.parametrize("enabled", [True, False])
def test_enterprise_login_keeps_legacy_session_mapping(auth_type: WebAppAuthType, enabled: bool) -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.auth_type = auth_type
    service, repository, _, tokens = _service(auth=auth, account_passports_enabled=enabled)
    tokens.claims = {
        "sub": "Web API Passport",
        "token_source": "webapp_login_token",
        "user_id": ACCOUNT_ID,
        "auth_type": auth_type.value,
        "session_id": "legacy-session",
        "exp": 2_000_000_000,
    }
    service.issue(_request(access_token="ee-login"))
    assert repository.authenticated_calls == [(APP, None, "legacy-session")]
    assert repository.account_calls == repository.standard_calls == []
    assert tokens.issue_calls[0]["token_source"] == "webapp"


def test_internal_enterprise_login_requires_explicit_permission_before_resolving_user() -> None:
    auth = PassportAuth()
    auth.enabled = True
    auth.allowed = False
    service, repository, _, tokens = _service(auth=auth)
    tokens.claims = {
        "sub": "Web API Passport",
        "token_source": "webapp_login_token",
        "user_id": ACCOUNT_ID,
        "auth_type": WebAppAuthType.INTERNAL.value,
        "session_id": "existing-session",
        "exp": 2_000_000_000,
    }

    with pytest.raises(WebPassportAccessDeniedError):
        service.issue(_request(access_token="ee-login"))
    assert repository.authenticated_calls == tokens.issue_calls == []


def test_internal_account_issuance_requires_login() -> None:
    service, repository, _, _ = _service()
    with pytest.raises(WebPassportAuthenticationRequiredError):
        service.issue_for_account(app_code=APP.app_code, access_token="")
    assert repository.standard_calls == repository.account_calls == []


@pytest.mark.parametrize("missing", [None, "user_id", "auth_type", "granted_at"])
def test_private_passport_requires_complete_grant(missing: str | None) -> None:
    service, _, auth, tokens = _service()
    auth.enabled = True
    tokens.claims = {
        "sub": "Web API Passport",
        "app_id": APP.app_id,
        "app_code": APP.app_code,
        "end_user_id": "actor",
        "token_source": "webapp",
        "auth_type": "internal",
        "user_id": ACCOUNT_ID,
        "granted_at": 1,
    }
    if missing is None:
        identity = service.resolve_identity(app_code=APP.app_code, passport="token", login_token=None, user_id=None)
        assert identity.value == "actor"
        assert identity.grant == WebAppGrant(WebAppAccessMode.PRIVATE, ACCOUNT_ID, datetime.fromtimestamp(1, UTC))
        return

    del tokens.claims[missing]
    with pytest.raises(
        WebPassportAccessDeniedError if missing == "granted_at" else WebPassportAuthenticationRequiredError
    ):
        service.resolve_identity(app_code=APP.app_code, passport="token", login_token=None, user_id=None)


@pytest.mark.parametrize("mode", [WebAppAuthType.INTERNAL, WebAppAuthType.EXTERNAL])
def test_passport_rejects_mismatched_login_type(mode: WebAppAuthType) -> None:
    service, _, auth, tokens = _service()
    auth.enabled = True
    auth.auth_type = mode
    tokens.claims = {
        "sub": "Web API Passport",
        "app_id": APP.app_id,
        "app_code": APP.app_code,
        "end_user_id": "actor",
        "token_source": "webapp",
        "auth_type": "external" if mode == WebAppAuthType.INTERNAL else "internal",
        "user_id": ACCOUNT_ID,
        "granted_at": 1,
    }
    with pytest.raises(WebPassportAuthenticationRequiredError):
        service.resolve_identity(app_code=APP.app_code, passport="token", login_token=None, user_id=None)
