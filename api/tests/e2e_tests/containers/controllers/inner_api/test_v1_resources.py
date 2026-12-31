from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from configs import dify_config
from enums.account import TenantAccountRole
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantStatus
from models.dataset import Dataset, Document, Pipeline
from models.enums import (
    ApiTokenType,
    AppStatus,
    CustomizeTokenStrategy,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
)
from models.model import ApiToken, App, AppMode, DifySetup, Site

INNER_KEY = "container-inner-v1-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


def _seed_setup(db_session: Session) -> None:
    db_session.add(DifySetup(version="inner-v1-integration-test", instance_id=str(uuid4())))
    db_session.commit()


def _seed_core_fixtures(db_session: Session) -> dict[str, str]:
    _seed_setup(db_session)

    acc1 = Account(
        name="Alice_100%",
        email="Alice@Example.com",
        normalized_email="alice@example.com",
        password="secret-password-hash",
        password_salt="secret-salt",
        status=AccountStatus.ACTIVE,
    )
    acc2 = Account(
        name="Bob Jones",
        email="Bob@Example.com",
        normalized_email=None,
        status=AccountStatus.BANNED,
    )
    acc3 = Account(
        name="Charlie Outsider",
        email="charlie@other.org",
        normalized_email="charlie@other.org",
        status=AccountStatus.ACTIVE,
    )

    ws1 = Tenant(name="Engineering", plan="sandbox", status=TenantStatus.NORMAL, encrypt_public_key="pub-key-pem")
    ws2 = Tenant(name="Archived Team", plan="basic", status=TenantStatus.ARCHIVE)

    db_session.add_all([acc1, acc2, acc3, ws1, ws2])
    db_session.flush()

    join1 = TenantAccountJoin(
        tenant_id=ws1.id,
        account_id=acc1.id,
        role=TenantAccountRole.OWNER,
        current=True,
    )
    join2 = TenantAccountJoin(
        tenant_id=ws1.id,
        account_id=acc2.id,
        role=TenantAccountRole.NORMAL,
        current=False,
        invited_by=acc1.id,
    )
    join3 = TenantAccountJoin(
        tenant_id=ws2.id,
        account_id=acc3.id,
        role=TenantAccountRole.OWNER,
        current=True,
    )

    workflow_id = str(uuid4())
    model_config_id = str(uuid4())
    app1 = App(
        tenant_id=ws1.id,
        name="Support Bot",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        workflow_id=workflow_id,
        status=AppStatus.NORMAL,
        created_by=acc1.id,
    )
    app2 = App(
        tenant_id=ws2.id,
        name="Draft Chat",
        mode=AppMode.CHAT,
        enable_site=False,
        enable_api=False,
        app_model_config_id=model_config_id,
        status=AppStatus.NORMAL,
        created_by=acc3.id,
    )
    db_session.add_all([join1, join2, join3, app1, app2])
    db_session.flush()

    site1 = Site(
        app_id=app1.id,
        title="Support Portal",
        code="support-portal-code",
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
        status=AppStatus.NORMAL,
    )
    site2 = Site(
        app_id=app2.id,
        title="Draft Portal",
        code="draft-portal-code",
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
        status=AppStatus.NORMAL,
    )

    token1 = ApiToken(
        type=ApiTokenType.APP,
        token="app-integration-secret-token",
        app_id=app1.id,
        tenant_id=ws1.id,
    )

    pipeline1 = Pipeline(
        tenant_id=ws1.id,
        name="Docs Pipeline",
        description="Ingest docs",
        workflow_id=workflow_id,
        is_public=False,
        is_published=True,
        created_by=acc1.id,
    )
    db_session.add_all([site1, site2, token1, pipeline1])
    db_session.flush()

    dataset1 = Dataset(
        tenant_id=ws1.id,
        name="Knowledge Base",
        provider="vendor",
        pipeline_id=pipeline1.id,
        enable_api=True,
        created_by=acc1.id,
    )
    db_session.add(dataset1)
    db_session.flush()

    doc1 = Document(
        tenant_id=ws1.id,
        dataset_id=dataset1.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name="handbook.pdf",
        created_from=DocumentCreatedFrom.WEB,
        created_by=acc1.id,
        indexing_status=IndexingStatus.COMPLETED,
        enabled=True,
        archived=False,
        word_count=120,
        tokens=240,
    )
    db_session.add(doc1)
    db_session.commit()

    return {
        "acc1": acc1.id,
        "acc2": acc2.id,
        "acc3": acc3.id,
        "ws1": ws1.id,
        "ws2": ws2.id,
        "app1": app1.id,
        "app2": app2.id,
        "workflow_id": workflow_id,
        "model_config_id": model_config_id,
        "site1": site1.id,
        "site2": site2.id,
        "token1": token1.id,
        "pipeline1": pipeline1.id,
        "dataset1": dataset1.id,
        "doc1": doc1.id,
    }


