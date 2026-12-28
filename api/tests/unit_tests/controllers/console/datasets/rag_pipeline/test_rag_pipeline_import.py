"""Exercise DSL authorization and post-commit creator access through the real console routes."""

import json
from collections.abc import Callable

import pytest
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from core.rbac import RBACPermission
from models.dataset import Dataset, Pipeline
from models.enums import DatasetRuntimeMode, PermissionEnum
from models.workflow import Workflow
from services.enterprise.rbac_service import RBACService
from services.rag_pipeline.dsl import adapters as dsl
from services.rbac.contracts import RBACResourceType

from .conftest import ACTOR, BASE, DATASET, PIPELINE, TENANT, dsl_payload

IMPORTS = "/console/api/rag/pipelines/imports"


@pytest.mark.parametrize("path", ["/imports/{pipeline_id}/check-dependencies", "/{pipeline_id}/exports"])
@pytest.mark.parametrize(
    "pipeline_id",
    ["not-a-uuid", PIPELINE.replace("-", ""), "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"],
    ids=["malformed", "existing-without-hyphens", "missing"],
)
def test_invalid_pipeline_id_returns_json_not_found(client: FlaskClient, path: str, pipeline_id: str) -> None:
    """Both DSL reads report a missing pipeline to an admitted editor for invalid or unknown identifiers."""
    client.application.config["RESTX_ERROR_404_HELP"] = False
    response = client.get("/console/api/rag/pipelines" + path.format(pipeline_id=pipeline_id))
    assert response.status_code == 404
    assert response.mimetype == "application/json"
    assert response.get_json() == {"code": "pipeline_not_found", "message": "Pipeline not found.", "status": 404}


def test_private_dsl_is_checked_again_on_confirmation(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], pending_cache: dict[str, str]
) -> None:
    response = client.post(IMPORTS, json={**dsl_payload("1.0.0"), "pipeline_id": PIPELINE})
    assert response.status_code == 202, response.get_json()
    target = IMPORTS + "/" + response.get_json()["id"] + "/confirm"
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "another-member"
    assert client.get(BASE + "/exports?include_secret=true").status_code == 403
    assert client.get(IMPORTS + "/" + PIPELINE + "/check-dependencies").status_code == 403
    assert client.post(IMPORTS, json={**dsl_payload(), "pipeline_id": PIPELINE}).status_code == 403
    assert client.post(target).status_code == 403
    assert pending_cache
    with sqlite_session_factory.begin() as session:
        assert session.get_one(Pipeline, PIPELINE).name == "Pipeline"
        session.get_one(Dataset, DATASET).maintainer = ACTOR
    assert client.post(target).status_code == 200
    assert not pending_cache
    assert client.post(target).status_code == 400
    assert client.get(BASE + "/exports").status_code == 200


def test_overwrite_and_confirmation_require_both_dataset_grants(
    client: FlaskClient,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
) -> None:
    config_overrides(RBAC_ENABLED=True)
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, DATASET)
        dataset.maintainer = "other-member"
        dataset.permission = PermissionEnum.ALL_TEAM
    grants = {RBACPermission.DATASET_EDIT}

    def check(tenant: str, actor: str, *, scene: RBACPermission, resource_id: str | None, **_: object) -> bool:
        assert (tenant, actor) == (TENANT, ACTOR)
        assert resource_id == (None if scene == RBACPermission.DATASET_CREATE_AND_MANAGEMENT else DATASET)
        return scene in grants

    monkeypatch.setattr(RBACService.CheckAccess, "check", check)
    payload = {**dsl_payload("1.0.0"), "pipeline_id": PIPELINE}
    assert client.post(IMPORTS, json=payload).status_code == 403
    grants.add(RBACPermission.DATASET_IMPORT_EXPORT_DSL)
    assert client.post(IMPORTS, json=dsl_payload()).status_code == 403
    pending = client.post(IMPORTS, json=payload)
    assert pending.status_code == 202, pending.get_json()
    target = IMPORTS + "/" + pending.get_json()["id"] + "/confirm"
    grants.remove(RBACPermission.DATASET_EDIT)
    assert client.post(target).status_code == 403
    assert pending_cache
    grants.add(RBACPermission.DATASET_EDIT)
    assert client.post(target).status_code == 200


