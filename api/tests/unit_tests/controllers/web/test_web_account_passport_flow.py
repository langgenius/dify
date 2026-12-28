from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Unauthorized

from constants import COOKIE_NAME_ACCESS_TOKEN, COOKIE_NAME_WEBAPP_ACCESS_TOKEN, HEADER_NAME_PASSPORT
from controllers.web import bp, passport, wraps
from enums import DeploymentEdition, WebAppAccessMode
from extensions.ext_application_services import ApplicationServices
from libs.passport import PassportService
from models.enums import CustomizeTokenStrategy
from models.model import App, AppMode, AppModelConfig, EndUser, Site
from repositories.web_passport_repository import WebPassportRepository
from repositories.webapp_access_query_repository import WebAppAccessQueryRepository
from services.enterprise.base import EnterpriseRequest
from services.web_authentication_adapters import PassportWebAppSessionGateway
from services.web_identity_service import WebIdentityService
from services.web_passport_gateways import PassportTokenGateway
from services.web_passport_service import WebPassportAccountExchangeDisabledError, WebPassportService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.unit_tests.web_identity_fakes import ACCOUNT_ID, WebAccounts, webapp_login_claims


class PublicAppAccess:
    def find_app_id_by_code(self, app_code: str) -> str | None:
        raise AssertionError(f"Unused: {app_code}")

    def get_access_mode(self, *, app_id: str | None, app_code: str | None) -> WebAppAccessMode:
        del app_id, app_code
        return WebAppAccessMode.PUBLIC

    def requires_permission_check(self, app_id: str) -> bool:
        del app_id
        return False

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        raise AssertionError(f"Public App should not require user permission: {user_id}, {app_id}")


@dataclass(frozen=True)
class IdentityFlow:
    signer: PassportService
    accounts: WebAccounts
    services: ApplicationServices
    reader_only_passport: WebPassportService[tuple[App, EndUser]]
    app_sessions: PassportWebAppSessionGateway


@pytest.fixture
def identity_flow(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    application_service_graph: ApplicationServices,
) -> IdentityFlow:
    apply_config_overrides(
        monkeypatch,
        SECRET_KEY="test-web-passport-signing-key-with-32-bytes",
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
        COOKIE_DOMAIN="",
    )
    for code in ("app-a", "app-b"):
        app_model = App(tenant_id=str(uuid4()), name=code, mode=AppMode.CHAT, enable_site=True, enable_api=False)
        sqlite_session.add(app_model)
        sqlite_session.flush()
        config = AppModelConfig(app_id=app_model.id)
        sqlite_session.add(config)
        sqlite_session.flush()
        app_model.app_model_config_id = config.id
        sqlite_session.add(
            Site(
                app_id=app_model.id,
                code=code,
                title=code,
                default_language="en-US",
                customize_token_strategy=CustomizeTokenStrategy.UUID,
            )
        )
    sqlite_session.commit()
    accounts = WebAccounts()
    identity = WebIdentityService(accounts=accounts, allow_console_login=True, allow_webapp_login=False)
    signer = PassportService()
    sessions = PassportWebAppSessionGateway(
        sessions=WebAppAccessQueryRepository(session_factory=sqlite_session_factory),
        app_access=PublicAppAccess(),
        identities=identity,
    )

    def service(enabled: bool) -> WebPassportService[tuple[App, EndUser]]:
        return WebPassportService(
            passports=WebPassportRepository(
                session_factory=sqlite_session_factory, generate_session_id=lambda: str(uuid4())
            ),
            auth=application_service_graph.webapp_access,
            tokens=PassportTokenGateway(passport=signer),
            identities=identity,
            account_passports_enabled=enabled,
            now=lambda: datetime.now(UTC),
            access_token_expire_minutes=60,
        )

    services = replace(application_service_graph, web_identity=identity, web_passport=service(True))
    monkeypatch.setitem(app.extensions, "application_services", services)
    return IdentityFlow(signer, accounts, services, service(False), sessions)


