"""Streaming output parser for Chain-of-Thought (ReAct) agent responses.

Parses incremental LLM text deltas into plain text chunks and structured
``AgentScratchpadUnit.Action`` objects using an explicit finite-state machine
(``TEXT``, ``CODE_FENCE``, and ``JSON_OBJECT``).

Invariants:
- Closing any fenced code block (JSON or non-JSON) always returns the parser
  to ``TEXT`` so streaming continues and subsequent actions remain parseable.
- Braces and triple-backtick fences inside JSON string literals are content,
  never structural delimiters.
- Trailing incomplete buffers (unclosed fences, unclosed JSON, or partial
  ``action:``/``thought:`` prefixes) are flushed verbatim as text at end of
  stream so no model output is silently dropped.
"""

import json
from collections.abc import Generator, Iterable
from enum import StrEnum
from typing import Any

from core.agent.entities import AgentScratchpadUnit
from graphon.model_runtime.entities.llm_entities import LLMResultChunk
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator

# Keys that name the action even when the model adds other fields to the JSON blob,
# highest priority first, so the selected tool does not depend on JSON key order.
_ACTION_NAME_KEYS = ("action", "action_name", "tool", "tool_name", "name")
_ACTION_MARKER = "action:"
_THOUGHT_MARKER = "thought:"
_MARKER_BOUNDARY_CHARS = frozenset({"\n", " ", ""})
_WHITESPACE_CHARS = frozenset({" ", "\t", "\r", "\n"})
_FENCE_INFO_TERMINATORS = frozenset({" ", "\t", "\r", "\n", "{", "[", "`"})
_JSON_FENCE_INFO_STRINGS = frozenset({"", "json"})
_MIN_FENCE_LEN = 3


class _ParserState(StrEnum):
    """Explicit lexical states for streaming ReAct output."""

    TEXT = "text"
    CODE_FENCE = "code_fence"
    JSON_OBJECT = "json_object"


def _parse_action(action: str | list[Any] | dict[str, Any]) -> str | AgentScratchpadUnit.Action:
    """Convert a JSON string or decoded JSON list/object into an action or fallback text.

    Preconditions: ``action`` is a JSON string or a decoded JSON list or object.
    Postconditions: returns ``AgentScratchpadUnit.Action`` only when a string action
    name and a ``dict`` or ``str`` action input are present; every other payload is
    returned as readable text and this function never raises. For list payloads, only
    the first item is inspected because the ReAct prompt permits one action per step.
    """
    action_name: Any = None
    action_input: Any = None
    parsed: Any = action
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed, strict=False)
        except json.JSONDecodeError:
            return parsed or ""

    payload = parsed
    # Cohere and some tool-use models wrap a single action object in a list.
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]

    if not isinstance(parsed, dict):
        return json.dumps(payload, ensure_ascii=False)

    name_candidates: dict[str, Any] = {}
    for key, value in parsed.items():
        normalized_key = key.lower()
        if "input" in normalized_key:
            action_input = value
        else:
            name_candidates[normalized_key] = value
            action_name = value

    known_name_keys = [key for key in _ACTION_NAME_KEYS if key in name_candidates]
    if known_name_keys:
        action_name = name_candidates[known_name_keys[0]]

    if isinstance(action_name, str) and isinstance(action_input, dict | str):
        return AgentScratchpadUnit.Action(
            action_name=action_name,
            action_input=action_input,
        )
    return json.dumps(payload, ensure_ascii=False)


def _extract_fenced_json_payload(raw_block: str, delimiter_len: int) -> dict[str, Any] | list[Any] | None:
    """Decode a JSON object or array from a closed Markdown code fence if applicable.

    Preconditions: ``delimiter_len >= _MIN_FENCE_LEN`` and ``raw_block`` begins and
    ends with ``"`" * delimiter_len``.
    Postconditions: returns a decoded ``dict`` or ``list`` only when the fence info
    string is empty or ``json`` (case-insensitive) and the body decodes as a JSON
    object or array; returns ``None`` for non-JSON language fences or invalid JSON
    without mutating inputs or raising.
    """
    inner = raw_block[delimiter_len:-delimiter_len]
    body = _strip_json_fence_header(inner)
    if body is None or not body or body[0] not in {"{", "["}:
        return None
    try:
        decoded = json.loads(body, strict=False)
    except json.JSONDecodeError:
        return None
    if isinstance(decoded, dict | list):
        return decoded
    return None


