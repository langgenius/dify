import pytest

from core.prompt.utils.prompt_template_parser import PromptTemplateParser


@pytest.mark.parametrize("node_id", ["input_check", "input-check"])
def test_workflow_reference_is_resolved_alongside_prompt_variables(node_id: str) -> None:
    reference = f"#{node_id}.text#"
    parser = PromptTemplateParser("{{name}}: {{" + reference + "}} {{#query#}}", with_variable_tmpl=True)

    assert parser.variable_keys == ["name", reference, "#query#"]
    assert parser.format({"name": "Result", reference: "resolved", "#query#": "query"}) == "Result: resolved query"


def test_plain_prompt_does_not_interpret_workflow_references() -> None:
    parser = PromptTemplateParser("{{name}}: {{#input-check.text#}}")

    assert parser.variable_keys == ["name"]
    assert parser.format({"name": "Result"}) == "Result: {{#input-check.text#}}"


def test_resolved_values_cannot_introduce_workflow_templates() -> None:
    parser = PromptTemplateParser("{{value}}", with_variable_tmpl=True)

    assert parser.format({"value": "{{#input-check.text#}}"}) == "{#input-check.text#}"
