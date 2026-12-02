"""Serve console workflows through real admission, composition, and short SQLite transactions."""

import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

import pytest
from sqlalchemy import select

from controllers.console import bp
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.datasource.datasource_manager import DatasourceManager
from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    DatasourceProviderEntityWithPlugin,
    DatasourceProviderType,
    WebsiteCrawlMessage,
    WebSiteInfo,
)
from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from core.plugin.impl.datasource import PluginDatasourceManager
from dify_app import DifyApp
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions import ext_login
from extensions.ext_application_services import build_application_services
from libs.passport import PassportService
from libs.token import generate_csrf_token
from machinery.context import RequestContext
from models.account import TenantAccountJoin
from models.dataset import Dataset, Document, DocumentPipelineExecutionLog, Pipeline, PipelineDelivery
from models.enums import PermissionEnum
from models.oauth import DatasourceProvider
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from repositories.knowledge.pipeline_workflow_versions import PipelineWorkflowVersionRepository
from services.errors.llm import InvokeRateLimitError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.locks import KnowledgeIndexingLockBusyError
from services.rag_pipeline.adapters.execution import PipelineExecutionGateway
from services.rag_pipeline.rag_pipeline_task_proxy import RagPipelineTaskProxy
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document, make_tenant, make_upload_file

TENANT = "00000000-0000-0000-0000-000000000001"
PIPELINE = "00000000-0000-0000-0000-000000000002"
ACTOR = "00000000-0000-0000-0000-000000000003"
DATASET = "00000000-0000-0000-0000-000000000004"
BASE = f"/console/api/rag/pipelines/{PIPELINE}"


@pytest.fixture
def client(config_overrides, sqlite_session_factory, redis_transport, monkeypatch):
    monkeypatch.setattr(
        PluginDatasourceManager,
        "fetch_datasource_provider",
        lambda *_: PluginDatasourceProviderEntity.model_construct(
            declaration=DatasourceProviderEntityWithPlugin.model_construct(credentials_schema=[], oauth_schema=None)
        ),
    )
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        SECRET_KEY="pipeline-console-test-secret-of-32-bytes",
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
        COOKIE_DOMAIN="",
        LOGIN_DISABLED=False,
        RBAC_ENABLED=False,
    )
    with sqlite_session_factory.begin() as session:
        pipeline = Pipeline(tenant_id=TENANT, name="Pipeline", description="", created_by=ACTOR)
        pipeline.id = PIPELINE
        session.add_all(
            [
                make_tenant(tenant_id=TENANT),
                make_account(account_id=ACTOR),
                TenantAccountJoin(tenant_id=TENANT, account_id=ACTOR, current=True, role=TenantAccountRole.EDITOR),
                pipeline,
                make_dataset(
                    dataset_id=DATASET,
                    tenant_id=TENANT,
                    pipeline_id=PIPELINE,
                    created_by=ACTOR,
                    maintainer=ACTOR,
                    permission=PermissionEnum.ONLY_ME,
                ),
            ]
        )
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.CLOUD,
        initialization_password="",
        redis=redis_transport[0],
    )
    app = DifyApp(__name__)
    app.extensions["application_services"] = services
    app.register_blueprint(bp)
    ext_login.init_app(app)
    ext_login.bind_account_loader(app, services.accounts.identity.load_user)
    client = app.test_client()
    client.set_cookie("access_token", PassportService().issue({"user_id": ACTOR}))
    csrf = generate_csrf_token(ACTOR)
    client.set_cookie("csrf_token", csrf)
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return client


def test_draft_publish_restore_history(client):
    draft = BASE + "/workflows/draft"
    publish = BASE + "/workflows/publish"
    graph = {"nodes": [], "edges": []}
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


@pytest.mark.parametrize("suffix", ["/workflows/draft", "/workflow-runs", "/workflows/draft/nodes/node/last-run"])
def test_private_dataset_denies_other_editor(client, sqlite_session_factory, suffix):
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "other"
    assert client.get(BASE + suffix).status_code == 403


def test_rebound_dataset_denies_pipeline_and_transform_denies_read_only_role(client, sqlite_session_factory):
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).pipeline_id = None
        membership = session.scalars(select(TenantAccountJoin)).one()
        membership.role = TenantAccountRole.NORMAL
    assert client.get(BASE + "/workflow-runs").status_code == 404
    assert client.post("/console/api/rag/pipelines/transform/datasets/" + DATASET).status_code == 403


