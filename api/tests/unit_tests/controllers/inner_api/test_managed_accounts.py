"""Managed account endpoints through HTTP, real persistence and the Redis command emulator."""

from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import account as controller
from controllers.inner_api import bp
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from libs.password import compare_password
from models.account import Account, AccountStatus, TenantAccountJoin, TenantAccountRole
from services.account_email import normalize_email
from tests.helpers.unit.model_factories import make_account, make_tenant
from tests.helpers.unit.redis_commands import RedisCommandEmulator

ACCOUNT_ID = "11111111-1111-4111-8111-111111111111"
BASE = "/inner/api/enterprise/accounts"
HEADERS = {"X-Inner-Api-Key": "test-inner-key"}


@pytest.fixture
def client(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> FlaskClient:
    config_overrides(INNER_API=True, INNER_API_KEY="test-inner-key")
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password="",
        redis=redis,
    )
    monkeypatch.setattr(controller, "application_services", lambda: services)
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def _persist(session_factory: sessionmaker[Session], account: Account) -> None:
    with session_factory.begin() as session:
        session.add(account)
        session.flush()
        account.normalized_email = normalize_email(account.email)


def test_requests_without_the_inner_key_are_refused(client: FlaskClient) -> None:
    assert client.get(f"{BASE}:capabilities").status_code == 401


def test_capabilities_report_the_contract_version(client: FlaskClient) -> None:
    response = client.get(f"{BASE}:capabilities", headers=HEADERS)

    assert response.status_code == 200
    assert response.get_json() == {"managed_accounts_version": controller.MANAGED_ACCOUNTS_CONTRACT_VERSION}


# spec: account-email-identity/ee-a-generated-password-is-returned-only-when-asked
def test_create_returns_the_account_and_the_requested_password(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    response = client.post(
        BASE,
        headers=HEADERS,
        json={
            "email": "ada@example.com",
            "name": "Ada",
            "password": {"mode": "generate_returned"},
            "status": "active",
            "interface_language": "en-US",
        },
    )

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["account"]["email"] == "ada@example.com"
    assert body["account"]["timezone"] == "America/New_York"
    assert body["account"]["created_at"].endswith("Z")
    assert body["account"]["last_login_at"] is None
    with sqlite_session_factory() as session:
        stored = session.get(Account, body["account"]["id"])
        assert stored is not None
        assert stored.password is not None
        assert stored.password_salt is not None
        assert compare_password(body["generated_password"], stored.password, stored.password_salt)


# spec: account-email-identity/ee-creating-an-account-with-an-address-in-use-is-refused
def test_create_with_an_address_in_use_returns_a_stable_code(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID, email="john.doe@gmail.com"))

    response = client.post(
        BASE,
        headers=HEADERS,
        json={"email": "johndoe@gmail.com", "name": "John", "password": {"mode": "none"}, "status": "active"},
    )

    assert response.status_code == 409
    assert response.get_json()["code"] == "EMAIL_ALREADY_IN_USE"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"email": "bad", "name": "Ada"}, "INVALID_EMAIL"),
        ({"email": "ada@example.com", "name": " "}, "INVALID_NAME"),
        ({"email": "ada@example.com", "name": "Ada", "interface_language": "xx-XX"}, "INVALID_INTERFACE_LANGUAGE"),
        ({"email": "ada@example.com", "name": "Ada", "timezone": "Nowhere/City"}, "INVALID_TIMEZONE"),
    ],
)
def test_invalid_fields_return_a_code_per_field(client: FlaskClient, payload: dict[str, str], code: str) -> None:
    response = client.post(BASE, headers=HEADERS, json=payload | {"password": {"mode": "none"}, "status": "active"})

    assert response.status_code == 400
    assert response.get_json()["code"] == code


@pytest.mark.parametrize(
    "password",
    [{"mode": "supplied"}, {"mode": "generate_hidden", "value": "ValidPass123!"}, {"mode": "unknown"}],
)
def test_malformed_password_intents_are_rejected(client: FlaskClient, password: dict[str, str]) -> None:
    response = client.post(
        BASE,
        headers=HEADERS,
        json={"email": "ada@example.com", "name": "Ada", "password": password, "status": "active"},
    )

    assert response.status_code == 422


def test_update_refuses_to_remove_a_password(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))

    response = client.patch(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json={"password": {"mode": "none"}})

    assert response.status_code == 422


# spec: account-email-identity/ee-a-replaced-password-clears-the-sign-in-lockout
def test_update_regenerates_the_password_and_returns_it_once(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))

    response = client.patch(
        f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json={"name": "Renamed", "password": {"mode": "generate_returned"}}
    )

    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["account"]["name"] == "Renamed"
    with sqlite_session_factory() as session:
        stored = session.get(Account, ACCOUNT_ID)
        assert stored is not None
        assert stored.password is not None
        assert stored.password_salt is not None
        assert compare_password(body["generated_password"], stored.password, stored.password_salt)


