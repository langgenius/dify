from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

import pytest
from dify_agent.protocol import PydanticAIStreamRunEvent
from dify_agent.protocol.tool_call_limits import ToolCallLimitSnapshot
from pydantic import JsonValue
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    OutputToolCallEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPartDelta,
    ToolCallPart,
    ToolReturnPart,
)

from clients.agent_backend import AgentBackendRunEventAdapter, AgentBackendStreamInternalEvent
from configs import dify_config
from configs.feature import WorkflowConfig
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import EmojiIconDict
from core.workflow.nodes.agent_v2 import tool_activity
from core.workflow.nodes.agent_v2.tool_activity import (
    _TOOL_FIELD_LIMIT,
    ActivityStatus,
    FinishStatus,
    WorkflowAgentToolActivityProjector,
)

_CREATED_AT = datetime(2026, 1, 1, tzinfo=UTC)


class _ExecutionStatus(StrEnum):
    EXECUTED = "executed"
    NOT_EXECUTED = "not_executed"


def test_prepared_label_is_frozen_without_changing_native_call_identity() -> None:
    """The admitted declaration names the UI row; stream content cannot rename it."""
    labels = {"search": I18nObject(en_US="Friendly search", zh_Hans="友好搜索").to_dict()}
    projector = WorkflowAgentToolActivityProjector(
        node_id="agent-node", node_execution_id="exec-1", node_title="Research agent", tool_labels=labels
    )
    labels["search"]["en_US"] = "Changed after prepare"
    start = projector.handle(_tool_call("call-1", tool_name="search"))[0]
    result = projector.handle(_tool_result("call-1", tool_name="search"))[0]
    assert start.label == result.label == "Friendly search"
    assert result.id == "run-1:call-1"
    assert result.data.tool_name == "search"
    unknown = projector.handle(_tool_call("call-2", tool_name="unknown_tool"))[0]
    assert unknown.label == unknown.data.tool_name == "unknown_tool"


@pytest.mark.parametrize(
    ("status", "reason", "used"),
    [(_ExecutionStatus.EXECUTED, None, 2), (_ExecutionStatus.NOT_EXECUTED, "call_limit_reached", 3)],
)
def test_native_result_metadata_projects_usage_and_denial_without_trusting_model_text(
    status: _ExecutionStatus, reason: Literal["call_limit_reached"] | None, used: int
) -> None:
    """Real native event serialization retains the runtime's dispatch annotation."""
    projector = _projector()
    projector.handle(_tool_call("limited", tool_name="search"))
    annotation = {
        "tool_identity": '["plugin","langgenius/github/github","search"]',
        "limit": 3,
        "used": used,
        "execution_status": status.value,
        "reason": reason,
    }
    native = PydanticAIStreamRunEvent(
        run_id="run-1",
        data=FunctionToolResultEvent(
            part=ToolReturnPart(
                "search",
                "model-visible observation",
                tool_call_id="limited",
                metadata={"dify_tool_call_limit": annotation},
            )
        ),
    )
    internal = AgentBackendRunEventAdapter().adapt(native)[0]
    assert isinstance(internal, AgentBackendStreamInternalEvent)
    activity = projector.handle(internal)[0]
    assert activity.data.call_limit is not None
    assert activity.data.call_limit.model_dump() == annotation
    assert activity.status == ("not_executed" if status == "not_executed" else "succeeded")
    assert activity.data.model_dump(mode="json")["call_limit"] == annotation
    if status == "not_executed":
        assert activity.error == "Call limit reached (3 per run). This request was not executed."
    assert projector.finish("succeeded") == []


def test_model_claim_that_a_tool_was_not_executed_cannot_create_a_quota_decision() -> None:
    """Only valid application metadata, not arbitrary tool text, changes status."""
    projector = _projector()
    event = _tool_result("claim", content={"execution_status": "not_executed", "used": 3, "limit": 3})
    activity = projector.handle(event)[0]
    assert activity.status == "succeeded"
    assert activity.data.call_limit is None
    assert "call_limit" not in activity.data.model_dump(mode="json")


def test_malformed_quota_metadata_cannot_change_an_existing_result() -> None:
    """Reject metadata with inconsistent counts without failing the event stream."""
    projector = _projector()
    event = _tool_result(
        "bad-metadata",
        metadata={
            "dify_tool_call_limit": {
                "tool_identity": "tool",
                "limit": 3,
                "used": 2,
                "execution_status": "not_executed",
                "reason": "call_limit_reached",
            }
        },
    )
    activity = projector.handle(event)[0]
    assert activity.status == "succeeded"
    assert activity.data.call_limit is None


@pytest.mark.parametrize("metadata", ["other metadata", ["unrelated"], 42])
def test_unrelated_native_metadata_keeps_existing_unlimited_tool_results(metadata: JsonValue) -> None:
    """Adding quota parsing must not narrow the native metadata contract."""
    event = _tool_result("unlimited", metadata=metadata)
    activity = _projector().handle(event)[0]
    assert activity.status == "succeeded"
    assert activity.data.tool_output == "file.txt"
    assert activity.data.call_limit is None


@pytest.mark.parametrize(
    ("marker", "expected"),
    [(True, ActivityStatus.FAILED), (False, ActivityStatus.SUCCEEDED), ("true", ActivityStatus.SUCCEEDED)],
)
def test_handled_transport_failure_preserves_quota_and_failed_tool_status(
    marker: bool | str, expected: ActivityStatus
) -> None:
    """A handled failure remains charged and failed without failing the Agent run."""
    event = _tool_result(
        "charged-failure",
        content="upstream unavailable",
        metadata={
            "dify_tool_call_limit": {
                "tool_identity": "tool",
                "limit": 3,
                "used": 1,
                "execution_status": "executed",
                "reason": None,
            },
            "dify_tool_execution_failed": marker,
        },
    )
    activity = _projector().handle(event)[0]
    assert activity.status == expected
    assert activity.model_dump(mode="json")["status"] == expected.value
    assert activity.data.call_limit is not None
    assert activity.data.call_limit.used == 1
    assert activity.data.call_limit.execution_status == "executed"
    assert activity.error == ("upstream unavailable" if marker is True else None)


def test_pre_dispatch_validation_failure_is_failed_without_creating_quota_usage() -> None:
    event = _tool_result(
        "invalid",
        content="tool parameters validation error: missing query",
        metadata={"dify_tool_validation_failed": True},
    )
    activity = _projector().handle(event)[0]
    assert activity.status == "failed"
    assert activity.error == "tool parameters validation error: missing query"
    assert activity.data.call_limit is None


