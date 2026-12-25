"""Cloud Console and End User admission through real sessions and workspace memberships."""

from base64 import b64encode
from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from controllers.console import bp
from dify_app import DifyApp
from enums import DeploymentEdition
from enums.account import TenantAccountJoinStatus
from extensions import ext_login
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from libs.passport import PassportService
from libs.token import generate_csrf_token
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from services.account.adapters import RedisInvitationTokenStore
from services.account.oauth_service import OAuthProviderGateway
from services.billing_client import billing, saas
from services.email_code_login_challenge import (
    EmailCodeLoginChallengeResult,
    EmailCodeLoginChallengeStatus,
    EmailCodeLoginChallengeStore,
)
from services.entities.account_activation_entities import InvitationToken
from services.entities.account_login_entities import LoginMode
from services.entities.account_oauth_entities import OAuthAuthorizationRequest, OAuthIdentity
from services.workspace import gateways
from services.workspace.contracts import CreatedWorkspace
from tests.helpers.billing_builders import subscription_info
from tests.helpers.unit.account_domain import AccountDomain
from tests.helpers.unit.redis_commands import RedisCommandEmulator

PROFILE_PATH = "/console/api/account/profile"
PASSWORD = "Example-password-2026"


@pytest.fixture(scope="module")
def _console_app() -> DifyApp:
    app = DifyApp(__name__)
    app.register_blueprint(bp)
    ext_login.init_app(app)
    return app


@pytest.fixture
def cloud_console(
    _console_app: DifyApp,
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[DifyApp, AccountDomain]:
    """Bind Cloud services to SQLite and serve account policy and billing responses locally."""
    monkeypatch.setattr(
        saas,
        "account_check_account_in_freeze",
        lambda **_: saas.CheckAccountInFreezeReply(data=False, freezeType=""),
    )
    monkeypatch.setattr(billing, "subscription_get_subscription_info", lambda **_: subscription_info())
    monkeypatch.setattr(
        billing,
        "subscription_batch_get_subscription_plan",
        lambda **_: billing.BatchGetSubscriptionPlanReply(data={}),
    )
    quota = billing.QuotaFeatureInfo(usage=0, limit=0, reset_date=0)
    monkeypatch.setattr(
        billing,
        "quota_get_quota_info",
        lambda **_: billing.QuotaGetInfoReply(trigger_event=quota, api_rate_limit=quota, app_runs=None),
    )
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        SECRET_KEY="console-admission-test-key-with-32-bytes",
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
        COOKIE_DOMAIN="",
        LOGIN_DISABLED=False,
        ALLOW_CREATE_WORKSPACE=True,
        ENABLE_EMAIL_PASSWORD_LOGIN=True,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=True,
    )
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_transport[0],
    )
    monkeypatch.setitem(_console_app.extensions, "application_services", services)
    ext_login.bind_account_loader(_console_app, services.accounts.identity.load_user)
    ext_login.bind_account_only_loader(_console_app, services.accounts.identity.load_account)
    return _console_app, account_domain


def _browser_session(app: DifyApp, account_id: str) -> FlaskClient:
    """Send the admitted Account's signed session cookie and matching CSRF header."""
    client = app.test_client()
    client.set_cookie("access_token", PassportService().issue({"user_id": account_id}))
    csrf_token = generate_csrf_token(account_id)
    client.set_cookie("csrf_token", csrf_token)
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_token
    return client


def _password_login(
    client: FlaskClient, email: str, *, mode: LoginMode = LoginMode.CONSOLE, invite_token: str | None = None
) -> TestResponse:
    """Sign in using the test account's password and keep any issued CSRF cookie in sync for subsequent reads."""
    response = client.post(
        "/console/api/login",
        json={
            "email": email,
            "password": b64encode(PASSWORD.encode()).decode(),
            "mode": mode,
            "invite_token": invite_token,
        },
    )
    if (csrf_cookie := client.get_cookie("csrf_token")) is not None:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_cookie.value
    return response


def test_cloud_refresh_cannot_return_an_end_user_to_an_inadmissible_console(
    cloud_console: tuple[DifyApp, AccountDomain],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    """A valid refresh token still works for End User mode but cannot loop back to a 401 Console probe."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account("end-user@example.com", "End User", "en-US")
    _, commands = redis_transport
    commands.side_effect = lambda command, *args, **_: (
        account.id.encode() if command == "GET" and args == ("refresh_token:known-token",) else None
    )
    browser = _browser_session(app, account.id)
    browser.set_cookie("refresh_token", "known-token")

    console_refresh = browser.post("/console/api/refresh-token")
    assert console_refresh.status_code == 401
    assert not console_refresh.headers.getlist("Set-Cookie")
    end_user_refresh = browser.post("/console/api/refresh-token", json={"mode": "end_user"})
    assert end_user_refresh.status_code == 200, end_user_refresh.json
    assert account_domain.workspaces.list_ids_for_account(account.id) == ()


@pytest.mark.parametrize(
    ("mode", "account_status", "profile_status"),
    [
        (LoginMode.CONSOLE, AccountStatus.UNINITIALIZED, 200),
        (LoginMode.CONSOLE, AccountStatus.PENDING, 200),
        (LoginMode.END_USER, AccountStatus.UNINITIALIZED, 401),
    ],
)
def test_password_login_prepares_workspace_only_for_console(
    cloud_console: tuple[DifyApp, AccountDomain],
    mode: LoginMode,
    account_status: AccountStatus,
    profile_status: int,
    sqlite_session: Session,
) -> None:
    """The first profile probe after explicit Console login does not depend on other Console GETs."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account(
        "end-user@example.com", "End User", "en-US", password=PASSWORD, status=account_status.value
    )
    browser = app.test_client()

    login = _password_login(browser, account.email, mode=mode)

    assert login.status_code == 200, login.json
    workspaces = account_domain.workspaces.list_for_account(account.id)
    expected_names = ["End User's Workspace"] if mode == LoginMode.CONSOLE else []
    assert [workspace.name for workspace in workspaces] == expected_names
    assert browser.get(PROFILE_PATH).status_code == profile_status
    assert sqlite_session.get_one(Account, account.id).be_end_user_at is None