def test_internal_account_passports_are_redacted_app_scoped_and_reuse_mapping(
    app: Flask,
    identity_flow: IdentityFlow,
) -> None:
    signer, accounts = identity_flow.signer, identity_flow.accounts
    services = identity_flow.services
    login = signer.issue(webapp_login_claims())
    tokens: list[str] = []
    end_user_ids: list[str] = []
    for code in ("app-a", "app-b", "app-a"):
        token = services.web_passport.issue_for_account(app_code=code, access_token=login).access_token
        claims = signer.verify(token)
        assert "account_id" not in claims
        assert "user_id" not in claims
        assert ACCOUNT_ID not in claims.values()
        tokens.append(token)
        with app.test_request_context(
            "/conversations",
            headers={
                "X-App-Code": code,
                HEADER_NAME_PASSPORT: token,
                "Cookie": f"{COOKIE_NAME_WEBAPP_ACCESS_TOKEN}={login}",
            },
        ):
            _, end_user = wraps.decode_jwt_token()
        end_user_ids.append(end_user.id)
        assert end_user.account_id == ACCOUNT_ID
    assert end_user_ids[0] == end_user_ids[2]
    assert end_user_ids[0] != end_user_ids[1]
    with app.test_request_context("/conversations", headers={"X-App-Code": "app-b", HEADER_NAME_PASSPORT: tokens[0]}):
        with pytest.raises(Unauthorized, match="another web app"):
            wraps.decode_jwt_token()
    accounts.status = "banned"
    with app.test_request_context("/conversations", headers={"X-App-Code": "app-a", HEADER_NAME_PASSPORT: tokens[0]}):
        with pytest.raises(Unauthorized, match="unavailable"):
            wraps.decode_jwt_token()


@pytest.mark.parametrize(
    ("enabled", "old_passport"),
    [(enabled, old_passport) for enabled in (True, False) for old_passport in (None, "invalid-passport")],
)
@pytest.mark.parametrize("edition", list(DeploymentEdition))
def test_public_passport_keeps_user_id_restoration_with_account_cookie_and_missing_or_invalid_passport(
    app: Flask,
    identity_flow: IdentityFlow,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    old_passport: str | None,
    edition: DeploymentEdition,
) -> None:
    signer = identity_flow.signer
    if not enabled:
        services = replace(identity_flow.services, web_passport=identity_flow.reader_only_passport)
        monkeypatch.setitem(app.extensions, "application_services", services)
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=edition,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=enabled,
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
    )
    with app.test_request_context("/passport?user_id=legacy-session", headers={"X-App-Code": "app-a"}):
        first = passport.PassportResource().get()["access_token"]
    first_id = signer.verify(first)["end_user_id"]
    user = sqlite_session.get(EndUser, first_id)
    assert user is not None
    user.name = "Existing visitor"
    sqlite_session.commit()
    login = signer.issue({"sub": "Console API Passport", "user_id": ACCOUNT_ID, "exp": 2_000_000_000})
    headers = {"X-App-Code": "app-a", "Cookie": f"{COOKIE_NAME_ACCESS_TOKEN}={login}"}
    if old_passport:
        headers[HEADER_NAME_PASSPORT] = old_passport
    with app.test_request_context("/passport?user_id=legacy-session", headers=headers):
        recovered = passport.PassportResource().get()["access_token"]
    assert signer.verify(recovered)["end_user_id"] == first_id
    sqlite_session.refresh(user)
    assert user.account_id is None
    assert user.name == "Existing visitor"
    assert user.session_id == "legacy-session"


