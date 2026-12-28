import json

import pytest
from pytest_mock import MockerFixture

from core.agent.cot_completion_agent_runner import CotCompletionAgentRunner
from core.agent.entities import AgentEntity, AgentPromptEntity, AgentScratchpadUnit
from core.app.app_config.entities import (
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.apps.agent_chat.app_config_manager import AgentChatAppConfig
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    ImagePromptMessageContent,
    PromptMessage,
    PromptMessageTool,
    TextPromptMessageContent,
    UserPromptMessage,
)
from models.model import AppMode

# -----------------------------
# Helpers
# -----------------------------


def _app_config(*, agent: AgentEntity | None = None) -> AgentChatAppConfig:
    return AgentChatAppConfig(
        tenant_id="tenant",
        app_id="app",
        app_mode=AppMode.AGENT_CHAT,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.ARGS,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="provider", model="model"),
        prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
        agent=agent,
    )


def _agent(first_prompt: str | None) -> AgentEntity:
    prompt = None if first_prompt is None else AgentPromptEntity(first_prompt=first_prompt, next_iteration="")
    return AgentEntity(
        provider="provider",
        model="model",
        strategy=AgentEntity.Strategy.CHAIN_OF_THOUGHT,
        prompt=prompt,
    )


def _tool(name: str) -> PromptMessageTool:
    return PromptMessageTool(name=name, description="", parameters={"properties": {}, "required": []})


def _working_unit(*, thought: str | None, action_str: str | None, observation: str | None) -> AgentScratchpadUnit:
    # A non-empty action name keeps `is_final()` false for a mid-run scratchpad unit.
    return AgentScratchpadUnit(
        thought=thought,
        action_str=action_str,
        observation=observation,
        action=AgentScratchpadUnit.Action(action_name="search", action_input={}),
    )


# -----------------------------
# Fixtures
# -----------------------------


class DummyRunner(CotCompletionAgentRunner):
    """Test double that avoids BaseAgentRunner's heavy DB/model constructor."""

    def __init__(self) -> None:
        # Use a plain __init__ rather than bypassing via __new__,
        # so the instance is fully initialised by the constructor.
        self._instruction = "Test instruction"
        self._prompt_messages_tools = [_tool("toolA"), _tool("toolB")]
        self._query = "What is Python?"
        self._agent_scratchpad = []


@pytest.fixture
def runner() -> DummyRunner:
    return DummyRunner()


# ======================================================
# _organize_instruction_prompt Tests
# ======================================================


class TestOrganizeInstructionPrompt:
    def test_success_all_placeholders(self, runner: CotCompletionAgentRunner) -> None:
        template = (
            "{{instruction}} | {{tools}} | {{tool_names}} | {{historic_messages}} | {{agent_scratchpad}} | {{query}}"
        )
        runner.app_config = _app_config(agent=_agent(template))
        tools: list[dict[str, object]] = [
            {"name": "toolA", "description": "", "parameters": {"properties": {}, "required": []}},
            {"name": "toolB", "description": "", "parameters": {"properties": {}, "required": []}},
        ]

        assert runner._organize_instruction_prompt() == (
            f"Test instruction | {json.dumps(tools)} | toolA, toolB"
            " | {{historic_messages}} | {{agent_scratchpad}} | {{query}}"
        )

    def test_agent_none_raises(self, runner: CotCompletionAgentRunner) -> None:
        runner.app_config = _app_config(agent=None)
        with pytest.raises(ValueError, match="Agent configuration is not set"):
            runner._organize_instruction_prompt()

    def test_prompt_entity_none_raises(self, runner: CotCompletionAgentRunner) -> None:
        runner.app_config = _app_config(agent=_agent(None))
        with pytest.raises(ValueError, match="prompt entity is not set"):
            runner._organize_instruction_prompt()


# ======================================================
# _organize_historic_prompt Tests
# ======================================================