@pytest.mark.parametrize(
    ("allow_create_workspace", "expected_profile_status", "expected_workspace_names"),
    [
        (True, 200, ["Invitee's Workspace"]),
        (False, 401, []),
    ],
    ids=["creation-allowed", "creation-disabled"],
)
def test_cloud_invitation_sign_in_provisions_personal_workspace_only_when_allowed(
    cloud_console: tuple[DifyApp, AccountDomain],
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    allow_create_workspace: bool,
    expected_profile_status: int,
    expected_workspace_names: list[str],
) -> None:
    """Invitation sign-in best-effort provisions a personal workspace without blocking when disallowed."""
    app, account_domain = cloud_console
    config_overrides(ALLOW_CREATE_WORKSPACE=allow_create_workspace)
    inviter = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    team = account_domain.provisioning.create(name="Team", owner_email=inviter.email)
    invitee = account_domain.accounts.create_account(
        "invitee@example.com", "Invitee", "en-US", password=PASSWORD, status=AccountStatus.UNINITIALIZED.value
    )
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    token = RedisInvitationTokenStore(redis=redis).create(
        InvitationToken(invitee.id, invitee.email, team.id, "normal", False)
    )

    browser = app.test_client()
    console_login = _password_login(browser, invitee.email, invite_token=token)
    assert console_login.status_code == 200, console_login.json
    assert console_login.get_json()["result"] == "success"
    assert browser.get(PROFILE_PATH).status_code == expected_profile_status
    check = browser.get(f"/console/api/activate/check?token={token}")
    assert check.status_code == 200, check.json
    assert check.headers["Cache-Control"] == "no-store"
    assert check.get_json()["data"]["is_current_account"] is True
    active_workspaces = account_domain.workspaces.list_for_account(invitee.id)
    assert [workspace.name for workspace in active_workspaces] == expected_workspace_names


