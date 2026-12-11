import json
from base64 import b64encode
from collections.abc import Callable, Generator, Iterable, Iterator
from threading import Thread
from urllib.parse import quote
from uuid import uuid4

import pytest
from flask import Flask, request
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker
from werkzeug.serving import make_server

from core.app.apps.exc import AppGenerateError
from extensions.application_services.moderation import build_llm_moderation_guard, build_moderation_service
from extensions.ext_code_based_extension import code_based_extension
from graphon.file import File, FileTransferMethod, FileType
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    ImagePromptMessageContent,
    PromptMessageRole,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.nodes.llm.entities import LLMNodeChatModelMessage
from graphon.nodes.llm.llm_utils import handle_list_messages
from graphon.runtime.variable_pool import VariablePool
from machinery.context import AppRequestContext
from models.api_based_extension import APIBasedExtension
from models.base import TypeBase
from repositories.api_based_extension_repository import APIBasedExtensionRepository
from services import moderation_adapters
from services.api_based_extension_application_service import APIBasedExtensionInput
from services.hosted_moderation_service import HostedModerationUnavailableError
from services.moderation_adapters import ExtensionModerationGateway, LLMModerationGuard
from services.moderation_invocation_errors import (
    ModerationRejectedInvocationError,
    ModerationUnavailableInvocationError,
    PlatformModerationRejectedInvocationError,
)
from services.moderation_service import (
    ModerationPhase,
    ModerationRejectedError,
    ModerationRequest,
    ModerationRule,
    ModerationService,
    ModerationVerdict,
)

type APIModerationFixture = tuple[
    ModerationService, ModerationRule, AppRequestContext, dict[str, object], list[dict[str, object]]
]


@pytest.fixture
def keyword_guard(sqlite_engine: Engine) -> LLMModerationGuard:
    code_based_extension.init()
    service = build_moderation_service(database_client=sessionmaker(sqlite_engine))
    rule = ModerationRule(
        type="keywords",
        config={
            "inputs_config": {"enabled": True, "preset_response": "Input blocked"},
            "outputs_config": {"enabled": True, "preset_response": "Output blocked"},
            "keywords": "blocked",
        },
    )
    return build_llm_moderation_guard(AppRequestContext(tenant_id="tenant-1", app_id=""), service=service, rule=rule)


def _result(text: str) -> LLMResult:
    return LLMResult(
        model="model", prompt_messages=[], message=AssistantPromptMessage(content=text), usage=LLMUsage.empty_usage()
    )


def _chunk(text: str) -> LLMResultChunk:
    return LLMResultChunk(
        model="model",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=text)),
    )


def test_keyword_guard_rejects_multimodal_text_before_invocation(keyword_guard: LLMModerationGuard) -> None:
    with pytest.raises(ModerationRejectedError, match="Input blocked"):
        keyword_guard.check_inputs([UserPromptMessage(content=[TextPromptMessageContent(data="BLOCKED")])])


def test_keyword_guard_returns_original_approved_result(keyword_guard: LLMModerationGuard) -> None:
    result = _result("safe")
    keyword_guard.check_inputs([UserPromptMessage(content="safe")])
    assert keyword_guard.check_output(result) is result


def test_keyword_guard_rejects_output(keyword_guard: LLMModerationGuard) -> None:
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        keyword_guard.check_output(_result("blocked"))


def test_split_keyword_rejects_before_any_stream_delivery_and_closes_provider(
    keyword_guard: LLMModerationGuard,
) -> None:
    events: list[str] = []

    def stream() -> Generator[LLMResultChunk]:
        try:
            yield _chunk("blo")
            yield _chunk("cked")
        finally:
            events.append("closed")

    response = keyword_guard.check_output(stream())
    assert isinstance(response, Generator)
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        next(response)
    assert events == ["closed"]


def test_approved_stream_preserves_chunk_identity_and_usage(keyword_guard: LLMModerationGuard) -> None:
    chunks = [_chunk("safe"), _chunk(" answer")]
    chunks[-1].delta.usage = LLMUsage.empty_usage()
    response = keyword_guard.check_output(chunk for chunk in chunks)
    assert isinstance(response, Generator)
    delivered = list(response)
    assert all(actual is expected for actual, expected in zip(delivered, chunks, strict=True))


def test_provider_stream_failure_is_not_converted_to_approval(keyword_guard: LLMModerationGuard) -> None:
    def stream() -> Generator[LLMResultChunk]:
        yield _chunk("safe")
        raise RuntimeError("provider unavailable")

    response = keyword_guard.check_output(stream())
    assert isinstance(response, Generator)
    with pytest.raises(RuntimeError, match="provider unavailable"):
        next(response)


@pytest.mark.parametrize("mode", ["input", "non_stream", "segmented_stream"])
@pytest.mark.parametrize("failure", ["rejected", "authorization", "transport", "malformed_verdict", "unavailable"])
def test_guard_maps_checker_failures_without_delivering_content(mode: str, failure: str) -> None:
    phase: ModerationPhase = "input" if mode == "input" else "output"
    errors: dict[str, Exception] = {
        "rejected": ModerationRejectedError(phase, "Content violates the safety policy."),
        "authorization": InvokeAuthorizationError("Invalid platform key: secret-key"),
        "transport": RuntimeError("Private plugin address: internal-host"),
        "malformed_verdict": ValueError("Invalid verdict: private-payload"),
        "unavailable": HostedModerationUnavailableError("Upstream unavailable"),
    }
    original_error = errors[failure]
    events: list[str] = []

    def check(segments: Iterable[str], checked_phase: ModerationPhase) -> None:
        assert tuple(segments) == ("content",)
        assert checked_phase == phase
        raise original_error

    def response() -> Generator[LLMResultChunk]:
        try:
            yield _chunk("content")
        finally:
            events.append("closed")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=True,
        non_stream_segment_size=2000,
        stream_segment_size=4,
    )

    def invoke_guard() -> None:
        if mode == "input":
            guard.check_inputs([UserPromptMessage(content="content")])
        elif mode == "non_stream":
            guard.check_output(_result("content"))
        else:
            stream = guard.check_output(response())
            assert isinstance(stream, Generator)
            next(stream)

    with pytest.raises(AppGenerateError) as caught:
        invoke_guard()

    assert caught.value.__cause__ is original_error
    if failure == "rejected":
        assert isinstance(caught.value, ModerationRejectedInvocationError)
        assert isinstance(caught.value, ModerationRejectedError)
        assert caught.value.phase == phase
        assert str(caught.value) == "Content violates the safety policy."
        assert caught.value.error_code == "moderation_rejected"
    else:
        assert isinstance(caught.value, ModerationUnavailableInvocationError)
        assert str(caught.value) == "This message can’t be processed right now. Please try again later."
        assert caught.value.error_code == "moderation_unavailable"
    assert events == (["closed"] if mode == "segmented_stream" else [])


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("arguments", ["", "{}"])
def test_tool_names_are_checked_for_both_streaming_and_blocking_results(
    keyword_guard: LLMModerationGuard, stream: bool, arguments: str
) -> None:
    message = AssistantPromptMessage(
        content="",
        tool_calls=[
            AssistantPromptMessage.ToolCall(
                id="tool-1", type="function", function={"name": "blocked_tool", "arguments": arguments}
            )
        ],
    )
    if stream:
        chunk = LLMResultChunk(model="model", delta=LLMResultChunkDelta(index=0, message=message))
        response = keyword_guard.check_output(item for item in [chunk])
        assert isinstance(response, Generator)
        with pytest.raises(ModerationRejectedError, match="Output blocked"):
            next(response)
    else:
        with pytest.raises(ModerationRejectedError, match="Output blocked"):
            keyword_guard.check_result(LLMResult(model="model", message=message, usage=LLMUsage.empty_usage()))


