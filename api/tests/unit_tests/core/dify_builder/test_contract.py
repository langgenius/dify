"""Contract enums for the Build/Edit slice.

Spec: docs/superpowers/specs/2026-08-21-dify-builder-full-flow-contract-design.md, §2/§6/§7.
"""

from typing import TYPE_CHECKING

import pytest
from pydantic import JsonValue, ValidationError

from controllers.console.dify_builder_fields import (
    DifyBuilderCreateChecklistFixSessionPayload,
    DifyBuilderCreateFixSessionPayload,
    DifyBuilderCreateSessionPayload,
    DifyBuilderStreamEventResponse,
    DifyBuilderSubmitActionPayload,
    DifyBuilderSubmitMessagePayload,
)
from core.dify_builder.contract import (
    Phase,
    RunStatus,
    post_canvas_action_id,
)
from core.dify_builder.state import PcState
from services.dify_builder.service import SessionView, _run_status
from services.dify_builder.wiring import session_view_to_dict

if TYPE_CHECKING:
    from pydantic import BaseModel


@pytest.mark.parametrize(
    ("state", "action_kind", "completed_state", "available_action_ids", "expected"),
    [
        ("build.await_repair", "approve_plan", "build.execution", ["run_test", "revert"], "run_test"),
        ("edit.await_repair", "approve_plan", "edit.apply_changes", ["run_affected_tests"], "run_affected_tests"),
        ("build.await_repair", "approve_repair", "build.execution", ["run_test"], "run_test"),
        ("edit.await_repair", "approve_repair", "edit.apply_changes", ["run_affected_tests"], "run_affected_tests"),
        ("fix.await_approval", "approve_repair", "fix.await_verify", ["run_validation"], None),
        ("build.await_repair", "cancel", "build.execution", ["run_test"], None),
        ("build.await_repair", "approve_repair", "build.await_repair", ["keep_draft", "revert"], None),
        ("edit.await_repair", "approve_repair", "edit.await_repair", ["keep_draft", "revert"], None),
        ("build.await_repair", "approve_repair", "build.await_repair", ["run_test"], None),
        ("edit.await_repair", "approve_repair", "edit.await_repair", ["run_affected_tests"], None),
        ("build.await_repair", "approve_repair", "build.execution", [], None),
        ("edit.await_repair", "approve_repair", "edit.apply_changes", ["recovery_continue", "restart"], None),
        ("build.await_repair", "approve_repair", "build.execution", ["check_recovery"], None),
        ("build.plan_approval", "approve_repair", "build.execution", ["run_test"], None),
    ],
)
def test_post_canvas_action_requires_an_applied_transition_and_available_follow_up(
    state: str,
    action_kind: str,
    completed_state: str,
    available_action_ids: list[str],
    expected: str | None,
) -> None:
    assert (
        post_canvas_action_id(
            state, action_kind, completed_state=completed_state, available_action_ids=available_action_ids
        )
        == expected
    )


def test_session_view_public_projection_excludes_engine_state() -> None:
    fix_session_view = SessionView(
        session_id="s1",
        app_id="a1",
        version=1,
        state="fix.diagnose",
        canvas_read_only=True,
        run_status=RunStatus.PROCESSING,
        interrupted=False,
        conversation_last_seq=-1,
    )
    d = session_view_to_dict(fix_session_view)
    assert d["phase"] in {p.value for p in Phase}
    assert isinstance(d["actions"], list)
    assert {"app_id", "state", "entry_mode", "decision", "checkpoint"}.isdisjoint(d)


def test_run_status_terminal_states() -> None:
    """Regression for the reviewer-found defect: PcState.BUILD_COMPLETE and
    PcState.EDIT_COMPLETE are terminal (spec §7.1/§7.2, run_status: complete)
    but are absent from both _WORKING and _WAITING and aren't SUCCESS/FAILED
    -- _run_status must special-case is_terminal() before the waiting/working
    checks, or these fall through to PROCESSING."""
    assert _run_status(PcState.SUCCESS) == RunStatus.COMPLETE
    assert _run_status(PcState.FAILED) == RunStatus.FAILED
    assert _run_status(PcState.BUILD_COMPLETE) == RunStatus.COMPLETE
    assert _run_status(PcState.EDIT_PUBLISH) == RunStatus.PROCESSING
    assert _run_status(PcState.EDIT_COMPLETE) == RunStatus.COMPLETE
    assert _run_status(PcState.FIX_DIAGNOSE) == RunStatus.PROCESSING  # working
    assert _run_status(PcState.FIX_AWAIT_DECISION) == RunStatus.WAITING_CONFIRMATION