@pytest.mark.parametrize(
    "scenario",
    [
        "first-workspace",
        "creation-disabled",
        "prior-creation",
        "other-membership",
        "anonymous",
        "failure",
    ],
)
def test_accepting_invitation_can_provision_first_cloud_workspace_without_another_login(
    cloud_console: tuple[DifyApp, AccountDomain],
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    """Only a signed-in first-time Cloud invitee can provision, and the team stays current."""
    app, account_domain = cloud_console
    config_overrides(ALLOW_CREATE_WORKSPACE=scenario != "creation-disabled")
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    monkeypatch.setattr(redis, "lock", lambda *_args, **_kwargs: nullcontext())
    invitee = account_domain.accounts.create_account(
        "invitee@example.com", "Invitee", "en-US", password=PASSWORD, status=AccountStatus.UNINITIALIZED.value
    )
    origin = datetime(2020, 1, 1) if scenario == "prior-creation" else None
    with sqlite_session_factory.begin() as session:
        account = session.get(Account, invitee.id)
        assert account is not None
        account.first_workspace_created_at = origin
        if scenario == "other-membership":
            account.status = AccountStatus.ACTIVE
        team = Tenant(name="Inviting team")
        session.add(team)
        team_id = team.id
        if scenario == "other-membership":
            existing = Tenant(name="Existing team")
            session.add(existing)
            session.add(TenantAccountJoin(tenant_id=existing.id, account_id=invitee.id, role=TenantAccountRole.NORMAL))
    token = RedisInvitationTokenStore(redis=redis).create(
        InvitationToken(invitee.id, invitee.email, team_id, "normal", False)
    )
    browser = app.test_client()
    if scenario != "anonymous":
        assert _password_login(browser, invitee.email, mode=LoginMode.END_USER).status_code == 200
    assert browser.get(PROFILE_PATH).status_code == (200 if scenario == "other-membership" else 401)

    emitted: list[str] = []

    def observe_created(workspace: CreatedWorkspace) -> None:
        with sqlite_session_factory() as session:
            owner = session.get(Account, invitee.id)
            assert owner is not None
            assert owner.first_workspace_created_at == workspace.created_at
        emitted.append(workspace.id)

    def fail_key_write(_workspace_id: str) -> str:
        raise OSError("Key store unavailable")

    if scenario == "failure":
        monkeypatch.setattr(gateways, "generate_key_pair", fail_key_write)
    with gateways.tenant_was_created.connected_to(observe_created):
        response = browser.post("/console/api/activate", json={"token": token})
        assert response.status_code == 200, response.json
        assert browser.post("/console/api/activate", json={"token": token}).status_code == 403
    if scenario != "anonymous":
        assert browser.get(PROFILE_PATH).status_code == 200

    with sqlite_session_factory() as session:
        owner = session.get(Account, invitee.id)
        assert owner is not None
        assert owner.be_end_user_at is None
        memberships = session.scalars(select(TenantAccountJoin).where(TenantAccountJoin.account_id == invitee.id)).all()
        assert [row.tenant_id for row in memberships if row.current] == [team_id]
        assert next(row for row in memberships if row.tenant_id == team_id).role == TenantAccountRole.NORMAL
        owned = [row.tenant_id for row in memberships if row.role == TenantAccountRole.OWNER]
        assert owned == emitted
        if scenario == "first-workspace":
            assert len(owned) == 1
            personal = session.get(Tenant, owned[0])
            assert personal is not None
            assert personal.name == "Invitee's Workspace"
            assert owner.first_workspace_created_at == personal.created_at
        else:
            assert not owned
            assert owner.first_workspace_created_at == origin


# spec: workspace-lifecycle/save-preferences-without-a-workspace
def test_account_preferences_without_workspace(cloud_console: tuple[DifyApp, AccountDomain]) -> None:
    app, domain = cloud_console
    account = domain.accounts.create_account("preferences@example.com", "Member", "en-US")
    browser = _browser_session(app, account.id)
    saved = browser.patch(PROFILE_PATH, json={"timezone": "Asia/Singapore"})
    assert saved.status_code == 200, saved.json
    assert saved.get_json()["timezone"] == "Asia/Singapore"
    assert browser.patch(PROFILE_PATH, json={}).status_code == 401
    rejected = browser.patch(PROFILE_PATH, json={"timezone": "UTC", "name": "Renamed"})
    assert rejected.status_code == 401, rejected.json
    persisted = domain.accounts.get_account_by_id(account.id)
    assert persisted is not None
    assert (persisted.name, persisted.timezone) == ("Member", "Asia/Singapore")
    assert domain.workspaces.list_ids_for_account(account.id) == ()
    assert browser.get("/console/api/workspaces/current/members").status_code == 401


def test_profile_preferences_require_an_active_session_and_csrf(cloud_console: tuple[DifyApp, AccountDomain]) -> None:
    app, domain = cloud_console
    payload = {"interface_theme": "dark"}
    browser = app.test_client()
    assert browser.patch(PROFILE_PATH, json=payload).status_code == 401
    account = domain.accounts.create_account("csrf@example.com", "Member", "en-US")
    browser.set_cookie("access_token", PassportService().issue({"user_id": account.id}))
    assert browser.patch(PROFILE_PATH, json=payload).status_code == 401
    for status in (AccountStatus.PENDING, AccountStatus.CLOSED, AccountStatus.BANNED, AccountStatus.UNINITIALIZED):
        inactive = domain.accounts.create_account(f"{status.value}@example.com", "Member", "en-US", status=status.value)
        result = _browser_session(app, inactive.id).patch(PROFILE_PATH, json=payload)
        assert result.status_code == (400 if status == AccountStatus.UNINITIALIZED else 401), result.json


def test_workspace_less_session_is_rejected_by_console_profile_without_revocation(
    cloud_console: tuple[DifyApp, AccountDomain],
) -> None:
    """The Console profile probe returns 401 without revoking or upgrading the account-only session."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account(
        "end-user@example.com", "End User", "en-US", status="uninitialized"
    )
    browser = _browser_session(app, account.id)

    console_profile = browser.get(PROFILE_PATH)
    assert console_profile.status_code == 401
    assert console_profile.get_json() == {
        "code": "unauthorized",
        "message": "Unauthorized.",
        "status": 401,
    }
    assert not console_profile.headers.getlist("Set-Cookie")
    assert account_domain.workspaces.list_ids_for_account(account.id) == ()


@pytest.mark.parametrize(
    "path",
    [
        "/console/api/apps",
        "/console/api/features",
        "/console/api/workspaces/current/summary",
        "/console/api/workspaces/current/rbac/my-permissions",
    ],
)
def test_workspace_required_reads_do_not_provision(cloud_console: tuple[DifyApp, AccountDomain], path: str) -> None:
    """Parallel Console reads reject a workspace-less session with 401 and do not provision."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account("end-user@example.com", "End User", "en-US")

    response = _browser_session(app, account.id).get(path)

    assert response.status_code == 401, response.json
    assert response.get_json()["code"] == "unauthorized"
    assert account_domain.workspaces.list_ids_for_account(account.id) == ()


@pytest.mark.parametrize(
    "workspace_status", [TenantStatus.NORMAL, None, TenantStatus.ARCHIVE], ids=["active", "removed", "archived"]
)
def test_console_login_reuses_or_replaces_workspace_without_resetting_origin(
    cloud_console: tuple[DifyApp, AccountDomain],
    sqlite_session_factory: sessionmaker[Session],
    workspace_status: TenantStatus | None,
) -> None:
    """Console login reuses active membership or restores a workspace without changing Builder history."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account("builder@example.com", "Builder", "en-US", password=PASSWORD)
    origin = datetime(2020, 1, 1)
    with sqlite_session_factory.begin() as session:
        builder = session.get(Account, account.id)
        assert builder is not None
        builder.first_workspace_created_at = origin
        if workspace_status is not None:
            workspace = Tenant(name="Existing workspace", status=workspace_status)
            session.add(workspace)
            session.add(
                TenantAccountJoin(
                    account_id=account.id, tenant_id=workspace.id, role=TenantAccountRole.NORMAL, current=True
                )
            )
    previous_ids = set(account_domain.workspaces.list_ids_for_account(account.id))
    browser = _browser_session(app, account.id)

    login = _password_login(browser, account.email)

    assert login.status_code == 200, login.json
    assert browser.get(PROFILE_PATH).status_code == 200
    activation = account_domain.workspaces.get_activation(account.id)
    assert activation.workspace_id is not None
    assert activation.first_workspace_created_at == origin
    if workspace_status != TenantStatus.NORMAL:
        assert activation.workspace_id not in previous_ids
        previous_ids.add(activation.workspace_id)
    assert set(account_domain.workspaces.list_ids_for_account(account.id)) == previous_ids


@pytest.mark.parametrize(
    ("account_status", "creation_allowed", "error_code"),
    [
        (AccountStatus.ACTIVE, False, "not_allowed_create_workspace"),
        (AccountStatus.CLOSED, True, "not_allowed_create_workspace"),
        (AccountStatus.BANNED, True, "account_banned"),
    ],
)
def test_console_login_denial_does_not_provision_or_issue_session(
    cloud_console: tuple[DifyApp, AccountDomain],
    config_overrides: Callable[..., None],
    account_status: AccountStatus,
    creation_allowed: bool,
    error_code: str,
) -> None:
    """Account and workspace-creation policies must be respected before issuing Console cookies."""
    app, account_domain = cloud_console
    config_overrides(ALLOW_CREATE_WORKSPACE=creation_allowed)
    account = account_domain.accounts.create_account(
        "end-user@example.com", "End User", "en-US", password=PASSWORD, status=account_status.value
    )

    response = _password_login(app.test_client(), account.email)

    assert response.status_code == 400, response.json
    assert response.get_json()["code"] == error_code
    assert not response.headers.getlist("Set-Cookie")
    assert account_domain.workspaces.list_ids_for_account(account.id) == ()


# spec: workspace-lifecycle/save-preferences-with-a-disabled-seat
# spec: workspace-lifecycle/reject-mixed-profile-edits-without-seat-access
def test_disabled_member_profile_exposes_status_and_blocks_workspace_routes_without_logout(
    cloud_console: tuple[DifyApp, AccountDomain],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Profile exposes disabled seat state; workspace APIs return 403 without Billing calls or logout."""
    app, account_domain = cloud_console
    account = account_domain.accounts.create_account("member@example.com", "Member", "en-US")
    with sqlite_session_factory.begin() as session:
        restricted_ws = Tenant(name="Restricted Team")
        other_disabled_ws = Tenant(name="Other Restricted Team")
        active_ws = Tenant(name="Active Team")
        session.add_all([restricted_ws, other_disabled_ws, active_ws])
        session.flush()
        session.add_all(
            [
                TenantAccountJoin(
                    tenant_id=restricted_ws.id,
                    account_id=account.id,
                    role=TenantAccountRole.EDITOR,
                    current=True,
                    status=TenantAccountJoinStatus.ACTIVE,
                ),
                TenantAccountJoin(
                    tenant_id=other_disabled_ws.id,
                    account_id=account.id,
                    role=TenantAccountRole.EDITOR,
                    current=False,
                    status=TenantAccountJoinStatus.DISABLED,
                ),
                TenantAccountJoin(
                    tenant_id=active_ws.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                    current=False,
                    status=TenantAccountJoinStatus.ACTIVE,
                ),
            ]
        )
        restricted_id, other_disabled_id, active_id = restricted_ws.id, other_disabled_ws.id, active_ws.id

    browser = _browser_session(app, account.id)
    before_downgrade = browser.get(PROFILE_PATH)
    assert before_downgrade.status_code == 200
    before_downgrade_body = before_downgrade.get_json()
    assert before_downgrade_body["current_workspace_id"] == restricted_id
    assert before_downgrade_body["current_workspace_name"] == "Restricted Team"
    assert before_downgrade_body["current_workspace_member_status"] == "active"
    edited = browser.patch(PROFILE_PATH, json={"name": "Active Member", "timezone": "UTC"})
    assert edited.status_code == 200, edited.json
    assert edited.get_json()["name"] == "Active Member"

    # Simulate mid-session downgrade disabling this member's seat in the current workspace.
    with sqlite_session_factory.begin() as session:
        membership = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == restricted_id,
                TenantAccountJoin.account_id == account.id,
            )
        )
        assert membership is not None
        membership.status = TenantAccountJoinStatus.DISABLED

    billing_calls = MagicMock(side_effect=AssertionError("Billing must not be queried for disabled member checks"))
    monkeypatch.setattr(billing, "subscription_get_subscription_info", billing_calls)
    monkeypatch.setattr(billing, "quota_get_quota_info", billing_calls)

    profile = browser.get(PROFILE_PATH)
    assert profile.status_code == 200, profile.json
    profile_body = profile.get_json()
    assert profile_body["current_workspace_id"] == restricted_id
    assert profile_body["current_workspace_name"] == "Restricted Team"
    assert profile_body["current_workspace_member_status"] == "disabled"
    assert not profile.headers.getlist("Set-Cookie")
    billing_calls.assert_not_called()

    preferences = {"interface_language": "ja-JP", "timezone": "Asia/Tokyo", "interface_theme": "dark"}
    saved = browser.patch(PROFILE_PATH, json=preferences)
    assert saved.status_code == 200, saved.json
    assert preferences.items() <= saved.get_json().items()
    assert not saved.headers.getlist("Set-Cookie")
    for change in ({"name": "Renamed"}, {"avatar": ""}):
        denied = browser.patch(PROFILE_PATH, json={**change, "interface_language": "en-US"})
        assert denied.status_code == 403, denied.json
        assert denied.get_json()["code"] == "workspace_member_disabled"
    assert browser.patch(PROFILE_PATH, json={"timezone": "Not/AZone"}).status_code == 422
    reloaded = browser.get(PROFILE_PATH).get_json()
    assert preferences.items() <= reloaded.items()
    assert reloaded["name"] == profile_body["name"]
    assert reloaded["avatar"] == profile_body["avatar"]
    assert reloaded["current_workspace_id"] == restricted_id
    assert reloaded["current_workspace_member_status"] == "disabled"

    # Both @console_account_admission and legacy @login_required routes return dedicated 403 without logout.
    for path in (
        "/console/api/apps",
        "/console/api/features",
        "/console/api/workspaces/current/summary",
        "/console/api/workspaces/current/members",
        "/console/api/workspaces/current/models/model-types/llm",
    ):
        blocked = browser.get(path)
        assert blocked.status_code == 403, (path, blocked.status_code, blocked.get_json())
        assert blocked.get_json()["code"] == "workspace_member_disabled"
        assert not blocked.headers.getlist("Set-Cookie")
    billing_calls.assert_not_called()

    # Refresh token keeps the session alive without logging the account out.
    _, commands = redis_transport
    commands.side_effect = lambda command, *args, **_: (
        account.id.encode() if command == "GET" and args == ("refresh_token:known-token",) else None
    )
    browser.set_cookie("refresh_token", "known-token")
    refreshed = browser.post("/console/api/refresh-token")
    assert refreshed.status_code == 200, refreshed.json
    csrf_cookie = browser.get_cookie("csrf_token")
    assert csrf_cookie is not None
    browser.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_cookie.value

    # Switching to the current or another disabled workspace returns 403 without mutating current or calling Billing.
    for disabled_target in (restricted_id, other_disabled_id):
        switch_disabled = browser.post("/console/api/workspaces/switch", json={"tenant_id": disabled_target})
        assert switch_disabled.status_code == 403, switch_disabled.json
        assert switch_disabled.get_json()["code"] == "workspace_member_disabled"
    billing_calls.assert_not_called()

    # Listing workspaces keeps disabled entries visible (with current=False and untouched Tenant.status)
    # and does not silently switch to an active workspace.
    quota = billing.QuotaFeatureInfo(usage=0, limit=0, reset_date=0)
    monkeypatch.setattr(billing, "subscription_get_subscription_info", lambda **_: subscription_info())
    monkeypatch.setattr(
        billing,
        "subscription_batch_get_subscription_plan",
        lambda **_: billing.BatchGetSubscriptionPlanReply(data={}),
    )
    monkeypatch.setattr(
        billing,
        "quota_get_quota_info",
        lambda **_: billing.QuotaGetInfoReply(trigger_event=quota, api_rate_limit=quota),
    )
    listed = browser.get("/console/api/workspaces")
    assert listed.status_code == 200, listed.json
    listed_by_id = {
        item["id"]: (item["status"], item["member_status"], item["current"]) for item in listed.get_json()["workspaces"]
    }
    assert listed_by_id == {
        restricted_id: ("normal", "disabled", False),
        other_disabled_id: ("normal", "disabled", False),
        active_id: ("normal", "active", False),
    }
    with sqlite_session_factory() as session:
        persisted_current = session.scalars(
            select(TenantAccountJoin.tenant_id).where(
                TenantAccountJoin.account_id == account.id, TenantAccountJoin.current.is_(True)
            )
        ).all()
        assert persisted_current == [restricted_id]

    switched = browser.post("/console/api/workspaces/switch", json={"tenant_id": active_id})
    assert switched.status_code == 200, switched.json
    assert switched.get_json()["new_tenant"]["id"] == active_id

    listed_after_switch = browser.get("/console/api/workspaces")
    assert listed_after_switch.status_code == 200, listed_after_switch.json
    assert {item["id"]: item["current"] for item in listed_after_switch.get_json()["workspaces"]} == {
        restricted_id: False,
        other_disabled_id: False,
        active_id: True,
    }

    after_switch = browser.get(PROFILE_PATH)
    assert after_switch.status_code == 200
    after_switch_body = after_switch.get_json()
    assert after_switch_body["current_workspace_id"] == active_id
    assert after_switch_body["current_workspace_name"] == "Active Team"
    assert after_switch_body["current_workspace_member_status"] == "active"
    assert browser.get("/console/api/workspaces/current/members").status_code == 200

    # Logout remains reachable even if switched back to a disabled workspace.
    with sqlite_session_factory.begin() as session:
        active_join = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == active_id,
                TenantAccountJoin.account_id == account.id,
            )
        )
        assert active_join is not None
        active_join.status = TenantAccountJoinStatus.DISABLED
    assert browser.post("/console/api/logout").status_code == 200


