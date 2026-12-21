import pytest

from services.workflow.step_outputs import lacks_output

_AGENT = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}
_SCHEMA = {"schema": {"properties": {"title": {"type": "string"}}}}


@pytest.mark.parametrize(
    ("data", "name"),
    [
        ({"type": "start", "variables": [{"variable": "question", "type": "paragraph"}]}, "question"),
        ({"type": "start", "variables": []}, "sys.query"),
        ({"type": "llm", "structured_output_enabled": True, "structured_output": _SCHEMA}, "structured_output.title"),
        ({"type": "parameter-extractor", "parameters": [{"name": "city"}]}, "__is_success"),
        ({"type": "question-classifier"}, "usage"),
        ({"type": "variable-aggregator", "advanced_settings": {"groups": [{"group_name": "G1"}]}}, "G1.output"),
        ({"type": "human-input", "inputs": []}, "__action_id"),
        ({"type": "if-else"}, "selected_case_id"),
        ({"type": "code", "outputs": {}, "error_strategy": "fail-branch"}, "error_message"),
        ({"type": "code", "outputs": {}, "error_strategy": "default-value", "default_value": [{"key": "x"}]}, "x"),
        ({"type": "trigger-webhook", "headers": [{"name": "X-Order-Id"}]}, "X_Order_Id"),
        ({"type": "trigger-webhook", "body": [{"name": "amount"}]}, "amount"),
        ({"type": "tool", "tool_name": "search"}, "anything"),
        ({**_AGENT, "agent_job": {"declared_outputs": [{"name": "summary", "type": "string"}]}}, "summary"),
        (_AGENT, "anything"),
        ({"type": "agent"}, "anything"),
        ({"type": "trigger-plugin"}, "issue"),
        ({"type": "a-type-from-the-future"}, "anything"),
        ({}, "anything"),
    ],
)
def test_a_real_or_unknown_output_is_not_called_missing(data: dict[str, object], name: str) -> None:
    assert not lacks_output(data, name)


@pytest.mark.parametrize(
    ("data", "name"),
    [
        ({"type": "start", "variables": [{"variable": "question", "type": "paragraph"}]}, "query"),
        ({"type": "start", "variables": None}, "query"),
        ({"type": "llm"}, "output"),
        ({"type": "llm"}, "structured_output.title"),
        ({"type": "code", "outputs": {"total": {"type": "number"}}}, "sum"),
        ({"type": "code", "outputs": {}}, "error_message"),
        ({"type": "variable-aggregator", "advanced_settings": {"groups": [{"group_name": "G1"}]}}, "G2.output"),
        ({"type": "trigger-webhook", "headers": "broken", "params": [None], "body": []}, "amount"),
        ({"type": "tool", "output_schema": {"properties": {"rows": {}}}}, "columns"),
        ({**_AGENT, "agent_job": {"declared_outputs": [{"name": "summary", "type": "string"}]}}, "sumary"),
    ],
)
def test_an_output_the_step_never_gives_is_missing(data: dict[str, object], name: str) -> None:
    assert lacks_output(data, name)
