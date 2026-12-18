import json
import re
from collections.abc import Generator, Iterable
from typing import Any

from core.agent.entities import AgentScratchpadUnit
from graphon.model_runtime.entities.llm_entities import LLMResultChunk
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator

# Keys that name the action even when the model adds other fields to the JSON blob,
# highest priority first, so the selected tool does not depend on JSON key order.
_ACTION_NAME_KEYS = ("action", "action_name", "tool", "tool_name", "name")


def _fence_json_ends_inside_string(code_block: str) -> bool:
    """Whether the buffered fence content ends inside a JSON string value.

    Preconditions: ``code_block`` is the accumulated fence buffer, starting with
    the opening fence.
    Postconditions: returns True only when the first JSON payload (starting at
    the first ``{`` or ``[``) ends inside an unterminated string, i.e. a closing
    ``` candidate sits inside a string value and must not close the fence.
    Returns False when there is no JSON payload or every string is closed.
    """
    start = -1
    for index, char in enumerate(code_block):
        if char in "{[":
            start = index
            break
    if start < 0:
        return False
    in_string = False
    escape = False
    for char in code_block[start:]:
        if escape:
            escape = False
        elif in_string:
            if char == "\\":
                escape = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
    return in_string


class CotAgentOutputParser:
    @classmethod
    def handle_react_stream_output(
        cls,
        llm_response: Iterable[LLMResultChunk],
        usage_dict: dict[str, Any],
        *,
        result: LLMResultAccumulator | None = None,
    ) -> Generator[str | AgentScratchpadUnit.Action]:
        """Parse a stream of LLM chunks into text deltas and ReAct actions.

        Preconditions: ``llm_response`` yields ``LLMResultChunk`` items and ``usage_dict``
        is a mutable mapping that receives the latest non-empty chunk usage under ``"usage"``.
        Postconditions: yields text strings and parsed ``AgentScratchpadUnit.Action`` objects
        in stream order without raising on malformed JSON, and feeds every chunk to ``result``
        when an accumulator is supplied.
        """

        def parse_action(action) -> str | AgentScratchpadUnit.Action:
            """Convert model-generated JSON into an action, or fall back to text.

            Preconditions: ``action`` is a JSON string or a decoded JSON list or object.
            Postconditions: returns an action only when a string name and a dict or string
            input are found; every other payload is returned as readable text and never raises.
            The prompt allows one action per step, so only the first list item is considered.
            The name comes from the highest-priority key in ``_ACTION_NAME_KEYS``, or from the
            last non-input key when no known key is present.
            """
            action_name = None
            action_input = None
            if isinstance(action, str):
                try:
                    action = json.loads(action, strict=False)
                except json.JSONDecodeError:
                    return action or ""

            payload = action
            # cohere always returns a list
            if isinstance(action, list) and action:
                action = action[0]

            if not isinstance(action, dict):
                return json.dumps(payload, ensure_ascii=False)

            name_candidates = {}
            for key, value in action.items():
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
            else:
                return json.dumps(payload, ensure_ascii=False)

        def extra_json_from_code_block(code_block) -> list[list | dict]:
            blocks = re.findall(r"```[json]*\s*([\[{].*[]}])\s*```", code_block, re.DOTALL | re.IGNORECASE)
            if not blocks:
                return []
            try:
                json_blocks = []
                for block in blocks:
                    # No line stripping here: a captured block starts at "{" or
                    # "[", so a pure-letter line inside it can only sit inside a
                    # multiline string value, and stripping it would corrupt the
                    # payload (issue #47832). strict=False already allows literal
                    # newlines inside strings.
                    json_blocks.append(json.loads(block.strip(), strict=False))
                return json_blocks
            except Exception:
                return []

        code_block_cache = ""
        code_block_delimiter_count = 0
        in_code_block = False
        json_cache = ""
        json_depth = 0
        in_json_string = False
        json_escape = False
        in_json = False
        got_json = False

        action_cache = ""
        action_str = "action:"
        action_idx = 0

        thought_cache = ""
        thought_str = "thought:"
        thought_idx = 0

        last_character = ""

        for response in llm_response:
            if result is not None:
                result.consume(response)
            if response.delta.usage:
                usage_dict["usage"] = response.delta.usage
            response_content = response.delta.message.get_text_content()

            # stream
            index = 0
            while index < len(response_content):
                steps = 1
                delta = response_content[index : index + steps]
                yield_delta = False

                if delta == "`" and (not in_json or not in_json_string):
                    if in_json:
                        # A backtick is not valid JSON outside a string, so the
                        # in-progress payload started from a stray "{" in prose.
                        # Flush it as text so the fence can open.
                        if json_cache:
                            yield json_cache
                        in_json = False
                        json_cache = ""
                        json_depth = 0
                        in_json_string = False
                        json_escape = False
                    last_character = delta
                    code_block_cache += delta
                    code_block_delimiter_count += 1
                else:
                    if not in_code_block:
                        if code_block_delimiter_count > 0:
                            last_character = delta
                            yield code_block_cache
                        code_block_cache = ""
                    else:
                        last_character = delta
                        code_block_cache += delta
                    code_block_delimiter_count = 0

                if not in_code_block and not in_json:
                    if delta.lower() == action_str[action_idx] and action_idx == 0:
                        if last_character not in {"\n", " ", ""}:
                            yield_delta = True
                        else:
                            last_character = delta
                            action_cache += delta
                            action_idx += 1
                            if action_idx == len(action_str):
                                action_cache = ""
                                action_idx = 0
                            index += steps
                            continue
                    elif delta.lower() == action_str[action_idx] and action_idx > 0:
                        last_character = delta
                        action_cache += delta
                        action_idx += 1
                        if action_idx == len(action_str):
                            action_cache = ""
                            action_idx = 0
                        index += steps
                        continue
                    else:
                        if action_cache:
                            last_character = delta
                            yield action_cache
                            action_cache = ""
                            action_idx = 0

                    if delta.lower() == thought_str[thought_idx] and thought_idx == 0:
                        if last_character not in {"\n", " ", ""}:
                            yield_delta = True
                        else:
                            last_character = delta
                            thought_cache += delta
                            thought_idx += 1
                            if thought_idx == len(thought_str):
                                thought_cache = ""
                                thought_idx = 0
                            index += steps
                            continue
                    elif delta.lower() == thought_str[thought_idx] and thought_idx > 0:
                        last_character = delta
                        thought_cache += delta
                        thought_idx += 1
                        if thought_idx == len(thought_str):
                            thought_cache = ""
                            thought_idx = 0
                        index += steps
                        continue
                    else:
                        if thought_cache:
                            last_character = delta
                            yield thought_cache
                            thought_cache = ""
                            thought_idx = 0

                    if yield_delta:
                        index += steps
                        last_character = delta
                        yield delta
                        continue

                if code_block_delimiter_count == 3:
                    if in_code_block:
                        last_character = delta
                        action_json_list = extra_json_from_code_block(code_block_cache)
                        if action_json_list:
                            for action_json in action_json_list:
                                yield parse_action(action_json)
                            code_block_cache = ""
                            in_code_block = False
                        elif not _fence_json_ends_inside_string(code_block_cache):
                            # Not a JSON fence: emit the buffered block verbatim
                            # and leave the fence so streaming resumes at once.
                            # (When the scan ends inside a string, the backticks
                            # sit inside a JSON string value: keep buffering.)
                            yield code_block_cache
                            code_block_cache = ""
                            in_code_block = False
                        code_block_delimiter_count = 0
                    else:
                        in_code_block = True
                        code_block_delimiter_count = 0

                if not in_code_block:
                    # handle single json
                    if got_json:
                        got_json = False
                        last_character = delta
                        yield parse_action(json_cache)
                        json_cache = ""
                    if not in_json:
                        if delta == "{":
                            last_character = delta
                            in_json = True
                            json_depth = 1
                            in_json_string = False
                            json_escape = False
                            json_cache = delta
                    else:
                        last_character = delta
                        json_cache += delta
                        # Braces inside a string value are content, not structure:
                        # only an unquoted "{" or "}" may move the payload boundary.
                        if json_escape:
                            json_escape = False
                        elif in_json_string:
                            if delta == "\\":
                                json_escape = True
                            elif delta == '"':
                                in_json_string = False
                        elif delta == '"':
                            in_json_string = True
                        elif delta == "{":
                            json_depth += 1
                        elif delta == "}":
                            json_depth -= 1
                            if json_depth == 0:
                                in_json = False
                                got_json = True
                                index += steps
                                continue

                if not in_code_block and not in_json:
                    last_character = delta
                    yield delta.replace("`", "")

                index += steps

        if code_block_cache:
            yield code_block_cache

        if json_cache:
            yield parse_action(json_cache)

        # Flush a trailing incomplete "action:"/"thought:" prefix so ordinary
        # text at the end of the stream is not silently dropped (issue #43350).
        if action_cache:
            yield action_cache

        if thought_cache:
            yield thought_cache
