import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.advanced_chat.generate_response_converter import AdvancedChatAppGenerateResponseConverter
from core.app.apps.common import workflow_response_converter
from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
from core.app.apps.workflow.app_runner import WorkflowAppRunner
from core.app.apps.workflow.generate_response_converter import WorkflowAppGenerateResponseConverter
from core.app.entities.agent_strategy import AgentStrategyInfo
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.entities.queue_entities import (
    NodeExecutionSnapshot,
    QueueAgentLogEvent,
    QueueHumanInputFormFilledEvent,
    QueueHumanInputFormTimeoutEvent,
    QueueIterationCompletedEvent,
    QueueIterationStartEvent,
    QueueLoopCompletedEvent,
    QueueLoopStartEvent,
    QueueNodeExceptionEvent,
    QueueNodeFailedEvent,
    QueueNodeRetryEvent,
    QueueNodeStartedEvent,
    QueueNodeSucceededEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowStartedEvent,
)
from core.app.entities.task_entities import (
    ChatbotAppStreamResponse,
    HumanInputRequiredResponse,
    NodeFinishStreamResponse,
    NodeRetryStreamResponse,
    WorkflowAppStreamResponse,
    WorkflowPauseStreamResponse,
)
from core.workflow.nodes.human_input.entities import (
    ParagraphInputConfig,
    SelectInputConfig,
    StringListSource,
    UserActionConfig,
)
from core.workflow.nodes.human_input.enums import ValueSourceType
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from core.workflow.system_variables import build_system_variables
from graphon.engine_events import GraphRunPausedEvent
from graphon.entities import WorkflowStartReason
from graphon.entities.pause_reason import HitlRequired
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.file import FILE_MODEL_IDENTITY, File, FileTransferMethod, FileType
from graphon.node_events import NodeRunResult
from graphon.runtime import RuntimeState, VariablePool
from graphon.variables import SecretSegment, SecretVariable, SegmentGroup
from graphon.variables.segments import ArrayFileSegment, FileSegment, StringSegment
from libs.datetime_utils import naive_utc_now
from models import Account
from models.human_input import HumanInputForm, HumanInputFormRecipient, RecipientType
from models.model import AppMode
from models.workflow import Workflow, WorkflowNodeExecutionModel, WorkflowType
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

_QUEUE_WORKFLOW_STARTED_ADAPTER: TypeAdapter[QueueWorkflowStartedEvent] = TypeAdapter(QueueWorkflowStartedEvent)


def _file(file_id: str) -> File:
    return File(
        file_id=file_id,
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        related_id="related_123",
        filename=f"{file_id}.txt",
        extension=".txt",
        mime_type="text/plain",
        size=1024,
        storage_key="storage_key_123",
    )


def _file_dict(file_id: str) -> dict[str, str | int]:
    return {
        "dify_model_identity": FILE_MODEL_IDENTITY,
        "id": file_id,
        "tenant_id": "test_tenant",
        "type": "document",
        "transfer_method": "local_file",
        "related_id": "related_456",
        "filename": f"{file_id}.txt",
        "extension": ".txt",
        "mime_type": "text/plain",
        "size": 2048,
        "url": "http://example.com/file.txt",
    }


class TestFetchFilesFromVariableValue:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(None, id="none"),
            pytest.param({}, id="empty-dict"),
            pytest.param([], id="empty-list"),
            pytest.param(ArrayFileSegment(value=[]), id="empty-file-array"),
            pytest.param(StringSegment(value="text"), id="non-file-segment"),
            pytest.param([42, "string", None], id="list-of-scalars"),
            pytest.param([[_file_dict("nested_file"), ["inner_list"]], {"nested": "dict"}], id="nested-list"),
            pytest.param(
                {"dify_model_identity": "wrong_identity", "id": "invalid_file", "filename": "test.txt"},
                id="dict-with-wrong-identity",
            ),
            pytest.param({"id": "no_identity_file", "filename": "test.txt"}, id="dict-without-identity"),
            pytest.param({"file_key": _file("dict_obj_file")}, id="file-inside-dict"),
        ],
    )
    def test_values_without_a_direct_file_return_nothing(self, value):
        assert WorkflowResponseConverter._fetch_files_from_variable_value(value) == []

    @pytest.mark.parametrize(
        ("value", "expected_ids"),
        [
            pytest.param(_file("file_obj"), ["file_obj"], id="file"),
            pytest.param(ArrayFileSegment(value=[_file("array_file_1")]), ["array_file_1"], id="one-file-array"),
            pytest.param(
                ArrayFileSegment(value=[_file("array_file_1"), _file("array_file_2")]),
                ["array_file_1", "array_file_2"],
                id="two-file-array",
            ),
            pytest.param(
                [_file_dict("list_file_1"), _file_dict("list_file_2")],
                ["list_file_1", "list_file_2"],
                id="list-of-file-dicts",
            ),
            pytest.param([_file("list_obj_1"), _file("list_obj_2")], ["list_obj_1", "list_obj_2"], id="list-of-files"),
            pytest.param(
                [_file_dict("mixed_file"), {"not_a_file": "value"}, "string_item", 123],
                ["mixed_file"],
                id="one-file-among-other-items",
            ),
            pytest.param(
                [
                    _file_dict("complex_file"),
                    _file("complex_obj"),
                    {"not_file": "data", "nested": {"deep": "value"}},
                    [_file_dict("nested_file")],
                    "string",
                    None,
                    42,
                ],
                ["complex_file", "complex_obj"],
                id="mixed-files-among-other-items",
            ),
        ],
    )
    def test_files_are_returned_in_order(self, value, expected_ids):
        result = WorkflowResponseConverter._fetch_files_from_variable_value(value)

        assert [file["id"] for file in result] == expected_ids
        assert all(isinstance(file, dict) for file in result)

    def test_file_dict_is_returned_unchanged(self):
        result = WorkflowResponseConverter._fetch_files_from_variable_value(_file_dict("type_test_file"))

        assert result == [_file_dict("type_test_file")]

    def test_file_segment_preserves_file_properties(self):
        result = WorkflowResponseConverter._fetch_files_from_variable_value(FileSegment(value=_file("property_test")))

        assert len(result) == 1
        file_dict = result[0]
        assert isinstance(file_dict, dict)
        assert file_dict["dify_model_identity"] == FILE_MODEL_IDENTITY
        assert file_dict["id"] == "property_test"
        assert "tenant_id" not in file_dict
        assert file_dict["type"] == "document"
        assert file_dict["transfer_method"] == "local_file"
        assert file_dict["filename"] == "property_test.txt"
        assert file_dict["extension"] == ".txt"
        assert file_dict["mime_type"] == "text/plain"
        assert file_dict["size"] == 1024


def _workflow_response_converter_human_input_build_converter() -> WorkflowResponseConverter:
    system_variables = build_system_variables(
        files=[],
        user_id="user-1",
        app_id="app-1",
        workflow_id="wf-1",
        workflow_execution_id="run-1",
    )
    app_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        task_id="task-1",
        app_config=WorkflowUIBasedAppConfig(
            app_id="app-1", tenant_id="tenant-1", workflow_id="wf-1", app_mode=AppMode.WORKFLOW
        ),
        invoke_from=InvokeFrom.EXPLORE,
        files=[],
        inputs={},
        workflow_execution_id="run-1",
        call_depth=0,
        user_id="user-1",
        stream=True,
    )
    account = Account(name="tester", email="tester@example.com")
    account.id = "acc-1"
    return WorkflowResponseConverter(
        application_generate_entity=app_entity,
        user=account,
        system_variables=system_variables,
    )


