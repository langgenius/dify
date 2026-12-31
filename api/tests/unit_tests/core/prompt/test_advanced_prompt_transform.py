from unittest.mock import MagicMock, patch

import pytest

from core.app.entities.app_invoke_entities import ModelConfigWithCredentialsEntity
from core.prompt.advanced_prompt_transform import AdvancedPromptTransform
from core.prompt.entities.advanced_prompt_entities import ChatModelMessage, CompletionModelPromptTemplate, MemoryConfig
from core.prompt.utils.prompt_template_parser import PromptTemplateParser
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    ImagePromptMessageContent,
    PromptMessageRole,
    SystemPromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.core.model_fixtures import make_model_config, make_token_buffer_memory

ChatModelArgs = tuple[ModelConfigWithCredentialsEntity, MemoryConfig, list[ChatModelMessage], dict[str, str], str]


@pytest.fixture
def send_files_as_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Convert files with the real file manager, without downloading their content."""
    apply_config_overrides(monkeypatch, MULTIMODAL_SEND_FORMAT="url")


def _image_file(name: str) -> File:
    return File(
        file_id=name,
        tenant_id="tenant1",
        file_type=FileType.IMAGE,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url=f"https://example.com/{name}.jpg",
        extension=".jpg",
        mime_type="image/jpg",
        storage_key="",
    )


def _image_content(
    name: str, detail: ImagePromptMessageContent.DETAIL = ImagePromptMessageContent.DETAIL.LOW
) -> ImagePromptMessageContent:
    return ImagePromptMessageContent(
        url=f"https://example.com/{name}.jpg", format="jpg", mime_type="image/jpg", detail=detail
    )


def test__get_completion_model_prompt_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    model_config = make_model_config(provider="openai", model="gpt-3.5-turbo-instruct", mode="completion")

    prompt_template = "Context:\n{{#context#}}\n\nHistories:\n{{#histories#}}\n\nyou are {{name}}."
    prompt_template_config = CompletionModelPromptTemplate(text=prompt_template)

    memory_config = MemoryConfig(
        role_prefix=MemoryConfig.RolePrefix(user="Customer", assistant="Agent"),
        window=MemoryConfig.WindowConfig(enabled=False),
    )

    inputs = {"name": "John"}
    files = []
    context = "I am superman."

    memory = make_token_buffer_memory(model_config)

    history_prompt_messages = [UserPromptMessage(content="Hi"), AssistantPromptMessage(content="Hello")]
    monkeypatch.setattr(memory, "get_history_prompt_messages", MagicMock(return_value=history_prompt_messages))

    prompt_transform = AdvancedPromptTransform()
    # Budget calculation needs initialized provider credentials; this test covers message assembly.
    monkeypatch.setattr(prompt_transform, "_calculate_rest_token", MagicMock(return_value=2000))
    prompt_messages = prompt_transform._get_completion_model_prompt_messages(
        prompt_template=prompt_template_config,
        inputs=inputs,
        query=None,
        files=files,
        context=context,
        memory_config=memory_config,
        memory=memory,
        model_config=model_config,
    )

    assert prompt_messages == [
        UserPromptMessage(content="Context:\nI am superman.\n\nHistories:\nCustomer: Hi\nAgent: Hello\n\nyou are John.")
    ]


def test__get_chat_model_prompt_messages(get_chat_model_args: ChatModelArgs, monkeypatch: pytest.MonkeyPatch) -> None:
    model_config, memory_config, messages, inputs, context = get_chat_model_args

    files = []
    query = "Hi2."

    memory = make_token_buffer_memory(model_config)

    history_prompt_messages = [UserPromptMessage(content="Hi1."), AssistantPromptMessage(content="Hello1!")]
    monkeypatch.setattr(memory, "get_history_prompt_messages", MagicMock(return_value=history_prompt_messages))

    prompt_transform = AdvancedPromptTransform()
    # Budget calculation needs initialized provider credentials; this test covers message assembly.
    monkeypatch.setattr(prompt_transform, "_calculate_rest_token", MagicMock(return_value=2000))
    prompt_messages = prompt_transform._get_chat_model_prompt_messages(
        prompt_template=messages,
        inputs=inputs,
        query=query,
        files=files,
        context=context,
        memory_config=memory_config,
        memory=memory,
        model_config=model_config,
    )

    assert prompt_messages == [
        SystemPromptMessage(content="You are a helpful assistant named John.\n\nContext:\nI am superman."),
        UserPromptMessage(content="Hi."),
        AssistantPromptMessage(content="Hello!"),
        UserPromptMessage(content="Hi1."),
        AssistantPromptMessage(content="Hello1!"),
        UserPromptMessage(content="Hi2."),
    ]


def test__get_chat_model_prompt_messages_no_memory(get_chat_model_args: ChatModelArgs) -> None:
    model_config, _, messages, inputs, context = get_chat_model_args

    files = []

    prompt_transform = AdvancedPromptTransform()
    prompt_messages = prompt_transform._get_chat_model_prompt_messages(
        prompt_template=messages,
        inputs=inputs,
        query=None,
        files=files,
        context=context,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert prompt_messages == [
        SystemPromptMessage(content="You are a helpful assistant named John.\n\nContext:\nI am superman."),
        UserPromptMessage(content="Hi."),
        AssistantPromptMessage(content="Hello!"),
    ]


@pytest.mark.usefixtures("send_files_as_urls")
def test__get_chat_model_prompt_messages_with_files_no_memory(get_chat_model_args: ChatModelArgs) -> None:
    model_config, _, messages, inputs, context = get_chat_model_args

    prompt_transform = AdvancedPromptTransform()
    prompt_messages = prompt_transform._get_chat_model_prompt_messages(
        prompt_template=messages,
        inputs=inputs,
        query=None,
        files=[_image_file("image1")],
        context=context,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert prompt_messages == [
        SystemPromptMessage(content="You are a helpful assistant named John.\n\nContext:\nI am superman."),
        UserPromptMessage(content="Hi."),
        AssistantPromptMessage(content="Hello!"),
        UserPromptMessage(content=[_image_content("image1"), TextPromptMessageContent(data="")]),
    ]


@pytest.fixture
def get_chat_model_args() -> ChatModelArgs:
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")

    memory_config = MemoryConfig(window=MemoryConfig.WindowConfig(enabled=False))

    prompt_messages = [
        ChatModelMessage(
            text="You are a helpful assistant named {{name}}.\n\nContext:\n{{#context#}}", role=PromptMessageRole.SYSTEM
        ),
        ChatModelMessage(text="Hi.", role=PromptMessageRole.USER),
        ChatModelMessage(text="Hello!", role=PromptMessageRole.ASSISTANT),
    ]

    inputs = {"name": "John"}

    context = "I am superman."

    return model_config, memory_config, prompt_messages, inputs, context


def test_get_prompt_dispatches_completion_and_chat() -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    completion_template = CompletionModelPromptTemplate(text="Hello {{name}}", edition_type="basic")
    chat_template = [ChatModelMessage(text="Hello {{name}}", role=PromptMessageRole.USER, edition_type="basic")]

    completion_result = transform.get_prompt(
        prompt_template=completion_template,
        inputs={"name": "john"},
        query="q",
        files=[],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )
    assert completion_result == [UserPromptMessage(content="Hello john")]

    chat_result = transform.get_prompt(
        prompt_template=chat_template,
        inputs={"name": "john"},
        query="q",
        files=[],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )
    assert chat_result == [UserPromptMessage(content="Hello john"), UserPromptMessage(content="q")]


@pytest.mark.usefixtures("send_files_as_urls")
@pytest.mark.parametrize(
    ("prompt_template", "query", "expected_text"),
    [
        pytest.param(CompletionModelPromptTemplate(text="completion"), "", "completion", id="completion"),
        pytest.param([ChatModelMessage(text="u", role=PromptMessageRole.USER)], "", "u", id="last-user-message"),
        pytest.param([ChatModelMessage(text="s", role=PromptMessageRole.SYSTEM)], "", "", id="no-user-message"),
        pytest.param([ChatModelMessage(text="u", role=PromptMessageRole.USER)], "q", "q", id="query"),
    ],
)
def test_get_prompt_keeps_file_order_and_image_detail(
    prompt_template: list[ChatModelMessage] | CompletionModelPromptTemplate, query: str, expected_text: str
) -> None:
    messages = AdvancedPromptTransform().get_prompt(
        prompt_template=prompt_template,
        inputs={},
        query=query,
        files=[_image_file("b"), _image_file("a"), _image_file("b")],
        context=None,
        memory_config=None,
        memory=None,
        image_detail_config=ImagePromptMessageContent.DETAIL.HIGH,
    )

    assert messages[-1] == UserPromptMessage(
        content=[
            _image_content("b", ImagePromptMessageContent.DETAIL.HIGH),
            _image_content("a", ImagePromptMessageContent.DETAIL.HIGH),
            _image_content("b", ImagePromptMessageContent.DETAIL.HIGH),
            TextPromptMessageContent(data=expected_text),
        ]
    )


@pytest.mark.usefixtures("send_files_as_urls")
def test_completion_prompt_jinja2_with_files() -> None:
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    transform = AdvancedPromptTransform()
    completion_template = CompletionModelPromptTemplate(text="Hi {{name}}", edition_type="jinja2")

    with patch("core.prompt.advanced_prompt_transform.Jinja2Formatter.format", return_value="Hi John"):
        messages = transform._get_completion_model_prompt_messages(
            prompt_template=completion_template,
            inputs={"name": "John"},
            query="",
            files=[_image_file("image")],
            context=None,
            memory_config=None,
            memory=None,
            model_config=model_config,
        )

    assert messages == [UserPromptMessage(content=[_image_content("image"), TextPromptMessageContent(data="Hi John")])]


def test_completion_prompt_basic_sets_query_variable() -> None:
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    transform = AdvancedPromptTransform()
    template = CompletionModelPromptTemplate(text="Q={{#query#}}", edition_type="basic")

    messages = transform._get_completion_model_prompt_messages(
        prompt_template=template,
        inputs={},
        query="what?",
        files=[],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert messages[0].content == "Q=what?"


def test_chat_prompt_with_variable_template_and_context() -> None:
    transform = AdvancedPromptTransform(with_variable_tmpl=True)
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    prompt_template = [ChatModelMessage(text="sys={{#node.name#}} ctx={{#context#}}", role=PromptMessageRole.SYSTEM)]

    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_template,
        inputs={"#node.name#": "john"},
        query=None,
        files=[],
        context="context-text",
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert len(messages) == 1
    assert isinstance(messages[0], SystemPromptMessage)
    assert messages[0].content == "sys=john ctx=context-text"


def test_chat_prompt_context_cannot_introduce_workflow_templates() -> None:
    transform = AdvancedPromptTransform(with_variable_tmpl=True)
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    prompt_template = [ChatModelMessage(text="sys={{#node.name#}} ctx={{#context#}}", role=PromptMessageRole.SYSTEM)]

    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_template,
        inputs={"#node.name#": "john"},
        query=None,
        files=[],
        context="chunk mentioning {{#node.name#}}, {{{#node.name#}}} and {{#context#}}",
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert len(messages) == 1
    assert isinstance(messages[0], SystemPromptMessage)
    # The template's own reference resolves; references inside the retrieved
    # context are neutralized instead of resolving a second time.
    assert messages[0].content == "sys=john ctx=chunk mentioning {#node.name#}, {#node.name#} and {#context#}"


def test_chat_prompt_jinja2_branch() -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    prompt_template = [ChatModelMessage(text="Hello {{name}}", role=PromptMessageRole.USER, edition_type="jinja2")]

    with patch("core.prompt.advanced_prompt_transform.Jinja2Formatter.format", return_value="Hello John"):
        messages = transform._get_chat_model_prompt_messages(
            prompt_template=prompt_template,
            inputs={"name": "John"},
            query=None,
            files=[],
            context=None,
            memory_config=None,
            memory=None,
            model_config=model_config,
        )
    assert messages[0].content == "Hello John"


def test_chat_prompt_query_template_and_query_only_branch() -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    memory_config = MemoryConfig(
        window=MemoryConfig.WindowConfig(enabled=False),
        query_prompt_template="query={{#sys.query#}} ctx={{#context#}}",
    )
    prompt_template = [ChatModelMessage(text="sys", role=PromptMessageRole.SYSTEM)]

    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_template,
        inputs={},
        query="what",
        files=[],
        context="ctx",
        memory_config=memory_config,
        memory=None,
        model_config=model_config,
    )
    assert messages[-1].content == "query={{#sys.query#}} ctx=ctx"


@pytest.mark.usefixtures("send_files_as_urls")
def test_chat_prompt_memory_with_files_and_query(monkeypatch: pytest.MonkeyPatch) -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    memory_config = MemoryConfig(window=MemoryConfig.WindowConfig(enabled=False))
    memory = make_token_buffer_memory(model_config)
    prompt_template = [ChatModelMessage(text="sys", role=PromptMessageRole.SYSTEM)]

    monkeypatch.setattr(
        transform,
        "_append_chat_histories",
        MagicMock(side_effect=lambda memory, memory_config, prompt_messages, **kwargs: prompt_messages),
    )
    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_template,
        inputs={},
        query="q",
        files=[_image_file("image")],
        context=None,
        memory_config=memory_config,
        memory=memory,
        model_config=model_config,
    )

    assert messages == [
        SystemPromptMessage(content="sys"),
        UserPromptMessage(content=[_image_content("image"), TextPromptMessageContent(data="q")]),
    ]


@pytest.mark.usefixtures("send_files_as_urls")
def test_chat_prompt_files_without_query_updates_last_user_or_appends_new() -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")

    prompt_with_last_user = [ChatModelMessage(text="u", role=PromptMessageRole.USER)]
    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_with_last_user,
        inputs={},
        query=None,
        files=[_image_file("image")],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )
    assert messages == [UserPromptMessage(content=[_image_content("image"), TextPromptMessageContent(data="u")])]

    prompt_without_last_user = [ChatModelMessage(text="s", role=PromptMessageRole.SYSTEM)]
    messages = transform._get_chat_model_prompt_messages(
        prompt_template=prompt_without_last_user,
        inputs={},
        query=None,
        files=[_image_file("image")],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )
    assert messages == [
        SystemPromptMessage(content="s"),
        UserPromptMessage(content=[_image_content("image"), TextPromptMessageContent(data="")]),
    ]


@pytest.mark.usefixtures("send_files_as_urls")
def test_chat_prompt_files_with_query_branch() -> None:
    transform = AdvancedPromptTransform()
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")

    messages = transform._get_chat_model_prompt_messages(
        prompt_template=[],
        inputs={},
        query="query-text",
        files=[_image_file("image")],
        context=None,
        memory_config=None,
        memory=None,
        model_config=model_config,
    )

    assert messages == [
        UserPromptMessage(content=[_image_content("image"), TextPromptMessageContent(data="query-text")])
    ]


def test_set_context_query_histories_variable_helpers() -> None:
    transform = AdvancedPromptTransform()
    parser_context = PromptTemplateParser(template="{{#context#}}")
    parser_query = PromptTemplateParser(template="{{#query#}}")
    parser_hist = PromptTemplateParser(template="{{#histories#}}")
    model_config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    memory_config = MemoryConfig(
        role_prefix=MemoryConfig.RolePrefix(user="Human", assistant="Assistant"),
        window=MemoryConfig.WindowConfig(enabled=False),
    )

    assert transform._set_context_variable(None, parser_context, {})["#context#"] == ""
    assert transform._set_query_variable("", parser_query, {})["#query#"] == ""
    assert transform._set_query_variable("x", parser_query, {})["#query#"] == "x"
    assert (
        transform._set_histories_variable(
            memory=None,  # type: ignore[arg-type]
            memory_config=memory_config,
            raw_prompt="{{#histories#}}",
            role_prefix=memory_config.role_prefix,  # type: ignore[arg-type]
            parser=parser_hist,
            prompt_inputs={},
            model_config=model_config,
        )["#histories#"]
        == ""
    )
