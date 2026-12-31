import json
import re
from typing import override

from core.agent.cot_agent_runner import CotAgentRunner
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.utils.encoders import jsonable_encoder


def _replace_placeholders(template: str, replacements: dict[str, str]) -> str:
    """Replace placeholders in a single pass so substituted values are never re-expanded."""
    pattern = re.compile("|".join(re.escape(key) for key in replacements))
    return pattern.sub(lambda match: replacements[match.group(0)], template)


class CotCompletionAgentRunner(CotAgentRunner):
    def _organize_instruction_prompt(self) -> str:
        """
        Organize instruction prompt
        """
        if self.app_config.agent is None:
            raise ValueError("Agent configuration is not set")
        prompt_entity = self.app_config.agent.prompt
        if prompt_entity is None:
            raise ValueError("prompt entity is not set")
        first_prompt = prompt_entity.first_prompt

        system_prompt = _replace_placeholders(
            first_prompt,
            {
                "{{instruction}}": self._instruction,
                "{{tools}}": json.dumps(jsonable_encoder(self._prompt_messages_tools)),
                "{{tool_names}}": ", ".join([tool.name for tool in self._prompt_messages_tools]),
            },
        )

        return system_prompt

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
        Organize prompt messages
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

        # join all messages in a single pass so literal {{query}} / {{agent_scratchpad}}
        # in historic answers or scratchpad output are never substituted
        prompt = _replace_placeholders(
            system_prompt,
            {
                "{{historic_messages}}": historic_prompt,
                "{{agent_scratchpad}}": assistant_prompt,
                "{{query}}": query_prompt,
            },
        )

        return [UserPromptMessage(content=prompt)]