@pytest.mark.parametrize("confirm", [False, True])
def test_creator_binding_after_persisting_a_new_dataset(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
    confirm: bool,
) -> None:
    assert not pending_cache
    synced: list[tuple[str, str, RBACResourceType, str]] = []

    def sync(tenant: str, actor: str, kind: RBACResourceType, resource: str) -> None:
        with sqlite_session_factory() as session:
            assert session.get_one(Dataset, resource).tenant_id == tenant
        synced.append((tenant, actor, kind, resource))

    monkeypatch.setattr(dsl, "try_sync_creator_access_policy_member_bindings", sync)
    response = client.post(IMPORTS, json=dsl_payload("1.0.0" if confirm else "0.1.0"))
    if confirm:
        assert response.status_code == 202
        assert not synced
        response = client.post(IMPORTS + "/" + response.get_json()["id"] + "/confirm")
    assert response.status_code == 200, response.get_json()
    assert synced == [(TENANT, ACTOR, RBACResourceType.DATASET, response.get_json()["dataset_id"])]
    assert "dataset_created" not in response.get_json()
    assert client.post(IMPORTS, json={**dsl_payload(), "pipeline_id": PIPELINE}).status_code == 200
    assert client.post(IMPORTS, json={"mode": "yaml-content"}).status_code == 400
    assert len(synced) == 1


def test_creator_binding_skips_failed_commit(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_session: Session) -> None:
        raise RuntimeError("commit failed")

    called: list[tuple[object, ...]] = []
    monkeypatch.setattr(dsl, "try_sync_creator_access_policy_member_bindings", lambda *args: called.append(args))
    monkeypatch.setattr(Session, "commit", fail)
    assert client.post(IMPORTS, json=dsl_payload()).status_code == 500
    assert called == []


def test_pending_confirmation_survives_failed_commit(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
) -> None:
    pending = client.post(IMPORTS, json={**dsl_payload("1.0.0"), "pipeline_id": PIPELINE})
    assert pending.status_code == 202
    target = IMPORTS + "/" + pending.get_json()["id"] + "/confirm"

    def fail(_session: Session) -> None:
        raise RuntimeError("Failed before commit")

    with monkeypatch.context() as failure:
        failure.setattr(Session, "commit", fail)
        assert client.post(target).status_code == 500
    assert pending_cache
    assert client.post(target).status_code == 200
    assert client.post(target).status_code == 400


def test_confirmation_with_a_lost_commit_acknowledgement_cannot_be_replayed(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    pending = client.post(IMPORTS, json=dsl_payload("1.0.0"))
    assert pending.status_code == 202
    target = IMPORTS + "/" + pending.get_json()["id"] + "/confirm"
    commit = Session.commit

    def commit_then_disconnect(session: Session) -> None:
        commit(session)
        raise DBAPIError(None, None, ConnectionError("lost acknowledgement"), connection_invalidated=True)

    with monkeypatch.context() as failure:
        failure.setattr(Session, "commit", commit_then_disconnect)
        assert client.post(target).status_code == 500
    assert pending_cache
    retry = client.post(target)
    assert retry.status_code == 400
    assert retry.get_json()["error"] == "Import confirmation in progress"
    with sqlite_session_factory() as session:
        assert len(session.scalars(select(Dataset).where(Dataset.name.like("Imported%"))).all()) == 1


def test_confirmation_blocks_a_second_request_until_the_first_commits(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    pending_cache: dict[str, str],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    pending = client.post(IMPORTS, json=dsl_payload("1.0.0")).get_json()
    target = IMPORTS + "/" + pending["id"] + "/confirm"
    commit = Session.commit

    def commit_while_confirming(session: Session) -> None:
        assert pending_cache
        competing = client.post(target)
        assert competing.status_code == 400
        assert competing.get_json()["error"] == "Import confirmation in progress"
        commit(session)

    monkeypatch.setattr(Session, "commit", commit_while_confirming)
    result = client.post(target)
    assert result.status_code == 200, result.get_json()
    assert not pending_cache
    with sqlite_session_factory() as session:
        assert (
            session.scalars(select(Dataset).where(Dataset.name == "Imported 1")).one().id
            == result.get_json()["dataset_id"]
        )


@pytest.mark.usefixtures("pending_cache")
def test_confirmed_overwrite_replaces_unpublished_dataset_index_settings(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, DATASET)
        dataset.indexing_technique = "economy"
        dataset.retrieval_model = {"search_method": "keyword_search", "top_k": 2}
        dataset.chunk_structure = "text_model"

    payload = dsl_payload("1.0.0")
    spec = json.loads(payload["yaml_content"])
    spec["workflow"]["graph"]["nodes"][0]["data"].update(
        indexing_technique="high_quality",
        embedding_model_provider="langgenius/openai/openai",
        embedding_model="text-embedding-3",
        retrieval_model={"search_method": "semantic_search", "top_k": 6},
        chunk_structure="hierarchical_model",
    )
    pending = client.post(IMPORTS, json={**payload, "pipeline_id": PIPELINE, "yaml_content": json.dumps(spec)})
    assert pending.status_code == 202, pending.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, DATASET)
        assert dataset.indexing_technique == "economy"
        assert dataset.embedding_model is None

    response = client.post(IMPORTS + "/" + pending.get_json()["id"] + "/confirm")
    assert response.status_code == 200, response.get_json()
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, DATASET)
        assert dataset.indexing_technique == "high_quality"
        assert dataset.embedding_model == "text-embedding-3"
        assert dataset.embedding_model_provider == "langgenius/openai/openai"
        assert dataset.collection_binding_id is not None
        assert dataset.retrieval_model["search_method"] == "semantic_search"
        assert dataset.retrieval_model["top_k"] == 6
        assert dataset.chunk_structure == "hierarchical_model"
        assert dataset.runtime_mode == DatasetRuntimeMode.RAG_PIPELINE