class TestWorkflowResponseConverterHumanInputCases:
    @staticmethod
    @pytest.mark.parametrize(
        ("submitted_fields", "expected_submitted_data"),
        [
            pytest.param({}, None, id="without-submitted-data"),
            pytest.param(
                {
                    "submitted_data": {
                        "decision": StringSegment(value="approve"),
                        "comment": StringSegment(value="looks good"),
                    }
                },
                {"decision": "approve", "comment": "looks good"},
                id="with-submitted-data",
            ),
        ],
    )
    def test_human_input_form_filled_stream_response(submitted_fields, expected_submitted_data) -> None:
        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1",
            workflow_run_id="run-1",
            workflow_id="wf-1",
            reason=WorkflowStartReason.INITIAL,
        )

        queue_event = QueueHumanInputFormFilledEvent(
            form_id="form-1",
            node_id="node-1",
            node_type="human-input",
            node_title="Human Input",
            rendered_content="# Title\nvalue",
            action_id="approve",
            action_text="Approve",
            **submitted_fields,
        )

        resp = converter.human_input_form_filled_to_stream_response(event=queue_event, task_id="task-1")

        assert resp.task_id == "task-1"
        assert resp.workflow_run_id == "run-1"
        assert resp.data.model_dump() == {
            "form_id": "form-1",
            "node_id": "node-1",
            "node_title": "Human Input",
            "rendered_content": "# Title\nvalue",
            "action_id": "approve",
            "action_text": "Approve",
            "submitted_data": expected_submitted_data,
        }

    @staticmethod
    def test_human_input_form_timeout_stream_response_contains_timeout_metadata() -> None:
        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1",
            workflow_run_id="run-1",
            workflow_id="wf-1",
            reason=WorkflowStartReason.INITIAL,
        )

        queue_event = QueueHumanInputFormTimeoutEvent(
            form_id="form-1",
            node_id="node-1",
            node_type="human-input",
            node_title="Human Input",
            expiration_time=datetime(2025, 1, 1, tzinfo=UTC),
        )

        resp = converter.human_input_form_timeout_to_stream_response(event=queue_event, task_id="task-1")

        assert resp.workflow_run_id == "run-1"
        assert resp.data.form_id == "form-1"
        assert resp.data.node_id == "node-1"
        assert resp.data.node_title == "Human Input"
        assert resp.data.expiration_time == 1735689600


class TestWorkflowResponseConverterResumptionCases:
    @staticmethod
    @pytest.mark.parametrize("reason", [WorkflowStartReason.INITIAL, WorkflowStartReason.RESUMPTION])
    def test_workflow_start_stream_response_carries_reason(reason: WorkflowStartReason) -> None:
        converter = _workflow_response_converter_human_input_build_converter()
        resp = converter.workflow_start_to_stream_response(
            task_id="task-1", workflow_run_id="run-1", workflow_id="wf-1", reason=reason
        )
        assert resp.data.reason is reason

    @staticmethod
    def test_node_start_preserves_the_allocated_index_when_events_arrive_out_of_order():
        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1", workflow_run_id="run-1", workflow_id="wf-1", reason=WorkflowStartReason.INITIAL
        )
        for index in (7, 3):
            response = converter.workflow_node_start_to_stream_response(
                task_id="task-1",
                event=QueueNodeStartedEvent(
                    node_execution_id=f"execution-{index}",
                    node_id=f"node-{index}",
                    node_title="Start",
                    node_type=BuiltinNodeTypes.START,
                    node_run_index=index,
                    start_at=datetime(2026, 9, 7),
                    provider_type="",
                    provider_id="",
                ),
            )
            assert response is not None
            assert response.data.index == index

    @staticmethod
    @pytest.mark.parametrize("provider_type", ["workflow", "builtin"])
    def test_workflow_tool_detail_hint_in_live_and_saved_traces(monkeypatch, provider_type):
        monkeypatch.setattr(workflow_response_converter.ToolManager, "get_tool_icon", lambda **_kwargs: "icon")
        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1", workflow_run_id="run-1", workflow_id="wf-1", reason=WorkflowStartReason.INITIAL
        )
        response = converter.workflow_node_start_to_stream_response(
            task_id="task-1",
            event=QueueNodeStartedEvent(
                node_execution_id="tool-execution",
                node_id="tool",
                node_title="Tool",
                node_type=BuiltinNodeTypes.TOOL,
                start_at=datetime(2026, 9, 7),
                provider_type=provider_type,
                provider_id="provider-1",
            ),
        )
        saved = WorkflowNodeExecutionModel(
            node_type=BuiltinNodeTypes.TOOL,
            execution_metadata=json.dumps({"tool_info": {"provider_type": provider_type, "provider_id": "provider-1"}}),
        )
        assert response is not None
        assert response.data.extras == saved.extras
        assert response.data.extras.get("workflow_tool", False) == (provider_type == "workflow")

    @staticmethod
    @pytest.mark.parametrize("next_node_already_persisted", [False, True])
    def test_resumed_node_metadata_and_sequence(next_node_already_persisted):
        started_at = datetime(2026, 9, 7)
        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1", workflow_run_id="run-1", workflow_id="wf-1", reason=WorkflowStartReason.INITIAL
        )

        def node_start(execution_id, title, node_type, index):
            return QueueNodeStartedEvent(
                node_execution_id=execution_id,
                node_id=execution_id,
                node_run_index=index,
                node_title=title,
                node_type=node_type,
                start_at=started_at,
                provider_type="workflow",
                provider_id="tool-1",
            )

        request = node_start("request", "Request", BuiltinNodeTypes.START, 1)
        tool = node_start("tool", "Approval tool", BuiltinNodeTypes.TOOL, 2)
        for index, event in enumerate((request, tool), start=1):
            response = converter.workflow_node_start_to_stream_response(event=event, task_id="task-1")
            assert response is not None
            assert response.data.index == index

        snapshots = [
            NodeExecutionSnapshot(execution_id="request", title="Request", index=1, start_at=started_at),
            NodeExecutionSnapshot(execution_id="tool", title="Approval tool", index=2, start_at=started_at),
        ]
        if next_node_already_persisted:
            snapshots.append(NodeExecutionSnapshot(execution_id="end", title="Result", index=3, start_at=started_at))
        # Resume history survives a JSON serialization boundary.
        queued = _QUEUE_WORKFLOW_STARTED_ADAPTER.validate_json(
            _QUEUE_WORKFLOW_STARTED_ADAPTER.dump_json(
                QueueWorkflowStartedEvent(node_execution_snapshots=tuple(snapshots))
            )
        )

        converter = _workflow_response_converter_human_input_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task-1",
            workflow_run_id="run-1",
            workflow_id="wf-1",
            reason=WorkflowStartReason.RESUMPTION,
            node_execution_snapshots=queued.node_execution_snapshots,
        )
        response = converter.workflow_node_finish_to_stream_response(
            event=QueueNodeSucceededEvent(
                node_execution_id="tool",
                node_id="tool",
                node_type=BuiltinNodeTypes.TOOL,
                start_at=started_at,
                finished_at=started_at + timedelta(seconds=4),
                outputs={"decision": "approve"},
            ),
            task_id="task-1",
        )
        assert response is not None
        assert (response.data.title, response.data.index, response.data.elapsed_time) == ("Approval tool", 2, 4)
        assert response.data.outputs == {"decision": "approve"}

        for index, execution_id in enumerate(("end", "next"), start=3):
            response = converter.workflow_node_start_to_stream_response(
                event=node_start(execution_id, "Result", BuiltinNodeTypes.END, index), task_id="task-1"
            )
            assert response is not None
            assert response.data.index == index