@pytest.mark.parametrize("login_account", [ACCOUNT_ID, "8a3e045b-9051-4e12-8431-93786413c002", None])
def test_account_passport_requires_matching_webapp_cookie_after_issuance_rollback(
    app: Flask,
    identity_flow: IdentityFlow,
    monkeypatch: pytest.MonkeyPatch,
    login_account: str | None,
) -> None:
    signer = identity_flow.signer
    services = identity_flow.services
    initial_login = signer.issue(webapp_login_claims())
    original = services.web_passport.issue_for_account(app_code="app-a", access_token=initial_login).access_token
    reader_only_services = replace(services, web_passport=identity_flow.reader_only_passport)
    monkeypatch.setitem(app.extensions, "application_services", reader_only_services)
    headers = {"X-App-Code": "app-a", HEADER_NAME_PASSPORT: original}
    if login_account:
        web_login = signer.issue(webapp_login_claims(user_id=login_account))
        headers["Cookie"] = f"{COOKIE_NAME_WEBAPP_ACCESS_TOKEN}={web_login}"
    with app.test_request_context("/conversations", headers=headers):
        assert identity_flow.app_sessions.verify(
            token=original, app_code="app-a", user_id=None, account_id=login_account
        ) is (login_account == ACCOUNT_ID)
        if login_account == ACCOUNT_ID:
            _, user = wraps.decode_jwt_token()
            assert user.account_id == ACCOUNT_ID
        else:
            with pytest.raises(Unauthorized):
                wraps.decode_jwt_token()
    with pytest.raises(WebPassportAccountExchangeDisabledError):
        identity_flow.reader_only_passport.issue_for_account(app_code="app-a", access_token=initial_login)


def test_internal_account_issuance_does_not_bind_existing_guest(
    app: Flask,
    identity_flow: IdentityFlow,
    sqlite_session: Session,
) -> None:
    signer = identity_flow.signer
    services = identity_flow.services
    with app.test_request_context("/passport?user_id=legacy-session", headers={"X-App-Code": "app-a"}):
        guest = passport.PassportResource().get()["access_token"]
    guest_id = signer.verify(guest)["end_user_id"]
    login = signer.issue(webapp_login_claims())
    account = services.web_passport.issue_for_account(app_code="app-a", access_token=login).access_token
    assert signer.verify(account)["end_user_id"] != guest_id
    stored = sqlite_session.get(EndUser, guest_id)
    assert stored is not None
    assert stored.account_id is None
    with app.test_request_context("/conversations", headers={"X-App-Code": "app-a", HEADER_NAME_PASSPORT: guest}):
        _, user = wraps.decode_jwt_token()
        assert user.id == guest_id


@pytest.mark.parametrize(
    "credential",
    [
        "missing",
        "console-cookie",
        "bearer",
        "console-token",
        "enterprise-token",
        "expired",
        "tampered",
        "other-account",
    ],
)
def test_account_passport_rejects_missing_or_invalid_webapp_cookie(
    app: Flask, identity_flow: IdentityFlow, credential: str
) -> None:
    signer = identity_flow.signer
    services = identity_flow.services
    login = signer.issue(webapp_login_claims())
    token = services.web_passport.issue_for_account(app_code="app-a", access_token=login).access_token
    console_login = signer.issue({"sub": "Console API Passport", "user_id": ACCOUNT_ID, "exp": 2_000_000_000})
    headers = {"X-App-Code": "app-a", HEADER_NAME_PASSPORT: token}
    if credential == "console-cookie":
        headers["Cookie"] = f"{COOKIE_NAME_ACCESS_TOKEN}={console_login}"
    elif credential == "bearer":
        headers["Authorization"] = f"Bearer {login}"
    elif credential != "missing":
        invalid_cookie = {
            "console-token": console_login,
            "enterprise-token": signer.issue(
                webapp_login_claims(sub="Web API Passport", token_source="webapp_login_token")
            ),
            "expired": signer.issue(webapp_login_claims(exp=1)),
            "tampered": "invalid-signature",
            "other-account": signer.issue(webapp_login_claims(user_id=str(uuid4()))),
        }[credential]
        headers["Cookie"] = f"{COOKIE_NAME_WEBAPP_ACCESS_TOKEN}={invalid_cookie}"
    with app.test_request_context("/conversations", headers=headers), pytest.raises(Unauthorized):
        wraps.decode_jwt_token()


