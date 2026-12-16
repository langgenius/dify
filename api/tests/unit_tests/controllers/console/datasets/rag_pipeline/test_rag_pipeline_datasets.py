"""Verify both RAG knowledge-base creation routes through workspace admission."""

import json
from collections.abc import Callable

import pytest
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.plugin.impl.plugin import PluginInstaller
from core.rbac import RBACPermission
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import TenantAccountJoin
from models.dataset import Dataset, Pipeline
from models.enums import DatasetRuntimeMode, DataSourceType, PermissionEnum
from services.enterprise import rbac_service
from services.enterprise.rbac_service import RBACService
from services.entities.feature_entities import KnowledgeRateLimitModel
from services.feature_service import FeatureService
from services.knowledge.datasets.adapters import SQLAlchemyDatasetOperations
from services.knowledge.datasets.model_configuration import KnowledgeModelConfigurationGateway
from services.knowledge.entities.model_configuration import EmbeddingModelConfiguration
from services.rbac.contracts import RBACResourceType, ReplaceMemberBindings
from services.rbac.members import MemberService
from tasks.clean_dataset_task import clean_dataset_task
from tests.helpers.unit.model_factories import make_upload_file

from .conftest import ACTOR, BASE, DATASET, TENANT, dsl_payload


@pytest.fixture(autouse=True)
def billing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FeatureService, "get_knowledge_rate_limit", lambda _tenant: KnowledgeRateLimitModel())


@pytest.mark.parametrize(
    ("stored_settings", "expected_top_k"),
    [
        ({"weights": {}}, 2),
        (
            {
                "top_k": "7",
                "weights": {
                    "weight_type": "semantic_first",
                    "vector_setting": {
                        "embedding_model_name": "model",
                        "embedding_provider_name": "provider",
                        "vector_weight": 0.7,
                    },
                    "keyword_setting": {"keyword_weight": 0.3},
                },
            },
            7,
        ),
    ],
    ids=["empty-weights", "configured-weights"],
)
def test_converted_hybrid_dataset_can_be_renamed_and_republished(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    stored_settings: dict[str, object],
    expected_top_k: int,
) -> None:
    config_overrides(MARKETPLACE_ENABLED=False)
    monkeypatch.setattr(PluginInstaller, "fetch_plugin_installation_by_ids", lambda *_: [])
    monkeypatch.setattr(
        KnowledgeModelConfigurationGateway,
        "resolve_embedding_model",
        lambda _self, *, provider, model, **_: EmbeddingModelConfiguration(provider=provider, model=model),
    )
    stored = {
        "search_method": "hybrid_search",
        "reranking_mode": "weighted_score",
        **stored_settings,
        "score_threshold": "0.45",
        "reranking_enable": "false",
        "score_threshold_enabled": "false",
    }
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, DATASET)
        dataset.pipeline_id = None
        dataset.runtime_mode = DatasetRuntimeMode.GENERAL
        dataset.data_source_type = DataSourceType.UPLOAD_FILE
        dataset.indexing_technique = "high_quality"
        dataset.chunk_structure = "text_model"
        dataset.embedding_model_provider = "provider"
        dataset.embedding_model = "model"
        dataset.retrieval_model = stored

    converted = client.post(f"/console/api/rag/pipelines/transform/datasets/{DATASET}")
    assert converted.status_code == 200, converted.get_json()
    workflows = f"/console/api/rag/pipelines/{converted.get_json()['pipeline_id']}/workflows"

    def check_graphs(*, threshold_enabled: bool) -> None:
        for version in ("draft", "publish"):
            graph = client.get(f"{workflows}/{version}").get_json()["graph"]
            settings = next(
                n["data"]["retrieval_model"] for n in graph["nodes"] if n["data"]["type"] == "knowledge-index"
            )
            assert settings["reranking_enable"] is False
            assert settings["score_threshold_enabled"] is threshold_enabled
            assert settings["search_method"] == "hybrid_search"
            assert settings["top_k"] == expected_top_k
            assert settings["score_threshold"] == 0.45
            assert settings["weights"] == (stored_settings["weights"] or None)

    check_graphs(threshold_enabled=False)
    active_id = client.get(f"{workflows}/publish").get_json()["id"]
    renamed = client.patch(f"/console/api/datasets/{DATASET}", json={"name": "Renamed"})
    assert renamed.status_code == 200, renamed.get_json()
    assert renamed.get_json()["name"] == "Renamed"
    assert renamed.get_json()["external_retrieval_model"]["top_k"] == expected_top_k
    assert client.get(f"{workflows}/publish").get_json()["id"] == active_id
    check_graphs(threshold_enabled=False)
    with sqlite_session_factory() as session:
        assert session.get_one(Dataset, DATASET).retrieval_model == stored
    published = client.post(f"{workflows}/publish")
    assert published.status_code == 200, published.get_json()
    check_graphs(threshold_enabled=False)
    with sqlite_session_factory() as session:
        assert session.get_one(Dataset, DATASET).retrieval_model["weights"] == (stored_settings["weights"] or None)
    updated = client.patch(
        f"/console/api/datasets/{DATASET}", json={"retrieval_model": {**stored, "score_threshold_enabled": "true"}}
    )
    assert updated.status_code == 200, updated.get_json()
    check_graphs(threshold_enabled=True)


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