def _build_truncation_converter(invoke_from: InvokeFrom) -> WorkflowResponseConverter:
    entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.END_USER,
        app_config=WorkflowUIBasedAppConfig(
            tenant_id="test-tenant-id", app_id="app", workflow_id="wf-id", app_mode=AppMode.WORKFLOW
        ),
        task_id="task",
        workflow_execution_id="initial-run-id",
        user_id="test-user-id",
        invoke_from=invoke_from,
        inputs={"test_input": "test_value"},
        files=[],
        stream=True,
    )
    user = Account(name="Test User", email="test@example.com")
    user.id = "test-user-id"
    return WorkflowResponseConverter(
        application_generate_entity=entity,
        user=user,
        system_variables=build_system_variables(workflow_id="wf-id", workflow_execution_id="initial-run-id"),
    )


def _build_started_truncation_converter(invoke_from: InvokeFrom) -> WorkflowResponseConverter:
    converter = _build_truncation_converter(invoke_from)
    converter.workflow_start_to_stream_response(
        task_id="bootstrap",
        workflow_run_id="run-id",
        workflow_id="wf-id",
        reason=WorkflowStartReason.INITIAL,
    )
    return converter


def _node_started_event() -> QueueNodeStartedEvent:
    return QueueNodeStartedEvent(
        node_execution_id="node-exec-1",
        node_id="test-node-id",
        node_title="Test Node",
        node_type=BuiltinNodeTypes.CODE,
        start_at=naive_utc_now(),
        provider_type="built-in",
        provider_id="code",
    )


def _node_succeeded_event(
    *,
    inputs: Mapping[str, object] | None = None,
    process_data: Mapping[str, object] | None = None,
    outputs: Mapping[str, object] | None = None,
    execution_metadata: Mapping[WorkflowNodeExecutionMetadataKey, object] | None = None,
) -> QueueNodeSucceededEvent:
    return QueueNodeSucceededEvent(
        node_execution_id="node-exec-1",
        node_id="test-node-id",
        node_type=BuiltinNodeTypes.CODE,
        start_at=naive_utc_now(),
        inputs=inputs or {},
        process_data=process_data or {},
        outputs=outputs or {},
        execution_metadata=execution_metadata,
    )


def _node_retry_event(
    *, inputs: Mapping[str, object], process_data: Mapping[str, object], outputs: Mapping[str, object]
) -> QueueNodeRetryEvent:
    return QueueNodeRetryEvent(
        node_execution_id="node-exec-1",
        node_id="test-node-id",
        node_title="test code",
        node_type=BuiltinNodeTypes.CODE,
        start_at=naive_utc_now(),
        provider_type="built-in",
        provider_id="code",
        error="oops",
        retry_index=1,
        inputs=inputs,
        process_data=process_data,
        outputs=outputs,
    )


