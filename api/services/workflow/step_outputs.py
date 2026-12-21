"""Which outputs each workflow step type gives to the steps after it.

``_GIVES`` is the one table of what the engine gives. A step type without a row is not judged. What generation may
write on top of it is in ``services.workflow_generation.output_names``.

An output name may be dotted (``usage.total_tokens``): the engine finds the output by its first part and reads the
rest from its value, so only the first part is judged, except where the value is known to hold nothing deeper.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from constants.trigger import TRIGGER_WEBHOOK_NODE_TYPE
from core.workflow.nodes.human_input.constants import (
    OUTPUT_FIELD_ACTION_ID,
    OUTPUT_FIELD_ACTION_VALUE,
    OUTPUT_FIELD_RENDERED_CONTENT,
)
from core.workflow.variable_prefixes import SYSTEM_VARIABLE_NODE_ID
from domain.workflow.agent_node import is_dify_agent_node_data
from graphon.enums import BuiltinNodeTypes, ErrorStrategy
from models.agent_config_entities import WorkflowNodeJobConfig, effective_declared_outputs
from services.agent.dsl_entities import AGENT_NODE_JOB_DSL_KEY
from services.workflow.node_defaults import current_shape

type StepData = Mapping[str, Any]

STRUCTURED_OUTPUT: Final = "structured_output"
# What every tool step gives, whatever else its tool declares.
STANDARD_TOOL_OUTPUTS: Final = frozenset({"text", "files", "json"})
HTTP_OUTPUT_TYPES: Final[Mapping[str, str]] = {
    "body": "string",
    "status_code": "number",
    "headers": "object",
    "files": "array[file]",
}
# Start inputs whose value has parts a name can reach into. A ``file-list`` is an array, so ``docs.url`` finds nothing.
_START_TYPES_WITH_PARTS: Final = frozenset({"file", "json_object"})
_CODE_TYPE_WITH_PARTS: Final = "object"
_ERROR_OUTPUTS: Final = frozenset({"error_message", "error_type"})
# How the engine's own names start, such as ``__is_success``; a step's author never declares one.
_ENGINE_PREFIX: Final = "__"


class OutputStatus(StrEnum):
    GIVEN = "given"
    # The step's own settings prove that it does not give the name.
    MISSING = "missing"
    # The name is not among the ones known here, and that list or the step's saved schema may be old.
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Outputs:
    """What one step gives.

    ``names`` are its own outputs and ``added`` the ones the engine puts beside them. ``whole`` names hold nothing a
    dotted name can reach. ``settled`` says that the step's settings name every output it has, so another one is
    missing; ``off`` are names its settings switch off.
    """

    names: frozenset[str]
    added: frozenset[str] = frozenset()
    whole: frozenset[str] = frozenset()
    off: frozenset[str] = frozenset()
    settled: bool = False

    def status(self, name: str) -> OutputStatus:
        root, _, parts = name.partition(".")
        given = self.names | self.added
        if name in given or (root in given and not (parts and root in self.whole)):
            return OutputStatus.GIVEN
        if root in self.off:
            return OutputStatus.MISSING
        if self.settled and not root.startswith(_ENGINE_PREFIX):
            return OutputStatus.MISSING
        return OutputStatus.UNKNOWN


def _names(items: object, key: str) -> frozenset[str]:
    """The string under ``key`` of each mapping in a list a user or an older app may have left malformed."""
    if not isinstance(items, list):
        return frozenset()
    return frozenset(item[key] for item in items if isinstance(item, Mapping) and isinstance(item.get(key), str))


def _keys(value: object) -> frozenset[str]:
    return frozenset(str(key) for key in value) if isinstance(value, Mapping) else frozenset()


def _is_on(value: object) -> bool:
    """A switch as the step's own model reads it, so ``"false"`` is off."""
    try:
        return TypeAdapter(bool).validate_python(value)
    except ValidationError:
        return False