class TestOrganizeHistoricPrompt:
    @pytest.mark.parametrize(
        ("messages", "expected"),
        [
            pytest.param(
                [UserPromptMessage(content="Hello"), AssistantPromptMessage(content="Hi there")],
                "Question: Hello\n\nHi there\n\n",
                id="user-and-assistant-string",
            ),
            pytest.param(
                [AssistantPromptMessage(content=[TextPromptMessageContent(data="Partial answer")])],
                "Partial answer",
                id="assistant-text-content",
            ),
            pytest.param(
                [AssistantPromptMessage(content=[ImagePromptMessageContent(format="url", mime_type="image/png")])],
                "",
                id="assistant-non-text-content",
            ),
            pytest.param([], "", id="empty"),
        ],
    )
    def test_formats_history(
        self, runner: CotCompletionAgentRunner, mocker: MockerFixture, messages: list[PromptMessage], expected: str
    ) -> None:
        mocker.patch.object(runner, "_organize_historic_prompt_messages", return_value=messages)

        assert runner._organize_historic_prompt() == expected


# ======================================================
# _organize_prompt_messages Tests
# ======================================================


class TestOrganizePromptMessages:
    @pytest.mark.parametrize(
        ("history", "scratchpad", "expected"),
        [
            pytest.param(
                "History\n",
                [
                    _working_unit(thought="Thinking", action_str="Act", observation="Obs"),
                    AgentScratchpadUnit(agent_response="Done"),
                ],
                "SYS History\n Thought: Thinking\n\nAction: Act\n\nObservation: Obs\n\nFinal Answer: Done"
                " Question: What is Python?",
                id="history-and-full-scratchpad",
            ),
            pytest.param("", [], "SYS   Question: What is Python?", id="no-scratchpad"),
            pytest.param(
                "",
                [_working_unit(thought="T", action_str=None, observation=None)],
                "SYS  Thought: T\n\n Question: What is Python?",
                id="thought-only",
            ),
            pytest.param(
                "",
                [_working_unit(thought="T", action_str="A", observation=None)],
                "SYS  Thought: T\n\nAction: A\n\n Question: What is Python?",
                id="thought-and-action",
            ),
            pytest.param(
                "",
                [_working_unit(thought="T", action_str=None, observation="O")],
                "SYS  Thought: T\n\nObservation: O\n\n Question: What is Python?",
                id="thought-and-observation",
            ),
        ],
    )
    def test_fills_prompt_template(
        self,
        runner: CotCompletionAgentRunner,
        mocker: MockerFixture,
        history: str,
        scratchpad: list[AgentScratchpadUnit],
        expected: str,
    ) -> None:
        runner.app_config = _app_config(agent=_agent("SYS {{historic_messages}} {{agent_scratchpad}} {{query}}"))
        mocker.patch.object(runner, "_organize_historic_prompt", return_value=history)
        runner._agent_scratchpad = scratchpad

        assert runner._organize_prompt_messages() == [UserPromptMessage(content=expected)]

    def test_placeholders_in_history_and_scratchpad_are_not_substituted(
        self,
        runner: CotCompletionAgentRunner,
        mocker: MockerFixture,
    ) -> None:
        template = "SYS {{instruction}} | {{tools}} | {{historic_messages}} | {{agent_scratchpad}} | {{query}}"
        runner._instruction = "Keep literal {{tools}} intact"
        runner.app_config = _app_config(agent=_agent(template))

        mocker.patch.object(
            runner,
            "_organize_historic_prompt",
            return_value="Use {{query}} and {{agent_scratchpad}} in your template.\n\n",
        )
        runner._agent_scratchpad = [
            _working_unit(thought="Check {{query}}", action_str=None, observation=None),
        ]

        result = runner._organize_prompt_messages()
        content = result[0].content
        assert isinstance(content, str)

        assert "Keep literal {{tools}} intact" in content
        assert "Use {{query}} and {{agent_scratchpad}} in your template." in content
        assert "Thought: Check {{query}}" in content
        assert content.endswith("| Question: What is Python?")