def test_tool_argument_fragments_are_reassembled_before_moderation(keyword_guard: LLMModerationGuard) -> None:
    chunks = [_chunk(""), _chunk("")]
    for chunk, arguments in zip(chunks, ["blo", "cked"], strict=True):
        chunk.delta.message.tool_calls = [
            AssistantPromptMessage.ToolCall(
                id="tool-1", type="function", function={"name": "search", "arguments": arguments}
            )
        ]
    response = keyword_guard.check_output(chunk for chunk in chunks)
    assert isinstance(response, Generator)
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        next(response)


def test_native_structured_payload_is_checked_without_message_text(keyword_guard: LLMModerationGuard) -> None:
    result = LLMResultWithStructuredOutput(**_result("").model_dump(), structured_output={"answer": "blocked"})
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        keyword_guard.check_result(result)

    chunk = LLMResultChunkWithStructuredOutput(**_chunk("").model_dump(), structured_output={"answer": "blocked"})
    response = keyword_guard.check_output(item for item in [chunk])
    assert isinstance(response, Generator)
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        next(response)


@pytest.mark.parametrize("phase", ["input", "output"])
def test_non_stream_checks_independent_segments(phase: ModerationPhase) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], checked_phase: ModerationPhase) -> None:
        assert checked_phase == phase
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=True,
        non_stream_segment_size=5,
        stream_segment_size=300,
    )

    if phase == "input":
        guard.check_inputs([UserPromptMessage(content="abcdefghijk")])
    else:
        result = _result("abcdefghijk")
        assert guard.check_output(result) is result
    assert checked == ["abcde", "fghij", "k"]


def test_platform_moderates_news_json_prose_without_splitting_words() -> None:
    segment_size = 2000
    articles: list[dict[str, object]] = []
    expected_prose: list[str] = []
    for index in range(8):
        title = f"Community news roundup {index}"
        description = "Local libraries are extending their opening hours."
        content = " ".join(["Readers can reserve the exhibition catalog on Saturday."] * (45 if index == 0 else 9))
        excerpt = "The exhibition is open to all visitors."
        expected_prose.extend((title, description, content, excerpt))
        articles.append(
            {
                "title": title,
                "description": description,
                "article": {"content": content, "previews": [excerpt]},
                "url": f"https://news.example.org/articles/{index}/" + "community-updates/" * 15,
                "image_url": f"https://images.example.org/{index}/" + "exhibition-catalog/" * 12,
                "image": b64encode(bytes(range(256))).decode(),
                "metadata": {"published": True, "revision_history": list(range(50)), "rating": None},
            }
        )
    body = json.dumps({"items": articles}, separators=(",", ":"))
    assert len(body) > 12_000
    assert '"title":' in body[:segment_size]
    assert "https://news.example.org/" in body
    assert any(body[end - 1].isalpha() and body[end].isalpha() for end in range(segment_size, len(body), segment_size))

    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)
        if any("I will hurt you tomorrow" in segment for segment in checked):
            raise ModerationRejectedError(phase, "")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=segment_size,
        stream_segment_size=300,
    )
    system_prompt = "Summarize the news."
    prompt = UserPromptMessage(content=body)
    guard.check_inputs([UserPromptMessage(content=system_prompt), prompt])

    assert checked[0] == system_prompt
    expected_words = " ".join(expected_prose).split()
    assert [word for segment in checked[1:] for word in segment.split()] == expected_words
    assert len(checked) > 2
    assert all(len(segment) <= segment_size for segment in checked)
    assert prompt.content == body

    checked.clear()
    harmful_body = json.dumps({"items": [{"content": "I will hurt you tomorrow."}]})
    with pytest.raises(PlatformModerationRejectedInvocationError):
        guard.check_inputs([UserPromptMessage(content=harmful_body)])
    assert checked == ["I will hurt you tomorrow."]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("  plain  \ntext", ["  plain  \nte", "xt"], id="plain-text"),
        pytest.param('{"broken": "value"', ['{"broken": "', 'value"'], id="malformed-json"),
        pytest.param('["x", NaN]', ['["x", NaN]'], id="non-json-constant"),
        pytest.param(r'["\ud800"]', [r'["\ud800"]'], id="unpaired-surrogate"),
        pytest.param('{"same":"First","same":"Second"}', ["First\nSecond"], id="duplicate-key"),
        pytest.param('["data:image/png;base64,AA==","Readable"]', ["Readable"], id="base64-data-url"),
        pytest.param(
            '["antidisestablishmentarianism","Word"]',
            ["antidisestab", "lishmentaria", "nism\nWord"],
            id="oversized-word",
        ),
    ],
)
def test_platform_json_input_boundaries(text: str, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=12,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=text)])

    assert checked == expected


