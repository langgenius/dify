"""Resolve paused nodes against their execution frames, including nested tool calls."""

import json
from dataclasses import dataclass

from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.container_state import CustomContainerRunState
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.ready_queue import StartTask

from .workflow_tool_container_types import WorkflowToolContainerPayload


def _is_agent_loop_payload(raw_payload: str) -> bool:
    try:
        parsed = json.loads(raw_payload)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("kind") == "agent_loop"


@dataclass(frozen=True)
class ApprovalFrame:
    node_id: str
    execution_id: str
    pool: VariablePool
    callers: tuple[tuple[str, WorkflowToolContainerPayload], ...]


def _frame(state: RuntimeState, task: StartTask, execution_id: str) -> ApprovalFrame:
    """Follow a deferred task to the root; reject broken or cyclic ancestry."""
    frame_id = task.frame_id
    seen: set[str] = set()
    callers = []
    pool = None
    while frame_id != ROOT_FRAME_ID:
        if frame_id in seen:
            raise ValueError("Cyclic frame ancestry")
        seen.add(frame_id)
        frame = state.get_container_frame(frame_id)
        if pool is None and isinstance(frame.runtime_data.variable_pool, VariablePool):
            pool = frame.runtime_data.variable_pool
        parent = state.get_container_run(frame.parent_invocation_id)
        if isinstance(parent, CustomContainerRunState) and not _is_agent_loop_payload(
            parent.payload
        ):
            payload = WorkflowToolContainerPayload.model_validate_json(parent.payload)
            callers.append((parent.node_id, payload))
        frame_id = parent.frame_id
    return ApprovalFrame(
        task.node_id,
        execution_id,
        pool or state.variable_pool,
        tuple(reversed(callers)),
    )


def deferred_executions(state: RuntimeState) -> list[ApprovalFrame]:
    """Read reentry tasks with an existing execution, preserving the queue even on error."""
    tasks = state.take_deferred_ready_tasks()
    try:
        return [
            _frame(state, task, execution.execution_id)
            for task in tasks
            if isinstance(task, StartTask)
            and (
                execution := state.graph_execution.node_executions.get(
                    (task.frame_id, task.node_id)
                )
            )
        ]
    finally:
        for task in tasks:
            state.defer_ready_task(task)
