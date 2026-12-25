"""End-to-end HTTP + SQLite persistence tests for generic inner API v1 P1 write endpoints."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import bp
from controllers.inner_api.v1 import accounts as v1_accounts
from controllers.inner_api.v1 import end_users as v1_end_users
from controllers.inner_api.v1 import oauth_tokens as v1_oauth_tokens
from controllers.inner_api.v1 import workspaces as v1_workspaces
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from models.account import Account, AccountIntegrate, AccountStatus, Tenant, TenantStatus
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from models.model import App, AppMode
from models.oauth import OAuthAccessToken

INNER_KEY = "test-inner-v1-p1-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


@pytest.fixture(scope="module")
def _inner_v1_p1_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def inner_v1_p1_client(
    _inner_v1_p1_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> FlaskClient:
    config_overrides(INNER_API=True, INNER_API_KEY=INNER_KEY)
    redis, _ = redis_transport
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password="",
        redis=redis,
    )
    for mod in (v1_accounts, v1_workspaces, v1_end_users, v1_oauth_tokens):
        monkeypatch.setattr(mod, "application_services", lambda: services)
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    return _inner_v1_p1_app.test_client()


def test_account_create_update_delete_lifecycle(
    inner_v1_p1_client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Password without password_salt is rejected as 422.
    bad_pw = inner_v1_p1_client.post(
        "/inner/api/v1/accounts",
        json={"name": "BadPw", "email": "badpw@example.com", "password": "hash-only"},
        headers=HEADERS,
    )
    assert bad_pw.status_code == 422

    created = inner_v1_p1_client.post(
        "/inner/api/v1/accounts",
        json={"name": "Alice", "email": "Alice@Example.com", "password": "hash", "password_salt": "salt"},
        headers=HEADERS,
    )
    assert created.status_code == 201
    body = created.get_json()
    account_id = body["id"]
    assert body["normalized_email"] == "alice@example.com"
    assert body["initialized_at"] is not None
    assert "password" not in body

    with sqlite_session_factory() as session:
        contact = session.scalar(
            select(HumanInputContactIdentity).where(HumanInputContactIdentity.account_id == account_id)
        )
        assert contact is not None
        assert contact.subject_type == ContactSubjectType.ACCOUNT

    dup = inner_v1_p1_client.post(
        "/inner/api/v1/accounts",
        json={"name": "Alice Dup", "email": "alice@example.com"},
        headers=HEADERS,
    )
    assert dup.status_code == 409

    updated = inner_v1_p1_client.patch(
        f"/inner/api/v1/accounts/{account_id}",
        json={"name": "Alice Renamed", "email": "Alice.New@Example.com", "status": "banned"},
        headers=HEADERS,
    )
    assert updated.status_code == 200
    assert updated.get_json()["normalized_email"] == "alice.new@example.com"
    assert updated.get_json()["status"] == "banned"

    with sqlite_session_factory.begin() as session:
        session.add(
            AccountIntegrate(
                account_id=account_id,
                provider="github",
                open_id="gh-1",
                encrypted_token="tok",
            )
        )

    deleted = inner_v1_p1_client.delete(f"/inner/api/v1/accounts/{account_id}", headers=HEADERS)
    assert deleted.status_code == 200
    assert inner_v1_p1_client.delete(f"/inner/api/v1/accounts/{account_id}", headers=HEADERS).status_code == 404


def test_workspace_member_cas_batch_delete_and_ownership_transfer(
    inner_v1_p1_client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        ws = Tenant(name="Core", status=TenantStatus.NORMAL)
        owner = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
        member = Account(name="Member", email="member@example.com", status=AccountStatus.ACTIVE)
        session.add_all([ws, owner, member])
        session.flush()
        ws_id, owner_id, member_id = ws.id, owner.id, member.id

    j_owner = inner_v1_p1_client.post(
        "/inner/api/v1/workspace-members",
        json={"workspace_id": ws_id, "account_id": owner_id, "role": "owner", "current": True},
        headers=HEADERS,
    )
    assert j_owner.status_code == 200

    j_member = inner_v1_p1_client.post(
        "/inner/api/v1/workspace-members",
        json={"workspace_id": ws_id, "account_id": member_id, "role": "normal", "current": False},
        headers=HEADERS,
    )
    assert j_member.status_code == 200
    member_join_id = j_member.get_json()["id"]

    # CAS mismatch -> 409, match -> 200.
    assert (
        inner_v1_p1_client.patch(
            f"/inner/api/v1/workspace-members/{member_join_id}",
            json={"role": "admin", "expected_role": "editor"},
            headers=HEADERS,
        ).status_code
        == 409
    )
    ok_patch = inner_v1_p1_client.patch(
        f"/inner/api/v1/workspace-members/{member_join_id}",
        json={"role": "admin", "expected_role": "normal"},
        headers=HEADERS,
    )
    assert ok_patch.status_code == 200
    assert ok_patch.get_json()["role"] == "admin"

    # Transfer ownership -> former owner becomes editor, member becomes owner.
    transfer = inner_v1_p1_client.post(
        f"/inner/api/v1/workspaces/{ws_id}/ownership:transfer",
        json={"from_account_id": owner_id, "to_account_id": member_id, "from_new_role": "editor"},
        headers=HEADERS,
    )
    assert transfer.status_code == 200
    assert transfer.get_json()["former_owner"]["role"] == "editor"
    assert transfer.get_json()["new_owner"]["role"] == "owner"

    # Empty batchDelete rejected with 400; constrained batchDelete removes non-owners only.
    assert (
        inner_v1_p1_client.post("/inner/api/v1/workspace-members:batchDelete", json={}, headers=HEADERS).status_code
        == 400
    )
    batch_del = inner_v1_p1_client.post(
        "/inner/api/v1/workspace-members:batchDelete",
        json={"workspace_id": ws_id, "role_neq": "owner"},
        headers=HEADERS,
    )
    assert batch_del.status_code == 200
    assert batch_del.get_json()["deleted"] == 1


def test_end_user_get_or_create_and_oauth_token_lookup_revoke(
    inner_v1_p1_client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        ws = Tenant(name="AppsWS", status=TenantStatus.NORMAL)
        session.add(ws)
        session.flush()
        app = App(tenant_id=ws.id, name="Demo", mode=AppMode.CHAT, enable_site=True, enable_api=True)
        token = OAuthAccessToken(
            subject_email="u@example.com",
            subject_issuer="dify:account",
            client_id="cli",
            device_label="mac",
            prefix="dfoa_",
            token_hash="abc123hash",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.add_all([app, token])
        session.flush()
        ws_id, app_id, token_id = ws.id, app.id, token.id

    first = inner_v1_p1_client.post(
        "/inner/api/v1/end-users:getOrCreate",
        json={"tenant_id": ws_id, "app_id": app_id, "type": "browser", "session_id": "sess-1", "is_anonymous": False},
        headers=HEADERS,
    )
    assert first.status_code == 201
    assert first.get_json()["created"] is True
    end_user_id = first.get_json()["end_user"]["id"]

    second = inner_v1_p1_client.post(
        "/inner/api/v1/end-users:getOrCreate",
        json={"tenant_id": ws_id, "app_id": app_id, "type": "browser", "session_id": "sess-1"},
        headers=HEADERS,
    )
    assert second.status_code == 200
    assert second.get_json()["created"] is False
    assert second.get_json()["end_user"]["id"] == end_user_id

    assert (
        inner_v1_p1_client.post(
            "/inner/api/v1/end-users:getOrCreate",
            json={"tenant_id": ws_id, "app_id": str(uuid4()), "type": "browser", "session_id": "sess-x"},
            headers=HEADERS,
        ).status_code
        == 404
    )

    lookup = inner_v1_p1_client.post(
        "/inner/api/v1/oauth-access-tokens:lookup",
        json={"token_hash": "abc123hash"},
        headers=HEADERS,
    )
    assert lookup.status_code == 200
    assert lookup.get_json()["id"] == token_id
    assert "token_hash" not in lookup.get_json()

    revoked_first = inner_v1_p1_client.post(f"/inner/api/v1/oauth-access-tokens/{token_id}:revoke", headers=HEADERS)
    assert revoked_first.status_code == 200
    assert revoked_first.get_json() == {"revoked": True}

    revoked_second = inner_v1_p1_client.post(f"/inner/api/v1/oauth-access-tokens/{token_id}:revoke", headers=HEADERS)
    assert revoked_second.status_code == 200
    assert revoked_second.get_json() == {"revoked": False}

    assert (
        inner_v1_p1_client.post(
            "/inner/api/v1/oauth-access-tokens:lookup",
            json={"token_hash": "abc123hash"},
            headers=HEADERS,
        ).status_code
        == 404
    )
