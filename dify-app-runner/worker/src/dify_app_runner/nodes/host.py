import json
from dataclasses import dataclass

import grpc
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine_events import NodeRunVariableUpdatedEvent

HOST_RPC_TIMEOUT_SECONDS = 5
HOST_EXECUTION_TIMEOUT_SECONDS = 55


class NodeInputError(Exception):
    """A safe validation message, never raw input or upstream exception text."""


@dataclass(frozen=True, slots=True)
class Host:
    client: GrpcRuntimeClient
    run_id: str
    identity: rt.RunIdentity
    start: rt.StartRunContext

    def update_conversation(self, event: NodeRunVariableUpdatedEvent) -> None:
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