def test_workspace_list_and_switch_use_account_level_admission_without_mutating_current(
    cloud_console: tuple[DifyApp, AccountDomain],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """GET /workspaces and POST /workspaces/switch admit active accounts without requiring a current workspace."""
    app, account_domain = cloud_console

    # Active account with no normal workspaces gets an empty workspace list rather than 401.
    archived_only_account = account_domain.accounts.create_account("archived@example.com", "Archived", "en-US")
    with sqlite_session_factory.begin() as session:
        archived_ws = Tenant(name="Archived Team", status=TenantStatus.ARCHIVE)
        session.add(archived_ws)
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=archived_ws.id,
                account_id=archived_only_account.id,
                role=TenantAccountRole.OWNER,
                current=True,
                status=TenantAccountJoinStatus.ACTIVE,
            )
        )
        archived_ws_id = archived_ws.id

    archived_browser = _browser_session(app, archived_only_account.id)
    empty_list = archived_browser.get("/console/api/workspaces")
    assert empty_list.status_code == 200, empty_list.json
    assert empty_list.get_json() == {"workspaces": []}
    switch_archived = archived_browser.post("/console/api/workspaces/switch", json={"tenant_id": archived_ws_id})
    assert switch_archived.status_code == 403, switch_archived.json
    assert switch_archived.get_json()["code"] == "account_not_link_tenant"

    # Listing does not run load_identity fallback or mutate current when only an archived row has current=True.
    no_current_account = account_domain.accounts.create_account("nocurrent@example.com", "NoCurrent", "en-US")
    with sqlite_session_factory.begin() as session:
        stale_archived = Tenant(name="Stale Archived", status=TenantStatus.ARCHIVE)
        normal_active = Tenant(name="Available Team")
        normal_disabled = Tenant(name="Restricted Team")
        session.add_all([stale_archived, normal_active, normal_disabled])
        session.flush()
        session.add_all(
            [
                TenantAccountJoin(
                    tenant_id=stale_archived.id,
                    account_id=no_current_account.id,
                    role=TenantAccountRole.NORMAL,
                    current=True,
                    status=TenantAccountJoinStatus.ACTIVE,
                ),
                TenantAccountJoin(
                    tenant_id=normal_active.id,
                    account_id=no_current_account.id,
                    role=TenantAccountRole.OWNER,
                    current=False,
                    status=TenantAccountJoinStatus.ACTIVE,
                ),
                TenantAccountJoin(
                    tenant_id=normal_disabled.id,
                    account_id=no_current_account.id,
                    role=TenantAccountRole.NORMAL,
                    current=False,
                    status=TenantAccountJoinStatus.DISABLED,
                ),
            ]
        )
        stale_archived_id, normal_active_id, normal_disabled_id = (
            stale_archived.id,
            normal_active.id,
            normal_disabled.id,
        )

    no_current_browser = _browser_session(app, no_current_account.id)
    listed = no_current_browser.get("/console/api/workspaces")
    assert listed.status_code == 200, listed.json
    assert {item["id"]: (item["member_status"], item["current"]) for item in listed.get_json()["workspaces"]} == {
        normal_active_id: ("active", False),
        normal_disabled_id: ("disabled", False),
    }
    with sqlite_session_factory() as session:
        current_rows = session.scalars(
            select(TenantAccountJoin.tenant_id).where(
                TenantAccountJoin.account_id == no_current_account.id, TenantAccountJoin.current.is_(True)
            )
        ).all()
        assert current_rows == [stale_archived_id]

    switched = no_current_browser.post("/console/api/workspaces/switch", json={"tenant_id": normal_active_id})
    assert switched.status_code == 200, switched.json
    assert switched.get_json()["new_tenant"]["id"] == normal_active_id
    with sqlite_session_factory() as session:
        current_rows = session.scalars(
            select(TenantAccountJoin.tenant_id).where(
                TenantAccountJoin.account_id == no_current_account.id, TenantAccountJoin.current.is_(True)
            )
        ).all()
        assert current_rows == [normal_active_id]

    # Uninitialized accounts are still blocked by account initialization checks without provisioning.
    uninitialized = account_domain.accounts.create_account(
        "uninit@example.com", "Uninit", "en-US", status=AccountStatus.UNINITIALIZED.value
    )
    uninit_browser = _browser_session(app, uninitialized.id)
    uninit_list = uninit_browser.get("/console/api/workspaces")
    assert uninit_list.status_code == 400, uninit_list.json
    assert uninit_list.get_json()["code"] == "account_not_initialized"
    assert account_domain.workspaces.list_ids_for_account(uninitialized.id) == ()