def test_datasource_stream_resolves_the_route_snapshot_and_parameter_values(
    client, monkeypatch, sqlite_session_factory
):
    def graph(provider):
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
                            "url": {"type": "mixed", "value": "{{#rag.shared.site#}}/{{#rag.shared.page#}}"}
                        },
                    },
                }
            ]
        }

    variables = [
        {"variable": name, "type": "text-input", "label": name, "required": True, "belong_to_node_id": "shared"}
        for name in ("site", "page")
    ]
    saved = client.post(
        BASE + "/workflows/draft", json={"graph": graph("published"), "rag_pipeline_variables": variables}
    ).get_json()
    assert client.post(BASE + "/workflows/publish").status_code == 200
    assert (
        client.post(BASE + "/workflows/draft", json={"graph": graph("draft"), "hash": saved["hash"]}).status_code == 200
    )
    calls = []

    @dataclass
    class RuntimeState:
        credentials: dict = field(default_factory=dict)

    class Runtime:
        runtime = RuntimeState()

        def datasource_provider_type(self):
            return DatasourceProviderType.WEBSITE_CRAWL

        def get_website_crawl(self, *, user_id, datasource_parameters, provider_type):
            assert (user_id, datasource_parameters, provider_type) == (
                ACTOR,
                {"url": "site/page"},
                DatasourceProviderType.WEBSITE_CRAWL,
            )
            yield WebsiteCrawlMessage(result=WebSiteInfo(status="completed", web_info_list=[], total=0, completed=0))

    def runtime(*, provider_id, **_kwargs):
        calls.append(provider_id)
        return Runtime()

    monkeypatch.setattr(DatasourceManager, "get_datasource_runtime", runtime)

    def form(segment, step):
        return client.get(f"{BASE}/workflows/{segment}/{step}/parameters?node_id=node").get_json()["variables"]

    for segment in ("draft", "published"):
        assert [field["variable"] for field in form(segment, "pre-processing")] == ["site", "page"]
        assert form(segment, "processing") == []
        with sqlite_session_factory() as session:
            pipeline = session.get_one(Pipeline, PIPELINE)
            workflow = get_pipeline_workflow(pipeline, session, published=segment == "published")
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
    client, sqlite_session_factory, monkeypatch
):
    draft = BASE + "/workflows/draft"
    saved = client.post(draft, json={"graph": {"nodes": [], "edges": []}}).get_json()
    assert client.post(BASE + "/workflows/publish").status_code == 200
    active = client.get(BASE + "/workflows/publish").get_json()["id"]
    assert client.post(draft, json={"graph": {"nodes": []}, "hash": saved["hash"]}).status_code == 200
    with sqlite_session_factory.begin() as session:
        doc = make_document(document_id="doc", dataset_id=DATASET, tenant_id=TENANT)
        doc.indexing_status = "completed"
        session.add(doc)

    def generate(_self, *, workflow, args, invoke_from, **_kwargs):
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
def test_run_translates_rate_limit(client, monkeypatch, segment):
    def limited(*_args, **_kwargs):
        raise InvokeRateLimitError("limit")

    monkeypatch.setattr(PipelineExecutionGateway, "generate", limited)
    response = client.post(
        f"{BASE}/workflows/{segment}/run",
        json={"inputs": {}, "datasource_type": "x", "datasource_info_list": [], "start_node_id": "node"},
    )
    assert response.status_code == 429


def test_stale_variable_only_edits_and_publication_preserve_latest_draft(client, sqlite_session_factory):
    draft = BASE + "/workflows/draft"
    graph = {"nodes": [], "edges": []}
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


def test_missing_pipeline_rejected_even_for_node_defaults(client, sqlite_session_factory):
    with sqlite_session_factory.begin() as session:
        session.delete(session.get_one(Pipeline, PIPELINE))
    response = client.get(BASE + "/workflows/default-workflow-block-configs")
    assert response.status_code == 404
    assert response.get_json()["code"] == "pipeline_not_found"


def test_auto_save_preserves_omitted_variables_and_detects_reordering(client):
    draft = BASE + "/workflows/draft"
    graph = {"nodes": [], "edges": []}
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


def test_full_run_rejects_unavailable_drive_grant_before_dispatch(client, sqlite_session_factory):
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
    client, sqlite_session_factory, monkeypatch
):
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

    @dataclass
    class State:
        credentials: dict = field(default_factory=dict)

    class Plugin:
        runtime = State()

        def get_online_document_page_content(self, *, user_id, datasource_parameters, provider_type):
            assert (user_id, datasource_parameters.page_id, provider_type) == (ACTOR, "page", "online_document")
            for value in ("hello ", "world"):
                yield DatasourceMessage(
                    type=DatasourceMessage.MessageType.VARIABLE,
                    message=DatasourceMessage.VariableMessage(
                        variable_name="content", variable_value=value, stream=True
                    ),
                )

    monkeypatch.setattr(DatasourceManager, "get_datasource_runtime", lambda **_: Plugin())
    assert client.post(endpoint, json=payload).get_json() == {"content": "hello world"}
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).maintainer = "another"
    assert client.post(endpoint, json=payload).status_code == 403


@pytest.fixture
def reprocess(client, sqlite_session_factory):
    assert client.post(BASE + "/workflows/draft", json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    assert client.post(BASE + "/workflows/publish").status_code == 200
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, DATASET).chunk_structure = "text_model"
        doc = make_document(document_id="doc", dataset_id=DATASET, tenant_id=TENANT)
        doc.indexing_status = "completed"
        session.add(doc)

    def request(sources, doc="doc", source_type="website_crawl"):
        return client.post(
            BASE + "/workflows/published/run",
            json={
                "start_node_id": "node",
                "inputs": {},
                "datasource_type": source_type,
                "datasource_info_list": sources,
                "original_document_id": doc,
                "response_mode": "blocking",
            },
        )

    return request


