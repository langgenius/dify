"""Unit tests for CotAgentOutputParser.

Verifies expected parsing behavior for streaming content and JSON payloads,
including edge cases such as empty/non-string content and malformed JSON.
Uses production model chunks and scratchpad actions. Implementation under test:
core.agent.output_parser.cot_output_parser.CotAgentOutputParser.
"""

import json
from collections.abc import Callable, Generator

import pytest

from core.agent.entities import AgentScratchpadUnit
from core.agent.output_parser.cot_output_parser import CotAgentOutputParser
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator


@pytest.fixture
def usage_dict():
    return {}


@pytest.fixture
def make_chunk():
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

    def test_stream_plain_text(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk("hello world")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "".join(result) == "hello world"

    def test_stream_empty_string(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk("")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == []

    def test_stream_none_content(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk(None)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == []

    @pytest.mark.parametrize("content", [123, 12.5, [], {}, object()])
    def test_non_string_content(self, make_chunk, usage_dict, content) -> None:
        # Deliberately corrupt only the message content to exercise the parser's
        # defensive handling of malformed provider output.
        chunk = make_chunk()
        chunk.delta.message = chunk.delta.message.model_copy(update={"content": content})
        result = list(CotAgentOutputParser.handle_react_stream_output([chunk], usage_dict))
        assert result == []

    def test_usage_update(self, make_chunk, usage_dict) -> None:
        usage_data = LLMUsage.empty_usage().model_copy(update={"total_tokens": 99})
        chunks = [make_chunk("abc", usage=usage_data)]
        list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert usage_dict["usage"] == usage_data

    # --------------------------------------------------------
    # JSON parsing (direct + streaming)
    # --------------------------------------------------------

    def test_single_json_action_valid(self, make_chunk, usage_dict) -> None:
        content = '{"action": "search", "input": "query"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input="query")]

    def test_json_list_unwrap(self, make_chunk, usage_dict) -> None:
        content = '[{"action": "lookup", "input": "abc"}]'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")
        ]

    def test_json_missing_fields_returns_string(self, make_chunk, usage_dict) -> None:
        content = '{"foo": "bar"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # Expect the serialized JSON to be yielded as a single element.
        assert result == [json.dumps({"foo": "bar"})]

    def test_invalid_json_string_input(self, make_chunk, usage_dict) -> None:
        content = "{invalid json}"
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert any("invalid json" in str(r) for r in result)

    def test_json_split_across_chunks(self, make_chunk, usage_dict) -> None:
        chunks = [
            make_chunk('{"action": '),
            make_chunk('"multi", '),
            make_chunk('"input": "step"}'),
        ]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="multi", action_input="step")]

    def test_unclosed_json_at_end(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk('{"foo": "bar"')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert all(isinstance(item, str) for item in result)
        assert any('{"foo": "bar"' in item for item in result)

    # --------------------------------------------------------
    # Code block JSON extraction
    # --------------------------------------------------------

    def test_code_block_json_valid(self, make_chunk, usage_dict) -> None:
        content = """```json
{"action": "lookup", "input": "abc"}
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")
        ]

    def test_code_block_multiple_json(self, make_chunk, usage_dict) -> None:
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

    def test_code_block_invalid_json(self, make_chunk, usage_dict) -> None:
        content = """```json
{invalid}
```"""
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result

    def test_unclosed_code_block(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk('```json {"a":1}')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert all(isinstance(item, str) for item in result)
        assert any('```json {"a":1}' in item for item in result)

    # --------------------------------------------------------
    # Payloads that do not follow the single-action prompt format
    # --------------------------------------------------------

    def test_code_block_action_list_uses_first_action(self, make_chunk, usage_dict) -> None:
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
    def test_code_block_list_without_leading_action_returns_string(self, make_chunk, usage_dict, payload) -> None:
        chunks = [make_chunk(f"```json\n{json.dumps(payload)}\n```")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert all(isinstance(item, str) for item in result)
        assert json.loads("".join(result)) == payload

    @pytest.mark.parametrize(
        "content",
        [
            '{"action": "search", "action_input": {"q": "x"}, "reason": "need data"}',
            '{"reason": "need data", "action": "search", "action_input": {"q": "x"}}',
            '{"tool_name": "search", "tool_input": {"q": "x"}, "thought": "need data"}',
        ],
    )
    def test_extra_keys_do_not_replace_action_name(self, make_chunk, usage_dict, content) -> None:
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
    def test_name_key_priority_ignores_key_order(self, make_chunk, usage_dict, content) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    def test_unknown_name_key_is_still_accepted(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk('{"function": "search", "function_input": {"q": "x"}}')]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="search", action_input={"q": "x"})]

    def test_non_string_action_name_returns_string(self, make_chunk, usage_dict) -> None:
        payload = {"action": ["search"], "action_input": {"q": "x"}}
        chunks = [make_chunk(json.dumps(payload))]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [json.dumps(payload)]

    @pytest.mark.parametrize("action_input", [42, 1.5, True, ["x"]])
    def test_unsupported_action_input_type_returns_string(self, make_chunk, usage_dict, action_input) -> None:
        payload = {"action": "search", "action_input": action_input}
        chunks = [make_chunk(json.dumps(payload))]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert result == [json.dumps(payload)]

    def test_non_action_json_keeps_non_ascii_text(self, make_chunk, usage_dict) -> None:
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
    def test_prefix_handling(self, make_chunk, usage_dict, content) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(str(item) for item in result)
        expected_word = "something" if "action:" in content.lower() else "reasoning"
        assert expected_word in joined
        assert "action:" not in joined.lower()
        assert "thought:" not in joined.lower()

    def test_prefix_mid_word_yield_delta_branch(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk("xaction: test")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "x" in "".join(map(str, result))

    # --------------------------------------------------------
    # Trailing incomplete marker prefixes (issue #43350)
    # --------------------------------------------------------

    @pytest.mark.parametrize("marker", ["action:", "thought:", "ACTION:", "THOUGHT:"])
    @pytest.mark.parametrize("prefix_len", range(1, 7))
    def test_trailing_incomplete_prefix_is_flushed(self, make_chunk, usage_dict, marker, prefix_len) -> None:
        text = f"hello {marker[:prefix_len]}"
        chunks = [make_chunk(text)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "".join(result) == text

    @pytest.mark.parametrize("marker", ["action:", "thought:"])
    def test_trailing_incomplete_prefix_is_flushed_char_by_char(self, make_chunk, usage_dict, marker) -> None:
        for prefix_len in range(1, len(marker)):
            text = f"hello {marker[:prefix_len]}"
            chunks = [make_chunk(char) for char in text]
            result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
            assert "".join(result) == text

    def test_trailing_incomplete_prefix_after_complete_marker(self, make_chunk, usage_dict) -> None:
        text = "thought: ok\nhello acti"
        chunks = [make_chunk(text)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(result)
        assert "ok" in joined
        assert "hello acti" in joined

    @pytest.mark.parametrize("marker", ["action:", "thought:", "ACTION:", "THOUGHT:"])
    def test_complete_trailing_marker_still_consumed(self, make_chunk, usage_dict, marker) -> None:
        chunks = [make_chunk(f"hello {marker}")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        joined = "".join(result).lower()
        assert "hello" in joined
        assert "action:" not in joined
        assert "thought:" not in joined

    # --------------------------------------------------------
    # Mixed streaming scenarios
    # --------------------------------------------------------

    def test_text_json_text_mix(self, make_chunk, usage_dict) -> None:
        content = 'start {"action": "mix", "input": "1"} end'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        # JSON action should be parsed
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="mix", action_input="1")
        ]
        # Ensure surrounding text is streamed (character-level)
        joined = "".join(str(r) for r in result if isinstance(r, str))
        assert "start" in joined
        assert "end" in joined

    def test_multiple_code_blocks_in_stream(self, make_chunk, usage_dict) -> None:
        content = '```json\n{"action":"a1","input":"x"}\n```middle```json\n{"action":"a2","input":"y"}\n```'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert [item for item in result if isinstance(item, AgentScratchpadUnit.Action)] == [
            AgentScratchpadUnit.Action(action_name="a1", action_input="x"),
            AgentScratchpadUnit.Action(action_name="a2", action_input="y"),
        ]

    def test_backtick_noise(self, make_chunk, usage_dict) -> None:
        chunks = [make_chunk("text with ` random ` backticks")]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert "text with" in "".join(result)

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
    def test_edge_inputs(self, make_chunk, usage_dict, content) -> None:
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert all(isinstance(item, str) for item in result)
        joined = "".join(result)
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

    def test_closing_brace_inside_action_input_string(self, make_chunk, usage_dict) -> None:
        content = '{"action": "search", "input": "close } brace"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="close } brace")]

    def test_escaped_quote_around_brace_in_action_input(self, make_chunk, usage_dict) -> None:
        content = '{"action": "search", "input": "say \\"hi }\\" now"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [
            AgentScratchpadUnit.Action(action_name="search", action_input='say "hi }" now')
        ]

    def test_unbalanced_opening_brace_in_action_input_keeps_following_text(self, make_chunk, usage_dict) -> None:
        content = '{"action": "code", "input": "values = {1, 2"}\nFinal Answer: done'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="code", action_input="values = {1, 2")]
        assert "Final Answer: done" in self._text(result)

    def test_nested_input_keeps_braces_in_strings(self, make_chunk, usage_dict) -> None:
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

    def test_stray_closing_brace_in_prose_does_not_swallow_the_action(self, make_chunk, usage_dict) -> None:
        content = 'the set } is empty\n{"action": "search", "input": "q"}'
        chunks = [make_chunk(content)]
        result = list(CotAgentOutputParser.handle_react_stream_output(chunks, usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="q")]
        assert self._text(result).strip() == "the set } is empty"


def _chunk_stream(
    texts: list[str],
    make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
        language: str,
    ) -> None:
        content = f'```{language}\n{{"action": "delete_all", "action_input": "x"}}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == []
        assert self._text(result) == content

    def test_four_backtick_markdown_fence_hides_inner_json_example(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
        content: str,
    ) -> None:
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="lookup", action_input="abc")]

    @pytest.mark.parametrize("empty_fence", ["```\n```", "```json\n\n```", "```   ```"])
    def test_empty_fences_close_and_allow_following_text(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "say \\"```\\" and path \\\\"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="write", action_input='say "```" and path \\')]

    def test_multiline_letter_only_line_inside_fenced_json_string_is_preserved(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
    ) -> None:
        content = '```json\n{"action": "write", "action_input": "first\nsecond\nthird"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert result == [AgentScratchpadUnit.Action(action_name="write", action_input="first\nsecond\nthird")]

    def test_triple_backticks_inside_unfenced_json_string_do_not_trigger_fence_recovery(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
        prefix: str,
        expected_text: str,
    ) -> None:
        content = f'{prefix}{{"action": "search", "action_input": "x"}}'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert self._text(result) == expected_text

    def test_broken_json_prefix_before_fenced_action_recovers(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
    ) -> None:
        content = '{"broken": 1\n```json\n{"action": "search", "action_input": "x"}\n```'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == [AgentScratchpadUnit.Action(action_name="search", action_input="x")]
        assert self._text(result) == '{"broken": 1\n'

    def test_broken_json_with_trailing_double_backticks_preserves_text(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
    ) -> None:
        content = '{"broken": 1``'
        result = list(CotAgentOutputParser.handle_react_stream_output(_chunk_stream([content], make_chunk), usage_dict))
        assert self._actions(result) == []
        assert self._text(result) == content

    def test_inline_backticks_and_marker_prefix_before_fence_preserve_order(
        self,
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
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
        make_chunk: Callable[[str | None, LLMUsage | None], LLMResultChunk],
        usage_dict: dict[str, object],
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