def structured_output_is_on(data: StepData) -> bool:
    return _is_on(current_shape(data).get("structured_output_enabled"))


def _fixed(*names: str, added: frozenset[str] = frozenset()) -> Callable[[StepData], Outputs]:
    outputs = Outputs(frozenset(names), added=added)
    return lambda _data: outputs


def _start(data: StepData) -> Outputs:
    variables = data.get("variables")
    declared = [item for item in variables if isinstance(item, Mapping)] if isinstance(variables, list) else []
    without_parts = [item for item in declared if str(item.get("type")) not in _START_TYPES_WITH_PARTS]
    return Outputs(
        _names(declared, "variable"),
        added=frozenset({SYSTEM_VARIABLE_NODE_ID}),
        whole=_names(without_parts, "variable"),
        settled=True,
    )


def _llm(data: StepData) -> Outputs:
    names = frozenset({"text", "reasoning_content", "usage", "finish_reason", "files"})
    structured = frozenset({STRUCTURED_OUTPUT})
    if structured_output_is_on(data) and data.get(STRUCTURED_OUTPUT) is not None:
        return Outputs(names | structured)
    return Outputs(names, off=structured)


def _agent(data: StepData) -> Outputs | None:
    """A new Agent step in an app package, which keeps its outputs in its job; an older Agent's are not known."""
    job = data.get(AGENT_NODE_JOB_DSL_KEY)
    if not is_dify_agent_node_data(data) or not isinstance(job, Mapping):
        return None
    routes = {"output_routes": job["output_routes"]} if job.get("output_routes") else {}
    try:
        declared = WorkflowNodeJobConfig.model_validate(
            {"declared_outputs": job.get("declared_outputs") or [], **routes}
        )
    except ValidationError:
        return None
    outputs = effective_declared_outputs(declared.declared_outputs, declared.output_routes)
    return Outputs(frozenset(output.name for output in outputs), settled=True)


def is_native_api_tool(data: Mapping[str, object]) -> bool:
    """Whether a tool step calls a custom API tool, whose provider id is a canonical UUID."""
    provider_id = data.get("provider_id")
    if data.get("type") != BuiltinNodeTypes.TOOL or data.get("provider_type") != "api":
        return False
    if not isinstance(provider_id, str):
        return False
    try:
        return str(UUID(provider_id)) == provider_id
    except ValueError:
        return False


def is_builtin_simple_code(data: StepData) -> bool:
    """The builtin ``code/simple_code`` tool, which gives text only whatever schema the step carries."""
    return (
        data.get("type") == BuiltinNodeTypes.TOOL
        and data.get("provider_type") == "builtin"
        and (data.get("provider_id") or data.get("provider_name")) == "code"
        and data.get("tool_name") == "simple_code"
    )


def _declared_by_tool(data: StepData) -> frozenset[str]:
    schema = data.get("output_schema")
    return _keys(schema.get("properties")) if isinstance(schema, Mapping) else frozenset()


def tool_outputs_are_open(data: StepData) -> bool:
    """Whether a tool step says nothing about the outputs its tool adds to the standard ones."""
    return not (is_native_api_tool(data) or is_builtin_simple_code(data) or _declared_by_tool(data))


def _tool(data: StepData) -> Outputs:
    # An API tool answers with whole messages, never with the fields its response schema names.
    if is_native_api_tool(data):
        return Outputs(STANDARD_TOOL_OUTPUTS, whole=STANDARD_TOOL_OUTPUTS)
    if is_builtin_simple_code(data):
        return Outputs(STANDARD_TOOL_OUTPUTS, whole=frozenset({"text"}))
    return Outputs(STANDARD_TOOL_OUTPUTS | _declared_by_tool(data))


def _code(data: StepData) -> Outputs:
    names = _keys(data.get("outputs"))
    without_parts = {
        name
        for name in names
        if isinstance(spec := data["outputs"].get(name), Mapping) and spec.get("type") != _CODE_TYPE_WITH_PARTS
    }
    return Outputs(names, whole=frozenset(without_parts), settled=True)