def test_template_image_must_belong_to_the_workspace(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    local_cover = "00000000-0000-0000-0000-000000000101"
    foreign_cover = "00000000-0000-0000-0000-000000000102"
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_upload_file(file_id=local_cover, tenant_id=TENANT),
                make_upload_file(file_id=foreign_cover, tenant_id="other"),
            ]
        )
    endpoint = "/console/api/rag/pipeline/dataset"
    payload = {
        "yaml_content": dsl_payload()["yaml_content"],
        "icon_info": {"icon_type": "image", "icon": foreign_cover},
    }
    failed = client.post(endpoint, json=payload)
    assert failed.status_code == 400
    assert failed.get_json()["status"] == "failed"
    with sqlite_session_factory() as session:
        assert session.scalar(select(Pipeline.id).filter_by(name="Imported")) is None
    created = client.post(
        endpoint,
        json={
            **payload,
            "icon_info": {
                "icon_type": "image",
                "icon": local_cover,
                "icon_url": "data:image/png;base64,iVBORw0KGgo=",
            },
        },
    )
    assert created.status_code == 201, created.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, created.get_json()["dataset_id"])
        assert dataset.icon_info
        assert dataset.icon_info["icon"] == local_cover


def test_dsl_with_unavailable_source_icon_still_imports(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    payload = dsl_payload()
    source = json.loads(payload["yaml_content"])
    source["rag_pipeline"].update(icon_type="image", icon="unavailable-file")
    response = client.post("/console/api/rag/pipelines/imports", json={**payload, "yaml_content": json.dumps(source)})
    assert response.status_code == 200, response.get_json()
    with sqlite_session_factory() as session:
        icon = session.get_one(Dataset, response.get_json()["dataset_id"]).icon_info
        assert icon is not None
        assert icon["icon"] == "📙"


def test_repeated_template_name_with_leading_space_advances_the_suffix(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    source = json.loads(dsl_payload()["yaml_content"])
    source["rag_pipeline"]["name"] = " Demo"
    for suffix in (1, 2, 3):
        if suffix == 3:
            with sqlite_session_factory.begin() as session:
                first = session.scalars(select(Dataset).filter_by(tenant_id=TENANT, name=" Demo 1")).one()
                session.delete(first)
        response = client.post("/console/api/rag/pipeline/dataset", json={"yaml_content": json.dumps(source)})
        assert response.status_code == 201, response.get_json()
        with sqlite_session_factory() as session:
            assert session.get_one(Dataset, response.get_json()["dataset_id"]).name == f" Demo {suffix}"


@pytest.mark.parametrize("catalog_id", ["catalog-file", "00000000-0000-0000-0000-000000000103"])
def test_template_keeps_embedded_cover_without_attaching_catalog_upload(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], catalog_id: str
) -> None:
    cover = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    response = client.post(
        "/console/api/rag/pipeline/dataset",
        json={
            "yaml_content": dsl_payload()["yaml_content"],
            "icon_info": {"icon": catalog_id, "icon_type": "image", "icon_url": cover},
        },
    )
    assert response.status_code == 201, response.get_json()
    with sqlite_session_factory() as session:
        icon = session.get_one(Dataset, response.get_json()["dataset_id"]).icon_info
        assert icon is not None
        assert icon["icon"] == ""
        assert icon["icon_url"] == cover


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
    assert pending.get_json()["status"] == "pending"
    assert pending_cache
    url = "/console/api/rag/pipelines/imports/" + pending.get_json()["id"] + "/confirm"
    confirmed = client.post(url)
    assert confirmed.status_code == 200, confirmed.get_json()
    assert not pending_cache
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, confirmed.get_json()["dataset_id"])
        assert dataset.permission == PermissionEnum.ONLY_ME
        assert dataset.icon_info == {"icon": "📙", "icon_type": "emoji", "icon_background": "#FFF4ED", "icon_url": None}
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queried: list[str] = []

    def permissions(tenant_id: str, actor_id: str, kind: RBACResourceType, ids: list[str]) -> dict[str, list[str]]:
        assert (tenant_id, actor_id, kind) == (TENANT, ACTOR, RBACResourceType.DATASET)
        queried.extend(ids)
        return {ids[0]: [RBACPermission.DATASET_EDIT.value]}

    monkeypatch.setattr(MemberService, "resource_permissions", staticmethod(permissions))
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).name = "Untitled 4"
        session.scalars(
            select(TenantAccountJoin).filter_by(tenant_id=TENANT, account_id=ACTOR)
        ).one().role = TenantAccountRole.DATASET_OPERATOR
    response = client.post("/console/api/rag/pipeline/empty-dataset")
    assert response.status_code == 201, response.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, response.get_json()["id"])
        assert dataset.name == "Untitled 5"
        assert queried == [dataset.id]
        assert response.get_json()["permission_keys"] == [RBACPermission.DATASET_EDIT.value]
        assert dataset.icon_info == {"icon": "📙", "icon_type": "emoji", "icon_background": "#FFF4ED", "icon_url": None}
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