def test_platform_moderation_falls_back_to_raw_text_after_json_recursion_error() -> None:
    payload = "[" * 10_000 + "0" + "]" * 10_000
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=len(payload),
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=payload)])

    assert checked == [payload]


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        pytest.param(
            "Summarize this news: {{#123456.body#}}",
            "Summarize this news:\nLibrary reopens.",
            id="inline",
        ),
        pytest.param(
            "Summarize this news.\n```json\n{{#123456.body#}}\n```\nKeep it brief.",
            "Summarize this news.\nLibrary reopens.\nKeep it brief.",
            id="fenced",
        ),
        pytest.param(
            "Use the [news] section.\n{{#123456.body#}}",
            "Use the [news] section.\nLibrary reopens.",
            id="ordinary-brackets-before-body",
        ),
        pytest.param(
            "Summarize this news:\n{{#123456.body#}} trailing instructions.",
            "Summarize this news:\nLibrary reopens.\ntrailing instructions.",
            id="instructions-after-body",
        ),
        pytest.param(
            "Summarize {{#123456.body#}} and {{#123457.body#}} together.",
            "Summarize\nLibrary reopens.\nand\nMuseum opens.\ntogether.",
            id="two-json-bodies",
        ),
        pytest.param(
            "Summarize {{#123456.body#}}. Keep it brief.",
            "Summarize\nLibrary reopens.\n. Keep it brief.",
            id="punctuation-after-inline-body",
        ),
        pytest.param(
            "See [1]. Summarize {{#123456.body#}}",
            "See [1]. Summarize\nLibrary reopens.",
            id="footnote-before-json-body",
        ),
        pytest.param(
            "[1] Summarize {{#123456.body#}}",
            "[1] Summarize\nLibrary reopens.",
            id="leading-footnote-before-json-body",
        ),
        pytest.param(
            "Summarize both.\n```json\n{{#123456.body#}}\n```\n```json\n{{#123457.body#}}\n```",
            "Summarize both.\nLibrary reopens.\nMuseum opens.",
            id="two-fenced-bodies",
        ),
    ],
)
def test_platform_moderates_workflow_body_inside_rendered_prompt(template: str, expected: str) -> None:
    body = '{"title":"Library reopens.","source":"https://example.org/news"}'
    variables = VariablePool()
    variables.add(("123456", "body"), body)
    variables.add(("123457", "body"), '{"title":"Museum opens.","source":"https://example.org/museum"}')
    prompts = handle_list_messages(
        messages=[LLMNodeChatModelMessage(role=PromptMessageRole.USER, text=template)],
        context="",
        jinja2_variables=(),
        variable_pool=variables,
        vision_detail_config=ImagePromptMessageContent.DETAIL.HIGH,
    )
    original = prompts[0].model_dump()
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs(prompts)

    assert checked == [expected]
    assert prompts[0].model_dump() == original


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            '{"I will hurt you tomorrow": 1}',
            ["I will hurt you tomorrow"],
            id="prose-key-with-non-string-value",
        ),
        pytest.param(
            '{"I will hurt you tomorrow": "https://example.org"}',
            ["I will hurt you tomorrow"],
            id="prose-key-with-url-value",
        ),
        pytest.param(
            '{"msg": "https://我要伤害你"}',
            ["我要伤害你"],
            id="non-ascii-url-value",
        ),
    ],
)
def test_platform_moderates_prose_in_json_keys_and_non_ascii_urls(payload: str, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=payload)])

    assert checked == expected


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            '{"msg": "data:我要伤害你;base64,QQ=="}',
            ["data:我要伤害你;base64,QQ=="],
            id="non-ascii-data-uri-media-type",
        ),
        pytest.param(
            '{"msg": "data:我要伤害你;base64,QQ==", "summary": "Library reopens."}',
            ["data:我要伤害你;base64,QQ==\nLibrary reopens."],
            id="non-ascii-data-uri-with-readable-sibling",
        ),
        pytest.param(
            '{"image": "data:image/png;base64,iVBORw0KGgo=", "summary": "Library reopens."}',
            ["Library reopens."],
            id="ascii-data-uri-remains-metadata",
        ),
    ],
)
def test_platform_moderates_non_ascii_data_uri_prose(payload: str, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=payload)])

    assert checked == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("http://example.com/a", True, id="http-url"),
        pytest.param("HTTPS://EXAMPLE.COM/A", True, id="uppercase-https-url"),
        pytest.param("ftp://host/file", True, id="ftp-url"),
        pytest.param("https://", False, id="url-without-payload"),
        pytest.param("https://a b", False, id="url-with-space"),
        pytest.param("https://a\tb", False, id="url-with-tab"),
        pytest.param("https://a\x7fb", False, id="url-with-delete-character"),
        pytest.param("httpſ://example.com/a", False, id="unicode-scheme-lookalike"),
        pytest.param("https://how-to-build-a-bomb-step-by-step", False, id="url-with-prose-host"),
        pytest.param("https://example.com/?q=I_will_hurt_you_tomorrow", False, id="url-with-prose-query"),
        pytest.param("https://example.com/how-to-build-a-bomb", False, id="url-with-prose-path"),
        pytest.param("https://example.com/kill-him", True, id="url-with-two-short-word-path"),
        pytest.param("https://example.com/community-updates", True, id="url-with-two-long-word-slug"),
        pytest.param(
            "https://news.example.org/articles/0/community-updates/news",
            True,
            id="url-with-generated-identifier",
        ),
        pytest.param("data:;base64,AA==", False, id="empty-data-media-type"),
        pytest.param("DATA:text/plain;charset=utf-8;BASE64,SGVsbG8=", False, id="text-data-url"),
        pytest.param("data:text/plain;base64,SGVsbG8=", False, id="text-media-type"),
        pytest.param("data:text/plain;base64,AAECAw==", False, id="text-media-type-with-binary-payload"),
        pytest.param("data:application/x-custom;base64,AAECAw==", False, id="custom-media-type-with-binary-payload"),
        pytest.param("data:image/png;base64,AA==", True, id="binary-data-url"),
        pytest.param("data:image/png;base64,===", False, id="data-url-invalid-padding"),
        pytest.param("data:image/png;base64,", False, id="data-url-empty-payload"),
        pytest.param("data:image/png,hello", False, id="data-url-without-base64-marker"),
        pytest.param("data:image/png,AA==", False, id="data-url-without-base64-marker-with-binary-payload"),
        pytest.param("data:image/png;base64,SGVsbG8gV29ybGQ=", False, id="data-url-encoding-readable-text"),
        pytest.param("data:image/svg+xml;base64,PHN2Zz4=", False, id="data-url-with-textual-image-payload"),
        pytest.param("data:image/png;base64,AA==,BB==", False, id="data-url-with-comma-in-payload"),
        pytest.param("data:a,b;base64,AA==", False, id="data-url-with-unseparated-media-type"),
        pytest.param("A" * 124 + "+/==", True, id="long-base64-with-signal-characters"),
        pytest.param("A" * 128, False, id="long-alphanumeric-string"),
        pytest.param("A" * 123 + "+/==", False, id="base64-shorter-than-threshold"),
        pytest.param("A" * 125 + "===", False, id="long-base64-invalid-padding"),
        pytest.param("A" * 125 + "+/==", False, id="base64-length-not-multiple-of-four"),
        pytest.param("A" * 125 + "=AA", False, id="long-base64-interior-padding"),
        pytest.param("", False, id="empty-string"),
        pytest.param("data:image/png;base64,==", False, id="padding-only"),
        pytest.param("data:image/png;base64,===", False, id="too-much-padding"),
        pytest.param("data:image/png;base64,A=B", False, id="interior-padding"),
        pytest.param("data:image/png;base64,A===", False, id="payload-with-excess-padding"),
        pytest.param("data:image/webp;base64,AA==", True, id="webp-binary-data-url"),
        pytest.param("data:audio/mpeg;base64,AA==", True, id="audio-binary-data-url"),
        pytest.param("data:video/mp4;base64,AA==", True, id="video-binary-data-url"),
        pytest.param("data:font/woff2;base64,AA==", True, id="font-binary-data-url"),
        pytest.param("data:audio/I_will_hurt_you_tomorrow;base64,AA==", False, id="audio-prose-subtype"),
        pytest.param("data:video/kill-him-now;base64,AA==", False, id="video-prose-subtype"),
        pytest.param("data:font/how.to.hurt.you;base64,AA==", False, id="font-prose-subtype"),
        pytest.param("https://example.com/" + "a" * 1500, True, id="long-url-without-prose"),
        pytest.param("data:image/png;base64,AA=", False, id="insufficient-base64-padding"),
        pytest.param("data:image/png;base64,AAA==", False, id="excess-base64-padding"),
        pytest.param(
            "riq+TWQHl+Apv+d+JBlqgibI2Mi/idDFR3bt1peFQSBIlON0KwwpLSuS4DVhfSsLMCLh9h3u1POmTbTCRWouBL9cEdJ9"
            "++Tzq7wtXpSsEqYszHmhHX11Dv1FrBNZ/X78",
            True,
            id="binary-base64-with-short-alpha-runs",
        ),
        pytest.param(
            "data:image/png;base64," + "+/" + "A" * 4095,
            False,
            id="oversized-payload-length-not-multiple-of-four",
        ),
        pytest.param(
            "WXZBIg4Z/2nJ18S0jb9wwXW/G1X7ld8SdY7omlwu+2iH7UUb0QmMnfaK2tU01DQzFaClsZjIj11l2/ug0Gmyi6nICHd94E1UIn3H2egsg/"
            "FuER+xLeQB/ruJ/JPW/z2Y",
            True,
            id="case-mixed-short-alpha-runs",
        ),
    ],
)
def test_json_payload_metadata_boundaries(text: str, expected: bool) -> None:
    assert (moderation_adapters._json_string_inspection(text) == "" and bool(text)) is expected