class TestWorkflowResponseConverterTruncation:
    """The default truncator keeps the first 1000 items of each list."""

    @pytest.mark.parametrize("is_retry", [False, True], ids=["finish", "retry"])
    @pytest.mark.parametrize("large_field", [None, "inputs", "process_data", "outputs"])
    def test_node_response_truncates_and_flags_each_field_separately(self, is_retry: bool, large_field: str | None):
        values: dict[str, dict[str, object]] = {
            "inputs": {"small": "inputs"},
            "process_data": {"small": "process data"},
            "outputs": {"small": "outputs"},
        }
        expected = {field: dict(value) for field, value in values.items()}
        if large_field is not None:
            values[large_field] = {"large_field": ["x"] * 2000, "metadata": "info"}
            expected[large_field] = {"large_field": ["x"] * 1000, "metadata": "info"}
        converter = _build_started_truncation_converter(InvokeFrom.WEB_APP)
        converter.workflow_node_start_to_stream_response(event=_node_started_event(), task_id="test-task-id")

        if is_retry:
            response = converter.workflow_node_retry_to_stream_response(
                event=_node_retry_event(
                    inputs=values["inputs"], process_data=values["process_data"], outputs=values["outputs"]
                ),
                task_id="test-task-id",
            )
        else:
            response = converter.workflow_node_finish_to_stream_response(
                event=_node_succeeded_event(
                    inputs=values["inputs"], process_data=values["process_data"], outputs=values["outputs"]
                ),
                task_id="test-task-id",
            )

        assert response is not None
        data = response.data
        assert {"inputs": data.inputs, "process_data": data.process_data, "outputs": data.outputs} == expected
        assert data.inputs_truncated is (large_field == "inputs")
        assert data.process_data_truncated is (large_field == "process_data")
        assert data.outputs_truncated is (large_field == "outputs")

    @pytest.mark.parametrize(
        ("process_data", "expected", "truncated"),
        [
            pytest.param({}, {}, False, id="empty"),
            pytest.param({"small": "data"}, {"small": "data"}, False, id="small"),
            pytest.param({"large_field": ["x"] * 2000}, {"large_field": ["x"] * 1000}, True, id="large"),
        ],
    )
    def test_node_finish_response_with_only_process_data(self, process_data, expected, truncated):
        converter = _build_started_truncation_converter(InvokeFrom.WEB_APP)
        converter.workflow_node_start_to_stream_response(event=_node_started_event(), task_id="test-task-id")

        response = converter.workflow_node_finish_to_stream_response(
            event=_node_succeeded_event(inputs={}, process_data=process_data, outputs={}, execution_metadata={}),
            task_id="test-task-id",
        )

        assert response is not None
        assert response.data.process_data == expected
        assert response.data.process_data_truncated is truncated
        assert response.data.inputs == {}
        assert response.data.inputs_truncated is False
        assert response.data.outputs == {}
        assert response.data.outputs_truncated is False

    def test_workflow_node_finish_response_prefers_event_finished_at(self) -> None:
        """Finished timestamps should come from the event, not delayed queue processing time."""
        # Both times are long past, so using the current time instead would give a far larger duration.
        start_at = datetime(2024, 1, 1, 0, 0, 0)
        finished_at = datetime(2024, 1, 1, 0, 0, 2)
        converter = _build_started_truncation_converter(InvokeFrom.WEB_APP)

        response = converter.workflow_node_finish_to_stream_response(
            event=replace(_node_succeeded_event(), start_at=start_at, finished_at=finished_at),
            task_id="test-task-id",
        )

        assert response is not None
        assert response.data.elapsed_time == 2.0
        assert response.data.finished_at == int(finished_at.timestamp())

    @pytest.mark.parametrize("node_type", [BuiltinNodeTypes.ITERATION, BuiltinNodeTypes.LOOP])
    def test_iteration_and_loop_nodes_return_none(self, node_type):
        """Container nodes emit no node finish response, even before the workflow start is recorded."""
        converter = _build_truncation_converter(InvokeFrom.WEB_APP)

        response = converter.workflow_node_finish_to_stream_response(
            event=replace(_node_succeeded_event(), node_type=node_type), task_id="test-task-id"
        )

        assert response is None

    def test_finish_without_start_raises(self):
        """Ensure finish responses require a prior workflow start."""
        converter = _build_truncation_converter(InvokeFrom.WEB_APP)

        with pytest.raises(ValueError, match="workflow_run_id missing before streaming workflow events"):
            converter.workflow_node_finish_to_stream_response(event=_node_succeeded_event(), task_id="test-task-id")

    @pytest.mark.parametrize(
        ("invoke_from", "truncates"),
        [
            (InvokeFrom.SERVICE_API, False),
            (InvokeFrom.WEB_APP, True),
            (InvokeFrom.DEBUGGER, True),
            (InvokeFrom.EXPLORE, True),
            (InvokeFrom.PUBLISHED_PIPELINE, True),
        ],
    )
    def test_truncator_selection_based_on_invoke_from(self, invoke_from: InvokeFrom, truncates: bool):
        converter = _build_started_truncation_converter(invoke_from)

        response = converter.workflow_node_finish_to_stream_response(
            event=_node_succeeded_event(
                inputs={"large_string": "x" * 10000, "large_list": list(range(2000))},
                process_data={"process1": ["y"] * 2000},
                outputs={"output1": ["z"] * 2000},
            ),
            task_id="test-task-id",
        )

        assert response is not None
        length = 1000 if truncates else 2000
        assert response.data.inputs == {"large_string": "x" * 10000, "large_list": list(range(length))}
        assert response.data.process_data == {"process1": ["y"] * length}
        assert response.data.outputs == {"output1": ["z"] * length}
        assert response.data.inputs_truncated is truncates
        assert response.data.process_data_truncated is truncates
        assert response.data.outputs_truncated is truncates

    @pytest.mark.parametrize(
        ("event_class", "error", "expected_status"),
        [
            pytest.param(QueueNodeSucceededEvent, None, WorkflowNodeExecutionStatus.SUCCEEDED, id="succeeded"),
            pytest.param(QueueNodeFailedEvent, "node failed", WorkflowNodeExecutionStatus.FAILED, id="failed"),
            pytest.param(
                QueueNodeExceptionEvent, "node exception", WorkflowNodeExecutionStatus.EXCEPTION, id="exception"
            ),
        ],
    )
    def test_service_api_node_finish_event_no_truncation(self, event_class, error, expected_status):
        """Service API responses carry the full values for every node outcome."""
        converter = _build_started_truncation_converter(InvokeFrom.SERVICE_API)
        large_inputs = {"input1": "x" * 10000, "input2": list(range(2000))}
        large_process_data = {"process1": "y" * 5000, "process2": {"nested": ["z"] * 2000}}
        large_outputs = {
            "output1": "result" * 1000,
            "output2": list(range(2000)),
            "output3": {"deep_nested": {"very_deep": {"value": "x" * 5000}}},
        }

        response = converter.workflow_node_finish_to_stream_response(
            event=event_class(
                node_execution_id="test_node_exec_id",
                node_id="test_node",
                node_type=BuiltinNodeTypes.LLM,
                start_at=naive_utc_now(),
                inputs=large_inputs,
                process_data=large_process_data,
                outputs=large_outputs,
                error=error,
            ),
            task_id="test_task",
        )

        assert response is not None
        assert response.data.status == expected_status
        assert response.data.error == error
        assert response.data.inputs == large_inputs
        assert response.data.process_data == large_process_data
        assert response.data.outputs == large_outputs
        assert response.data.inputs_truncated is False
        assert response.data.process_data_truncated is False
        assert response.data.outputs_truncated is False

    def test_service_api_node_retry_event_no_truncation(self):
        """Test that Service API doesn't truncate node retry events."""
        converter = _build_started_truncation_converter(InvokeFrom.SERVICE_API)
        converter.workflow_node_start_to_stream_response(event=_node_started_event(), task_id="test_task")
        large_inputs = {"retry_input": ["x"] * 2000}
        large_process_data = {"retry_process": ["y"] * 2000}
        large_outputs = {"retry_output": "z" * 5000, "retry_list": ["z"] * 2000}

        response = converter.workflow_node_retry_to_stream_response(
            event=_node_retry_event(inputs=large_inputs, process_data=large_process_data, outputs=large_outputs),
            task_id="test_task",
        )

        assert response is not None
        assert response.data.inputs == large_inputs
        assert response.data.process_data == large_process_data
        assert response.data.outputs == large_outputs
        assert response.data.inputs_truncated is False
        assert response.data.process_data_truncated is False
        assert response.data.outputs_truncated is False

    def test_service_api_iteration_events_no_truncation(self):
        """Test that Service API doesn't truncate iteration events."""
        converter = _build_started_truncation_converter(InvokeFrom.SERVICE_API)

        # Test iteration start event
        large_value = {"iteration_input": ["x"] * 2000}

        start_event = QueueIterationStartEvent(
            node_execution_id="test_iter_exec_id",
            node_id="test_iteration",
            node_type=BuiltinNodeTypes.ITERATION,
            node_title="Test Iteration",
            start_at=naive_utc_now(),
            inputs=large_value,
            metadata={},
        )

        response = converter.workflow_iteration_start_to_stream_response(
            task_id="test_task",
            workflow_execution_id="test_workflow_exec_id",
            event=start_event,
        )

        assert response is not None
        assert response.data.inputs == large_value
        assert not response.data.inputs_truncated

    def test_service_api_loop_events_no_truncation(self):
        """Test that Service API doesn't truncate loop events."""
        converter = _build_started_truncation_converter(InvokeFrom.SERVICE_API)

        # Test loop start event
        large_inputs = {"loop_input": ["x"] * 2000}

        start_event = QueueLoopStartEvent(
            node_execution_id="test_loop_exec_id",
            node_id="test_loop",
            node_type=BuiltinNodeTypes.LOOP,
            node_title="Test Loop",
            start_at=naive_utc_now(),
            inputs=large_inputs,
            metadata={},
        )

        response = converter.workflow_loop_start_to_stream_response(
            task_id="test_task",
            workflow_execution_id="test_workflow_exec_id",
            event=start_event,
        )

        assert response is not None
        assert response.data.inputs == large_inputs
        assert not response.data.inputs_truncated


class _RecordingWorkflowAppRunner(WorkflowAppRunner):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.published_events = []

    def _publish_event(self, event):
        self.published_events.append(event)


def _persist_human_input_form(
    session: Session,
    *,
    recipients: list[tuple[RecipientType, str]] | None = None,
) -> datetime:
    expiration_time = datetime(2024, 1, 1, tzinfo=UTC)
    form = HumanInputForm(
        id="form-1",
        tenant_id="tenant-id",
        app_id="app-id",
        workflow_run_id="run-id",
        node_id="node-id",
        form_definition='{"display_in_ui": true}',
        rendered_content="Rendered",
        expiration_time=expiration_time,
    )
    recipient_models = [
        HumanInputFormRecipient(
            id=f"recipient-{index}",
            form_id=form.id,
            delivery_id=f"delivery-{index}",
            recipient_type=recipient_type,
            recipient_payload="{}",
            access_token=access_token,
        )
        for index, (recipient_type, access_token) in enumerate(recipients or ())
    ]
    session.add(form)
    session.add_all(recipient_models)
    session.commit()
    return expiration_time


