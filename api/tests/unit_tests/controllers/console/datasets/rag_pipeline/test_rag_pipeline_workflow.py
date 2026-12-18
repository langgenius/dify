"""Serve console workflows through real admission, composition, and short SQLite transactions."""

import json
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass, field
from typing import Never

import pytest
from celery import Celery
from celery import current_app as current_celery_app
from celery.signals import before_task_publish
from flask.testing import FlaskClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse as ClientResponse

from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.datasource.__base.datasource_runtime import DatasourceRuntime
from core.datasource.datasource_manager import DatasourceManager
from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    DatasourceProviderType,
    GetOnlineDocumentPageContentRequest,
    WebsiteCrawlMessage,
    WebSiteInfo,
)
from core.datasource.online_document.online_document_plugin import OnlineDocumentDatasourcePlugin
from core.helper import encrypter
from enums.account import TenantAccountRole
from machinery.context import RequestContext
from models.account import TenantAccountJoin
from models.agent import Agent, AgentScope, AgentSource, AgentStatus, WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.dataset import Dataset, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DataSourceType, IndexingStatus, PermissionEnum
from models.oauth import DatasourceProvider
from models.workflow import Workflow
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from repositories.knowledge.pipeline_workflow_versions import PipelineWorkflowVersionRepository
from services.errors.llm import InvokeRateLimitError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.documents.contracts import (
    DocumentVectorSpaceLimitExceededError,
    DocumentVectorSpaceUnavailableError,
)
from services.rag_pipeline.adapters.execution import PipelineExecutionGateway
from services.rag_pipeline.rag_pipeline_task_proxy import RagPipelineTaskProxy
from tasks.collect_agent_resources_task import collect_agent_resources
from tests.helpers.unit.core.datasource.factories import datasource_entity
from tests.helpers.unit.model_factories import make_document, make_upload_file

from .conftest import ACTOR, BASE, DATASET, PIPELINE, TENANT


def test_draft_publish_restore_history(client: FlaskClient) -> None:
    draft = BASE + "/workflows/draft"
    publish = BASE + "/workflows/publish"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    assert client.get(publish).get_json() is None
    assert client.get(draft).get_json()["code"] == "draft_workflow_not_exist"
    saved = client.post(draft, data='{"graph":{"nodes":[],"edges":[]}}', content_type="text/plain")
    assert saved.status_code == 200, saved.get_json()
    old_hash = saved.get_json()["hash"]
    fetched = client.get(draft).get_json()
    assert [item["id"] for item in client.get(BASE + "/workflows").get_json()["items"]] == [fetched["id"]]
    assert fetched["hash"] == old_hash
    assert fetched["created_by"]["id"] == ACTOR

    assert client.post(publish).status_code == 200
    active = client.get(publish).get_json()
    assert active["id"] != fetched["id"]
    workflow = BASE + "/workflows/" + active["id"]
    assert client.patch(workflow, json={"marked_name": "v1"}).get_json()["marked_name"] == "v1"
    assert client.patch(workflow, json={"marked_name": None}).status_code == 400
    changed_label = client.patch(workflow, json={"marked_name": None, "marked_comment": "release"}).get_json()
    assert (changed_label["marked_name"], changed_label["marked_comment"]) == ("v1", "release")
    history = client.get(BASE + "/workflows?named_only=true").get_json()
    assert [item["id"] for item in history["items"]] == [active["id"]]
    assert client.delete(BASE + "/workflows/" + active["id"].upper()).status_code == 400
    assert client.delete(workflow).status_code == 400
    changed = client.post(draft, json={"graph": {"nodes": []}, "hash": old_hash})
    assert changed.get_json()["hash"] != old_hash
    assert client.post(draft, json={"graph": graph, "hash": old_hash}).get_json()["code"] == "draft_workflow_not_sync"
    assert client.post(workflow + "/restore").get_json()["hash"] == old_hash
    assert client.post(publish).status_code == 200
    assert client.delete(workflow).status_code == 204
    assert client.get(BASE + "/workflows").get_json()["items"][0]["id"] != active["id"]
    assert client.post(workflow + "/restore").status_code == 404