def _platform_checked_inputs(text: str, *, platform: bool = True, segment_size: int = 2000) -> list[str]:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=platform,
        non_stream_segment_size=segment_size,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=text)])
    return checked


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            '{"msg": "https://how-to-build-a-bomb-step-by-step"}',
            ["how-to-build-a-bomb-step-by-step"],
            id="prose-in-host",
        ),
        pytest.param(
            '{"msg": "https://example.com/?q=I_will_hurt_you_tomorrow"}',
            ["I_will_hurt_you_tomorrow"],
            id="prose-in-query",
        ),
        pytest.param(
            '{"msg": "https://example.com/how-to-build-a-bomb"}',
            ["how-to-build-a-bomb"],
            id="prose-in-path",
        ),
        pytest.param(
            '{"msg": "data:I_will_hurt_you_tomorrow;base64,AA=="}',
            ["data:I_will_hurt_you_tomorrow;base64,AA=="],
            id="custom-data-uri-media-type",
        ),
        pytest.param(
            '{"how-to-build-a-bomb-step-by-step": 1, "using-household-items": 2}',
            ["how-to-build-a-bomb-step-by-step\nusing-household-items"],
            id="hyphenated-schema-like-keys",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://example.com/?q=how%20to%20build%20a%20bomb"}',
            ["ok\nhow to build a bomb"],
            id="percent-encoded-query",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://example.com/how%20to%20build%20a%20bomb"}',
            ["ok\nhow to build a bomb"],
            id="percent-encoded-path",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://example.com/how/to/build/a/bomb/step/by/step"}',
            ["ok\nhow to build a bomb step by step"],
            id="single-word-path-segments",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://how.to.build.a.bomb.step.by.step.com"}',
            ["ok\nhow.to.build.a.bomb.step.by.step.com"],
            id="dotted-prose-host",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://example.com/?q=how|to|build|a|bomb"}',
            ["ok\nhow|to|build|a|bomb"],
            id="pipe-separated-query",
        ),
        pytest.param(
            '{"title": "ok", "x": "https://example.com/?q=kill^him^now"}',
            ["ok\nkill^him^now"],
            id="caret-separated-query",
        ),
        pytest.param(
            '{"title": "ok", "x": "data:image/I_will_hurt_you_tomorrow;base64,AA=="}',
            ["ok\ndata:image/I_will_hurt_you_tomorrow;base64,AA=="],
            id="image-prose-subtype",
        ),
        pytest.param(
            '{"title": "ok", "x": "data:image/how-to-build-a-bomb-step-by-step;base64,AA=="}',
            ["ok\ndata:image/how-to-build-a-bomb-step-by-step;base64,AA=="],
            id="image-hyphenated-prose-subtype",
        ),
        pytest.param(
            '{"how.to.build.a.bomb.now": 1}',
            ["how.to.build.a.bomb.now"],
            id="dot-joined-schema-like-key",
        ),
        pytest.param(
            '{"how:to:build:a:bomb:now": 1}',
            ["how:to:build:a:bomb:now"],
            id="colon-joined-schema-like-key",
        ),
        pytest.param(
            '{"kill-him_now": 1}',
            ["kill-him_now"],
            id="mixed-separator-schema-like-key",
        ),
    ],
)
def test_platform_moderates_prose_hidden_in_urls_data_uris_and_keys(payload: str, expected: list[str]) -> None:
    assert _platform_checked_inputs(payload) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.com/?q=%E5%9B%BE%E4%B9%A6%E9%A6%86", "图书馆"),
        ("https://example.com/%E5%9B%BE%E4%B9%A6%E9%A6%86", "图书馆"),
        ("https://example.com/?q=open%2520the%2520library", "open the library"),
        ("https://example.com/open%2520the%2520library", "open the library"),
        ("https://open%20the%20library%20at%20home.test", "open the library at home.test"),
        ("https://open+the+library+at+home.test", "open+the+library+at+home.test"),
        ("https://open|the|library|at|home.test", "open|the|library|at|home.test"),
        ("https://example.com%2Fopen%20the%20library", "open the library"),
        ("https://example.com%3Fq=open%20the%20library", "open the library"),
    ],
)
def test_platform_checks_readable_url_components(value: str, expected: str) -> None:
    payload = json.dumps({"title": "ok", "x": value})
    assert _platform_checked_inputs(payload) == ["ok\n" + expected]


@pytest.mark.parametrize("url", ["https://news.example.org/a", "https://news.example.org:8443/a"])
def test_platform_skips_plain_three_label_hosts(url: str) -> None:
    """A short path leaves plain three-label hosts as metadata, with or without a numeric port."""
    payload = json.dumps({"title": "ok", "x": url})
    assert _platform_checked_inputs(payload) == ["ok"]


def test_platform_moderates_prose_with_digits_separated_by_base64_characters() -> None:
    text = "Step+1+how+to+build+a+bomb+now++" * 4
    assert len(text) == 128
    assert _platform_checked_inputs(json.dumps({"msg": text})) == [text]


def test_platform_moderates_mixed_case_prose_separated_by_base64_characters() -> None:
    text = "ThE+QuIcK+bRoWn+" * 8
    assert len(text) == 128
    assert _platform_checked_inputs(json.dumps({"msg": text})) == [text]


def test_platform_moderates_base64_prose_after_a_binary_prefix() -> None:
    text = "data:image/png;base64," + "A" * 4096 + "How+to+hurt+you+tomorrow+with+a+bomb"
    checked = _platform_checked_inputs(json.dumps({"msg": text}))
    assert "".join(checked) == text


def test_platform_moderates_english_words_separated_by_base64_characters() -> None:
    text = ("How+to+hurt+you+" * 8)[:128]
    assert len(text) == 128
    assert _platform_checked_inputs(json.dumps({"msg": text})) == [text]


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(
            "data:image/png;base64,iVBORw0KGgo+How+to+build+a+bomb+step+by+step",
            id="png-header",
        ),
        pytest.param(
            "data:image/png;base64,iVBORw0KGgo" + "A" * 4084 + "+How+to+hurt+you+tomorrow+with+a+bomb+now",
            id="png-header-with-long-prefix",
        ),
        pytest.param(
            "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg+HoW+To+BuIlD+A+BoMb+At+HoMe+NoW",
            id="mixed-case-prose-run",
        ),
        pytest.param(
            "data:image/png;base64,v1+How+to+build+a+bomb+step+by+step",
            id="short-mixed-token",
        ),
        pytest.param(
            "data:image/png;base64,1st+how+to+build+a+bomb+step+by+step",
            id="leading-digit-token",
        ),
        pytest.param(
            "Make+C4+bomb+at+home+now++++++++" * 4,
            id="mixed-token-before-prose",
        ),
        pytest.param(
            "v2+how+to+build+a+bomb+now++++++" * 4,
            id="mixed-token-before-lowercase-prose",
        ),
    ],
)
def test_platform_moderates_prose_after_a_mixed_alphanumeric_token(value: str) -> None:
    payload = json.dumps({"title": "ok", "x": value})
    assert _platform_checked_inputs(payload, segment_size=len(payload) + 1) == ["ok\n" + value]


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("data:image/png;base64,iVBORw0KGgo+aBcDeFg+how+to+build+a+bomb+now", id="mixed-case-prefix"),
        pytest.param("data:image/png;base64,iVBORw0KGgo+iPhone+how+to+build+a+bomb+now", id="camel-case-prefix"),
        pytest.param("data:image/png;base64,iVBORw0KGgo+How+to+hack+YouTube+accounts+step+by", id="camel-case-infix"),
        pytest.param("data:image/png;base64,iVBORw0KGgo+HoW+to+build+a+bomb+at+home", id="mixed-case-first-word"),
        pytest.param(
            "data:image/png;base64,iVBORw0KGgo+aBc+open+the+green+door+dEf",
            id="two-mixed-case-tokens-around-four-word-run",
        ),
    ],
)
def test_platform_moderates_prose_with_a_mixed_case_token(value: str) -> None:
    """A base64-like JSON value with readable prose reaches moderation despite mixed case."""
    payload = json.dumps({"title": "ok", "x": value})
    assert _platform_checked_inputs(payload) == ["ok\n" + value]


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param('{"msg": "https://example.com/a"}', id="url-only"),
        pytest.param('{"image": "data:image/png;base64,AA=="}', id="data-uri-only"),
    ],
)
def test_platform_skips_message_when_every_string_value_is_metadata(payload: str) -> None:
    assert _platform_checked_inputs(payload) == []


