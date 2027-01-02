from __future__ import annotations

from unittest.mock import Mock

from core.app.apps.workflow.stop_aware_ready_queue import (
    StopAwareReadyQueue,
    attach_stop_aware_ready_queue,
)
from graphon.engine.ready_queue import StartTask
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.execution import GraphExecution


def _start_task(node_id: str = "next-node") -> StartTask:
    return StartTask(frame_id="root", node_id=node_id)


def _graph_execution(*, aborted: bool = False) -> GraphExecution:
    return GraphExecution(workflow_id="workflow-1", aborted=aborted)


def test_attach_stop_aware_ready_queue_wraps_once() -> None:
    inner = Mock()
    runtime_state = RuntimeState(
        variable_pool=VariablePool(),
        start_at=0,
        ready_queue=inner,
        graph_execution=_graph_execution(),
    )

    attach_stop_aware_ready_queue(runtime_state, task_id="task-1")
    first = runtime_state.ready_queue
    attach_stop_aware_ready_queue(runtime_state, task_id="task-1")

    assert isinstance(first, StopAwareReadyQueue)
    assert runtime_state.ready_queue is first
