"""Conversation persistence in JSON state; run instructions remain transient."""

from collections.abc import Sequence
from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, repair_messages

from dify_agent.runtime.context import Deps


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")


class State(BaseModel):
    messages: list[ModelMessage] = Field(default_factory=list)
    model_config = ConfigDict(extra="forbid")


class Capability(AbstractCapability[Deps]):
    def __init__(self, name: str):
        self.id = name
        self.name = name

    def load_messages(self, deps: Deps) -> list[ModelMessage]:
        """Close unanswered calls from an interrupted run before accepting the next user prompt."""
        messages = State.model_validate(deps.layers[self.name]["state"]).messages
        if messages and messages[-1].state == "interrupted":
            return repair_messages(messages)
        return messages

    def save_messages(self, deps: Deps, messages: Sequence[ModelMessage], *, interrupted: bool = False) -> None:
        """Save captured history, retaining the native interruption state.

        Pydantic AI records interruption on the in-progress request when a complete
        response's tool calls were not followed by a model request. Older captured
        histories may instead leave the response itself complete, so mark that
        trailing tool-call response interrupted for native history repair.
        """
        persistent = [replace(m, instructions=None) if isinstance(m, ModelRequest) else m for m in messages]
        if interrupted and persistent:
            last = persistent[-1]
            if isinstance(last, ModelResponse) and last.state == "complete" and last.tool_calls:
                persistent[-1] = replace(last, state="interrupted")
        deps.layers[self.name]["state"] = State(messages=persistent).model_dump(mode="json")