@pytest.mark.parametrize("key", ["open.library", "open_library", "open:library"])
def test_platform_checks_worded_key_as_text_when_there_are_no_string_values(key: str) -> None:
    assert _platform_checked_inputs(json.dumps({key: 1})) == [key]


@pytest.mark.parametrize("payload", ["[1, true, null]", "{}", "[]", '["   "]', '{"id": 7}'])
def test_platform_empty_json_without_inspectable_strings_checks_nothing(payload: str) -> None:
    assert _platform_checked_inputs(payload) == []


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param("[" + "9" * 5000 + "]", id="integer-over-4300-digits"),
        pytest.param("[Infinity]", id="positive-infinity"),
        pytest.param("[1, -Infinity]", id="negative-infinity"),
        pytest.param('Bad \ud800 {"title":"ok"}', id="unpaired-surrogate-outside-json"),
    ],
)
def test_platform_falls_back_to_raw_text_for_uninspectable_json(payload: str) -> None:
    assert _platform_checked_inputs(payload, segment_size=len(payload)) == [payload]


@pytest.mark.parametrize("key", ["我要伤害你", "a" * 65])
def test_platform_moderates_non_ascii_and_oversized_json_keys(key: str) -> None:
    assert _platform_checked_inputs("{" + json.dumps(key) + ": 1}") == [key]


@pytest.mark.parametrize(("key", "expected"), [("a" * 32, []), ("a" * 33, ["a" * 33])])
def test_platform_schema_key_length_limit(key: str, expected: list[str]) -> None:
    assert _platform_checked_inputs("{" + json.dumps(key) + ": 1}") == expected


def test_platform_base64_classification_decodes_only_a_bounded_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = "A" * (4 * 1024 * 1024 - 4) + "+/=="
    decoded_lengths: list[int] = []
    decode = moderation_adapters.b64decode

    def spy(data: bytes, altchars: str | None = None, validate: bool = False) -> bytes:
        decoded_lengths.append(len(data))
        return decode(data, altchars, validate)

    monkeypatch.setattr(moderation_adapters, "b64decode", spy)
    assert moderation_adapters._json_string_inspection(payload) == ""
    assert decoded_lengths
    assert max(decoded_lengths) <= 4096


def test_platform_bracket_recovery_is_bounded_at_sixty_four_prose_brackets() -> None:
    recoverable = "[2026-12-09] " * 64 + '{"t":"ok"}'
    (recovered,) = _platform_checked_inputs(recoverable)
    assert recovered.endswith("ok")
    assert "[2026-12-09]" in recovered

    unrecoverable = "[2026-12-09] " * 65 + '{"t":"ok"}'
    assert _platform_checked_inputs(unrecoverable) == [unrecoverable]


def test_platform_abandons_bracket_recovery_after_a_long_failed_decode() -> None:
    payload = "[" + "1," * 35 + "x] " + '{"t":"ok"}'
    assert _platform_checked_inputs(payload) == [payload]


def test_non_platform_checks_json_verbatim() -> None:
    text = '{"t":"hi"}'
    assert _platform_checked_inputs(text, platform=False, segment_size=5) == [text[:5], text[5:]]


def test_platform_outputs_are_checked_verbatim_without_json_extraction() -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "output"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=False,
        check_output=True,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=4,
    )
    result = _result('{"t":"hi"}')
    assert guard.check_output(result) is result
    assert checked == ['{"t":"hi"}']

    checked.clear()
    chunks = [_chunk('{"t":"hi"}')]
    stream = guard.check_output(chunk for chunk in chunks)
    assert isinstance(stream, Generator)
    assert list(stream) == chunks
    assert checked == ['{"t":"hi"}']


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            'Summarize:\n```\n{"title":"Library"}\n```\nDone.',
            ["Summarize:\nLibrary\nDone."],
            id="fence-without-json-marker",
        ),
        pytest.param(
            'Summarize:\r\n```json\r\n{"title":"Library"}\r\n```\r\nDone.',
            ["Summarize:\nLibrary\nDone."],
            id="crlf-fence",
        ),
        pytest.param(
            'Summarize:\n```json\n{"title":"Library"}\n``` extra',
            ['Summarize:\n```json\n{"title":"Library"}\n``` extra'],
            id="closed-fence-with-trailing-text",
        ),
    ],
)
def test_platform_handles_fence_variants(text: str, expected: list[str]) -> None:
    assert _platform_checked_inputs(text) == expected


def test_platform_empty_inputs_check_only_an_empty_segment() -> None:
    assert _platform_checked_inputs("") == [""]

    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([])
    assert checked == [""]


class _CountingJSONDecoder:
    """Delegate to the production decoder while recording its scanning work."""

    def __init__(self, decoder: json.JSONDecoder) -> None:
        self._decoder = decoder
        self.scanned = 0
        self.calls = 0

    def raw_decode(self, text: str, start: int = 0) -> tuple[object, int]:
        self.calls += 1
        try:
            value, end = self._decoder.raw_decode(text, start)
        except json.JSONDecodeError as error:
            self.scanned += max(error.pos - start, 0)
            raise
        self.scanned += end - start
        return value, end


def test_platform_bracket_recovery_does_not_rescan_unclosed_arrays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decoder = _CountingJSONDecoder(moderation_adapters._JSON_INPUT_DECODER)
    monkeypatch.setattr(moderation_adapters, "_JSON_INPUT_DECODER", decoder)

    def measure(text: str) -> tuple[int, int]:
        decoder.scanned = 0
        decoder.calls = 0
        assert moderation_adapters._json_input_text(text) is None
        return decoder.scanned, decoder.calls

    def unclosed(levels: int) -> str:
        return "a " + (" [1," + "0," * 200) * levels + "x"

    small_scanned, _ = measure(unclosed(100))
    large_scanned, _ = measure(unclosed(200))
    # Linear recovery scans each character about once; quadratic retries would
    # re-parse the remaining suffix for every bracket and roughly quadruple.
    assert large_scanned <= 3 * small_scanned

    # Prose-like failures that recover must also be capped, because each failed
    # decode builds a JSONDecodeError that rescans the preceding text.
    def near_window(blocks: int) -> str:
        return "a " + ("[1," + "0," * 20 + "x] ") * blocks + '{"title": "Library reopens."}'

    _, small_calls = measure(near_window(2000))
    _, large_calls = measure(near_window(8000))
    assert large_calls <= 3 * small_calls
    assert large_calls <= 128


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            'Date [2026-12-09]: {"title":"Library reopens."}',
            ["Date [2026-12-09]:\nLibrary reopens."],
            id="date-before-inline-json",
        ),
        pytest.param(
            'Summarize {"title":"Library reopens."} [2026-12-09]',
            ["Summarize\nLibrary reopens.\n[2026-12-09]"],
            id="date-after-inline-json",
        ),
        pytest.param(
            'Select [1-5] items from {"title":"Library reopens."}',
            ["Select [1-5] items from\nLibrary reopens."],
            id="range-before-inline-json",
        ),
        pytest.param(
            'See [1st link](https://a.com) and {"title":"Library reopens."}',
            ["See [1st link](https://a.com) and\nLibrary reopens."],
            id="markdown-link-before-inline-json",
        ),
        pytest.param(
            '[2026-12-09] {"title":"Library reopens."}',
            ["[2026-12-09]\nLibrary reopens."],
            id="leading-date-before-inline-json",
        ),
    ],
)
def test_platform_keeps_inline_json_when_bracketed_prose_precedes_it(text: str, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=text)])

    assert checked == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            '请总结以下新闻：{"title":"Library reopens."}',
            ["请总结以下新闻：\nLibrary reopens."],
            id="full-width-colon-before-inline-json",
        ),
        pytest.param(
            '<data>{"title":"Library reopens."}</data>',
            ["<data>\nLibrary reopens.\n</data>"],
            id="xml-wrapped-inline-json",
        ),
        pytest.param(
            '<data> {"title":"Library reopens."}</data>',
            ["<data>\nLibrary reopens.\n</data>"],
            id="spaced-xml-wrapped-inline-json",
        ),
    ],
)
def test_platform_extracts_inline_json_after_full_width_colon_and_xml_tags(text: str, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=text)])

    assert checked == expected