def _build_runner():
    app_entity = SimpleNamespace(
        app_config=SimpleNamespace(app_id="app-id"),
        inputs={},
        files=[],
        invoke_from=InvokeFrom.SERVICE_API,
        single_iteration_run=None,
        single_loop_run=None,
        workflow_execution_id="run-id",
        user_id="user-id",
    )
    workflow = Workflow.new(
        tenant_id="tenant-id",
        app_id="app-id",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps({}),
        features="{}",
        created_by="account-id",
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    workflow.id = "workflow-id"
    queue_manager = SimpleNamespace(publish=lambda event, pub_from: None)
    return _RecordingWorkflowAppRunner(
        application_generate_entity=app_entity,
        queue_manager=queue_manager,
        knowledge_retrieval=make_knowledge_retriever(),
        variable_loader=MagicMock(),
        workflow=workflow,
        system_user_id="sys-user",
        root_node_id=None,
        graph_engine_layers=(),
        graph_runtime_state=None,
    )


def _workflow_pause_events_build_converter(
    *, invoke_from: InvokeFrom = InvokeFrom.SERVICE_API
) -> WorkflowResponseConverter:
    application_generate_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.END_USER,
        task_id="task",
        workflow_execution_id="run-id",
        user_id="user",
        stream=True,
        inputs={},
        files=[],
        invoke_from=invoke_from,
        app_config=WorkflowUIBasedAppConfig(
            app_id="app-id", tenant_id="tenant-id", workflow_id="workflow-id", app_mode=AppMode.WORKFLOW
        ),
    )
    system_variables = build_system_variables(
        user_id="user",
        app_id="app-id",
        workflow_id="workflow-id",
        workflow_execution_id="run-id",
    )
    user = Account(name="Tester", email="tester@example.com")
    user.id = "account-id"
    return WorkflowResponseConverter(
        application_generate_entity=application_generate_entity,
        user=user,
        system_variables=system_variables,
    )


def _build_paused_human_input_response(
    session: Session,
    recipients: list[tuple[RecipientType, str]],
    *,
    invoke_from: InvokeFrom,
) -> tuple[HumanInputRequiredResponse, WorkflowPauseStreamResponse]:
    """Build live pause responses for an invocation using persisted recipients."""
    converter = _workflow_pause_events_build_converter(invoke_from=invoke_from)
    converter.workflow_start_to_stream_response(
        task_id="task",
        workflow_run_id="run-id",
        workflow_id="workflow-id",
        reason=WorkflowStartReason.INITIAL,
    )

    _persist_human_input_form(session, recipients=recipients)

    reason = HumanInputRequired(
        form_id="form-1",
        form_content="Rendered",
        inputs=[ParagraphInputConfig(output_variable_name="field")],
        actions=[UserActionConfig(id="approve", title="Approve")],
        node_id="node-id",
        node_title="Human Step",
    )
    queue_event = QueueWorkflowPausedEvent(
        reasons=[reason],
        outputs={},
        paused_nodes=["node-id"],
    )

    runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
    responses = converter.workflow_pause_to_stream_response(
        event=queue_event,
        task_id="task",
        graph_runtime_state=runtime_state,
    )
    human_input_response, pause_response = responses
    assert isinstance(human_input_response, HumanInputRequiredResponse)
    assert isinstance(pause_response, WorkflowPauseStreamResponse)
    return human_input_response, pause_response


@pytest.mark.parametrize(
    ("invoke_from", "expected_token"),
    [
        (InvokeFrom.WEB_APP, "web-app-token"),
        (InvokeFrom.SERVICE_API, "web-app-token"),
        (InvokeFrom.OPENAPI, "web-app-token"),
        (InvokeFrom.DEBUGGER, "backstage-token"),
        (InvokeFrom.EXPLORE, "backstage-token"),
        (InvokeFrom.TRIGGER, None),
        (InvokeFrom.VALIDATION, None),
        (InvokeFrom.PUBLISHED_PIPELINE, None),
    ],
)
def test_pause_response_selects_token_for_invocation_surface(
    sqlite_pause_session: Session, invoke_from: InvokeFrom, expected_token: str | None
) -> None:
    responses = _build_paused_human_input_response(
        sqlite_pause_session,
        recipients=[
            (RecipientType.STANDALONE_WEB_APP, "web-app-token"),
            (RecipientType.CONSOLE, "console-token"),
            (RecipientType.BACKSTAGE, "backstage-token"),
            (RecipientType.EMAIL_MEMBER, "email-token"),
        ],
        invoke_from=invoke_from,
    )

    human_input_response, pause_response = responses
    assert human_input_response.data.form_token == expected_token
    assert pause_response.data.reasons[0]["form_token"] == expected_token


@pytest.mark.parametrize(
    ("invoke_from", "recipient_type"),
    [
        (InvokeFrom.WEB_APP, RecipientType.BACKSTAGE),
        (InvokeFrom.SERVICE_API, RecipientType.BACKSTAGE),
        (InvokeFrom.OPENAPI, RecipientType.BACKSTAGE),
        (InvokeFrom.DEBUGGER, RecipientType.STANDALONE_WEB_APP),
        (InvokeFrom.EXPLORE, RecipientType.STANDALONE_WEB_APP),
    ],
)
def test_pause_response_without_surface_recipient_has_no_token(
    sqlite_pause_session: Session, invoke_from: InvokeFrom, recipient_type: RecipientType
) -> None:
    responses = _build_paused_human_input_response(
        sqlite_pause_session,
        recipients=[(recipient_type, "other-surface-token"), (RecipientType.EMAIL_MEMBER, "email-token")],
        invoke_from=invoke_from,
    )

    human_input_response, pause_response = responses
    assert human_input_response.data.form_token is None
    assert pause_response.data.reasons[0]["form_token"] is None


