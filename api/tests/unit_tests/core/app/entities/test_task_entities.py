import json

import pytest

from core.app.entities.task_entities import (
    IterationNodeCompletedStreamResponse,
    IterationNodeNextStreamResponse,
    IterationNodeStartStreamResponse,
    LoopNodeCompletedStreamResponse,
    LoopNodeNextStreamResponse,
    LoopNodeStartStreamResponse,
    NodeFinishStreamResponse,
    NodeRetryStreamResponse,
    NodeStartStreamResponse,
    PingStreamResponse,
    ReasoningChunkStreamResponse,
    StreamEvent,
    StreamResponse,
    TaskStateMetadata,
    TextReplaceStreamResponse,
    WorkflowFinishStreamResponse,
    WorkflowPauseStreamResponse,
)
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.model_runtime.utils.encoders import jsonable_encoder


class TestTaskEntities:
    def test_node_start_to_ignore_detail_dict(self) -> None:
        data = NodeStartStreamResponse.Data(
            id="exec-1",
            node_id="node-1",
            node_type="answer",
            title="Answer",
            index=1,
            predecessor_node_id=None,
            inputs={"foo": "bar"},
            created_at=1,
        )
        response = NodeStartStreamResponse(task_id="task-1", workflow_run_id="run-1", data=data)

        payload = response.to_ignore_detail_dict()

        assert payload["event"] == StreamEvent.NODE_STARTED.value
        detail = payload["data"]
        assert isinstance(detail, dict)
        assert detail["inputs"] is None
        assert detail["extras"] == {}

    def test_node_finish_to_ignore_detail_dict(self) -> None:
        data = NodeFinishStreamResponse.Data(
            id="exec-1",
            node_id="node-1",
            node_type="answer",
            title="Answer",
            index=1,
            predecessor_node_id=None,
            inputs={"foo": "bar"},
            process_data={"step": 1},
            outputs={"answer": "ok"},
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            elapsed_time=0.1,
            created_at=1,
            finished_at=2,
        )
        response = NodeFinishStreamResponse(task_id="task-1", workflow_run_id="run-1", data=data)

        payload = response.to_ignore_detail_dict()

        assert payload["event"] == StreamEvent.NODE_FINISHED.value
        detail = payload["data"]
        assert isinstance(detail, dict)
        assert detail["inputs"] is None
        assert detail["outputs"] is None
        assert detail["files"] == []

    def test_node_retry_to_ignore_detail_dict(self) -> None:
        data = NodeRetryStreamResponse.Data(
            id="exec-1",
            node_id="node-1",
            node_type="answer",
            title="Answer",
            index=1,
            predecessor_node_id=None,
            inputs={"foo": "bar"},
            process_data={"step": 1},
            outputs={"answer": "ok"},
            status=WorkflowNodeExecutionStatus.RETRY,
            elapsed_time=0.1,
            created_at=1,
            finished_at=2,
            retry_index=2,
        )
        response = NodeRetryStreamResponse(task_id="task-1", workflow_run_id="run-1", data=data)

        payload = response.to_ignore_detail_dict()

        assert payload["event"] == StreamEvent.NODE_RETRY.value
        assert payload["data"]["retry_index"] == 2
        assert payload["data"]["outputs"] is None

    def test_reasoning_chunk_stream_response_shape(self) -> None:
        response = ReasoningChunkStreamResponse(
            task_id="task-1",
            data=ReasoningChunkStreamResponse.Data(
                message_id="msg-1",
                reasoning="let me think",
                node_id="llm",
                is_final=False,
            ),
        )

        payload = response.model_dump()

        assert payload["event"] == StreamEvent.REASONING_CHUNK
        assert payload["task_id"] == "task-1"
        assert payload["data"]["message_id"] == "msg-1"
        assert payload["data"]["reasoning"] == "let me think"
        assert payload["data"]["node_id"] == "llm"
        assert payload["data"]["is_final"] is False

    def test_task_state_metadata_reasoning_round_trips(self) -> None:
        # The persistence path serializes the whole metadata to message_metadata via
        # model_dump -> jsonable_encoder -> json.dumps, then reads back with json.loads.
        metadata = TaskStateMetadata()
        metadata.reasoning["llm"] = "first"
        metadata.reasoning["llm2"] = "second"

        serialized = json.dumps(jsonable_encoder(metadata.model_dump()))
        restored = json.loads(serialized)

        assert restored["reasoning"] == {"llm": "first", "llm2": "second"}

    def test_task_state_metadata_reasoning_defaults_empty(self) -> None:
        # Old rows / runs without reasoning serialize to an empty dict, never null.
        metadata = TaskStateMetadata()
        restored = json.loads(json.dumps(jsonable_encoder(metadata.model_dump())))
        assert restored["reasoning"] == {}


