import re

import pytest
from pytest_mock import MockerFixture

from core.app.app_config.entities import PromptTemplateEntity
from core.prompt.prompt_templates.advanced_prompt_templates import (
    CHAT_APP_CHAT_PROMPT_CONFIG,
    CHAT_APP_COMPLETION_PROMPT_CONFIG,
    COMPLETION_APP_CHAT_PROMPT_CONFIG,
    COMPLETION_APP_COMPLETION_PROMPT_CONFIG,
    CONTEXT,
)
from core.prompt.simple_prompt_transform import SimplePromptTransform
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    ImagePromptMessageContent,
    SystemPromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from models.model import AppMode
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.core.model_fixtures import make_model_config, make_token_buffer_memory

CONTEXT_PROMPT = """Use the following context as your learned knowledge, inside <context></context> XML tags.

<context>
{{#context#}}
</context>

When answer to user:
- If you don't know, just say that you don't know.
- If you don't know when you are not sure, ask for clarification.
Avoid mentioning that you obtained the information from the context.
And answer according to the language of the user's question.

"""
CONTEXT_INSTRUCTION_PROMPT = """Use the context in the user's message as your learned knowledge, inside <context></context> XML tags.

When answer to user:
- If you don't know, just say that you don't know.
- If you don't know when you are not sure, ask for clarification.
Avoid mentioning that you obtained the information from the context.
And answer according to the language of the user's question.

"""
QUERY_CONTEXT_PROMPT = "<context>\n{{#context#}}\n</context>\n\n"
HISTORIES_PROMPT = """Here is the chat histories between human and assistant, inside <histories></histories> XML tags.

<histories>
{{#histories#}}
</histories>

"""
CHAT_QUERY_PROMPT = "\n\nHuman: {{#query#}}\n\nAssistant: "
CHAT_PROMPT_RULES: dict[str, str | list[str] | None] = {
    "human_prefix": "Human",
    "assistant_prefix": "Assistant",
    "context_prompt": CONTEXT_PROMPT,
    "context_instruction_prompt": CONTEXT_INSTRUCTION_PROMPT,
    "query_context_prompt": QUERY_CONTEXT_PROMPT,
    "histories_prompt": HISTORIES_PROMPT,
    "system_prompt_orders": ["pre_prompt", "context_prompt", "histories_prompt"],
    "query_prompt": CHAT_QUERY_PROMPT,
    "stops": ["\nHuman:", "</histories>"],
}
COMPLETION_PROMPT_RULES: dict[str, str | list[str] | None] = {
    "context_prompt": CONTEXT_PROMPT,
    "system_prompt_orders": ["pre_prompt", "context_prompt"],
    "query_prompt": "{{#query#}}",
    "stops": None,
}


@pytest.mark.parametrize(
    (
        "app_mode",
        "pre_prompt",
        "has_context",
        "query_in_prompt",
        "with_memory_prompt",
        "expected_template",
        "expected_custom_keys",
        "expected_special_keys",
    ),
    [
        pytest.param(
            AppMode.CHAT,
            "You are a helpful assistant.",
            True,
            True,
            True,
            "You are a helpful assistant.\n" + CONTEXT_PROMPT + HISTORIES_PROMPT + CHAT_QUERY_PROMPT,
            [],
            ["#context#", "#histories#", "#query#"],
            id="chat-pre-prompt-context-histories-query",
        ),
        pytest.param(
            AppMode.WORKFLOW,
            "You are a helpful assistant.",
            True,
            True,
            False,
            "You are a helpful assistant.\n" + CONTEXT_PROMPT + CHAT_QUERY_PROMPT,
            [],
            ["#context#", "#query#"],
            id="workflow-pre-prompt-context-query",
        ),
        pytest.param(AppMode.CHAT, "", False, True, False, CHAT_QUERY_PROMPT, [], ["#query#"], id="chat-query"),
        pytest.param(
            AppMode.CHAT,
            "",
            True,
            True,
            False,
            CONTEXT_PROMPT + CHAT_QUERY_PROMPT,
            [],
            ["#context#", "#query#"],
            id="chat-context-query",
        ),
        pytest.param(
            AppMode.CHAT,
            "you are {{name}}",
            False,
            False,
            False,
            "you are {{name}}\n",
            ["name"],
            [],
            id="chat-pre-prompt",
        ),
        pytest.param(
            AppMode.COMPLETION,
            "you are {{name}}",
            True,
            True,
            False,
            "you are {{name}}\n" + CONTEXT_PROMPT + "{{#query#}}",
            ["name"],
            ["#context#", "#query#"],
            id="completion-pre-prompt-context-query",
        ),
    ],
)
def test_get_prompt_template(
    app_mode: AppMode,
    pre_prompt: str,
    has_context: bool,
    query_in_prompt: bool,
    with_memory_prompt: bool,
    expected_template: str,
    expected_custom_keys: list[str],
    expected_special_keys: list[str],
) -> None:
    prompt_template = SimplePromptTransform().get_prompt_template(
        app_mode=app_mode,
        pre_prompt=pre_prompt,
        has_context=has_context,
        query_in_prompt=query_in_prompt,
        with_memory_prompt=with_memory_prompt,
    )
    assert prompt_template["prompt_template"].template == expected_template
    assert prompt_template["custom_variable_keys"] == expected_custom_keys
    assert prompt_template["special_variable_keys"] == expected_special_keys
    expected_rules = COMPLETION_PROMPT_RULES if app_mode == AppMode.COMPLETION else CHAT_PROMPT_RULES
    assert prompt_template["prompt_rules"] == expected_rules


