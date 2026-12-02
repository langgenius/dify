"""Serve console workflows through real admission, composition, and short SQLite transactions."""

import json
from dataclasses import dataclass, field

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
from models.dataset import Dataset, Document, Pipeline
from models.enums import PermissionEnum
from models.oauth import DatasourceProvider
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from repositories.knowledge.pipeline_workflow_versions import PipelineWorkflowVersionRepository
from services.errors.llm import InvokeRateLimitError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.rag_pipeline.adapters.execution import PipelineExecutionGateway
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document, make_tenant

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
