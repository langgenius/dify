import pytest
import tiktoken
from pydantic import JsonValue
from tiktoken.registry import ENCODINGS

from core.app.llm.token_estimator import (
    DEFAULT_METERED_CONTEXT_SIZE,
    _estimate_content_block,
    _estimate_text,
    _local_encoding,
    estimate_input_tokens,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
)


def test_empty_input_is_zero_and_empty_message_is_not() -> None:
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[], tools=[]) == 0
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[UserPromptMessage()]) > 0


def test_unknown_model_uses_utf8_bytes_and_counts_message_protocol() -> None:
    text = "你好 🌏"
    one = estimate_input_tokens(model_name="not-a-model", prompt_messages=[UserPromptMessage(content=text)])
    assert one >= len(text.encode())
    assert one == estimate_input_tokens(model_name="not-a-model", prompt_messages=[UserPromptMessage(content=text)])
    multi = estimate_input_tokens(
        model_name="not-a-model",
        prompt_messages=[
            SystemPromptMessage(content="You are helpful."),
            UserPromptMessage(content=text, name="caller"),
            AssistantPromptMessage(content="Answer"),
        ],
    )
    assert multi > one


def test_tools_and_tool_calls_increase_reservation() -> None:
    user = UserPromptMessage(content="Search")
    tool = PromptMessageTool(
        name="search",
        description="Search the catalog",
        parameters={
            "type": "object",
            "properties": {
                "filters": {"type": "array", "items": {"type": "object", "properties": {"key": {"type": "string"}}}}
            },
            "required": ["filters"],
        },
    )
    assistant = AssistantPromptMessage(
        tool_calls=[
            AssistantPromptMessage.ToolCall(
                id="call1",
                type="function",
                function=AssistantPromptMessage.ToolCall.ToolCallFunction(name="search", arguments='{"filters": []}'),
            )
        ]
    )
    base = estimate_input_tokens(model_name="not-a-model", prompt_messages=[user])
    tools = estimate_input_tokens(model_name="not-a-model", prompt_messages=[user], tools=[tool])
    turns = estimate_input_tokens(
        model_name="not-a-model",
        prompt_messages=[user, assistant, ToolPromptMessage(tool_call_id="call1", content="Result")],
        tools=[tool],
    )
    assert turns > tools > base > 0
    assert tools - base >= len(tool.model_dump_json().encode())
    assert estimate_input_tokens(model_name="not-a-model", prompt_messages=[], tools=[tool]) > 0


def test_structured_text_and_opaque_media_use_local_conservative_allowance() -> None:
    text = TextPromptMessageContent(data="Look at the document", opaque_body={"future_protocol": "data"})
    image = ImagePromptMessageContent(format="png", mime_type="image/png", url="https://example.test/image.png")
    document = DocumentPromptMessageContent(format="pdf", mime_type="application/pdf", base64_data="AA==")
    mixed = UserPromptMessage(content=[text, image, document])
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[mixed]) >= 2 * DEFAULT_METERED_CONTEXT_SIZE
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[mixed], context_size=200000) >= 400000


def test_unknown_content_block_uses_context_bound() -> None:
    assert _estimate_content_block({"type": "future-media", "data": "opaque"}, None, 128000) >= 128000


def test_agent_wire_messages_budget_text_tools_and_opaque_media_without_rewriting() -> None:
    text: dict[str, JsonValue] = {"type": "text", "data": "read the attachment", "future_field": "opaque"}
    image: dict[str, JsonValue] = {"type": "image", "base64_data": "A" * 4096}
    text_content: list[JsonValue] = [text]
    mixed_content: list[JsonValue] = [text, image]
    prompt = AssistantPromptMessage(content="choose a tool", name="agent").model_dump(mode="json")
    text_only = estimate_input_tokens(
        model_name="unknown", prompt_messages=[prompt, {"role": "user", "content": text_content}]
    )
    with_media = estimate_input_tokens(
        model_name="unknown", prompt_messages=[prompt, {"role": "user", "content": mixed_content}]
    )
    assert 0 < text_only < DEFAULT_METERED_CONTEXT_SIZE
    assert with_media - text_only == _estimate_content_block(image, None, DEFAULT_METERED_CONTEXT_SIZE)
    assert text["future_field"] == "opaque"


def test_local_tokenizer_counts_literal_text_with_integer_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    # A real byte-level BPE encoding with no remote vocabulary dependency.
    encoding = tiktoken.Encoding(
        "local-byte-encoding",
        pat_str=r"(?s).+",
        mergeable_ranks={bytes([index]): index for index in range(256)},
        special_tokens={},
    )
    assert _estimate_text("abcde", encoding) == 7
    assert _estimate_text("<|endoftext|>", encoding) >= len("<|endoftext|>")
    name = tiktoken.encoding_name_for_model("gpt-4o-mini")
    monkeypatch.delitem(ENCODINGS, name, raising=False)
    # With no loaded encoding, no vocabulary fetch is attempted.
    assert _local_encoding("gpt-4o-mini") is None
    cold = estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[UserPromptMessage(content="hello")])
    assert name not in ENCODINGS
    monkeypatch.setitem(ENCODINGS, name, encoding)
    assert _local_encoding("gpt-4o-mini") is encoding
    warm = estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[UserPromptMessage(content="hello")])
    assert warm > cold