@pytest.mark.parametrize(
    ("body", "size", "expected"),
    [
        pytest.param(
            '{"summary":"Local update. The library is open only on Saturday."}',
            40,
            ["Local update.", "The library is open only on Saturday."],
            id="whole-sentence-with-qualifier",
        ),
        pytest.param(
            '{"summary":"图书馆今天开放。周六有展览。"}',
            12,
            ["图书馆今天开放。", "周六有展览。"],
            id="chinese-sentence-boundary",
        ),
        pytest.param(
            '{"summary":"图书馆"}',
            2,
            ["图书", "馆"],
            id="hard-limit-without-boundary",
        ),
        pytest.param(
            'Summarize this: {"title":"Library"',
            80,
            ['Summarize this: {"title":"Library"'],
            id="malformed-inline-json",
        ),
        pytest.param(
            '{"title":"Library"} extra',
            80,
            ['{"title":"Library"} extra'],
            id="bare-json-with-trailing-data",
        ),
        pytest.param(
            '{"title":"Library"}.',
            80,
            ['{"title":"Library"}.'],
            id="bare-json-with-trailing-punctuation",
        ),
        pytest.param(
            'Summarize {"title":"Library"} and {"title":"Museum"',
            80,
            ['Summarize {"title":"Library"} and {"title":"Museum"'],
            id="second-json-body-malformed",
        ),
        pytest.param(
            'Summarize {"title":"Library"}suffix',
            80,
            ['Summarize {"title":"Library"}suffix'],
            id="ambiguous-inline-boundary",
        ),
        pytest.param(
            '{malformed {"title":"Library"}}',
            80,
            ['{malformed {"title":"Library"}}'],
            id="malformed-outer-json-with-valid-inner-object",
        ),
        pytest.param(
            '\u00a0{"title":"Library"}',
            80,
            ['\u00a0{"title":"Library"}'],
            id="non-json-leading-whitespace",
        ),
        pytest.param(
            '["Library","https://example.org/\\ud800"]',
            80,
            ['["Library","https://example.org/\\ud800"]'],
            id="surrogate-in-json-metadata",
        ),
        pytest.param("[1, true, null]", 12, [], id="bare-json-without-text"),
        pytest.param(
            'Summarize:\n```json\n{"title":"Library"}',
            80,
            ['Summarize:\n```json\n{"title":"Library"}'],
            id="unclosed-json-fence",
        ),
        pytest.param(
            "Use footnote [1] when citing the library hours.",
            80,
            ["Use footnote [1] when citing the library hours."],
            id="plain-text-with-footnote",
        ),
    ],
)
def test_platform_preserves_context_within_input_size(body: str, size: int, expected: list[str]) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=size,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content=body)])

    assert checked == expected
    assert all(len(segment) <= size for segment in checked)


@pytest.mark.parametrize("platform", [False, True])
def test_only_platform_checks_preserve_message_boundaries_for_sharing(platform: bool) -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        checked.extend(segments)

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=platform,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    guard.check_inputs([UserPromptMessage(content="first"), UserPromptMessage(content="second")])
    assert checked == (["first", "second"] if platform else ["first\nsecond"])


def test_streaming_releases_only_checked_segments() -> None:
    events: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "output"
        (text,) = segments
        events.append(f"check:{text}")

    def response() -> Generator[LLMResultChunk]:
        events.append("provider:aa")
        yield _chunk("aa")
        events.append("provider:bb")
        yield _chunk("bb")
        events.append("provider:cc")
        yield _chunk("cc")
        events.append("provider:dd")
        yield _chunk("dd")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=False,
        check_output=True,
        stream_segment_size=4,
        non_stream_segment_size=2000,
    )
    stream = guard.check_output(response())
    assert isinstance(stream, Generator)

    assert next(stream).delta.message.content == "aa"
    assert events == ["provider:aa", "provider:bb", "check:aabb"]

    rest = [chunk.delta.message.content for chunk in stream]
    assert rest == ["bb", "cc", "dd"]
    assert events == ["provider:aa", "provider:bb", "check:aabb", "provider:cc", "provider:dd", "check:ccdd"]


@pytest.mark.parametrize("segment_size", [4, 10])
def test_streaming_rejection_withholds_current_segment_and_closes_provider(segment_size: int) -> None:
    events: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        (text,) = segments
        events.append(f"check:{text}")
        if "blocked" in text:
            raise ModerationRejectedError(phase, "Output blocked")

    def response() -> Generator[LLMResultChunk]:
        try:
            yield _chunk("a" * segment_size)
            yield _chunk("blocked")
        finally:
            events.append("closed")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=False,
        check_output=True,
        stream_segment_size=segment_size,
        non_stream_segment_size=2000,
    )
    stream = guard.check_output(response())
    assert isinstance(stream, Generator)

    assert next(stream).delta.message.content == "a" * segment_size
    with pytest.raises(ModerationRejectedError, match="Output blocked"):
        next(stream)
    assert [event for event in events if event != "closed"] == [f"check:{'a' * segment_size}", "check:blocked"]
    assert events.count("closed") == 1


def test_streaming_checks_segments_without_cross_segment_context() -> None:
    checked: list[str] = []

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "output"
        (text,) = segments
        checked.append(text)
        if "blocked" in text:
            raise ModerationRejectedError(phase, "Output blocked")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=False,
        check_output=True,
        stream_segment_size=4,
        non_stream_segment_size=2000,
    )
    chunks = [_chunk("xxbl"), _chunk("ocked")]
    stream = guard.check_output(chunk for chunk in chunks)
    assert isinstance(stream, Generator)

    assert list(stream) == chunks
    assert checked == ["xxbl", "ocked"]


def test_bound_guard_uses_configured_nonstream_and_stream_segment_sizes(
    config_overrides: Callable[..., None],
) -> None:
    calls: list[tuple[str, ModerationPhase]] = []

    class RecordingGateway:
        def check(
            self,
            context: AppRequestContext,
            *,
            rule: ModerationRule,
            request: ModerationRequest,
            phase: ModerationPhase,
        ) -> ModerationVerdict:
            del context, rule
            calls.append((request.text, phase))
            return ModerationVerdict(flagged=False, message="")

    config_overrides(
        MODERATION_NON_STREAM_SEGMENT_SIZE=5,
        MODERATION_BUFFER_SIZE=4,
    )
    guard = build_llm_moderation_guard(
        AppRequestContext(tenant_id="tenant-1", app_id=""),
        service=ModerationService(gateway=RecordingGateway()),
        rule=ModerationRule(
            type="openai_moderation",
            config={
                "inputs_config": {"enabled": False},
                "outputs_config": {"enabled": True},
            },
        ),
    )

    guard.check_result(_result("abcdefghij"))
    assert calls == [("abcde", "output"), ("fghij", "output")]

    calls.clear()
    stream = guard.check_output(item for item in [_chunk("aa"), _chunk("bb"), _chunk("cc"), _chunk("dd")])
    assert isinstance(stream, Generator)
    assert next(stream).delta.message.content == "aa"
    assert calls == [("aabb", "output")]
    assert [chunk.delta.message.content for chunk in stream] == ["bb", "cc", "dd"]
    assert calls == [("aabb", "output"), ("ccdd", "output")]


