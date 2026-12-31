"""Suggested-question payload parsing without model/provider I/O."""

import json

import pytest

from core.llm_generator.prompts import DEFAULT_SUGGESTED_QUESTIONS_AFTER_ANSWER_INSTRUCTION_PROMPT
from services.message_suggested_questions_parser import SuggestedQuestionsAfterAnswerOutputParser


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('["How do I use arr[0]?", "Next?"]', ["How do I use arr[0]?", "Next?"]),
        ('["What does ] mean?", "And [?"]', ["What does ] mean?", "And [?"]),
        ('Questions:\n```json\n["Can I use [a-z]?", "Next?"]\n```', ["Can I use [a-z]?", "Next?"]),
        (json.dumps(['How do I quote "]"?', "Next?"]), ['How do I quote "]"?', "Next?"]),
        ('["Next?", ["nested"], {"name": "value"}, 1, null, true]', ["Next?"]),
        ('["Next?"] trailing prose', ["Next?"]),
        ('["unfinished]', []),
        ("not a question array", []),
        ("[]", []),
    ],
)
def test_parse_suggested_question_payload(text: str, expected: list[str]) -> None:
    assert SuggestedQuestionsAfterAnswerOutputParser().parse(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('["Question 1?", "还有吗？"]', ["Question 1?", "还有吗？"]),
        ('Here are questions:\n["Next?"]', ["Next?"]),
        ('["Next?", 1, null, true]', ["Next?"]),
        ("[]", []),
        ("", []),
        ("not a question array", []),
        ('["unfinished]', []),
    ],
)
def test_response_parser_handles_question_arrays(text: str, expected: list[str]) -> None:
    assert SuggestedQuestionsAfterAnswerOutputParser().parse(text) == expected


@pytest.mark.parametrize("instruction", [None, "", " "])
def test_empty_instruction_uses_default_prompt(instruction: str | None) -> None:
    parser = SuggestedQuestionsAfterAnswerOutputParser(instruction_prompt=instruction)
    assert parser.get_format_instructions() == DEFAULT_SUGGESTED_QUESTIONS_AFTER_ANSWER_INSTRUCTION_PROMPT


def test_custom_instruction_preserves_json_output_requirement() -> None:
    instructions = SuggestedQuestionsAfterAnswerOutputParser("Ask a follow-up").get_format_instructions()
    assert instructions.startswith("Ask a follow-up\n")
    assert 'JSON array like ["question1", "question2", "question3"]' in instructions


_SUGGESTED_QUESTIONS = ["What is Dify?", "How to build an app?", "Why use RAG?"]


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("<think>", "</think>"),
        ("<thought>", "</thought>"),
        ("<THINK>", "</THINK>"),
        ("<Thought>", "</thought>"),
    ],
)
def test_parse_strips_closed_reasoning_blocks_with_inner_brackets(opening: str, closing: str) -> None:
    text = (
        f"{opening}\n"
        "Relevant tokens are [MASK] and probabilities [0.2, 0.8]. "
        'Ignore ["bad question from reasoning"].\n'
        f"{closing}\n"
        '["What is Dify?", "How to build an app?", "Why use RAG?"]'
    )

    assert SuggestedQuestionsAfterAnswerOutputParser().parse(text) == _SUGGESTED_QUESTIONS


@pytest.mark.parametrize("opening", ["<think>", "<thought>", "<THINK>", "<THOUGHT>"])
def test_parse_strips_unclosed_reasoning_blocks(opening: str) -> None:
    text = f'{opening}Analyzing the answer: score vector [0.1, 0.9] and ["bad question from reasoning"]'

    assert SuggestedQuestionsAfterAnswerOutputParser().parse(text) == []


def test_parse_preserves_bracket_in_question() -> None:
    parser = SuggestedQuestionsAfterAnswerOutputParser()
    plain = '["How do I use arr[0]?", "What does ] mean?"]'
    with_reasoning = '<thought>consider arr[0] and ["bad question"]</thought>\n' + plain
    expected = ["How do I use arr[0]?", "What does ] mean?"]

    assert parser.parse(plain) == expected
    assert parser.parse(with_reasoning) == expected