def test__get_chat_model_prompt_messages(mocker: MockerFixture) -> None:
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")

    memory = make_token_buffer_memory(model_config)
    history_prompt_messages = [UserPromptMessage(content="Hi"), AssistantPromptMessage(content="Hello")]
    mocker.patch.object(memory, "get_history_prompt_messages", return_value=history_prompt_messages)

    prompt_transform = SimplePromptTransform()
    mocker.patch.object(prompt_transform, "_calculate_rest_token", return_value=2000)

    pre_prompt = "You are a helpful assistant {{name}}."
    inputs = {"name": "John"}
    context = "yes or no."
    query = "How are you?"
    prompt_messages, stops = prompt_transform._get_chat_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt=pre_prompt,
        inputs=inputs,
        query=query,
        files=[],
        context=context,
        memory=memory,
        model_config=model_config,
    )

    assert prompt_messages == [
        SystemPromptMessage(content="You are a helpful assistant John.\n" + CONTEXT_INSTRUCTION_PROMPT),
        UserPromptMessage(content="Hi"),
        AssistantPromptMessage(content="Hello"),
        UserPromptMessage(content="<context>\nyes or no.\n</context>\n\nHow are you?"),
    ]
    assert stops is None


def _chat_system_prompt(context: str | None) -> str:
    prompt_transform = SimplePromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    prompt_messages, _ = prompt_transform._get_chat_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt="You are a helpful assistant.",
        inputs={},
        query="How are you?",
        files=[],
        context=context,
        memory=None,
        model_config=model_config,
    )
    content = prompt_messages[0].content
    assert isinstance(content, str)
    return content


def test_chat_model_system_prompt_does_not_change_with_context() -> None:
    assert _chat_system_prompt("first retrieved chunk") == _chat_system_prompt("second retrieved chunk")


def test_chat_model_system_prompt_excludes_context() -> None:
    system_prompt = _chat_system_prompt("first retrieved chunk")

    assert "first retrieved chunk" not in system_prompt
    assert "{{#context#}}" not in system_prompt


def test_chat_model_prompt_messages_without_context_keep_query_as_last_message() -> None:
    prompt_transform = SimplePromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")

    prompt_messages, _ = prompt_transform._get_chat_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt="You are a helpful assistant.",
        inputs={},
        query="How are you?",
        files=[],
        context=None,
        memory=None,
        model_config=model_config,
    )

    assert [message.content for message in prompt_messages] == ["You are a helpful assistant.\n", "How are you?"]


