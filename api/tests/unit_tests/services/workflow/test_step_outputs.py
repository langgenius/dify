import pytest

from services.workflow.step_outputs import OutputStatus, output_status

_AGENT = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}
_SCHEMA = {"schema": {"properties": {"title": {"type": "string"}}}}


@pytest.mark.parametrize(
    ("data", "name"),
    [
        ({"type": "start", "variables": [{"variable": "question", "type": "paragraph"}]}, "question"),
        ({"type": "start", "variables": []}, "sys.query"),
        ({"type": "llm", "structured_output_enabled": True, "structured_output": _SCHEMA}, "structured_output.title"),
        ({"type": "llm", "structured_output_switch_on": True, "structured_output": _SCHEMA}, "structured_output.title"),
        ({"type": "llm", "structured_output_enabled": True, "structured_output": {}}, "structured_output.title"),
        ({"type": "llm"}, "usage.total_tokens"),
        ({"type": "loop", "loop_variables": [{"label": "output"}]}, "output"),
        ({"type": "loop"}, "loop_round"),
        ({"type": "parameter-extractor", "parameters": [{"name": "city"}]}, "__is_success"),
        ({"type": "question-classifier"}, "usage"),
        (
            {
                "type": "variable-aggregator",
                "advanced_settings": {"group_enabled": True, "groups": [{"group_name": "G1"}]},
            },
            "G1.output",
        ),
        ({"type": "human-input", "inputs": []}, "__action_id"),
        ({"type": "if-else"}, "selected_case_id"),
        ({"type": "code", "outputs": {}, "error_strategy": "fail-branch"}, "error_message"),
        ({"type": "code", "outputs": {}, "error_strategy": "default-value", "default_value": [{"key": "x"}]}, "x"),
        ({"type": "trigger-webhook", "headers": [{"name": "X-Order-Id"}]}, "X_Order_Id"),
        ({"type": "trigger-webhook", "body": [{"name": "amount"}]}, "amount"),
        ({"type": "tool", "tool_name": "search"}, "json.0.title"),
        ({"type": "code", "outputs": {"found": {"type": "object"}}}, "found.title"),
        ({"type": "variable-aggregator", "advanced_settings": {"group_enabled": "false"}}, "output"),
        ({**_AGENT, "agent_job": {"declared_outputs": [{"name": "summary", "type": "string"}]}}, "summary"),
        (_AGENT, "anything"),
        ({"type": "agent"}, "anything"),
        ({"type": "trigger-plugin"}, "issue"),
        ({"type": "a-type-from-the-future"}, "anything"),
        ({}, "anything"),
    ],
)
def test_a_real_output_is_given_and_an_unjudged_step_is_left_alone(data: dict[str, object], name: str) -> None:
    assert output_status(data, name) in {OutputStatus.GIVEN, None}


@pytest.mark.parametrize(
    ("data", "name"),
    [
        ({"type": "start", "variables": [{"variable": "question", "type": "paragraph"}]}, "query"),
        ({"type": "start", "variables": None}, "query"),
        ({"type": "llm"}, "structured_output.title"),
        ({"type": "loop"}, "output"),
        ({"type": "variable-aggregator", "advanced_settings": {"group_enabled": True, "groups": []}}, "output"),
        ({"type": "code", "error_strategy": "fail-branch", "default_value": [{"key": "x"}]}, "x"),
        ({"type": "start", "variables": [{"variable": "docs", "type": "file-list"}]}, "docs.url"),
        ({"type": "code", "outputs": {"total": {"type": "number"}}}, "sum"),
        ({"type": "code", "outputs": {}}, "error_message"),
        ({"type": "code", "outputs": {"answer": {"type": "string"}}}, "answer.title"),
        ({"type": "parameter-extractor", "parameters": [{"name": "city", "type": "string"}]}, "city.name"),
        ({"type": "llm", "structured_output_enabled": True}, "structured_output.title"),
        ({"type": "start", "variables": [{"variable": "x", "type": []}]}, "x.y"),
        (
            {
                "type": "variable-aggregator",
                "advanced_settings": {"group_enabled": True, "groups": [{"group_name": "G1"}]},
            },
            "G2.output",
        ),
        ({"type": "trigger-webhook", "headers": "broken", "params": [None], "body": []}, "amount"),
        ({**_AGENT, "agent_job": {"declared_outputs": [{"name": "summary", "type": "string"}]}}, "sumary"),
    ],
)
def test_an_output_the_steps_own_settings_rule_out_is_missing(data: dict[str, object], name: str) -> None:
    assert output_status(data, name) is OutputStatus.MISSING


@pytest.mark.parametrize(
    ("data", "name"),
    [
        ({"type": "llm"}, "output"),
        ({"type": "http-request"}, "response"),
        ({"type": "tool", "tool_name": "search"}, "results"),
        ({"type": "question-classifier"}, "category"),
        ({"type": "tool", "output_schema": {"properties": {"rows": {}}}}, "columns"),
        ({"type": "parameter-extractor", "parameters": [{"name": "city"}]}, "__from_a_later_engine"),
    ],
)
def test_a_name_only_our_list_or_an_old_schema_lacks_is_unknown(data: dict[str, object], name: str) -> None:
    assert output_status(data, name) is OutputStatus.UNKNOWN
