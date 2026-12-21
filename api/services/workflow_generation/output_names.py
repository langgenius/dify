"""Which outputs generation may let one step read from another.

``services.workflow.step_outputs`` says what each step gives. This adds only where generation differs: names it
accepts so graphs already made keep working, and real ones it never writes.
"""

from collections.abc import Callable, Mapping
from typing import Final

from constants.trigger import TRIGGER_WEBHOOK_NODE_TYPE
from graphon.enums import BuiltinNodeTypes
from services.dify_builder.native_agent_output_contract import declares_native_agent_output
from services.workflow.node_defaults import current_shape
from services.workflow.step_outputs import (
    STRUCTURED_OUTPUT,
    OutputStatus,
    StepData,
    outputs_of,
    tool_outputs_are_open,
)

_NEVER_READ: Final = frozenset({TRIGGER_WEBHOOK_NODE_TYPE})


def llm_has_no_schema(data: StepData) -> bool:
    """Whether an LLM step has no usable structured output: its switch is off, or its schema has no fields."""
    structured = data.get(STRUCTURED_OUTPUT)
    schema = structured.get("schema") if isinstance(structured, Mapping) else None
    switched_on = current_shape(data).get("structured_output_enabled")
    return not (switched_on and isinstance(schema, Mapping) and schema.get("properties"))


def _llm(data: StepData, name: str) -> bool:
    if name.partition(".")[0] == STRUCTURED_OUTPUT:
        return not llm_has_no_schema(data)
    # A schema field is never an output of its own, and generation reads the others whole.
    outputs = outputs_of(data)
    return outputs is not None and name in outputs.names


def _tool(data: StepData, name: str) -> bool:
    return tool_outputs_are_open(data) or _step_gives(data, name)


def _by_first_part(data: StepData, name: str) -> bool:
    outputs = outputs_of(data)
    return outputs is not None and name.partition(".")[0] in outputs.names


def _loop(data: StepData, name: str) -> bool:
    root = name.partition(".")[0]
    outputs = data.get("outputs")
    declared = isinstance(outputs, Mapping) and root in outputs
    return root == "output" or declared or _step_gives(data, name)


def _only_output(_data: StepData, name: str) -> bool:
    return name.partition(".")[0] == "output"


_DIFFERS: Final[Mapping[str, Callable[[StepData, str], bool]]] = {
    BuiltinNodeTypes.LLM: _llm,
    BuiltinNodeTypes.AGENT: declares_native_agent_output,
    BuiltinNodeTypes.TOOL: _tool,
    BuiltinNodeTypes.CODE: _by_first_part,
    BuiltinNodeTypes.PARAMETER_EXTRACTOR: _by_first_part,
    BuiltinNodeTypes.LOOP: _loop,
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: _only_output,
    BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR: _only_output,
}


def _step_gives(data: StepData, name: str) -> bool:
    """Whether ``name`` is one of the step's own outputs, not one the engine adds beside them."""
    outputs = outputs_of(data)
    if outputs is None or name.partition(".")[0] in outputs.added - outputs.names:
        return False
    return outputs.status(name) is OutputStatus.GIVEN


def declares_output(data: StepData, name: str) -> bool:
    """Whether generation may let a step read ``name`` from the step holding ``data``."""
    node_type = str(data.get("type"))
    if node_type in _NEVER_READ:
        return False
    return _DIFFERS.get(node_type, _step_gives)(data, name)