_CONTAINER_NODE = {"id": "node", "node_id": "node", "node_type": "loop", "title": "Loop", "created_at": 1}
_CONTAINER_RESULT = {
    **_CONTAINER_NODE,
    "inputs": {"query": "secret"},
    "outputs": {"answer": "secret"},
    "status": WorkflowNodeExecutionStatus.SUCCEEDED,
    "elapsed_time": 1.0,
    "total_tokens": 7,
    "execution_metadata": {"total_tokens": 7},
    "finished_at": 2,
    "steps": 3,
}


@pytest.mark.parametrize(
    ("event_type", "data", "hidden"),
    [
        (IterationNodeStartStreamResponse, {**_CONTAINER_NODE, "inputs": {"query": "secret"}}, {"inputs"}),
        (LoopNodeStartStreamResponse, {**_CONTAINER_NODE, "inputs": {"query": "secret"}}, {"inputs"}),
        (IterationNodeNextStreamResponse, {**_CONTAINER_NODE, "index": 1}, set()),
        (LoopNodeNextStreamResponse, {**_CONTAINER_NODE, "index": 1, "pre_loop_output": "secret"}, {"pre_loop_output"}),
        (
            IterationNodeCompletedStreamResponse,
            _CONTAINER_RESULT,
            {"inputs", "outputs", "total_tokens", "execution_metadata"},
        ),
        (
            LoopNodeCompletedStreamResponse,
            _CONTAINER_RESULT,
            {"inputs", "outputs", "total_tokens", "execution_metadata"},
        ),
        (
            WorkflowFinishStreamResponse,
            {
                "id": "run",
                "workflow_id": "workflow",
                "status": WorkflowExecutionStatus.SUCCEEDED,
                "outputs": {"answer": "for the user"},
                "elapsed_time": 1.0,
                "total_tokens": 7,
                "total_steps": 3,
                "created_at": 1,
                "finished_at": 2,
            },
            {"total_tokens"},
        ),
        (
            WorkflowPauseStreamResponse,
            {
                "workflow_run_id": "run",
                "outputs": {"answer": "for the user"},
                "status": WorkflowExecutionStatus.PAUSED,
                "created_at": 1,
                "elapsed_time": 1.0,
                "total_tokens": 7,
                "total_steps": 3,
            },
            {"total_tokens"},
        ),
    ],
)
def test_published_runs_leave_out_step_contents_and_token_usage_only(
    event_type: type[StreamResponse], data: dict[str, object], hidden: set[str]
) -> None:
    event = event_type.model_validate({"task_id": "task", "workflow_run_id": "run", "data": data})
    full = event.model_dump(mode="json")
    shown = event.to_ignore_detail_dict()

    assert set(full["data"]) - set(shown["data"]) == hidden
    assert shown["data"] == {key: value for key, value in full["data"].items() if key not in hidden}
    assert {**shown, "data": None} == {**full, "data": None}
    assert event.model_dump(mode="json") == full


def test_an_event_without_data_is_shown_whole() -> None:
    event = TextReplaceStreamResponse(task_id="task", data=TextReplaceStreamResponse.Data(text="hello"))
    assert event.to_ignore_detail_dict() == event.model_dump(mode="json")
    ping = PingStreamResponse(task_id="task")
    assert ping.to_ignore_detail_dict() == ping.model_dump(mode="json")
