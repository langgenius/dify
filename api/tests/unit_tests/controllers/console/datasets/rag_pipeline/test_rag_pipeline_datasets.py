"""Verify both RAG knowledge-base creation routes through workspace admission."""

from collections.abc import Callable

import pytest
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.rbac import RBACPermission
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import TenantAccountJoin
from models.dataset import Dataset
from models.enums import PermissionEnum
from services.enterprise.rbac_service import RBACService
from services.entities.feature_entities import KnowledgeRateLimitModel
from services.feature_service import FeatureService
from services.knowledge.datasets.adapters import SQLAlchemyDatasetOperations
from tasks.clean_dataset_task import clean_dataset_task

from .conftest import ACTOR, BASE, DATASET, TENANT, dsl_payload


@pytest.fixture(autouse=True)
def billing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FeatureService, "get_knowledge_rate_limit", lambda _tenant: KnowledgeRateLimitModel())


@pytest.mark.parametrize("route", ["dataset", "empty-dataset"])
def test_pipeline_creation_checks_workspace_grant_and_legacy_role(
    client: FlaskClient,
    route: str,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "/console/api/rag/pipeline/" + route
    with sqlite_session_factory.begin() as session:
        member = session.scalars(select(TenantAccountJoin).filter_by(tenant_id=TENANT, account_id=ACTOR)).one()
        member.role = TenantAccountRole.NORMAL
    assert client.post(url, json={}).status_code == 403
    config_overrides(RBAC_ENABLED=True)

    def deny(tenant: str, actor: str, *, scene: RBACPermission, resource_id: str | None, **_: object) -> bool:
        assert (tenant, actor, scene, resource_id) == (
            TENANT,
            ACTOR,
            RBACPermission.DATASET_CREATE_AND_MANAGEMENT,
            None,
        )
        return False

    monkeypatch.setattr(RBACService.CheckAccess, "check", deny)
    assert client.post(url, json={}).status_code == 403


@pytest.mark.usefixtures("pending_cache")
def test_template_import_preserves_name_and_icon(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    endpoint = "/console/api/rag/pipeline/dataset"
    response = client.post(endpoint, json={"yaml_content": dsl_payload()["yaml_content"], "icon_info": {"icon": "📚"}})
    assert response.status_code == 201, response.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, response.get_json()["dataset_id"])
        assert dataset.name == "Imported 1"
        assert dataset.icon_info
        assert dataset.icon_info["icon"] == "📚"
    assert client.post(endpoint, json={"yaml_content": "[]"}).status_code == 400


def test_dataset_operator_can_confirm_own_template(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], pending_cache: dict[str, str]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.scalars(
            select(TenantAccountJoin).filter_by(tenant_id=TENANT, account_id=ACTOR)
        ).one().role = TenantAccountRole.DATASET_OPERATOR
    payload = dsl_payload("1.0.0")
    assert client.post("/console/api/rag/pipelines/imports", json=payload).status_code == 403
    pending = client.post("/console/api/rag/pipeline/dataset", json={"yaml_content": payload["yaml_content"]})
    assert pending.status_code == 201, pending.get_json()
    assert pending_cache
    url = "/console/api/rag/pipelines/imports/" + pending.get_json()["id"] + "/confirm"
    confirmed = client.post(url)
    assert confirmed.status_code == 200, confirmed.get_json()
    assert not pending_cache
    check = client.get(
        "/console/api/rag/pipelines/imports/" + confirmed.get_json()["pipeline_id"] + "/check-dependencies"
    )
    assert check.status_code == 200, check.get_json()


def test_creator_access_failure_compensates_template_and_keeps_confirmation(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
) -> None:
    payload = dsl_payload("1.0.0")
    pending = client.post("/console/api/rag/pipeline/dataset", json={"yaml_content": payload["yaml_content"]})
    assert pending.status_code == 201
    target = "/console/api/rag/pipelines/imports/" + pending.get_json()["id"] + "/confirm"
    removed: list[str] = []

    def unavailable(_context: RequestContext, _dataset_id: str) -> None:
        raise ConnectionError("Creator access unavailable")

    with monkeypatch.context() as failure:
        failure.setattr(SQLAlchemyDatasetOperations, "initialize_creator_access", staticmethod(unavailable))
        failure.setattr(clean_dataset_task, "delay", lambda dataset_id, *_: removed.append(dataset_id))
        assert client.post(target).status_code == 500
    assert len(removed) == 1
    with sqlite_session_factory() as session:
        assert session.get(Dataset, removed[0]) is None
    assert pending_cache
    response = client.post(target)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["dataset_id"] != removed[0]
    assert not pending_cache


def test_authorized_empty_creation_returns_the_bound_private_dataset(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.scalars(
            select(TenantAccountJoin).filter_by(tenant_id=TENANT, account_id=ACTOR)
        ).one().role = TenantAccountRole.DATASET_OPERATOR
    response = client.post("/console/api/rag/pipeline/empty-dataset")
    assert response.status_code == 201, response.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, response.get_json()["id"])
        assert dataset.permission == "only_me"
        assert dataset.tenant_id == TENANT
        assert dataset.pipeline_id == response.get_json()["pipeline_id"]
        assert dataset.pipeline_id
    draft = f"/console/api/rag/pipelines/{dataset.pipeline_id}/workflows/draft"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    assert client.post(draft, json={"graph": graph}).status_code == 200
    assert client.get(draft).get_json()["graph"] == graph

    with sqlite_session_factory.begin() as session:
        other = session.get_one(Dataset, DATASET)
        other.maintainer = "other-member"
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == 403
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).permission = PermissionEnum.ALL_TEAM
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == 200
