"""Exercise scoped discovery through Flask, live admission, and SQLite queries."""

from collections.abc import Iterator

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flask_login import LoginManager
from flask_restx import Api
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from controllers.service_api import flask_admission
from controllers.service_api.dataset import dataset as controller
from extensions.ext_application_services import ApplicationServices
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import Dataset
from models.enums import ApiTokenType, TagType
from models.model import ApiToken, DatasetApiTokenBinding, Tag, TagBinding
from services.knowledge.datasets.adapters import SQLAlchemyDatasetOperations
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.fixture
def client(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    application_service_graph: ApplicationServices,
) -> Iterator[FlaskClient]:
    apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Workspace")
        tenant.id = "workspace"
        owner = Account(name="Owner", email="owner@example.com")
        owner.id = "owner"
        session.add_all(
            [
                tenant,
                owner,
                TenantAccountJoin(
                    tenant_id="workspace",
                    account_id="owner",
                    role=TenantAccountRole.OWNER,
                ),
            ]
        )
        for dataset_id, workspace_id, creator in (
            ("bound", "workspace", "member"),
            ("unbound", "workspace", "owner"),
            ("foreign", "other", "owner"),
        ):
            session.add(
                Dataset(
                    id=dataset_id,
                    tenant_id=workspace_id,
                    name=dataset_id,
                    created_by=creator,
                    maintainer=creator,
                    permission="only_me",
                    indexing_technique="economy",
                )
            )
        for key_id in ("legacy", "mixed", "kfs", "workspace", "stale"):
            session.add(ApiToken(id=key_id, tenant_id="workspace", type=ApiTokenType.DATASET, token=key_id))
        session.add_all(
            [
                DatasetApiTokenBinding(api_token_id="legacy", dataset_id="bound"),
                DatasetApiTokenBinding(api_token_id="mixed", dataset_id="bound"),
                DatasetApiTokenBinding(
                    api_token_id="mixed", resource_type="knowledge_fs_space", control_space_id="space"
                ),
                DatasetApiTokenBinding(
                    api_token_id="kfs", resource_type="knowledge_fs_space", control_space_id="space"
                ),
                DatasetApiTokenBinding(api_token_id="stale", dataset_id="missing"),
            ]
        )

    def validate_token(scope: str | None = None) -> ApiToken:
        assert scope == "dataset"
        token = flask_admission.peek_service_api_bearer_token()
        with sqlite_session_factory() as session:
            key = session.get(ApiToken, token)
            assert key is not None
            return key

    monkeypatch.setattr(flask_admission, "validate_and_get_api_token", validate_token)
    monkeypatch.setattr(flask_admission, "application_services", lambda: application_service_graph)
    monkeypatch.setattr(controller, "application_services", lambda: application_service_graph)
    # Plugin discovery is unrelated; admission, scope lookup, paging and serialization stay real.
    monkeypatch.setattr(SQLAlchemyDatasetOperations, "embedding_models", lambda _self, _workspace_id: set())
    app = Flask(__name__)
    app.config["TESTING"] = True
    LoginManager().init_app(app)
    api = Api(app)
    api.add_resource(controller.DatasetListApi, "/v1/datasets")
    api.add_resource(controller.DatasetTagsApi, "/v1/datasets/tags")
    with app.test_client() as client:
        yield client


@pytest.mark.parametrize("rbac", [False, True])
@pytest.mark.parametrize(
    ("key", "expected"),
    [("legacy", {"bound"}), ("mixed", {"bound"}), ("workspace", {"bound", "unbound"}), ("stale", set())],
)
@pytest.mark.parametrize("query", ["", "?include_all=true", "?ids=unbound&ids=foreign&ids=bound"])
def test_listing_never_widens_key_scope(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    rbac: bool,
    key: str,
    expected: set[str],
    query: str,
) -> None:
    apply_config_overrides(monkeypatch, RBAC_ENABLED=rbac)
    response = client.get("/v1/datasets" + query, headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 200
    body = response.get_json()
    assert {row["id"] for row in body["data"]} == expected
    assert body["total"] == len(expected)
    assert body["has_more"] is False


@pytest.mark.parametrize("key", ["legacy", "mixed"])
def test_scoped_pagination_and_search_use_authorized_rows(client: FlaskClient, key: str) -> None:
    headers = {"Authorization": f"Bearer {key}"}
    first = client.get("/v1/datasets?limit=1", headers=headers).get_json()
    assert [row["id"] for row in first["data"]] == ["bound"]
    assert first["total"] == 1
    assert first["has_more"] is False
    second = client.get("/v1/datasets?limit=1&page=2", headers=headers).get_json()
    assert second["data"] == []
    assert second["total"] == 1
    search = client.get("/v1/datasets?keyword=unbound", headers=headers).get_json()
    assert search["data"] == []
    assert search["total"] == 0


def test_knowledge_fs_only_and_mixed_scope_change_stay_forbidden(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    assert client.get("/v1/datasets", headers={"Authorization": "Bearer kfs"}).status_code == 403
    assert client.get("/v1/datasets", headers={"Authorization": "Bearer mixed"}).status_code == 200
    with sqlite_session_factory.begin() as session:
        session.execute(
            delete(DatasetApiTokenBinding).where(
                DatasetApiTokenBinding.api_token_id == "mixed",
                DatasetApiTokenBinding.resource_type == "dataset",
            )
        )
    assert client.get("/v1/datasets", headers={"Authorization": "Bearer mixed"}).status_code == 403


@pytest.mark.parametrize("key", ["legacy", "mixed", "kfs"])
def test_scoped_key_cannot_create_dataset(client: FlaskClient, key: str) -> None:
    response = client.post("/v1/datasets", json={"name": "Forbidden"}, headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 403


@pytest.mark.parametrize("key", ["legacy", "mixed"])
def test_scoped_key_cannot_read_unscoped_tags(client: FlaskClient, key: str) -> None:
    assert client.get("/v1/datasets/tags", headers={"Authorization": f"Bearer {key}"}).status_code == 403


def test_tag_filter_intersects_scope_before_counting(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        tag = Tag(tenant_id="workspace", type=TagType.KNOWLEDGE, name="Selected", created_by="owner")
        session.add(tag)
        session.flush()
        tag_id = tag.id
        session.add(TagBinding(tenant_id="workspace", tag_id=tag_id, target_id="unbound", created_by="owner"))
    response = client.get(f"/v1/datasets?tag_ids={tag_id}", headers={"Authorization": "Bearer legacy"})
    assert response.status_code == 200
    assert response.get_json()["data"] == []
    assert response.get_json()["total"] == 0
    workspace = client.get(f"/v1/datasets?tag_ids={tag_id}", headers={"Authorization": "Bearer workspace"})
    assert {row["id"] for row in workspace.get_json()["data"]} == {"unbound"}


def test_foreign_binding_cannot_escape_workspace(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(DatasetApiTokenBinding(api_token_id="legacy", dataset_id="foreign"))
    response = client.get("/v1/datasets", headers={"Authorization": "Bearer legacy"})
    assert response.status_code == 200
    assert {row["id"] for row in response.get_json()["data"]} == {"bound"}
    assert response.get_json()["total"] == 1
