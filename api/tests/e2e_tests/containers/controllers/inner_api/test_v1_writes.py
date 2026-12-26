from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from configs import dify_config
from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from graphon.file.enums import FileTransferMethod, FileType
from models.account import Account, AccountIntegrate, AccountStatus, Tenant, TenantAccountJoin, TenantStatus
from models.dataset import Dataset, DatasetPermission, Document
from models.enums import (
    AppStatus,
    ConversationFromSource,
    ConversationStatus,
    CustomizeTokenStrategy,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    MessageFileBelongsTo,
    TagType,
)
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from models.model import App, AppMode, Conversation, DifySetup, Message, MessageFile, Site, Tag
from models.oauth import OAuthAccessToken

INNER_KEY = "container-inner-v1-p1-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


def _enable_inner_api(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    db_session.add(DifySetup(version="inner-v1-p1-integration-test", instance_id=str(uuid4())))
    db_session.commit()
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)


def test_inner_v1_account_write_lifecycle_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)

    created = test_client_with_containers.post(
        "/inner/api/v1/accounts",
        json={"name": "Alice", "email": "Alice@Example.com", "password": "pw", "password_salt": "salt"},
        headers=HEADERS,
    )
    assert created.status_code == 201
    account_id = created.get_json()["id"]
    assert "password" not in created.get_json()

    db_session_with_containers.expire_all()
    contact = db_session_with_containers.scalar(
        select(HumanInputContactIdentity).where(HumanInputContactIdentity.account_id == account_id)
    )
    assert contact is not None
    assert contact.subject_type == ContactSubjectType.ACCOUNT

    assert (
        test_client_with_containers.post(
            "/inner/api/v1/accounts",
            json={"name": "Dup", "email": "alice@example.com"},
            headers=HEADERS,
        ).status_code
        == 409
    )

    updated = test_client_with_containers.patch(
        f"/inner/api/v1/accounts/{account_id}",
        json={"name": "Alice Updated", "email": "Alice2@Example.com", "status": "banned"},
        headers=HEADERS,
    )
    assert updated.status_code == 200
    assert updated.get_json()["normalized_email"] == "alice2@example.com"

    ws = Tenant(name="DelWS", status=TenantStatus.NORMAL)
    db_session_with_containers.add(ws)
    db_session_with_containers.flush()
    db_session_with_containers.add_all(
        [
            TenantAccountJoin(tenant_id=ws.id, account_id=account_id, role=TenantAccountRole.NORMAL),
            AccountIntegrate(account_id=account_id, provider="github", open_id="gh-pg", encrypted_token="enc"),
        ]
    )
    db_session_with_containers.commit()

    deleted = test_client_with_containers.delete(f"/inner/api/v1/accounts/{account_id}", headers=HEADERS)
    assert deleted.status_code == 200

    db_session_with_containers.expire_all()
    assert db_session_with_containers.get(Account, account_id) is None
    assert (
        db_session_with_containers.scalar(
            select(func.count(TenantAccountJoin.id)).where(TenantAccountJoin.account_id == account_id)
        )
        == 0
    )
    assert (
        db_session_with_containers.scalar(
            select(func.count(AccountIntegrate.id)).where(AccountIntegrate.account_id == account_id)
        )
        == 0
    )


