"""End-to-end HTTP + SQLite persistence tests for generic inner API v1 P0 read endpoints."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import bp
from controllers.inner_api.v1 import accounts as v1_accounts
from controllers.inner_api.v1 import apps as v1_apps
from controllers.inner_api.v1 import datasets as v1_datasets
from controllers.inner_api.v1 import workspaces as v1_workspaces
from enums.account import TenantAccountRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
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
from models.model import ApiToken, App, AppMode, Site

INNER_KEY = "test-inner-v1-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}

ACCOUNT_1 = "11111111-1111-4111-8111-111111111111"
ACCOUNT_2 = "22222222-2222-4222-8222-222222222222"
WORKSPACE_1 = "33333333-3333-4333-8333-333333333333"
WORKSPACE_2 = "44444444-4444-4444-8444-444444444444"
APP_1 = "55555555-5555-4555-8555-555555555555"
APP_2 = "66666666-6666-4666-8666-666666666666"
WORKFLOW_1 = "77777777-7777-4777-8777-777777777777"
SITE_1 = "88888888-8888-4888-8888-888888888888"
TOKEN_1 = "99999999-9999-4999-8999-999999999999"
DATASET_1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PIPELINE_1 = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
DOCUMENT_1 = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
MISSING_UUID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


@pytest.fixture(scope="module")
def _inner_v1_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def inner_v1_client(
    _inner_v1_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> FlaskClient:
    """Mount inner API v1 routes against real SQLite persistence seeded with P0 fixtures."""
    config_overrides(INNER_API=True, INNER_API_KEY=INNER_KEY)
    redis, _ = redis_transport
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password="",
        redis=redis,
    )

    with sqlite_session_factory.begin() as session:
        acc1 = Account(
            name="Alice Smith",
            email="Alice@Example.com",
            normalized_email="alice@example.com",
            password="secret-password-hash",
            password_salt="secret-salt",
            status=AccountStatus.ACTIVE,
        )
        acc1.id = ACCOUNT_1
        acc2 = Account(
            name="Bob Jones",
            email="Bob@Example.com",
            normalized_email=None,
            status=AccountStatus.BANNED,
        )
        acc2.id = ACCOUNT_2

        ws1 = Tenant(name="Engineering", plan="sandbox", status=TenantStatus.NORMAL)
        ws1.id = WORKSPACE_1
        ws2 = Tenant(name="Archived Team", plan="basic", status=TenantStatus.ARCHIVE)
        ws2.id = WORKSPACE_2

        join1 = TenantAccountJoin(
            tenant_id=WORKSPACE_1,
            account_id=ACCOUNT_1,
            role=TenantAccountRole.OWNER,
            current=True,
        )
        join2 = TenantAccountJoin(
            tenant_id=WORKSPACE_1,
            account_id=ACCOUNT_2,
            role=TenantAccountRole.NORMAL,
            current=False,
        )

        app1 = App(
            id=APP_1,
            tenant_id=WORKSPACE_1,
            name="Support Bot",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
            workflow_id=WORKFLOW_1,
            status=AppStatus.NORMAL,
            created_by=ACCOUNT_1,
        )
        app2 = App(
            id=APP_2,
            tenant_id=WORKSPACE_2,
            name="Draft Helper",
            mode=AppMode.CHAT,
            enable_site=False,
            enable_api=False,
            status=AppStatus.NORMAL,
            created_by=ACCOUNT_2,
        )

        site1 = Site(
            id=SITE_1,
            app_id=APP_1,
            title="Support Portal",
            code="support-code",
            default_language="en-US",
            customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
            status=AppStatus.NORMAL,
        )

        token1 = ApiToken(
            id=TOKEN_1,
            type=ApiTokenType.APP,
            token="app-secret-token-value",
            app_id=APP_1,
            tenant_id=WORKSPACE_1,
        )

        pipeline1 = Pipeline(
            tenant_id=WORKSPACE_1,
            name="Docs Pipeline",
            description="Ingest docs",
            workflow_id=WORKFLOW_1,
            is_public=False,
            is_published=True,
            created_by=ACCOUNT_1,
        )
        pipeline1.id = PIPELINE_1

        dataset1 = Dataset(
            id=DATASET_1,
            tenant_id=WORKSPACE_1,
            name="Knowledge Base",
            provider="vendor",
            pipeline_id=PIPELINE_1,
            enable_api=True,
            created_by=ACCOUNT_1,
        )

        doc1 = Document(
            id=DOCUMENT_1,
            tenant_id=WORKSPACE_1,
            dataset_id=DATASET_1,
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            batch="batch-1",
            name="handbook.pdf",
            created_from=DocumentCreatedFrom.WEB,
            created_by=ACCOUNT_1,
            indexing_status=IndexingStatus.COMPLETED,
            enabled=True,
            archived=False,
            word_count=120,
            tokens=240,
        )

        session.add_all([acc1, acc2, ws1, ws2, join1, join2, app1, app2, site1, token1, pipeline1, dataset1, doc1])

    for mod in (v1_accounts, v1_workspaces, v1_apps, v1_datasets):
        monkeypatch.setattr(mod, "application_services", lambda: services)
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    return _inner_v1_app.test_client()


@pytest.mark.parametrize("api_key", [None, "wrong-key"])
def test_v1_rejects_unauthorized_callers(inner_v1_client: FlaskClient, api_key: str | None) -> None:
    headers = {"X-Inner-Api-Key": api_key} if api_key is not None else {}
    resp = inner_v1_client.get(f"/inner/api/v1/accounts/{ACCOUNT_1}", headers=headers)
    assert resp.status_code == 401


def test_accounts_search_batch_get_and_detail(inner_v1_client: FlaskClient) -> None:
    detail = inner_v1_client.get(f"/inner/api/v1/accounts/{ACCOUNT_1}", headers=HEADERS)
    assert detail.status_code == 200
    body = detail.get_json()
    assert body["id"] == ACCOUNT_1
    assert body["email"] == "Alice@Example.com"
    assert "password" not in body
    assert "password_salt" not in body

    missing = inner_v1_client.get(f"/inner/api/v1/accounts/{MISSING_UUID}", headers=HEADERS)
    assert missing.status_code == 404

    batch = inner_v1_client.post(
        "/inner/api/v1/accounts:batch-get",
        json={"ids": [ACCOUNT_1, ACCOUNT_1, MISSING_UUID]},
        headers=HEADERS,
    )
    assert batch.status_code == 200
    assert [item["id"] for item in batch.get_json()["items"]] == [ACCOUNT_1]

    # Case-insensitive email_match works for both populated and NULL normalized_email.
    match_bob = inner_v1_client.post(
        "/inner/api/v1/accounts:search",
        json={"email_match": "bob@example.com"},
        headers=HEADERS,
    )
    assert match_bob.status_code == 200
    assert match_bob.get_json()["total"] == 1
    assert [item["id"] for item in match_bob.get_json()["items"]] == [ACCOUNT_2]

    # id_not_in + workspace_id + include_count=False.
    excluded = inner_v1_client.post(
        "/inner/api/v1/accounts:search",
        json={"workspace_id": WORKSPACE_1, "id_not_in": [ACCOUNT_2], "include_count": False},
        headers=HEADERS,
    )
    assert excluded.status_code == 200
    assert excluded.get_json()["total"] is None
    assert [item["id"] for item in excluded.get_json()["items"]] == [ACCOUNT_1]


def test_workspaces_and_members_endpoints(inner_v1_client: FlaskClient) -> None:
    ws_detail = inner_v1_client.get(f"/inner/api/v1/workspaces/{WORKSPACE_1}", headers=HEADERS)
    assert ws_detail.status_code == 200
    assert ws_detail.get_json()["name"] == "Engineering"
    assert "encrypt_public_key" not in ws_detail.get_json()

    ws_search = inner_v1_client.post(
        "/inner/api/v1/workspaces:search",
        json={"name_ieq": "engineering", "status": "normal"},
        headers=HEADERS,
    )
    assert ws_search.status_code == 200
    assert ws_search.get_json()["total"] == 1
    assert [item["id"] for item in ws_search.get_json()["items"]] == [WORKSPACE_1]

    ws_batch = inner_v1_client.post(
        "/inner/api/v1/workspaces:batch-get",
        json={"ids": [WORKSPACE_1, WORKSPACE_2]},
        headers=HEADERS,
    )
    assert ws_batch.status_code == 200
    assert {item["id"] for item in ws_batch.get_json()["items"]} == {WORKSPACE_1, WORKSPACE_2}

    members = inner_v1_client.post(
        "/inner/api/v1/workspace-members:search",
        json={"workspace_id_in": [WORKSPACE_1], "role": "owner"},
        headers=HEADERS,
    )
    assert members.status_code == 200
    assert members.get_json()["total"] == 1
    assert [item["account_id"] for item in members.get_json()["items"]] == [ACCOUNT_1]


def test_apps_sites_and_api_tokens_endpoints(inner_v1_client: FlaskClient) -> None:
    app_search = inner_v1_client.post(
        "/inner/api/v1/apps:search",
        json={"has_workflow": True, "enable_site": True, "name_icontains": "support"},
        headers=HEADERS,
    )
    assert app_search.status_code == 200
    assert app_search.get_json()["total"] == 1
    assert [item["id"] for item in app_search.get_json()["items"]] == [APP_1]

    app_batch = inner_v1_client.post(
        "/inner/api/v1/apps:batch-get",
        json={"ids": [APP_1, APP_2]},
        headers=HEADERS,
    )
    assert app_batch.status_code == 200
    assert {item["id"] for item in app_batch.get_json()["items"]} == {APP_1, APP_2}

    app_detail = inner_v1_client.get(f"/inner/api/v1/apps/{APP_1}", headers=HEADERS)
    assert app_detail.status_code == 200
    assert app_detail.get_json()["workflow_id"] == WORKFLOW_1

    site_list = inner_v1_client.get(
        f"/inner/api/v1/sites?app_ids={APP_1}&code=support-code&status=normal",
        headers=HEADERS,
    )
    assert site_list.status_code == 200
    assert [item["id"] for item in site_list.get_json()["items"]] == [SITE_1]

    site_detail = inner_v1_client.get(f"/inner/api/v1/sites/{SITE_1}", headers=HEADERS)
    assert site_detail.status_code == 200
    assert site_detail.get_json()["title"] == "Support Portal"

    token_lookup = inner_v1_client.post(
        "/inner/api/v1/api-tokens:lookup",
        json={"token": "app-secret-token-value"},
        headers=HEADERS,
    )
    assert token_lookup.status_code == 200
    token_body = token_lookup.get_json()
    assert token_body["id"] == TOKEN_1
    assert token_body["app_id"] == APP_1
    assert "token" not in token_body

    token_detail = inner_v1_client.get(f"/inner/api/v1/api-tokens/{TOKEN_1}", headers=HEADERS)
    assert token_detail.status_code == 200
    assert token_detail.get_json()["id"] == TOKEN_1


def test_datasets_pipelines_and_documents_endpoints(inner_v1_client: FlaskClient) -> None:
    ds_batch = inner_v1_client.post(
        "/inner/api/v1/datasets:batch-get",
        json={"pipeline_ids": [PIPELINE_1]},
        headers=HEADERS,
    )
    assert ds_batch.status_code == 200
    assert [item["id"] for item in ds_batch.get_json()["items"]] == [DATASET_1]

    ds_detail = inner_v1_client.get(f"/inner/api/v1/datasets/{DATASET_1}", headers=HEADERS)
    assert ds_detail.status_code == 200
    assert ds_detail.get_json()["name"] == "Knowledge Base"

    pl_batch = inner_v1_client.post(
        "/inner/api/v1/pipelines:batch-get",
        json={"ids": [PIPELINE_1]},
        headers=HEADERS,
    )
    assert pl_batch.status_code == 200
    assert [item["id"] for item in pl_batch.get_json()["items"]] == [PIPELINE_1]

    doc_detail = inner_v1_client.get(f"/inner/api/v1/documents/{DOCUMENT_1}", headers=HEADERS)
    assert doc_detail.status_code == 200
    assert doc_detail.get_json()["name"] == "handbook.pdf"
    assert doc_detail.get_json()["dataset_id"] == DATASET_1
