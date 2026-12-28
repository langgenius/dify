"""Translate persisted form outcomes into Graphon control flow without storing live delivery tokens."""

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import assert_never

from graphon.engine_events import (
    NodeEvent,
    NodeRunHumanInputFormFilledEvent,
    NodeRunHumanInputFormTimeoutEvent,
)
from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated]
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamCompletedEvent
from graphon.node_events.node import PauseRequestedEvent
from graphon.variables.segments import StringSegment


@dataclass(frozen=True)
class Waiting:
    presentation: NodeEvent
    session_id: str
    title: str


@dataclass(frozen=True)
class TimedOut:
    presentation: NodeRunHumanInputFormTimeoutEvent
    content: str


@dataclass(frozen=True)
class Expired:
    form_id: str


class HumanInputDeliveryError(Exception):
    """No delivery succeeded; the node must fail without pausing."""


type FormOutcome = Waiting | NodeRunHumanInputFormFilledEvent | TimedOut | Expired


def run_form(
    prepare: Callable[[], FormOutcome], abort: Callable[[str], None]
) -> Generator[NodeEventPayload | NodeEvent]:
    """Prepare once per execution attempt. Only submission and local timeout choose an edge."""
    try:
        outcome = prepare()
    except HumanInputDeliveryError as error:
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                error=str(error),
                error_type=type(error).__name__,
            )
        )
        return
    match outcome:
        case Waiting():
            yield outcome.presentation
            # Persist the opaque session reference only. The live event can contain an initiator token.
            yield PauseRequestedEvent(
                reason=HitlRequired(  # pyrefly: ignore[deprecated]
                    session_id=outcome.session_id,
                    node_id=outcome.presentation.node_id,
                    node_title=outcome.title,
                )
            )
            return
        case Expired():
            abort(f"Human input form globally expired: {outcome.form_id}")
            return
        case TimedOut():
            yield outcome.presentation
            inputs = {}
            action_id, action_text, content, edge = "", "", outcome.content, "__timeout"
        case NodeRunHumanInputFormFilledEvent():
            yield outcome
            inputs = dict(outcome.submitted_data)
            action_id, action_text, content, edge = (
                outcome.action_id,
                outcome.action_text,
                outcome.rendered_content,
                outcome.action_id,
            )
        case _:
            assert_never(outcome)
    yield StreamCompletedEvent(
        node_run_result=NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs=inputs,
            outputs={
                **inputs,
                "__action_id": StringSegment(value=action_id),
                "__action_value": StringSegment(value=action_text),
                "__rendered_content": StringSegment(value=content),
            },
            edge_source_handle=edge,
        )
    )