def test_inner_v1_auth_and_feature_gate(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = _seed_core_fixtures(db_session_with_containers)

    monkeypatch.setattr(dify_config, "INNER_API", False)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)
    disabled = test_client_with_containers.get(f"/inner/api/v1/accounts/{ids['acc1']}", headers=HEADERS)
    assert disabled.status_code == 404

    monkeypatch.setattr(dify_config, "INNER_API", True)
    bad_header_cases: tuple[dict[str, str], ...] = ({}, {"X-Inner-Api-Key": "wrong-key"})
    for bad_headers in bad_header_cases:
        unauthorized = test_client_with_containers.get(f"/inner/api/v1/accounts/{ids['acc1']}", headers=bad_headers)
        assert unauthorized.status_code == 401


def test_inner_v1_accounts_endpoints(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)
    ids = _seed_core_fixtures(db_session_with_containers)
    missing_id = str(uuid4())

    detail = test_client_with_containers.get(f"/inner/api/v1/accounts/{ids['acc1']}", headers=HEADERS)
    assert detail.status_code == 200
    body = detail.get_json()
    assert body["id"] == ids["acc1"]
    assert body["email"] == "Alice@Example.com"
    assert "password" not in body
    assert "password_salt" not in body

    assert test_client_with_containers.get(f"/inner/api/v1/accounts/{missing_id}", headers=HEADERS).status_code == 404

    batch = test_client_with_containers.post(
        "/inner/api/v1/accounts:batchGet",
        json={"ids": [ids["acc1"], ids["acc1"], missing_id]},
        headers=HEADERS,
    )
    assert batch.status_code == 200
    assert [item["id"] for item in batch.get_json()["items"]] == [ids["acc1"]]

    empty_batch = test_client_with_containers.post(
        "/inner/api/v1/accounts:batchGet",
        json={"ids": []},
        headers=HEADERS,
    )
    assert empty_batch.status_code == 200
    assert empty_batch.get_json()["items"] == []

    # Case-insensitive email_match matches both normalized_email and NULL-normalized legacy rows.
    for query_email, expected_id in (("alice@example.com", ids["acc1"]), ("bob@example.com", ids["acc2"])):
        resp = test_client_with_containers.post(
            "/inner/api/v1/accounts:search",
            json={"email_match": query_email},
            headers=HEADERS,
        )
        assert resp.status_code == 200
        assert resp.get_json()["total"] == 1
        assert [item["id"] for item in resp.get_json()["items"]] == [expected_id]

    # LIKE wildcard characters (% and _) are escaped and matched literally.
    wildcard = test_client_with_containers.post(
        "/inner/api/v1/accounts:search",
        json={"name_icontains": "100%"},
        headers=HEADERS,
    )
    assert wildcard.status_code == 200
    assert [item["id"] for item in wildcard.get_json()["items"]] == [ids["acc1"]]

    # Workspace membership filter + id_not_in + include_count=False.
    scoped = test_client_with_containers.post(
        "/inner/api/v1/accounts:search",
        json={"workspace_id": ids["ws1"], "id_not_in": [ids["acc2"]], "include_count": False},
        headers=HEADERS,
    )
    assert scoped.status_code == 200
    assert scoped.get_json()["total"] is None
    assert [item["id"] for item in scoped.get_json()["items"]] == [ids["acc1"]]


def test_inner_v1_workspaces_and_members_endpoints(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)
    ids = _seed_core_fixtures(db_session_with_containers)
    missing_id = str(uuid4())

    ws_detail = test_client_with_containers.get(f"/inner/api/v1/workspaces/{ids['ws1']}", headers=HEADERS)
    assert ws_detail.status_code == 200
    ws_body = ws_detail.get_json()
    assert ws_body["name"] == "Engineering"
    assert ws_body["encrypt_public_key"] == "pub-key-pem"

    assert test_client_with_containers.get(f"/inner/api/v1/workspaces/{missing_id}", headers=HEADERS).status_code == 404

    ws_search = test_client_with_containers.post(
        "/inner/api/v1/workspaces:search",
        json={
            "name_ieq": "engineering",
            "status": "normal",
            "created_at_gte": int(datetime(2020, 1, 1, tzinfo=UTC).timestamp()),
        },
        headers=HEADERS,
    )
    assert ws_search.status_code == 200
    assert ws_search.get_json()["total"] == 1
    assert [item["id"] for item in ws_search.get_json()["items"]] == [ids["ws1"]]

    ws_batch = test_client_with_containers.post(
        "/inner/api/v1/workspaces:batchGet",
        json={"ids": [ids["ws1"], ids["ws2"]]},
        headers=HEADERS,
    )
    assert ws_batch.status_code == 200
    assert {item["id"] for item in ws_batch.get_json()["items"]} == {ids["ws1"], ids["ws2"]}

    members = test_client_with_containers.post(
        "/inner/api/v1/workspace-members:search",
        json={"workspace_id_in": [ids["ws1"]], "invited_by": ids["acc1"], "current": False},
        headers=HEADERS,
    )
    assert members.status_code == 200
    assert members.get_json()["total"] == 1
    assert [item["account_id"] for item in members.get_json()["items"]] == [ids["acc2"]]


