"""Which output names each workflow step type gives to the steps after it.

One table, read in two ways. Generation accepts only outputs it knows (``declares_output``). The check of an app
someone built reports only outputs that are certainly wrong (``lacks_output``): a step type without an entry, and
names the engine adds that generation does not write, are never reported.

An output name may be dotted (``structured_output.title``): the engine finds the output by its first part and reads
the rest from its value, so only the first part is judged, except where the value is known to hold nothing deeper.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from constants.trigger import TRIGGER_WEBHOOK_NODE_TYPE
from core.workflow.variable_prefixes import SYSTEM_VARIABLE_NODE_ID
from domain.workflow.agent_node import is_dify_agent_node_data
from graphon.enums import BuiltinNodeTypes
from services.agent.dsl_entities import AGENT_NODE_JOB_DSL_KEY
from services.dify_builder.native_agent_output_contract import declares_native_agent_output
from services.dify_builder.native_api_output_contract import declares_native_api_output, is_native_api_tool
from services.dify_builder.native_http_output_contract import declares_http_output

type StepData = Mapping[str, Any]

STRUCTURED_OUTPUT: Final = "structured_output"

# What an LLM step publishes however it is configured; ``structured_output`` exists only with a schema.
_LLM_OUTPUTS: Final = frozenset({"text", "reasoning_content", "usage", "finish_reason", "files"})
# What every tool step gives, whatever else its tool declares.
STANDARD_TOOL_OUTPUTS: Final = frozenset({"text", "files", "json"})
# Start inputs whose value has parts a name can reach into. A ``file-list`` is an array, so ``docs.url`` finds nothing.
_START_TYPES_WITH_PARTS: Final = frozenset({"file", "json_object"})


def _root(name: str) -> str:
    return name.partition(".")[0]


def _names(items: object, key: str) -> frozenset[str]:
    """The string under ``key`` of each mapping in a list a user or an older app may have left malformed."""
    if not isinstance(items, list):
        return frozenset()
    return frozenset(item[key] for item in items if isinstance(item, Mapping) and isinstance(item.get(key), str))


def _fixed(*names: str) -> Callable[[StepData, str], bool]:
    known = frozenset(names)
    return lambda _data, name: _root(name) in known


def _listed(field: str, key: str) -> Callable[[StepData, str], bool]:
    return lambda data, name: _root(name) in _names(data.get(field), key)


def _start(data: StepData, name: str) -> bool:
    root, _, parts = name.partition(".")
    variables = data.get("variables") or []
    declared = next((v for v in variables if isinstance(v, Mapping) and v.get("variable") == root), None)
    if declared is None:
        return False
    return not parts or str(declared.get("type") or "") in _START_TYPES_WITH_PARTS


def llm_has_no_schema(data: StepData) -> bool:
    """Whether an LLM step has no usable structured output: its switch is off, or its schema has no fields."""
    if not data.get("structured_output_enabled"):
        return True
    return not ((data.get(STRUCTURED_OUTPUT) or {}).get("schema") or {}).get("properties")


def _llm(data: StepData, name: str) -> bool:
    # A schema field is never an output of its own, so ``<llm>.<field>`` finds nothing.
    return name in _LLM_OUTPUTS or (_root(name) == STRUCTURED_OUTPUT and not llm_has_no_schema(data))


def is_builtin_simple_code(data: StepData) -> bool:
    """The builtin ``code/simple_code`` tool, which gives text only whatever schema the step carries."""
    return (
        data.get("type") == BuiltinNodeTypes.TOOL
        and data.get("provider_type") == "builtin"
        and (data.get("provider_id") or data.get("provider_name")) == "code"
        and data.get("tool_name") == "simple_code"
    )


def _tool(data: StepData, name: str) -> bool:
    if is_native_api_tool(data):
        return declares_native_api_output(name)
    root = _root(name)
    if is_builtin_simple_code(data):
        return root in STANDARD_TOOL_OUTPUTS and (root != "text" or name == root)
    if root in STANDARD_TOOL_OUTPUTS:
        return True
    schema = data.get("output_schema")
    properties = schema.get("properties") if isinstance(schema, Mapping) else None
    # A tool may give outputs its step says nothing about, so without a schema any name may be real.
    return not isinstance(properties, Mapping) or not properties or root in properties


def _loop(data: StepData, name: str) -> bool:
    # The engine gives the loop's variables and ``loop_round``; ``output`` stays accepted for graphs already made.
    root = _root(name)
    return (
        root in {"output", "loop_round"}
        or root in (data.get("outputs") or {})
        or root in _names(data.get("loop_variables"), "label")
    )


_OUTPUTS: Final[Mapping[str, Callable[[StepData, str], bool]]] = {
    BuiltinNodeTypes.START: _start,
    BuiltinNodeTypes.LLM: _llm,
    BuiltinNodeTypes.AGENT: declares_native_agent_output,
    BuiltinNodeTypes.CODE: lambda data, name: _root(name) in (data.get("outputs") or {}),
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: _fixed("result"),
    BuiltinNodeTypes.PARAMETER_EXTRACTOR: _listed("parameters", "name"),
    BuiltinNodeTypes.HTTP_REQUEST: lambda _data, name: declares_http_output(name),
    BuiltinNodeTypes.TEMPLATE_TRANSFORM: _fixed("output"),
    BuiltinNodeTypes.TOOL: _tool,
    # ``item`` and ``index`` exist only inside the iteration; who reads them is not known here.
    BuiltinNodeTypes.ITERATION: _fixed("output", "item", "index"),
    BuiltinNodeTypes.LOOP: _loop,
    BuiltinNodeTypes.QUESTION_CLASSIFIER: _fixed("class_id", "class_name"),
    BuiltinNodeTypes.DOCUMENT_EXTRACTOR: _fixed("text"),
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: _fixed("output"),
    BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR: _fixed("output"),
    BuiltinNodeTypes.LIST_OPERATOR: _fixed("result", "first_record", "last_record"),
    BuiltinNodeTypes.HUMAN_INPUT: _listed("inputs", "output_variable_name"),
}


def _engine_named(_data: StepData, name: str) -> bool:
    """Names such as ``__is_success`` and ``__action_id``, which the engine adds beside a step's own outputs."""
    return name.startswith("__")


