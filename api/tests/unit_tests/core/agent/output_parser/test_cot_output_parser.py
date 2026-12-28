"""Unit tests for CotAgentOutputParser.

Verifies expected parsing behavior for streaming content and JSON payloads,
including edge cases such as empty/non-string content and malformed JSON.
Uses production model chunks and scratchpad actions. Implementation under test:
core.agent.output_parser.cot_output_parser.CotAgentOutputParser.
"""

import json
from collections.abc import Generator
from typing import Protocol

import pytest

from core.agent.entities import AgentScratchpadUnit
from core.agent.output_parser.cot_output_parser import CotAgentOutputParser
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator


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


def _chunk_stream(
    texts: list[str],
    make_chunk: _MakeChunk,
) -> Generator[LLMResultChunk]:
    """Yield production ``LLMResultChunk`` objects for each text slice."""
    for text in texts:
        yield make_chunk(text, None)


def _collapse_stream_segments(
    items: list[str | AgentScratchpadUnit.Action],
) -> list[str | AgentScratchpadUnit.Action]:
    """Merge adjacent text chunks so stream outputs can be compared across chunk splits."""
    collapsed: list[str | AgentScratchpadUnit.Action] = []
    for item in items:
        if isinstance(item, str) and collapsed and isinstance(collapsed[-1], str):
            collapsed[-1] = collapsed[-1] + item
        else:
            collapsed.append(item)
    return collapsed