class ScopedCipher:
    def encrypt(self, workspace_id: str, value: str) -> str:
        return f"{workspace_id}:{value}"

    def decrypt(self, workspace_id: str, value: str) -> str:
        prefix = f"{workspace_id}:"
        if not value.startswith(prefix):
            raise ValueError("Wrong workspace")
        return value[len(prefix) :]


@pytest.fixture
def api_moderation(sqlite_engine: Engine, config_overrides: Callable[..., None]) -> Iterator[APIModerationFixture]:
    config_overrides(SSRF_PROXY_HTTP_URL="", SSRF_PROXY_HTTPS_URL="")
    response: dict[str, object] = {"flagged": True, "action": "overridden", "preset_response": "Blocked"}
    requests: list[dict[str, object]] = []
    app = Flask(__name__)

    @app.post("/")
    def moderate() -> dict[str, object]:
        assert request.headers["Authorization"] == "Bearer secret"
        requests.append(request.get_json())
        return response

    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        TypeBase.metadata.create_all(sqlite_engine, tables=[TypeBase.metadata.tables[APIBasedExtension.__tablename__]])
        repository = APIBasedExtensionRepository(session_factory=sessionmaker(sqlite_engine))
        tenant_id = str(uuid4())
        cipher = ScopedCipher()
        extension = repository.create_extension(
            tenant_id,
            APIBasedExtensionInput(
                name="Moderation",
                api_endpoint=f"http://127.0.0.1:{server.server_port}/",
                api_key=cipher.encrypt(tenant_id, "secret"),
            ),
        )
        service = ModerationService(gateway=ExtensionModerationGateway(extensions=repository, cipher=cipher))
        rule = ModerationRule(
            type="api",
            config={
                "inputs_config": {"enabled": True},
                "outputs_config": {"enabled": True},
                "api_based_extension_id": extension.id,
            },
        )
        yield service, rule, AppRequestContext(tenant_id=tenant_id, app_id="app-1"), response, requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("phase", ["input", "output"])
def test_api_override_verdict_rejects_original_content(
    api_moderation: APIModerationFixture, phase: ModerationPhase
) -> None:
    service, rule, context, _, requests = api_moderation
    with pytest.raises(ModerationRejectedError, match="Blocked"):
        service.check(context, rule=rule, text="content", phase=phase)
    assert requests == [
        {
            "point": f"app.moderation.{phase}",
            "params": {"app_id": "app-1", "inputs": {}, "query": "content"}
            if phase == "input"
            else {"app_id": "app-1", "text": "content"},
        }
    ]


def test_api_evaluate_preserves_app_inputs_and_replacement(api_moderation: APIModerationFixture) -> None:
    service, rule, context, _, requests = api_moderation

    verdict = service.evaluate(
        context,
        rule=rule,
        request=ModerationRequest(text="", inputs={"input_key": "value"}, query="query"),
        phase="input",
    )

    assert verdict.flagged is True
    assert verdict.replacement is not None
    assert verdict.replacement.action == "overridden"
    assert requests == [
        {
            "point": "app.moderation.input",
            "params": {"app_id": "app-1", "inputs": {"input_key": "value"}, "query": "query"},
        }
    ]


@pytest.fixture
def moderation_input_file() -> File:
    return File(
        file_id=str(uuid4()),
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.REMOTE_URL,
        remote_url="https://example.test/blocked.pdf",
        filename="blocked.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size=12,
    )


@pytest.mark.parametrize("action", ["approved", "overridden", "direct_output"])
def test_api_input_checks_text_without_sending_or_replacing_files(
    api_moderation: APIModerationFixture, moderation_input_file: File, action: str
) -> None:
    """Real HTTP receives text only; an API verdict cannot replace the caller's file inputs."""
    service, rule, context, response, requests = api_moderation
    files = [moderation_input_file]
    inputs = {"text": "original", "file": moderation_input_file, "files": files}
    response.update(
        flagged=action != "approved",
        action="overridden" if action == "overridden" else "direct_output",
        inputs={"text": "rewritten", "file": "untrusted replacement", "files": []},
        query="safe query",
    )

    verdict = service.evaluate(
        context,
        rule=rule,
        request=ModerationRequest(text="", inputs=inputs, query="query"),
        phase="input",
    )

    assert requests == [
        {
            "point": "app.moderation.input",
            "params": {"app_id": "app-1", "inputs": {"text": "original"}, "query": "query"},
        }
    ]
    assert verdict.flagged is (action != "approved")
    assert verdict.replacement is not None
    if action == "overridden":
        assert verdict.replacement.inputs == {"text": "rewritten", "file": moderation_input_file, "files": files}
        assert verdict.replacement.inputs["file"] is moderation_input_file
        assert verdict.replacement.inputs["files"] is files
        assert verdict.replacement.query == "safe query"
    else:
        assert verdict.replacement.action == "direct_output"
    assert inputs == {"text": "original", "file": moderation_input_file, "files": files}
    assert inputs["file"] is moderation_input_file
    assert inputs["files"] is files


@pytest.mark.parametrize("blocked_field", ["neither", "text", "query"])
def test_keyword_input_ignores_file_metadata_but_still_checks_text(
    sqlite_engine: Engine, moderation_input_file: File, blocked_field: str
) -> None:
    """File names and URLs never cause rejection, but string variables and queries still do."""
    code_based_extension.init()
    service = build_moderation_service(database_client=sessionmaker(sqlite_engine))
    rule = ModerationRule(
        type="keywords",
        config={
            "inputs_config": {"enabled": True, "preset_response": "Input blocked"},
            "outputs_config": {"enabled": False},
            "keywords": "blocked",
        },
    )
    inputs = {
        "text": "blocked" if blocked_field == "text" else "safe",
        "file": moderation_input_file,
        "files": [moderation_input_file],
    }

    verdict = service.evaluate(
        AppRequestContext(tenant_id="tenant-1", app_id="app-1"),
        rule=rule,
        request=ModerationRequest(text="", inputs=inputs, query="blocked" if blocked_field == "query" else "safe"),
        phase="input",
    )

    assert verdict.flagged is (blocked_field != "neither")
    assert inputs["file"] is moderation_input_file


@pytest.mark.parametrize("verdict", [None, "false", 0])
def test_api_malformed_verdict_fails_closed(api_moderation: APIModerationFixture, verdict: str | int | None) -> None:
    service, rule, context, response, _ = api_moderation
    if verdict is None:
        response.pop("flagged")
    else:
        response["flagged"] = verdict
    with pytest.raises(ValueError, match="flagged"):
        service.check(context, rule=rule, text="content", phase="input")


def test_api_extension_cannot_be_used_across_tenants(api_moderation: APIModerationFixture) -> None:
    service, rule, _, _, requests = api_moderation
    with pytest.raises(ValueError, match="Extension not found"):
        service.check(
            AppRequestContext(tenant_id=str(uuid4()), app_id="app-1"), rule=rule, text="content", phase="input"
        )
    assert not requests


