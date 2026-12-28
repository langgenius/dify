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

    @pytest.mark.parametrize("content", ["", None])
    def test_stream_empty_content(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str | None
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output([make_chunk(content)], usage_dict))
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
        assert result == ["[", AgentScratchpadUnit.Action(action_name="lookup", action_input="abc"), "]"]

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param('{"foo": "bar"}', id="no-input"),
            pytest.param('{"action": ["search"], "action_input": {"q": "x"}}', id="list-name"),
            pytest.param('{"action": "search", "action_input": 42}', id="int-input"),
            pytest.param('{"action": "search", "action_input": 1.5}', id="float-input"),
            pytest.param('{"action": "search", "action_input": true}', id="bool-input"),
            pytest.param('{"action": "search", "action_input": ["x"]}', id="list-input"),
            pytest.param('{"姓名": "张三"}', id="non-ascii"),
            pytest.param("{invalid json}", id="invalid-json"),
            pytest.param('{"foo": "bar"', id="unclosed-json"),
            pytest.param("{", id="opening-brace"),
            pytest.param("}", id="closing-brace"),
        ],
    )
    def test_json_without_usable_action_is_one_text_item(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output([make_chunk(content)], usage_dict))
        assert result == [content]

    def test_json_split_across_chunks(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        chunks = [
            make_chunk('{"action": '),
            make_chunk('"multi", '),
            make_chunk('"input": "step"}'),
        ]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="multi", action_input="step")]

    # --------------------------------------------------------
    # Code block JSON extraction
    # --------------------------------------------------------

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(
                '```json\n{"action": "a1", "input": "x"}\n{"action": "a2", "input": "y"}\n```', id="two-json-objects"
            ),
            pytest.param("```json\n{invalid}\n```", id="invalid-json"),
            pytest.param('```json {"a":1}', id="unclosed"),
            pytest.param("```json", id="language-only"),
            pytest.param("```", id="fence-only"),
        ],
    )
    def test_code_block_without_parsable_json_is_returned_as_text(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output([make_chunk(content)], usage_dict))
        # The opening fence yields empty text deltas; the block itself is flushed as one item.
        assert [item for item in result if item != ""] == [content]

    # --------------------------------------------------------
    # Payloads that do not follow the single-action prompt format
    # --------------------------------------------------------

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            pytest.param(
                '{"action": "lookup", "input": "abc"}',
                AgentScratchpadUnit.Action(action_name="lookup", action_input="abc"),
                id="object",
            ),
            pytest.param(
                '[{"action": "a1", "action_input": {"q": 1}}, {"action": "a2", "action_input": {"q": 2}}]',
                AgentScratchpadUnit.Action(action_name="a1", action_input={"q": 1}),
                id="list-uses-first-action",
            ),
        ],
    )
    def test_code_block_yields_one_action(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        payload: str,
        expected: AgentScratchpadUnit.Action,
    ) -> None:
        chunks = [make_chunk(f"```json\n{payload}\n```")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # Fence characters are replaced by empty text deltas.
        assert [item for item in result if item != ""] == [expected]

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
            # Extra keys do not replace the action name.
            '{"action": "search", "action_input": {"q": "x"}, "reason": "need data"}',
            '{"reason": "need data", "action": "search", "action_input": {"q": "x"}}',
            '{"tool_name": "search", "tool_input": {"q": "x"}, "thought": "need data"}',
            # The priority of name keys does not depend on their order.
            '{"action": "search", "name": "wrong", "action_input": {"q": "x"}}',
            '{"name": "wrong", "action": "search", "action_input": {"q": "x"}}',
            '{"tool": "search", "name": "wrong", "action_input": {"q": "x"}}',
            '{"name": "wrong", "tool": "search", "action_input": {"q": "x"}}',
            '{"action_name": "search", "tool": "wrong", "action_input": {"q": "x"}}',
            '{"tool": "wrong", "action_name": "search", "action_input": {"q": "x"}}',
            # An unknown name key is still accepted.
            '{"function": "search", "function_input": {"q": "x"}}',
        ],
    )
    def test_action_name_key_selection(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str
    ) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    # --------------------------------------------------------
    # Action / Thought prefix handling
    # --------------------------------------------------------

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            (" action: something", "  something"),
            (" ACTION: something", "  something"),
            (" thought: reasoning", "  reasoning"),
            (" THOUGHT: reasoning", "  reasoning"),
            ("action:", ""),
            ("thought:", ""),
            # A complete marker at the end of the stream is consumed.
            ("hello action:", "hello "),
            ("hello thought:", "hello "),
            ("hello ACTION:", "hello "),
            ("hello THOUGHT:", "hello "),
            # A marker inside a word is ordinary text.
            ("xaction: test", "xaction: test"),
            # An incomplete marker after a complete one is flushed (issue #43350).
            ("thought: ok\nhello acti", " ok\nhello acti"),
            ("   ", "   "),
        ],
    )
    def test_prefix_handling(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage], content: str, expected: str
    ) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "".join(_text_items(result)) == expected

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

    # --------------------------------------------------------
    # Mixed streaming scenarios
    # --------------------------------------------------------

    def test_text_json_text_mix(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = 'start {"action": "mix", "input": "1"} end'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        action = AgentScratchpadUnit.Action(action_name="mix", action_input="1")
        # Surrounding text is streamed character by character.
        assert result == [*"start ", action, *" end"]

    def test_multiple_code_blocks_in_stream(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = '```json\n{"action":"a1","input":"x"}\n```middle```json\n{"action":"a2","input":"y"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if item != ""] == [
            AgentScratchpadUnit.Action(action_name="a1", action_input="x"),
            *"middle",
            AgentScratchpadUnit.Action(action_name="a2", action_input="y"),
        ]

    def test_backtick_noise(self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]) -> None:
        content = "text with ` random ` backticks"
        result = list(CotAgentOutputParser.handle_react_stream_output([make_chunk(content)], usage_dict))
        assert "".join(_text_items(result)) == content