def test_delete_inactive_version_retires_agent_after_commit(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """The composed retirement callback observes the committed workflow and binding deletion."""
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    workflow_id = client.get(BASE + "/workflows/publish").get_json()["id"]
    url = BASE + "/workflows/" + workflow_id
    with sqlite_session_factory.begin() as session:
        workflow = session.get_one(Workflow, workflow_id)
        agent = Agent(tenant_id=TENANT, name="Inline", scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW)
        binding = WorkflowAgentNodeBinding(
            tenant_id=TENANT,
            app_id=PIPELINE,
            workflow_id=workflow_id,
            workflow_version=workflow.version,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=agent.id,
            node_job_config={},
        )
        agent_id, binding_id = agent.id, binding.id
        session.add_all([agent, binding])

    restore_app = current_celery_app.set_current
    broker = Celery("pipeline-retirement-test", broker="memory://")
    broker.conf.update(task_always_eager=False, task_ignore_result=True, task_publish_retry=False)
    publications: list[tuple[bool, bool, AgentStatus]] = []

    def on_publish(**_kwargs: object) -> None:
        with sqlite_session_factory() as session:
            publications.append(
                (
                    session.get(Workflow, workflow_id) is None,
                    session.get(WorkflowAgentNodeBinding, binding_id) is None,
                    session.get_one(Agent, agent_id).status,
                )
            )

    before_task_publish.connect(on_publish, sender=collect_agent_resources.name, weak=True)
    try:
        assert client.delete(url).status_code == 400
        assert publications == []
        assert client.post(BASE + "/workflows/publish").status_code == 200
        assert client.delete(url).status_code == 204
    finally:
        broker.close()
        restore_app()
    assert publications == [(True, True, AgentStatus.ARCHIVED)]


def test_publish_keeps_dataset_metadata_filter(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    filters = {
        "logical_operator": "and",
        "conditions": [{"name": "language", "comparison_operator": "is", "value": "en"}],
    }
    node = {
        "id": "index",
        "data": {
            "type": "knowledge-index",
            "indexing_technique": "economy",
            "chunk_structure": "text_model",
            "retrieval_model": {
                "search_method": "keyword_search",
                "top_k": 3,
                "metadata_filtering_conditions": filters,
            },
        },
    }
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [node], "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    with sqlite_session_factory() as session:
        assert session.get_one(Dataset, DATASET).retrieval_model["metadata_filtering_conditions"] == filters


@pytest.mark.parametrize(
    ("permission", "expected_status"),
    [(PermissionEnum.ALL_TEAM, 200), (PermissionEnum.ONLY_ME, 403)],
)
def test_dataset_operator_workflow_access_without_rbac(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    permission: PermissionEnum,
    expected_status: int,
) -> None:
    """The legacy dataset operator can edit, run, publish and check dependencies within its dataset access."""
    with sqlite_session_factory.begin() as session:
        session.scalars(select(TenantAccountJoin)).one().role = TenantAccountRole.DATASET_OPERATOR
        dataset = session.get_one(Dataset, DATASET)
        dataset.maintainer = "other"
        dataset.permission = permission

    monkeypatch.setattr(PipelineGenerator, "generate", lambda *_args, **_kwargs: {"result": "ok"})
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    run: dict[str, object] = {
        "inputs": {},
        "datasource_type": "local_file",
        "datasource_info_list": [],
        "start_node_id": "node",
    }
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == expected_status
    assert client.post(BASE + "/workflows/draft/run", json=run).status_code == expected_status
    assert client.post(BASE + "/workflows/publish").status_code == expected_status
    assert client.post(BASE + "/workflows/published/run", json=run).status_code == expected_status
    assert (
        client.get(f"/console/api/rag/pipelines/imports/{PIPELINE}/check-dependencies").status_code == expected_status
    )


@pytest.mark.parametrize("suffix", ["/workflows/draft", "/workflow-runs", "/workflows/draft/nodes/node/last-run"])
def test_private_dataset_denies_other_editor(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], suffix: str
) -> None:
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "other"
    assert client.get(BASE + suffix).status_code == 403


def test_rebound_dataset_denies_pipeline_and_transform_denies_read_only_role(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).pipeline_id = None
        membership = session.scalars(select(TenantAccountJoin)).one()
        membership.role = TenantAccountRole.NORMAL
    assert client.get(BASE + "/workflow-runs").status_code == 404
    assert client.post("/console/api/rag/pipelines/transform/datasets/" + DATASET).status_code == 403


def test_datasource_stream_resolves_the_route_snapshot_and_parameter_values(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    def graph(provider: str) -> dict[str, object]:
        return {
            "nodes": [
                {
                    "id": "node",
                    "data": {
                        "type": "datasource",
                        "provider_type": "website_crawl",
                        "provider_name": provider,
                        "plugin_id": "plugin",
                        "datasource_name": "crawl",
                        "datasource_parameters": {
                            "url": {"type": "mixed", "value": "{{#rag.input-node.site#}}/{{#input-node.page#}}"}
                        },
                    },
                }
            ]
        }

    variables = [
        {"variable": name, "type": "text-input", "label": name, "required": True, "belong_to_node_id": "shared"}
        for name in ("site", "page")
    ]
    variables[1]["belong_to_node_id"] = "input-node"
    saved = client.post(
        BASE + "/workflows/draft", json={"graph": graph("published"), "rag_pipeline_variables": variables}
    ).get_json()
    assert client.post(BASE + "/workflows/publish").status_code == 200
    assert (
        client.post(BASE + "/workflows/draft", json={"graph": graph("draft"), "hash": saved["hash"]}).status_code == 200
    )
    calls: list[str] = []

    @dataclass
    class RuntimeState:
        credentials: dict[str, object] = field(default_factory=dict)

    class Runtime:
        runtime = RuntimeState()

        def datasource_provider_type(self) -> DatasourceProviderType:
            return DatasourceProviderType.WEBSITE_CRAWL

        def get_website_crawl(
            self, *, user_id: str, datasource_parameters: Mapping[str, object], provider_type: str
        ) -> Generator[WebsiteCrawlMessage]:
            assert (user_id, datasource_parameters, provider_type) == (
                ACTOR,
                {"url": "site/page"},
                DatasourceProviderType.WEBSITE_CRAWL,
            )
            yield WebsiteCrawlMessage(result=WebSiteInfo(status="completed", web_info_list=[], total=0, completed=0))

    def runtime(*, provider_id: str, **_kwargs: object) -> Runtime:
        calls.append(provider_id)
        return Runtime()

    monkeypatch.setattr(DatasourceManager, "get_datasource_runtime", runtime)

    def form(segment: str, step: str) -> list[dict[str, object]]:
        return client.get(f"{BASE}/workflows/{segment}/{step}/parameters?node_id=node").get_json()["variables"]

    for segment in ("draft", "published"):
        assert [field["variable"] for field in form(segment, "pre-processing")] == ["site", "page"]
        assert form(segment, "processing") == []
        missing = f"{BASE}/workflows/{segment}/processing/parameters?node_id=missing"
        assert [field["variable"] for field in client.get(missing).get_json()["variables"]] == ["site"]
        assert client.get(missing.replace("/processing/", "/pre-processing/")).status_code == 400
        with sqlite_session_factory() as session:
            pipeline = session.get_one(Pipeline, PIPELINE)
            workflow = get_pipeline_workflow(pipeline, session, published=segment == "published")
            assert workflow is not None
            config = PipelineConfigManager.get_pipeline_config(
                pipeline=pipeline, workflow=workflow, start_node_id="node"
            )
            assert (
                BaseAppGenerator()._prepare_user_inputs(
                    user_inputs={}, variables=config.rag_pipeline_variables, tenant_id=TENANT
                )
                == {}
            )
        response = client.post(
            f"{BASE}/workflows/{segment}/datasource/nodes/node/run",
            json={"inputs": {"site": "site", "page": "page"}, "datasource_type": "website_crawl"},
        )
        assert response.mimetype == "text/event-stream"
        event = json.loads(response.get_data(as_text=True).removeprefix("data: "))
        assert event["event"] == "datasource_completed", event
    assert calls == ["plugin/draft", "plugin/published"]


def test_published_preview_uses_active_version_and_leaves_document_complete(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    draft = BASE + "/workflows/draft"
    saved = client.post(draft, json={"graph": {"nodes": [], "edges": []}}).get_json()
    assert client.post(BASE + "/workflows/publish").status_code == 200
    active = client.get(BASE + "/workflows/publish").get_json()["id"]
    assert client.post(draft, json={"graph": {"nodes": []}, "hash": saved["hash"]}).status_code == 200
    with sqlite_session_factory.begin() as session:
        doc = make_document(document_id="doc", dataset_id=DATASET, tenant_id=TENANT)
        doc.indexing_status = IndexingStatus.COMPLETED
        session.add(doc)

    def generate(
        _self: PipelineGenerator,
        *,
        workflow: Workflow,
        args: dict[str, object],
        invoke_from: InvokeFrom,
        **_kwargs: object,
    ) -> dict[str, str]:
        assert workflow.id == active
        assert invoke_from.value == "debugger"
        assert "original_document_id" not in args
        return {"status": "preview"}

    monkeypatch.setattr(PipelineGenerator, "generate", generate)
    response = client.post(
        BASE + "/workflows/published/run",
        json={
            "inputs": {},
            "datasource_type": "local_file",
            "datasource_info_list": [],
            "start_node_id": "node",
            "is_preview": True,
            "response_mode": "blocking",
            "original_document_id": "doc",
        },
    )
    assert response.status_code == 200, response.get_json()
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == "completed"


@pytest.mark.parametrize("segment", ["draft", "published"])
def test_run_translates_rate_limit(client: FlaskClient, monkeypatch: pytest.MonkeyPatch, segment: str) -> None:
    def limited(*_args: object, **_kwargs: object) -> Never:
        raise InvokeRateLimitError("limit")

    monkeypatch.setattr(PipelineExecutionGateway, "generate", limited)
    response = client.post(
        f"{BASE}/workflows/{segment}/run",
        json={"inputs": {}, "datasource_type": "x", "datasource_info_list": [], "start_node_id": "node"},
    )
    assert response.status_code == 429


def test_reindex_reports_unavailable_legacy_crawl_before_replacing_document(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    graph: dict[str, list[object]] = {
        "nodes": [{"id": "website", "data": {"type": "datasource", "provider_type": "website_crawl"}}],
        "edges": [],
    }
    assert client.post(BASE + "/workflows/draft", json={"graph": graph}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    stored = {
        "provider": "firecrawl",
        "mode": "crawl",
        "job_id": "old-job",
        "url": "https://example.com/page",
        "source_document_id": "page",
        "content": "",
    }
    with sqlite_session_factory.begin() as session:
        document = make_document(
            document_id="page",
            dataset_id=DATASET,
            tenant_id=TENANT,
            data_source_type=DataSourceType.WEBSITE_CRAWL,
            data_source_info=json.dumps(stored),
        )
        document.indexing_status = IndexingStatus.COMPLETED
        session.add(document)

    payload: dict[str, object] = {
        "inputs": {},
        "start_node_id": "website",
        "datasource_type": "website_crawl",
        "datasource_info_list": [{**stored, "provider_instance_id": "a" * 64}],
        "original_document_id": "page",
        "is_preview": False,
        "response_mode": "blocking",
    }
    url = BASE + "/workflows/published/run"
    for other in (None, "other-doc"):
        invalid = client.post(url, json={**payload, "original_document_id": other})
        assert invalid.status_code == 400
        assert "must match the document" in invalid.get_json()["message"]
    response = client.post(url, json=payload)
    assert response.status_code == 400
    assert "provider instance is not recorded" in response.get_json()["message"]
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "page").indexing_status == IndexingStatus.COMPLETED
        assert session.scalar(select(DocumentPipelineExecutionLog)) is None


def test_stale_variable_only_edits_and_publication_preserve_latest_draft(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    draft = BASE + "/workflows/draft"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    first = client.post(draft, json={"graph": graph}).get_json()
    services = client.application.extensions["application_services"].knowledge.pipeline.workflows
    scope = services.scope(RequestContext("request", None, ACTOR, TENANT), PIPELINE)
    datasets = SQLAlchemyDatasetRepository(
        session_factory=sqlite_session_factory, revoke_keys_after_commit=lambda *_: None
    )
    versions = PipelineWorkflowVersionRepository(sqlite_session_factory, datasets)
    prepared = versions.publication_source(scope)
    variable = {
        "variable": "language",
        "type": "text-input",
        "label": "Language",
        "required": False,
        "belong_to_node_id": "shared",
    }
    updated = client.post(draft, json={"graph": graph, "hash": first["hash"], "rag_pipeline_variables": [variable]})
    assert updated.status_code == 200, updated.get_json()
    assert updated.get_json()["hash"] != first["hash"]
    assert (
        client.post(draft, json={"graph": graph, "hash": first["hash"]}).get_json()["code"] == "draft_workflow_not_sync"
    )
    with pytest.raises(DatasetConcurrentUpdateError):
        versions.publish(scope, prepared, ())
    assert client.get(BASE + "/workflows/publish").get_json() is None
    assert client.get(draft).get_json()["rag_pipeline_variables"][0]["variable"] == "language"


def test_missing_pipeline_rejected_even_for_node_defaults(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.delete(session.get_one(Pipeline, PIPELINE))
    response = client.get(BASE + "/workflows/default-workflow-block-configs")
    assert response.status_code == 404
    assert response.get_json()["code"] == "pipeline_not_found"


def test_auto_save_preserves_omitted_variables_and_detects_reordering(client: FlaskClient) -> None:
    draft = BASE + "/workflows/draft"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    conversation = {"id": ACTOR, "name": "locale", "value_type": "string", "value": "en", "description": ""}
    variables = [
        {"variable": v, "type": "text-input", "label": v, "required": False, "belong_to_node_id": "shared"}
        for v in ("a", "b")
    ]
    initial = client.post(
        draft, json={"graph": graph, "conversation_variables": [conversation], "rag_pipeline_variables": variables}
    ).get_json()["hash"]
    reordered = client.post(
        draft, json={"graph": graph, "hash": initial, "rag_pipeline_variables": list(reversed(variables))}
    ).get_json()["hash"]
    assert reordered != initial
    assert client.get(draft).get_json()["conversation_variables"][0]["value"] == "en"
    assert client.post(draft, json={"graph": graph, "hash": initial}).get_json()["code"] == "draft_workflow_not_sync"
    assert client.post(draft, json={"graph": graph, "hash": reordered, "conversation_variables": []}).status_code == 200
    assert client.get(draft).get_json()["conversation_variables"] == []


def test_full_run_rejects_unavailable_drive_grant_before_dispatch(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    node = {
        "id": "drive",
        "data": {
            "type": "datasource",
            "provider_type": "online_drive",
            "provider_name": "drive",
            "plugin_id": "plugin",
            "datasource_name": "files",
        },
    }
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [node]}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    with sqlite_session_factory.begin() as session:
        credential = DatasourceProvider(
            tenant_id=TENANT,
            name="private",
            provider="drive",
            plugin_id="plugin",
            auth_type="api-key",
            encrypted_credentials={},
            user_id=DATASET,
            visibility=PermissionEnum.ONLY_ME,
        )
        session.add(credential)
        selected = credential.id
    response = client.post(
        BASE + "/workflows/published/run",
        json={
            "inputs": {},
            "datasource_type": "online_drive",
            "datasource_info_list": [{"id": "folder", "type": "folder", "credential_id": selected}],
            "start_node_id": "drive",
        },
    )
    assert response.status_code == 404, response.get_json()
    with sqlite_session_factory() as session:
        assert session.scalar(select(Document.id)) is None


def test_published_content_preview_enforces_dataset_and_grant_before_plugin(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    node = {
        "id": "source",
        "data": {
            "type": "datasource",
            "provider_type": "online_document",
            "provider_name": "docs",
            "plugin_id": "plugin",
            "datasource_name": "pages",
            "datasource_parameters": {"page_id": {"type": "variable", "value": ["rag", "shared", "chosen"]}},
        },
    }
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [node]}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    endpoint = BASE + "/workflows/published/datasource/nodes/source/preview"
    payload = {
        "inputs": {"workspace_id": "space", "chosen": "page", "type": "page"},
        "datasource_type": "online_document",
    }
    with sqlite_session_factory.begin() as session:
        credential = DatasourceProvider(
            tenant_id=TENANT,
            name="another member",
            provider="docs",
            plugin_id="plugin",
            auth_type="api-key",
            encrypted_credentials={},
            user_id=DATASET,
            visibility=PermissionEnum.ONLY_ME,
        )
        session.add(credential)
        private = credential.id
    assert client.post(endpoint, json={**payload, "credential_id": private}).status_code == 404

    def page_content(
        *, user_id: str, datasource_parameters: GetOnlineDocumentPageContentRequest, provider_type: str
    ) -> Generator[DatasourceMessage]:
        assert (user_id, datasource_parameters.page_id, provider_type) == (ACTOR, "page", "online_document")
        for value in ("hello ", "world"):
            yield DatasourceMessage(
                type=DatasourceMessage.MessageType.VARIABLE,
                message=DatasourceMessage.VariableMessage(variable_name="content", variable_value=value, stream=True),
            )

    plugin = OnlineDocumentDatasourcePlugin(
        datasource_entity("pages"), DatasourceRuntime(tenant_id=TENANT), TENANT, "icon", "plugin"
    )
    monkeypatch.setattr(plugin, "get_online_document_page_content", page_content)
    monkeypatch.setattr(DatasourceManager, "get_datasource_runtime", lambda **_: plugin)
    assert client.post(endpoint, json=payload).get_json() == {"content": "hello world"}
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "another"
    assert client.post(endpoint, json=payload).status_code == 403


@pytest.fixture
def reprocess(client: FlaskClient, sqlite_session_factory: sessionmaker[Session]) -> Callable[..., ClientResponse]:
    nodes = [
        {"id": kind, "data": {"type": "datasource", "provider_type": kind}} for kind in ("local_file", "website_crawl")
    ]
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": nodes, "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).chunk_structure = "text_model"
        doc = make_document(document_id="doc", dataset_id=DATASET, tenant_id=TENANT)
        doc.indexing_status = IndexingStatus.COMPLETED
        session.add(doc)

    def request(
        sources: list[dict[str, str]], doc: str = "doc", source_type: str = "website_crawl", node: str | None = None
    ) -> ClientResponse:
        return client.post(
            BASE + "/workflows/published/run",
            json={
                "start_node_id": node or source_type,
                "inputs": {},
                "datasource_type": source_type,
                "datasource_info_list": sources,
                "original_document_id": doc,
                "response_mode": "blocking",
            },
        )

    return request


@pytest.mark.parametrize("sources", [[], [{"url": "a"}, {"url": "b"}]])
def test_replacement_requires_one_source_before_mutation(
    reprocess: Callable[..., ClientResponse],
    sqlite_session_factory: sessionmaker[Session],
    sources: list[dict[str, str]],
) -> None:
    assert reprocess(sources).status_code == 400
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == "completed"
        assert session.scalar(select(DocumentPipelineExecutionLog.id)) is None


@pytest.mark.parametrize(("source", "node"), [("local_file", "missing"), ("website_crawl", "local_file")])
def test_replacement_rejects_incompatible_start_before_enqueuing(
    reprocess: Callable[..., ClientResponse], sqlite_session_factory: sessionmaker[Session], source: str, node: str
) -> None:
    assert reprocess([{"url": "page"}], source_type=source, node=node).status_code == 400
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == IndexingStatus.COMPLETED
        assert session.scalar(select(DocumentPipelineExecutionLog.id)) is None


def test_replacement_requires_a_local_file_in_the_admitted_workspace(
    reprocess: Callable[..., ClientResponse],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(RagPipelineTaskProxy, "delay", lambda _: None)
    with sqlite_session_factory.begin() as session:
        session.add_all([make_upload_file(file_id="owned", tenant_id=TENANT), make_upload_file(file_id="foreign")])
    for invalid in ({"name": "missing"}, {"real_file_id": "foreign"}):
        assert reprocess([invalid], source_type="local_file").status_code == 400
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == IndexingStatus.COMPLETED
        assert session.scalar(select(DocumentPipelineExecutionLog.id)) is None
    assert reprocess([{"real_file_id": "owned"}], source_type="local_file").status_code == 200
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == IndexingStatus.WAITING
        assert session.scalars(select(DocumentPipelineExecutionLog)).one().document_id == "doc"


def test_invalid_beacon_save_keeps_the_previous_draft(client: FlaskClient) -> None:
    draft = BASE + "/workflows/draft"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    original = client.post(draft, json={"graph": graph}).get_json()
    invalid = client.post(draft, data='{"graph":', content_type="text/plain")
    assert invalid.status_code == 400
    assert client.get(draft).get_json()["hash"] == original["hash"]


def test_default_block_lookup_matches_catalog_and_rejects_malformed_filters(client: FlaskClient) -> None:
    defaults = BASE + "/workflows/default-workflow-block-configs"
    configs = client.get(defaults).get_json()
    http = client.get(defaults + "/http-request", query_string={"q": "{}"}).get_json()
    assert http["type"] == "http-request"
    assert http in configs
    assert client.get(defaults + "/http-request", query_string={"q": "{"}).status_code == 400


def test_restore_recreates_a_missing_draft_without_switching_the_published_version(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    draft_url = BASE + "/workflows/draft"
    graph: dict[str, list[object]] = {"nodes": [], "edges": []}
    assert client.post(draft_url, json={"graph": graph}).status_code == 200
    draft_id = client.get(draft_url).get_json()["id"]
    assert client.post(f"{BASE}/workflows/{draft_id}/restore").status_code == 400
    published_url = BASE + "/workflows/publish"
    assert client.post(published_url).status_code == 200
    published = client.get(published_url).get_json()
    with sqlite_session_factory.begin() as session:
        session.delete(session.get_one(Workflow, draft_id))
    restored = client.post(f"{BASE}/workflows/{published['id']}/restore")
    assert restored.status_code == 200, restored.get_json()
    saved = client.get(draft_url).get_json()
    assert saved["graph"] == graph
    assert saved["id"] not in (draft_id, published["id"])
    assert client.get(published_url).get_json()["id"] == published["id"]


def test_preview_requires_a_published_online_document_node(client: FlaskClient) -> None:
    preview = BASE + "/workflows/published/datasource/nodes"
    payload: dict[str, str | dict[str, object]] = {"datasource_type": "online_document", "inputs": {}}
    assert client.post(preview + "/files/preview", json=payload).status_code == 404
    node = {"id": "files", "data": {"type": "datasource", "provider_type": "local_file"}}
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [node], "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    for node_id in ("missing", "files"):
        assert client.post(f"{preview}/{node_id}/preview", json=payload).status_code == 400


def test_draft_and_history_mask_secrets_and_preserve_llm_variable_types(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def encrypt(tenant_id: str, token: str) -> str:
        assert (tenant_id, token) == (TENANT, "private-token")
        return "ciphertext"

    def decrypt(tenant_id: str, token: str) -> str:
        assert (tenant_id, token) == (TENANT, "ciphertext")
        return "private-token"

    monkeypatch.setattr(encrypter, "encrypt_token", encrypt)
    monkeypatch.setattr(encrypter, "decrypt_token", decrypt)
    selection = {"provider": "langgenius/openai/openai", "name": "sample-model", "mode": "chat"}
    variables = [
        {"id": ACTOR, "name": "token", "value_type": "secret", "value": "private-token", "description": "API token"},
        {"id": DATASET, "name": "region", "value_type": "string", "value": "west", "description": ""},
        {"id": PIPELINE, "name": "model", "value_type": "llm", "value": selection, "description": ""},
    ]
    draft = BASE + "/workflows/draft"
    response = client.post(draft, json={"graph": {"nodes": []}, "environment_variables": variables})
    assert response.status_code == 200, response.get_json()
    assert client.post(BASE + "/workflows/publish").status_code == 200
    for view in (client.get(draft).get_json(), client.get(BASE + "/workflows").get_json()["items"][0]):
        secret, region, model = view["environment_variables"]
        assert secret["value"] == encrypter.full_mask_token()
        assert region == variables[1]
        assert model["value_type"] == "llm"
        assert model["value"] == selection


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code", "expected_message"),
    [
        (
            DocumentVectorSpaceLimitExceededError("storage full"),
            403,
            "forbidden",
            "The capacity of the knowledge storage space has reached the limit of your subscription.",
        ),
        (
            DocumentVectorSpaceUnavailableError(
                "Unable to verify vector space usage right now. Please try again later."
            ),
            503,
            "service_unavailable",
            "Unable to verify vector space usage right now. Please try again later.",
        ),
    ],
)
def test_published_run_maps_vector_space_quota_errors(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_status: int,
    expected_code: str,
    expected_message: str,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> Never:
        raise error

    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    monkeypatch.setattr(PipelineGenerator, "generate", fail)
    payload: dict[str, object] = {
        "inputs": {},
        "datasource_type": "local_file",
        "datasource_info_list": [{"name": "doc.txt"}],
        "start_node_id": "node",
    }
    response = client.post(BASE + "/workflows/published/run", json=payload)
    assert response.status_code == expected_status, response.get_json()
    body = response.get_json()
    assert body["code"] == expected_code
    assert body["message"] == expected_message
