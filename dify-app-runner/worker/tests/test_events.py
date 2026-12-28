import json
from datetime import UTC, datetime, timedelta

import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from google.protobuf.descriptor import FieldDescriptor
from graphon import engine_events as ge
from graphon.enums import WorkflowNodeExecutionMetadataKey as Key
from graphon.node_events.base import NodeRunResult
from graphon.variables.segments import StringSegment

from dify_app_runner.events import EventProjector


def decode(event: app.ApplicationEvent) -> dict[str, object]:
    """Decode a wire round trip using the API's stream_response field rules."""
    event = app.ApplicationEvent.FromString(event.SerializeToString())
    assert event.event_type == event.WhichOneof("event") and not event.payload_json
    body: dict[str, object] = dict.fromkeys(event.null_fields)
    body.update({key: [] for key in event.empty_lists})
    for field, value in getattr(event, event.event_type).ListFields():
        key = field.name.removesuffix("_json")
        assert key not in body
        if field.type == FieldDescriptor.TYPE_BYTES:
            body[key] = json.loads(value)
        else:
            body[key] = value if field.has_presence else list(value)
    return body


@pytest.mark.parametrize("detail", [False, True])
def test_lifecycle_and_usage(detail: bool) -> None:
    events: list[app.ApplicationEvent] = []
    request = app.InvokeRequest(run_id="r", revision_id="v", inputs_json=b'{"i":0}', detail_view=detail)
    projector = EventProjector(request, events.append)
    projector.project(ge.GraphRunStartedEvent())
    projector.project(ge.GraphRunPartialSucceededEvent(exceptions_count=2, outputs={"n": 2**60 + 1}))
    result = projector.result
    assert result.state == app.RUN_STATE_PARTIAL_SUCCEEDED and result.status == "PARTIAL_SUCCEEDED"
    assert result.HasField("elapsed_time") and result.elapsed_time >= 0
    assert len(events) == 1
    result.total_steps, result.total_tokens = 5, 9
    projector.finish()
    start, finish = events
    assert [e.seq for e in events] == [1, 2]
    assert all(e.run_id == "r" and not e.HasField("created_at") for e in events)
    assert result.created_at <= start.timestamp_ms // 1000 <= result.finished_at <= finish.timestamp_ms // 1000
    assert decode(start) == {
        "id": "r",
        "workflow_id": "v",
        "inputs": {"i": 0},
        "reason": "initial",
        "created_at": result.created_at,
    }
    assert decode(finish) == dict(
        id="r",
        workflow_id="v",
        status="partial-succeeded",
        outputs={"n": 2**60 + 1},
        error=None,
        elapsed_time=result.elapsed_time,
        total_steps=5,
        exceptions_count=2,
        created_by={},
        files=[],
        created_at=result.created_at,
        finished_at=result.finished_at,
        **({"total_tokens": 9} if detail else {}),
    )


def test_settlement_overrides_engine_success() -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(), events.append)
    projector.project(ge.GraphRunSucceededEvent(outputs={"answer": "discard"}))
    result = projector.result
    assert result.state == app.RUN_STATE_SUCCEEDED and not events
    result.state, result.status, result.error = app.RUN_STATE_FAILED, "FAILED", "persistence failed"
    result.ClearField("outputs_json")
    projector.finish()
    (finished,) = events
    assert decode(finished)["outputs"] is None and finished.workflow_finished.error == result.error
    assert finished.workflow_finished.status == "failed" and b"discard" not in finished.SerializeToString()


@pytest.mark.parametrize("abort", [True, False])
def test_unsuccessful_terminal(abort: bool) -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(run_id="run"), events.append)
    projector.project(
        ge.GraphRunAbortedEvent(reason="stop", outputs={"file": "private"})
        if abort
        else ge.GraphRunFailedEvent(error="failed")
    )
    assert [e.event_type for e in events] == ([] if abort else ["error"])
    if not abort:
        assert decode(events[0]) == {"code": "workflow_failed", "status": 500, "message": "Graph execution failed"}
    projector.finish()
    assert events[-1].run_id == "run"
    assert decode(events[-1])["status"] == ("stopped" if abort else "failed")
    assert decode(events[-1])["outputs"] is None and decode(events[-1])["files"] == []
    assert projector.result.error == ("stop" if abort else "Graph execution failed")


@pytest.mark.parametrize("detail", [False, True])
def test_chat_failure(detail: bool) -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(run_id="run", detail_view=detail), events.append, message_id="msg")
    projector.project(ge.GraphRunFailedEvent(error="private"))
    projector.finish()
    error, finished = events
    assert not error.run_id and error.message_id == "msg" and finished.run_id == "run"
    assert decode(error) == {
        "code": "invalid_param",
        "status": 400,
        "message": "Run failed: private" if detail else "Run failed: Graph execution failed",
    }