def test_terminal_reservations_fill_cancelled_usage_without_claiming_execution() -> None:
    projector = _projector()
    projector.handle(_tool_call("completed", tool_name="search"))
    completed = projector.handle(_tool_result("completed", tool_name="search"))[0]
    projector.handle(_tool_call("reserved", tool_name="search"))
    digest = hashlib.sha256(b"reserved").hexdigest()
    summary = ToolCallLimitSnapshot(
        tool_identity="operation",
        limit=3,
        used=2,
        call_ids={hashlib.sha256(b"completed").hexdigest(): 1, digest: 2},
    )
    activities = projector.finish("cancelled", call_limits={"operation-digest": summary})
    assert len(activities) == 1
    cancelled = activities[0]
    assert cancelled.status == "cancelled"
    assert cancelled.data.call_limit is not None
    assert cancelled.data.call_limit.execution_status == "unconfirmed"
    assert cancelled.data.call_limit.used == 2
    assert cancelled.data.call_limit.limit == 3
    assert cancelled.data.call_limit.reason is None
    assert completed.status == "succeeded"
    assert completed.data.call_limit is None
    assert projector.finish("cancelled", call_limits={"operation-digest": summary}) == []


def test_terminal_reservations_do_not_guess_usage_for_unknown_or_ambiguous_calls() -> None:
    digest = hashlib.sha256(b"ambiguous").hexdigest()
    summary = ToolCallLimitSnapshot(tool_identity="operation", limit=3, used=1, call_ids={digest: 1})
    projector = _projector()
    projector.handle(_tool_call("unknown"))
    projector.handle(_tool_call("ambiguous"))
    activities = projector.finish("failed", call_limits={"first": summary, "second": summary})
    assert all(activity.data.call_limit is None for activity in activities)


def _projector() -> WorkflowAgentToolActivityProjector:
    return WorkflowAgentToolActivityProjector(
        node_id="agent-node",
        node_execution_id="exec-1",
        node_title="Research agent",
    )


def _internal(event_kind: str, data: dict[str, object], *, run_id: str = "run-1") -> AgentBackendStreamInternalEvent:
    return AgentBackendStreamInternalEvent(run_id=run_id, event_kind=event_kind, data=data)


def _part_start(
    tool_call_id: str,
    *,
    tool_name: str = "shell_run",
    part_kind: str = "tool-call",
    args: dict[str, object] | None = None,
    run_id: str = "run-1",
) -> AgentBackendStreamInternalEvent:
    return _internal(
        "part_start",
        {
            "part": {
                "part_kind": part_kind,
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "args": args if args is not None else {"script": "ls"},
            }
        },
        run_id=run_id,
    )


def _tool_call(
    tool_call_id: str,
    *,
    tool_name: str = "shell_run",
    args: dict[str, object] | None = None,
    run_id: str = "run-1",
) -> AgentBackendStreamInternalEvent:
    return _internal(
        "function_tool_call",
        {
            "part": {
                "part_kind": "tool-call",
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "args": args if args is not None else {"command": "ls"},
            }
        },
        run_id=run_id,
    )


def _tool_result(
    tool_call_id: str,
    *,
    tool_name: str = "shell_run",
    content: object = "file.txt",
    outcome: str = "success",
    metadata: JsonValue = None,
    run_id: str = "run-1",
) -> AgentBackendStreamInternalEvent:
    return _internal(
        "function_tool_result",
        {
            "part": {
                "part_kind": "tool-return",
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "content": content,
                "outcome": outcome,
                "metadata": metadata,
            }
        },
        run_id=run_id,
    )


def _retry_result(
    tool_call_id: str, *, content: str = "invalid arguments", run_id: str = "run-1"
) -> AgentBackendStreamInternalEvent:
    return _internal(
        "function_tool_result",
        {
            "part": {
                "part_kind": "retry-prompt",
                "tool_call_id": tool_call_id,
                "tool_name": "shell_run",
                "content": content,
            }
        },
        run_id=run_id,
    )


def test_start_then_result_emits_matching_snapshots_with_full_fields() -> None:
    projector = _projector()

    running = projector.handle(_tool_call("call-1", args={"command": "ls -la"}))
    assert len(running) == 1
    activity = running[0]
    assert activity.id == "run-1:call-1"
    assert activity.node_id == "agent-node"
    assert activity.node_execution_id == "exec-1"
    assert activity.label == "shell_run"
    assert activity.status == "running"
    assert activity.error is None
    assert activity.data.tool_call_id == "call-1"
    assert activity.data.tool_name == "shell_run"
    assert json.loads(activity.data.tool_input) == {"command": "ls -la"}
    assert activity.data.tool_output == ""
    assert activity.data.node_title == "Research agent"
    assert activity.metadata.model_dump() == {"agent_node_version": "2", "kind": "tool"}

    finished = projector.handle(_tool_result("call-1", content="a.txt\nb.txt"))
    assert len(finished) == 1
    assert finished[0].id == activity.id
    assert finished[0].status == "succeeded"
    assert finished[0].data.tool_input == activity.data.tool_input
    assert finished[0].data.tool_output == "a.txt\nb.txt"


def test_same_name_parallel_calls_correlate_by_call_id_out_of_order() -> None:
    projector = _projector()

    first = projector.handle(_tool_call("call-a", args={"command": "one"}))[0]
    second = projector.handle(_tool_call("call-b", args={"command": "two"}))[0]
    assert first.id != second.id
    assert first.status == second.status == "running"

    done_b = projector.handle(_tool_result("call-b", content="out-b"))[0]
    assert done_b.id == second.id
    assert done_b.status == "succeeded"
    assert done_b.data.tool_output == "out-b"

    done_a = projector.handle(_tool_result("call-a", content="out-a"))[0]
    assert done_a.id == first.id
    assert done_a.status == "succeeded"
    assert done_a.data.tool_output == "out-a"


def test_duplicate_start_and_terminal_events_do_not_duplicate_or_regress() -> None:
    projector = _projector()

    assert len(projector.handle(_tool_call("call-1"))) == 1
    assert projector.handle(_tool_call("call-1")) == []
    assert len(projector.handle(_tool_result("call-1"))) == 1
    assert projector.handle(_tool_result("call-1")) == []
    assert projector.handle(_tool_call("call-1")) == []
    late = projector.handle(_tool_result("call-1", outcome="failure", content="boom"))
    assert late == []
    assert projector.finish("succeeded") == []


