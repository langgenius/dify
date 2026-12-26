from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from core.tools.tool_manager import ToolManager
from domain.workflow.retry_history import (
    RETRY_HISTORY_PROCESS_DATA_KEY,
    WorkflowNodeProcessDataPayload,
    WorkflowNodeRetryAttemptPayload,
    read_retry_history,
)
from enums.creator import CreatorUserRole
from fields.workflow_run_fields import WorkflowRunNodeExecutionListResponse
from graphon.enums import WorkflowNodeExecutionStatus
from models.account import Account
from models.workflow import WorkflowNodeExecutionModel, WorkflowNodeExecutionTriggeredFrom
from services.workflow_node_execution_trace_service import assemble_workflow_node_execution_traces


def _retry_attempt(
    retry_index: int,
    *,
    error: str | None = None,
    outputs: dict[str, JsonValue] | None = None,
) -> WorkflowNodeRetryAttemptPayload:
    """Build one persisted retry attempt; ``None`` keeps the attempt's own value."""
    return {
        "retry_index": retry_index,
        "inputs": {"attempt": retry_index},
        "process_data": {"request": f"attempt-{retry_index}"},
        "outputs": {"status_code": 500, "body": f"failure-{retry_index}"} if outputs is None else outputs,
        "error": f"attempt {retry_index} failed" if error is None else error,
        "elapsed_time": float(retry_index),
        "execution_metadata": {},
        "created_at": 1_700_000_000 + retry_index,
        "finished_at": 1_700_000_010 + retry_index,
    }


def _execution(process_data: WorkflowNodeProcessDataPayload | Mapping[str, JsonValue]) -> WorkflowNodeExecutionModel:
    execution = WorkflowNodeExecutionModel(
        id="exec-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id="run-1",
        index=3,
        predecessor_node_id="previous-node",
        node_execution_id="node-execution-1",
        node_id="node-1",
        node_type="http-request",
        title="HTTP Request",
        agent_workspace_binding_id=None,
        inputs=json.dumps({"attempt": 3}),
        process_data=json.dumps(process_data),
        outputs=json.dumps({"status_code": 200, "body": "ok"}),
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        error=None,
        elapsed_time=3.5,
        execution_metadata=json.dumps({"iteration_id": "iteration-1"}),
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=datetime(2023, 11, 14, 0, 0, 4, tzinfo=UTC),
    )
    execution.created_at = datetime(2023, 11, 14, tzinfo=UTC)
    return execution


def _repository(
    full_process_data: WorkflowNodeProcessDataPayload | Mapping[str, JsonValue] | None,
) -> MagicMock:
    repository = MagicMock()
    repository.load_full_process_data.return_value = full_process_data
    return repository