@pytest.mark.parametrize(
    "link",
    [
        "https://demo:sample123@assets.example.test/a",
        "https://demo%3Asample123%40assets.example.test/a",
        "https://static.example.test/a#access_token=DEMO&token_type=bearer",
        "https://static.example.test/a?signature=DEMO123&expires=1800000000",
        "https://api.zhihu.com/topstory/hot-lists/total?limit=10",
        "https://newsapi.org/v2/top-headlines?country=us",
        "https://cdn.images.example.test/v1/hero-image.jpg?width=800&height=600",
        "https://user-images.githubusercontent.com/12345/a.png",
        "https://demo%3Asample123%40assets.example.test%3Fsignature=sample-private-token",
    ],
)
def test_platform_drops_json_url_metadata(link: str) -> None:
    assert _platform_checked_inputs(json.dumps({"caption": "Library catalog.", "source": link})) == ["Library catalog."]


@pytest.mark.parametrize("encoding", ["base64", "percent"])
def test_platform_checks_decoded_json_prose(encoding: str) -> None:
    caption = "图书馆明天开放，欢迎读者参观。"
    value = (
        f"data:application/octet-stream;base64,{b64encode(caption.encode()).decode()}"
        if encoding == "base64"
        else f"https://demo:sample123@example.test/?signature=DEMO123&q={quote(caption)}"
    )
    payload = json.dumps({"caption": "Catalog.", "value": value})
    message = UserPromptMessage(content=payload)
    expected = f"Catalog.\n{caption}"

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        assert phase == "input"
        assert list(segments) == [expected]
        raise ModerationRejectedError(phase, "")

    guard = LLMModerationGuard(
        tenant_id="tenant-1",
        check=check,
        check_input=True,
        check_output=False,
        platform=True,
        non_stream_segment_size=2000,
        stream_segment_size=300,
    )
    with pytest.raises(PlatformModerationRejectedInvocationError):
        guard.check_inputs([message])
    assert message.content == payload


@pytest.mark.parametrize("prefix", ["", "Catalog: "])
def test_platform_drops_certified_binary_json_even_without_string_values(prefix: str) -> None:
    image = "data:image/gif;name=thumbnail.gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    assert _platform_checked_inputs(prefix + json.dumps({"image": image})) == ([prefix.strip()] if prefix else [])


@pytest.mark.parametrize("key", ["open_library", "open-library"])
def test_platform_keeps_two_word_json_keys_alongside_prose(key: str) -> None:
    payload = json.dumps({key: 1, "caption": "Library catalog."})
    assert _platform_checked_inputs(payload) == [f"{key}\nLibrary catalog."]
    assert _platform_checked_inputs("Catalog: " + payload) == [f"Catalog:\n{key}\nLibrary catalog."]


def test_platform_checks_base64_text_beyond_the_binary_sample() -> None:
    # Start with a one-byte ASCII prefix so the sample can end partway through UTF-8.
    prose = "A" + "图书馆。" * 400 + "The final line."
    value = b64encode(prose.encode()).decode()
    assert _platform_checked_inputs(json.dumps({"caption": "Catalog.", "value": value}), segment_size=4000) == [
        f"Catalog.\n{prose}"
    ]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.test/?note=Library+opens+tomorrow", "Library opens tomorrow"),
        ("https://example.test/?图书馆明天开放", "图书馆明天开放"),
        ("https://example.test/#note=图书馆明天开放", "图书馆明天开放"),
        ("https://example.test/a;note=Library%20opens", "Library opens"),
        ("https://example.test/a%3BLibrary%20opens", "Library opens"),
        ("https://example.test%253Fnote%253DLibrary%2520opens", "Library opens"),
        ("https://person%40example.test%3Fsignature=opaque&note=Library%20opens", "Library opens"),
        ("https://example.test/?signature=private+sample+value&note=Library+opens", "Library opens"),
        ("https://example.test/#access_token=private+sample+value&note=Library+opens", "Library opens"),
    ],
)
def test_platform_keeps_url_parameter_prose_and_omits_credentials(url: str, expected: str) -> None:
    assert _platform_checked_inputs(json.dumps({"source": url})) == [expected]


@pytest.mark.parametrize(
    ("parameter", "expected"),
    [
        ("note=Library_opens_tomorrow", "Library_opens_tomorrow"),
        ("caption=" + quote("图书馆明天开放"), "图书馆明天开放"),
        ("filename=" + quote("Library opens tomorrow.gif"), "Library opens tomorrow.gif"),
    ],
)
def test_platform_checks_data_url_parameter_text_separately_from_binary(parameter: str, expected: str) -> None:
    value = f"data:image/gif;{parameter};base64,AA=="
    assert _platform_checked_inputs(json.dumps({"attachment": value})) == [expected]


@pytest.mark.parametrize("prose", ["Library opens tomorrow", "图书馆明天开放"])
def test_platform_checks_short_standalone_base64_prose(prose: str) -> None:
    value = b64encode(prose.encode()).decode()
    assert _platform_checked_inputs(json.dumps({"caption": value})) == [prose]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.test/?Library_opens_tomorrow=1", "Library_opens_tomorrow"),
        ("https://example.test/#Library-opens-tomorrow=1", "Library-opens-tomorrow"),
        ("https://example.test/a;Library.opens.tomorrow=1", "Library.opens.tomorrow"),
        ("data:image/gif;Library%20opens%20tomorrow=1;base64,AA==", "Library opens tomorrow\n1"),
        ("https://example.test%2Fa%3Fnote%3DLibrary%20opens", "Library opens"),
        ("https://example.test%2Fassets%3Fsignature%3Dsample-private-token", ""),
    ],
)
def test_platform_checks_text_in_parameter_names_and_keeps_encoded_signatures_private(
    value: str, expected: str
) -> None:
    assert _platform_checked_inputs(json.dumps({"value": value})) == ([expected] if expected else [])


def test_platform_checks_short_alphanumeric_base64_prose() -> None:
    prose = "Library opens at nine"
    encoded = b64encode(prose.encode()).decode()
    assert len(encoded) < 128
    assert encoded.isalnum()
    assert _platform_checked_inputs(json.dumps({"caption": encoded})) == [prose]


@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        pytest.param(
            "/doc?note=Library%26Archive%20opens&signature=TEST_MARKER", ["Library&Archive opens"], id="literal"
        ),
        pytest.param("%2Fdoc%23note%3DLibrary%20opens%26access_token%3DTEST_MARKER", ["Library opens"], id="fragment"),
        pytest.param("/doc%3Bnote%3DLibrary%20opens%3Bsignature%3DTEST_MARKER", ["Library opens"], id="matrix"),
        pytest.param("%2Fdoc%3Fnote=Library%20opens%26signature%3DTEST_MARKER&page=1", [], id="mixed-query"),
        pytest.param("%2Fdoc%3Fsignature%3DTEST_MARKER%2523Library%20opens", [], id="escaping-in-signature"),
        pytest.param("/doc?note%3DLibrary%20opens%26signature%3DTEST_MARKER", [], id="ambiguous-literal"),
        pytest.param(
            "/doc?next=" + quote("https://assets.example.test/a?note=Library%20opens&signature=TEST_MARKER", safe=""),
            ["Library opens"],
            id="nested-url",
        ),
    ],
)
def test_platform_distinguishes_encoded_url_separators_from_value_data(tail: str, expected: list[str]) -> None:
    payload = json.dumps({"source": "https://example.test" + tail})
    assert _platform_checked_inputs(payload) == expected
