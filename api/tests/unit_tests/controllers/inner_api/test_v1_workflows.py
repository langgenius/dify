"""End-to-end HTTP + SQLite persistence tests for generic inner API v1 P3 workflow and log endpoints."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import bp
from controllers.inner_api.v1 import workflows as v1_workflows
from enums.creator import CreatorUserRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.enums import WorkflowExecutionStatus
from models.enums import (
    ConversationFromSource,
    ConversationStatus,
    InvokeFrom,
    MessageStatus,
    WorkflowRunTriggeredFrom,
)
from models.model import AppMode, AppModelConfig, Conversation, Message
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowAppLog, WorkflowAppLogCreatedFrom, WorkflowRun, WorkflowType

INNER_KEY = "test-inner-v1-p3-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


@pytest.fixture(scope="module")
def _inner_v1_p3_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def inner_v1_p3_client(
    _inner_v1_p3_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> FlaskClient:
    config_overrides(INNER_API=True, INNER_API_KEY=INNER_KEY)
    redis, _ = redis_transport
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password="",
        redis=redis,
    )
    monkeypatch.setattr(v1_workflows, "application_services", lambda: services)
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    return _inner_v1_p3_app.test_client()


def test_workflows_tool_providers_runs_logs_configs_and_messages(
    inner_v1_p3_client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant_id = str(uuid4())
    app_id = str(uuid4())
    user_id = str(uuid4())

    with sqlite_session_factory.begin() as session:
        wf_draft = Workflow(
            tenant_id=tenant_id,
            app_id=app_id,
            type=WorkflowType.WORKFLOW,
            version="draft",
            graph='{"nodes":[{"plugin":"draft-only"}]}',
            _features="{}",
            created_by=user_id,
        )
        wf_pub = Workflow(
            tenant_id=tenant_id,
            app_id=app_id,
            type=WorkflowType.WORKFLOW,
            version="2026-01-01",
            version_number=1,
            marked_name="v1",
            graph='{"nodes":[{"plugin":"cred-abc"}]}',
            _features="{}",
            _environment_variables='[{"name":"API_KEY"}]',
            created_by=user_id,
        )
        wtp = WorkflowToolProvider(
            name="my-tool",
            label="My Tool",
            icon="icon",
            app_id=app_id,
            version="2026-01-01",
            user_id=user_id,
            tenant_id=tenant_id,
            description="desc",
            parameter_configuration="[]",
        )
        amc = AppModelConfig(
            app_id=app_id,
            provider="openai",
            model_id="gpt-4o",
            configs={"temperature": 0.5},
            agent_mode='{"enabled":true,"tools":["tool-xyz"]}',
        )
        conv = Conversation(
            app_id=app_id,
            mode=AppMode.CHAT,
            name="c1",
            status=ConversationStatus.NORMAL,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        session.add_all([wf_draft, wf_pub, wtp, amc, conv])
        session.flush()

        run1 = WorkflowRun(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=wf_pub.id,
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="2026-01-01",
            status=WorkflowExecutionStatus.SUCCEEDED,
            inputs='{"q":"hi"}',
            outputs='{"a":"ok"}',
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=user_id,
        )
        session.add(run1)
        session.flush()

        app_log = WorkflowAppLog(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=wf_pub.id,
            workflow_run_id=run1.id,
            created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=user_id,
        )
        msg1 = Message(
            app_id=app_id,
            conversation_id=conv.id,
            workflow_run_id=run1.id,
            app_mode=AppMode.ADVANCED_CHAT,
            invoke_from=InvokeFrom.SERVICE_API,
            status=MessageStatus.NORMAL,
            query="hi",
            message={},
            answer="ok",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        session.add_all([app_log, msg1])
        session.flush()
        wf_pub_id, wtp_id, run1_id, amc_id, msg1_id = wf_pub.id, wtp.id, run1.id, amc.id, msg1.id

    # Workflows search: excludes draft, filters graph_contains, omits graph by default.
    wf_search = inner_v1_p3_client.post(
        "/inner/api/v1/workflows:search",
        json={"tenant_id": tenant_id, "version_neq": "draft", "graph_contains": "cred-abc"},
        headers=HEADERS,
    )
    assert wf_search.status_code == 200
    assert wf_search.get_json()["total"] == 1
    assert wf_search.get_json()["items"][0]["id"] == wf_pub_id
    assert wf_search.get_json()["items"][0]["graph"] is None

    # Detail with include_graph & include_environment_variables.
    wf_detail = inner_v1_p3_client.get(
        f"/inner/api/v1/workflows/{wf_pub_id}?include_graph=true&include_environment_variables=true",
        headers=HEADERS,
    )
    assert wf_detail.status_code == 200
    assert "cred-abc" in wf_detail.get_json()["graph"]
    assert "API_KEY" in wf_detail.get_json()["environment_variables"]

    wf_batch = inner_v1_p3_client.post(
        "/inner/api/v1/workflows:batchGet",
        json={"ids": [wf_pub_id]},
        headers=HEADERS,
    )
    assert wf_batch.status_code == 200
    assert [i["id"] for i in wf_batch.get_json()["items"]] == [wf_pub_id]

    # Tool workflow provider lookup with tenant guard.
    assert (
        inner_v1_p3_client.get(
            f"/inner/api/v1/tool-workflow-providers/{wtp_id}?tenant_id={uuid4()}",
            headers=HEADERS,
        ).status_code
        == 404
    )
    wtp_resp = inner_v1_p3_client.get(
        f"/inner/api/v1/tool-workflow-providers/{wtp_id}?tenant_id={tenant_id}",
        headers=HEADERS,
    )
    assert wtp_resp.status_code == 200
    assert wtp_resp.get_json()["app_id"] == app_id

    # Workflow runs + app logs.
    runs = inner_v1_p3_client.post(
        "/inner/api/v1/workflow-runs:search",
        json={"tenant_id_in": [tenant_id], "status_in": ["succeeded"], "include_count": True},
        headers=HEADERS,
    )
    assert runs.status_code == 200
    assert runs.get_json()["total"] == 1
    assert runs.get_json()["items"][0]["id"] == run1_id
    assert runs.get_json()["items"][0]["inputs"] is None

    logs = inner_v1_p3_client.post(
        "/inner/api/v1/workflow-app-logs:search",
        json={"workflow_run_id_in": [run1_id], "created_from_in": ["service-api"]},
        headers=HEADERS,
    )
    assert logs.status_code == 200
    assert len(logs.get_json()["items"]) == 1

    # AppModelConfigs: default omits configs/agent_mode.
    amc_resp = inner_v1_p3_client.post(
        "/inner/api/v1/app-model-configs:search",
        json={"app_id": app_id, "agent_mode_contains": "tool-xyz"},
        headers=HEADERS,
    )
    assert amc_resp.status_code == 200
    assert amc_resp.get_json()["items"][0]["id"] == amc_id
    assert amc_resp.get_json()["items"][0]["configs"] is None
    assert amc_resp.get_json()["items"][0]["agent_mode"] is None

    # Messages search (including effective_error and actor_id_in).
    msgs = inner_v1_p3_client.post(
        "/inner/api/v1/messages:search",
        json={
            "app_id_in": [app_id],
            "workflow_run_id_in": [run1_id],
            "effective_error": False,
            "actor_id_in": [user_id],
            "include_count": True,
        },
        headers=HEADERS,
    )
    assert msgs.status_code == 200
    assert msgs.get_json()["total"] == 1
    assert msgs.get_json()["items"][0]["id"] == msg1_id

    # Workflow graph_contains_any + workflow-runs invocation_source_in pushdown.
    wf_any = inner_v1_p3_client.post(
        "/inner/api/v1/workflows:search",
        json={"tenant_id": tenant_id, "version_neq": "draft", "graph_contains_any": ["missing", "cred-abc"]},
        headers=HEADERS,
    )
    assert wf_any.status_code == 200
    assert [i["id"] for i in wf_any.get_json()["items"]] == [wf_pub_id]

    runs_inv = inner_v1_p3_client.post(
        "/inner/api/v1/workflow-runs:search",
        json={
            "tenant_id_in": [tenant_id],
            "triggered_from_in": ["app-run"],
            "invocation_source_in": ["service-api"],
            "include_count": True,
        },
        headers=HEADERS,
    )
    assert runs_inv.status_code == 200
    assert runs_inv.get_json()["total"] == 1