def _parameters(data: StepData) -> Outputs:
    names = _names(data.get("parameters"), "name")
    # A parameter is a text, a number, a switch or a list; none of them has parts.
    return Outputs(
        names, added=frozenset({"__is_success", "__reason", "__usage", "__error"}), whole=names, settled=True
    )


def _aggregator(data: StepData) -> Outputs:
    settings = data.get("advanced_settings")
    if isinstance(settings, Mapping) and _is_on(settings.get("group_enabled")):
        return Outputs(_names(settings.get("groups"), "group_name"), settled=True)
    return Outputs(frozenset({"output"}), settled=True)


def _webhook(data: StepData) -> Outputs:
    headers = frozenset(header.replace("-", "_") for header in _names(data.get("headers"), "name"))
    return Outputs(
        headers | _names(data.get("params"), "name") | _names(data.get("body"), "name"),
        added=frozenset({"_webhook_raw", SYSTEM_VARIABLE_NODE_ID}),
        settled=True,
    )


_GIVES: Final[Mapping[str, Callable[[StepData], Outputs | None]]] = {
    BuiltinNodeTypes.START: _start,
    BuiltinNodeTypes.LLM: _llm,
    BuiltinNodeTypes.AGENT: _agent,
    BuiltinNodeTypes.CODE: _code,
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: _fixed("result"),
    BuiltinNodeTypes.PARAMETER_EXTRACTOR: _parameters,
    BuiltinNodeTypes.HTTP_REQUEST: _fixed(*HTTP_OUTPUT_TYPES),
    BuiltinNodeTypes.TEMPLATE_TRANSFORM: _fixed("output"),
    BuiltinNodeTypes.TOOL: _tool,
    # ``item`` and ``index`` exist only inside the iteration; who reads them is not known here.
    BuiltinNodeTypes.ITERATION: _fixed("output", "item", "index"),
    BuiltinNodeTypes.LOOP: lambda data: Outputs(
        _names(data.get("loop_variables"), "label") | {"loop_round"}, settled=True
    ),
    BuiltinNodeTypes.QUESTION_CLASSIFIER: _fixed(
        "class_id", "class_name", added=frozenset({"class_label", "usage", "finish_reason"})
    ),
    BuiltinNodeTypes.DOCUMENT_EXTRACTOR: _fixed("text"),
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: _aggregator,
    BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR: _aggregator,
    BuiltinNodeTypes.LIST_OPERATOR: _fixed("result", "first_record", "last_record"),
    BuiltinNodeTypes.HUMAN_INPUT: lambda data: Outputs(
        _names(data.get("inputs"), "output_variable_name"),
        added=frozenset({OUTPUT_FIELD_ACTION_ID, OUTPUT_FIELD_ACTION_VALUE, OUTPUT_FIELD_RENDERED_CONTENT}),
        settled=True,
    ),
    BuiltinNodeTypes.IF_ELSE: _fixed(added=frozenset({"result", "selected_case_id"})),
    TRIGGER_WEBHOOK_NODE_TYPE: _webhook,
}


def outputs_of(data: StepData) -> Outputs | None:
    """What a step gives when it succeeds; None when that is not known here."""
    gives = _GIVES.get(str(data.get("type")))
    return gives(data) if gives is not None else None


def output_status(data: StepData, name: str) -> OutputStatus | None:
    """Whether the step holding ``data`` gives ``name``; None when what it gives is not known here."""
    outputs = outputs_of(data)
    if outputs is None:
        return None
    return OutputStatus.GIVEN if name.partition(".")[0] in _on_error(data) else outputs.status(name)


def _on_error(data: StepData) -> frozenset[str]:
    strategy = data.get("error_strategy")
    if not strategy:
        return frozenset()
    return _ERROR_OUTPUTS | (
        _names(data.get("default_value"), "key") if strategy == ErrorStrategy.DEFAULT_VALUE else frozenset()
    )