class TestWorkflowPauseEventsCases:
    @staticmethod
    @pytest.mark.parametrize("source_node_id", ["node-human", "nested-human"])
    def test_graph_run_paused_event_uses_projected_nodes_for_highlighting(
        monkeypatch: pytest.MonkeyPatch, source_node_id: str
    ):
        from tests.unit_tests.core.app.apps.test_workflow_app_runner import _workflow_entry

        runner = _build_runner()
        graph_reason = HitlRequired(
            session_id="form-1",
            node_id=source_node_id,
            node_title="Human Step",
        )
        event = GraphRunPausedEvent(reasons=[graph_reason], outputs={"foo": "bar"})
        workflow_entry = _workflow_entry(runner)

        enriched_reason = HumanInputRequired(
            form_id="form-1",
            form_content="content",
            inputs=[],
            actions=[],
            node_id="node-human",
            node_title="Human Step",
        )
        monkeypatch.setattr("core.app.apps.workflow_app_runner.dispatch_human_input_form_delivery_task", MagicMock())

        runner.handle_event(workflow_entry, event, pause_reasons=[enriched_reason])

        assert len(runner.published_events) == 1
        queue_event = runner.published_events[0]
        assert isinstance(queue_event, QueueWorkflowPausedEvent)
        assert queue_event.reasons == [enriched_reason]
        assert queue_event.outputs == {"foo": "bar"}
        assert queue_event.paused_nodes == ["node-human"]
        assert graph_reason.node_id == source_node_id

    @staticmethod
    def test_queue_workflow_paused_event_to_stream_responses(sqlite_pause_session: Session):
        converter = _workflow_pause_events_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task",
            workflow_run_id="run-id",
            workflow_id="workflow-id",
            reason=WorkflowStartReason.INITIAL,
        )

        expiration_time = _persist_human_input_form(
            sqlite_pause_session,
            recipients=[
                (RecipientType.CONSOLE, "console-token"),
                (RecipientType.BACKSTAGE, "backstage-token"),
            ],
        )

        reason = HumanInputRequired(
            form_id="form-1",
            form_content="Rendered",
            inputs=[ParagraphInputConfig(output_variable_name="field")],
            actions=[UserActionConfig(id="approve", title="Approve")],
            node_id="node-id",
            node_title="Human Step",
        )
        queue_event = QueueWorkflowPausedEvent(
            reasons=[reason],
            outputs={"answer": "value"},
            paused_nodes=["node-id"],
        )

        runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
        responses = converter.workflow_pause_to_stream_response(
            event=queue_event,
            task_id="task",
            graph_runtime_state=runtime_state,
        )

        assert isinstance(responses[-1], WorkflowPauseStreamResponse)
        pause_resp = responses[-1]
        assert pause_resp.workflow_run_id == "run-id"
        assert pause_resp.data.paused_nodes == ["node-id"]
        assert pause_resp.data.outputs == {}
        assert pause_resp.data.reasons[0]["form_id"] == "form-1"

        assert isinstance(responses[0], HumanInputRequiredResponse)
        hi_resp = responses[0]
        assert hi_resp.data.form_id == "form-1"
        assert hi_resp.data.node_id == "node-id"
        assert hi_resp.data.node_title == "Human Step"
        assert hi_resp.data.inputs[0].output_variable_name == "field"
        assert hi_resp.data.actions[0].id == "approve"
        assert hi_resp.data.display_in_ui is True
        assert hi_resp.data.form_token is None
        assert hi_resp.data.approval_channels == ["console"]
        assert hi_resp.data.expiration_time == int(expiration_time.timestamp())

    @staticmethod
    def test_openapi_pause_without_web_app_recipient_emits_approval_channels(sqlite_pause_session: Session):
        responses = _build_paused_human_input_response(
            sqlite_pause_session,
            invoke_from=InvokeFrom.OPENAPI,
            recipients=[
                (RecipientType.EMAIL_MEMBER, "email-token"),
                (RecipientType.BACKSTAGE, "backstage-token"),
            ],
        )

        hi_resp = responses[0]
        assert hi_resp.data.form_token is None
        assert hi_resp.data.approval_channels == ["console", "email"]

        pause_resp = responses[-1]
        assert pause_resp.data.reasons[0]["approval_channels"] == ["console", "email"]

    @staticmethod
    def test_openapi_pause_with_web_app_recipient_sets_token_and_channels(sqlite_pause_session: Session):
        responses = _build_paused_human_input_response(
            sqlite_pause_session,
            invoke_from=InvokeFrom.OPENAPI,
            recipients=[
                (RecipientType.STANDALONE_WEB_APP, "web-app-token"),
                (RecipientType.BACKSTAGE, "backstage-token"),
            ],
        )

        hi_resp = responses[0]
        assert hi_resp.data.form_token == "web-app-token"
        assert hi_resp.data.approval_channels == ["console"]

        pause_resp = responses[-1]
        assert pause_resp.data.reasons[0]["approval_channels"] == ["console"]

    @staticmethod
    def test_queue_workflow_paused_event_resolves_variable_select_options(sqlite_pause_session: Session):
        converter = _workflow_pause_events_build_converter()
        converter.workflow_start_to_stream_response(
            task_id="task",
            workflow_run_id="run-id",
            workflow_id="workflow-id",
            reason=WorkflowStartReason.INITIAL,
        )

        _persist_human_input_form(sqlite_pause_session)

        reason = HumanInputRequired(
            form_id="form-1",
            form_content="Rendered",
            inputs=[
                SelectInputConfig(
                    output_variable_name="decision",
                    option_source=StringListSource(
                        type=ValueSourceType.VARIABLE,
                        selector=["start", "options"],
                        value=[],
                    ),
                )
            ],
            actions=[UserActionConfig(id="approve", title="Approve")],
            node_id="node-id",
            node_title="Human Step",
        )
        queue_event = QueueWorkflowPausedEvent(
            reasons=[reason],
            outputs={},
            paused_nodes=["node-id"],
        )

        runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
        runtime_state.variable_pool.add(("start", "options"), ["approve", "reject"])
        responses = converter.workflow_pause_to_stream_response(
            event=queue_event,
            task_id="task",
            graph_runtime_state=runtime_state,
        )

        assert isinstance(responses[0], HumanInputRequiredResponse)
        hi_resp = responses[0]
        assert hi_resp.data.inputs[0].option_source.value == ["approve", "reject"]

        assert isinstance(responses[-1], WorkflowPauseStreamResponse)
        pause_resp = responses[-1]
        assert pause_resp.data.reasons[0]["inputs"][0]["option_source"]["value"] == ["approve", "reject"]


def test_mixed_human_input_versions_preserve_order_and_wire_payloads(sqlite_pause_session: Session):
    from pydantic import SecretStr

    from core.human_input_v2.resolved_form import ResolvedForm, SelectInput
    from core.human_input_v2.shared.values import TenantId
    from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
    from core.workflow.nodes.human_input_v2.presentation import build_human_input_v2_pause_reason
    from core.workflow.nodes.human_input_v2.runtime import PreparedForm
    from graphon.entities.pause_reason import SchedulingPause
    from repositories.human_input_v2.form_repository import Form

    _persist_human_input_form(sqlite_pause_session)
    now = datetime(2024, 1, 1)
    form = Form(
        id="form-2",
        tenant_id=TenantId("tenant-id"),
        app_id="app-id",
        workflow_run_id="run-id",
        node_execution_id="execution-2",
        form_kind=HumanInputFormKind.RUNTIME,
        status=HumanInputFormStatus.WAITING,
        created_at=now,
        updated_at=now,
        expiration_time=now,
        global_timeout_deadline=now,
        submission=None,
        resolved_form=ResolvedForm(
            title="Frozen V2",
            legacy_form_content="Choose",
            actions=(),
            parts=(SelectInput(output_variable_name="choice", options=("Frozen",), resolved_default_value=None),),
        ),
    )
    v1_reason = HumanInputRequired(
        form_id="form-1",
        node_id="node-1",
        node_title="V1",
        form_content="Choose",
        inputs=[
            SelectInputConfig(
                output_variable_name="choice",
                option_source=StringListSource(
                    type=ValueSourceType.VARIABLE,
                    selector=["upstream", "options"],
                ),
            )
        ],
    )
    event = QueueWorkflowPausedEvent(
        reasons=[
            build_human_input_v2_pause_reason(form.resolved_form, form_id=form.id, node_id="node-2"),
            SchedulingPause(message="scheduled"),
            v1_reason,
        ],
        paused_nodes=["node-2", "node-1"],
        human_input_v2_forms={form.id: PreparedForm(form, SecretStr("v2-token"))},
    )
    state = RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0)
    state.variable_pool.add(["upstream", "options"], ["One", "Two"])
    converter = _workflow_pause_events_build_converter()
    converter.workflow_start_to_stream_response(
        task_id="task",
        workflow_run_id="run-id",
        workflow_id="workflow-id",
        reason=WorkflowStartReason.INITIAL,
    )
    responses = converter.workflow_pause_to_stream_response(event=event, task_id="task", graph_runtime_state=state)
    v2, v1, paused = [response.model_dump(mode="json")["data"] for response in responses]
    assert [v2["form_id"], v1["form_id"]] == ["form-2", "form-1"]
    assert v2["inputs"][0]["option_source"]["value"] == ["Frozen"]
    assert v1["inputs"][0]["option_source"]["value"] == ["One", "Two"]
    assert v2["form_token"] == "v2-token"
    assert v1["form_token"] is None
    reasons = paused["reasons"]
    assert reasons[0]["form_id"] == "form-2"
    assert reasons[1]["message"] == "scheduled"
    assert reasons[2]["form_id"] == "form-1"
    assert "display_in_ui" in reasons[0]
    assert "display_in_ui" not in reasons[2]
    assert v2["form_version"] == "2"
    assert v1["form_version"] == "1"
    assert reasons[0]["form_version"] == "2"
    assert reasons[2]["form_version"] == "1"


