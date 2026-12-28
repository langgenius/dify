"""Only the host creates and resolves published approval forms."""

from collections.abc import Generator
from datetime import UTC, datetime

from graphon import engine_events as ge
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.pause_reason import SchedulingPause
from graphon.enums import BuiltinNodeTypes, NodeExecutionType, WorkflowNodeExecutionStatus
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamCompletedEvent
from graphon.node_events.node import PauseRequestedEvent
from graphon.nodes.base.node import Node
from graphon.runtime import RuntimeState
from graphon.runtime.init_params import InitParams
from graphon.variables.segments import StringSegment

from .host import Host, NodeInputError


class HumanInputNode(Node[BaseNodeData]):
    node_type = BuiltinNodeTypes.HUMAN_INPUT
    execution_type = NodeExecutionType.BRANCH

    @classmethod
    def version(cls) -> str:
        return "2"

    def __init__(
        self,
        node_id: str,
        data: BaseNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self._host = host

    def _run(self) -> Generator[NodeEventPayload | ge.NodeEvent]:
        form = self._host.form
        if form is None or form.node_id != self.id:
            if not self._host.allow_pause:
                raise NodeInputError("Human input requires pause support")
            yield PauseRequestedEvent(reason=SchedulingPause(message=self.id))
            return
        if form.execution_id != self.execution_id:
            raise NodeInputError("Mismatched approval execution")

        fields = {
            "id": self.execution_id,
            "node_id": self.id,
            "node_type": self.node_type,
            "node_version": self.version(),
            "node_title": self.node_data.title,
        }
        if form.HasField("timeout_unix"):
            yield ge.NodeRunHumanInputFormTimeoutEvent(
                **fields, expiration_time=datetime.fromtimestamp(form.timeout_unix, UTC)
            )
            action_id, action_text, edge = "", "", "__timeout"
        else:
            action_id, action_text, edge = form.action_id, form.action_title, form.action_id
            yield ge.NodeRunHumanInputFormFilledEvent(
                **fields, action_id=action_id, action_text=action_text, rendered_content=form.content
            )
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                outputs={
                    "__action_id": StringSegment(value=action_id),
                    "__action_value": StringSegment(value=action_text),
                    "__rendered_content": StringSegment(value=form.content),
                },
                edge_source_handle=edge,
            )
        )