def _strip_json_fence_header(inner: str) -> str | None:
    """Strip an optional empty or ``json`` fence info header from fence interior text.

    Preconditions: ``inner`` is the raw text between opening and closing backtick runs.
    Postconditions: returns the stripped body when the info token (after optional
    leading spaces or tabs) is empty or ``json`` (case-insensitive) followed by
    whitespace, ``{``, or ``[``; returns ``None`` for all other language tags (such
    as ``python``, ``sql``, or ``json5``).
    """
    trimmed = inner.lstrip(" \t")
    if not trimmed:
        return None
    if trimmed[0] in _WHITESPACE_CHARS or trimmed[0] in {"{", "["}:
        return trimmed.strip()
    if trimmed[:4].lower() == "json" and (len(trimmed) == 4 or trimmed[4] in _FENCE_INFO_TERMINATORS):
        return trimmed[4:].strip()
    return None


class _ReactStreamParser:
    """Incremental finite-state parser for ReAct streaming text and action payloads.

    Invariant: at every character boundary the parser is in exactly one state
    (``TEXT``, ``CODE_FENCE``, or ``JSON_OBJECT``), and only the buffers owned by
    the active state hold uncommitted characters.
    """

    def __init__(self) -> None:
        self._state: _ParserState = _ParserState.TEXT
        self._last_character: str = ""

        # TEXT state lookahead buffers (mutually exclusive).
        self._pending_backticks: str = ""
        self._marker_buffer: str = ""

        # CODE_FENCE state buffers and lexical flags.
        self._fence_buffer: str = ""
        self._fence_delimiter_len: int = 0
        self._fence_in_opening_run: bool = False
        self._fence_closing_run: int = 0
        self._fence_info_buffer: str = ""
        self._fence_info_complete: bool = False
        self._fence_allows_json: bool = False
        self._fence_json_started: bool = False
        self._fence_json_candidate: bool = False
        self._fence_json_in_string: bool = False
        self._fence_json_escape: bool = False

        # JSON_OBJECT state buffers and lexical flags.
        self._json_buffer: str = ""
        self._json_depth: int = 0
        self._json_in_string: bool = False
        self._json_escape: bool = False
        self._json_start_checked: bool = False
        self._json_valid_start: bool = True
        self._json_backtick_run: int = 0

    def feed(self, text: str) -> Generator[str | AgentScratchpadUnit.Action]:
        """Process one text delta and yield ready text chunks or parsed actions.

        Preconditions: ``text`` is a ``str`` (possibly empty).
        Postconditions: every complete action or committed text character in ``text``
        has been yielded in stream order; incomplete lexical prefixes remain buffered
        until completed by a later ``feed`` call or drained by ``flush``.
        """
        for ch in text:
            if self._state == _ParserState.TEXT:
                yield from self._feed_text(ch)
            elif self._state == _ParserState.CODE_FENCE:
                yield from self._feed_code_fence(ch)
            else:
                yield from self._feed_json_object(ch)

    def flush(self) -> Generator[str | AgentScratchpadUnit.Action]:
        """Flush any uncommitted buffers at end of stream.

        Preconditions: no further ``feed`` calls will follow unless starting a new stream.
        Postconditions: all active buffers are emptied, the parser returns to ``TEXT``,
        and no buffered text or partial action payload is lost.
        """
        if self._state == _ParserState.TEXT:
            if self._pending_backticks:
                pending = self._pending_backticks
                self._pending_backticks = ""
                yield pending
            if self._marker_buffer:
                # Flush trailing incomplete "action:"/"thought:" prefix so ordinary
                # text at the end of the stream is not silently dropped (issue #43350).
                marker = self._marker_buffer
                self._marker_buffer = ""
                yield marker
        elif self._state == _ParserState.CODE_FENCE:
            raw_fence = self._fence_buffer
            self._reset_fence_state()
            self._state = _ParserState.TEXT
            if raw_fence:
                yield raw_fence
        else:
            raw_json = self._json_buffer
            self._reset_json_state()
            self._state = _ParserState.TEXT
            if raw_json:
                yield _parse_action(raw_json)

    def _enter_code_fence(self, opening_backticks: str) -> None:
        """Transition into ``CODE_FENCE`` with an opening backtick run.

        Preconditions: ``len(opening_backticks) >= _MIN_FENCE_LEN`` and all characters
        in ``opening_backticks`` are backticks.
        Postconditions: ``self._state == _ParserState.CODE_FENCE`` and fence metadata
        is initialized for incremental info-string and closing-delimiter tracking.
        """
        self._state = _ParserState.CODE_FENCE
        self._fence_buffer = opening_backticks
        self._fence_delimiter_len = len(opening_backticks)
        self._fence_in_opening_run = True
        self._fence_closing_run = 0
        self._fence_info_buffer = ""
        self._fence_info_complete = False
        self._fence_allows_json = False
        self._fence_json_started = False
        self._fence_json_candidate = False
        self._fence_json_in_string = False
        self._fence_json_escape = False
        self._last_character = "`"

    def _reset_fence_state(self) -> None:
        """Clear all ``CODE_FENCE`` buffers and flags.

        Preconditions: none.
        Postconditions: all fence buffers are empty and flags are reset to defaults.
        """
        self._fence_buffer = ""
        self._fence_delimiter_len = 0
        self._fence_in_opening_run = False
        self._fence_closing_run = 0
        self._fence_info_buffer = ""
        self._fence_info_complete = False
        self._fence_allows_json = False
        self._fence_json_started = False
        self._fence_json_candidate = False
        self._fence_json_in_string = False
        self._fence_json_escape = False

    def _enter_json_object(self) -> None:
        """Transition into ``JSON_OBJECT`` starting at an opening ``{``.

        Preconditions: the current character is ``"{"``.
        Postconditions: ``self._state == _ParserState.JSON_OBJECT``, depth is 1,
        and JSON string/recovery flags are initialized.
        """
        self._state = _ParserState.JSON_OBJECT
        self._json_buffer = "{"
        self._json_depth = 1
        self._json_in_string = False
        self._json_escape = False
        self._json_start_checked = False
        self._json_valid_start = True
        self._json_backtick_run = 0
        self._last_character = "{"

    def _reset_json_state(self) -> None:
        """Clear all ``JSON_OBJECT`` buffers and flags.

        Preconditions: none.
        Postconditions: all JSON object buffers are empty and flags are reset.
        """
        self._json_buffer = ""
        self._json_depth = 0
        self._json_in_string = False
        self._json_escape = False
        self._json_start_checked = False
        self._json_valid_start = True
        self._json_backtick_run = 0

    def _feed_text(self, ch: str) -> Generator[str | AgentScratchpadUnit.Action]:
        """Advance the parser by one character in ``TEXT`` state.

        Preconditions: ``self._state == _ParserState.TEXT`` and ``len(ch) == 1``.
        Postconditions: preserves word-boundary ``action:``/``thought:`` marker
        stripping, preserves inline single/double backticks, and transitions to
        ``CODE_FENCE`` on three backticks or ``JSON_OBJECT`` on ``{``.
        """
        if ch == "`":
            if self._marker_buffer:
                marker = self._marker_buffer
                self._marker_buffer = ""
                yield marker
            self._pending_backticks += ch
            self._last_character = ch
            if len(self._pending_backticks) == _MIN_FENCE_LEN:
                opening = self._pending_backticks
                self._pending_backticks = ""
                self._enter_code_fence(opening)
            return

        if self._pending_backticks:
            pending = self._pending_backticks
            self._pending_backticks = ""
            self._last_character = pending[-1]
            yield pending

        if self._marker_buffer:
            target = _ACTION_MARKER if self._marker_buffer[0].lower() == "a" else _THOUGHT_MARKER
            if ch.lower() == target[len(self._marker_buffer)]:
                self._marker_buffer += ch
                self._last_character = ch
                if len(self._marker_buffer) == len(target):
                    self._marker_buffer = ""
                return
            marker = self._marker_buffer
            self._marker_buffer = ""
            self._last_character = marker[-1]
            yield marker

        if ch == "{":
            self._enter_json_object()
            return

        if ch.lower() in {"a", "t"} and self._last_character in _MARKER_BOUNDARY_CHARS:
            self._marker_buffer = ch
            self._last_character = ch
            return

        self._last_character = ch
        yield ch

    def _feed_code_fence(self, ch: str) -> Generator[str | AgentScratchpadUnit.Action]:
        """Advance the parser by one character in ``CODE_FENCE`` state.

        Preconditions: ``self._state == _ParserState.CODE_FENCE`` and ``len(ch) == 1``.
        Postconditions: tracks opening fence length, JSON-compatible info headers, and
        JSON string context so embedded ````` ``` ````` inside JSON strings do not close
        the fence early; on closing delimiter always transitions back to ``TEXT``,
        yielding either a parsed action/JSON payload or the verbatim code block.
        """
        self._fence_buffer += ch
        self._last_character = ch

        if self._fence_in_opening_run:
            if ch == "`":
                self._fence_delimiter_len += 1
                return
            self._fence_in_opening_run = False

        if not self._fence_info_complete:
            if not self._fence_info_buffer and ch in {" ", "\t"}:
                pass
            elif ch in _FENCE_INFO_TERMINATORS:
                self._fence_info_complete = True
                self._fence_allows_json = self._fence_info_buffer.lower() in _JSON_FENCE_INFO_STRINGS
            else:
                self._fence_info_buffer += ch

        if self._fence_info_complete and self._fence_allows_json:
            if not self._fence_json_started:
                if ch not in _WHITESPACE_CHARS:
                    self._fence_json_started = True
                    self._fence_json_candidate = ch in {"{", "["}
            elif self._fence_json_candidate:
                self._update_fence_json_string_state(ch)

        in_json_string = self._fence_json_candidate and self._fence_json_in_string
        if ch == "`" and not in_json_string:
            self._fence_closing_run += 1
            if self._fence_closing_run == self._fence_delimiter_len:
                raw_block = self._fence_buffer
                delimiter_len = self._fence_delimiter_len
                self._reset_fence_state()
                self._state = _ParserState.TEXT
                decoded = _extract_fenced_json_payload(raw_block, delimiter_len)
                if decoded is not None:
                    yield _parse_action(decoded)
                else:
                    yield raw_block
        else:
            self._fence_closing_run = 0

    def _update_fence_json_string_state(self, ch: str) -> None:
        """Update JSON string/escape tracking for characters inside a JSON code fence.

        Preconditions: ``self._fence_json_candidate`` is ``True`` and ``len(ch) == 1``.
        Postconditions: ``self._fence_json_in_string`` reflects whether ``ch`` leaves
        the JSON scanner inside a double-quoted string literal.
        """
        if self._fence_json_escape:
            self._fence_json_escape = False
        elif self._fence_json_in_string:
            if ch == "\\":
                self._fence_json_escape = True
            elif ch == '"':
                self._fence_json_in_string = False
        elif ch == '"':
            self._fence_json_in_string = True

    def _feed_json_object(self, ch: str) -> Generator[str | AgentScratchpadUnit.Action]:
        """Advance the parser by one character in ``JSON_OBJECT`` state.

        Preconditions: ``self._state == _ParserState.JSON_OBJECT`` and ``len(ch) == 1``.
        Postconditions: ignores braces inside JSON string values; recovers cleanly when
        an unclosed prose ``{`` is followed by an unquoted code fence or a new ``{``
        after an invalid JSON object start; yields ``_parse_action`` and returns to
        ``TEXT`` immediately when brace depth returns to 0.
        """
        if not self._json_in_string and ch == "`":
            self._json_backtick_run += 1
            if self._json_backtick_run == _MIN_FENCE_LEN:
                # Triple backticks outside a JSON string cannot belong to valid JSON:
                # flush the broken prefix and start parsing the fenced block.
                prefix = self._json_buffer[: -(_MIN_FENCE_LEN - 1)]
                self._reset_json_state()
                self._enter_code_fence("`" * _MIN_FENCE_LEN)
                if prefix:
                    yield prefix
                return
            self._json_buffer += ch
            self._last_character = ch
            return

        self._json_backtick_run = 0

        if not self._json_in_string and ch == "{":
            if not self._json_start_checked or not self._json_valid_start:
                # The buffered "{" already cannot start a valid JSON object (it was
                # followed by another "{" or non-quote/non-brace prose): flush it and
                # start fresh at the new "{".
                broken_prefix = self._json_buffer
                self._enter_json_object()
                if broken_prefix:
                    yield broken_prefix
                return
            self._json_buffer += ch
            self._json_depth += 1
            self._last_character = ch
            return

        if not self._json_start_checked and ch not in _WHITESPACE_CHARS:
            self._json_start_checked = True
            self._json_valid_start = ch in {'"', "}"}

        self._json_buffer += ch
        self._last_character = ch

        # Braces inside a string value are content, not structure:
        # only an unquoted "{" or "}" may move the payload boundary.
        if self._json_escape:
            self._json_escape = False
        elif self._json_in_string:
            if ch == "\\":
                self._json_escape = True
            elif ch == '"':
                self._json_in_string = False
        elif ch == '"':
            self._json_in_string = True
        elif ch == "}":
            self._json_depth -= 1
            if self._json_depth == 0:
                completed = self._json_buffer
                self._reset_json_state()
                self._state = _ParserState.TEXT
                yield _parse_action(completed)


class CotAgentOutputParser:
    @classmethod
    def handle_react_stream_output(
        cls,
        llm_response: Iterable[LLMResultChunk],
        usage_dict: dict[str, Any],
        *,
        result: LLMResultAccumulator | None = None,
    ) -> Generator[str | AgentScratchpadUnit.Action]:
        """Parse a stream of LLM chunks into ReAct text deltas and tool actions.

        Preconditions: ``llm_response`` yields ``LLMResultChunk`` items and
        ``usage_dict`` is a mutable mapping for capturing the latest non-empty usage
        under ``"usage"``.
        Postconditions: every chunk is consumed by ``result`` (when supplied),
        ``usage_dict["usage"]`` holds the final observed usage (if any), all complete
        ReAct action payloads are yielded as ``AgentScratchpadUnit.Action`` without
        raising on malformed JSON, and all non-action text (including non-JSON code
        blocks and trailing buffers) is yielded without silent drops.
        """
        parser = _ReactStreamParser()
        for response in llm_response:
            if result is not None:
                result.consume(response)
            if response.delta.usage:
                usage_dict["usage"] = response.delta.usage
            response_content = response.delta.message.get_text_content()
            if response_content:
                yield from parser.feed(response_content)

        yield from parser.flush()