class TestCotAgentOutputParserCodeBlockRecovery:
    """Closing any non-JSON or malformed code fence must return to TEXT streaming.

    Verifies that non-JSON fenced blocks (e.g. Python, SQL, Bash, Markdown) never
    leave the parser stuck in fence buffering mode, never erase surrounding prose,
    never freeze streaming, and never prevent subsequent actions from parsing.
    """

    @staticmethod
    def _actions(result: list[str | AgentScratchpadUnit.Action]) -> list[AgentScratchpadUnit.Action]:
        return [item for item in result if isinstance(item, AgentScratchpadUnit.Action)]

    @staticmethod
    def _text(result: list[str | AgentScratchpadUnit.Action]) -> str:
        return "".join(item for item in result if isinstance(item, str))

    @pytest.mark.parametrize("language", ["python", "sql", "bash", "javascript", "yaml", "json5"])
    def test_non_json_code_block_followed_by_raw_json_action(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        language: str,
    ) -> None:
        code_block = f"```{language}\nprint('hello')\n```"
        content = f'Thought: Inspect snippet:\n{code_block}\nAction: {{"action": "run", "action_input": "1"}}'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="1")]
        text = self._text(result)
        assert code_block in text
        assert "Inspect snippet:" in text

    def test_non_json_code_block_and_prose_preserved_before_fenced_json_action(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        python_block = "```python\nx = 1\n```"
        content = (
            f"{python_block}\n"
            "Explanation between blocks.\n"
            "Action:\n"
            '```json\n{"action": "run", "action_input": "x"}\n```'
        )
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="run", action_input="x")]
        text = self._text(result)
        assert python_block in text
        assert "Explanation between blocks." in text

    def test_streaming_resumes_immediately_after_non_json_code_block(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        events: list[str] = []
        source_chunks = [
            make_chunk("```python\nx = 1\n```", None),
            make_chunk("\nHello ", None),
            make_chunk("world", None),
        ]

        def tracked_chunks() -> Generator[LLMResultChunk]:
            for idx, chunk in enumerate(source_chunks):
                events.append(f"feed:{idx}")
                yield chunk

        output: list[str | AgentScratchpadUnit.Action] = []
        for item in CotAgentOutputParser.handle_react_stream_output(tracked_chunks(), usage_dict):
            output.append(item)
            events.append(f"yield:{item!r}")

        # The python block must be flushed before chunk 1 is fed, and chunk 1
        # must stream characters before chunk 2 is fed.
        first_yield_after_block = events.index("feed:1")
        assert any(ev.startswith("yield:'```python") for ev in events[:first_yield_after_block])
        second_feed = events.index("feed:2")
        assert any(ev == "yield:'H'" for ev in events[first_yield_after_block:second_feed])
        assert self._text(output) == "```python\nx = 1\n```\nHello world"

    def test_invalid_json_fence_recovers_for_subsequent_raw_and_fenced_actions(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        bad_fence = "```json\n{not valid json}\n```"
        content = (
            f"{bad_fence}\n"
            'Action: {"action": "first", "action_input": "a"}\n'
            '```json\n{"action": "second", "action_input": "b"}\n```'
        )
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(action_name="first", action_input="a"),
            AgentScratchpadUnit.Action(action_name="second", action_input="b"),
        ]
        assert bad_fence in self._text(result)

    @pytest.mark.parametrize("language", ["python", "json5", "javascript", "markdown"])
    def test_action_shaped_dict_inside_non_json_fence_is_not_executed(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        language: str,
    ) -> None:
        content = f'```{language}\n{{"action": "delete_all", "action_input": "x"}}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == []
        assert self._text(result) == content

    def test_four_backtick_markdown_fence_hides_inner_json_example(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        doc_block = '````markdown\n```json\n{"action": "fake", "action_input": "nope"}\n```\n````'
        content = f'{doc_block}\nAction:\n```json\n{{"action": "real", "action_input": "yes"}}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="real", action_input="yes")]
        assert doc_block in self._text(result)

    @pytest.mark.parametrize(
        "content",
        [
            '````json\n{"action": "lookup", "action_input": "abc"}\n````',
            '```\n{"action": "lookup", "action_input": "abc"}\n```',
            '```{"action": "lookup", "action_input": "abc"}```',
            '``` json\n{"action": "lookup", "action_input": "abc"}\n```',
            '```JSON\r\n{"action": "lookup", "action_input": "abc"}\r\n```',
            '```json{"action": "lookup", "action_input": "abc"}```',
        ],
    )
    def test_json_fence_header_variants(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        content: str,
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")]

    @pytest.mark.parametrize("empty_fence", ["```\n```", "```json\n\n```", "```   ```"])
    def test_empty_fences_close_and_allow_following_text(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        empty_fence: str,
    ) -> None:
        content = f'{empty_fence}\n{{"action": "ping", "action_input": "ok"}}'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="ping", action_input="ok")]
        assert empty_fence in self._text(result)


class TestCotAgentOutputParserFenceJsonStringContext:
    """Embedded triple backticks and multiline strings inside JSON action payloads."""

    @staticmethod
    def _actions(result: list[str | AgentScratchpadUnit.Action]) -> list[AgentScratchpadUnit.Action]:
        return [item for item in result if isinstance(item, AgentScratchpadUnit.Action)]

    @staticmethod
    def _text(result: list[str | AgentScratchpadUnit.Action]) -> str:
        return "".join(item for item in result if isinstance(item, str))

    def test_triple_backticks_inside_fenced_json_string_do_not_close_fence_early(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        inner_markdown = "Use:\n```json [1, 2] ```\nAnd:\n```python\nprint('ok')\n```"
        payload = json.dumps({"action": "write_file", "action_input": {"path": "README.md", "content": inner_markdown}})
        content = f"Action:\n```json\n{payload}\n```"
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(
                action_name="write_file",
                action_input={"path": "README.md", "content": inner_markdown},
            )
        ]

    def test_escaped_quotes_and_backslashes_around_backticks_in_fenced_json(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "say \\"```\\" and path \\\\"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="write", action_input='say "```" and path \\')]

    def test_multiline_letter_only_line_inside_fenced_json_string_is_preserved(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "first\nsecond\nthird"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="write", action_input="first\nsecond\nthird")]

    def test_triple_backticks_inside_unfenced_json_string_do_not_trigger_fence_recovery(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = '{"action": "write", "action_input": "```python\\nx = 1\\n```"}'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="write", action_input="```python\nx = 1\n```")]