def test_unrelated_text_and_output_tool_events_are_ignored() -> None:
    projector = _projector()

    assert projector.handle(_internal("part_delta", {"delta": "hi"})) == []
    assert projector.handle(_internal("part_start", {"part": {"part_kind": "text", "content": "hi"}})) == []
    assert (
        projector.handle(
            _internal(
                "output_tool_call",
                {"part": {"part_kind": "tool-call", "tool_call_id": "out-1", "tool_name": "final", "args": {}}},
            )
        )
        == []
    )
    assert (
        projector.handle(
            _internal(
                "output_tool_result",
                {
                    "part": {
                        "part_kind": "tool-return",
                        "tool_call_id": "out-1",
                        "tool_name": "final",
                        "content": "done",
                        "outcome": "success",
                    }
                },
            )
        )
        == []
    )
    assert projector.finish("succeeded") == []


def test_retry_prompt_result_marks_call_failed() -> None:
    projector = _projector()

    projector.handle(_tool_call("call-1", args={"bad": True}))
    retried = projector.handle(_retry_result("call-1", content="arguments failed validation"))

    assert len(retried) == 1
    assert retried[0].status == "failed"
    assert retried[0].error == "arguments failed validation"
    assert retried[0].data.tool_output == ""


def test_tool_return_failure_outcome_marks_call_failed_with_output_as_error() -> None:
    projector = _projector()

    projector.handle(_tool_call("call-1"))
    failed = projector.handle(_tool_result("call-1", outcome="failure", content="command not found"))

    assert len(failed) == 1
    assert failed[0].status == "failed"
    assert failed[0].error == "command not found"
    assert failed[0].data.tool_output == "command not found"


def test_early_shell_part_start_then_call_then_result_emits_three_phases() -> None:
    projector = _projector()

    previewed = projector.handle(_part_start("call-1", args={"script": "ls"}))
    assert len(previewed) == 1
    assert previewed[0].status == "started"
    assert previewed[0].id == "run-1:call-1"
    assert json.loads(previewed[0].data.tool_input) == {"script": "ls"}

    running = projector.handle(_tool_call("call-1", args={"script": "ls -la", "timeout": 30}))
    assert len(running) == 1
    assert running[0].id == previewed[0].id
    assert running[0].status == "running"
    assert json.loads(running[0].data.tool_input) == {"script": "ls -la", "timeout": 30}

    finished = projector.handle(_tool_result("call-1", content="a.txt"))
    assert len(finished) == 1
    assert finished[0].id == previewed[0].id
    assert finished[0].status == "succeeded"
    assert finished[0].data.tool_input == running[0].data.tool_input


def test_generic_tool_call_has_no_early_started_phase() -> None:
    projector = _projector()

    assert projector.handle(_part_start("call-1", tool_name="web_search", args={"q": "dify"})) == []

    running = projector.handle(_tool_call("call-1", tool_name="web_search", args={"q": "dify docs"}))
    assert len(running) == 1
    assert running[0].status == "running"
    assert running[0].data.tool_name == "web_search"

    finished = projector.handle(_tool_result("call-1", tool_name="web_search", content="docs"))
    assert finished[0].status == "succeeded"


def test_early_part_start_rejects_non_shell_and_incomplete_payloads() -> None:
    projector = _projector()

    assert projector.handle(_part_start("call-1", tool_name="web_search")) == []
    assert projector.handle(_part_start("call-2", part_kind="text")) == []
    assert (
        projector.handle(
            _internal(
                "part_start",
                {"part": {"part_kind": "tool-call", "tool_name": "shell_run", "args": {}}},
            )
        )
        == []
    )
    assert (
        projector.handle(
            _internal(
                "part_start",
                {"part": {"part_kind": "tool-call", "tool_call_id": "call-3", "args": {}}},
            )
        )
        == []
    )
    assert projector.finish("succeeded") == []


def test_late_early_start_does_not_regress_running_or_terminal() -> None:
    projector = _projector()

    projector.handle(_tool_call("call-1", args={"script": "ls -la"}))
    assert projector.handle(_part_start("call-1", args={"script": "ls"})) == []

    projector.handle(_tool_result("call-1", content="a.txt"))
    assert projector.handle(_part_start("call-1", args={"script": "ls"})) == []
    assert projector.finish("succeeded") == []


def test_duplicate_running_start_does_not_duplicate_or_regress() -> None:
    projector = _projector()

    first = projector.handle(_tool_call("call-1", args={"script": "ls"}))
    assert len(first) == 1
    assert first[0].status == "running"
    assert projector.handle(_tool_call("call-1", args={"script": "pwd"})) == []
    assert projector.handle(_part_start("call-1", args={"script": "ls"})) == []


def test_unmatched_result_still_emits_one_completed_snapshot() -> None:
    projector = _projector()

    finished = projector.handle(_tool_result("orphan-1", tool_name="web_search", content="results"))
    assert len(finished) == 1
    assert finished[0].status == "succeeded"
    assert finished[0].data.tool_input == ""
    assert projector.handle(_tool_result("orphan-1")) == []


def test_result_event_accepts_result_and_top_level_payload_shapes() -> None:
    projector = _projector()
    projector.handle(_tool_call("call-1"))
    projector.handle(_tool_call("call-2"))
    projector.handle(_tool_call("call-3"))

    via_result = projector.handle(
        _internal(
            "function_tool_result",
            {
                "result": {
                    "tool_call_id": "call-1",
                    "tool_name": "shell_run",
                    "content": "via-result",
                }
            },
        )
    )
    assert len(via_result) == 1
    assert via_result[0].status == "succeeded"
    assert via_result[0].data.tool_output == "via-result"

    via_top_level = projector.handle(
        _internal(
            "function_tool_result",
            {
                "tool_call_id": "call-2",
                "tool_name": "shell_run",
                "content": "via-top-level",
            },
        )
    )
    assert len(via_top_level) == 1
    assert via_top_level[0].status == "succeeded"
    assert via_top_level[0].data.tool_output == "via-top-level"

    via_bare_part = projector.handle(
        _internal(
            "function_tool_result",
            {
                "part": {
                    "tool_call_id": "call-3",
                    "tool_name": "shell_run",
                    "content": "via-bare-part",
                }
            },
        )
    )
    assert len(via_bare_part) == 1
    assert via_bare_part[0].status == "succeeded"
    assert via_bare_part[0].data.tool_output == "via-bare-part"


def test_result_event_does_not_infer_kind_for_declared_unknown_part_kind() -> None:
    projector = _projector()
    projector.handle(_tool_call("call-1"))

    ignored = projector.handle(
        _internal(
            "function_tool_result",
            {
                "part": {
                    "part_kind": "text",
                    "tool_call_id": "call-1",
                    "tool_name": "shell_run",
                    "content": "not a tool return",
                }
            },
        )
    )
    assert ignored == []
    assert projector.finish("succeeded")[0].status == "failed"