# spec: account-email-identity/ee-administrators-ban-and-restore-accounts
def test_reactivating_a_closed_account_returns_a_stable_code(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID, status=AccountStatus.CLOSED))

    response = client.patch(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json={"status": "active"})

    assert response.status_code == 409
    assert response.get_json()["code"] == "INVALID_STATUS_TRANSITION"


def test_update_cannot_request_pending(client: FlaskClient, sqlite_session_factory: sessionmaker[Session]) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))

    response = client.patch(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json={"status": "pending"})

    assert response.status_code == 422


def test_update_of_a_missing_account_returns_a_stable_code(client: FlaskClient) -> None:
    response = client.patch(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json={"name": "Renamed"})

    assert response.status_code == 404
    assert response.get_json()["code"] == "ACCOUNT_NOT_FOUND"


# spec: account-email-identity/ee-single-sign-on-refuses-banned-and-closed-accounts
def test_sso_login_of_a_banned_account_is_refused(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID, status=AccountStatus.BANNED))

    response = client.post(f"{BASE}/{ACCOUNT_ID}:completeSSOLogin", headers=HEADERS, json={"ip_address": "::1"})

    assert response.status_code == 403
    assert response.get_json()["code"] == "ACCOUNT_BANNED"


def test_sso_login_records_the_address(client: FlaskClient, sqlite_session_factory: sessionmaker[Session]) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))

    response = client.post(
        f"{BASE}/{ACCOUNT_ID}:completeSSOLogin", headers=HEADERS, json={"ip_address": "2001:DB8:0::7"}
    )

    assert response.status_code == 200
    assert response.get_json()["account"]["last_login_ip"] == "2001:db8::7"


# spec: account-email-identity/ee-single-sign-on-resolves-an-address-to-one-account
def test_resolve_and_find_matching(client: FlaskClient, sqlite_session_factory: sessionmaker[Session]) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID, email="john.doe@gmail.com"))

    resolved = client.post(f"{BASE}:resolve", headers=HEADERS, json={"email": "JohnDoe+sso@gmail.com"})
    matching = client.post(f"{BASE}:findMatching", headers=HEADERS, json={"email": "johndoe@gmail.com"})
    missing = client.post(f"{BASE}:resolve", headers=HEADERS, json={"email": "nobody@example.com"})

    assert resolved.get_json()["account"]["id"] == ACCOUNT_ID
    assert matching.get_json() == {"account_ids": [ACCOUNT_ID]}
    assert (missing.status_code, missing.get_json()["code"]) == (404, "ACCOUNT_NOT_FOUND")


# spec: account-email-identity/ee-workspace-owners-cannot-be-deleted
def test_delete_refuses_a_workspace_owner_and_removes_a_member(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))
    with sqlite_session_factory.begin() as session:
        session.add(make_tenant())
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id=ACCOUNT_ID, role=TenantAccountRole.OWNER))

    refused = client.delete(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS)
    _persist(sqlite_session_factory, make_account(account_id="owner", email="owner@example.com"))
    with sqlite_session_factory.begin() as session:
        membership = session.query(TenantAccountJoin).one()
        membership.role = TenantAccountRole.NORMAL
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="owner", role=TenantAccountRole.OWNER))
    deleted = client.delete(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS)

    assert (refused.status_code, refused.get_json()["code"]) == (409, "ACCOUNT_IS_WORKSPACE_OWNER")
    assert deleted.status_code == 200
    assert deleted.get_json()["workspace_ids"] == ["tenant-1"]


@pytest.mark.parametrize(
    "payload",
    [{}, {"status": None}, {"name": "Renamed", "nickname": "Ada"}, {"password": {"mode": "generate_hidden", "x": 1}}],
)
def test_update_needs_a_known_effective_change(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], payload: dict[str, object]
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID, name="Ada"))

    response = client.patch(f"{BASE}/{ACCOUNT_ID}", headers=HEADERS, json=payload)

    assert response.status_code == 422
    with sqlite_session_factory() as session:
        stored = session.get(Account, ACCOUNT_ID)
        assert stored is not None
        assert stored.name == "Ada"


@pytest.mark.parametrize("ip_address", ["unknown", "", "300.1.1.1", "2001:db8::1:", "fe80::1%eth0", 12345])
def test_sso_login_requires_an_ip_address(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], ip_address: str | int
) -> None:
    _persist(sqlite_session_factory, make_account(account_id=ACCOUNT_ID))

    response = client.post(f"{BASE}/{ACCOUNT_ID}:completeSSOLogin", headers=HEADERS, json={"ip_address": ip_address})

    assert response.status_code == 422


def test_overlong_email_is_an_invalid_email(client: FlaskClient) -> None:
    response = client.post(
        BASE,
        headers=HEADERS,
        json={
            "email": f"{'a' * 250}@example.com",
            "name": "Ada",
            "password": {"mode": "none"},
            "status": "active",
        },
    )

    assert (response.status_code, response.get_json()["code"]) == (400, "INVALID_EMAIL")
