import json
from collections.abc import Generator

import pytest
from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.application.v1.application_pb2 import RUN_STATE_PAUSED, ApplicationEvent, InvokeResponse

from core.app.apps.advanced_chat.generate_response_converter import AdvancedChatAppGenerateResponseConverter
from core.app.apps.workflow.generate_response_converter import WorkflowAppGenerateResponseConverter
from core.app.entities.task_entities import (
    ChatbotAppStreamResponse,
    MessageEndStreamResponse,
    NodeFinishStreamResponse,
    WorkflowAppPausedBlockingResponse,
    WorkflowAppStreamResponse,
    WorkflowPauseStreamResponse,
)
from core.app.runner.application import blocking_response, invoke_response
from core.app.runner.embedded import CeleryStarter, ClaimedWorkflow
from core.app.runner.events import stream_response
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus


def test_celery_start_rejects_changed_scope_and_deduplicates_subscription() -> None:
    queued: list[str] = []
    request = pb.InvokeRequest(app_id="app", run_id="run")
    starter = CeleryStarter(request, lambda: queued.append("run"))
    request.run_id = "foreign"
    with pytest.raises(ValueError, match="authorized"):
        starter.start(request)
    assert not queued
    request.run_id = "run"
    assert starter.start(request).accepted
    assert starter.start(request).run_id == "run"
    assert queued == ["run"]


def test_claimed_pause_rejects_injected_state_and_cannot_restart_after_failure() -> None:
    def restore() -> Generator[ApplicationEvent]:
        yield ApplicationEvent(run_id="run", seq=1)
        raise RuntimeError("worker failed")

    claimed = ClaimedWorkflow(app_id="app", run_id="run", restore=restore)
    request = pb.ResumeRunRequest(app_id="app", run_id="run", resume_payload_json=b"{}")
    with pytest.raises(ValueError, match="claimed workflow"):
        claimed.resume_run(request)
    request.ClearField("resume_payload_json")
    stream = claimed.resume_run(request)
    assert next(stream).run_id == "run"
    with pytest.raises(RuntimeError, match="worker failed"):
        next(stream)
    with pytest.raises(ValueError, match="Already resumed"):
        claimed.resume_run(request)


def test_blocking_pause_preserves_form_and_missing_finish_time() -> None:
    response = WorkflowAppPausedBlockingResponse(
        task_id="task",
        workflow_run_id="run",
        data=WorkflowAppPausedBlockingResponse.Data(
            id="run",
            workflow_id="revision",
            status=WorkflowExecutionStatus.PAUSED,
            outputs={},
            elapsed_time=0.25,
            total_tokens=0,
            total_steps=2,
            created_at=12,
            finished_at=None,
            paused_nodes=["form"],
            reasons=[
                {
                    "type": "human_input_required",
                    "node_id": "form",
                    "expiration_time": 500,
                    "resolved_default_values": {"id": 9007199254740993},
                }
            ],
        ),
    )
    result = InvokeResponse.FromString(invoke_response(response).SerializeToString())
    assert result.state == RUN_STATE_PAUSED
    assert result.pause_reasons[0].expire_at_unix == 500
    assert not result.HasField("finished_at")
    assert blocking_response(result) == response.model_dump()


def test_local_node_failure_and_pause_survive_wire_without_private_details() -> None:
    node = NodeFinishStreamResponse(
        task_id="task",
        workflow_run_id="run",
        data=NodeFinishStreamResponse.Data(
            id="execution",
            node_id="node",
            node_type="llm",
            title="Chat",
            index=0,
            created_at=1,
            finished_at=2,
            status=WorkflowNodeExecutionStatus.FAILED,
            elapsed_time=0,
            error="private-error",
            outputs={"answer": "private-output"},
        ),
    )
    pause = WorkflowPauseStreamResponse(
        task_id="task",
        workflow_run_id="run",
        data=WorkflowPauseStreamResponse.Data(
            workflow_run_id="run",
            paused_nodes=["form"],
            reasons=[{"type": "human_input_required"}],
            status=WorkflowExecutionStatus.PAUSED,
            created_at=1,
            elapsed_time=0,
            total_tokens=42,
            total_steps=1,
        ),
    )
    chunks = [WorkflowAppStreamResponse(workflow_run_id="run", stream_response=item) for item in (node, pause)]
    events = WorkflowAppGenerateResponseConverter.convert_application_events(chunks, detail=False)
    first, second = (ApplicationEvent.FromString(event.SerializeToString()) for event in events)
    assert (first.seq, second.seq) == (1, 2)
    assert first.WhichOneof("event") == "node_finished"
    assert first.node_finished.status == "failed"
    assert first.node_finished.HasField("index")
    assert b"private" not in first.SerializeToString()
    assert stream_response(first, chat=False) == node.to_ignore_detail_dict()
    assert second.WhichOneof("event") == "workflow_paused"
    assert not second.workflow_paused.HasField("total_tokens")
    assert stream_response(second, chat=False) == pause.to_ignore_detail_dict()


def test_chat_uses_typed_message_metadata_and_ignores_legacy_payload() -> None:
    response = MessageEndStreamResponse(task_id="task", id="message", metadata={"usage": {"tokens": 7}, "key": "值"})
    chunk = ChatbotAppStreamResponse(
        conversation_id="conversation", message_id="message", created_at=10, stream_response=response
    )
    event = next(AdvancedChatAppGenerateResponseConverter.convert_application_events([chunk], detail=False))
    assert event.WhichOneof("event") == "message_end"
    assert json.loads(event.message_end.metadata_json) == {"key": "值"}
    event.payload_json = b'{"usage":{"tokens":7}}'
    event.event_type = "unsupported"
    rendered = stream_response(event, chat=True)
    assert isinstance(rendered, dict)
    assert rendered["event"] == "message_end"
    assert rendered["metadata"] == {"key": "值"}
    assert rendered["conversation_id"] == "conversation"
    assert response.metadata["usage"] == {"tokens": 7}