@pytest.mark.parametrize("sources", [[], [{"url": "a"}, {"url": "b"}]])
def test_replacement_requires_one_source_before_mutation(reprocess, sqlite_session_factory, sources):
    assert reprocess(sources).status_code == 400
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == "completed"
        assert session.scalar(select(DocumentPipelineExecutionLog.id)) is None


@pytest.mark.parametrize("status", ["waiting", "parsing", "indexing", "completed"])
def test_recovery_after_uncertain_delivery(reprocess, client, sqlite_session_factory, monkeypatch, status):
    def unavailable(_proxy):
        raise OSError("Delivery unconfirmed")

    monkeypatch.setattr(RagPipelineTaskProxy, "delay", unavailable)
    assert reprocess([{"url": "page"}]).status_code == 200

    def make_due():
        with sqlite_session_factory.begin() as session:
            doc = session.get_one(Document, "doc")
            delivery = session.get_one(PipelineDelivery, doc.pipeline_execution_log_id)
            delivery.due_at = datetime(2020, 1, 1)
            return delivery.id

    marker = make_due()
    with sqlite_session_factory.begin() as session:
        doc = session.get_one(Document, "doc")
        assert doc.data_source_info_dict == {"url": "page"}
        assert doc.data_source_type == "website_crawl"
        assert doc.indexing_status == "waiting"
        doc.indexing_status = status
    if status in {"parsing", "indexing"}:
        assert reprocess([{"url": "next"}]).status_code == 409

    service = client.application.extensions["application_services"].knowledge.pipeline_deliveries
    busy = True

    class Lease:
        def assert_owned(self):
            assert not busy

    @contextmanager
    def hold(doc_id):
        assert doc_id == "doc"
        if busy:
            raise KnowledgeIndexingLockBusyError
        yield Lease()

    sent = []
    monkeypatch.setattr(service, "hold", hold)
    monkeypatch.setattr(RagPipelineTaskProxy, "delay", lambda proxy: sent.extend(proxy._rag_pipeline_invoke_entities))
    service.recover()
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == status
    busy = False
    assert make_due() == marker
    service.recover()
    service.recover()
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == (
            "error" if status in {"parsing", "indexing"} else status
        )
        assert (session.get(PipelineDelivery, marker) is not None) == (status == "waiting")
    assert [job.execution_log_id for job in sent] == ([marker] if status == "waiting" else [])


def test_failed_dispatch_without_recovery_is_visible(reprocess, sqlite_session_factory, monkeypatch, config_overrides):
    config_overrides(ENABLE_PIPELINE_DELIVERY_RECOVERY=False)

    def unavailable(_proxy):
        raise OSError("Broker unavailable")

    monkeypatch.setattr(RagPipelineTaskProxy, "delay", unavailable)
    assert reprocess([{"url": "page"}]).status_code == 500
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == "error"
        assert session.scalar(select(PipelineDelivery.id)) is None


def test_replace_local_file_validates_owner_and_updates_download(reprocess, sqlite_session_factory, monkeypatch):
    monkeypatch.setattr(RagPipelineTaskProxy, "delay", lambda _: None)
    with sqlite_session_factory.begin() as session:
        session.add_all([make_upload_file(file_id="owned", tenant_id=TENANT), make_upload_file(file_id="foreign")])
    scope = DatasetRef(TENANT, DATASET)
    documents = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    assert reprocess([{"real_file_id": "owned"}], source_type="local_file").status_code == 200
    assert documents.get_upload_file_ids(scope, ["doc"]) == {"doc": "owned"}
    with sqlite_session_factory() as session:
        marker = session.get_one(Document, "doc").pipeline_execution_log_id
    for invalid in ({"name": "missing"}, {"real_file_id": "foreign"}):
        assert reprocess([invalid], source_type="local_file").status_code == 400
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").pipeline_execution_log_id == marker
    assert documents.get_upload_file_ids(scope, ["doc"]) == {"doc": "owned"}


def test_superseded_runtime_failure_preserves_new_document(reprocess, sqlite_session_factory, monkeypatch):
    monkeypatch.setattr(RagPipelineTaskProxy, "delay", lambda _: None)
    assert reprocess([{"url": "old"}]).status_code == 200
    with sqlite_session_factory() as session:
        previous = session.get_one(Document, "doc").pipeline_execution_log_id
    assert reprocess([{"url": "new"}]).status_code == 200
    with sqlite_session_factory.begin() as session:
        session.get_one(Document, "doc").indexing_status = "completed"
    SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).mark_failed(
        workspace_id=TENANT,
        dataset_id=DATASET,
        document_id="doc",
        error="old worker",
        execution_log_id=previous,
        retry_started_at=None,
    )
    with sqlite_session_factory() as session:
        assert session.get_one(Document, "doc").indexing_status == "completed"