def test_unmatched_result_without_tool_name_is_rejected() -> None:
    projector = _projector()

    assert (
        projector.handle(
            _internal(
                "function_tool_result",
                {"tool_call_id": "orphan-1", "content": "no name"},
            )
        )
        == []
    )
    assert (
        projector.handle(
            _internal(
                "function_tool_result",
                {"part": {"part_kind": "tool-return", "tool_call_id": "orphan-2", "content": "no name"}},
            )
        )
        == []
    )
    assert projector.finish("succeeded") == []


def test_finish_error_is_bounded() -> None:
    projector = _projector()
    projector.handle(_tool_call("call-1"))

    closed = projector.finish("failed", error="e" * (_TOOL_FIELD_LIMIT * 2))
    assert len(closed[0].error or "") <= _TOOL_FIELD_LIMIT


def test_finish_closes_unfinished_started_and_running_calls() -> None:
    projector = _projector()

    projector.handle(_part_start("call-preview", args={"script": "ls"}))
    projector.handle(_tool_call("call-running", args={"command": "pwd"}))
    projector.handle(_tool_call("call-done"))
    projector.handle(_tool_result("call-done"))

    closed = projector.finish("succeeded")
    assert [activity.id for activity in closed] == ["run-1:call-preview", "run-1:call-running"]
    assert [activity.status for activity in closed] == ["failed", "failed"]
    assert all(activity.error == "Tool call did not return a result." for activity in closed)
    assert projector.finish("succeeded") == []


def test_finish_failed_and_cancelled_propagate_error() -> None:
    failed_projector = _projector()
    failed_projector.handle(_tool_call("call-1"))
    failed = failed_projector.finish("failed", error="backend exploded")
    assert failed[0].status == "failed"
    assert failed[0].error == "backend exploded"

    cancelled_projector = _projector()
    cancelled_projector.handle(_tool_call("call-1"))
    cancelled = cancelled_projector.finish("cancelled", error="user stopped")
    assert cancelled[0].status == "cancelled"
    assert cancelled[0].error == "user stopped"


def test_builtin_tool_part_start_events_project_activity() -> None:
    projector = _projector()

    running = projector.handle(
        _internal(
            "part_start",
            {
                "part": {
                    "part_kind": "builtin-tool-call",
                    "tool_call_id": "builtin-1",
                    "tool_name": "web_search",
                    "args": {"query": "dify"},
                }
            },
        )
    )
    assert len(running) == 1
    assert running[0].status == "running"
    assert running[0].data.tool_name == "web_search"

    finished = projector.handle(
        _internal(
            "part_start",
            {
                "part": {
                    "part_kind": "builtin-tool-return",
                    "tool_call_id": "builtin-1",
                    "tool_name": "web_search",
                    "content": "search results",
                    "outcome": "success",
                }
            },
        )
    )
    assert len(finished) == 1
    assert finished[0].status == "succeeded"
    assert finished[0].data.tool_output == "search results"


def test_malformed_payloads_and_missing_ids_are_ignored() -> None:
    projector = _projector()

    assert projector.handle(_internal("function_tool_call", {"unexpected": True})) == []
    assert projector.handle(_internal("function_tool_call", {"part": "not-a-dict"})) == []
    assert (
        projector.handle(
            _internal(
                "function_tool_call",
                {"part": {"part_kind": "tool-call", "tool_name": "shell_run", "args": {}}},
            )
        )
        == []
    )
    assert (
        projector.handle(
            _internal(
                "function_tool_call",
                {"part": {"part_kind": "tool-call", "tool_call_id": "call-1", "args": {}}},
            )
        )
        == []
    )
    assert projector.handle(_internal("function_tool_result", {"part": {"part_kind": "unknown"}})) == []
    assert projector.finish("succeeded") == []


def test_large_tool_fields_are_bounded() -> None:
    projector = _projector()

    big_input: dict[str, object] = {"blob": "x" * (_TOOL_FIELD_LIMIT * 2)}
    big_output = "y" * (_TOOL_FIELD_LIMIT * 2)
    started = projector.handle(_tool_call("call-1", args=big_input))[0]
    finished = projector.handle(_tool_result("call-1", content=big_output))[0]

    assert len(started.data.tool_input) <= _TOOL_FIELD_LIMIT
    assert len(finished.data.tool_output) <= _TOOL_FIELD_LIMIT
    assert started.data.tool_input.startswith('{"blob": "xxx')
    assert finished.data.tool_output == "y" * _TOOL_FIELD_LIMIT


def test_identity_separates_runs_and_call_ids() -> None:
    projector = _projector()

    a = projector.handle(_tool_call("call-1", run_id="run-1"))[0]
    b = projector.handle(_tool_call("call-1", run_id="run-2"))[0]
    assert a.id == "run-1:call-1"
    assert b.id == "run-2:call-1"
    assert a.id != b.id


def test_real_pydantic_ai_stream_events_through_adapter() -> None:
    adapter = AgentBackendRunEventAdapter()
    projector = _projector()

    public_events = [
        PydanticAIStreamRunEvent(
            id="e-0",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=PartStartEvent(
                index=0,
                part=ToolCallPart(tool_name="shell_run", args={"script": "pwd"}, tool_call_id="call-9"),
            ),
        ),
        PydanticAIStreamRunEvent(
            id="e-1",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=FunctionToolCallEvent(
                part=ToolCallPart(
                    tool_name="shell_run",
                    args={"script": "pwd", "timeout": 30},
                    tool_call_id="call-9",
                )
            ),
        ),
        PydanticAIStreamRunEvent(
            id="e-2",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=FunctionToolResultEvent(
                part=ToolReturnPart(tool_name="shell_run", content="/workspace", tool_call_id="call-9")
            ),
        ),
        PydanticAIStreamRunEvent(
            id="e-3",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=OutputToolCallEvent(
                part=ToolCallPart(tool_name="final_result", args={"answer": "done"}, tool_call_id="out-1")
            ),
        ),
        PydanticAIStreamRunEvent(
            id="e-4",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=PartDeltaEvent(
                index=0,
                delta=TextPartDelta(content_delta="thinking"),
            ),
        ),
    ]

    activities = []
    for public_event in public_events:
        for internal_event in adapter.adapt(public_event):
            if isinstance(internal_event, AgentBackendStreamInternalEvent):
                activities.extend(projector.handle(internal_event))

    assert [a.status for a in activities] == ["started", "running", "succeeded"]
    assert activities[0].id == "run-1:call-9"
    assert activities[0].data.tool_name == "shell_run"
    assert json.loads(activities[0].data.tool_input) == {"script": "pwd"}
    assert activities[1].status == "running"
    assert json.loads(activities[1].data.tool_input) == {"script": "pwd", "timeout": 30}
    assert activities[2].data.tool_output == "/workspace"
    assert projector.finish("succeeded") == []