# spec: workspace-lifecycle/disabled-only-members-can-still-sign-in-to-reach-workspace-recovery
# spec: workspace-lifecycle/account-without-a-usable-workspace-creates-a-sandbox-and-switches-to-it
@pytest.mark.parametrize("login_method", ["password", "email_code", "oauth"])
@pytest.mark.parametrize("allow_create_workspace", [True, False], ids=["creation-allowed", "creation-disabled"])
def test_disabled_only_member_signs_in_via_all_methods_and_recovers_with_sandbox(
    cloud_console: tuple[DifyApp, AccountDomain],
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    login_method: str,
    allow_create_workspace: bool,
) -> None:
    """Password, email-code, and OAuth sign-in issue a session without auto-provisioning for disabled-only members."""
    app, account_domain = cloud_console
    config_overrides(
        ALLOW_CREATE_WORKSPACE=allow_create_workspace,
        ENABLE_EMAIL_CODE_LOGIN=True,
        ENABLE_SOCIAL_OAUTH_LOGIN=True,
        GITHUB_CLIENT_ID="github-client",
        GITHUB_CLIENT_SECRET="github-secret",
    )
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()

    class _FakeRedisLock:
        def acquire(self) -> bool:
            return True

        def reacquire(self) -> bool:
            return True

        def release(self) -> None:
            return None

    monkeypatch.setattr(redis, "lock", lambda *_args, **_kwargs: _FakeRedisLock())
    account = account_domain.accounts.create_account(
        "disabled-only@example.com", "Disabled Member", "en-US", password=PASSWORD
    )
    with sqlite_session_factory.begin() as session:
        restricted_ws = Tenant(name="Downgraded Team")
        session.add(restricted_ws)
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=restricted_ws.id,
                account_id=account.id,
                role=TenantAccountRole.EDITOR,
                current=True,
                status=TenantAccountJoinStatus.DISABLED,
            )
        )
        restricted_id = restricted_ws.id

    browser = app.test_client()
    if login_method == "password":
        sign_in = _password_login(browser, account.email)
        assert sign_in.status_code == 200, sign_in.json
        assert sign_in.get_json()["result"] == "success"
    elif login_method == "email_code":
        services = app.extensions["application_services"]
        monkeypatch.setattr(services.accounts.authentication, "_turnstile_enabled", False)
        monkeypatch.setattr(
            EmailCodeLoginChallengeStore,
            "verify",
            classmethod(
                lambda _cls, **_kwargs: EmailCodeLoginChallengeResult(status=EmailCodeLoginChallengeStatus.VERIFIED)
            ),
        )
        sign_in = browser.post(
            "/console/api/email-code-login/validity",
            json={
                "email": account.email,
                "code": b64encode(b"123456").decode(),
                "token": str(uuid4()),
            },
        )
        assert sign_in.status_code == 200, sign_in.json
        assert sign_in.get_json()["result"] == "success"
    else:
        services = app.extensions["application_services"]

        class _FakeOAuthProvider(OAuthProviderGateway):
            def get_authorization_url(self, request: OAuthAuthorizationRequest) -> str:
                del request
                return "https://github.com/login/oauth/authorize"

            def get_identity(self, code: str) -> OAuthIdentity:
                assert code == "oauth-code"
                return OAuthIdentity(
                    id="gh-user-1",
                    name="Disabled Member",
                    email=account.email,
                )

        monkeypatch.setitem(services.accounts.oauth._providers, "github", _FakeOAuthProvider())
        sign_in = browser.get("/console/api/oauth/authorize/github?code=oauth-code")
        assert sign_in.status_code == 302
        assert "signin?" not in (sign_in.headers.get("Location") or "")

    csrf_cookie = browser.get_cookie("csrf_token")
    assert csrf_cookie is not None
    browser.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_cookie.value

    # Sign-in must not have silently provisioned a new workspace.
    assert account_domain.workspaces.list_ids_for_account(account.id) == (restricted_id,)

    # Account enters the disabled recovery state cleanly.
    profile = browser.get(PROFILE_PATH)
    assert profile.status_code == 200, profile.json
    profile_body = profile.get_json()
    assert profile_body["current_workspace_id"] == restricted_id
    assert profile_body["current_workspace_name"] == "Downgraded Team"
    assert profile_body["current_workspace_member_status"] == "disabled"

    listed = browser.get("/console/api/workspaces")
    assert listed.status_code == 200, listed.json
    assert [(item["id"], item["member_status"], item["current"]) for item in listed.get_json()["workspaces"]] == [
        (restricted_id, "disabled", False)
    ]

    # Self-create Sandbox respects deployment creation policy.
    created = browser.post("/console/api/workspaces", json={"name": "  Recovery Sandbox  "})
    if not allow_create_workspace:
        assert created.status_code == 400, created.json
        assert created.get_json()["code"] == "not_allowed_create_workspace"
        assert account_domain.workspaces.list_ids_for_account(account.id) == (restricted_id,)
        return

    assert created.status_code == 201, created.json
    created_body = created.get_json()
    assert created_body["result"] == "success"
    new_tenant = created_body["tenant"]
    assert new_tenant["name"] == "Recovery Sandbox"
    assert new_tenant["role"] == "owner"
    assert new_tenant["status"] == "normal"
    new_workspace_id = new_tenant["id"]
    assert new_workspace_id != restricted_id

    # A second self-create attempt is rejected once an active workspace exists.
    duplicate = browser.post("/console/api/workspaces", json={"name": "Second Sandbox"})
    assert duplicate.status_code == 409, duplicate.json
    assert duplicate.get_json()["code"] == "active_workspace_already_exists"
    assert set(account_domain.workspaces.list_ids_for_account(account.id)) == {restricted_id, new_workspace_id}

    # Profile, workspace list, and workspace-scoped routes immediately reflect the new active Sandbox.
    listed_after = browser.get("/console/api/workspaces")
    assert listed_after.status_code == 200, listed_after.json
    assert {item["id"]: (item["member_status"], item["current"]) for item in listed_after.get_json()["workspaces"]} == {
        restricted_id: ("disabled", False),
        new_workspace_id: ("active", True),
    }

    profile_after = browser.get(PROFILE_PATH)
    assert profile_after.status_code == 200, profile_after.json
    profile_after_body = profile_after.get_json()
    assert profile_after_body["current_workspace_id"] == new_workspace_id
    assert profile_after_body["current_workspace_name"] == "Recovery Sandbox"
    assert profile_after_body["current_workspace_member_status"] == "active"
    assert browser.get("/console/api/workspaces/current/members").status_code == 200


