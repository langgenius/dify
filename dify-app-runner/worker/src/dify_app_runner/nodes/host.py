import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from threading import Lock
from typing import Any
from uuid import uuid4

import grpc
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon import engine_events as ge
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine.layer import Layer
from graphon.nodes.base.node import Node
from graphon.runtime import VariablePool

from ..control import AbortBroadcaster

HOST_RPC_TIMEOUT_SECONDS = 5
HOST_EXECUTION_TIMEOUT_SECONDS = 55

type EngineBuilder = Callable[
    [Mapping[str, Any], str, VariablePool, dict[str, str], int, Host, InMemoryChannel], Engine
]


class NodeInputError(Exception):
    """A safe validation message, never raw input or upstream exception text."""


@dataclass(frozen=True, slots=True)
class Host:
    client: GrpcRuntimeClient
    run_id: str
    identity: rt.RunIdentity
    start: rt.StartRunContext
    templates: Mapping[str, rt.WorkflowTemplate] = field(default_factory=dict)
    commands: AbortBroadcaster = field(default_factory=AbortBroadcaster)
    allow_pause: bool = False
    form: rt.FormOutcome | None = None
    form_id: str = ""
    previous_steps: int = 0
    workflow_tool_path: tuple[str, ...] = ()
    ancestor_workflow_ids: tuple[str, ...] = ()
    parent_execution_id: str = ""
    invocation_id: str = ""
    executions: dict[str, rt.NodeExecution] = field(default_factory=dict)
    execution_lock: Lock = field(default_factory=Lock)

    def track_stream[T](self, stream: Iterable[T]) -> Iterable[T]:
        if isinstance(stream, grpc.Call):
            self.commands.track(stream)
        return stream

    def with_tool_node(self, node: Node, workflow_id: str) -> "Host":
        if not 0 <= node.workflow_call_depth < min(32, self.start.workflow_call_max_depth):
            raise NodeInputError("Workflow tool depth exceeded")
        ancestors = (*self.ancestor_workflow_ids, node.workflow_id)
        if workflow_id in ancestors:
            raise NodeInputError("Recursive workflow tool")
        return replace(
            self,
            workflow_tool_path=(*self.workflow_tool_path, node.id),
            ancestor_workflow_ids=ancestors,
            parent_execution_id=node.execution_id,
            invocation_id=str(uuid4()),
        )

    def update_conversation(self, event: ge.NodeRunVariableUpdatedEvent) -> None:
        variable = event.variable
        if variable.selector[0] != "conversation":
            return
        if not self.start.conversation_id:
            raise ValueError("Missing authorized conversation")
        # The host supplies a JSON object keyed by name; Graphon's UUID is process-local.
        request = rt.UpdateConvVarRequest(
            conversation_id=self.start.conversation_id,
            variable_id=variable.name,
            value_json=json.dumps(variable.to_object(), allow_nan=False).encode(),
        )
        try:
            self.client.state.UpdateConversationVariable(request, timeout=HOST_RPC_TIMEOUT_SECONDS)
        except grpc.RpcError:
            raise ValueError("Conversation variable update failed") from None


class ExecutionRecorder(Layer):
    """Reserve run-wide indices before node execution, not in completion order."""

    def __init__(self, host: Host) -> None:
        super().__init__()
        self.host = host

    def on_node_run_start(self, node: Node) -> None:
        host = self.host
        with host.execution_lock:
            host.executions.setdefault(
                node.execution_id,
                rt.NodeExecution(
                    execution_id=node.execution_id,
                    node_id=node.id,
                    index=host.previous_steps + len(host.executions) + 1,
                    parent_execution_id=host.parent_execution_id,
                    workflow_tool_invocation_id=host.invocation_id,
                    source_workflow_id=node.workflow_id if host.parent_execution_id else "",
                ),
            )

    def on_event(self, event: ge.EngineEvent) -> None:
        if isinstance(event, (ge.NodeRunSucceededEvent, ge.NodeRunFailedEvent, ge.NodeRunExceptionEvent)):
            with self.host.execution_lock:
                record = self.host.executions.get(event.id)
                if record is not None:
                    record.status = "succeeded" if isinstance(event, ge.NodeRunSucceededEvent) else "failed"