@pytest.fixture
def sqlite_pause_session(sqlite_session: Session) -> Session:
    """Pause-response queries use the autouse SQLite session factory's database."""
    return sqlite_session


def test_stream_responses_mask_sensitive_segments() -> None:
    raw_secret = "sk-live-secret-123456"
    secret_var = SecretVariable(name="api_key", value=raw_secret)
    secret_seg = SecretSegment(value=raw_secret)
    secret_group = SegmentGroup(value=[StringSegment(value="Bearer "), secret_seg])
    now = naive_utc_now()

    converter = _workflow_pause_events_build_converter()
    converter.workflow_start_to_stream_response(
        task_id="task-1",
        workflow_run_id="run-1",
        workflow_id="workflow-1",
        reason=WorkflowStartReason.INITIAL,
    )
    converter.workflow_node_start_to_stream_response(
        event=QueueNodeStartedEvent(
            node_execution_id="exec-1",
            node_id="node-1",
            node_title="Node 1",
            node_type=BuiltinNodeTypes.HTTP_REQUEST,
            node_run_index=1,
            start_at=now,
            provider_type="",
            provider_id="",
        ),
        task_id="task-1",
    )

    retry_response = converter.workflow_node_retry_to_stream_response(
        event=QueueNodeRetryEvent(
            node_execution_id="exec-1",
            node_id="node-1",
            node_title="Node 1",
            node_type=BuiltinNodeTypes.HTTP_REQUEST,
            start_at=now,
            provider_type="",
            provider_id="",
            inputs={"token": secret_var},
            process_data={"header": secret_group},
            outputs={"secret": secret_seg},
            error="transient",
            retry_index=1,
        ),
        task_id="task-1",
    )
    assert retry_response is not None
    assert retry_response.data.inputs == {"token": secret_var.log}
    assert retry_response.data.process_data == {"header": f"Bearer {secret_seg.log}"}
    assert retry_response.data.outputs == {"secret": secret_seg.log}
    assert raw_secret not in retry_response.model_dump_json()

    finish_response = converter.workflow_node_finish_to_stream_response(
        event=QueueNodeSucceededEvent(
            node_execution_id="exec-1",
            node_id="node-1",
            node_type=BuiltinNodeTypes.HTTP_REQUEST,
            start_at=now,
            finished_at=now,
            inputs={"token": secret_var},
            process_data={"header": secret_group},
            outputs={"secret": secret_seg},
        ),
        task_id="task-1",
    )
    assert finish_response is not None
    assert finish_response.data.inputs == {"token": secret_var.log}
    assert finish_response.data.process_data == {"header": f"Bearer {secret_seg.log}"}
    assert finish_response.data.outputs == {"secret": secret_seg.log}
    assert raw_secret not in finish_response.model_dump_json()

    iter_start = converter.workflow_iteration_start_to_stream_response(
        task_id="task-1",
        workflow_execution_id="run-1",
        event=QueueIterationStartEvent(
            node_execution_id="iter-exec-1",
            node_id="iter-1",
            node_type=BuiltinNodeTypes.ITERATION,
            node_title="Iter",
            start_at=now,
            inputs={"items": [secret_seg]},
        ),
    )
    assert iter_start.data.inputs == {"items": [secret_seg.log]}
    assert raw_secret not in iter_start.model_dump_json()

    iter_done = converter.workflow_iteration_completed_to_stream_response(
        task_id="task-1",
        workflow_execution_id="run-1",
        event=QueueIterationCompletedEvent(
            node_execution_id="iter-exec-1",
            node_id="iter-1",
            node_type=BuiltinNodeTypes.ITERATION,
            node_title="Iter",
            start_at=now,
            inputs={"items": [secret_seg]},
            outputs={"result": secret_var},
        ),
    )
    assert iter_done.data.inputs == {"items": [secret_seg.log]}
    assert iter_done.data.outputs == {"result": secret_var.log}
    assert raw_secret not in iter_done.model_dump_json()

    loop_start = converter.workflow_loop_start_to_stream_response(
        task_id="task-1",
        workflow_execution_id="run-1",
        event=QueueLoopStartEvent(
            node_execution_id="loop-exec-1",
            node_id="loop-1",
            node_type=BuiltinNodeTypes.LOOP,
            node_title="Loop",
            start_at=now,
            inputs={"auth": secret_group},
        ),
    )
    assert loop_start.data.inputs == {"auth": f"Bearer {secret_seg.log}"}
    assert raw_secret not in loop_start.model_dump_json()

    loop_done = converter.workflow_loop_completed_to_stream_response(
        task_id="task-1",
        workflow_execution_id="run-1",
        event=QueueLoopCompletedEvent(
            node_execution_id="loop-exec-1",
            node_id="loop-1",
            node_type=BuiltinNodeTypes.LOOP,
            node_title="Loop",
            start_at=now,
            inputs={"auth": secret_group},
            outputs={"result": secret_seg},
        ),
    )
    assert loop_done.data.inputs == {"auth": f"Bearer {secret_seg.log}"}
    assert loop_done.data.outputs == {"result": secret_seg.log}
    assert raw_secret not in loop_done.model_dump_json()


@pytest.mark.parametrize(
    "invoke_from", [InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI, InvokeFrom.WEB_APP, InvokeFrom.DEBUGGER]
)
def test_agent_action_history_is_only_streamed_to_debugger(invoke_from: InvokeFrom) -> None:
    """Given V2 metadata, only debug streams include history and persistence keeps the original."""
    converter = _workflow_pause_events_build_converter(invoke_from=invoke_from)
    key = WorkflowNodeExecutionMetadataKey.AGENT_LOG
    history = [{"message_id": "run:call", "data": {"tool_input": "private"}}]
    original = {key: {"attempt": 1, "action_logs": history, "action_logs_truncated": True}}

    streamed = converter._merge_metadata(original, None)

    assert streamed == (original if invoke_from == InvokeFrom.DEBUGGER else {key: {"attempt": 1}})
    assert original[key]["action_logs"] == history
    assert original[key]["action_logs_truncated"] is True
    assert converter._merge_metadata({key: history}, None) == {key: history}


_NodeResultEvent = QueueNodeSucceededEvent | QueueNodeFailedEvent | QueueNodeExceptionEvent | QueueNodeRetryEvent
_NODE_RESULT_EVENT_TYPES = [QueueNodeSucceededEvent, QueueNodeFailedEvent, QueueNodeExceptionEvent, QueueNodeRetryEvent]