def test_create_request_requires_edit_goal_and_one_fix_input() -> None:
    edit = DifyBuilderCreateSessionPayload.model_validate(
        {"app_id": "app-1", "scenario": "edit", "goal_text": "Tighten risk handling"}
    ).root
    assert edit.scenario == "edit"
    assert edit.goal_text == "Tighten risk handling"

    failed_run_fix = DifyBuilderCreateSessionPayload.model_validate(
        {"app_id": "app-1", "scenario": "fix", "failed_run_id": "run-1"}
    ).root
    assert isinstance(failed_run_fix, DifyBuilderCreateFixSessionPayload)
    assert failed_run_fix.failed_run_id == "run-1"

    checklist_fix = DifyBuilderCreateSessionPayload.model_validate(
        {
            "app_id": "app-1",
            "scenario": "fix",
            "checklist_errors": [
                {
                    "node_id": "n1",
                    "node_type": "llm",
                    "title": "Missing prompt",
                    "messages": ["prompt is required"],
                    "unconnected": False,
                    "plugin_missing": False,
                }
            ],
        }
    ).root
    assert isinstance(checklist_fix, DifyBuilderCreateChecklistFixSessionPayload)
    assert checklist_fix.checklist_errors[0].node_id == "n1"

    invalid_payloads: tuple[dict[str, object], ...] = (
        {"app_id": "app-1", "scenario": "edit"},
        {"app_id": "app-1", "scenario": "fix"},
        {"app_id": "app-1", "scenario": "fix", "checklist_errors": []},
    )
    for invalid in invalid_payloads:
        with pytest.raises(ValidationError):
            DifyBuilderCreateSessionPayload.model_validate(invalid)


def test_request_models_reject_legacy_response_mode() -> None:
    cases: tuple[tuple[type[BaseModel], dict[str, object]], ...] = (
        (
            DifyBuilderCreateSessionPayload,
            {
                "app_id": "app-1",
                "scenario": "build",
                "goal_text": "Build it",
                "response_mode": "streaming",
            },
        ),
        (
            DifyBuilderSubmitActionPayload,
            {
                "action_id": "run_verify",
                "payload": {},
                "base_version": 1,
                "base_app_revision": "hash-1",
                "response_mode": "streaming",
            },
        ),
        (
            DifyBuilderSubmitMessagePayload,
            {
                "text": "Continue",
                "base_version": 1,
                "client_turn_id": "turn-1",
                "response_mode": "streaming",
            },
        ),
    )

    for model, payload in cases:
        with pytest.raises(ValidationError):
            model.model_validate(payload)


def test_sse_union_returns_a_complete_progress_snapshot() -> None:
    event: dict[str, JsonValue] = {
        "event": "progress_snapshot",
        "data": {
            "session_id": "s1",
            "operation_id": "operation-1",
            "at_version": 3,
            "revision": 2,
            "reply_language": "zh-Hans",
            "execution": {
                "status": "running",
                "activities": [
                    {"id": "edit-inspect-workflow", "label": "检查工作流", "state": "done"},
                    {"id": "edit-analyze-impact", "label": "分析修改影响", "state": "active"},
                ],
            },
        },
    }

    decoded = DifyBuilderStreamEventResponse.model_validate(event).root

    assert decoded.event == "progress_snapshot"
    assert decoded.data.model_dump(mode="json", exclude_unset=True) == event["data"]


def test_conversation_item_event_rejects_assistant_text() -> None:
    with pytest.raises(ValidationError):
        DifyBuilderStreamEventResponse.model_validate(
            {
                "event": "conversation_item_appended",
                "data": {
                    "session_id": "s1",
                    "command_id": "command-1",
                    "item": {
                        "seq": 1,
                        "at_version": 2,
                        "kind": "assistant_turn",
                        "payload": {
                            "turn_id": "turn-1",
                            "stage_id": "build.plan_approval",
                            "execution": {"status": "completed"},
                            "reply_text": "This text belongs to agent_message.",
                        },
                    },
                },
            }
        )
