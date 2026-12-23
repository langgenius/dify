"""Generated nodes share editor scaffolding and require their own output, tool, and branch choices."""

import pytest
from pydantic import ValidationError

from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from graphon.entities.base_node_data import BaseNodeData
from graphon.nodes.answer.entities import AnswerNodeData
from graphon.nodes.code.entities import CodeNodeData
from graphon.nodes.end.entities import EndNodeData
from graphon.nodes.http_request.entities import HttpRequestNodeData
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.question_classifier.entities import QuestionClassifierNodeData
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.template_transform.entities import TemplateTransformNodeData
from graphon.nodes.tool.entities import ToolNodeData
from graphon.nodes.variable_aggregator.entities import VariableAggregatorNodeData
from services.workflow.node_defaults import generated_node_defaults


# ---- what the engine says about each default -------------------------------
#
# Pinned in both directions: the fields the engine still reports missing from a
# node built from the default ALONE must be exactly the purpose fields the
# registry deliberately refuses to fabricate -- no more (a structural field
# would be a regression of the F4 fix) and no fewer (a purpose field creeping
# back in would be a silent-success regression).


@pytest.mark.parametrize(
    ("node_type", "data_class", "expected_missing"),
    [
        ("start", StartNodeData, set()),
        ("llm", LLMNodeData, set()),
        ("code", CodeNodeData, set()),
        ("http-request", HttpRequestNodeData, set()),
        ("end", EndNodeData, {"outputs"}),
        ("answer", AnswerNodeData, {"answer"}),
        ("knowledge-retrieval", KnowledgeRetrievalNodeData, {"dataset_ids"}),
        ("template-transform", TemplateTransformNodeData, {"template"}),
        ("variable-aggregator", VariableAggregatorNodeData, {"variables"}),
        ("question-classifier", QuestionClassifierNodeData, {"query_variable_selector", "classes"}),
        ("tool", ToolNodeData, {"provider_id", "provider_type", "provider_name", "tool_name", "tool_label"}),
    ],
)
def test_the_engine_reports_exactly_the_purpose_fields_as_missing(
    node_type: str, data_class: type[BaseNodeData], expected_missing: set[str]
) -> None:
    payload = {"type": node_type, "title": "T", **generated_node_defaults(node_type)}

    if not expected_missing:
        data_class.model_validate(payload)  # must not raise
        return

    with pytest.raises(ValidationError) as excinfo:
        data_class.model_validate(payload)
    missing = {str(error["loc"][0]) for error in excinfo.value.errors() if error["type"] == "missing"}
    assert missing == expected_missing


def test_default_config_returns_a_fresh_copy_each_call() -> None:
    first = generated_node_defaults("start")
    first["variables"].append({"variable": "mutated"})

    second = generated_node_defaults("start")

    assert second == {"variables": []}