class TestWorkflowResponseConverterAgentThoughts:
    @staticmethod
    def create_converter(invoke_from: InvokeFrom, app_mode: AppMode = AppMode.WORKFLOW) -> WorkflowResponseConverter:
        entity_type = WorkflowAppGenerateEntity if app_mode == AppMode.WORKFLOW else AdvancedChatAppGenerateEntity
        entity = entity_type.model_validate(
            {
                "task_id": "task-1",
                "app_config": WorkflowUIBasedAppConfig(
                    tenant_id="tenant-1", app_id="app-1", app_mode=app_mode, workflow_id="workflow-1"
                ),
                "inputs": {},
                "files": [],
                "user_id": "user-1",
                "user_from": UserFrom.ACCOUNT,
                "stream": True,
                "invoke_from": invoke_from,
                "workflow_execution_id": "run-1",
                "workflow_run_id": "run-1",
                "query": "question",
            }
        )
        user = Account(name="Test User", email="test@example.com")
        user.id = "user-1"
        converter = WorkflowResponseConverter(
            application_generate_entity=entity,
            user=user,
            system_variables=[],
        )
        converter.workflow_start_to_stream_response(
            task_id="task-1", workflow_run_id="run-1", workflow_id="workflow-1", reason=WorkflowStartReason.INITIAL
        )
        return converter

    @staticmethod
    def create_start_event(node_type: str = BuiltinNodeTypes.AGENT) -> QueueNodeStartedEvent:
        return QueueNodeStartedEvent(
            node_execution_id="execution-1",
            node_id="node-1",
            node_type=node_type,
            node_title="Agent",
            start_at=naive_utc_now(),
            provider_type="",
            provider_id="",
        )

    @staticmethod
    def serialize_response(
        response: NodeFinishStreamResponse | NodeRetryStreamResponse, app_mode: AppMode, *, simple: bool = False
    ) -> dict[str, object]:
        if app_mode == AppMode.WORKFLOW:
            chunk = WorkflowAppStreamResponse(stream_response=response, workflow_run_id="run-1")
            converter = WorkflowAppGenerateResponseConverter
        else:
            chunk = ChatbotAppStreamResponse(
                stream_response=response, conversation_id="conversation-1", message_id="message-1", created_at=0
            )
            converter = AdvancedChatAppGenerateResponseConverter
        stream = (item for item in [chunk])
        convert = converter.convert_stream_simple_response if simple else converter.convert_stream_full_response
        payload = next(convert(stream))
        assert isinstance(payload, dict)
        return payload

    @pytest.mark.parametrize("app_mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
    @pytest.mark.parametrize("invoke_from", list(InvokeFrom))
    @pytest.mark.parametrize("event_type", _NODE_RESULT_EVENT_TYPES)
    def test_agent_thoughts_are_debugger_only_at_shared_stream_boundary(
        self, app_mode: AppMode, invoke_from: InvokeFrom, event_type: type[_NodeResultEvent]
    ) -> None:
        converter = self.create_converter(invoke_from, app_mode)
        start = self.create_start_event()
        converter.workflow_node_start_to_stream_response(event=start, task_id="task-1")
        public_process_data = {
            "agent_id": "agent-1",
            "workflow_agent_binding_id": "binding-1",
            "nested": {"agent_thoughts": "unrelated nested value"},
        }
        process_data = {
            **public_process_data,
            "agent_thoughts": [{"thought": "private reasoning", "tool": "search", "tool_input": "private query"}],
        }
        result = NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs={"query": "question"},
            process_data=process_data,
            outputs={"answer": "answer"},
            metadata={WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: 17},
        )
        event = event_type.model_validate(
            {
                **start.model_dump(exclude={"event"}),
                "inputs": result.inputs,
                "process_data": result.process_data,
                "outputs": result.outputs,
                "execution_metadata": result.metadata,
                "error": None if event_type is QueueNodeSucceededEvent else "attempt failed",
                "retry_index": 1,
            }
        )
        original_data = deepcopy(process_data)
        original_result = result.model_dump()
        original_event = event.model_dump()
        original_event_process_data = event.process_data

        if isinstance(event, QueueNodeRetryEvent):
            response = converter.workflow_node_retry_to_stream_response(event=event, task_id="task-1")
        else:
            response = converter.workflow_node_finish_to_stream_response(event=event, task_id="task-1")
        assert response is not None
        expected = process_data if invoke_from == InvokeFrom.DEBUGGER else public_process_data
        # Exercise full serialization even for simple consumers so their simple projection cannot mask a leak.
        data = self.serialize_response(response, app_mode)["data"]
        assert isinstance(data, dict)
        assert data["process_data"] == expected
        assert data["process_data_truncated"] is False
        assert data["inputs"] == result.inputs
        assert data["outputs"] == result.outputs
        assert data["execution_metadata"] == result.metadata
        assert data["error"] == event.error
        assert data["node_id"] == start.node_id
        assert data["id"] == start.node_execution_id
        if invoke_from not in {InvokeFrom.DEBUGGER, InvokeFrom.SERVICE_API}:
            simple_data = self.serialize_response(response, app_mode, simple=True)["data"]
            assert isinstance(simple_data, dict)
            # Retry is serialized in full by the existing simple converters, unlike node_finished.
            assert simple_data["process_data"] == (expected if isinstance(event, QueueNodeRetryEvent) else None)
        assert process_data == original_data
        assert result.model_dump() == original_result
        assert event.model_dump() == original_event
        assert event.process_data is original_event_process_data

    @pytest.mark.parametrize("event_type", _NODE_RESULT_EVENT_TYPES)
    @pytest.mark.parametrize(
        ("node_type", "process_data", "expected"),
        [
            (BuiltinNodeTypes.AGENT, {}, {}),
            (BuiltinNodeTypes.AGENT, {"agent_thoughts": []}, {}),
            (BuiltinNodeTypes.AGENT, {"agent_thoughts": ["x"] * 2000, "agent_id": "agent-1"}, {"agent_id": "agent-1"}),
            (BuiltinNodeTypes.CODE, {"agent_thoughts": "user-defined value"}, {"agent_thoughts": "user-defined value"}),
        ],
    )
    def test_private_key_filter_is_shallow_and_precedes_truncation(
        self,
        event_type: type[_NodeResultEvent],
        node_type: str,
        process_data: dict[str, object],
        expected: dict[str, object],
    ) -> None:
        converter = self.create_converter(InvokeFrom.WEB_APP)
        start = self.create_start_event(node_type)
        converter.workflow_node_start_to_stream_response(event=start, task_id="task-1")
        event = event_type.model_validate(
            {**start.model_dump(exclude={"event"}), "process_data": process_data, "error": "failed", "retry_index": 1}
        )
        if isinstance(event, QueueNodeRetryEvent):
            response = converter.workflow_node_retry_to_stream_response(event=event, task_id="task-1")
        else:
            response = converter.workflow_node_finish_to_stream_response(event=event, task_id="task-1")
        assert response is not None
        assert response.data.process_data == expected
        assert response.data.process_data_truncated is False

    @pytest.mark.parametrize("invoke_from", list(InvokeFrom))
    def test_legacy_agent_strategy_and_log_data_are_unchanged(self, invoke_from: InvokeFrom) -> None:
        converter = self.create_converter(invoke_from)
        start = self.create_start_event()
        start.agent_strategy = AgentStrategyInfo(name="legacy-strategy", icon="icon")
        start_response = converter.workflow_node_start_to_stream_response(event=start, task_id="task-1")
        assert start_response is not None
        assert start_response.data.agent_strategy == start.agent_strategy

        process_data = {"strategy": {"agent_thoughts": ["legacy thought"]}, "trace": "legacy trace"}
        event = QueueNodeSucceededEvent.model_validate(
            {**start.model_dump(exclude={"event"}), "process_data": process_data}
        )
        response = converter.workflow_node_finish_to_stream_response(event=event, task_id="task-1")
        assert response is not None
        assert response.data.process_data == process_data
        log = QueueAgentLogEvent(
            id="log-1",
            label="Legacy tool",
            node_execution_id=start.node_execution_id,
            node_id=start.node_id,
            status="success",
            data={"agent_thoughts": ["legacy log data"]},
            metadata={"provider": "legacy-provider"},
        )
        log_response = converter.handle_agent_log("task-1", log)
        assert log_response.data.data == log.data
        assert log_response.data.metadata == log.metadata
