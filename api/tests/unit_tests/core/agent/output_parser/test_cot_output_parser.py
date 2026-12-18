"""Unit tests for CotAgentOutputParser.

Verifies expected parsing behavior for streaming content and JSON payloads,
including edge cases such as empty/non-string content and malformed JSON.
Uses production model chunks and scratchpad actions. Implementation under test:
core.agent.output_parser.cot_output_parser.CotAgentOutputParser.
"""

import json
from typing import Protocol

import pytest

from core.agent.entities import AgentScratchpadUnit
from core.agent.output_parser.cot_output_parser import CotAgentOutputParser
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage


class _MakeChunk(Protocol):
    def __call__(self, content: str | None = None, usage: LLMUsage | None = None) -> LLMResultChunk: ...


class _UnsupportedContent:
    """Arbitrary non-string object passed as malformed message content."""


type _NonStringContent = int | float | list[str] | dict[str, str] | _UnsupportedContent
type _NonActionListPayload = list[int | list[str] | dict[str, str]]
type _UnsupportedActionInput = int | float | bool | list[str]


def _text_items(result: list[str | AgentScratchpadUnit.Action]) -> list[str]:
    """Return emitted text segments after asserting no Action was yielded.

    Preconditions: ``result`` is the materialized output of
    ``CotAgentOutputParser.handle_react_stream_output``.
    Postconditions: fails with ``AssertionError`` if any element is not a ``str``;
    otherwise returns all elements narrowed to ``list[str]``.
    """
    items = [item for item in result if isinstance(item, str)]
    assert len(items) == len(result)
    return items


@pytest.fixture
def usage_dict() -> dict[str, LLMUsage]:
    usage: dict[str, LLMUsage] = {}
    return usage


@pytest.fixture
def make_chunk() -> _MakeChunk:
    def _make_chunk(content: str | None = None, usage: LLMUsage | None = None) -> LLMResultChunk:
        return LLMResultChunk(
            model="test-model",
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=content), usage=usage),
        )

    return _make_chunk


# ============================================================
# Test Suite
# ============================================================