def test__get_completion_model_prompt_messages(mocker: MockerFixture) -> None:
    model_config = make_model_config(provider="openai", model="gpt-3.5-turbo-instruct", mode="completion")

    memory = make_token_buffer_memory(model_config)

    history_prompt_messages = [UserPromptMessage(content="Hi"), AssistantPromptMessage(content="Hello")]
    mocker.patch.object(memory, "get_history_prompt_messages", return_value=history_prompt_messages)

    prompt_transform = SimplePromptTransform()
    mocker.patch.object(prompt_transform, "_calculate_rest_token", return_value=2000)
    pre_prompt = "You are a helpful assistant {{name}}."
    inputs = {"name": "John"}
    context = "yes or no."
    query = "How are you?"
    prompt_messages, stops = prompt_transform._get_completion_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt=pre_prompt,
        inputs=inputs,
        query=query,
        files=[],
        context=context,
        memory=memory,
        model_config=model_config,
    )

    assert prompt_messages == [
        UserPromptMessage(
            content="You are a helpful assistant John.\n"
            + CONTEXT_PROMPT.replace("{{#context#}}", "yes or no.")
            + HISTORIES_PROMPT.replace("{{#histories#}}", "Human: Hi\nAssistant: Hello")
            + "\n\nHuman: How are you?\n\nAssistant: "
        )
    ]
    assert stops == ["\nHuman:", "</histories>"]

    # The rules are cached for the whole process, so building a prompt must not change them.
    prompt_template = prompt_transform.get_prompt_template(
        app_mode=AppMode.CHAT, pre_prompt=pre_prompt, has_context=True, query_in_prompt=True, with_memory_prompt=True
    )
    assert prompt_template["prompt_rules"] == CHAT_PROMPT_RULES


def test_get_prompt_dispatches_chat_and_completion() -> None:
    transform = SimplePromptTransform()
    model_config_chat = make_model_config(provider="openai", model="gpt-4", mode="chat")
    model_config_completion = make_model_config(provider="openai", model="gpt-3.5-turbo-instruct", mode="completion")
    prompt_entity = PromptTemplateEntity(
        prompt_type=PromptTemplateEntity.PromptType.SIMPLE, simple_prompt_template="hello {{n}}"
    )

    chat_messages, chat_stops = transform.get_prompt(
        app_mode=AppMode.CHAT,
        prompt_template_entity=prompt_entity,
        inputs={"n": "1"},
        query="q",
        files=[],
        context=None,
        memory=None,
        model_config=model_config_chat,
    )
    assert chat_messages == [SystemPromptMessage(content="hello 1\n"), UserPromptMessage(content="q")]
    assert chat_stops is None

    completion_messages, completion_stops = transform.get_prompt(
        app_mode=AppMode.CHAT,
        prompt_template_entity=prompt_entity,
        inputs={"n": "1"},
        query="q",
        files=[],
        context=None,
        memory=None,
        model_config=model_config_completion,
    )
    assert completion_messages == [UserPromptMessage(content="hello 1\n\n\nHuman: q\n\nAssistant: ")]
    assert completion_stops == ["\nHuman:", "</histories>"]


def test_get_prompt_str_and_rules_type_validation_errors(mocker: MockerFixture) -> None:
    transform = SimplePromptTransform()
    valid_prompt_template = SimplePromptTransform().get_prompt_template(AppMode.CHAT, "", False, False)[
        "prompt_template"
    ]

    valid_config = {
        "prompt_template": valid_prompt_template,
        "custom_variable_keys": list[object](),
        "special_variable_keys": list[object](),
        "prompt_rules": dict[str, object](),
    }
    for key, bad_value, error in [
        ("custom_variable_keys", "not-list", "Expected list for custom_variable_keys, got <class 'str'>"),
        ("special_variable_keys", "not-list", "Expected list for special_variable_keys, got <class 'str'>"),
        ("prompt_template", 123, "Expected PromptTemplateParser, got <class 'int'>"),
        ("prompt_rules", "not-dict", "Expected dict for prompt_rules, got <class 'str'>"),
    ]:
        mocker.patch.object(transform, "get_prompt_template", return_value={**valid_config, key: bad_value})
        with pytest.raises(TypeError, match=f"^{re.escape(error)}$"):
            transform._get_prompt_str_and_rules(AppMode.CHAT, "", {}, query=None, context=None)


def test_chat_model_prompt_messages_uses_prompt_when_query_empty() -> None:
    transform = SimplePromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    prompt_messages, _ = transform._get_chat_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt="prompt-text",
        inputs={},
        query="",
        files=[],
        context=None,
        memory=None,
        model_config=model_config,
    )

    assert prompt_messages == [UserPromptMessage(content="prompt-text\n")]