def _packaged_agent(data: StepData, name: str) -> bool:
    """A new Agent step in an app package, which keeps its outputs in its job; an older Agent's are not known."""
    if not is_dify_agent_node_data(data):
        return True
    job = data.get(AGENT_NODE_JOB_DSL_KEY)
    if not isinstance(job, Mapping):
        return True
    declared = {"agent_declared_outputs": job.get("declared_outputs") or []}
    routes = {"agent_output_routes": job["output_routes"]} if job.get("output_routes") else {}
    return declares_native_agent_output({**data, **declared, **routes}, name)


def _group(data: StepData, name: str) -> bool:
    settings = data.get("advanced_settings")
    return isinstance(settings, Mapping) and _root(name) in _names(settings.get("groups"), "group_name")


def _webhook(data: StepData, name: str) -> bool:
    headers = {header.replace("-", "_") for header in _names(data.get("headers"), "name")}
    known = {"_webhook_raw", *headers, *_names(data.get("params"), "name"), *_names(data.get("body"), "name")}
    return name in known or _root(name) in known or _root(name) == SYSTEM_VARIABLE_NODE_ID


# Real outputs that generation never writes or does not accept.
_ALSO: Final[Mapping[str, Callable[[StepData, str], bool]]] = {
    BuiltinNodeTypes.START: _fixed(SYSTEM_VARIABLE_NODE_ID),
    BuiltinNodeTypes.AGENT: _packaged_agent,
    BuiltinNodeTypes.PARAMETER_EXTRACTOR: _engine_named,
    BuiltinNodeTypes.QUESTION_CLASSIFIER: _fixed("class_label", "usage"),
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: _group,
    BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR: _group,
    BuiltinNodeTypes.HUMAN_INPUT: _engine_named,
    BuiltinNodeTypes.IF_ELSE: _fixed("result", "selected_case_id"),
    TRIGGER_WEBHOOK_NODE_TYPE: _webhook,
}
_ERROR_OUTPUTS: Final = frozenset({"error_message", "error_type"})


def declares_output(data: StepData, name: str) -> bool:
    """Whether generation may let a step read ``name`` from the step holding ``data``."""
    outputs = _OUTPUTS.get(str(data.get("type")))
    return outputs is not None and outputs(data, name)


def lacks_output(data: StepData, name: str) -> bool:
    """Whether the step holding ``data`` certainly never gives ``name``; False when it is not known."""
    node_type = str(data.get("type"))
    also = _ALSO.get(node_type)
    if also is None and node_type not in _OUTPUTS:
        return False
    if declares_output(data, name) or (also is not None and also(data, name)):
        return False
    on_error = _ERROR_OUTPUTS | _names(data.get("default_value"), "key") if data.get("error_strategy") else frozenset()
    return _root(name) not in on_error