def test_inner_v1_workspace_members_ownership_and_resource_transfer_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)

    ws = Tenant(name="Org", status=TenantStatus.NORMAL)
    owner = Account(name="Owner", email="owner@org.com", status=AccountStatus.ACTIVE)
    departing = Account(name="Departing", email="dep@org.com", status=AccountStatus.ACTIVE)
    db_session_with_containers.add_all([ws, owner, departing])
    db_session_with_containers.flush()
    db_session_with_containers.add_all(
        [
            TenantAccountJoin(tenant_id=ws.id, account_id=owner.id, role=TenantAccountRole.OWNER, current=True),
            TenantAccountJoin(tenant_id=ws.id, account_id=departing.id, role=TenantAccountRole.EDITOR, current=False),
        ]
    )

    app = App(
        tenant_id=ws.id,
        name="Departing App",
        mode=AppMode.CHAT,
        enable_site=True,
        enable_api=True,
        status=AppStatus.NORMAL,
        created_by=departing.id,
        updated_by=departing.id,
        maintainer=departing.id,
    )
    dataset = Dataset(
        tenant_id=ws.id,
        name="DS",
        provider="vendor",
        enable_api=True,
        created_by=departing.id,
        maintainer=departing.id,
    )
    tag = Tag(tenant_id=ws.id, type=TagType.APP, name="v1", created_by=departing.id)
    db_session_with_containers.add_all([app, dataset, tag])
    db_session_with_containers.flush()

    site = Site(
        app_id=app.id,
        title="App Site",
        code="dep-site",
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
        created_by=departing.id,
        updated_by=departing.id,
    )
    perm = DatasetPermission(dataset_id=dataset.id, account_id=departing.id, tenant_id=ws.id, has_permission=True)
    doc = Document(
        tenant_id=ws.id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="b1",
        name="doc.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by=departing.id,
        indexing_status=IndexingStatus.COMPLETED,
    )
    conv = Conversation(
        app_id=app.id,
        mode=AppMode.CHAT,
        name="c1",
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=departing.id,
    )
    db_session_with_containers.add_all([site, perm, doc, conv])
    db_session_with_containers.flush()

    msg = Message(
        app_id=app.id,
        conversation_id=conv.id,
        query="hi",
        message={},
        answer="hello",
        message_tokens=1,
        message_unit_price=Decimal(0),
        answer_tokens=1,
        answer_unit_price=Decimal(0),
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=departing.id,
    )
    db_session_with_containers.add(msg)
    db_session_with_containers.flush()

    msg_file = MessageFile(
        message_id=msg.id,
        type=FileType.IMAGE,
        transfer_method=FileTransferMethod.REMOTE_URL,
        belongs_to=MessageFileBelongsTo.USER,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=departing.id,
    )
    db_session_with_containers.add(msg_file)
    db_session_with_containers.commit()

    # Transfer departing member's resources to workspace owner (default target).
    transferred = test_client_with_containers.post(
        f"/inner/api/v1/workspaces/{ws.id}/members/{departing.id}:transferResources",
        json={},
        headers=HEADERS,
    )
    assert transferred.status_code == 200
    t_body = transferred.get_json()
    assert t_body["target_account_id"] == owner.id
    assert t_body["deleted_permissions"] == 1
    assert t_body["updated_rows"] >= 9

    db_session_with_containers.expire_all()
    assert db_session_with_containers.get(App, app.id).created_by == owner.id  # type: ignore[union-attr]
    assert db_session_with_containers.get(App, app.id).maintainer == owner.id  # type: ignore[union-attr]
    assert db_session_with_containers.get(Dataset, dataset.id).maintainer == owner.id  # type: ignore[union-attr]
    assert db_session_with_containers.get(Site, site.id).created_by == owner.id  # type: ignore[union-attr]
    assert db_session_with_containers.get(Message, msg.id).from_account_id == owner.id  # type: ignore[union-attr]
    assert db_session_with_containers.get(MessageFile, msg_file.id).created_by == owner.id  # type: ignore[union-attr]
    assert (
        db_session_with_containers.scalar(
            select(func.count(DatasetPermission.id)).where(DatasetPermission.account_id == departing.id)
        )
        == 0
    )

    # Update workspace, transfer ownership, then delete workspace atomically.
    ws_patch = test_client_with_containers.patch(
        f"/inner/api/v1/workspaces/{ws.id}",
        json={"name": "Org Renamed", "status": "archive"},
        headers=HEADERS,
    )
    assert ws_patch.status_code == 200
    assert ws_patch.get_json()["name"] == "Org Renamed"

    own = test_client_with_containers.post(
        f"/inner/api/v1/workspaces/{ws.id}/ownership:transfer",
        json={"from_account_id": owner.id, "to_account_id": departing.id, "from_new_role": "admin"},
        headers=HEADERS,
    )
    assert own.status_code == 200
    assert own.get_json()["new_owner"]["account_id"] == departing.id

    ws_id = ws.id
    ws_del = test_client_with_containers.delete(f"/inner/api/v1/workspaces/{ws_id}", headers=HEADERS)
    assert ws_del.status_code == 200
    db_session_with_containers.expire_all()
    assert db_session_with_containers.get(Tenant, ws_id) is None
    assert (
        db_session_with_containers.scalar(
            select(func.count(TenantAccountJoin.id)).where(TenantAccountJoin.tenant_id == ws_id)
        )
        == 0
    )


def test_inner_v1_end_users_and_oauth_tokens_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)

    ws = Tenant(name="EndUserWS", status=TenantStatus.NORMAL)
    db_session_with_containers.add(ws)
    db_session_with_containers.flush()
    app = App(tenant_id=ws.id, name="WebApp", mode=AppMode.CHAT, enable_site=True, enable_api=True)
    token = OAuthAccessToken(
        subject_email="oauth@example.com",
        subject_issuer="dify:account",
        client_id="client-1",
        device_label="laptop",
        prefix="dfoa_",
        token_hash="pg-token-hash-value",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session_with_containers.add_all([app, token])
    db_session_with_containers.commit()

    created = test_client_with_containers.post(
        "/inner/api/v1/end-users:getOrCreate",
        json={"tenant_id": ws.id, "app_id": app.id, "type": "browser", "session_id": "pg-sess-1"},
        headers=HEADERS,
    )
    assert created.status_code == 201
    eu_id = created.get_json()["end_user"]["id"]

    reused = test_client_with_containers.post(
        "/inner/api/v1/end-users:getOrCreate",
        json={"tenant_id": ws.id, "app_id": app.id, "type": "browser", "session_id": "pg-sess-1"},
        headers=HEADERS,
    )
    assert reused.status_code == 200
    assert reused.get_json()["end_user"]["id"] == eu_id

    detail = test_client_with_containers.get(f"/inner/api/v1/end-users/{eu_id}", headers=HEADERS)
    assert detail.status_code == 200
    assert detail.get_json()["session_id"] == "pg-sess-1"

    batch = test_client_with_containers.post(
        "/inner/api/v1/end-users:batchGet",
        json={"ids": [eu_id, str(uuid4())]},
        headers=HEADERS,
    )
    assert batch.status_code == 200
    assert [item["id"] for item in batch.get_json()["items"]] == [eu_id]

    lookup = test_client_with_containers.post(
        "/inner/api/v1/oauth-access-tokens:lookup",
        json={"token_hash": "pg-token-hash-value"},
        headers=HEADERS,
    )
    assert lookup.status_code == 200
    assert lookup.get_json()["id"] == token.id
    assert "token_hash" not in lookup.get_json()

    rev1 = test_client_with_containers.post(f"/inner/api/v1/oauth-access-tokens/{token.id}:revoke", headers=HEADERS)
    assert rev1.status_code == 200
    assert rev1.get_json() == {"revoked": True}

    rev2 = test_client_with_containers.post(f"/inner/api/v1/oauth-access-tokens/{token.id}:revoke", headers=HEADERS)
    assert rev2.status_code == 200
    assert rev2.get_json() == {"revoked": False}

    db_session_with_containers.expire_all()
    refreshed = db_session_with_containers.get(OAuthAccessToken, token.id)
    assert refreshed is not None
    assert refreshed.revoked_at is not None
    assert refreshed.token_hash is None