def test_permission_read_failure_preserves_the_created_dataset(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(RBAC_ENABLED=True)
    grants: list[str] = []

    def whitelist(tenant: str, actor: str, dataset_id: str, binding: ReplaceMemberBindings) -> None:
        assert (tenant, actor) == (TENANT, ACTOR)
        assert not binding.automatic_include_workspace_members
        grants.append(dataset_id)

    def bind(tenant: str, actor: str, kind: RBACResourceType, dataset_id: str) -> None:
        assert (tenant, actor, kind) == (TENANT, ACTOR, RBACResourceType.DATASET)
        grants.append(dataset_id)

    def unavailable(_tenant: str, _actor: str, _kind: RBACResourceType, dataset_ids: list[str]) -> dict[str, list[str]]:
        assert grants == dataset_ids * 2
        raise ConnectionError("Permission read unavailable")

    monkeypatch.setattr(RBACService.CheckAccess, "check", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(RBACService.DatasetAccess, "replace_whitelist", staticmethod(whitelist))
    monkeypatch.setattr(rbac_service, "sync_creator_access_policy_member_bindings", bind)
    monkeypatch.setattr(MemberService, "resource_permissions", staticmethod(unavailable))
    response = client.post("/console/api/rag/pipeline/empty-dataset")
    assert response.status_code == 500
    assert len(grants) == 2
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, grants[0])
        assert dataset.permission == PermissionEnum.ONLY_ME
        assert session.get(Pipeline, dataset.pipeline_id) is not None
