import hashlib
import re
from pathlib import Path

import pytest
import tiktoken
import tiktoken.load
from pydantic import JsonValue
from tiktoken.registry import ENCODINGS

from core.app.llm.token_estimator import (
    _VOCABS,
    DEFAULT_METERED_CONTEXT_SIZE,
    _cached_encoding,
    _estimate_content_block,
    _estimate_text,
    _local_encoding,
    _LocalEncoding,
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

# The 119-byte sentence is 22 ordinary tokens in o200k_base, cl100k_base and GPT-2.
_SENTENCE = (
    " Each request includes a message and a list of available tools."
    " The server records usage when the response is complete."
)
_ENGLISH_8K = _SENTENCE * 372 + " Each request includes a message and a list"
_ENGLISH_35K = _SENTENCE * 1629 + " Each request"
_HOSTED_MODELS = (
    "gpt-4o-mini",
    "gpt-5-mini",
    "claude-opus-4-8",
    "gemini-2.5-flash",
    "qwen-plus",
    "grok-4.5",
    "deepseek-chat",
)


@pytest.fixture(autouse=True)
def offline_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate every test from developer caches and fail on any lazy vocabulary fetch."""

    def reject_fetch(blobpath: str) -> bytes:
        pytest.fail(f"Unexpected tiktoken fetch: {blobpath}")

    monkeypatch.setattr(tiktoken.load, "read_file", reject_fetch)
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    for name in _VOCABS:
        monkeypatch.delitem(ENCODINGS, name, raising=False)


@pytest.fixture
def english_encoding() -> tiktoken.Encoding:
    """Build a small offline BPE with the exact ordinary pieces used in the English samples."""
    ranks = {bytes([index]): index for index in range(256)}
    for word in re.findall(r" ?[A-Za-z]+", _SENTENCE):
        ranks.setdefault(word.encode(), len(ranks))
    return tiktoken.Encoding("o200k_base", pat_str=_VOCABS["o200k_base"][2], mergeable_ranks=ranks, special_tokens={})


@pytest.mark.parametrize("model", _HOSTED_MODELS)
@pytest.mark.parametrize(("text", "actual"), [(_ENGLISH_8K, 8192), (_ENGLISH_35K, 35840)], ids=["8k", "35k"])
def test_hosted_english_reservations_cold_and_warm(
    monkeypatch: pytest.MonkeyPatch, english_encoding: tiktoken.Encoding, model: str, text: str, actual: int
) -> None:
    assert len(english_encoding.encode_ordinary(text)) == actual
    messages = [UserPromptMessage(content=text)]
    cold = estimate_input_tokens(model_name=model, prompt_messages=messages)
    assert actual * 1.5 <= cold <= actual * 2.2
    assert "o200k_base" not in ENCODINGS

    monkeypatch.setitem(ENCODINGS, "o200k_base", english_encoding)
    warm = estimate_input_tokens(model_name=model, prompt_messages=messages)
    assert actual <= warm < cold
    assert (warm < 32000) == (cold < 32000) == (actual == 8192)
    margin = 125 if model.startswith("gpt-") else 135
    assert _estimate_text(text, _local_encoding(model)) == (actual * margin + 99) // 100


@pytest.mark.parametrize("model", _HOSTED_MODELS)
@pytest.mark.parametrize(
    ("sample", "actual"),
    [
        ("请检查订单状态，并在发货后通知客户。", 1920),
        ("こんにちは世界。안녕하세요! 🌏", 2560),
        ("Dify 支持模型调用，please check the token usage before publishing.\n", 2304),
        ('{"id":123,"name":"test","tags":["a","b"],"ok":true}\n', 2688),
        ("def total(items):\n    return sum(item['price'] * item['qty'] for item in items)\n", 3072),
        ("!@#$%^&*()[]{}<>?/\\|~`", 1920),
        ("a b c d e f g h ", 1025),
    ],
    ids=["chinese", "cjk-emoji", "mixed", "json", "python", "symbols", "short-words"],
)
def test_offline_samples_cover_reference_token_counts(
    monkeypatch: pytest.MonkeyPatch, english_encoding: tiktoken.Encoding, model: str, sample: str, actual: int
) -> None:
    # Frozen maxima for 128 repeats over o200k_base, cl100k_base, DashScope's
    # Qwen vocabulary and the legacy Anthropic tokenizer, all measured offline.
    text = sample * 128
    assert _estimate_text(text, _local_encoding(model)) >= actual
    monkeypatch.setitem(ENCODINGS, "o200k_base", english_encoding)
    assert _estimate_text(text, _local_encoding(model)) >= actual


def test_proxy_protects_long_numbers_symbols_and_multibyte_merges(monkeypatch: pytest.MonkeyPatch) -> None:
    ranks = {bytes([index]): index for index in range(256)}
    for piece in ("123", "456", "789", "!!!!!!!!", "こんにちは", "世界"):
        ranks[piece.encode()] = len(ranks)
    encoding = tiktoken.Encoding(
        "o200k_base", pat_str=_VOCABS["o200k_base"][2], mergeable_ranks=ranks, special_tokens={}
    )
    monkeypatch.setitem(ENCODINGS, "o200k_base", encoding)
    proxy = _local_encoding("qwen-plus")
    assert _estimate_text("123456789", proxy) >= 9
    assert _estimate_text("!!!!!!!!", proxy) >= 8
    assert _estimate_text("こんにちは", proxy) >= 10
    # DashScope Qwen counts single digits even in JSON.
    text = '{"id":"1234567890123456789012345678901234567890","a":true}\n' * 128
    assert _estimate_text(text, proxy) >= 6144
    assert _estimate_text(text, None) >= 6144


@pytest.mark.parametrize("name", ["o200k_base", "cl100k_base", "gpt2"])
def test_verified_disk_cache_is_read_once_without_registry_mutation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    # A tiny pinned vocabulary exercises both disk formats without downloading
    # or committing multi-megabyte tokenizer data.
    if name == "gpt2":
        data = b'{"a":0,"b":1,"\\u0120":2,"ab":3,"<|endoftext|>":4}'
    else:
        data = b"YQ== 0\nYg== 1\nIA== 2\nYWI= 3\n"
    key, _, pattern = _VOCABS[name]
    monkeypatch.setitem(_VOCABS, name, (key, hashlib.sha256(data).hexdigest(), pattern))
    path = tmp_path / key
    path.write_bytes(data)
    local = _local_encoding("gpt-4o-mini")
    assert local is not None
    assert local.exact == (name == "o200k_base")
    assert local.bpe.encode_ordinary("ab ") == [3, 2]
    assert name not in ENCODINGS
    if name == "cl100k_base":
        monkeypatch.setitem(ENCODINGS, "o200k_base", local.bpe)
        assert _local_encoding("gpt-4") == _LocalEncoding(local.bpe, exact=True)
        monkeypatch.delitem(ENCODINGS, "o200k_base")
    path.unlink()
    assert _local_encoding("gemini-2.5-flash") == _LocalEncoding(local.bpe, exact=False)
    for model in ("gpt-5.1", "gpt-5.4", "GPT-6-luna", "o1.future", "o3.future", "o4.future"):
        assert _local_encoding(model) == _LocalEncoding(local.bpe, exact=False)


def test_unpinned_encodings_and_disabled_disk_cache_do_not_evict_local_vocabularies(
    monkeypatch: pytest.MonkeyPatch, english_encoding: tiktoken.Encoding
) -> None:
    monkeypatch.setitem(tiktoken.model.MODEL_TO_ENCODING, "future-model", "future-bpe")
    assert _local_encoding("gpt-4o-mini") is None  # Populate all three disk cache slots with misses.
    misses = _cached_encoding.cache_info().misses
    assert _local_encoding("future-model") is None
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")
    assert _local_encoding("gpt-4o-mini") is None
    assert _cached_encoding.cache_info().misses == misses
    monkeypatch.setitem(ENCODINGS, "future-bpe", english_encoding)
    assert _local_encoding("future-model") == _LocalEncoding(english_encoding, exact=True)


def test_corrupt_or_disabled_caches_never_download_or_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / _VOCABS["o200k_base"][0]
    path.write_bytes(b"corrupt")
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR")
    monkeypatch.setenv("DATA_GYM_CACHE_DIR", str(tmp_path))
    assert _local_encoding("gpt-5-mini") is None
    assert path.read_bytes() == b"corrupt"
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")
    assert _local_encoding("qwen-plus") is None


def test_tokenizer_error_still_reserves_english_and_unicode(
    monkeypatch: pytest.MonkeyPatch, english_encoding: tiktoken.Encoding
) -> None:
    def fail_encoding(text: str) -> list[int]:
        raise ValueError(text)

    monkeypatch.setattr(english_encoding, "encode_ordinary", fail_encoding)
    text = _ENGLISH_8K + "中文🌏"
    assert _estimate_text(text, _LocalEncoding(english_encoding, exact=True)) == _estimate_text(text, None)
    assert _estimate_text("中文🌏", None) == 10
    assert _estimate_text("!#1234_Zz_xxx?!", None) == len("!#1234_Zz_xxx?!")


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


@pytest.mark.parametrize("model", _HOSTED_MODELS)
@pytest.mark.parametrize("warm", [False, True])
def test_tools_and_tool_calls_increase_reservation(
    model: str, warm: bool, monkeypatch: pytest.MonkeyPatch, english_encoding: tiktoken.Encoding
) -> None:
    if warm:
        monkeypatch.setitem(ENCODINGS, "o200k_base", english_encoding)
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
    base = estimate_input_tokens(model_name=model, prompt_messages=[user])
    tools = estimate_input_tokens(model_name=model, prompt_messages=[user], tools=[tool])
    turns = estimate_input_tokens(
        model_name=model,
        prompt_messages=[user, assistant, ToolPromptMessage(tool_call_id="call1", content="Result")],
        tools=[tool],
    )
    assert turns > tools > base > 0
    # Maxima over the offline reference vocabularies, including GPT-2.
    assert tools - base >= 32 + 50
    assert turns >= 115
    assert estimate_input_tokens(model_name=model, prompt_messages=[], tools=[tool]) > 0


def test_structured_text_and_opaque_media_use_local_conservative_allowance() -> None:
    text = TextPromptMessageContent(data="Look at the document", opaque_body={"future_protocol": "data"})
    image = ImagePromptMessageContent(format="png", mime_type="image/png", url="https://example.test/image.png")
    document = DocumentPromptMessageContent(format="pdf", mime_type="application/pdf", base64_data="AA==")
    mixed = UserPromptMessage(content=[text, image, document])
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[mixed]) >= 2 * DEFAULT_METERED_CONTEXT_SIZE
    assert estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[mixed], context_size=200000) >= 400000


def test_unknown_content_block_uses_context_bound() -> None:
    assert _estimate_content_block({"type": "future-media", "data": "opaque"}, None, 128000) >= 128000
    assert _estimate_content_block({"type": "text", "data": {"opaque": True}}, None, 200000) >= 200000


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
    exact = _LocalEncoding(encoding, exact=True)
    assert _estimate_text("abcde", exact) == 7
    assert _estimate_text("<|endoftext|>", exact) >= len("<|endoftext|>")
    name = tiktoken.encoding_name_for_model("gpt-4o-mini")
    monkeypatch.delitem(ENCODINGS, name, raising=False)
    # With no loaded encoding, no vocabulary fetch is attempted.
    assert _local_encoding("gpt-4o-mini") is None
    cold = estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[UserPromptMessage(content="hello")])
    assert name not in ENCODINGS
    monkeypatch.setitem(ENCODINGS, name, encoding)
    assert _local_encoding("gpt-4o-mini") == exact
    warm = estimate_input_tokens(model_name="gpt-4o-mini", prompt_messages=[UserPromptMessage(content="hello")])
    assert warm > cold
