"""Translate Graphon engine events into typed ApplicationEvent protobufs. No API imports."""

from __future__ import annotations

from dify_app_proto.application.v1 import application_pb2 as app_pb
from graphon.engine_events import (
    NodeRunExceptionEvent,
    NodeRunFailedEvent,
    NodeRunIterationFailedEvent,
    NodeRunIterationNextEvent,
    NodeRunIterationStartedEvent,
    NodeRunIterationSucceededEvent,
    NodeRunLoopFailedEvent,
    NodeRunLoopNextEvent,
    NodeRunLoopStartedEvent,
    NodeRunLoopSucceededEvent,
    NodeRunReasoningChunkEvent,
    NodeRunRetryEvent,
    NodeRunStartedEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.runtime.execution import ROOT_FRAME_ID


def graphon_event_to_application_event(
    event: object,
    *,
    stream_text: bool = True,
    root_frame_id: str = ROOT_FRAME_ID,
) -> app_pb.ApplicationEvent | None:
    """Map one Graphon execution event to a typed ApplicationEvent for pass-through streaming.

    Returns None for lifecycle/control events owned by the runner session (start, pause,
    terminal completion) or filtered stream chunks. Adding a new Graphon event here
    automatically passes through the Go runner without Go frame/switch edits.
    """
    # NodeRunRetryEvent subclasses NodeRunStartedEvent; check it first!
    if isinstance(event, NodeRunRetryEvent):
        return app_pb.ApplicationEvent(
            event_type="node_retry",
            node_retry=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                retry_index=event.retry_index,
                status="retry",
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunStartedEvent):
        return app_pb.ApplicationEvent(
            event_type="node_started",
            node_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunSucceededEvent):
        return app_pb.ApplicationEvent(
            event_type="node_finished",
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status="succeeded",
            ),
        )
    if isinstance(event, NodeRunExceptionEvent):
        return app_pb.ApplicationEvent(
            event_type="node_finished",
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status="exception",
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunFailedEvent):
        return app_pb.ApplicationEvent(
            event_type="node_failed",
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status="failed",
                error=event.error or "",
            ),
        )
    if isinstance(event, NodeRunIterationStartedEvent):
        return app_pb.ApplicationEvent(
            event_type="iteration_started",
            iteration_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunIterationNextEvent):
        return app_pb.ApplicationEvent(
            event_type="iteration_next",
            iteration_next=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                index=event.index,
            ),
        )
    if isinstance(event, NodeRunIterationSucceededEvent):
        return app_pb.ApplicationEvent(
            event_type="iteration_completed",
            iteration_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status="succeeded",
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunIterationFailedEvent):
        return app_pb.ApplicationEvent(
            event_type="iteration_completed",
            iteration_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status="failed",
                error=event.error or "",
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunLoopStartedEvent):
        return app_pb.ApplicationEvent(
            event_type="loop_started",
            loop_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
            ),
        )
    if isinstance(event, NodeRunLoopNextEvent):
        return app_pb.ApplicationEvent(
            event_type="loop_next",
            loop_next=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                index=event.index,
            ),
        )
    if isinstance(event, NodeRunLoopSucceededEvent):
        return app_pb.ApplicationEvent(
            event_type="loop_completed",
            loop_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status="succeeded",
                steps=event.steps,
            ),
        )
    if isinstance(event, NodeRunLoopFailedEvent):
        return app_pb.ApplicationEvent(
            event_type="loop_completed",
            loop_completed=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                title=event.node_title or "",
                status="failed",
                error=event.error or "",
                steps=event.steps,
            ),
        )
    if (
        isinstance(event, NodeRunReasoningChunkEvent)
        and stream_text
        and event.frame_id == root_frame_id
    ):
        return app_pb.ApplicationEvent(
            event_type="reasoning_chunk",
            reasoning_chunk=app_pb.ReasoningChunk(
                node_id=event.node_id,
                reasoning=event.chunk,
                is_final=event.is_final,
            ),
        )
    if (
        isinstance(event, NodeRunStreamChunkEvent)
        and stream_text
        and event.node_type == "llm"
        and event.frame_id == root_frame_id
    ):
        return app_pb.ApplicationEvent(
            event_type="text_chunk",
            text_chunk=app_pb.TextEvent(
                node_id=event.node_id,
                text=event.chunk,
                from_variable_selector=list(event.selector),
            ),
        )
    return None