class TestCotAgentOutputParserJsonStringContext:
    """Braces inside JSON string values must not move the payload boundary.

    A ReAct action payload is one JSON object. String values routinely hold code,
    templates and regular expressions, so a brace inside a string is content, not
    structure. It must neither close the payload early nor leak into the text
    stream, and braces outside a payload must not be buffered as payload text.
    """

    @pytest.mark.parametrize(
        ("content", "action_name", "action_input", "text"),
        [
            pytest.param(
                '{"action": "search", "input": "close } brace"}', "search", "close } brace", "", id="closing-brace"
            ),
            pytest.param(
                '{"action": "search", "input": "say \\"hi }\\" now"}',
                "search",
                'say "hi }" now',
                "",
                id="escaped-quote-around-brace",
            ),
            pytest.param(
                '{"action": "code", "input": "values = {1, 2"}\nFinal Answer: done',
                "code",
                "values = {1, 2",
                "\nFinal Answer: done",
                id="unbalanced-opening-brace-keeps-following-text",
            ),
            pytest.param(
                '{"action": "http", "input": {"url": "https://x/{id}", "body": {"tpl": "a}b"}}}',
                "http",
                {"url": "https://x/{id}", "body": {"tpl": "a}b"}},
                "",
                id="nested-input",
            ),
            pytest.param(
                'the set } is empty\n{"action": "search", "input": "q"}',
                "search",
                "q",
                "the set } is empty\n",
                id="stray-closing-brace-in-prose",
            ),
        ],
    )
    def test_braces_do_not_move_the_payload_boundary(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        content: str,
        action_name: str,
        action_input: str | dict[str, object],
        text: str,
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output([make_chunk(content)], usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name=action_name, action_input=action_input)
        ]
        assert "".join(item for item in result if isinstance(item, str)) == text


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

    def test_non_json_fence_then_raw_json_action(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = 'Thought: example\n```python\nprint(1)\n```\nAction: {"action": "run", "action_input": "1"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="1")]
        assert "```python\nprint(1)\n```" in self._text(result)
        assert "example" in self._text(result)

    def test_non_json_fence_then_raw_json_action_char_by_char(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = 'Thought: example\n```python\nprint(1)\n```\nAction: {"action": "run", "action_input": "1"}'
        chunks = [make_chunk(char) for char in content]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="1")]
        assert "```python\nprint(1)\n```" in self._text(result)

    def test_non_json_fence_and_prose_then_fenced_json_action(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '```python\nx = 1\n```\nExplanation here.\n```json\n{"action": "run", "action_input": "x"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="x")]
        assert "x = 1" in self._text(result)
        assert "Explanation here." in self._text(result)

    def test_stray_opening_brace_then_fenced_json_action(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = 'If x > 0 {\n```json\n{"action": "search", "action_input": "x"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert "If x > 0 {" in self._text(result)

    def test_stray_opening_brace_then_fenced_json_action_char_by_char(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = 'If x > 0 {\n```json\n{"action": "search", "action_input": "x"}\n```'
        chunks = [make_chunk(char) for char in content]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert "If x > 0 {" in self._text(result)

    def test_multiline_string_value_keeps_letter_only_lines(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "first\nsecond\n"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(action_name="write", action_input="first\nsecond\n")
        ]

    def test_embedded_backticks_in_json_string_do_not_close_fence(
        self, make_chunk: _MakeChunk, usage_dict: dict[str, LLMUsage]
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "code ``` here"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="write", action_input="code ``` here")]