@pytest.mark.parametrize(
    ("image_detail_config", "expected_detail"),
    [
        (None, ImagePromptMessageContent.DETAIL.LOW),
        (ImagePromptMessageContent.DETAIL.HIGH, ImagePromptMessageContent.DETAIL.HIGH),
    ],
    ids=["default-detail", "high-detail"],
)
def test_chat_model_prompt_messages_keeps_files_when_query_empty(
    monkeypatch: pytest.MonkeyPatch,
    image_detail_config: ImagePromptMessageContent.DETAIL | None,
    expected_detail: ImagePromptMessageContent.DETAIL,
) -> None:
    apply_config_overrides(monkeypatch, MULTIMODAL_SEND_FORMAT="url")
    file, context_file = [
        File(
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.REMOTE_URL,
            remote_url=url,
            extension=".jpg",
            mime_type="image/jpg",
        )
        for url in ("https://example.com/b.jpg", "https://example.com/a.jpg")
    ]

    prompt_messages, _ = SimplePromptTransform()._get_chat_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt="prompt-text",
        inputs={},
        query="",
        files=[file],
        context=None,
        memory=None,
        model_config=make_model_config(provider="openai", model="gpt-4", mode="chat"),
        image_detail_config=image_detail_config,
        context_files=[context_file],
    )

    assert prompt_messages == [
        UserPromptMessage(
            content=[
                ImagePromptMessageContent(
                    url="https://example.com/b.jpg", format="jpg", mime_type="image/jpg", detail=expected_detail
                ),
                ImagePromptMessageContent(
                    url="https://example.com/a.jpg", format="jpg", mime_type="image/jpg", detail=expected_detail
                ),
                TextPromptMessageContent(data="prompt-text\n"),
            ]
        )
    ]


def test_completion_model_prompt_messages_empty_stops_becomes_none(mocker: MockerFixture) -> None:
    transform = SimplePromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    mocker.patch.object(transform, "_get_prompt_str_and_rules", return_value=("prompt", {"stops": []}))

    prompt_messages, stops = transform._get_completion_model_prompt_messages(
        app_mode=AppMode.CHAT,
        pre_prompt="",
        inputs={},
        query="q",
        files=[],
        context=None,
        memory=None,
        model_config=model_config,
    )

    assert len(prompt_messages) == 1
    assert stops is None


@pytest.mark.parametrize(
    ("image_detail_config", "expected_detail"),
    [
        (None, ImagePromptMessageContent.DETAIL.LOW),
        (ImagePromptMessageContent.DETAIL.HIGH, ImagePromptMessageContent.DETAIL.HIGH),
    ],
    ids=["default-detail", "high-detail"],
)
def test_get_last_user_message_with_files_and_context_files(
    monkeypatch: pytest.MonkeyPatch,
    image_detail_config: ImagePromptMessageContent.DETAIL | None,
    expected_detail: ImagePromptMessageContent.DETAIL,
) -> None:
    apply_config_overrides(monkeypatch, MULTIMODAL_SEND_FORMAT="url")
    file, context_file = [
        File(
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.REMOTE_URL,
            remote_url=url,
            extension=".jpg",
            mime_type="image/jpg",
        )
        for url in ("https://example.com/a.jpg", "https://example.com/b.jpg")
    ]

    message = SimplePromptTransform()._get_last_user_message(
        prompt="hello",
        files=[file],
        context_files=[context_file],
        image_detail_config=image_detail_config,
    )

    assert message.content == [
        ImagePromptMessageContent(
            url="https://example.com/a.jpg", format="jpg", mime_type="image/jpg", detail=expected_detail
        ),
        ImagePromptMessageContent(
            url="https://example.com/b.jpg", format="jpg", mime_type="image/jpg", detail=expected_detail
        ),
        TextPromptMessageContent(data="hello"),
    ]


def test_advanced_prompt_templates_constants() -> None:
    assert CONTEXT + "\n" == CONTEXT_PROMPT
    assert "completion_prompt_config" in CHAT_APP_COMPLETION_PROMPT_CONFIG
    assert "chat_prompt_config" in CHAT_APP_CHAT_PROMPT_CONFIG
    assert "chat_prompt_config" in COMPLETION_APP_CHAT_PROMPT_CONFIG
    assert "completion_prompt_config" in COMPLETION_APP_COMPLETION_PROMPT_CONFIG