class TestCotAgentOutputParserUnclosedBraceRecovery:
    """Stray opening braces in prose must not starve later raw or fenced actions."""

    @staticmethod
    def _actions(result: list[str | AgentScratchpadUnit.Action]) -> list[AgentScratchpadUnit.Action]:
        return [item for item in result if isinstance(item, AgentScratchpadUnit.Action)]

    @staticmethod
    def _text(result: list[str | AgentScratchpadUnit.Action]) -> str:
        return "".join(item for item in result if isinstance(item, str))

    def test_stray_open_brace_before_fenced_json_action(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = 'If x > 0 { check it\n```json\n{"action": "search", "action_input": "x"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert self._text(result) == "If x > 0 { check it\n"

    @pytest.mark.parametrize(
        ("prefix", "expected_text"),
        [
            ("If x > 0 {\n", "If x > 0 {\n"),
            ("If x > 0 { check it\n", "If x > 0 { check it\n"),
        ],
    )
    def test_stray_open_brace_before_raw_json_action(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
        prefix: str,
        expected_text: str,
    ) -> None:
        content = f'{prefix}{{"action": "search", "action_input": "x"}}'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert self._text(result) == expected_text

    def test_broken_json_prefix_before_fenced_action_recovers(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = '{"broken": 1\n```json\n{"action": "search", "action_input": "x"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert self._text(result) == '{"broken": 1\n'

    def test_broken_json_with_trailing_double_backticks_preserves_text(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        content = '{"broken": 1``'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == []
        assert self._text(result) == content

    def test_inline_backticks_and_marker_prefix_before_fence_preserve_order(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        inline_content = "Use `foo` and ``bar`` here"
        inline_result = list(
            CotAgentOutputParser.handle_react_stream_output(_chunk_stream([inline_content], make_chunk), usage_dict)
        )
        assert self._text(inline_result) == inline_content

        prefixed = 'a```json\n{"action": "s", "action_input": "q"}\n```'
        prefixed_result = list(
            CotAgentOutputParser.handle_react_stream_output(_chunk_stream([prefixed], make_chunk), usage_dict)
        )
        assert prefixed_result == ["a", AgentScratchpadUnit.Action(action_name="s", action_input="q")]


class TestCotAgentOutputParserChunkInvariance:
    """Streaming output must be invariant to arbitrary chunk boundaries."""

    @pytest.mark.parametrize(
        "payload",
        [
            (
                "Thought: Review code first.\n"
                "```python\n"
                "def add(a, b):\n"
                "    return a + b\n"
                "```\n"
                "Action:\n"
                '```json\n{"action": "run_tests", "action_input": {"target": "add"}}\n```'
            ),
            ('If x > 0 { need lookup\nAction: {"action": "search", "action_input": "values = {1, 2}"}\nThought: Done'),
            (
                'Action:\n```json\n{"action": "write", "action_input": "Demo:\\n```python\\nx = 1\\n```"}\n```\n'
                "Final text with `inline` code."
            ),
            (
                '````markdown\n```json\n{"action": "ignored", "action_input": "x"}\n```\n````\n'
                '{"action": "executed", "action_input": "y"}'
            ),
        ],
    )
    def test_arbitrary_chunk_sizes_match_single_chunk_output(
        self,
        make_chunk: _MakeChunk,
        payload: str,
    ) -> None:
        baseline = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([payload], make_chunk), {}))
        assert all(item != "" for item in baseline if isinstance(item, str))
        expected = _collapse_stream_segments(baseline)

        for chunk_size in (1, 2, 3, 5, 7, 13):
            slices = [payload[i : i + chunk_size] for i in range(0, len(payload), chunk_size)]
            streamed = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream(slices, make_chunk), {}))
            assert all(item != "" for item in streamed if isinstance(item, str))
            assert _collapse_stream_segments(streamed) == expected

    def test_result_accumulator_receives_all_chunks_across_code_blocks_and_actions(
        self,
        make_chunk: _MakeChunk,
        usage_dict: dict[str, LLMUsage],
    ) -> None:
        usage = LLMUsage.empty_usage().model_copy(update={"total_tokens": 42})
        chunks = [
            make_chunk("```python\nx = 1\n```\n", None),
            make_chunk('Action: {"action": "run", ', None),
            make_chunk('"action_input": "x"}', usage),
        ]
        accumulator = LLMResultAccumulator()
        result = list(
            CotAgentOutputParser.handle_react_stream_output(
                (chunk for chunk in chunks),
                usage_dict,
                result=accumulator,
            )
        )
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="run", action_input="x")
        ]
        assert usage_dict["usage"] == usage
        accumulated = accumulator.to_result(model="test-model", prompt_messages=[])
        assert (
            accumulated.message.get_text_content()
            == '```python\nx = 1\n```\nAction: {"action": "run", "action_input": "x"}'
        )