NODE = {"id": "execution", "node_id": "n", "node_type": "llm"}
START = datetime(2025, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("detail", [False, True])
def test_settled_pause_and_resumption(detail: bool) -> None:
    events: list[app.ApplicationEvent] = []
    request = app.InvokeRequest(run_id="r", detail_view=detail)
    projector = EventProjector(request, events.append, last_seq=8)
    result = projector.result
    result.state, result.status = app.RUN_STATE_PAUSED, "PAUSED"
    result.total_steps, result.total_tokens = 4, 17
    result.paused_nodes.append("n")
    reason = {"type": "hitl_required", "form_version": "2", "pause_id": "p", "form_id": "f", "node_id": "n"}
    result.pause_reasons.add(pause_type="hitl_required", node_id="n", payload_json=json.dumps(reason).encode())
    projector.finish()
    (pause,) = events
    assert pause.event_type == "workflow_paused" and not result.HasField("finished_at") and not result.error
    assert decode(pause) == dict(
        workflow_run_id="r",
        status="paused",
        paused_nodes=["n"],
        outputs={},
        reasons=[reason],
        pause_id="p",
        form_id="f",
        total_steps=4,
        created_at=result.created_at,
        elapsed_time=result.elapsed_time,
        **({"total_tokens": 17} if detail else {}),
    )

    resumed = EventProjector(request, events.append, last_seq=pause.seq, form_id="f")
    resumed.project(ge.GraphRunStartedEvent(reason="resumption"))
    resumed.project(
        ge.NodeRunHumanInputFormFilledEvent(
            id="execution",
            node_id="n",
            node_type="human-input",
            node_title="Review",
            rendered_content="Reviewed",
            action_id="yes",
            action_text="Approve",
            submitted_data={"note": StringSegment(value="private")},
        )
    )
    assert [e.seq for e in events] == [9, 10, 11]
    assert decode(events[1])["reason"] == "resumption"
    filled = events[2]
    assert filled.event_type == "human_input_form_filled"
    assert decode(filled) == {
        "form_id": "f",
        "node_id": "n",
        "node_title": "Review",
        "rendered_content": "Reviewed",
        "action_id": "yes",
        "action_text": "Approve",
        "submitted_data": {"note": "private"} if detail else None,
    }
    assert (b"private" in filled.SerializeToString()) == detail
    resumed.project(
        ge.NodeRunHumanInputFormFilledEvent(
            id="execution",
            node_id="n",
            node_type="human-input",
            node_title="Review",
            rendered_content="Reviewed",
            action_id="yes",
            action_text="Approve",
        )
    )
    assert decode(events[-1])["submitted_data"] == {}


def test_empty_pause_and_timeout() -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(), events.append)
    projector.result.state = app.RUN_STATE_PAUSED
    projector.finish()
    assert decode(events[0])["paused_nodes"] == [] and decode(events[0])["reasons"] == []
    resumed = EventProjector(app.InvokeRequest(), events.append, last_seq=1, form_id="f")
    resumed.project(
        ge.NodeRunHumanInputFormTimeoutEvent(
            id="execution", node_id="n", node_type="human-input", node_title="Review", expiration_time=START
        )
    )
    timeout = events[1]
    assert timeout.event_type == "human_input_form_timeout"
    assert decode(timeout) == {
        "form_id": "f",
        "node_id": "n",
        "node_title": "Review",
        "expiration_time": int(START.timestamp()),
    }


@pytest.mark.parametrize("detail", [False, True])
def test_node_visibility_and_retry_identity(detail: bool) -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(detail_view=detail), events.append)
    run = NodeRunResult(inputs={"secret": 1}, outputs={"a": 2}, process_data={"p": 3}, metadata={Key.TOTAL_TOKENS: 4})
    projector.project(ge.NodeRunStartedEvent(**NODE, start_at=START, node_title="LLM", extras={"secret": 1}))
    projector.project(
        ge.NodeRunRetryEvent(
            **NODE, start_at=START, node_title="LLM", retry_index=1, error="secret", node_run_result=run
        )
    )
    projector.project(
        ge.NodeRunFailedEvent(
            **NODE, start_at=START, finished_at=START + timedelta(seconds=1.25), error="secret", node_run_result=run
        )
    )
    assert [e.event_type for e in events] == ["node_started", "node_retry", "node_finished"]
    started, retry, finished = map(decode, events)
    common = dict(
        **NODE,
        index=1,
        title="LLM",
        predecessor_node_id=None,
        loop_id=None,
        iteration_id=None,
        created_at=int(START.timestamp()),
    )
    assert started == dict(
        **common,
        inputs=None,
        extras={"secret": 1} if detail else {},
        **({"inputs_truncated": False, "agent_strategy": None} if detail else {}),
    )
    assert retry["retry_index"] == 1 and retry["status"] == "retry"
    assert finished["status"] == "failed" and finished["elapsed_time"] == 1.25
    assert finished["finished_at"] == int(START.timestamp()) + 1
    for body in (retry, finished):
        assert common.items() <= body.items() and body["files"] == []
        assert body["error"] == ("secret" if detail else None)
        assert body["execution_metadata"] == ({"total_tokens": 4} if detail else None)
        for key in ("inputs", "outputs", "process_data"):
            assert body[key] == (getattr(run, key) if detail else None)
            assert (key + "_truncated" in body) == detail
    assert all((b"secret" in e.SerializeToString()) == detail for e in events)