def test_retried_tool_return_through_adapter_fails_call() -> None:
    """A native retried result must close the call with feedback and no tool output."""
    adapter = AgentBackendRunEventAdapter()
    projector = _projector()

    events = [
        PydanticAIStreamRunEvent(
            id="e-1",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=FunctionToolCallEvent(
                part=ToolCallPart(tool_name="shell_run", args={"command": 42}, tool_call_id="call-7")
            ),
        ),
        PydanticAIStreamRunEvent(
            id="e-2",
            run_id="run-1",
            created_at=_CREATED_AT,
            data=FunctionToolResultEvent(
                part=ToolReturnPart(
                    content="command must be a string", tool_name="shell_run", tool_call_id="call-7", outcome="retried"
                )
            ),
        ),
    ]

    activities = []
    for public_event in events:
        for internal_event in adapter.adapt(public_event):
            if isinstance(internal_event, AgentBackendStreamInternalEvent):
                activities.extend(projector.handle(internal_event))

    assert [a.status for a in activities] == ["running", "failed"]
    assert activities[1].error == "command must be a string"
    assert activities[1].data.tool_output == ""


def test_action_logs_are_redacted_in_call_order_without_changing_stream_snapshots() -> None:
    """Reverse completions and nested JSON must not reorder calls or leak credentials."""
    projector = _projector()
    projector.handle(_tool_call("a", args={"headers": {"Authorization": "Bearer private"}, "query": "weather"}))
    projector.handle(_tool_call("b"))
    projector.handle(_tool_result("b", content="second"))
    (live,) = projector.handle(_tool_result("a", content='{"api_key":"private","result":"first"}', outcome="failure"))
    projector.finish("succeeded")
    metadata: dict[str, object] = {"attempt": 1}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    first, second = logs
    assert first["message_id"] == "run-1:a"
    assert first["status"] == "failed"
    assert first["metadata"]["attempt"] == 1
    assert json.loads(first["data"]["tool_input"])["query"] == "weather"
    assert json.loads(first["data"]["tool_output"])["result"] == "first"
    assert first["error"] == first["data"]["tool_output"]
    assert second["message_id"] == "run-1:b"
    assert second["data"]["tool_output"] == "second"
    assert "private" not in json.dumps(metadata)
    assert "private" in live.data.tool_input


def test_action_log_budget_applies_across_attempts() -> None:
    """Multiple runs must share a bounded history even when outputs are large."""
    metadata = {}
    for attempt in range(2):
        projector = _projector()
        for index in range(32):
            projector.handle(_tool_result(str(index), run_id=str(attempt), content="x" * 16384))
        projector.finish("succeeded")
        projector.append_action_logs(metadata)
    assert metadata["action_logs_truncated"] is True
    assert 0 < len(json.dumps(metadata["action_logs"])) <= 256 * 1024
    assert metadata["action_logs"][0]["message_id"] == "0:0"


def test_action_logs_redact_prefixed_headers_and_quoted_credentials_in_errors() -> None:
    """Header aliases and JSON inside diagnostic text must be safe in both persisted error fields."""
    projector = _projector()
    headers = {"X-API-Key": "private", "Proxy-Authorization": "private", "X_ApiKey": "private", "Accept": "text/plain"}
    projector.handle(_tool_call("a", args={"headers": headers}))
    error = """HTTP error: {"password":"private"}
details: 'X-Api-Key' = 'private'"""
    projector.handle(_tool_result("a", content=error, outcome="failure"))
    projector.finish("failed")
    metadata = {}
    projector.append_action_logs(metadata)
    (action,) = metadata["action_logs"]
    stored_headers = json.loads(action["data"]["tool_input"])["headers"]
    assert stored_headers == {
        **headers,
        "X-API-Key": "[REDACTED]",
        "Proxy-Authorization": "[REDACTED]",
        "X_ApiKey": "[REDACTED]",
    }
    assert action["error"].startswith("HTTP error:")
    assert action["error"] == action["data"]["tool_output"]
    assert "private" not in json.dumps(metadata)


def test_action_log_long_key_like_text_is_preserved() -> None:
    """Repeated key fragments without assignments must be handled in a single scan."""
    projector = _projector()
    text = "token-" * 2500
    projector.handle(_tool_result("a", content=text))
    projector.finish("succeeded")
    metadata = {}
    projector.append_action_logs(metadata)
    assert metadata["action_logs"][0]["data"]["tool_output"] == text


def test_action_log_limits_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Positive limits are read from the environment and invalid limits fail validation."""
    monkeypatch.setenv("AGENT_V2_ACTION_LOG_MAX_BYTES", "4096")
    monkeypatch.setenv("AGENT_V2_ACTION_LOG_MAX_COUNT", "3")
    settings = WorkflowConfig()
    assert settings.AGENT_V2_ACTION_LOG_MAX_BYTES == 4096
    assert settings.AGENT_V2_ACTION_LOG_MAX_COUNT == 3
    monkeypatch.setenv("AGENT_V2_ACTION_LOG_MAX_COUNT", "0")
    with pytest.raises(ValueError, match="AGENT_V2_ACTION_LOG_MAX_COUNT"):
        WorkflowConfig()


def test_action_log_stored_size_budget_and_retry_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    """Chinese text fits at its stored, escaped size, then yields space to a later failure across attempts."""
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", 2400)
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_COUNT", 2)
    metadata = {}
    first = _projector()
    first.handle(_tool_result("a", content="中文" * 160))
    first.append_action_logs(metadata)
    assert metadata["action_logs"][0]["data"]["tool_output"] == "中文" * 160
    assert "action_logs_truncated" not in metadata
    second = _projector()
    second.handle(_tool_result("b", run_id="retry", content="timeout", outcome="failure"))
    second.handle(_tool_result("c", run_id="retry"))
    second.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert [row["message_id"] for row in logs] == ["run-1:a", "retry:b"]
    assert logs[1]["status"] == "failed"
    assert logs[1]["error"] == "timeout"
    assert metadata["action_logs_truncated"] is True
    assert len(json.dumps(logs)) <= 2400


def test_action_log_budget_counts_escaped_non_ascii_as_stored() -> None:
    """Text that fits in raw UTF-8 but not once escaped for storage is cut."""
    content = "中文" * 160
    projector = _projector()
    projector.handle(_tool_result("a", content=content))
    probe: dict[str, object] = {}
    projector.append_action_logs(probe)
    stored = json.dumps(probe["action_logs"])
    utf8 = len(json.dumps(probe["action_logs"], ensure_ascii=False).encode())
    assert utf8 < len(stored)
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", utf8)
        metadata: dict[str, object] = {}
        projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert (action["data"]["tool_output"], action["data"]["tool_output_truncated"]) == ("", True)
    assert len(json.dumps(logs)) <= utf8


def test_action_log_large_error_preserves_other_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep all summaries and valid UTF-8 prefixes even with JSON escaping and very long errors."""
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", 1200)
    metadata = {}
    for index in range(3):
        projector = _projector()
        projector.handle(_tool_result(str(index), content='错"误' * 2000, outcome="failure"))
        projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert len(logs) == 3
    assert all(row["error"].startswith("错") and row["label"] == "shell_run" for row in logs)
    assert len(json.dumps(logs)) <= 1200
    assert metadata["action_logs_truncated"] is True