class TestCotAgentOutputParser:
    """Validate CotAgentOutputParser streaming + JSON parsing behavior.

    Lifecycle: no explicit setup/teardown; relies on pytest fixtures for
    production chunk/action models. Invariants: non-string/empty content
    yields no output, usage gets recorded when provided, and valid action JSON
    results in Action instantiation. Usage: invoke via pytest (e.g.,
    `pytest -k TestCotAgentOutputParser`).
    """

    # --------------------------------------------------------
    # Basic streaming & usage
    # --------------------------------------------------------

    def test_stream_plain_text(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk("hello world")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "".join(_text_items(result)) == "hello world"

    def test_stream_empty_string(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk("")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == []

    def test_stream_none_content(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk(None)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == []

    @pytest.mark.parametrize("content", [123, 12.5, [], {}, _UnsupportedContent()])
    def test_non_string_content(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: _NonStringContent
    ) -> None:
        # Deliberately corrupt only the message content to exercise the parser's
        # defensive handling of malformed provider output.
        chunk = make_chunk()
        chunk.delta.message = chunk.delta.message.model_copy(update={"content": content})
        result = list(CotAgentOutputParser.handle_react_stream_output([chunk], usage_dict))
        assert result == []

    def test_usage_update(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        usage_data = LLMUsage.empty_usage().model_copy(update={"total_tokens": 99})
        chunks = [make_chunk("abc", usage=usage_data)]
        list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert usage_dict["usage"] == usage_data

    # --------------------------------------------------------
    # JSON parsing (direct + streaming)
    # --------------------------------------------------------

    def test_single_json_action_valid(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = '{"action": "search", "input": "query"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input="query")]

    def test_json_list_unwrap(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = '[{"action": "lookup", "input": "abc"}]'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")
        ]

    def test_json_missing_fields_returns_string(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = '{"foo": "bar"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # Expect the serialized JSON to be yielded as a single element.
        assert result == [json.dumps({"foo": "bar"})]

    def test_invalid_json_string_input(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = "{invalid json}"
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert any("invalid json" in str(r) for r in result)

    def test_json_split_across_chunks(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [
            make_chunk('{"action": '),
            make_chunk('"multi", '),
            make_chunk('"input": "step"}'),
        ]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="multi", action_input="step")]

    def test_unclosed_json_at_end(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk('{"foo": "bar"')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        text_items = _text_items(result)
        assert any('{"foo": "bar"' in item for item in text_items)

    # --------------------------------------------------------
    # Code block JSON extraction
    # --------------------------------------------------------

    def test_code_block_json_valid(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = """```json
{"action": "lookup", "input": "abc"}
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")
        ]

    def test_code_block_multiple_json(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        # Multiple JSON objects inside single code fence (invalid combined JSON)
        # Parser should safely ignore invalid combined block
        content = """```json
{"action": "a1", "input": "x"}
{"action": "a2", "input": "y"}
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # No valid parsed action expected due to invalid combined JSON
        assert not any(isinstance(item, AgentScratchpadUnit.Action) for item in result)
        assert isinstance(result, list)

    def test_code_block_invalid_json(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = """```json
{invalid}
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result

    def test_unclosed_code_block(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk('```json {"a":1}')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        text_items = _text_items(result)
        assert any('```json {"a":1}' in item for item in text_items)

    # --------------------------------------------------------
    # Payloads that do not follow the single-action prompt format
    # --------------------------------------------------------

    def test_code_block_action_list_uses_first_action(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = """```json
[{"action": "a1", "action_input": {"q": 1}}, {"action": "a2", "action_input": {"q": 2}}]
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="a1", action_input={"q": 1})
        ]

    @pytest.mark.parametrize(
        "payload",
        [
            [],
            [1],
            [{"name": "a"}, {"name": "b"}],
            [["nested"], {"action": "a1", "action_input": "x"}],
        ],
    )
    def test_code_block_list_without_leading_action_returns_string(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], payload: _NonActionListPayload
    ) -> None:
        chunks = [make_chunk(f"```json\n{json.dumps(payload)}\n```")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert json.loads("".join(_text_items(result))) == payload

    @pytest.mark.parametrize(
        "content",
        [
            '{"action": "search", "action_input": {"q": "x"}, "reason": "need data"}',
            '{"reason": "need data", "action": "search", "action_input": {"q": "x"}}',
            '{"tool_name": "search", "tool_input": {"q": "x"}, "thought": "need data"}',
        ],
    )
    def test_extra_keys_do_not_replace_action_name(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str
    ) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    @pytest.mark.parametrize(
        "content",
        [
            '{"action": "search", "name": "wrong", "action_input": {"q": "x"}}',
            '{"name": "wrong", "action": "search", "action_input": {"q": "x"}}',
            '{"tool": "search", "name": "wrong", "action_input": {"q": "x"}}',
            '{"name": "wrong", "tool": "search", "action_input": {"q": "x"}}',
            '{"action_name": "search", "tool": "wrong", "action_input": {"q": "x"}}',
            '{"tool": "wrong", "action_name": "search", "action_input": {"q": "x"}}',
        ],
    )
    def test_name_key_priority_ignores_key_order(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str
    ) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    def test_unknown_name_key_is_still_accepted(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk('{"function": "search", "function_input": {"q": "x"}}')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    def test_non_string_action_name_returns_string(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        payload = {"action": ["search"], "action_input": {"q": "x"}}
        chunks = [make_chunk(json.dumps(payload))]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [json.dumps(payload)]

    @pytest.mark.parametrize("action_input", [42, 1.5, True, ["x"]])
    def test_unsupported_action_input_type_returns_string(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], action_input: _UnsupportedActionInput
    ) -> None:
        payload = {"action": "search", "action_input": action_input}
        chunks = [make_chunk(json.dumps(payload))]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [json.dumps(payload)]

    def test_non_action_json_keeps_non_ascii_text(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        chunks = [make_chunk('{"姓名": "张三"}')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == ['{"姓名": "张三"}']

    # --------------------------------------------------------
    # Action / Thought prefix handling
    # --------------------------------------------------------

    @pytest.mark.parametrize(
        "content",
        [
            " action: something",
            " ACTION: something",
            " thought: reasoning",
            " THOUGHT: reasoning",
        ],
    )
    def test_prefix_handling(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(str(item) for item in result)
        expected_word = "something" if "action:" in content.lower() else "reasoning"
        assert expected_word in joined
        assert "action:" not in joined.lower()
        assert "thought:" not in joined.lower()

    def test_prefix_mid_word_yield_delta_branch(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk("xaction: test")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "x" in "".join(map(str, result))

    # --------------------------------------------------------
    # Trailing incomplete marker prefixes (issue #43350)
    # --------------------------------------------------------

    @pytest.mark.parametrize("marker", ["action:", "thought:", "ACTION:", "THOUGHT:"])
    @pytest.mark.parametrize("prefix_len", range(1, 7))
    def test_trailing_incomplete_prefix_is_flushed(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], marker: str, prefix_len: int
    ) -> None:
        text = f"hello {marker[:prefix_len]}"
        chunks = [make_chunk(text)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "".join(_text_items(result)) == text

    @pytest.mark.parametrize("marker", ["action:", "thought:"])
    def test_trailing_incomplete_prefix_is_flushed_char_by_char(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], marker: str
    ) -> None:
        for prefix_len in range(1, len(marker)):
            text = f"hello {marker[:prefix_len]}"
            chunks = [make_chunk(char) for char in text]
            result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
            assert "".join(_text_items(result)) == text

    def test_trailing_incomplete_prefix_after_complete_marker(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        text = "thought: ok\nhello acti"
        chunks = [make_chunk(text)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(_text_items(result))
        assert "ok" in joined
        assert "hello acti" in joined

    @pytest.mark.parametrize("marker", ["action:", "thought:", "ACTION:", "THOUGHT:"])
    def test_complete_trailing_marker_still_consumed(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], marker: str
    ) -> None:
        chunks = [make_chunk(f"hello {marker}")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(_text_items(result)).lower()
        assert "hello" in joined
        assert "action:" not in joined
        assert "thought:" not in joined

    # --------------------------------------------------------
    # Mixed streaming scenarios
    # --------------------------------------------------------

    def test_text_json_text_mix(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = 'start {"action": "mix", "input": "1"} end'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # JSON action should be parsed
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="mix", action_input="1")
        ]
        # Ensure surrounding text is streamed (character-level)
        joined = "".join(r for r in result if isinstance(r, str))
        assert "start" in joined
        assert "end" in joined

    def test_multiple_code_blocks_in_stream(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = '```json\n{"action":"a1","input":"x"}\n```middle```json\n{"action":"a2","input":"y"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="a1", action_input="x"),
            AgentScratchpadUnit.Action(action_name="a2", action_input="y"),
        ]

    def test_backtick_noise(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [make_chunk("text with ` random ` backticks")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "text with" in "".join(_text_items(result))

    # --------------------------------------------------------
    # Boundary & edge inputs
    # --------------------------------------------------------

    @pytest.mark.parametrize(
        "content",
        [
            "```",
            "{",
            "}",
            "```json",
            "action:",
            "thought:",
            "   ",
        ],
    )
    def test_edge_inputs(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(_text_items(result))
        if content == "   ":
            assert result == [] or joined == content
        if content in {"```", "{", "}", "```json"}:
            assert content in joined
        if content.lower() in {"action:", "thought:"}:
            assert "action:" not in joined.lower()
            assert "thought:" not in joined.lower()


class TestCotAgentOutputParserJsonStringContext:
    """Braces inside JSON string values must not move the payload boundary.

    A ReAct action payload is one JSON object. String values routinely hold code,
    templates and regular expressions, so a brace inside a string is content, not
    structure. It must neither close the payload early nor leak into the text
    stream, and braces outside a payload must not be buffered as payload text.
    """

    @staticmethod
    def _actions(result: list[str | AgentScratchpadUnit.Action]) -> list[AgentScratchpadUnit.Action]:
        return [item for item in result if isinstance(item, AgentScratchpadUnit.Action)]

    @staticmethod
    def _text(result: list[str | AgentScratchpadUnit.Action]) -> str:
        return "".join(item for item in result if isinstance(item, str))

    def test_closing_brace_inside_action_input_string(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '{"action": "search", "input": "close } brace"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="close } brace")]

    def test_escaped_quote_around_brace_in_action_input(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '{"action": "search", "input": "say \\"hi }\\" now"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(action_name="search", action_input='say "hi }" now')
        ]

    def test_unbalanced_opening_brace_in_action_input_keeps_following_text(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '{"action": "code", "input": "values = {1, 2"}\nFinal Answer: done'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="code", action_input="values = {1, 2")]
        assert "Final Answer: done" in self._text(result)

    def test_nested_input_keeps_braces_in_strings(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '{"action": "http", "input": {"url": "https://x/{id}", "body": {"tpl": "a}b"}}}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(
                action_name="http",
                action_input={"url": "https://x/{id}", "body": {"tpl": "a}b"}},
            )
        ]
        assert self._text(result).strip() == ""

    def test_stray_closing_brace_in_prose_does_not_swallow_the_action(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = 'the set } is empty\n{"action": "search", "input": "q"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="q")]
        assert self._text(result).strip() == "the set } is empty"


class TestCotAgentOutputParserFenceRecovery:
    """Non-JSON fences and stray braces must not stall streaming (issue #47832).

    Closing a fence without JSON used to leave ``in_code_block`` set forever, so
    everything after the fence was swallowed into the buffer; a stray ``{`` in
    prose started JSON accumulation and the following fenced action was never
    detected; and pure-letter lines inside multiline JSON string values were
    stripped. Each test below pins one of those cases.
    """

    @staticmethod
    def _actions(result: list[str | AgentScratchpadUnit.Action]) -> list[AgentScratchpadUnit.Action]:
        return [item for item in result if isinstance(item, AgentScratchpadUnit.Action)]

    @staticmethod
    def _text(result: list[str | AgentScratchpadUnit.Action]) -> str:
        return "".join(item for item in result if isinstance(item, str))

    def test_non_json_fence_then_raw_json_action(self, make_chunk, usage_dict) -> None:
        content = 'Thought: example\n```python\nprint(1)\n```\nAction: {"action": "run", "action_input": "1"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="1")]
        assert "```python\nprint(1)\n```" in self._text(result)
        assert "example" in self._text(result)

    def test_non_json_fence_then_raw_json_action_char_by_char(self, make_chunk, usage_dict) -> None:
        content = 'Thought: example\n```python\nprint(1)\n```\nAction: {"action": "run", "action_input": "1"}'
        chunks = [make_chunk(char) for char in content]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="1")]
        assert "```python\nprint(1)\n```" in self._text(result)

    def test_non_json_fence_and_prose_then_fenced_json_action(self, make_chunk, usage_dict) -> None:
        content = '```python\nx = 1\n```\nExplanation here.\n```json\n{"action": "run", "action_input": "x"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="x")]
        assert "x = 1" in self._text(result)
        assert "Explanation here." in self._text(result)

    def test_stray_opening_brace_then_fenced_json_action(self, make_chunk, usage_dict) -> None:
        content = 'If x > 0 {\n```json\n{"action": "search", "action_input": "x"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert "If x > 0 {" in self._text(result)

    def test_stray_opening_brace_then_fenced_json_action_char_by_char(self, make_chunk, usage_dict) -> None:
        content = 'If x > 0 {\n```json\n{"action": "search", "action_input": "x"}\n```'
        chunks = [make_chunk(char) for char in content]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert "If x > 0 {" in self._text(result)

    def test_multiline_string_value_keeps_letter_only_lines(self, make_chunk, usage_dict) -> None:
        content = '```json\n{"action": "write", "action_input": "first\nsecond\n"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(action_name="write", action_input="first\nsecond\n")
        ]

    def test_embedded_backticks_in_json_string_do_not_close_fence(self, make_chunk, usage_dict) -> None:
        content = '```json\n{"action": "write", "action_input": "code ``` here"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="write", action_input="code ``` here")]
