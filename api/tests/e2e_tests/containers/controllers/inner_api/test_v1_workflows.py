from __future__ import annotations

from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from configs import dify_config
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.enums import (
    ConversationFromSource,
    ConversationStatus,
    InvokeFrom,
    MessageStatus,
    WorkflowRunTriggeredFrom,
)
from models.model import App, AppMode, AppModelConfig, Conversation, DifySetup, Message
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowAppLog, WorkflowAppLogCreatedFrom, WorkflowRun, WorkflowType

INNER_KEY = "container-inner-v1-p3-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


def _enable_inner_api(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    db_session.add(DifySetup(version="inner-v1-p3-integration-test", instance_id=str(uuid4())))
    db_session.commit()
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)


def test_inner_v1_workflows_runs_logs_configs_and_messages_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)
    tenant_id = str(uuid4())
    user_id = str(uuid4())

    app = App(tenant_id=tenant_id, name="WF App", mode=AppMode.WORKFLOW, enable_site=True, enable_api=True)
    db_session_with_containers.add(app)
    db_session_with_containers.flush()

    wf1 = Workflow(
        tenant_id=tenant_id,
        app_id=app.id,
        type=WorkflowType.WORKFLOW,
        version="2026-01-01",
        version_number=1,
        marked_name="v1",
        graph='{"nodes":[{"plugin":"plugin-1"}]}',
        _features="{}",
        created_by=user_id,
    )
    wf2 = Workflow(
        tenant_id=tenant_id,
        app_id=app.id,
        type=WorkflowType.WORKFLOW,
        version="2026-02-01",
        version_number=2,
        marked_name="v2",
        graph='{"nodes":[{"plugin":"plugin-2"}]}',
        _features="{}",
        created_by=user_id,
    )
    wtp = WorkflowToolProvider(
        name="pg-wf-tool",
        label="PG Tool",
        icon="icon",
        app_id=app.id,
        version="2026-02-01",
        user_id=user_id,
        tenant_id=tenant_id,
        description="desc",
        parameter_configuration="[]",
    )
    amc = AppModelConfig(
        app_id=app.id,
        provider="openai",
        model_id="gpt-4o",
        configs={"temperature": 0.2},
        agent_mode='{"enabled":true,"tools":["tool-pg"]}',
    )
    conv = Conversation(
        app_id=app.id,
        mode=AppMode.ADVANCED_CHAT,
        name="pg-conv",
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=user_id,
    )
    db_session_with_containers.add_all([wf1, wf2, wtp, amc, conv])
    db_session_with_containers.flush()

    run1 = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app.id,
        workflow_id=wf1.id,
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="2026-01-01",
        status=WorkflowExecutionStatus.SUCCEEDED,
        inputs='{"a":1}',
        outputs='{"b":2}',
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user_id,
    )
    run2 = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app.id,
        workflow_id=wf2.id,
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="2026-02-01",
        status=WorkflowExecutionStatus.FAILED,
        error="boom",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user_id,
    )
    db_session_with_containers.add_all([run1, run2])
    db_session_with_containers.flush()

    log1 = WorkflowAppLog(
        tenant_id=tenant_id,
        app_id=app.id,
        workflow_id=wf1.id,
        workflow_run_id=run1.id,
        created_from=WorkflowAppLogCreatedFrom.WEB_APP,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user_id,
    )
    msg1 = Message(
        app_id=app.id,
        conversation_id=conv.id,
        workflow_run_id=run1.id,
        app_mode=AppMode.ADVANCED_CHAT,
        invoke_from=InvokeFrom.WEB_APP,
        status=MessageStatus.NORMAL,
        query="q",
        message={},
        answer="a",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=user_id,
    )
    msg2 = Message(
        app_id=app.id,
        conversation_id=conv.id,
        workflow_run_id=None,
        app_mode=AppMode.CHAT,
        invoke_from=InvokeFrom.SERVICE_API,
        status=MessageStatus.ERROR,
        error="err",
        query="q2",
        message={},
        answer="",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=user_id,
    )
    db_session_with_containers.add_all([log1, msg1, msg2])
    db_session_with_containers.commit()

    # Workflows search with version_gt.
    newer = test_client_with_containers.post(
        "/inner/api/v1/workflows:search",
        json={"app_id_in": [app.id], "version_gt": "2026-01-01", "version_neq": "draft"},
        headers=HEADERS,
    )
    assert newer.status_code == 200
    assert [i["id"] for i in newer.get_json()["items"]] == [wf2.id]

    # Keyset pagination on workflow-runs.
    page1 = test_client_with_containers.post(
        "/inner/api/v1/workflow-runs:search",
        json={"tenant_id_in": [tenant_id], "limit": 1, "include_count": True, "sort_order": "asc"},
        headers=HEADERS,
    )
    assert page1.status_code == 200
    p1_body = page1.get_json()
    assert p1_body["total"] == 2
    assert len(p1_body["items"]) == 1
    first_item = p1_body["items"][0]

    page2 = test_client_with_containers.post(
        "/inner/api/v1/workflow-runs:search",
        json={
            "tenant_id_in": [tenant_id],
            "limit": 1,
            "sort_order": "asc",
            "cursor_created_at": p1_body["next_cursor_created_at"],
            "cursor_id": p1_body["next_cursor_id"],
        },
        headers=HEADERS,
    )
    assert page2.status_code == 200
    assert len(page2.get_json()["items"]) == 1
    assert page2.get_json()["items"][0]["id"] != first_item["id"]

    # App logs & tool workflow provider.
    logs = test_client_with_containers.post(
        "/inner/api/v1/workflow-app-logs:search",
        json={"workflow_run_id_in": [run1.id]},
        headers=HEADERS,
    )
    assert logs.status_code == 200
    assert [i["id"] for i in logs.get_json()["items"]] == [log1.id]

    wtp_resp = test_client_with_containers.get(
        f"/inner/api/v1/tool-workflow-providers/{wtp.id}?tenant_id={tenant_id}",
        headers=HEADERS,
    )
    assert wtp_resp.status_code == 200
    assert wtp_resp.get_json()["name"] == "pg-wf-tool"

    # AppModelConfig search with include_configs=True.
    amc_resp = test_client_with_containers.post(
        "/inner/api/v1/app-model-configs:search",
        json={"app_id": app.id, "include_configs": True, "include_agent_mode": True},
        headers=HEADERS,
    )
    assert amc_resp.status_code == 200
    assert amc_resp.get_json()["items"][0]["configs"] == {"temperature": 0.2}
    assert "tool-pg" in amc_resp.get_json()["items"][0]["agent_mode"]

    # Messages search with workflow_run_id_is_null + has_error.
    err_msgs = test_client_with_containers.post(
        "/inner/api/v1/messages:search",
        json={"app_id_in": [app.id], "workflow_run_id_is_null": True, "has_error": True, "include_count": True},
        headers=HEADERS,
    )
    assert err_msgs.status_code == 200
    assert err_msgs.get_json()["total"] == 1
    assert [i["id"] for i in err_msgs.get_json()["items"]] == [msg2.id]
