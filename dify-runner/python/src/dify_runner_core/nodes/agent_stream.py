"""Per-execution Agent result assembly after host-side file and plugin resolution."""

from collections.abc import Generator, Mapping
from typing import Any, cast

from graphon.enums import (
    BuiltinNodeTypes,
    NodeType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.file import File
from graphon.model_runtime.entities.llm_entities import LLMUsage, LLMUsageMetadata
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.node_events import (
    NodeEventPayload,
    NodeRunResult,
    StreamChunkEvent,
    StreamCompletedEvent,
)
from graphon.variables.segments import ArrayFileSegment

from ..agent_log_events import AgentLogEvent
from .think_tags import ThinkStreamState


class AgentStream:
    """Own the ordered logs, streamed variables and text for exactly one Agent invocation."""

    def __init__(self, node_id: str, node_type: NodeType) -> None:
        self.node_id = node_id
        self.node_type = node_type
        self.text = ThinkStreamState()
        self.variables: dict[str, Any] = {}
        self.streamed: set[str] = set()
        self.logs: dict[str, AgentLogEvent] = {}
        self.usage = LLMUsage.empty_usage()
        self.metadata: dict[WorkflowNodeExecutionMetadataKey, Any] = {}
        self.objects: list[dict[str, Any] | list[Any]] = []

    def add_json(self, value: dict[str, Any] | list[Any]) -> None:
        """Separate execution metadata from output without modifying the provider's message."""
        if self.node_type == BuiltinNodeTypes.AGENT:
            if isinstance(value, dict):
                value = value.copy()
                raw = value.pop("execution_metadata", {})
                self.usage = LLMUsage.from_metadata(cast(LLMUsageMetadata, raw))
                self.metadata = {
                    WorkflowNodeExecutionMetadataKey(k): v
                    for k, v in raw.items()
                    if k in WorkflowNodeExecutionMetadataKey.__members__.values()
                }
            else:
                self.usage = LLMUsage.empty_usage()
                self.metadata = {}
        if value:
            self.objects.append(value)

    def add_log(self, event: AgentLogEvent) -> Generator[NodeEventPayload]:
        """Keep first-seen order and parentage while reflecting updates to a running log."""
        log = self.logs.setdefault(event.message_id, event)
        if log is not event:
            log.data, log.status, log.error = event.data, event.status, event.error
            log.label, log.metadata = event.label, event.metadata
        yield from self.close_think()
        yield event

    def close_think(self) -> Generator[StreamChunkEvent]:
        closed = self.text.close_if_open()
        if closed is not None:
            yield StreamChunkEvent(
                selector=[self.node_id, "text"], chunk=closed, is_final=False
            )

    def variable(
        self, name: str, value: Any, *, stream: bool
    ) -> Generator[StreamChunkEvent]:
        """Append validated text chunks; non-streamed assignments replace the value."""
        if stream:
            self.variables[name] = self.variables.get(name, "") + value
            self.streamed.add(name)
            yield StreamChunkEvent(
                selector=[self.node_id, name], chunk=value, is_final=False
            )
        else:
            self.variables[name] = value

    def finish(
        self,
        files: list[File],
        tool_info: Mapping[str, Any],
        parameters_for_log: dict[str, Any],
    ) -> Generator[NodeEventPayload]:
        """Close open streams in declaration order and emit one result using log-safe inputs."""
        logs = list(self.logs.values())
        output: list[dict[str, Any] | list[Any]] = [
            {
                "id": log.message_id,
                "parent_id": log.parent_id,
                "error": log.error,
                "status": log.status,
                "data": log.data,
                "label": log.label,
                "metadata": log.metadata,
                "node_id": log.node_id,
            }
            for log in logs
        ]
        output.extend(self.objects or [{"data": []}])
        yield from self.close_think()
        yield StreamChunkEvent(selector=[self.node_id, "text"], chunk="", is_final=True)
        for name in self.variables:
            if name in self.streamed:
                yield StreamChunkEvent(
                    selector=[self.node_id, name], chunk="", is_final=True
                )
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                outputs={
                    "text": self.text.text,
                    "usage": jsonable_encoder(self.usage),
                    "files": ArrayFileSegment(value=files),
                    "json": output,
                    **self.variables,
                },
                metadata={
                    **self.metadata,
                    WorkflowNodeExecutionMetadataKey.TOOL_INFO: tool_info,
                    WorkflowNodeExecutionMetadataKey.AGENT_LOG: logs,
                },
                inputs=parameters_for_log,
                llm_usage=self.usage,
            )
        )