def test_console_session_cannot_override_matching_webapp_cookie(app: Flask, identity_flow: IdentityFlow) -> None:
    signer = identity_flow.signer
    services = identity_flow.services
    login = signer.issue(webapp_login_claims())
    token = services.web_passport.issue_for_account(app_code="app-a", access_token=login).access_token
    other_console = signer.issue({"sub": "Console API Passport", "user_id": str(uuid4()), "exp": 2_000_000_000})
    with app.test_request_context(
        "/conversations",
        headers={
            "X-App-Code": "app-a",
            HEADER_NAME_PASSPORT: token,
            "Authorization": f"Bearer {other_console}",
            "Cookie": f"{COOKIE_NAME_ACCESS_TOKEN}={other_console}; {COOKIE_NAME_WEBAPP_ACCESS_TOKEN}={login}",
        },
    ):
        _, end_user = wraps.decode_jwt_token()
        assert end_user.account_id == ACCOUNT_ID


@pytest.mark.parametrize(
    ("mode", "decision", "status", "code"),
    [
        ("private", True, 200, None),
        ("private", False, 401, "web_app_access_denied"),
        ("private_all", False, 401, "web_app_access_denied"),
        ("private", "false", 503, "web_app_access_unavailable"),
        ("private", None, 503, "web_app_access_unavailable"),
        ("sso_verified", True, 401, "end_user_login_required"),
        ("invalid_mode_marker", True, 503, "web_app_access_unavailable"),
        ({"invalid_mode_marker": True}, True, 503, "web_app_access_unavailable"),
        (httpx.ReadTimeout("invalid_mode_marker"), True, 503, "web_app_access_unavailable"),
    ],
)
# spec: webapp-auth-and-passport/ee-account-passport-requires-an-explicit-decision-for-restricted-apps
# spec: webapp-auth-and-passport/ee-invalid-access-policy-responses-cannot-grant-access
def test_account_passport_uses_one_validated_policy(
    identity_flow: IdentityFlow,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    mode: object,
    decision: object,
    status: int,
    code: str | None,
) -> None:
    flask = _get_passport_web_app()
    monkeypatch.setitem(flask.extensions, "application_services", identity_flow.services)
    monkeypatch.setattr(identity_flow.services.webapp_access, "_webapp_auth_enabled", True)
    modes = iter([mode, "sso_verified"])
    checked = False

    def request(_method: str, path: str, *, params: dict[str, str]) -> object:
        nonlocal checked
        if path == "/webapp/access-mode/id":
            current = next(modes)
            if isinstance(current, Exception):
                raise current
            return {"accessMode": current}
        assert path == "/webapp/permission"
        assert params["userId"] == ACCOUNT_ID
        checked = True
        return {"result": decision}

    monkeypatch.setattr(EnterpriseRequest, "send_request", request)
    client = flask.test_client()
    client.set_cookie(COOKIE_NAME_WEBAPP_ACCESS_TOKEN, identity_flow.signer.issue(webapp_login_claims()))
    response = client.get("/api/passport?mode=end_user", headers={"X-App-Code": "app-a"})
    assert response.status_code == status, response.data
    assert checked == (mode in ("private", "private_all"))
    assert "invalid_mode_marker" not in response.text + caplog.text
    assert sqlite_session.scalar(sa.select(sa.func.count()).select_from(EndUser)) == int(status == 200)
    if code:
        assert response.get_json()["code"] == code
        assert "access_token" not in response.get_json()
    else:
        assert identity_flow.signer.verify(response.get_json()["access_token"])["token_source"] == "webapp_account"


_PASSPORT_WEB_APP: Flask | None = None


def _get_passport_web_app() -> Flask:
    global _PASSPORT_WEB_APP
    if _PASSPORT_WEB_APP is None:
        flask = Flask(__name__)
        flask.register_blueprint(bp)
        _PASSPORT_WEB_APP = flask
    return _PASSPORT_WEB_APP
