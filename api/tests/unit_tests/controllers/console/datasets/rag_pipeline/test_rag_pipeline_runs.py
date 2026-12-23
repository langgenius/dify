"""Exercise run history, debugging and cancellation through Console admission."""

from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.account import Account
from models.dataset import Pipeline
from models.enums import WorkflowRunTriggeredFrom
from models.model import AppMode
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from services.app_task_service import AppTaskControlService

from .conftest import ACTOR, BASE, DATASET, PIPELINE, TENANT


def test_history_returns_only_runs_and_node_outputs_for_the_admitted_pipeline(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    history = BASE + "/workflow-runs"
    draft = BASE + "/workflows/draft"
    last = draft + "/nodes/start/last-run"
    assert client.get(last).status_code == 404
    assert client.post(draft, json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    workflow_id = client.get(draft).get_json()["id"]
    assert client.get(last).status_code == 404
    runs = [
        WorkflowRun(
            app_id=app_id,
            tenant_id=TENANT,
            workflow_id=workflow_id,
            type=WorkflowType.RAG_PIPELINE,
            version="draft",
            inputs="{}",
            graph="{}",
            triggered_from=WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=ACTOR,
            status=WorkflowExecutionStatus.SUCCEEDED,
        )
        for app_id in (PIPELINE, str(uuid4()))
    ]
    owned, foreign = runs
    trace = WorkflowNodeExecutionModel(
        tenant_id=TENANT,
        app_id=PIPELINE,
        workflow_id=workflow_id,
        workflow_run_id=owned.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        node_id="start",
        node_execution_id=str(uuid4()),
        node_type="start",
        title="Start",
        index=1,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=ACTOR,
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        outputs='{"text":"saved output"}',
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([*runs, trace])
    assert [run["id"] for run in client.get(history).get_json()["data"]] == [owned.id]
    detail = client.get(f"{history}/{owned.id}").get_json()
    assert detail["id"] == owned.id
    assert detail["created_by_account"]["id"] == ACTOR
    [execution] = client.get(f"{history}/{owned.id}/node-executions").get_json()["data"]
    assert execution["id"] == trace.id
    assert execution["outputs"] == {"text": "saved output"}
    assert client.get(last).get_json()["id"] == trace.id
    assert client.get(f"{history}/{foreign.id}").status_code == 404
    assert client.get(f"{history}/{foreign.id}/node-executions").get_json() == {"data": []}


@pytest.mark.parametrize(
    ("version", "message"), [("draft", "Workflow not initialized"), ("published", "Workflow not published")]
)
def test_run_reports_the_missing_workflow_version(client: FlaskClient, version: str, message: str) -> None:
    response = client.post(
        f"{BASE}/workflows/{version}/run",
        json={"inputs": {}, "datasource_type": "local_file", "datasource_info_list": [], "start_node_id": "start"},
    )
    assert response.status_code == 400
    assert response.get_json()["code"] == "invalid_param"
    assert response.get_json()["message"] == message


@pytest.mark.parametrize("kind", ["loop", "iteration"])
def test_container_debug_uses_the_draft_after_publication(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    draft = BASE + "/workflows/draft"
    assert client.post(draft, json={"graph": {"nodes": [], "edges": []}}).status_code == 200
    draft_id = client.get(draft).get_json()["id"]
    assert client.post(BASE + "/workflows/publish").status_code == 200

    def generate(
        _generator: PipelineGenerator,
        *,
        dataset_id: str,
        loop: bool,
        pipeline: Pipeline,
        workflow: Workflow,
        node_id: str,
        user: Account,
        args: dict[str, object],
        streaming: bool,
        session: Session,
    ) -> dict[str, object]:
        assert (pipeline.id, workflow.id, user.id, node_id) == (PIPELINE, draft_id, ACTOR, "container")
        assert dataset_id == DATASET
        assert loop == (kind == "loop")
        assert streaming
        assert workflow in session
        return {"inputs": args["inputs"]}

    monkeypatch.setattr(PipelineGenerator, "generate_container", generate)
    response = client.post(f"{draft}/{kind}/nodes/container/run", json={"inputs": {"index": 2}})
    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"inputs": {"index": 2}}


def test_stop_requires_the_current_actor_to_own_the_pipeline_task(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = str(uuid4())

    def stop(
        _tasks: AppTaskControlService,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        app_mode: AppMode,
        owner: tuple[CreatorUserRole, str] | None,
    ) -> bool:
        assert (tenant_id, app_id, app_mode, owner) == (
            TENANT,
            PIPELINE,
            "rag-pipeline",
            (CreatorUserRole.ACCOUNT, ACTOR),
        )
        return task_id == task

    monkeypatch.setattr(AppTaskControlService, "stop_workflow_task", stop)
    endpoint = BASE + "/workflow-runs/tasks"
    assert client.post(f"{endpoint}/{task}/stop").get_json() == {"result": "success"}
    assert client.post(f"{endpoint}/{uuid4()}/stop").status_code == 404


def test_node_debug_and_variable_inspector_persist_the_result_shown_in_last_run(client: FlaskClient) -> None:
    draft = BASE + "/workflows/draft"
    assert (
        client.post(
            draft,
            json={
                "graph": {
                    "nodes": [{"id": "start", "data": {"type": "start", "title": "Start", "variables": []}}],
                    "edges": [],
                }
            },
        ).status_code
        == 200
    )
    node = draft + "/nodes/start"
    debug = client.post(node + "/run", json={"inputs": {}})
    assert debug.status_code == 200, debug.get_json()
    result = debug.get_json()
    assert (result["node_id"], result["status"]) == ("start", "succeeded")
    assert client.get(node + "/last-run").get_json()["id"] == result["id"]
    inspected = client.post(
        draft + "/datasource/variables-inspect",
        json={
            "start_node_id": "start",
            "start_node_title": "Start",
            "datasource_type": "local_file",
            "datasource_info": {},
        },
    )
    assert inspected.status_code == 200, inspected.get_json()
    assert inspected.get_json()["id"] != result["id"]
    assert client.get(node + "/last-run").get_json()["id"] == inspected.get_json()["id"]
