"""An assigner step passes the check when, and only when, its run would take it."""

from itertools import product
from typing import Final

import pytest
from pydantic import ValidationError

from core.workflow.node_factory import resolve_workflow_node_class
from graphon.entities.graph_config import NodeConfigDictAdapter
from graphon.nodes.variable_assigner.v2 import helpers
from graphon.nodes.variable_assigner.v2.entities import VariableOperationItem
from graphon.nodes.variable_assigner.v2.enums import InputType, Operation
from graphon.variables.types import SegmentType
from models import AppMode
from services.workflow.assigner_spec import (
    ArithmeticAssignment,
    AssignerNodeSpec,
    ConstantAssignment,
    NoValueAssignment,
    VariableAssignment,
)
from services.workflow.graph_check import GraphIssue, IssueSeverity, check_graph

_TARGET: Final = ["conversation", "x"]
_ARITHMETIC: Final = {Operation.ADD, Operation.SUBTRACT, Operation.MULTIPLY, Operation.DIVIDE}


def _item(operation: str, input_type: str, value: object) -> dict[str, object]:
    return {"variable_selector": _TARGET, "operation": operation, "input_type": input_type, "value": value}


def _step(*items: object) -> dict[str, object]:
    return {"id": "keep", "data": {"type": "assigner", "version": "2", "title": "Keep", "items": list(items)}}


def _errors(*items: object) -> list[GraphIssue]:
    start = {"id": "start", "data": {"type": "start", "title": "Start"}}
    issues = check_graph({"nodes": [start, _step(*items)], "edges": []}, mode=AppMode.ADVANCED_CHAT)
    return [issue for issue in issues if issue.code.severity is IssueSeverity.ERROR]


def _good_value(operation: Operation, input_type: InputType) -> object:
    if input_type is InputType.VARIABLE:
        return ["start", "y"]
    return 2 if operation in _ARITHMETIC else "text"


def _run_takes(operation: Operation, input_type: InputType) -> bool:
    """Whether the run takes this pair for a variable of at least one type."""
    if input_type is InputType.VARIABLE:
        return helpers.is_variable_input_supported(operation=operation)
    return any(helpers.is_constant_input_supported(variable_type=target, operation=operation) for target in SegmentType)


@pytest.mark.parametrize(("operation", "input_type"), list(product(Operation, InputType)))
def test_the_check_takes_what_the_run_takes(operation: Operation, input_type: InputType) -> None:
    refused = bool(_errors(_item(operation, input_type, _good_value(operation, input_type))))
    assert refused is not _run_takes(operation, input_type)


@pytest.mark.parametrize("operation", sorted(_ARITHMETIC))
@pytest.mark.parametrize("value", ["text", "2", 0, 2, 0.5, None])
def test_arithmetic_takes_the_numbers_the_run_takes(operation: Operation, value: object) -> None:
    taken = helpers.is_input_value_valid(variable_type=SegmentType.NUMBER, operation=operation, value=value)
    assert (_errors(_item(operation, InputType.CONSTANT, value)) == []) is taken


@pytest.mark.parametrize("operation", [Operation.CLEAR, Operation.REMOVE_FIRST, Operation.REMOVE_LAST])
@pytest.mark.parametrize("value", ["", [], None])
def test_an_operation_without_a_value_is_fine_as_the_canvas_saves_it(operation: Operation, value: object) -> None:
    assert _errors(_item(operation, InputType.VARIABLE, value)) == []


def test_a_source_that_is_not_read_is_no_reference() -> None:
    config = NodeConfigDictAdapter.validate_python(
        _step(
            _item(Operation.CLEAR, InputType.VARIABLE, ["gone", "y"]),
            _item(Operation.APPEND, InputType.VARIABLE, ["start", "y"]),
        )
    )
    node_class = resolve_workflow_node_class(node_type="assigner", node_version="2")
    mapping = node_class.extract_variable_selector_to_variable_mapping(graph_config={}, config=config)
    assert list(mapping.values()) == [_TARGET, ["start", "y"]]


@pytest.mark.parametrize(
    ("item", "field", "words"),
    [
        (_item("clear", "constant", ""), "input_type", "'variable'"),
        (_item("set", "variable", ["start", "y"]), "operation", "'over-write', 'append' or 'extend'"),
        (_item("append", "variable", []), "value", "at least 2 items"),
        (_item("made-up", "constant", 1), "operation", "'set'"),
        ({**_item("", "constant", 1), "operation": ["set"]}, "operation", "'set'"),
    ],
)
def test_an_error_names_the_field_and_what_it_takes(item: dict[str, object], field: str, words: str) -> None:
    [issue] = _errors(item)
    assert issue.loc[:5] == ("nodes", "keep", "data", "items", 0)
    assert issue.loc[-1] == field
    assert words in issue.message


def test_an_item_that_is_no_mapping_is_reported() -> None:
    [issue] = _errors("clear")
    assert "must be a mapping" in issue.message


@pytest.mark.parametrize("kind", [NoValueAssignment, VariableAssignment, ConstantAssignment, ArithmeticAssignment])
def test_the_examples_agents_read_pass_the_check(
    kind: type[NoValueAssignment] | type[VariableAssignment] | type[ConstantAssignment] | type[ArithmeticAssignment],
) -> None:
    examples = kind.model_json_schema()["examples"]
    assert examples
    for example in examples:
        AssignerNodeSpec.model_validate({"title": "Keep", "items": [example]})
        VariableOperationItem.model_validate(example)


def test_a_published_app_with_a_wrong_item_still_loads() -> None:
    node_class = resolve_workflow_node_class(node_type="assigner", node_version="2")
    data = {"type": "assigner", "version": "2", "title": "Keep", "items": [_item("clear", "constant", "")]}
    assert node_class.validate_node_data(data)
    with pytest.raises(ValidationError):
        AssignerNodeSpec.model_validate(data)
