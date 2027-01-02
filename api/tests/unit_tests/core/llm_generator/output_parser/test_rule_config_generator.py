import json

import pytest

from core.llm_generator.output_parser.errors import OutputParserError
from core.llm_generator.output_parser.rule_config_generator import RuleConfigGeneratorOutputParser
from core.llm_generator.prompts import (
    RULE_CONFIG_PARAMETER_GENERATE_TEMPLATE,
    RULE_CONFIG_PROMPT_GENERATE_TEMPLATE,
    RULE_CONFIG_STATEMENT_GENERATE_TEMPLATE,
)


class TestRuleConfigGeneratorOutputParser:
    def test_get_format_instructions(self) -> None:
        parser = RuleConfigGeneratorOutputParser()
        instructions = parser.get_format_instructions()
        assert instructions == (
            RULE_CONFIG_PROMPT_GENERATE_TEMPLATE,
            RULE_CONFIG_PARAMETER_GENERATE_TEMPLATE,
            RULE_CONFIG_STATEMENT_GENERATE_TEMPLATE,
        )

    def test_parse_success(self) -> None:
        parser = RuleConfigGeneratorOutputParser()
        text = """
```json
{
    "prompt": "This is a prompt",
    "variables": ["var1", "var2"],
    "opening_statement": "Hello!"
}
```
"""
        assert parser.parse(text) == {
            "prompt": "This is a prompt",
            "variables": ["var1", "var2"],
            "opening_statement": "Hello!",
        }

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            pytest.param("invalid json", "could not find json block in the output.", id="no-json"),
            pytest.param(
                '```json\n{"prompt": "This is a prompt", "variables": ["var1", "var2"]}\n```',
                "got invalid return object. expected key `opening_statement` to be present, "
                "but got {'prompt': 'This is a prompt', 'variables': ['var1', 'var2']}",
                id="missing-key",
            ),
        ],
    )
    def test_parse_reports_text_and_reason(self, text: str, reason: str) -> None:
        with pytest.raises(OutputParserError) as excinfo:
            RuleConfigGeneratorOutputParser().parse(text)
        expected = f"Parsing text\n{text}\n of rule config generator raised following error:\n{reason}"
        assert str(excinfo.value) == expected

    @pytest.mark.parametrize(
        ("key", "value", "reason"),
        [
            ("prompt", 123, "Expected 'prompt' to be a string."),
            ("variables", "not a list", "Expected 'variables' to be a list."),
            ("opening_statement", 123, "Expected 'opening_statement' to be a str."),
        ],
        ids=["prompt", "variables", "opening_statement"],
    )
    def test_parse_wrong_type(self, key: str, value: int | str, reason: str) -> None:
        payload = {"prompt": "This is a prompt", "variables": ["var1", "var2"], "opening_statement": "Hello!"}
        text = f"```json\n{json.dumps({**payload, key: value})}\n```"
        with pytest.raises(OutputParserError) as excinfo:
            RuleConfigGeneratorOutputParser().parse(text)
        assert str(excinfo.value).endswith(f"raised following error:\n{reason}")
