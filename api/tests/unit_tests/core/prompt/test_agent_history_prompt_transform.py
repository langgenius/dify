from copy import deepcopy

from pytest_mock import MockerFixture

from core.prompt.agent_history_prompt_transform import AgentHistoryPromptTransform
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    SystemPromptMessage,
    ToolPromptMessage,
    UserPromptMessage,
)
from tests.helpers.unit.core.model_fixtures import make_model_config, make_token_buffer_memory


def test_get_prompt(mocker: MockerFixture) -> None:
    prompt_messages: list[PromptMessage] = [
        SystemPromptMessage(content="System Template"),
        UserPromptMessage(content="User Query"),
    ]
    history_messages: list[PromptMessage] = [
        SystemPromptMessage(content="System Prompt 1"),
        UserPromptMessage(content="User Prompt 1"),
        AssistantPromptMessage(content="Assistant Thought 1"),
        ToolPromptMessage(content="Tool 1-1", name="Tool 1-1", tool_call_id="1"),
        ToolPromptMessage(content="Tool 1-2", name="Tool 1-2", tool_call_id="2"),
        SystemPromptMessage(content="System Prompt 2"),
        UserPromptMessage(content="User Prompt 2"),
        AssistantPromptMessage(content="Assistant Thought 2"),
        ToolPromptMessage(content="Tool 2-1", name="Tool 2-1", tool_call_id="3"),
        ToolPromptMessage(content="Tool 2-2", name="Tool 2-2", tool_call_id="4"),
        UserPromptMessage(content="User Prompt 3"),
        AssistantPromptMessage(content="Assistant Thought 3"),
    ]
    original_history = deepcopy(history_messages)

    # use message number instead of token for testing
    def side_effect_get_num_tokens(*args: object) -> int:
        prompt_messages = args[2]
        assert isinstance(prompt_messages, list)
        return len(prompt_messages)

    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    mocker.patch.object(
        model_config.provider_model_bundle.model_type_instance, "get_num_tokens", side_effect=side_effect_get_num_tokens
    )
    memory = make_token_buffer_memory(model_config)

    transform = AgentHistoryPromptTransform(
        model_config=model_config,
        prompt_messages=prompt_messages,
        history_messages=history_messages,
        memory=memory,
    )

    # Each budget maps to the kept history indexes: system messages (0 and 5) first, then whole turns in order.
    for max_token_limit, expected_indexes in [
        (5, [0, 5, 10, 11]),
        (20, list(range(12))),
        (10, [0, 5, 6, 7, 8, 9, 10, 11]),
        (4, [0, 5, 10, 11]),
        (3, [0, 5]),
        (12, list(range(12))),
    ]:
        mocker.patch.object(transform, "_calculate_rest_token", return_value=max_token_limit)
        assert transform.get_prompt() == [original_history[index] for index in expected_indexes]

    transform_without_memory = AgentHistoryPromptTransform(
        model_config=model_config, prompt_messages=prompt_messages, history_messages=history_messages
    )
    assert transform_without_memory.get_prompt() == [original_history[0], original_history[5]]
