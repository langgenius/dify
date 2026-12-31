"""Parse model responses for the shared suggested-questions service."""

import json
import logging
import re
from collections.abc import Sequence

from core.llm_generator.prompts import DEFAULT_SUGGESTED_QUESTIONS_AFTER_ANSWER_INSTRUCTION_PROMPT

logger = logging.getLogger(__name__)

_CLOSED_REASONING_BLOCK_RE = re.compile(
    r"<(think|thought)>.*?</\1>",
    re.DOTALL | re.IGNORECASE,
)
_UNCLOSED_REASONING_BLOCK_RE = re.compile(
    r"<(think|thought)>.*",
    re.DOTALL | re.IGNORECASE,
)


def _strip_reasoning_blocks(text: str) -> str:
    """Remove closed and unclosed ``<think>`` / ``<thought>`` blocks."""
    stripped = _CLOSED_REASONING_BLOCK_RE.sub("", text)
    stripped = _UNCLOSED_REASONING_BLOCK_RE.sub("", stripped)
    return stripped.strip()


class SuggestedQuestionsAfterAnswerOutputParser:
    def __init__(self, instruction_prompt: str | None = None) -> None:
        self._instruction_prompt = self._build_instruction_prompt(instruction_prompt)

    @staticmethod
    def _build_instruction_prompt(instruction_prompt: str | None) -> str:
        if not instruction_prompt or not instruction_prompt.strip():
            return DEFAULT_SUGGESTED_QUESTIONS_AFTER_ANSWER_INSTRUCTION_PROMPT

        return f'{instruction_prompt}\nYou must output a JSON array like ["question1", "question2", "question3"].'

    def get_format_instructions(self) -> str:
        return self._instruction_prompt

    def parse(self, text: str) -> Sequence[str]:
        stripped_text = _strip_reasoning_blocks(text)
        array_start = stripped_text.find("[")
        questions: list[str] = []
        if array_start != -1:
            try:
                # Let the decoder honor quoted brackets, escapes, and nested values.
                json_obj, _ = json.JSONDecoder().raw_decode(stripped_text[array_start:])
            except json.JSONDecodeError as exc:
                logger.warning("Failed to decode suggested questions payload: %s", exc)
            else:
                if isinstance(json_obj, list):
                    questions = [question for question in json_obj if isinstance(question, str)]
        elif stripped_text:
            logger.warning("Failed to find suggested questions payload array in text: %r", stripped_text[:200])
        return questions