def test_assemble_expands_retry_history_before_terminal_trace(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {
        "request": "successful-attempt",
        RETRY_HISTORY_PROCESS_DATA_KEY: [_retry_attempt(2), _retry_attempt(1)],
    }
    execution = _execution(process_data)
    repository = _repository(process_data)

    traces = assemble_workflow_node_execution_traces([execution], repository, session=sqlite_session)

    assert [trace.id for trace in traces] == ["exec-1:retry:1", "exec-1:retry:2", "exec-1"]
    assert [trace.status for trace in traces] == ["retry", "retry", "succeeded"]
    assert traces[0].retry_index == 1
    assert traces[0].outputs == {"status_code": 500, "body": "failure-1"}
    assert traces[0].execution_metadata == {"iteration_id": "iteration-1"}
    terminal_process_data = traces[-1].process_data
    assert terminal_process_data is not None
    assert RETRY_HISTORY_PROCESS_DATA_KEY not in terminal_process_data
    for trace in traces:
        assert trace.tenant_id == "tenant-1"
        assert trace.app_id == "app-1"
        assert trace.workflow_id == "workflow-1"
        assert trace.triggered_from == "workflow-run"
        assert trace.workflow_run_id == "run-1"
        assert trace.node_execution_id == "node-execution-1"
        assert trace.created_by == "account-1"
    repository.load_full_process_data.assert_called_once_with(execution)


def test_assemble_keeps_old_execution_without_retry_history(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {"request": "terminal"}
    execution = _execution(process_data)

    traces = assemble_workflow_node_execution_traces([execution], _repository(process_data), session=sqlite_session)

    assert len(traces) == 1
    assert traces[0].id == "exec-1"
    assert traces[0].process_data == process_data


def test_assemble_skips_malformed_and_duplicate_retry_attempts(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {
        # History entries are untrusted JSON, so a stale entry keeps its raw shape.
        RETRY_HISTORY_PROCESS_DATA_KEY: [
            _retry_attempt(2),
            {"retry_index": 0},
            _retry_attempt(1),
            _retry_attempt(1, error="duplicate"),
        ]
    }

    traces = assemble_workflow_node_execution_traces(
        [_execution(process_data)], _repository(process_data), session=sqlite_session
    )

    assert [trace.retry_index for trace in traces[:-1]] == [1, 2]
    assert traces[0].error == "attempt 1 failed"


def test_read_retry_history_returns_empty_list_for_non_list_history_value() -> None:
    corrupt_string: dict[str, JsonValue] = {
        "request": "terminal",
        RETRY_HISTORY_PROCESS_DATA_KEY: "corrupt",
    }
    corrupt_number: dict[str, JsonValue] = {
        RETRY_HISTORY_PROCESS_DATA_KEY: 123,
    }

    assert read_retry_history(corrupt_string) == []
    assert read_retry_history(corrupt_number) == []


def test_assemble_skips_non_list_retry_history_and_keeps_terminal_trace(
    sqlite_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    process_data: dict[str, JsonValue] = {
        "request": "terminal",
        RETRY_HISTORY_PROCESS_DATA_KEY: "corrupt",
    }
    execution = _execution(process_data)

    with caplog.at_level(logging.WARNING, logger="services.workflow_node_execution_trace_service"):
        traces = assemble_workflow_node_execution_traces([execution], _repository(process_data), session=sqlite_session)

    assert [trace.id for trace in traces] == ["exec-1"]
    assert traces[0].status == "succeeded"
    assert traces[0].retry_index is None
    assert traces[0].process_data == {"request": "terminal"}
    assert "Skipping retry history with a malformed history key for workflow run run-1 node execution exec-1" in (
        caplog.text
    )


def test_assemble_truncates_retry_attempt_fields(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {
        RETRY_HISTORY_PROCESS_DATA_KEY: [_retry_attempt(1, outputs={"body": "x" * 2_000_000})]
    }

    traces = assemble_workflow_node_execution_traces(
        [_execution(process_data)], _repository(process_data), session=sqlite_session
    )

    assert traces[0].outputs_truncated is True
    assert traces[-1].id == "exec-1"


def test_assemble_falls_back_to_inline_process_data_when_loader_fails(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {RETRY_HISTORY_PROCESS_DATA_KEY: [_retry_attempt(1)]}
    execution = _execution(process_data)
    repository = _repository(None)
    repository.load_full_process_data.side_effect = OSError("storage unavailable")

    traces = assemble_workflow_node_execution_traces([execution], repository, session=sqlite_session)

    assert [trace.id for trace in traces] == ["exec-1:retry:1", "exec-1"]


def test_virtual_trace_validates_through_node_execution_response(sqlite_session: Session) -> None:
    process_data: WorkflowNodeProcessDataPayload = {RETRY_HISTORY_PROCESS_DATA_KEY: [_retry_attempt(1)]}
    traces = assemble_workflow_node_execution_traces(
        [_execution(process_data)], _repository(process_data), session=sqlite_session
    )

    response = WorkflowRunNodeExecutionListResponse.model_validate({"data": traces}, from_attributes=True)

    assert response.data[0].retry_index == 1
    assert response.model_dump(mode="json")["data"][0]["retry_index"] == 1


def test_traces_serialize_creator_after_the_assembly_session_closes(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = Account(name="Alice", email="alice@example.com")
    account.id = "account-1"
    with sqlite_session_factory.begin() as session:
        session.add(account)
    process_data: WorkflowNodeProcessDataPayload = {RETRY_HISTORY_PROCESS_DATA_KEY: [_retry_attempt(1)]}

    with sqlite_session_factory() as session:
        traces = assemble_workflow_node_execution_traces(
            [_execution(process_data)], _repository(process_data), session=session
        )

    response = WorkflowRunNodeExecutionListResponse.model_validate({"data": traces}, from_attributes=True)

    assert [item["created_by_account"] for item in response.model_dump(mode="json")["data"]] == [
        {"id": "account-1", "name": "Alice", "email": "alice@example.com"},
        {"id": "account-1", "name": "Alice", "email": "alice@example.com"},
    ]


def test_plugin_icons_resolve_before_creator_reads(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    first = _execution({})
    tool = _execution({})
    tool.node_type = "tool"
    tool.execution_metadata = json.dumps({"tool_info": {"provider_id": "example", "provider_type": "plugin"}})

    def plugin_icon(**_kwargs: object) -> str:
        assert not sqlite_session.in_transaction()
        return "example-icon"

    monkeypatch.setattr(ToolManager, "get_tool_icon", plugin_icon)
    traces = assemble_workflow_node_execution_traces([first, tool], _repository({}), session=sqlite_session)
    assert traces[1].extras == {"icon": "example-icon"}