def test_inner_v1_apps_sites_and_api_tokens_endpoints(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)
    ids = _seed_core_fixtures(db_session_with_containers)
    missing_id = str(uuid4())

    app_search = test_client_with_containers.post(
        "/inner/api/v1/apps:search",
        json={
            "tenant_id_in": [ids["ws1"], ids["ws2"]],
            "id_not_in": [ids["app2"]],
            "has_workflow": True,
            "enable_site": True,
            "mode_in": ["workflow"],
            "name_icontains": "support",
        },
        headers=HEADERS,
    )
    assert app_search.status_code == 200
    assert app_search.get_json()["total"] == 1
    assert [item["id"] for item in app_search.get_json()["items"]] == [ids["app1"]]

    by_model_config = test_client_with_containers.post(
        "/inner/api/v1/apps:search",
        json={"has_app_model_config": True, "app_model_config_id": ids["model_config_id"]},
        headers=HEADERS,
    )
    assert by_model_config.status_code == 200
    assert [item["id"] for item in by_model_config.get_json()["items"]] == [ids["app2"]]

    app_batch = test_client_with_containers.post(
        "/inner/api/v1/apps:batchGet",
        json={"ids": [ids["app1"], ids["app2"]]},
        headers=HEADERS,
    )
    assert app_batch.status_code == 200
    assert {item["id"] for item in app_batch.get_json()["items"]} == {ids["app1"], ids["app2"]}

    app_detail = test_client_with_containers.get(f"/inner/api/v1/apps/{ids['app1']}", headers=HEADERS)
    assert app_detail.status_code == 200
    assert app_detail.get_json()["workflow_id"] == ids["workflow_id"]
    assert test_client_with_containers.get(f"/inner/api/v1/apps/{missing_id}", headers=HEADERS).status_code == 404

    sites = test_client_with_containers.get(
        f"/inner/api/v1/sites?app_ids={ids['app1']}&app_ids={ids['app2']}&code=support-portal-code&status=normal",
        headers=HEADERS,
    )
    assert sites.status_code == 200
    assert [item["id"] for item in sites.get_json()["items"]] == [ids["site1"]]

    site_detail = test_client_with_containers.get(f"/inner/api/v1/sites/{ids['site1']}", headers=HEADERS)
    assert site_detail.status_code == 200
    assert site_detail.get_json()["title"] == "Support Portal"
    assert test_client_with_containers.get(f"/inner/api/v1/sites/{missing_id}", headers=HEADERS).status_code == 404

    token_lookup = test_client_with_containers.post(
        "/inner/api/v1/api-tokens:lookup",
        json={"token": "app-integration-secret-token"},
        headers=HEADERS,
    )
    assert token_lookup.status_code == 200
    token_body = token_lookup.get_json()
    assert token_body["id"] == ids["token1"]
    assert token_body["app_id"] == ids["app1"]
    assert "token" not in token_body

    assert (
        test_client_with_containers.post(
            "/inner/api/v1/api-tokens:lookup",
            json={"token": "non-existent-token"},
            headers=HEADERS,
        ).status_code
        == 404
    )

    token_detail = test_client_with_containers.get(f"/inner/api/v1/api-tokens/{ids['token1']}", headers=HEADERS)
    assert token_detail.status_code == 200
    assert token_detail.get_json()["id"] == ids["token1"]
    assert "token" not in token_detail.get_json()
    assert test_client_with_containers.get(f"/inner/api/v1/api-tokens/{missing_id}", headers=HEADERS).status_code == 404


def test_inner_v1_datasets_pipelines_and_documents_endpoints(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)
    ids = _seed_core_fixtures(db_session_with_containers)
    missing_id = str(uuid4())

    ds_batch = test_client_with_containers.post(
        "/inner/api/v1/datasets:batchGet",
        json={"pipeline_ids": [ids["pipeline1"]]},
        headers=HEADERS,
    )
    assert ds_batch.status_code == 200
    assert [item["id"] for item in ds_batch.get_json()["items"]] == [ids["dataset1"]]

    ds_detail = test_client_with_containers.get(f"/inner/api/v1/datasets/{ids['dataset1']}", headers=HEADERS)
    assert ds_detail.status_code == 200
    assert ds_detail.get_json()["name"] == "Knowledge Base"
    assert test_client_with_containers.get(f"/inner/api/v1/datasets/{missing_id}", headers=HEADERS).status_code == 404

    pl_batch = test_client_with_containers.post(
        "/inner/api/v1/pipelines:batchGet",
        json={"ids": [ids["pipeline1"], missing_id]},
        headers=HEADERS,
    )
    assert pl_batch.status_code == 200
    assert [item["id"] for item in pl_batch.get_json()["items"]] == [ids["pipeline1"]]

    doc_detail = test_client_with_containers.get(f"/inner/api/v1/documents/{ids['doc1']}", headers=HEADERS)
    assert doc_detail.status_code == 200
    assert doc_detail.get_json()["name"] == "handbook.pdf"
    assert doc_detail.get_json()["dataset_id"] == ids["dataset1"]
    assert test_client_with_containers.get(f"/inner/api/v1/documents/{missing_id}", headers=HEADERS).status_code == 404
