"""A root approval waits for the API to bind its form during PauseRun."""

import json
from datetime import UTC, datetime
from typing import override

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine_events import (
    NodeRunHumanInputFormFilledEvent,
    NodeRunHumanInputFormTimeoutEvent,
)
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.pause_reason import SchedulingPause
from graphon.enums import BuiltinNodeTypes, NodeExecutionType
from graphon.node_events.node import PauseRequestedEvent
from graphon.nodes.base.node import Node
from graphon.variables import build_segment

from .human_input import TimedOut, run_form


class ApprovalData(BaseNodeData):
    """The host retains recipients, delivery settings and the form definition."""


class HostApproval(Node[ApprovalData]):
    node_type = BuiltinNodeTypes.HUMAN_INPUT
    execution_type = NodeExecutionType.BRANCH

    def __init__(self, *args, outcome: rt.FormOutcome | None, **kwargs):
        super().__init__(*args, **kwargs)
        self._outcome = outcome

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @override
    def _run(self):
        result = self._outcome
        if result is None:
            yield PauseRequestedEvent(reason=SchedulingPause(message="human-input"))
            return
        if (result.node_id, result.execution_id) != (self.id, self.execution_id):
            raise ValueError("Mismatched approval execution")

        def outcome():
            fields = {
                "id": self.execution_id,
                "node_id": self.id,
                "node_type": self.node_type,
                "node_version": self.version(),
                "node_title": self.node_data.title,
            }
            if result.HasField("timeout_unix"):
                return TimedOut(
                    NodeRunHumanInputFormTimeoutEvent(
                        **fields,
                        expiration_time=datetime.fromtimestamp(
                            result.timeout_unix, UTC
                        ),
                    ),
                    result.content,
                )
            raw_submitted = (
                json.loads(result.form_data_json) if result.form_data_json else {}
            )
            submitted_data = (
                {str(k): build_segment(v) for k, v in raw_submitted.items()}
                if isinstance(raw_submitted, dict)
                else {}
            )
            return NodeRunHumanInputFormFilledEvent(
                **fields,
                action_id=result.action_id,
                action_text=result.action_title,
                rendered_content=result.content,
                submitted_data=submitted_data,
            )

        yield from run_form(outcome, self.runtime_state.graph_execution.abort)
