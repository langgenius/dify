import json
import re
from collections.abc import Mapping
from typing import override

from core.agent.cot_agent_runner import CotAgentRunner
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.utils.encoders import jsonable_encoder


def _interpolate_template(template: str, values: Mapping[str, str]) -> str:
    """Replace every ``{{key}}`` placeholder in ``template`` with ``values[key]`` in a single pass.

    Preconditions:
        - Each key in ``values`` is a placeholder name free of ``{`` and ``}``, so the compiled
          alternatives are brace-delimited and unambiguous.

    Postconditions:
        - Every ``{{key}}`` occurrence in ``template`` is replaced by the mapped value;
          substitution is global and text without placeholders is returned unchanged.
        - Substituted values are never re-scanned: placeholder-like tokens, backslashes, and
          regex metacharacters inside values are emitted verbatim.

    Invariant:
        - Values are inserted as literal text (function-form ``re.sub`` replacement), so
          placeholder-like tokens inside stored answers, tool observations, or tool payloads
          are not re-expanded during this interpolation pass.
    """
    if not values:
        return template
    pattern = re.compile("|".join(r"\{\{" + re.escape(key) + r"\}\}" for key in values))
    return pattern.sub(lambda match: values[match.group(0)[2:-2]], template)


class CotCompletionAgentRunner(CotAgentRunner):
    def _organize_instruction_prompt(self) -> str:
        """
        Organize instruction prompt.

        Placeholder values are substituted in a single pass, so literal ``{{...}}`` tokens inside
        the instruction or the tool payloads are never re-expanded.
        """
        if self.app_config.agent is None:
            raise ValueError("Agent configuration is not set")
        prompt_entity = self.app_config.agent.prompt
        if prompt_entity is None:
            raise ValueError("prompt entity is not set")
        first_prompt = prompt_entity.first_prompt

        return _interpolate_template(
            first_prompt,
            {
                "instruction": self._instruction,
                "tools": json.dumps(jsonable_encoder(self._prompt_messages_tools)),
                "tool_names": ", ".join([tool.name for tool in self._prompt_messages_tools]),
            },
        )

    def _organize_historic_prompt(self, current_session_messages: list[PromptMessage] | None = None) -> str:
        """
        Organize historic prompt
        """
        historic_prompt_messages = self._organize_historic_prompt_messages(current_session_messages)
        historic_prompt = ""

        for message in historic_prompt_messages:
            match message:
                case UserPromptMessage():
                    historic_prompt += f"Question: {message.content}\n\n"
                case AssistantPromptMessage():
                    match message.content:
                        case str():
                            historic_prompt += message.content + "\n\n"
                        case list():
                            for content in message.content:
                                if not isinstance(content, TextPromptMessageContent):
                                    continue
                                historic_prompt += content.data

        return historic_prompt

    @override
    def _organize_prompt_messages(self) -> list[PromptMessage]:
        """
        Organize prompt messages.

        Placeholder values (historic messages, scratchpad, query) are substituted in a single
        pass, so literal ``{{...}}`` tokens inside stored answers are never re-expanded.
        """
        # organize system prompt
        system_prompt = self._organize_instruction_prompt()

        # organize historic prompt messages
        historic_prompt = self._organize_historic_prompt()

        # organize current assistant messages
        agent_scratchpad = self._agent_scratchpad
        assistant_prompt = ""
        for unit in agent_scratchpad or []:
            if unit.is_final():
                assistant_prompt += f"Final Answer: {unit.agent_response}"
            else:
                assistant_prompt += f"Thought: {unit.thought}\n\n"
                if unit.action_str:
                    assistant_prompt += f"Action: {unit.action_str}\n\n"
                if unit.observation:
                    assistant_prompt += f"Observation: {unit.observation}\n\n"

        # query messages
        query_prompt = f"Question: {self._query}"

        # join all messages; single-pass substitution keeps placeholder-like tokens inside the
        # historic prompt, scratchpad, and query verbatim.
        prompt = _interpolate_template(
            system_prompt,
            {
                "historic_messages": historic_prompt,
                "agent_scratchpad": assistant_prompt,
                "query": query_prompt,
            },
        )

        return [UserPromptMessage(content=prompt)]