@pytest.mark.parametrize("limit", [1, 2, 32])
def test_action_log_budget_smaller_than_one_summary(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """An unrepresentable call must be omitted without dropping unrelated metadata."""
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", limit)
    projector = _projector()
    projector.handle(_tool_result("a"))
    metadata = {"attempt": 1}
    projector.append_action_logs(metadata)
    assert metadata == {"attempt": 1, "action_logs_truncated": True}


def test_action_logs_preserve_bracketed_text_and_token_metrics() -> None:
    """Non-JSON text starting with brackets or token counts must stay readable while redacting secrets."""
    projector = _projector()
    projector.handle(_tool_call("a", args={"script": "[ -f a.txt ] && echo ok", "api_key": "private"}))
    error = (
        "[ERROR] max_tokens=4096 exceeded context window\n"
        "[INFO] Authorization: Bearer private\n"
        "token bearer\n"
        "failed to complete"
    )
    projector.handle(_tool_result("a", content=error, outcome="failure"))
    projector.finish("failed")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    stored_input = json.loads(action["data"]["tool_input"])
    assert stored_input == {"script": "[ -f a.txt ] && echo ok", "api_key": "[REDACTED]"}
    assert "[ERROR] max_tokens=4096 exceeded context window" in action["error"]
    assert "[INFO] Authorization:[REDACTED]" in action["error"]
    assert "token bearer\nfailed to complete" in action["error"]
    assert "private" not in json.dumps(metadata)


def test_action_logs_preserve_oversized_json_and_redact_malformed_json() -> None:
    """Oversized JSON payloads must keep redacted prefixes instead of being replaced by a placeholder."""
    projector = _projector()
    (live_call,) = projector.handle(
        _tool_call("a", args={"api_key": "private", "payload": "a" * (_TOOL_FIELD_LIMIT + 100)})
    )
    oversized_output = json.dumps({"secret": "private", "items": "b" * (_TOOL_FIELD_LIMIT + 100)})
    projector.handle(_tool_result("a", content=oversized_output))
    projector.handle(_tool_call("b", args={"note": "[2026-12-08] done"}))
    projector.handle(_tool_result("b", content='{"password":"private", broken'))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    first, second = logs
    assert '"api_key": "[REDACTED]"' in first["data"]["tool_input"]
    assert '"payload": "aaaa' in first["data"]["tool_input"]
    assert len(first["data"]["tool_input"]) == _TOOL_FIELD_LIMIT
    assert '"secret": "[REDACTED]"' in first["data"]["tool_output"]
    assert '"items": "bbbb' in first["data"]["tool_output"]
    assert len(first["data"]["tool_output"]) == _TOOL_FIELD_LIMIT
    assert json.loads(second["data"]["tool_input"]) == {"note": "[2026-12-08] done"}
    assert second["data"]["tool_output"] == '{"password":[REDACTED]'
    assert "private" not in json.dumps(metadata)
    assert "private" in live_call.data.tool_input


def _clock(monkeypatch: pytest.MonkeyPatch, *readings: float) -> None:
    """Allow exactly the given monotonic readings so an extra reading fails the test."""
    monkeypatch.setattr(tool_activity, "monotonic", iter(readings).__next__)


def _not_executed_metadata() -> JsonValue:
    return {
        "dify_tool_call_limit": {
            "tool_identity": "operation",
            "limit": 1,
            "used": 1,
            "execution_status": "not_executed",
            "reason": "call_limit_reached",
        }
    }


@pytest.mark.parametrize(
    ("result", "status"),
    [
        pytest.param(_tool_result("a", content="ok"), "succeeded", id="succeeded"),
        pytest.param(_tool_result("a", content="boom", outcome="failure"), "failed", id="failed"),
        pytest.param(_retry_result("a"), "failed", id="retry-prompt"),
        pytest.param(_tool_result("a", metadata=_not_executed_metadata()), "not_executed", id="not-executed"),
    ],
)
def test_elapsed_time_is_recorded_only_on_the_terminal_snapshot(
    monkeypatch: pytest.MonkeyPatch, result: AgentBackendStreamInternalEvent, status: str
) -> None:
    """Duration runs from the first event seen for a call to its terminal status, in seconds."""
    _clock(monkeypatch, 5.0, 6.23456)
    projector = _projector()
    (running,) = projector.handle(_tool_call("a"))
    (terminal,) = projector.handle(result)
    assert running.metadata.elapsed_time is None
    assert "elapsed_time" not in running.metadata.model_dump(mode="json")
    assert terminal.status == status
    assert terminal.metadata.elapsed_time == 1.235
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    assert logs[0]["metadata"] == {"agent_node_version": "2", "kind": "tool", "elapsed_time": 1.235, "attempt": 0}


def test_elapsed_time_starts_at_the_early_preview_and_is_not_restamped() -> None:
    """Promotion to running keeps the start time, and duplicate results keep the first duration."""
    projector = _projector()
    with pytest.MonkeyPatch.context() as monkeypatch:
        _clock(monkeypatch, 1.0, 4.5)
        projector.handle(_part_start("a"))
        projector.handle(_tool_call("a"))
        (terminal,) = projector.handle(_tool_result("a"))
        assert projector.handle(_tool_result("a")) == []
    assert terminal.metadata.elapsed_time == 3.5


@pytest.mark.parametrize("finish_status", ["failed", "cancelled"])
def test_elapsed_time_is_recorded_when_finish_closes_unfinished_calls(
    monkeypatch: pytest.MonkeyPatch, finish_status: FinishStatus
) -> None:
    _clock(monkeypatch, 2.0, 2.0004)
    projector = _projector()
    projector.handle(_tool_call("a"))
    (closed,) = projector.finish(finish_status)
    assert closed.status == finish_status
    assert closed.metadata.elapsed_time == 0.0


def test_unmatched_result_has_zero_elapsed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A result without a seen call starts and ends at the same event."""
    _clock(monkeypatch, 7.0, 7.0)
    (terminal,) = _projector().handle(_tool_result("orphan"))
    assert terminal.metadata.elapsed_time == 0.0


def test_prepared_icons_appear_on_every_snapshot_and_in_history() -> None:
    """Icons are frozen at preparation, keyed by tool name, and absent for tools without one."""
    icons: dict[str, str | EmojiIconDict] = {
        "search": {"background": "#FFEAD5", "content": "🔍"},
        "shell_run": "https://console.example.com/icon.svg",
    }
    projector = WorkflowAgentToolActivityProjector(
        node_id="agent-node", node_execution_id="exec-1", node_title="Research agent", tool_icons=icons
    )
    icons["search"] = "changed after prepare"
    (running,) = projector.handle(_tool_call("a", tool_name="search"))
    (succeeded,) = projector.handle(_tool_result("a", tool_name="search"))
    (failed,) = projector.handle(_tool_result("b", content="boom", outcome="failure"))
    (unknown,) = projector.handle(_tool_call("c", tool_name="unknown"))
    (not_executed,) = projector.handle(_tool_result("d", tool_name="search", metadata=_not_executed_metadata()))
    assert running.metadata.icon == succeeded.metadata.icon == {"background": "#FFEAD5", "content": "🔍"}
    assert not_executed.metadata.icon == {"background": "#FFEAD5", "content": "🔍"}
    assert failed.metadata.icon == "https://console.example.com/icon.svg"
    assert unknown.metadata.icon is None
    assert "icon" not in unknown.metadata.model_dump(mode="json")
    projector.finish("failed")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    assert [log["metadata"].get("icon") for log in logs] == [
        {"background": "#FFEAD5", "content": "🔍"},
        "https://console.example.com/icon.svg",
        None,
        {"background": "#FFEAD5", "content": "🔍"},
    ]
    assert "icon" not in logs[2]["metadata"]


@pytest.mark.parametrize(
    ("args", "content", "input_truncated", "output_truncated"),
    [
        pytest.param({"q": "x"}, "x" * _TOOL_FIELD_LIMIT, False, False, id="at-limit"),
        pytest.param({"q": "x" * _TOOL_FIELD_LIMIT}, "y" * (_TOOL_FIELD_LIMIT + 1), True, True, id="over-limit"),
        pytest.param({"q": "x"}, json.dumps({"rows": ["y" * _TOOL_FIELD_LIMIT]}), False, True, id="oversized-json"),
    ],
)
def test_field_limit_marks_truncated_fields_live_and_in_history(
    args: dict[str, object], content: str, input_truncated: bool, output_truncated: bool
) -> None:
    """Only fields the 16K limit actually shortened carry a marker; complete fields carry none."""
    projector = _projector()
    (running,) = projector.handle(_tool_call("a", args=args))
    (finished,) = projector.handle(_tool_result("a", content=content))
    live = finished.data.model_dump(mode="json")
    assert running.data.tool_input_truncated is input_truncated
    assert live.get("tool_input_truncated", False) is input_truncated
    assert live.get("tool_output_truncated", False) is output_truncated
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert action["data"].get("tool_input_truncated", False) is input_truncated
    assert action["data"].get("tool_output_truncated", False) is output_truncated
    assert len(action["data"]["tool_output"]) <= _TOOL_FIELD_LIMIT
    if not output_truncated:
        assert "tool_output_truncated" not in action["data"]
        assert action["data"]["tool_output"] == content


def test_history_marks_output_that_grows_past_the_field_limit_after_redaction() -> None:
    """Compact JSON within the live limit can exceed it once redacted and re-serialized."""
    content = json.dumps({"api_key": "k", "items": ["v"] * (_TOOL_FIELD_LIMIT // 5)}, separators=(",", ":"))
    assert len(content) <= _TOOL_FIELD_LIMIT
    projector = _projector()
    (finished,) = projector.handle(_tool_result("a", content=content))
    assert finished.data.tool_output_truncated is False
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert action["data"]["tool_output_truncated"] is True
    assert len(action["data"]["tool_output"]) == _TOOL_FIELD_LIMIT


def test_budget_empties_unfit_inputs_and_outputs_and_marks_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """Budget-cut details become empty with a marker, and markers count toward the limit."""
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", 2048)
    _clock(monkeypatch, 0.0, 1.5, 2.0, 2.25, 3.0, 3.0)
    projector = WorkflowAgentToolActivityProjector(
        node_id="agent-node",
        node_execution_id="exec-1",
        node_title="Research agent",
        tool_icons={"shell_run": {"background": "#FFEAD5", "content": "🐚"}},
    )
    projector.handle(_tool_call("ok", args={"q": "small"}))
    projector.handle(_tool_result("ok", content=json.dumps({"rows": ["r" * 50] * 40})))
    projector.handle(_tool_call("bad", args={"q": "i" * 3000}))
    projector.handle(_retry_result("bad", content="E" * 100))
    projector.handle(_tool_result("skipped", metadata=_not_executed_metadata()))
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    ok, bad, skipped = logs

    assert metadata["action_logs_truncated"] is True
    assert len(json.dumps([ok, bad, skipped])) <= 2048
    assert all("elapsed_time" in log["metadata"] and "icon" in log["metadata"] for log in (ok, bad, skipped))
    assert ok["data"]["tool_input"] == '{"q": "small"}'
    assert "tool_input_truncated" not in ok["data"]
    assert (ok["data"]["tool_output"], ok["data"]["tool_output_truncated"]) == ("", True)
    assert (bad["data"]["tool_input"], bad["data"]["tool_input_truncated"]) == ("", True)
    assert bad["status"] == "failed"
    assert bad["error"] == "E" * 100
    assert "tool_output_truncated" not in bad["data"]
    assert skipped["status"] == "not_executed"
    assert skipped["data"]["tool_output"] == "file.txt"
    assert "tool_output_truncated" not in skipped["data"]


def test_budget_markers_survive_rebalancing_across_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A retry can push an earlier full output out; the earlier call then records the cut."""
    monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", 1200)
    metadata: dict[str, object] = {"attempt": 0}
    first = _projector()
    first.handle(_tool_result("a", content="a" * 400))
    first.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (saved,) = logs
    assert saved["data"]["tool_output"] == "a" * 400
    assert "tool_output_truncated" not in saved["data"]

    metadata["attempt"] = 1
    second = _projector()
    second.handle(_tool_result("b", run_id="retry", content="b" * 400))
    second.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    earlier, retry = logs
    assert [earlier["metadata"]["attempt"], retry["metadata"]["attempt"]] == [0, 1]
    assert (earlier["data"]["tool_output"], earlier["data"]["tool_output_truncated"]) == ("", True)
    assert retry["data"]["tool_output"] == "b" * 400
    assert "tool_output_truncated" not in retry["data"]
    assert metadata["action_logs_truncated"] is True
    assert len(json.dumps([earlier, retry])) <= 1200


def test_budget_fits_every_limit_including_markers_icons_and_durations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every retained call fits once markers are added, and each detail is either whole or emptied and marked."""
    payloads = [("a", "x" * 120), ("b", "y" * 90), ("c", "z" * 60)]
    for limit in range(200, 1600, 3):
        monkeypatch.setattr(dify_config, "AGENT_V2_ACTION_LOG_MAX_BYTES", limit)
        projector = WorkflowAgentToolActivityProjector(
            node_id="agent-node",
            node_execution_id="exec-1",
            node_title="Research agent",
            tool_icons={"shell_run": "https://console.example.com/icon.svg"},
        )
        for call_id, text in payloads:
            projector.handle(_tool_call(call_id, args={"q": text}))
            projector.handle(_tool_result(call_id, content=text))
        metadata: dict[str, object] = {}
        projector.append_action_logs(metadata)
        logs = metadata.get("action_logs", [])
        assert isinstance(logs, list)
        assert len(json.dumps(logs)) <= limit, limit
        for log, (_, text) in zip(logs, payloads, strict=False):
            assert log["data"]["tool_output"] in ("", text)
            assert log["data"].get("tool_output_truncated", False) is (log["data"]["tool_output"] == "")
            assert log["data"].get("tool_input_truncated", False) is (log["data"]["tool_input"] == "")


def test_action_logs_keep_token_usage_counters_in_json_while_redacting_credentials() -> None:
    """Allowlisted usage keys stay readable in decoded JSON; real token and key fields are still withheld."""
    projector = _projector()
    projector.handle(_tool_call("a", args={"max_tokens": 100, "api_key_v2": "private"}))
    projector.handle(
        _tool_result(
            "a",
            content=json.dumps({"max_tokens": 100, "usage": {"total_tokens": 5}, "auth": {"access_token": "private"}}),
        )
    )
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert json.loads(action["data"]["tool_input"]) == {"max_tokens": 100, "api_key_v2": "[REDACTED]"}
    assert json.loads(action["data"]["tool_output"]) == {
        "max_tokens": 100,
        "usage": {"total_tokens": 5},
        "auth": {"access_token": "[REDACTED]"},
    }
    assert "private" not in json.dumps(metadata)


@pytest.mark.parametrize(
    "key", ["privateKey", "private_key", "passwd", "cookies", "access_key", "AWS_ACCESS_KEY_ID", "X-Api-Key"]
)
def test_action_logs_redact_additional_credential_keys(key: str) -> None:
    projector = _projector()
    projector.handle(_tool_call("a", args={key: "private", "tokenizer": "cl100k", "max_tokens": 10}))
    projector.handle(_tool_result("a", content=f"{key}=private\nmax_tokens=10"))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert json.loads(action["data"]["tool_input"]) == {key: "[REDACTED]", "tokenizer": "cl100k", "max_tokens": 10}
    assert action["data"]["tool_output"] == f"{key}=[REDACTED]\nmax_tokens=10"


def test_action_logs_redact_sensitive_name_value_pairs_only() -> None:
    """A header list hides values whose name is a credential and keeps ordinary headers readable."""
    headers = [
        {"name": "X-Api-Key", "value": "private"},
        {"key": "Authorization", "value": "private"},
        {"name": "Accept", "value": "application/json"},
        {"name": "tokenizer", "value": "cl100k"},
    ]
    projector = _projector()
    projector.handle(_tool_call("a", args={"headers": headers}))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert json.loads(action["data"]["tool_input"])["headers"] == [
        {"name": "X-Api-Key", "value": "[REDACTED]"},
        {"key": "Authorization", "value": "[REDACTED]"},
        {"name": "Accept", "value": "application/json"},
        {"name": "tokenizer", "value": "cl100k"},
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("connect postgres://admin:hunter2@db/x", "connect postgres://admin:[REDACTED]@db/x"),
        ("curl -u admin:hunter2 https://api.example.com", "curl -u admin:[REDACTED] https://api.example.com"),
        ("curl --user=admin:hunter2 x", "curl --user=admin:[REDACTED] x"),
        ("curl https://api.example.com/v1:run", "curl https://api.example.com/v1:run"),
    ],
)
def test_action_logs_redact_passwords_in_urls_and_user_flags(text: str, expected: str) -> None:
    projector = _projector()
    projector.handle(_tool_call("a", args={"script": text}))
    projector.handle(_tool_result("a", content=text))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    assert json.loads(action["data"]["tool_input"]) == {"script": expected}
    assert action["data"]["tool_output"] == expected


def _nested(levels: int) -> dict[str, object]:
    value: dict[str, object] = {"leaf": "v"}
    for _ in range(levels):
        value = {"child": value}
    return value


@pytest.mark.parametrize(("levels", "truncated"), [(12, False), (20, True)])
def test_history_marks_fields_cut_by_the_nesting_depth_limit(levels: int, truncated: bool) -> None:
    projector = _projector()
    projector.handle(_tool_call("a", args=_nested(levels)))
    projector.handle(_tool_result("a", content=json.dumps(_nested(levels))))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    for key in ("tool_input", "tool_output"):
        assert ('"[truncated]"' in action["data"][key]) is truncated
        assert action["data"].get(f"{key}_truncated", False) is truncated


def test_history_keeps_json_strings_as_strings() -> None:
    """Embedded JSON text is redacted in place without becoming an object; unchanged text keeps its form."""
    projector = _projector()
    projector.handle(
        _tool_call("a", args={"body": '{"a":1}', "auth": '{"password":"private","user":"u"}', "note": "[1,2]"})
    )
    projector.handle(_tool_result("a", content='{"a":1,"b":[1,2]}'))
    projector.finish("succeeded")
    metadata: dict[str, object] = {}
    projector.append_action_logs(metadata)
    logs = metadata["action_logs"]
    assert isinstance(logs, list)
    (action,) = logs
    stored_input = json.loads(action["data"]["tool_input"])
    assert stored_input["body"] == '{"a":1}'
    assert stored_input["note"] == "[1,2]"
    assert isinstance(stored_input["auth"], str)
    assert json.loads(stored_input["auth"]) == {"password": "[REDACTED]", "user": "u"}
    assert action["data"]["tool_output"] == '{"a":1,"b":[1,2]}'
    assert "private" not in json.dumps(metadata)
