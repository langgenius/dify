"""Hold one prospective answer until the owning Parent can commit it."""

from dataclasses import replace

from pydantic_ai.messages import (
    AgentStreamEvent,
    FinalResultEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    OutputToolCallEvent,
    OutputToolResultEvent,
    PartDeltaEvent,
    PartEndEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
    ToolReturnPart,
)


class CandidateOutput:
    """Buffer answer events only. Thinking and ordinary tool activity stay live.

    Structured output can be requested in the same model response as the
    first delegation, before the runtime has even executed the tool. Keep its
    arguments private until the end of that step as well.
    """

    def __init__(self) -> None:
        self.has_calls = False
        self._starting = False
        self._output_indices: set[int] = set()
        self.events: list[AgentStreamEvent] = []

    def reset(self) -> None:
        self._starting = False
        self._output_indices.clear()
        self.events.clear()

    def hold(self, event: AgentStreamEvent) -> bool:
        if isinstance(event, (PartStartEvent, PartEndEvent)):
            if isinstance(event.part, ToolCallPart) and event.part.tool_name in ("call_agent", "continue_agent_call"):
                self._starting = True
                return False
            if isinstance(event.part, ToolCallPart) and "final_output".startswith(event.part.tool_name):
                self._output_indices.add(event.index)
            elif not ((self.has_calls or self._starting) and isinstance(event.part, TextPart)):
                return False
        elif isinstance(event, PartDeltaEvent):
            if isinstance(event.delta, ToolCallPartDelta):
                if event.index not in self._output_indices:
                    return False
            elif not ((self.has_calls or self._starting) and isinstance(event.delta, TextPartDelta)):
                return False
        elif isinstance(event, FinalResultEvent):
            if not (self.has_calls or self._starting) and event.tool_name is None:
                return False
        elif not isinstance(event, (OutputToolCallEvent, OutputToolResultEvent)):
            return False
        self.events.append(event)
        return True

    def discard(self, messages: list[ModelMessage], output_tool: str | None) -> None:
        """Remove just the rejected answer, retaining parallel calls and their results.

        The graph has already appended this response to captured history by
        the time it reports End. Never send a stale draft to the next request
        or save it to the session snapshot.
        """
        self.reset()
        for index in range(len(messages) - 1, -1, -1):
            response = messages[index]
            if not isinstance(response, ModelResponse):
                continue
            kept: list[ModelMessage] = []
            parts = [
                part
                for part in response.parts
                if not isinstance(part, TextPart)
                and not (isinstance(part, ToolCallPart) and part.tool_name == output_tool)
            ]
            if parts:
                kept.append(replace(response, parts=parts))
            for message in messages[index + 1 :]:
                if isinstance(message, ModelRequest):
                    remaining = [
                        part
                        for part in message.parts
                        if not (isinstance(part, ToolReturnPart) and part.tool_name == output_tool)
                    ]
                    if remaining:
                        kept.append(replace(message, parts=remaining))
            messages[index:] = kept
            return