@pytest.mark.parametrize("detail", [False, True])
def test_container_visibility(detail: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    now = int(START.timestamp()) + 10
    monkeypatch.setattr("dify_app_runner.events.time.time", lambda: now)
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(detail_view=detail), events.append)
    for kind, start, step, end in [
        ("loop", ge.NodeRunLoopStartedEvent, ge.NodeRunLoopNextEvent, ge.NodeRunLoopSucceededEvent),
        ("iteration", ge.NodeRunIterationStartedEvent, ge.NodeRunIterationNextEvent, ge.NodeRunIterationSucceededEvent),
    ]:
        node = {"id": "execution", "node_id": "container", "node_type": kind, "node_title": "title"}
        projector.project(start(**node, start_at=START, inputs={"secret": 1}))
        projector.project(step(**node, index=0))
        projector.project(end(**node, start_at=START, steps=3, outputs={"secret": 1}, metadata={"total_tokens": 7}))
        assert [e.event_type for e in events] == [f"{kind}_{s}" for s in ("started", "next", "completed")]
        started, next_step, completed = map(decode, events)
        assert started["created_at"] == next_step["created_at"] == completed["created_at"] == now
        assert completed["elapsed_time"] == 10.0
        assert ("inputs" in started) == detail and started["inputs_truncated"] is False
        assert next_step["index"] == 0 and ("pre_loop_output" in next_step) == (detail and kind == "loop")
        if detail and kind == "loop":
            assert next_step["pre_loop_output"] == {}
        assert all((key in completed) == detail for key in ("inputs", "outputs", "total_tokens", "execution_metadata"))
        assert completed["steps"] == 3 and completed["error"] is None
        events.clear()


@pytest.mark.parametrize("detail", [False, True])
def test_failed_container_reports_status_without_internal_error(detail: bool) -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(app.InvokeRequest(detail_view=detail), events.append)
    for kind, failed in [("loop", ge.NodeRunLoopFailedEvent), ("iteration", ge.NodeRunIterationFailedEvent)]:
        projector.project(
            failed(id="e", node_id="n", node_type=kind, node_title="title", start_at=START, error="private")
        )
        event = events.pop()
        assert event.event_type == f"{kind}_completed"
        body = decode(event)
        assert body["status"] == "failed" and body["error"] is None
        assert b"private" not in event.SerializeToString()


@pytest.mark.parametrize("message_id", ["", "m"])
def test_separate_reasoning_and_answer_channels(message_id: str) -> None:
    events: list[app.ApplicationEvent] = []
    projector = EventProjector(
        app.InvokeRequest(run_id="run", conversation_id="c"), events.append, message_id=message_id
    )
    for delta, final in [("", False), ("thinking", False), ("", True)]:
        projector.project(
            ge.NodeRunReasoningChunkEvent(**NODE, selector=["n", "reasoning_content"], chunk=delta, is_final=final)
        )
    projector.project(ge.NodeRunStreamChunkEvent(**NODE, selector=[], chunk="answer", is_final=True))
    projector.project(ge.GraphRunSucceededEvent())
    reasoning, marker, answer, *end = map(decode, events)
    assert reasoning == {"reasoning": "thinking", "message_id": message_id or None, "node_id": "n", "is_final": False}
    assert marker == {**reasoning, "reasoning": "", "is_final": True}
    assert all(e.HasField("created_at") == bool(message_id) for e in events)
    assert all(e.run_id == ("" if message_id else "run") for e in events)
    if message_id:
        assert answer == {"answer": "answer", "id": "m", "from_variable_selector": []}
        assert end == [{"id": "m", "metadata": {}, "files": []}]
    else:
        assert answer == {"text": "answer", "from_variable_selector": []}
        assert not end
