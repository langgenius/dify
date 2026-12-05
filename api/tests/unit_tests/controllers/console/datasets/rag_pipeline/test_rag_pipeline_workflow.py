"""Unit coverage for RAG workflow controllers using real models and disposable SQLite state."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from inspect import unwrap as unwrap_all
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from flask import Flask
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden, NotFound

from controllers.console.datasets.rag_pipeline import rag_pipeline_workflow as module
from controllers.console.datasets.rag_pipeline.rag_pipeline_workflow import (
    NodeIdQuery,
    PublishedWorkflowRunPayload,
    RagPipelineDraftWorkflowRunPayload,
    RagPipelineRecommendedPluginQuery,
    WorkflowListQuery,
    WorkflowUpdatePayload,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.datasource.datasource_manager import DatasourceManager
from extensions.ext_application_services import ApplicationServices
from machinery.context import RequestContext
from models.account import Account, TenantAccountRole
from models.dataset import Dataset, Pipeline
from models.engine import db
from models.enums import PermissionEnum
from models.oauth import DatasourceProvider
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowType
from services.errors.llm import InvokeRateLimitError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetAccessDeniedError
from services.rag_pipeline.rag_pipeline import RagPipelineService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account, make_dataset, make_tenant

DEFAULT_WORKFLOW_TENANT_ID = "00000000-0000-0000-0000-000000000001"
DEFAULT_WORKFLOW_APP_ID = "00000000-0000-0000-0000-000000000002"
DEFAULT_WORKFLOW_CREATED_BY = "00000000-0000-0000-0000-000000000003"
DEFAULT_WORKFLOW_ID = "00000000-0000-0000-0000-000000000004"
DEFAULT_DATASET_ID = "44444444-4444-4444-4444-444444444444"


def _make_workflow(**overrides: object) -> Workflow:
    workflow = Workflow(
        id=DEFAULT_WORKFLOW_ID,
        tenant_id=DEFAULT_WORKFLOW_TENANT_ID,
        app_id=DEFAULT_WORKFLOW_APP_ID,
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        marked_name="Release 1",
        marked_comment="Initial release",
        graph=json.dumps({"nodes": [], "edges": []}),
        _features=json.dumps({"file_upload": {"enabled": False}}),
        created_by=DEFAULT_WORKFLOW_CREATED_BY,
        updated_by=None,
    )
    workflow.created_at = datetime(2024, 1, 1, 12, 0, 0)
    workflow.updated_at = datetime(2024, 1, 1, 12, 1, 0)
    for key, value in overrides.items():
        setattr(workflow, key, value)
    return workflow


def _account() -> Account:
    return make_account(
        account_id=DEFAULT_WORKFLOW_CREATED_BY,
        name="Alice",
        email="alice@example.com",
        role=TenantAccountRole.EDITOR,
        tenant=make_tenant(tenant_id=DEFAULT_WORKFLOW_TENANT_ID, name="Tenant"),
    )


def _pipeline() -> Pipeline:
    pipeline = Pipeline(tenant_id=DEFAULT_WORKFLOW_TENANT_ID, name="Pipeline", description="desc")
    pipeline.id = DEFAULT_WORKFLOW_APP_ID
    return pipeline


def _dataset(*, tenant_id: str = DEFAULT_WORKFLOW_TENANT_ID, maintainer: str = DEFAULT_WORKFLOW_CREATED_BY) -> Dataset:
    return make_dataset(
        dataset_id=DEFAULT_DATASET_ID,
        tenant_id=tenant_id,
        created_by=maintainer,
        maintainer=maintainer,
        permission=PermissionEnum.ONLY_ME,
        provider="vendor",
    )


@dataclass
class _DatasetAccessRecorder:
    error: DatasetAccessDeniedError | None = None
    calls: list[tuple[RequestContext, str]] = field(default_factory=list)

    def require_accessible(self, context: RequestContext, dataset_id: str) -> None:
        self.calls.append((context, dataset_id))
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class _KnowledgeServices:
    datasets: _DatasetAccessRecorder


@dataclass(frozen=True)
class _ApplicationServices:
    knowledge: _KnowledgeServices


def _services_with_datasets(datasets: _DatasetAccessRecorder) -> _ApplicationServices:
    return _ApplicationServices(knowledge=_KnowledgeServices(datasets=datasets))


def _persist_workflow(workflow: Workflow) -> None:
    db.session.add(workflow)
    db.session.commit()
    db.session.expunge(workflow)


@pytest.fixture
def database_app() -> Iterator[Flask]:
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)

    with app.app_context():
        db.metadata.tables[Account.__tablename__].create(db.engine)
        db.metadata.tables[WorkflowToolProvider.__tablename__].create(db.engine)
        db.metadata.tables[Workflow.__tablename__].create(db.engine)
        db.session.add(_account())
        db.session.commit()

        try:
            yield app
        finally:
            db.session.remove()


@pytest.mark.usefixtures("database_app")
def test_draft_rag_pipeline_workflow_get_serializes_response_model() -> None:
    workflow = _make_workflow()
    expected_hash = workflow.unique_hash
    _persist_workflow(workflow)

    api = module.DraftRagPipelineApi()
    handler = unwrap_all(api.get)

    response = handler(api, db.session(), _pipeline())

    assert response["id"] == DEFAULT_WORKFLOW_ID
    assert response["graph"] == {"nodes": [], "edges": []}
    assert response["features"] == {"file_upload": {"enabled": False}}
    assert response["hash"] == expected_hash
    assert response["created_by"] == {
        "id": DEFAULT_WORKFLOW_CREATED_BY,
        "name": "Alice",
        "email": "alice@example.com",
    }
    assert response["updated_by"] is None
    assert response["created_at"] == int(datetime(2024, 1, 1, 12, 0, 0).timestamp())
    assert response["updated_at"] == int(datetime(2024, 1, 1, 12, 1, 0).timestamp())


def test_node_run_routes_enforce_member_visibility_on_their_workflow_versions(
    database_app: Flask,
    application_service_graph: ApplicationServices,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "application_services", lambda: application_service_graph)
    monkeypatch.setattr(
        DatasourceManager, "get_datasource_runtime", lambda **_: pytest.fail("Hidden credential reached the plugin")
    )
    pipeline = _pipeline()
    pipeline.workflow_id = DEFAULT_WORKFLOW_ID
    with sqlite_session_factory.begin() as session:
        credential = DatasourceProvider(
            tenant_id=pipeline.tenant_id,
            plugin_id="org/plugin",
            provider="source",
            name="personal",
            auth_type="oauth2",
            visibility=PermissionEnum.ONLY_ME,
            user_id="other",
            encrypted_credentials={"key": "test"},
        )
        session.add(credential)
        session.flush()
        payload = module.DatasourceNodeRunPayload(
            inputs={}, datasource_type="website_crawl", credential_id=credential.id
        )

    for version, workflow_id in (("draft", str(uuid4())), ("v1", DEFAULT_WORKFLOW_ID)):
        graph = {"nodes": [{"id": version, "data": {"plugin_id": "org/plugin", "provider_name": "source"}}]}
        _persist_workflow(_make_workflow(id=workflow_id, version=version, graph=json.dumps(graph)))

    with database_app.test_request_context(method="POST"):
        for resource, node_id in (
            (module.RagPipelineDraftDatasourceNodeRunApi(), "draft"),
            (module.RagPipelinePublishedDatasourceNodeRunApi(), "v1"),
        ):
            response = unwrap_all(resource.post)(resource, payload, _account(), pipeline, node_id)
            event = json.loads(response.get_data(as_text=True).removeprefix("data: "))
            assert event == {"event": "datasource_error", "error": "Credential not found"}


def test_published_rag_pipeline_workflows_serialize_items_before_session_closes(
    database_app: Flask,
) -> None:
    api = module.PublishedAllRagPipelineApi()
    handler = unwrap_all(api.get)
    workflow = _make_workflow(version="1")
    _persist_workflow(workflow)
    pipeline = _pipeline()
    pipeline.workflow_id = DEFAULT_WORKFLOW_ID

    with database_app.test_request_context(
        "/rag/pipelines/pipeline-1/workflows",
        method="GET",
        query_string={"page": 1, "limit": 10, "user_id": "", "named_only": "false"},
    ):
        response = handler(
            api, WorkflowListQuery(page=1, limit=10, user_id="", named_only=False), _account(), pipeline=pipeline
        )

    assert response["items"][0]["id"] == DEFAULT_WORKFLOW_ID
    assert response["page"] == 1
    assert response["limit"] == 10
    assert response["has_more"] is False


def test_rag_pipeline_workflow_patch_serializes_response_model(
    database_app: Flask,
) -> None:
    workflow = _make_workflow(marked_name="Updated release")
    expected_hash = workflow.unique_hash
    _persist_workflow(workflow)
    payload: dict[str, object] = {"marked_name": "Updated release"}

    api = module.RagPipelineByIdApi()
    handler = unwrap_all(api.patch)

    with database_app.test_request_context(
        f"/rag/pipelines/{DEFAULT_WORKFLOW_APP_ID}/workflows/{DEFAULT_WORKFLOW_ID}", method="PATCH", json=payload
    ):
        response = handler(
            api,
            WorkflowUpdatePayload.model_validate(payload),
            _account(),
            pipeline=_pipeline(),
            workflow_id=DEFAULT_WORKFLOW_ID,
        )

    assert response["id"] == DEFAULT_WORKFLOW_ID
    assert response["marked_name"] == "Updated release"
    assert response["hash"] == expected_hash


@pytest.mark.usefixtures("database_app")
def test_default_rag_pipeline_block_configs_serializes_root_response() -> None:
    block_configs = [{"type": "start", "config": {"title": "Start"}}]

    api = module.DefaultRagPipelineBlockConfigsApi()
    handler = unwrap_all(api.get)

    with patch.object(RagPipelineService, "get_default_block_configs", return_value=block_configs):
        response = handler(api, _pipeline())

    assert response == block_configs


def test_draft_rag_pipeline_second_step_parameters_serializes_variables(database_app: Flask) -> None:
    variables = [
        {
            "belong_to_node_id": "shared",
            "type": "number",
            "label": "Chunk size",
            "variable": "chunk_size",
            "default_value": 1024,
            "required": True,
        }
    ]
    api = module.DraftRagPipelineSecondStepApi()
    handler = unwrap_all(api.get)

    with (
        database_app.test_request_context("/?node_id=node-1"),
        patch.object(RagPipelineService, "get_second_step_parameters", return_value=variables),
    ):
        response = handler(api, NodeIdQuery(node_id="node-1"), _pipeline())

    assert response["variables"] == variables


def test_rag_pipeline_recommended_plugins_serializes_known_envelope(database_app: Flask) -> None:
    recommended_plugins = {
        "installed_recommended_plugins": [
            {
                "id": "langgenius/dify_extractor/dify_extractor",
                "author": "langgenius",
                "name": "langgenius/dify_extractor/dify_extractor",
                "description": {
                    "en_US": "Extract text",
                    "zh_Hans": "Extract text",
                    "pt_BR": "Extract text",
                    "ja_JP": "Extract text",
                },
                "icon": "/icon.svg",
                "label": {
                    "en_US": "Dify Extractor",
                    "zh_Hans": "Dify Extractor",
                    "pt_BR": "Dify Extractor",
                    "ja_JP": "Dify Extractor",
                },
                "type": "builtin",
            }
        ],
        "uninstalled_recommended_plugins": [{"plugin_id": "langgenius/notion_datasource"}],
    }
    api = module.RagPipelineRecommendedPluginApi()
    handler = unwrap_all(api.get)

    with (
        database_app.test_request_context("/?type=tool"),
        patch.object(RagPipelineService, "get_recommended_plugins", return_value=recommended_plugins),
    ):
        response = handler(api, RagPipelineRecommendedPluginQuery(type="tool"), DEFAULT_WORKFLOW_TENANT_ID, _account())

    assert response == recommended_plugins


def test_rag_pipeline_transform_rejects_read_only_member(sqlite_engine: Engine) -> None:
    account = _account()
    account.role = TenantAccountRole.NORMAL
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)

    with Session(sqlite_engine) as session:
        session.add(_dataset())

        with (
            config_overrides_context(RBAC_ENABLED=False),
            pytest.raises(Forbidden),
        ):
            handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, account, UUID(DEFAULT_DATASET_ID))


def test_rag_pipeline_transform_rejects_dataset_from_another_tenant_before_service_call(
    sqlite_engine: Engine,
) -> None:
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)

    with Session(sqlite_engine) as session:
        session.add(_dataset(tenant_id="00000000-0000-0000-0000-000000000099"))

        with (
            patch.object(module.RagPipelineTransformService, "transform_dataset") as transform_dataset,
            pytest.raises(NotFound),
        ):
            handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, _account(), UUID(DEFAULT_DATASET_ID))

    transform_dataset.assert_not_called()


def test_rag_pipeline_transform_enforces_legacy_dataset_permission_before_service_call(
    sqlite_engine: Engine,
) -> None:
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)
    datasets = _DatasetAccessRecorder(error=DatasetAccessDeniedError())

    with Session(sqlite_engine) as session:
        session.add(_dataset(maintainer="00000000-0000-0000-0000-000000000099"))

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineTransformService, "transform_dataset") as transform_dataset,
            pytest.raises(Forbidden),
        ):
            handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, _account(), UUID(DEFAULT_DATASET_ID))

    transform_dataset.assert_not_called()


def test_rag_pipeline_transform_passes_authorized_dataset_and_account_to_service(
    sqlite_engine: Engine,
) -> None:
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)
    account = _account()
    expected = {"pipeline_id": "pipeline-1", "dataset_id": DEFAULT_DATASET_ID, "status": "success"}
    datasets = _DatasetAccessRecorder()

    with Session(sqlite_engine) as session:
        dataset = _dataset()
        session.add(dataset)

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(module.RagPipelineTransformService, "transform_dataset", return_value=expected) as transform,
        ):
            response = handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, account, UUID(DEFAULT_DATASET_ID))

        transform.assert_called_once_with(dataset, account.id, session)

    assert response == expected


def test_rag_pipeline_transform_maps_missing_pipeline_to_not_found(sqlite_engine: Engine) -> None:
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)
    datasets = _DatasetAccessRecorder()

    with Session(sqlite_engine) as session:
        session.add(_dataset())

        with (
            config_overrides_context(RBAC_ENABLED=False),
            patch.object(
                module,
                "application_services",
                return_value=_services_with_datasets(datasets),
            ),
            patch.object(
                module.RagPipelineTransformService,
                "transform_dataset",
                side_effect=RagPipelineResourceNotFoundError("Pipeline not found"),
            ),
            pytest.raises(NotFound, match="Pipeline not found"),
        ):
            handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, _account(), UUID(DEFAULT_DATASET_ID))


def test_rag_pipeline_transform_skips_legacy_acl_when_rbac_is_enabled(sqlite_engine: Engine) -> None:
    api = module.RagPipelineTransformApi()
    handler = unwrap_all(api.post)
    account = _account()
    account.role = TenantAccountRole.NORMAL
    expected = {"pipeline_id": "pipeline-1", "dataset_id": DEFAULT_DATASET_ID, "status": "success"}

    with Session(sqlite_engine) as session:
        session.add(_dataset(maintainer="00000000-0000-0000-0000-000000000099"))

        with (
            config_overrides_context(RBAC_ENABLED=True),
            patch.object(module.RagPipelineTransformService, "transform_dataset", return_value=expected) as transform,
        ):
            response = handler(api, session, DEFAULT_WORKFLOW_TENANT_ID, account, UUID(DEFAULT_DATASET_ID))

    assert response == expected
    transform.assert_called_once()


@pytest.mark.parametrize(
    ("api_type", "payload"),
    [
        (
            module.DraftRagPipelineRunApi,
            {"inputs": {}, "datasource_type": "x", "datasource_info_list": [], "start_node_id": "node-1"},
        ),
        (
            module.PublishedRagPipelineRunApi,
            {
                "inputs": {},
                "datasource_type": "x",
                "datasource_info_list": [],
                "start_node_id": "node-1",
                "response_mode": "blocking",
            },
        ),
    ],
)
def test_rag_pipeline_run_uses_sqlite_session(
    app: Flask,
    sqlite_engine: Engine,
    pipeline_application: PipelineGenerator,
    api_type: type,
    payload: dict[str, object],
) -> None:
    api = api_type()
    handler = unwrap_all(api.post)
    pipeline = _pipeline()

    with (
        Session(sqlite_engine) as session,
        app.test_request_context("/", json=payload),
        patch.object(module, "load_rag_pipeline", return_value=pipeline) as load_pipeline,
        patch.object(module.PipelineGenerateService, "generate", return_value={"event": "done"}) as generate,
        patch.object(module.helper, "compact_generate_response", return_value={"ok": True}),
    ):
        req_data = (
            RagPipelineDraftWorkflowRunPayload.model_validate(payload)
            if api_type is module.DraftRagPipelineRunApi
            else PublishedWorkflowRunPayload.model_validate(payload)
        )
        response = handler(api, req_data, session, _account(), pipeline.id)

    assert response == {"ok": True}
    load_pipeline.assert_called_once_with(session, pipeline.id)
    assert generate.call_args.kwargs["session"] is session
    assert generate.call_args.kwargs["generator"] is pipeline_application
    assert session.get_bind() is sqlite_engine


@pytest.mark.parametrize("api_type", [module.DraftRagPipelineRunApi, module.PublishedRagPipelineRunApi])
def test_rag_pipeline_run_translates_rate_limit(
    app: Flask,
    sqlite_engine: Engine,
    pipeline_application: PipelineGenerator,
    api_type: type,
) -> None:
    payload: dict[str, object] = {
        "inputs": {},
        "datasource_type": "x",
        "datasource_info_list": [],
        "start_node_id": "node-1",
    }
    api = api_type()
    handler = unwrap_all(api.post)
    pipeline = _pipeline()
    req_data = (
        RagPipelineDraftWorkflowRunPayload.model_validate(payload)
        if api_type is module.DraftRagPipelineRunApi
        else PublishedWorkflowRunPayload.model_validate(payload)
    )

    with (
        Session(sqlite_engine) as session,
        app.test_request_context("/", json=payload),
        patch.object(module, "load_rag_pipeline", return_value=pipeline),
        patch.object(module.PipelineGenerateService, "generate", side_effect=InvokeRateLimitError("limit")) as generate,
        pytest.raises(InvokeRateLimitHttpError),
    ):
        handler(api, req_data, session, _account(), pipeline.id)

    assert generate.call_args.kwargs["session"] is session
    assert generate.call_args.kwargs["generator"] is pipeline_application
