"""What an author may write in a variable assigner step: one model for each kind of assignment.

The run's own model takes any mix and refuses it only when the step runs. Loading an app uses that model, so a wrong
step on a branch nobody reaches still does not stop a published app.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Annotated, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StrictFloat,
    StrictInt,
    Tag,
    ValidationInfo,
    field_validator,
)
from pydantic_core import PydanticCustomError

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, NodeType
from graphon.nodes.variable_assigner.v2.enums import InputType, Operation
from graphon.nodes.variable_assigner.v2.helpers import is_input_value_valid
from graphon.variables.consts import SELECTORS_LENGTH
from graphon.variables.types import SegmentType

_NO_VALUE: Final = "no_value"
_FROM_VARIABLE: Final = "from_variable"
_CONSTANT: Final = "constant"
_ARITHMETIC: Final = "arithmetic"

_Selector = Annotated[list[str], Field(min_length=SELECTORS_LENGTH)]


class _NoValueOperation(StrEnum):
    CLEAR = Operation.CLEAR
    REMOVE_FIRST = Operation.REMOVE_FIRST
    REMOVE_LAST = Operation.REMOVE_LAST


class _VariableOperation(StrEnum):
    OVER_WRITE = Operation.OVER_WRITE
    APPEND = Operation.APPEND
    EXTEND = Operation.EXTEND


class _ConstantOperation(StrEnum):
    OVER_WRITE = Operation.OVER_WRITE
    SET = Operation.SET


class _ArithmeticOperation(StrEnum):
    ADD = Operation.ADD
    SUBTRACT = Operation.SUBTRACT
    MULTIPLY = Operation.MULTIPLY
    DIVIDE = Operation.DIVIDE


class _Assignment(BaseModel):
    variable_selector: _Selector = Field(
        description="The variable to change: [conversation, <name>], or [<loop id>, <name>] inside a loop"
    )


class NoValueAssignment(_Assignment):
    """Empties the variable, or drops the first or last item of a list. It takes no `value`."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"variable_selector": ["conversation", "draft"], "operation": "clear", "input_type": "variable"}
            ]
        }
    )

    operation: _NoValueOperation
    input_type: Literal["variable"]


class VariableAssignment(_Assignment):
    """Takes the new value from another variable. A list takes new items only this way."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "variable_selector": ["conversation", "city"],
                    "operation": "over-write",
                    "input_type": "variable",
                    "value": ["extract", "city"],
                }
            ]
        }
    )

    operation: _VariableOperation
    input_type: Literal["variable"]
    value: _Selector = Field(description="The variable to read: [<step id>, <output>]")


class ConstantAssignment(_Assignment):
    """Writes a fixed value. Not for a list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "variable_selector": ["conversation", "stage"],
                    "operation": "set",
                    "input_type": "constant",
                    "value": "waiting",
                }
            ]
        }
    )

    operation: _ConstantOperation
    input_type: Literal["constant"]
    value: str | bool | int | float | dict[str, object] = Field(description="The value itself, of the variable's type")


class ArithmeticAssignment(_Assignment):
    """Changes a number variable by a fixed number."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "variable_selector": ["conversation", "tries"],
                    "operation": "+=",
                    "input_type": "constant",
                    "value": 1,
                }
            ]
        }
    )

    operation: _ArithmeticOperation
    input_type: Literal["constant"]
    value: StrictInt | StrictFloat = Field(description="The number; not 0 with /=")

    @field_validator("value")
    @classmethod
    def _run_takes_it(cls, value: float, info: ValidationInfo) -> float:
        operation = info.data.get("operation")
        if operation and not is_input_value_valid(
            variable_type=SegmentType.NUMBER, operation=Operation(operation), value=value
        ):
            raise PydanticCustomError("number_refused", "The value cannot be 0 with /=")
        return value


def _kind(item: object) -> str | None:
    """Postcondition: the kind an item means to be, so its errors are about that kind; None when it is no mapping."""
    if not isinstance(item, Mapping):
        return None
    if item.get("operation") in tuple(_NoValueOperation):
        return _NO_VALUE
    if item.get("operation") in tuple(_ArithmeticOperation):
        return _ARITHMETIC
    return _CONSTANT if item.get("input_type") == InputType.CONSTANT else _FROM_VARIABLE


_AnyAssignment = Annotated[
    Annotated[NoValueAssignment, Tag(_NO_VALUE)]
    | Annotated[VariableAssignment, Tag(_FROM_VARIABLE)]
    | Annotated[ConstantAssignment, Tag(_CONSTANT)]
    | Annotated[ArithmeticAssignment, Tag(_ARITHMETIC)],
    Discriminator(
        _kind, custom_error_type="assignment", custom_error_message="An item must be a mapping with an operation"
    ),
]


class AssignerNodeSpec(BaseNodeData):
    type: NodeType = BuiltinNodeTypes.VARIABLE_ASSIGNER
    version: str = "2"
    items: Sequence[_AnyAssignment] = Field(default_factory=list)
