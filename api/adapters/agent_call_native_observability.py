"""Keep native child telemetry independent from dispatch and settlement."""

import logging
from collections.abc import Callable
from uuid import UUID

from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol import AgentRunUsage

from services.agent_calls.contracts import DispatchInput
from services.agent_calls.native_execution import NativeTerminal

logger = logging.getLogger(__name__)

type PrepareNativeTrace = Callable[[DispatchInput], ApplicationTracingContext | None]
type RecordNativeUsage = Callable[[DispatchInput, str, AgentRunUsage | None], None]


def prepare_native_call_trace(
    attempt: DispatchInput, prepare: PrepareNativeTrace | None
) -> ApplicationTracingContext | None:
    """A missing or unavailable frozen trace must never delay the business Call."""
    if prepare is not None:
        try:
            return prepare(attempt)
        except Exception as error:
            logger.warning("Could not prepare child tracing: error_type=%s", type(error).__name__)
    return None


def record_native_call_usage(attempt: DispatchInput, event: NativeTerminal, record: RecordNativeUsage | None) -> None:
    """Publish the actual native terminal observation after checkpoint persistence."""
    if record is not None:
        try:
            record(attempt, str(UUID(event.run_id)), event.data.usage)
        except Exception as error:
            logger.warning("Could not retain native child usage: error_type=%s", type(error).__name__)
