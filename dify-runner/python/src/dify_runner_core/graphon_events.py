"""Translate Graphon engine events into typed ApplicationEvent protobufs. No API imports."""

from __future__ import annotations

from dify_app_proto.application.v1 import application_pb2 as app_pb
from graphon.engine_events import (
    NodeRunFailedEvent,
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
    if isinstance(event, NodeRunStartedEvent):
        return app_pb.ApplicationEvent(
            event_type="node_started",
            node_started=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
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
    if isinstance(event, NodeRunFailedEvent):
        return app_pb.ApplicationEvent(
            event_type="node_failed",
            node_finished=app_pb.NodeEvent(
                id=event.id,
                node_id=event.node_id,
                node_type=str(event.node_type),
                status="failed",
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