def test_confirmed_import_caches_declared_plugin_dependencies(
    client: FlaskClient, pending_cache: dict[str, str]
) -> None:
    payload = dsl_payload("1.0.0")
    data = json.loads(payload["yaml_content"])
    dependency = {"type": "marketplace", "value": {"marketplace_plugin_unique_identifier": "org/tool:1"}}
    data["dependencies"] = [dependency]
    payload["yaml_content"] = json.dumps(data)
    pending = client.post(IMPORTS, json={**payload, "pipeline_id": PIPELINE})
    assert pending.status_code == 202
    key = f"app_check_dependencies:{PIPELINE}"
    assert key not in pending_cache
    assert client.post(IMPORTS + "/" + pending.get_json()["id"] + "/confirm").status_code == 200
    cached = json.loads(pending_cache[key])
    assert cached["pipeline_id"] == PIPELINE
    (cached_dependency,) = cached["dependencies"]
    assert cached_dependency["type"] == "marketplace"
    assert cached_dependency["value"]["marketplace_plugin_unique_identifier"] == "org/tool:1"


@pytest.mark.parametrize("missing_draft", [False, True])
@pytest.mark.parametrize("confirm", [False, True])
@pytest.mark.usefixtures("pending_cache")
def test_import_into_published_pipeline_changes_only_draft_until_publication(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    missing_draft: bool,
    confirm: bool,
) -> None:
    payload = dsl_payload("1.0.0" if confirm else "0.1.0")
    spec = json.loads(payload["yaml_content"])
    config = spec["workflow"]["graph"]["nodes"][0]["data"]
    config["keyword_number"] = 19
    assert client.post(BASE + "/workflows/draft", json={"graph": spec["workflow"]["graph"]}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    active_id = client.get(BASE + "/workflows/publish").get_json()["id"]
    if missing_draft:
        with sqlite_session_factory.begin() as session:
            previous = session.scalars(
                select(Workflow).filter_by(tenant_id=TENANT, app_id=PIPELINE, version="draft")
            ).one()
            session.delete(previous)

    config["keyword_number"] = 5
    response = client.post(IMPORTS, json={**payload, "pipeline_id": PIPELINE, "yaml_content": json.dumps(spec)})
    if confirm:
        assert response.status_code == 202, response.get_json()
        response = client.post(IMPORTS + "/" + response.get_json()["id"] + "/confirm")
    assert response.status_code == 200, response.get_json()
    with sqlite_session_factory() as session:
        assert session.get_one(Pipeline, PIPELINE).workflow_id == active_id
        assert session.get_one(Dataset, DATASET).keyword_number == 19
    assert client.get(BASE + "/workflows/draft").get_json()["graph"]["nodes"][0]["data"]["keyword_number"] == 5
    assert client.post(BASE + "/workflows/publish").status_code == 200
    with sqlite_session_factory() as session:
        assert session.get_one(Dataset, DATASET).keyword_number == 5