def test_self_create_sandbox_admission_and_validation_guards(
    cloud_console: tuple[DifyApp, AccountDomain],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """POST /workspaces enforces authentication, CSRF, account status, input validation, and archived recovery."""
    app, account_domain = cloud_console

    # Unauthenticated request is rejected with 401.
    anon = app.test_client()
    assert anon.post("/console/api/workspaces", json={"name": "Sandbox"}).status_code == 401

    # Uninitialized account is rejected with 400 account_not_initialized.
    uninit = account_domain.accounts.create_account(
        "uninit-create@example.com", "Uninit", "en-US", status=AccountStatus.UNINITIALIZED.value
    )
    uninit_res = _browser_session(app, uninit.id).post("/console/api/workspaces", json={"name": "Sandbox"})
    assert uninit_res.status_code == 400, uninit_res.json
    assert uninit_res.get_json()["code"] == "account_not_initialized"

    # Closed account is rejected with 400 not_allowed_create_workspace.
    closed = account_domain.accounts.create_account(
        "closed-create@example.com", "Closed", "en-US", status=AccountStatus.CLOSED.value
    )
    closed_res = _browser_session(app, closed.id).post("/console/api/workspaces", json={"name": "Sandbox"})
    assert closed_res.status_code == 400, closed_res.json
    assert closed_res.get_json()["code"] == "not_allowed_create_workspace"

    # Banned account is rejected with 401.
    banned = account_domain.accounts.create_account(
        "banned-create@example.com", "Banned", "en-US", status=AccountStatus.BANNED.value
    )
    assert _browser_session(app, banned.id).post("/console/api/workspaces", json={"name": "Sandbox"}).status_code == 401

    # Active account with only an archived workspace can recover; missing CSRF and blank/long names are rejected.
    archived_owner = account_domain.accounts.create_account("archived-create@example.com", "Archived", "en-US")
    with sqlite_session_factory.begin() as session:
        archived_ws = Tenant(name="Old Archived", status=TenantStatus.ARCHIVE)
        session.add(archived_ws)
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=archived_ws.id,
                account_id=archived_owner.id,
                role=TenantAccountRole.OWNER,
                current=True,
                status=TenantAccountJoinStatus.ACTIVE,
            )
        )
        archived_ws_id = archived_ws.id

    no_csrf = app.test_client()
    no_csrf.set_cookie("access_token", PassportService().issue({"user_id": archived_owner.id}))
    assert no_csrf.post("/console/api/workspaces", json={"name": "Sandbox"}).status_code == 401

    browser = _browser_session(app, archived_owner.id)
    for invalid_name in ("", "   ", "x" * 256):
        invalid_res = browser.post("/console/api/workspaces", json={"name": invalid_name})
        assert invalid_res.status_code == 422, (invalid_name, invalid_res.status_code, invalid_res.json)

    created = browser.post("/console/api/workspaces", json={"name": "Recovered Sandbox"})
    assert created.status_code == 201, created.json
    new_ws_id = created.get_json()["tenant"]["id"]
    with sqlite_session_factory() as session:
        current_rows = session.scalars(
            select(TenantAccountJoin.tenant_id).where(
                TenantAccountJoin.account_id == archived_owner.id, TenantAccountJoin.current.is_(True)
            )
        ).all()
        assert current_rows == [new_ws_id]
        assert archived_ws_id != new_ws_id
