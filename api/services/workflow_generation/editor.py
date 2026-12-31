"""Request-local graph editing. No workflow execution, persistence or model access."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterator
from copy import copy, deepcopy
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from core.entities.parameter_entities import CommonParameterType
from core.workflow.nodes.human_input.constants import TIMEOUT_HANDLE
from graphon.enums import BuiltinNodeTypes, ErrorStrategy
from graphon.variables.input_entities import VariableEntityType
from graphon.variables.types import SegmentType
from services.workflow_generation.vocabulary import (
    AGENT_LOOP,
    AGENT_LOOP_END,
    ASSIGNER_APPEND,
    BRANCH_TYPES,
    CONTAINER_ENTRY_TYPES,
    CONTAINER_START_HANDLE,
    CONTAINER_TYPES,
    CONVERSATION,
    CREATE_KINDS,
    DECLARED_VARIABLE_LIMIT,
    DEFAULT_HANDLE,
    DEFAULT_LLM_OUTPUT,
    DRAFT_LINK_LIMIT,
    DRAFT_NODE_LIMIT,
    ELSE_HANDLE,
    ENTRY_TYPES,
    ENV,
    FAIL_BRANCH,
    FORBIDDEN_CONFIG_KEYS,
    GLOBAL_ROOTS,
    HUMAN_INPUT_ACTION_ID,
    HUMAN_INPUT_RENDERED_CONTENT,
    HUMAN_INPUT_TYPES,
    INTENT_EXECUTOR,
    ISSUE_LIMIT,
    ITERATION_INDEX,
    ITERATION_ITEM,
    LINK_LIMIT,
    LLM_BUILTIN_OUTPUTS,
    MAX_ID_LENGTH,
    MAX_SELECTOR_LENGTH,
    MODEL_NODE_TYPES,
    NODE_PAGE_SIZE,
    REDACTED_CONFIG_KEYS,
    REFERENCE_LIMIT,
    SECRET_INPUT_TYPE,
    SELECTOR_ROOTS,
    START_PLACEHOLDER,
    START_TYPES,
    START_VARIABLE_TYPES,
    STRUCTURED_OUTPUT,
    STRUCTURED_OUTPUT_ENABLED,
    SUMMARY_OUTPUT_LIMIT,
    SYS,
    SYS_QUERY,
    TOOL_PARAM_FORM_FORM,
    TOOL_PARAM_FORM_LLM,
    V2_VERSION,
    VARIABLE_INPUT_TYPE,
    VARIABLE_LIMIT,
    VARIABLE_NAME,
    VARIABLE_TYPES,
    OperationKind,
    ToolInputType,
    VariableDeclarationIssue,
    VariableScope,
    VariableValueSource,
    VariableValueType,
    bounded,
    container_entry_alias,
    format_token,
    is_trigger,
    is_valid_selector,
    llm_has_structured_output,
    native_node_type,
    normalize_llm_structured_output_flags,
    paginate,
    variable_declaration_issue,
)
from services.workflow_generation.vocabulary import (
    TOKEN as _TOKEN,
)

if TYPE_CHECKING:
    from services.workflow_generation.fragment import FragmentOperation


class EditError(ValueError):
    """A safe error for the editing assistant. Never include settings or literal values."""


class DraftNode(BaseModel):
    id: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    parent: str = Field(default="", max_length=MAX_ID_LENGTH)
    data: dict[str, Any]
    outputs: list[str] = Field(default_factory=list, max_length=DECLARED_VARIABLE_LIMIT)
    handles: list[str] = Field(default_factory=list, max_length=DECLARED_VARIABLE_LIMIT)
    protected: bool = False

    @property
    def kind(self) -> str:
        """Read the native node type without exposing the remaining settings."""
        return str(self.data.get("type", ""))


class DraftLink(BaseModel, frozen=True):
    source: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    target: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    handle: str = Field(default=DEFAULT_HANDLE, max_length=MAX_ID_LENGTH)


class DraftVariable(BaseModel):
    id: str = Field(default="", max_length=MAX_ID_LENGTH)
    name: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    value_type: str = Field(min_length=1, max_length=32)
    value: Any = None
    description: str = Field(default="", max_length=255)


class DraftGraph(BaseModel):
    nodes: list[DraftNode] = Field(max_length=DRAFT_NODE_LIMIT)
    links: list[DraftLink] = Field(max_length=DRAFT_LINK_LIMIT)
    environment_variables: list[DraftVariable] = Field(default_factory=list, max_length=DECLARED_VARIABLE_LIMIT)
    conversation_variables: list[DraftVariable] = Field(default_factory=list, max_length=DECLARED_VARIABLE_LIMIT)


class Placement(BaseModel):
    id: str
    target: str = ""
    dx: float = 0
    dy: float = 0


class GraphChanges(BaseModel):
    nodes: list[DraftNode]
    removed: list[str]
    links: list[DraftLink]
    unlinked: list[DraftLink]
    placements: list[Placement]
    environment_variables: list[DraftVariable] = Field(default_factory=list)
    conversation_variables: list[DraftVariable] = Field(default_factory=list)


_VARIABLE_DEFAULTS: dict[str, Any] = {
    VariableValueType.STRING: "",
    VariableValueType.NUMBER: 0,
    VariableValueType.BOOLEAN: False,
    VariableValueType.OBJECT: {},
}
# Canonical first output for nodes whose default `text` selector normalizes to it.
_PRIMARY_OUTPUTS: dict[str, str] = {
    BuiltinNodeTypes.TEMPLATE_TRANSFORM: "output",
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: "output",
    BuiltinNodeTypes.ITERATION: "output",
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: "result",
    BuiltinNodeTypes.QUESTION_CLASSIFIER: "class_name",
    BuiltinNodeTypes.HTTP_REQUEST: "body",
}


_START_OUTPUT_TYPES: dict[str, str] = {
    VariableEntityType.NUMBER: SegmentType.NUMBER,
    VariableEntityType.CHECKBOX: SegmentType.BOOLEAN,
    VariableEntityType.JSON_OBJECT: SegmentType.OBJECT,
    VariableEntityType.FILE: SegmentType.FILE,
    VariableEntityType.FILE_LIST: SegmentType.ARRAY_FILE,
}
_SCHEMA_TYPES: dict[str, str] = {
    "string": SegmentType.STRING,
    "number": SegmentType.NUMBER,
    "integer": SegmentType.NUMBER,
    "boolean": SegmentType.BOOLEAN,
    "object": SegmentType.OBJECT,
    "file": SegmentType.FILE,
}
_ERROR_OUTPUT_STRATEGIES = frozenset(ErrorStrategy)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _coerce_variable_value(value_type: str, value: Any) -> Any:
    """Validate or default a constant initial value for a declared variable type."""
    if value is None:
        if value_type in _VARIABLE_DEFAULTS:
            return deepcopy(_VARIABLE_DEFAULTS[value_type])
        return []
    if value_type == VariableValueType.STRING and isinstance(value, str):
        return value
    if value_type == VariableValueType.NUMBER and _is_number(value):
        return value
    if value_type == VariableValueType.BOOLEAN and isinstance(value, bool):
        return value
    if value_type == VariableValueType.OBJECT and isinstance(value, dict):
        return deepcopy(value)
    if (
        value_type == VariableValueType.ARRAY_STRING
        and isinstance(value, list)
        and all(isinstance(v, str) for v in value)
    ):
        return list(value)
    if value_type == VariableValueType.ARRAY_NUMBER and isinstance(value, list) and all(_is_number(v) for v in value):
        return list(value)
    if (
        value_type == VariableValueType.ARRAY_BOOLEAN
        and isinstance(value, list)
        and all(isinstance(v, bool) for v in value)
    ):
        return list(value)
    if (
        value_type == VariableValueType.ARRAY_OBJECT
        and isinstance(value, list)
        and all(isinstance(v, dict) for v in value)
    ):
        return deepcopy(value)
    raise EditError(f"Initial value does not match {value_type}.")


def _merge(data: dict[str, Any], patch: dict[str, Any]) -> None:
    """Merge validated native settings in place. Lists and output declarations replace old ones."""
    for key, value in patch.items():
        if key != "outputs" and isinstance(value, dict) and isinstance(data.get(key), dict):
            _merge(data[key], value)
        else:
            data[key] = deepcopy(value)


def _selectors(value: Any, visit: Callable[[list[str]], list[str]], key: str = "") -> Any:
    """Copy settings, visiting only selector positions and Dify tokens. Preserve arbitrary literal lists."""
    if isinstance(value, str):
        return _TOKEN.sub(lambda m: format_token(visit(m[1].split("."))), value)
    if isinstance(value, list):
        if (
            (key.endswith("selector") or key in {"variable", "variables", SYS_QUERY})
            and len(value) >= 2
            and all(isinstance(part, str) for part in value)
        ):
            return visit(value)
        return [_selectors(item, visit, key) for item in value]
    if isinstance(value, dict):
        variable = any(value.get(name) == ToolInputType.VARIABLE for name in ("input_type", "type", "value_type"))
        return {k: _selectors(v, visit, "selector" if variable and k == "value" else k) for k, v in value.items()}
    return value


def _paths(data: Any) -> list[list[str]]:
    """Collect selectors from a settings subtree without changing it or returning literals."""
    found: list[list[str]] = []

    def record(path: list[str]) -> list[str]:
        found.append(path)
        return path

    _selectors(data, record)
    return found


def references(node: DraftNode) -> list[list[str]]:
    """Include both reads and writes in dependency lookups."""
    return _paths(node.data)


def _reads(node: DraftNode, nodes: dict[str, DraftNode]) -> Iterator[tuple[list[str], bool]]:
    """Yield reads and whether their exact position admits a local producer without an upstream link.

    Initializers run in declaration order. Exit conditions run after the body. A write
    destination is never a read, even when the same selector also occurs in the input.
    """
    data = node.data
    if node.kind == BuiltinNodeTypes.LOOP:
        initialized: set[str] = set()
        for variable in data.get("loop_variables") or []:
            for path in _paths(variable):
                yield path, path[0] == node.id and path[1] in initialized
            initialized.add(variable["label"])
        for path in _paths(data.get("break_conditions")):
            source = nodes.get(path[0])
            yield path, path[0] == node.id or (source is not None and source.parent == node.id)
        data = {k: v for k, v in data.items() if k not in {"loop_variables", "break_conditions"}}
    elif node.kind == BuiltinNodeTypes.VARIABLE_ASSIGNER:
        for item in data.get("items") or []:
            for path in _paths({k: v for k, v in item.items() if k != "variable_selector"}):
                yield path, False
        data = {k: v for k, v in data.items() if k != "items"}
    for path in _paths(data):
        yield path, False


def _schema_type(schema: Any) -> str:
    """Map a JSON Schema property to a workflow variable type, or an empty string when unknown."""
    if not isinstance(schema, dict):
        return ""
    declared = schema.get("type")
    if isinstance(declared, list):
        declared = next((item for item in declared if item != "null"), None)
    if declared == "array":
        items = schema.get("items")
        return f"array[{_schema_type(items) or 'any'}]"
    return _SCHEMA_TYPES.get(str(declared), "")


def _schema_properties(schema: Any) -> dict[str, Any]:
    properties = schema.get("properties") if isinstance(schema, dict) else None
    return properties if isinstance(properties, dict) else {}


def outputs(node: DraftNode) -> dict[str, str]:
    """Read output names and known types, including those available after a handled error."""
    declared = _declared_outputs(node)
    if node.data.get("error_strategy") in _ERROR_OUTPUT_STRATEGIES:
        return {"error_message": SegmentType.STRING, "error_type": SegmentType.STRING, **declared}
    return declared


def selector_type(node: DraftNode, path: list[str]) -> str:
    """Resolve the type at the end of a selector, or an empty string when it is not declared."""
    if len(path) == 2:
        return outputs(node).get(path[1], "")
    if node.kind == BuiltinNodeTypes.LLM and path[1] == STRUCTURED_OUTPUT:
        schema: Any = (node.data.get(STRUCTURED_OUTPUT) or {}).get("schema")
    elif node.kind == BuiltinNodeTypes.TOOL:
        schema = _schema_properties(node.data.get("output_schema")).get(path[1])
    else:
        return ""
    for part in path[2:]:
        schema = _schema_properties(schema).get(part)
    return _schema_type(schema)


def _declared_outputs(node: DraftNode) -> dict[str, str]:
    """Read output names and known types from the current node; use catalog names for other nodes."""
    data = node.data
    if node.kind == BuiltinNodeTypes.START:
        return {
            v["variable"]: _START_OUTPUT_TYPES.get(v.get("type", ""), SegmentType.STRING)
            for v in data.get("variables") or []
            if isinstance(v, dict) and v.get("variable")
        }
    if node.kind == BuiltinNodeTypes.CODE:
        return {k: v.get("type", "") for k, v in (data.get("outputs") or {}).items() if isinstance(v, dict)}
    if node.kind == BuiltinNodeTypes.LLM:
        structured = {STRUCTURED_OUTPUT: SegmentType.OBJECT} if llm_has_structured_output(data) else {}
        agentic = (
            {
                "tool_calls": SegmentType.ARRAY_OBJECT,
                "tool_calls_summary": SegmentType.STRING,
                "has_tool_calls": SegmentType.BOOLEAN,
                "requires_approval": SegmentType.BOOLEAN,
                "finish_reason": SegmentType.STRING,
            }
            if data.get("use_loop_context") or data.get("use_loop_tools")
            else {}
        )
        return {
            DEFAULT_LLM_OUTPUT: SegmentType.STRING,
            "reasoning_content": SegmentType.STRING,
            "usage": SegmentType.OBJECT,
            **structured,
            **agentic,
        }
    if node.kind == AGENT_LOOP:
        return {
            DEFAULT_LLM_OUTPUT: SegmentType.STRING,
            "messages": SegmentType.ARRAY_OBJECT,
            "step_index": SegmentType.NUMBER,
            "estimated_tokens": SegmentType.NUMBER,
            "token_utilization": SegmentType.NUMBER,
            "last_assistant_text": SegmentType.STRING,
            "pending_tool_calls": SegmentType.ARRAY_OBJECT,
        }
    if node.kind == INTENT_EXECUTOR:
        return {
            "tool_results": SegmentType.ARRAY_OBJECT,
            "all_succeeded": SegmentType.BOOLEAN,
            "rejected_count": SegmentType.NUMBER,
        }
    if node.kind == BuiltinNodeTypes.TOOL:
        properties = _schema_properties(data.get("output_schema"))
        return {
            **dict.fromkeys(node.outputs, ""),
            DEFAULT_LLM_OUTPUT: SegmentType.STRING,
            "json": SegmentType.ARRAY_OBJECT,
            "files": SegmentType.ARRAY_FILE,
            **{str(name): _schema_type(schema) for name, schema in properties.items()},
        }
    if node.kind == BuiltinNodeTypes.LOOP:
        return {
            v["label"]: v.get("var_type", "")
            for v in data.get("loop_variables") or []
            if isinstance(v, dict) and v.get("label")
        }
    if node.kind == BuiltinNodeTypes.ITERATION:
        return {"output": data.get("output_type") or SegmentType.ARRAY_STRING}
    if node.kind == BuiltinNodeTypes.TEMPLATE_TRANSFORM:
        return {"output": SegmentType.STRING}
    if node.kind == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
        return {"result": SegmentType.ARRAY_OBJECT}
    if node.kind == BuiltinNodeTypes.VARIABLE_AGGREGATOR:
        adv = data.get("advanced_settings")
        if isinstance(adv, dict) and adv.get("group_enabled") and isinstance(adv.get("groups"), list):
            return {
                str(g["group_name"]): str(g.get("output_type") or "any")
                for g in adv["groups"]
                if isinstance(g, dict) and g.get("group_name")
            }
        return {"output": str(data.get("output_type") or "any")}
    if node.kind == BuiltinNodeTypes.QUESTION_CLASSIFIER:
        return {"class_name": SegmentType.STRING, "usage": SegmentType.OBJECT}
    if node.kind == BuiltinNodeTypes.PARAMETER_EXTRACTOR:
        extracted = {
            str(p["name"]): str(p.get("type") or SegmentType.STRING)
            for p in data.get("parameters") or []
            if isinstance(p, dict) and p.get("name")
        }
        return {**extracted, "__is_success": SegmentType.NUMBER, "__reason": SegmentType.STRING}
    if node.kind == BuiltinNodeTypes.HTTP_REQUEST:
        return {
            "body": SegmentType.STRING,
            "status_code": SegmentType.NUMBER,
            "headers": SegmentType.OBJECT,
            "files": SegmentType.ARRAY_FILE,
        }
    if node.kind == BuiltinNodeTypes.DOCUMENT_EXTRACTOR:
        return {DEFAULT_LLM_OUTPUT: SegmentType.STRING}
    if node.kind == BuiltinNodeTypes.LIST_OPERATOR:
        return {"result": "array[any]", "first_record": "any", "last_record": "any"}
    if node.kind in HUMAN_INPUT_TYPES:
        fields = {
            str(item["output_variable_name"]): SegmentType.STRING
            for item in data.get("inputs") or []
            if isinstance(item, dict) and item.get("output_variable_name")
        }
        return {
            **fields,
            HUMAN_INPUT_ACTION_ID: SegmentType.STRING,
            HUMAN_INPUT_RENDERED_CONTENT: SegmentType.STRING,
        }
    return dict.fromkeys(node.outputs, "")


def _structured_output_properties(data: dict[str, Any]) -> dict[str, Any]:
    """Return the declared structured-output schema properties, or an empty mapping."""
    props = (data.get(STRUCTURED_OUTPUT) or {}).get("schema", {}).get("properties", {})
    return props if isinstance(props, dict) else {}


def _handles(node: DraftNode) -> list[str]:
    """Compute branch identities after edits, retaining catalog handles for custom blocks."""
    if node.kind == BuiltinNodeTypes.IF_ELSE:
        handles = [str(c.get("case_id", "")) for c in node.data.get("cases") or []] + [ELSE_HANDLE]
    elif node.kind == BuiltinNodeTypes.QUESTION_CLASSIFIER:
        handles = [str(c.get("id", "")) for c in node.data.get("classes") or []]
    elif node.kind in HUMAN_INPUT_TYPES:
        actions = [str(a.get("id", "")) for a in node.data.get("user_actions") or [] if isinstance(a, dict)]
        handles = [*actions, TIMEOUT_HANDLE] if actions else list(node.handles)
    else:
        handles = list(node.handles)
    if node.data.get("error_strategy") == FAIL_BRANCH and FAIL_BRANCH not in handles:
        handles.append(FAIL_BRANCH)
    return handles


def _secret_parameter_names(data: dict[str, Any]) -> set[str]:
    """Collect parameter names declared as secret-input in tool or trigger schemas."""
    names: set[str] = set()
    for schema_key in ("paramSchemas", "parameters_schema"):
        schema = data.get(schema_key)
        if isinstance(schema, list):
            for item in schema:
                if (
                    isinstance(item, dict)
                    and item.get("type") == SECRET_INPUT_TYPE
                    and isinstance(item.get("name"), str)
                ):
                    names.add(item["name"])
    return names


def _sanitize_value(value: Any, secret_names: set[str], *, depth: int = 0) -> Any:
    """Return a bounded, secret-free copy of non-sensitive node settings."""
    if depth > 8:
        return "..."
    if isinstance(value, str):
        return value if len(value) <= 4000 else value[:4000] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_sanitize_value(item, secret_names, depth=depth + 1) for item in value[:64]]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if key in REDACTED_CONFIG_KEYS or key in secret_names:
                continue
            if key == "model" and isinstance(v, dict):
                result[key] = {
                    mk: _sanitize_value(mv, secret_names, depth=depth + 1)
                    for mk, mv in v.items()
                    if mk in {"provider", "name", "mode", "completion_params"}
                }
                continue
            result[key] = _sanitize_value(v, secret_names, depth=depth + 1)
        return result
    return None


def sanitize_node_config(data: dict[str, Any]) -> dict[str, Any]:
    """Extract a bounded, secret-free view of a node's editable configuration."""
    secret_names = _secret_parameter_names(data)
    sanitized = _sanitize_value(data, secret_names)
    if not isinstance(sanitized, dict):
        return {}
    if len(json.dumps(sanitized, ensure_ascii=False)) <= 8000:
        return sanitized
    priority = (
        "type",
        "title",
        "cases",
        "classes",
        "structured_output_enabled",
        "structured_output",
        "dataset_ids",
        "query_variable_selector",
        "variables",
        "outputs",
        "loop_variables",
        "break_conditions",
        "loop_count",
        "iterator_selector",
        "output_selector",
        "items",
        "user_actions",
        "error_strategy",
        "model",
    )
    compact = {k: sanitized[k] for k in priority if k in sanitized}
    compact["_truncated"] = True
    return compact


def _coerce_tool_literal(ptype: str, raw: str) -> Any:
    """Coerce a string tool input literal to its declared scalar parameter type."""
    if ptype == CommonParameterType.NUMBER:
        text = raw.strip()
        try:
            num: int | float = int(text) if re.fullmatch(r"-?\d+", text) else float(text)
        except ValueError as exc:
            raise EditError(f"Expected a numeric tool value, got {raw[:32]!r}.") from exc
        if not math.isfinite(num):
            raise EditError("Tool numeric value must be finite.")
        return num
    if ptype == CommonParameterType.BOOLEAN:
        lowered = raw.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        raise EditError(f"Expected a boolean tool value (true/false), got {raw[:32]!r}.")
    return raw


def _check_keys(value: Any) -> None:
    """Reject internal settings and credentials anywhere in model-supplied config before merging."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in FORBIDDEN_CONFIG_KEYS:
                raise EditError("Cannot set internal properties or credentials.")
            _check_keys(item)
    elif isinstance(value, list):
        for item in value:
            _check_keys(item)


_VARIABLE_ISSUE_MESSAGES: dict[VariableDeclarationIssue, str] = {
    VariableDeclarationIssue.ENVIRONMENT_TYPE: (
        "Environment variables only support string and number; secret variables are disallowed."
    ),
    VariableDeclarationIssue.NON_CONSTANT_SOURCE: "Only loop variables support a variable initial value.",
    VariableDeclarationIssue.LOOP_CONTAINER_REQUIRED: "Loop variables require a loop container.",
}
_SCALAR_LLM_FIELD_TYPES = frozenset(
    {VariableValueType.STRING, VariableValueType.NUMBER, "integer", VariableValueType.BOOLEAN}
)


def _substitute_prompt_bindings(
    prompt: str,
    values: dict[str, str],
    malformed_message: str,
) -> tuple[str, dict[str, str]]:
    """Replace declared `{{input}}` placeholders and return the unused inline bindings.

    Preconditions: `values` maps declared input names to literals or canonical `{{#selector#}}` tokens.
    Postconditions: every placeholder references a declared input or a valid Dify token; otherwise
    raises EditError without executing model content.
    """
    remaining = values.copy()

    def substitute(match: re.Match[str]) -> str:
        name = match[1].strip()
        if name in values:
            remaining.pop(name, None)
            return values[name]
        if not _TOKEN.fullmatch(match[0]):
            raise EditError("Use a declared input or {{#node.output#}}.")
        for key, value in values.items():
            if value == match[0]:
                remaining.pop(key, None)
        return match[0]

    text = re.sub(r"\{\{(.*?)\}\}", substitute, prompt)
    if "{{" in _TOKEN.sub("", text):
        raise EditError(malformed_message)
    return text, remaining


def _incoming_sources(nodes: dict[str, DraftNode], links: list[DraftLink]) -> dict[str, set[str]]:
    """Map each node id to the nodes with an edge into it."""
    incoming: dict[str, set[str]] = {key: set() for key in nodes}
    for edge in links:
        if edge.source in nodes and edge.target in nodes:
            incoming[edge.target].add(edge.source)
    return incoming


def _ancestors(incoming: dict[str, set[str]], key: str) -> set[str]:
    """Collect all transitive predecessors of `key` from an incoming-edge map."""
    seen: set[str] = set()
    pending = list(incoming.get(key, ()))
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(incoming[current] - seen)
    return seen


def _scope_ancestors(incoming: dict[str, set[str]], node: DraftNode) -> set[str]:
    """Collect producers visible to `node`, including nodes whose scope encloses it."""
    above = _ancestors(incoming, node.id)
    if node.parent:
        above |= _ancestors(incoming, node.parent)
        above.add(node.parent)
    return above


class DraftEditor:
    """One generation owns one draft. Failed calls never mutate the last accepted state."""

    def __init__(
        self,
        graph: DraftGraph,
        *,
        model: dict[str, Any],
        chat: bool,
        available: list[str],
        tool: Callable[[FragmentOperation], dict[str, Any]],
        defaults: Callable[[str], dict[str, Any]],
        schema: Callable[[str], type[BaseModel] | None],
    ):
        """Copy the supplied canvas and record pre-existing issues; reject duplicate identities."""
        self.nodes = {n.id: n.model_copy(deep=True) for n in graph.nodes}
        if len(self.nodes) != len(graph.nodes):
            raise EditError("Duplicate canvas IDs.")
        self.links = list(graph.links)
        self.aliases = {
            container_entry_alias(n.parent): n.id for n in graph.nodes if n.kind in ENTRY_TYPES and n.parent
        }
        self.model, self.chat, self.available = model, chat, available
        self.tool, self.defaults, self.schema = tool, defaults, schema
        self.placements: list[Placement] = []
        self.deleted: set[str] = set()
        self.created: set[str] = set()
        self.edited: set[str] = set()
        self.failures: set[str] = set()
        self.environment_variables: dict[str, DraftVariable] = {
            v.name: v.model_copy(deep=True) for v in graph.environment_variables
        }
        self.conversation_variables: dict[str, DraftVariable] = {
            v.name: v.model_copy(deep=True) for v in graph.conversation_variables
        }
        self.published_env_names: set[str] = set(self.environment_variables)
        self.published_conv_names: set[str] = set(self.conversation_variables)
        self.published = graph
        try:
            self.original = set(self._issues())
        except (TypeError, KeyError, AttributeError, IndexError, RecursionError) as exc:
            raise EditError("Malformed initial canvas data.") from exc

    def resolve(self, key: str) -> str:
        """Resolve a draft alias; preserve forward references until completion."""
        return self.aliases.get(key, key)

    def _node(self, key: str) -> DraftNode:
        """Return an existing node or reject the current operation without guessing its target."""
        node = self.nodes.get(self.resolve(key))
        if not node:
            raise EditError(f"Unknown node: {key[:128]}. Define it first.")
        return node

    def inspect(self, key: str, *, include_config: bool = False) -> dict[str, Any]:
        """Return a bounded structural view, optionally with secret-redacted editable settings."""
        node = self.nodes.get(self.resolve(key))
        if not node:
            return {"error": "Node unavailable in draft"}
        adjacent = [e.model_dump() for e in self.links if node.id in (e.source, e.target)]
        result: dict[str, Any] = {
            "node": {
                "id": node.id,
                "type": node.kind,
                "title": str(node.data.get("title") or ""),
                "parent": node.parent,
                "outputs": list(outputs(node))[:64],
                "handles": _handles(node)[:64],
                "references": references(node)[:REFERENCE_LIMIT],
            },
            **bounded("links", adjacent, LINK_LIMIT),
        }
        if include_config:
            result["config"] = sanitize_node_config(node.data)
        return result

    def search_nodes(self, query: str = "", node_type: str = "", offset: int = 0) -> dict[str, Any]:
        """Search nodes in the current draft by id, title, description or type without exposing secrets."""
        needle = query.strip().casefold()
        kind_filter = node_type.strip().casefold()
        matches = []
        for node in self.nodes.values():
            if kind_filter and node.kind.casefold() != kind_filter:
                continue
            title = str(node.data.get("title") or "")
            desc = str(node.data.get("desc") or "")
            haystack = f"{node.id} {title} {desc} {node.kind}".casefold()
            if needle and needle not in haystack:
                continue
            matches.append(
                {
                    "id": node.id,
                    "type": node.kind,
                    "title": title,
                    "parent": node.parent,
                    "outputs": list(outputs(node))[:SUMMARY_OUTPUT_LIMIT],
                    "handles": _handles(node)[:SUMMARY_OUTPUT_LIMIT],
                }
            )
        return paginate("nodes", matches, offset, NODE_PAGE_SIZE)

    def available_variables(self, node_id: str = "", parent: str = "") -> dict[str, Any]:
        """List variables and their known types readable at a target node or container scope."""
        incoming = _incoming_sources(self.nodes, self.links)
        scope_parent = ""
        if node_id:
            target = self.nodes.get(self.resolve(node_id))
            if not target:
                return {"error": "Node unavailable in draft"}
            scope_parent = target.parent
            above = _scope_ancestors(incoming, target)
        elif parent:
            container = self.nodes.get(self.resolve(parent))
            if not container or container.kind not in CONTAINER_TYPES:
                return {"error": "Container unavailable in draft"}
            scope_parent = container.id
            above = (
                _ancestors(incoming, container.id)
                | {container.id}
                | {n.id for n in self.nodes.values() if n.parent == container.id and n.kind not in ENTRY_TYPES}
            )
        else:
            above = {n.id for n in self.nodes.values() if not n.parent}

        variables: list[dict[str, Any]] = []
        if self.chat:
            variables.append({"selector": [SYS, SYS_QUERY], "type": SegmentType.STRING, "source_type": SYS})
            for var in self.conversation_variables.values():
                variables.append(
                    {"selector": [CONVERSATION, var.name], "type": var.value_type, "source_type": CONVERSATION}
                )
        for var in self.environment_variables.values():
            variables.append({"selector": [ENV, var.name], "type": var.value_type, "source_type": ENV})

        if scope_parent and scope_parent in self.nodes:
            container = self.nodes[scope_parent]
            if container.kind == BuiltinNodeTypes.ITERATION:
                variables.extend(
                    (
                        {
                            "selector": [container.id, ITERATION_ITEM],
                            "type": "any",
                            "source_type": container.kind,
                        },
                        {
                            "selector": [container.id, ITERATION_INDEX],
                            "type": SegmentType.NUMBER,
                            "source_type": container.kind,
                        },
                    )
                )
            elif container.kind in {BuiltinNodeTypes.LOOP, AGENT_LOOP}:
                for name, var_type in outputs(container).items():
                    variables.append(
                        {
                            "selector": [container.id, name],
                            "type": var_type or "unknown",
                            "source_type": container.kind,
                        }
                    )

        for producer_id in sorted(above):
            producer = self.nodes.get(producer_id)
            if not producer or producer.id == scope_parent or producer.kind in ENTRY_TYPES:
                continue
            for out_name, out_type in outputs(producer).items():
                variables.append(
                    {
                        "selector": [producer.id, out_name],
                        "type": out_type or "unknown",
                        "source_type": producer.kind,
                        "source_title": str(producer.data.get("title") or ""),
                    }
                )
                if out_name == STRUCTURED_OUTPUT and producer.kind == BuiltinNodeTypes.LLM:
                    for field_name, field_schema in _structured_output_properties(producer.data).items():
                        field_type = (
                            field_schema.get("type", "unknown") if isinstance(field_schema, dict) else "unknown"
                        )
                        variables.append(
                            {
                                "selector": [producer.id, STRUCTURED_OUTPUT, str(field_name)],
                                "type": str(field_type),
                                "source_type": producer.kind,
                                "source_title": str(producer.data.get("title") or ""),
                            }
                        )
        return bounded("variables", variables, VARIABLE_LIMIT)

    def find(self, key: str, output: str) -> dict[str, Any]:
        """List matching current consumers, including unresolved references to removed nodes."""
        producer = self.resolve(key)
        matches = [
            {"consumer": n.id, "selector": path}
            for n in self.nodes.values()
            for path in references(n)
            if path[0] == producer and (not output or path[1] == output)
        ]
        return bounded("matches", matches, REFERENCE_LIMIT)

    def apply(self, operations: list[FragmentOperation]) -> None:
        """Apply a resolved group on copies; swap only on success. Forward links may remain incomplete."""
        candidate = copy(self)
        candidate.nodes = deepcopy(self.nodes)
        candidate.links = self.links.copy()
        candidate.aliases = self.aliases.copy()
        candidate.placements = self.placements.copy()
        candidate.deleted = self.deleted.copy()
        candidate.created = self.created.copy()
        candidate.edited = self.edited.copy()
        candidate.failures = self.failures.copy()
        candidate.environment_variables = deepcopy(self.environment_variables)
        candidate.conversation_variables = deepcopy(self.conversation_variables)
        try:
            deleting = {self.resolve(op.id) for op in operations if op.kind == OperationKind.DELETE}
            for op in operations:
                if op.kind in CREATE_KINDS:
                    candidate._create(op)
            for op in operations:
                node = candidate.nodes.get(candidate.resolve(op.id))
                redundant = (
                    op.kind == OperationKind.DELETE and node and node.parent in deleting and node.kind in ENTRY_TYPES
                )
                if op.kind not in CREATE_KINDS and not redundant:
                    candidate._edit(op)
            candidate._normalize()
            if len(candidate.nodes) > DRAFT_NODE_LIMIT or len(candidate.links) > DRAFT_LINK_LIMIT:
                raise EditError("Draft exceeds the editor size limit.")
        except (TypeError, KeyError, IndexError, AttributeError, ValidationError) as exc:
            raise EditError("Invalid node settings. Inspect the node schema and correct the group.") from exc
        self.__dict__.update(candidate.__dict__)

    def _create(self, op: FragmentOperation) -> None:
        """Allocate stable canvas IDs and native settings on the tentative draft only."""
        raw_kind = (
            op.node_type
            if op.kind == OperationKind.NODE
            else BuiltinNodeTypes.CODE
            if op.kind == OperationKind.FAIL
            else op.kind
        )
        kind = native_node_type(raw_kind)
        if op.id in self.nodes:
            existing = self.nodes[op.id]
            raise EditError(
                f'Duplicate or reserved node alias: {op.id} already exists (type="{existing.kind}"). '
                f'Do not repeat accepted creations; use kind="update" with node_type="{existing.kind}" '
                "to edit it in place, or choose a fresh alias for a new node."
            )
        if op.id in self.aliases or op.id in SELECTOR_ROOTS or op.id in self.deleted:
            raise EditError(f'Duplicate or reserved node alias: {op.id}. Choose a fresh alias or use kind="update".')
        if self.available and raw_kind not in self.available and kind not in self.available:
            raise EditError(f"Unavailable node type: {raw_kind}")
        if kind in ENTRY_TYPES | {START_PLACEHOLDER}:
            raise EditError(f"Unavailable node type: {raw_kind}")
        if kind == (BuiltinNodeTypes.END if self.chat else BuiltinNodeTypes.ANSWER):
            raise EditError("Incompatible output node for this editor.")
        if kind == BuiltinNodeTypes.START and any(n.kind in START_TYPES for n in self.nodes.values()):
            raise EditError("Reuse the existing entry with input.")
        parent = self._node(op.parent) if op.parent else None
        if parent and (
            parent.kind not in CONTAINER_TYPES
            or kind in CONTAINER_TYPES | {BuiltinNodeTypes.START, BuiltinNodeTypes.END}
            or is_trigger(kind)
        ):
            raise EditError("Invalid container or child type.")
        if kind == BuiltinNodeTypes.LOOP_END and (not parent or parent.kind != BuiltinNodeTypes.LOOP):
            raise EditError("Loop end requires a loop parent.")
        if kind == AGENT_LOOP_END and (not parent or parent.kind != AGENT_LOOP):
            raise EditError("Agent loop end requires an agent-loop parent.")
        key = str(uuid4())
        self.aliases[op.id] = key
        self.created.add(key)
        data = deepcopy(self.defaults(kind)) if op.kind == OperationKind.NODE else {}
        data.update(type=kind, title=op.title or op.tool or kind.upper(), desc="")
        if raw_kind != kind:
            data["version"] = V2_VERSION
        if kind in MODEL_NODE_TYPES:
            data["model"] = deepcopy(self.model)
        if kind == BuiltinNodeTypes.LLM:
            data["context"] = {"enabled": False, "variable_selector": []}
            if parent and parent.kind == AGENT_LOOP:
                data.setdefault("use_loop_context", True)
                data.setdefault("use_loop_tools", True)
                data.setdefault(
                    "prompt_template",
                    [{"role": "user", "text": "{{#sys.query#}}"}] if self.chat else [],
                )
        if kind == BuiltinNodeTypes.LOOP:
            data.update(loop_count=10, break_conditions=[], logical_operator="and", loop_variables=[])
        if kind == AGENT_LOOP:
            data.update(
                max_steps=15,
                system_prompt="You are a helpful AI assistant. Use tools when needed to answer accurately.",
                tools=[],
                sandbox={
                    "enabled": True,
                    "mode": "persistent" if self.chat else "ephemeral",
                    "idle_hibernate_seconds": 300,
                    "command_timeout_seconds": 60,
                    "requires_approval": False,
                },
                skills=[],
                persist_in_conversation=self.chat,
                context_id="default",
                break_conditions=[],
                logical_operator="and",
                output_selector=None,
                cache_control_enabled=True,
                max_context_tokens=128000,
            )
        if kind == INTENT_EXECUTOR:
            data.setdefault("use_enclosing_toolset", True)
            data.setdefault("tools", [])
            data.setdefault("execution_mode", "execute")
            data.setdefault("rejection_reason_template", "Tool execution was rejected by user.")
            data.setdefault("error_policy", "return_to_model")
            data.setdefault("max_output_chars", 16000)
            data.setdefault("auto_append_context", True)
        if parent and parent.kind == AGENT_LOOP:
            data["container_id"] = parent.id
        if kind in CONTAINER_TYPES:
            alias = container_entry_alias(op.id)
            entry = f"{key}start"
            if alias in self.nodes or alias in self.aliases:
                raise EditError("Duplicate entry alias.")
            data["start_node_id"] = entry
            self.aliases[alias] = entry
            entry_data: dict[str, Any] = {"type": CONTAINER_ENTRY_TYPES[kind], "title": "", "desc": ""}
            if kind == AGENT_LOOP:
                entry_data["container_id"] = key
            self.nodes[entry] = DraftNode(
                id=entry,
                parent=key,
                data=entry_data,
            )
            self.created.add(entry)
        if op.kind == OperationKind.NODE:
            _check_keys(op.config)
            _merge(data, op.config)
        else:
            data.update(self._shorthand(op))
        self.nodes[key] = DraftNode(id=key, parent=parent.id if parent else "", data=data)
        self.placements.append(Placement(id=key, target=self.resolve(op.target), dx=op.dx, dy=op.dy))

    def _shorthand(self, op: FragmentOperation) -> dict[str, Any]:
        """Convert built-in editing calls to native node settings; never execute generated code."""
        values: dict[str, str] = {}
        selectors: dict[str, list[str]] = {}
        variables = []
        for item in op.inputs:
            exact_token = _TOKEN.fullmatch(item.value.strip()) if not item.source and item.value else None
            if (
                not item.name
                or item.name in values
                or ("{{" in item.value and exact_token is None)
                or (item.source and item.value)
            ):
                raise EditError("Use distinct input names and either a literal or a selector.")
            if item.source or exact_token is not None:
                path = exact_token[1].split(".") if exact_token else [item.source, *item.output.split(".")]
                if not is_valid_selector(path):
                    raise EditError("Use source=node and output=field or structured_output.field.")
                variables.append({"variable": item.name, "value_selector": path})
                selectors[item.name] = path
                values[item.name] = format_token(path)
            else:
                values[item.name] = item.value
        fields = {f.name: {"type": f.type} for f in op.fields}
        if len(fields) != len(op.fields) or "__proto__" in fields:
            raise EditError("Duplicate or reserved output field.")
        if op.kind == OperationKind.LLM:
            if any(f.type not in _SCALAR_LLM_FIELD_TYPES for f in op.fields):
                raise EditError("LLM fields must be scalar.")
            text, remaining = _substitute_prompt_bindings(op.prompt, values, "Malformed prompt selector.")
            lines = [text, *(f"{k}: {v}" for k, v in remaining.items())]
            text = "\n".join(line for line in lines if line)
            selection = op.config.get("model", {})
            if not isinstance(selection, dict):
                raise EditError("Expected a model selection.")
            data: dict[str, Any] = {
                "model": {**self.model, **selection},
                "prompt_template": [{"role": "user", "text": text}],
                STRUCTURED_OUTPUT_ENABLED: bool(fields),
            }
            if fields:
                data[STRUCTURED_OUTPUT] = {
                    "schema": {
                        "type": "object",
                        "properties": fields,
                        "required": list(fields),
                        "additionalProperties": False,
                    }
                }
            return data
        if op.kind == OperationKind.TOOL:
            data = self.tool(op)
            params = data["tool_parameters"]
            configs = data.setdefault("tool_configurations", {})
            schemas = {
                str(p["name"]): p
                for p in data.get("paramSchemas") or []
                if isinstance(p, dict) and isinstance(p.get("name"), str)
            }
            for name, value in values.items():
                schema = schemas.get(name, {})
                ptype = str(schema.get("type") or CommonParameterType.STRING)
                pform = str(schema.get("form") or (TOOL_PARAM_FORM_LLM if name in params else ""))
                if ptype == SECRET_INPUT_TYPE:
                    raise EditError("Cannot set secret tool parameters.")
                if name in params:
                    if name in selectors:
                        if ptype in {CommonParameterType.STRING, CommonParameterType.SELECT}:
                            params[name] = {"type": ToolInputType.MIXED, "value": value}
                        else:
                            params[name] = {"type": ToolInputType.VARIABLE, "value": selectors[name]}
                    elif ptype in {CommonParameterType.NUMBER, CommonParameterType.BOOLEAN}:
                        params[name] = {
                            "type": ToolInputType.CONSTANT,
                            "value": _coerce_tool_literal(ptype, value),
                        }
                    elif ptype == CommonParameterType.SELECT:
                        params[name] = {"type": ToolInputType.CONSTANT, "value": value}
                    else:
                        params[name] = {"type": ToolInputType.MIXED, "value": value}
                elif pform == TOOL_PARAM_FORM_FORM:
                    if name in selectors:
                        raise EditError(f"Tool configuration '{name}' requires a literal value.")
                    configs[name] = {"type": ToolInputType.CONSTANT, "value": _coerce_tool_literal(ptype, value)}
                else:
                    raise EditError("Tool input must be a declared non-secret tool parameter.")
            data["tool_parameters"] = {k: v for k, v in params.items() if v is not None}
            return data
        if op.kind == OperationKind.FAIL:
            self.failures.add(self.resolve(op.id))
            return {
                "code_language": "python3",
                "variables": [],
                "outputs": {"result": {"type": SegmentType.STRING, "children": None}},
                "code": f"def main():\n    raise ValueError({json.dumps(op.prompt or 'Rejected')})",
            }
        if op.kind == OperationKind.ANSWER:
            if op.prompt:
                text, remaining = _substitute_prompt_bindings(op.prompt, values, "Malformed answer selector.")
                parts = [text, *remaining.values()]
                answer_text = "\n".join(part for part in parts if part)
            else:
                answer_text = "\n".join(v for v in values.values() if v)
            if not answer_text:
                raise EditError("Answer output requires a binding or prompt text.")
            return {"answer": answer_text}
        if len(values) != len(variables):
            literal_names = ", ".join(k for k in values if k not in selectors)
            raise EditError(
                f"Use variable bindings (source + output) instead of literals for {op.kind} inputs: {literal_names}. "
                "Put constant strings inside code or a template-transform node."
            )
        if op.kind == OperationKind.CODE:
            return {
                "variables": variables,
                "code_language": "python3",
                "code": op.code,
                "outputs": {k: {**v, "children": None} for k, v in fields.items()},
            }
        if not variables:
            raise EditError(
                "End output requires a binding in inputs, "
                'e.g. [{"name":"result","source":"<node_id>","output":"text"}].'
            )
        return {"outputs": variables}

    def _edit(self, op: FragmentOperation) -> None:
        """Apply one non-creation call to a tentative graph or reject the whole group."""
        key = self.resolve(op.id)
        target = self.resolve(op.target)
        if op.kind == OperationKind.BIND_ALIAS:
            if op.id in self.nodes or op.id in self.aliases or op.id in GLOBAL_ROOTS or op.id in self.deleted:
                raise EditError("Alias must be fresh and target an existing node.")
            if target not in self.nodes:
                raise EditError("Alias must be fresh and target an existing node.")
            self.aliases[op.id] = target
            return
        if op.kind in {OperationKind.LINK, OperationKind.UNLINK}:
            handle = op.handle or DEFAULT_HANDLE
            if handle == CONTAINER_START_HANDLE and key in self.nodes and self.nodes[key].kind in CONTAINER_TYPES:
                key, handle = self.nodes[key].data["start_node_id"], DEFAULT_HANDLE
            link = DraftLink(source=key, target=target, handle=handle)
            if op.kind == OperationKind.UNLINK:
                if link in self.links:
                    self.links.remove(link)
                elif not {key, target}.intersection(self.deleted):
                    raise EditError("Cannot unlink a missing connection.")
            else:
                if key in self.nodes and target in self.nodes:
                    source, dest = self.nodes[key], self.nodes[target]
                    if (
                        source.parent
                        and not dest.parent
                        and (
                            (source.kind in ENTRY_TYPES and dest.id in self.created)
                            or self.resolve(op.parent) == source.parent
                        )
                    ):
                        self._move(dest, self._node(source.parent))
                    if op.config.get("collect_via"):
                        self._collect(dest, self._node(str(op.config["collect_via"])))
                if link not in self.links:
                    self.links.append(link)
            return
        if op.kind == OperationKind.ADD_VARIABLE:
            self._add_variable(op)
            return
        if op.kind == OperationKind.DELETE and key in self.deleted:
            return
        node = self._node(key)
        if op.kind == OperationKind.DELETE:
            if node.protected or node.kind in ENTRY_TYPES | START_TYPES:
                raise EditError("Cannot delete a protected entry independently. Keep it when editing its container.")
            removed = {key} | {n.id for n in self.nodes.values() if n.parent == key}
            self.deleted.update(removed)
            for item in removed:
                del self.nodes[item]
            self.links = [e for e in self.links if e.source not in removed and e.target not in removed]
        elif op.kind == OperationKind.MOVE:
            if target:
                self._node(target)
            self.placements.append(Placement(id=key, target=target, dx=op.dx, dy=op.dy))
        elif op.kind == OperationKind.MOVE_TO_CONTAINER:
            self._move(node, self._node(op.parent))
        elif op.kind == OperationKind.INPUT:
            if node.kind not in START_TYPES:
                raise EditError("Input requires the existing Start.")
            node.data["type"] = BuiltinNodeTypes.START
            for field in op.fields:
                var_type = START_VARIABLE_TYPES.get(field.type)
                if var_type is None or field.name in outputs(node):
                    raise EditError("Start inputs must be new string, number, integer, boolean or object fields.")
                entry: dict[str, Any] = {
                    "variable": field.name,
                    "label": field.name,
                    "type": var_type,
                    "required": True,
                    "options": [],
                }
                if var_type == VariableEntityType.PARAGRAPH:
                    entry["max_length"] = 4096
                node.data.setdefault("variables", []).append(entry)
        elif op.kind == OperationKind.UPDATE:
            if node.kind != native_node_type(op.node_type):
                raise EditError("Update target type mismatch.")
            _check_keys(op.config)
            _merge(node.data, op.config)
            if op.title:
                node.data["title"] = op.title
            self.edited.add(key)
        elif op.kind == OperationKind.REPLACE_VARIABLE_REFERENCE:
            old, new = op.config["old"], op.config["new"]
            if not isinstance(old, list) or not isinstance(new, list):
                raise EditError("Expected two variable selectors.")
            self._replace(node, old.copy(), new.copy())
        else:
            raise EditError("Unsupported edit.")

    def _add_variable(self, op: FragmentOperation) -> None:
        """Append a loop, conversation or non-secret environment variable without overwriting existing ones."""
        cfg = op.config
        _check_keys(cfg)
        scope = cfg.get("scope")
        name = cfg.get("name")
        value_type = cfg.get("value_type")
        value = cfg.get("value")
        value_source = cfg.get("value_source", VariableValueSource.CONSTANT)
        description = cfg.get("description", "")
        if not isinstance(name, str) or not VARIABLE_NAME.fullmatch(name):
            raise EditError("Variable name must start with a letter or underscore and use letters, digits or _.")
        if not isinstance(description, str) or len(description) > 255:
            raise EditError("Variable description must be a string up to 255 characters.")
        if not isinstance(scope, str) or not isinstance(value_type, str) or not isinstance(value_source, str):
            raise EditError("Variable scope, value_type and value_source must be strings.")
        if issue := variable_declaration_issue(scope, value_type, value_source, op.id):
            raise EditError(_VARIABLE_ISSUE_MESSAGES[issue])
        if scope == VariableScope.ENVIRONMENT:
            if name in self.environment_variables:
                raise EditError(f"Environment variable already exists: {name}")
            coerced = _coerce_variable_value(value_type, value)
            self.environment_variables[name] = DraftVariable(
                id=str(uuid4()), name=name, value_type=value_type, value=coerced, description=description
            )
            return
        if scope == VariableScope.CONVERSATION:
            if not self.chat:
                raise EditError("Conversation variables require Chatflow.")
            if value_type not in VARIABLE_TYPES:
                raise EditError("Unsupported conversation variable type.")
            if name in self.conversation_variables:
                raise EditError(f"Conversation variable already exists: {name}")
            coerced = _coerce_variable_value(value_type, value)
            self.conversation_variables[name] = DraftVariable(
                id=str(uuid4()), name=name, value_type=value_type, value=coerced, description=description
            )
            return
        if scope == VariableScope.LOOP:
            node = self._node(op.id)
            if node.kind != BuiltinNodeTypes.LOOP:
                raise EditError("Loop variables require a loop container.")
            if value_type not in VARIABLE_TYPES:
                raise EditError("Unsupported loop variable type.")
            existing = node.data.setdefault("loop_variables", [])
            if not isinstance(existing, list):
                raise EditError("Malformed loop variables list.")
            if any(isinstance(v, dict) and v.get("label") == name for v in existing):
                raise EditError(f"Loop variable already exists: {name}")
            if value_source == VariableValueSource.VARIABLE:
                if (
                    not isinstance(value, list)
                    or not 2 <= len(value) <= MAX_SELECTOR_LENGTH
                    or not all(isinstance(part, str) and part for part in value)
                ):
                    raise EditError("Variable-initialized loop variables require a [node, output] selector.")
                coerced = [self.resolve(value[0]), *value[1:]]
            elif value_source == VariableValueSource.CONSTANT:
                coerced = _coerce_variable_value(value_type, value)
            else:
                raise EditError("Loop variable value_source must be constant or variable.")
            existing.append(
                {
                    "id": str(uuid4()),
                    "label": name,
                    "var_type": value_type,
                    "value_type": value_source,
                    "value": coerced,
                }
            )
            self.edited.add(node.id)
            return
        raise EditError("Variable scope must be loop, conversation or environment.")

    def _replace(self, node: DraftNode, old: list[str], new: list[str]) -> None:
        """Replace exact reads only. Assignment write destinations are immutable here."""
        old[0], new[0] = self.resolve(old[0]), self.resolve(new[0])
        before = node.data
        updated = _selectors(before, lambda path: new if [self.resolve(path[0]), *path[1:]] == old else path)
        if node.kind == BuiltinNodeTypes.VARIABLE_ASSIGNER:
            for orig, item in zip(before["items"], updated["items"], strict=True):
                item["variable_selector"] = orig["variable_selector"]
        if updated == before:
            raise EditError("Consumer does not read that selector.")
        node.data = updated

    def _move(self, node: DraftNode, parent: DraftNode) -> None:
        """Move an isolated ordinary root step only; never discard existing paths."""
        if (
            parent.kind not in CONTAINER_TYPES
            or node.parent
            or node.protected
            or node.kind
            in CONTAINER_TYPES
            | ENTRY_TYPES
            | {
                BuiltinNodeTypes.START,
                START_PLACEHOLDER,
                BuiltinNodeTypes.END,
                BuiltinNodeTypes.ANSWER,
                BuiltinNodeTypes.LOOP_END,
                AGENT_LOOP_END,
            }
            or is_trigger(node.kind)
            or any(node.id in (e.source, e.target) for e in self.links)
        ):
            raise EditError("Only an isolated root step can move into a container. Unlink first.")
        node.parent = parent.id

    def _collect(self, node: DraftNode, collector: DraftNode) -> None:
        """Route external LLM reads through the specified loop append assignment or reject ambiguity."""
        parent = self._node(node.parent)
        matches = [
            i
            for i in collector.data.get("items", [])
            if i.get("operation") == ASSIGNER_APPEND
            and i.get("value") == [node.id, DEFAULT_LLM_OUTPUT]
            and i.get("input_type") == VARIABLE_INPUT_TYPE
        ]
        if (
            node.kind != BuiltinNodeTypes.TOOL
            or parent.kind != BuiltinNodeTypes.LOOP
            or collector.kind != BuiltinNodeTypes.VARIABLE_ASSIGNER
            or collector.parent != parent.id
            or len(matches) != 1
        ):
            raise EditError("Expected a matching loop append assignment.")
        dest = matches[0]["variable_selector"]
        if dest[0] != parent.id or outputs(parent).get(dest[1]) != SegmentType.ARRAY_STRING:
            raise EditError("Expected a loop array of strings.")
        for consumer in self.nodes.values():
            if (
                consumer.kind == BuiltinNodeTypes.LLM
                and not consumer.parent
                and [node.id, DEFAULT_LLM_OUTPUT] in references(consumer)
            ):
                self._replace(consumer, [node.id, DEFAULT_LLM_OUTPUT], dest.copy())

    def _normalize(self) -> None:
        """Resolve newly defined aliases, deduplicate links and infer iteration types on tentative data."""
        self.links = list(
            dict.fromkeys(
                DraftLink(source=self.resolve(e.source), target=self.resolve(e.target), handle=e.handle)
                for e in self.links
            )
        )

        def _normalize_selector(path: list[str]) -> list[str]:
            owner = self.resolve(path[0])
            rest = path[1:]
            producer = self.nodes.get(owner)
            if producer is not None and rest:
                if (
                    producer.kind == BuiltinNodeTypes.LLM
                    and llm_has_structured_output(producer.data)
                    and rest[0] not in LLM_BUILTIN_OUTPUTS
                    and rest[0] in _structured_output_properties(producer.data)
                ):
                    return [owner, STRUCTURED_OUTPUT, *rest]
                primary = _PRIMARY_OUTPUTS.get(producer.kind)
                if primary and rest == [DEFAULT_LLM_OUTPUT] and primary in outputs(producer):
                    return [owner, primary]
            return [owner, *rest]

        for key in self.created | self.edited:
            if key in self.nodes and self.nodes[key].kind == BuiltinNodeTypes.LLM:
                normalize_llm_structured_output_flags(self.nodes[key].data)
        for key in self.created | self.edited:
            if key in self.nodes:
                node = self.nodes[key]
                node.data = _selectors(node.data, _normalize_selector)
        for node in self.nodes.values():
            if node.kind == BuiltinNodeTypes.ITERATION and node.id in self.created | self.edited:
                for name, field in [("iterator_selector", "iterator_input_type"), ("output_selector", "output_type")]:
                    path = node.data.get(name)
                    if path and len(path) >= 2 and path[0] in self.nodes:
                        kind = selector_type(self.nodes[path[0]], path)
                        if kind and not (name == "iterator_selector" and kind == "any"):
                            node.data[field] = (
                                kind if name == "iterator_selector" or kind.startswith("array") else f"array[{kind}]"
                            )

    def _route_issue(self, edge: DraftLink) -> str:
        """Return a structural route error or an empty string; never modify the working graph."""
        source, target = self.nodes.get(edge.source), self.nodes.get(edge.target)
        if not source or not target:
            return f"Unknown node or alias: {edge.source if not source else edge.target}. Create it or bind_alias."
        handles = _handles(source) or [DEFAULT_HANDLE]
        if (
            source.parent != target.parent
            or target.kind in ENTRY_TYPES | {BuiltinNodeTypes.START}
            or is_trigger(target.kind)
            or source.kind in {BuiltinNodeTypes.END, BuiltinNodeTypes.LOOP_END, AGENT_LOOP_END}
            or source.id in self.failures
            or edge.handle not in handles
        ):
            return (
                f"Invalid route {source.id} ({edge.handle}, {source.parent or 'root'}) -> "
                f"{target.id} ({target.parent or 'root'}); check scope and branch."
            )
        return ""

    def _issues(self) -> Iterator[str]:
        """Yield structural and schema diagnostics without running nodes or disclosing literal settings."""
        incoming = _incoming_sources(self.nodes, self.links)
        for edge in self.links:
            if issue := self._route_issue(edge):
                yield issue

        roots = {n.id for n in self.nodes.values() if n.kind == BuiltinNodeTypes.START or is_trigger(n.kind)}
        terminal = BuiltinNodeTypes.ANSWER if self.chat else BuiltinNodeTypes.END
        cleared_to_roots = bool(self.deleted) and len(self.nodes) == len(roots)
        if roots and not cleared_to_roots and not any(n.kind == terminal for n in self.nodes.values()):
            yield f"Missing {terminal} output."
        if len(roots) > 1 and any(self.nodes[k].kind == BuiltinNodeTypes.START for k in roots):
            yield "Start cannot coexist with another Start or trigger."
        if not roots and self.created.intersection(self.nodes):
            yield "A workflow requires an entry. Use input on the Start placeholder or create a trigger."
        outgoing: dict[str, list[DraftLink]] = {k: [] for k in self.nodes}
        for edge in self.links:
            if edge.source in outgoing:
                outgoing[edge.source].append(edge)
        seen_end_outputs: dict[str, str] = {}
        for key, node in self.nodes.items():
            above = _ancestors(incoming, key)
            if key in above:
                yield f"Cycle through {key}. Unlink the back edge."
            if node.parent:
                parent = self.nodes.get(node.parent)
                if not parent or parent.kind not in CONTAINER_TYPES:
                    yield f"Invalid parent for {key}."
                elif node.kind not in ENTRY_TYPES and parent.data.get("start_node_id") not in above:
                    yield f"{key} is unreachable from {node.parent}.start."
                above |= _ancestors(incoming, node.parent)
                above.add(node.parent)
            elif roots and key not in roots and not above.intersection(roots):
                yield f"{key} is unreachable from Start."
            if node.kind in CONTAINER_TYPES:
                entry = self.nodes.get(node.data.get("start_node_id", ""))
                if not entry or entry.parent != key or entry.kind != CONTAINER_ENTRY_TYPES[node.kind]:
                    yield f"Invalid automatic entry for {key}."
                elif not outgoing[entry.id]:
                    yield f"{key}: connect the automatic entry to the first child."
            if node.kind in BRANCH_TYPES | HUMAN_INPUT_TYPES:
                handles = _handles(node)
                if node.kind in BRANCH_TYPES and (not handles or not all(handles) or len(handles) != len(set(handles))):
                    yield f"{key}: missing or duplicate branch handles."
                connected_handles = {e.handle for e in outgoing[key]}
                for handle in handles:
                    if handle and handle not in connected_handles:
                        yield f"{key}: branch '{handle}' has no outgoing connection."
                if node.kind in BRANCH_TYPES:
                    for route in outgoing[key]:
                        if route.target in self.failures:
                            if not any(
                                e.handle != route.handle and e.target not in self.failures for e in outgoing[key]
                            ):
                                yield f"{key}: failure requires a separate success branch."
                            if any(e.handle == route.handle and e.target != route.target for e in outgoing[key]):
                                yield f"{key}: failure branch also reaches success."
                            if any(
                                e.target == other.target
                                for prev in incoming[key]
                                for e in outgoing[prev]
                                for other in outgoing[key]
                            ):
                                yield f"{key}: connection bypasses the decision."
            elif node.data.get("error_strategy") == FAIL_BRANCH:
                if not any(e.handle == FAIL_BRANCH for e in outgoing[key]):
                    yield f"{key}: branch '{FAIL_BRANCH}' has no outgoing connection."
            if node.kind == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL and not node.data.get("dataset_ids"):
                yield f"{key}: select at least one knowledge base in dataset_ids (use search_knowledge_bases)."
            if node.kind == BuiltinNodeTypes.END:
                if not node.data.get("outputs"):
                    yield f"{key}: bind at least one output."
                for out in node.data.get("outputs") or []:
                    var_name = str(out.get("variable") or "") if isinstance(out, dict) else ""
                    if var_name:
                        if var_name in seen_end_outputs:
                            yield (
                                f"{key}: duplicate End output variable '{var_name}'. "
                                f'Use kind="update" with node_type="end" and id="{key}" to rename it in config.outputs.'
                            )
                        else:
                            seen_end_outputs[var_name] = key
            if node.kind == BuiltinNodeTypes.ANSWER and not node.data.get("answer"):
                yield f"{key}: configure the reply."
            if node.kind == BuiltinNodeTypes.ITERATION and (
                not node.data.get("iterator_selector") or not node.data.get("output_selector")
            ):
                yield f"{key}: supply both iteration selectors."
            if node.kind == BuiltinNodeTypes.LOOP and not node.data.get("loop_count"):
                yield f"{key}: supply a bounded loop count."
            if node.kind == AGENT_LOOP and not node.data.get("max_steps"):
                yield f"{key}: supply a positive max_steps limit."
            if node.kind == BuiltinNodeTypes.TOOL and key in self.created:
                parameters = node.data.get("tool_parameters") or {}
                for parameter in node.data.get("paramSchemas") or []:
                    if (
                        parameter.get("required")
                        and parameter.get("form") == TOOL_PARAM_FORM_LLM
                        and parameter["name"] not in parameters
                    ):
                        yield f"{key}: missing tool input {parameter['name']}."
            if key in self.created | self.edited and node.kind not in ENTRY_TYPES:
                model = self.schema(node.kind)
                if model:
                    try:
                        model.model_validate(node.data)
                    except ValidationError as exc:
                        for issue in exc.errors(include_input=False, include_context=False)[:3]:
                            location = ".".join(map(str, issue["loc"]))
                            yield f"{key} ({node.kind}): {location} {issue['type']}. Use update."
            if node.kind == BuiltinNodeTypes.VARIABLE_ASSIGNER:
                for item in node.data.get("items") or []:
                    dest = item.get("variable_selector") or []
                    parent = self.nodes.get(node.parent)
                    if len(dest) != 2 or not dest[1]:
                        yield f"{key}: expected a writable [node, variable] destination."
                    elif dest[0] == CONVERSATION and self.chat:
                        if dest[1] not in self.conversation_variables:
                            yield f"{key}: assignment target {'.'.join(dest)} is not a declared conversation variable."
                    elif (
                        not parent
                        or parent.kind != BuiltinNodeTypes.LOOP
                        or dest[0] != parent.id
                        or dest[1] not in outputs(parent)
                    ):
                        yield f"{key}: assignment target {'.'.join(dest)} is not a declared variable of this loop."
            for path, local_read in _reads(node, self.nodes):
                owner, field = path[:2]
                producer = self.nodes.get(owner)
                if owner in SELECTOR_ROOTS:
                    if owner == SYS and field == SYS_QUERY and not self.chat:
                        yield f"{key}: sys.query requires Chatflow."
                    elif owner == CONVERSATION and not self.chat:
                        yield f"{key}: conversation variables require Chatflow."
                    elif owner == CONVERSATION and field not in self.conversation_variables:
                        yield f"{key}: unknown conversation variable conversation.{field}."
                    elif owner == ENV and field not in self.environment_variables:
                        yield f"{key}: unknown environment variable env.{field}."
                elif not producer:
                    yield f"{key} reads missing {'.'.join(path)}. Replace the reference or clarify."
                else:
                    collected = node.kind == BuiltinNodeTypes.ITERATION and path == node.data.get("output_selector")
                    if (collected and producer.parent != key) or (
                        not collected and not local_read and owner not in above
                    ):
                        yield f"{key} cannot read {'.'.join(path)} in this scope or path."
                    names = outputs(producer)
                    if node.kind == BuiltinNodeTypes.VARIABLE_ASSIGNER:
                        for item in node.data.get("items") or []:
                            dest = item.get("variable_selector") or []
                            if (
                                item.get("operation") == ASSIGNER_APPEND
                                and item.get("input_type") == VARIABLE_INPUT_TYPE
                                and item.get("value") == path
                                and len(dest) == 2
                                and (dest[0] in self.nodes or dest[0] == CONVERSATION)
                            ):
                                expected = (
                                    outputs(self.nodes[dest[0]]).get(dest[1], "")
                                    if dest[0] in self.nodes
                                    else self.conversation_variables[dest[1]].value_type
                                    if dest[1] in self.conversation_variables
                                    else ""
                                )
                                actual = names.get(field)
                                if expected and actual and len(path) == 2 and expected != f"array[{actual}]":
                                    yield f"{key}: cannot append {actual} to {expected}."
                    local = (
                        producer.kind == BuiltinNodeTypes.ITERATION
                        and node.parent == owner
                        and field in {ITERATION_ITEM, ITERATION_INDEX}
                    )
                    if (
                        not local
                        and field not in names
                        and (
                            names
                            or producer.kind
                            in {
                                BuiltinNodeTypes.START,
                                BuiltinNodeTypes.LLM,
                                BuiltinNodeTypes.CODE,
                                BuiltinNodeTypes.LOOP,
                                BuiltinNodeTypes.ITERATION,
                                AGENT_LOOP,
                                INTENT_EXECUTOR,
                            }
                        )
                    ):
                        available = f" Available outputs on {owner}: {', '.join(sorted(names))}." if names else ""
                        yield f"{key}: unknown output {'.'.join(path)}.{available}"
                    if field == STRUCTURED_OUTPUT and producer.kind == BuiltinNodeTypes.LLM:
                        schema = (producer.data.get(STRUCTURED_OUTPUT) or {}).get("schema", {})
                        for part in path[2:]:
                            schema = schema.get("properties", {}).get(part, {})
                        if not schema:
                            yield f"{key}: undeclared structured field {'.'.join(path)}."
                    if node.kind == BuiltinNodeTypes.ITERATION and path == node.data.get("iterator_selector"):
                        input_type = selector_type(producer, path)
                        if input_type and input_type != "any" and not input_type.startswith("array"):
                            yield f"{key}: iterator input must be an array."

    def issues(self) -> list[str]:
        """Report new problems only, so unrelated unfinished work never blocks a local edit."""
        try:
            return [issue[:400] for issue in self._issues() if issue not in self.original][:ISSUE_LIMIT]
        except (TypeError, KeyError, AttributeError, IndexError, RecursionError):
            return ["Malformed node configuration. Inspect the changed node schemas and update the draft."]

    def changes(self, *, final: bool) -> GraphChanges:
        """Diff against the last published draft. Hold destructive changes until completion succeeds."""
        empty = GraphChanges(nodes=[], removed=[], links=[], unlinked=[], placements=[])
        previous = {node.id: node for node in self.published.nodes}
        links, old = set(self.links), set(self.published.links)
        # Never publish a dangling link or a cycle to React Flow. The agent can
        # keep editing either in memory; only completion reports the problem.
        if not final:
            if self.deleted or any(self._route_issue(e) for e in links - old):
                return empty
            if links - old:
                order: TopologicalSorter[str] = TopologicalSorter()
                for edge in self.links:
                    order.add(edge.target, edge.source)
                try:
                    order.prepare()
                except CycleError:
                    return empty
        changes = GraphChanges(
            nodes=[n for n in self.nodes.values() if n != previous.get(n.id)],
            removed=sorted(previous.keys() - self.nodes.keys()),
            links=[e for e in self.links if e not in old],
            unlinked=[e for e in self.published.links if e not in links],
            placements=[p for p in self.placements if p.id in self.nodes],
            environment_variables=[
                v for name, v in self.environment_variables.items() if name not in self.published_env_names
            ],
            conversation_variables=[
                v for name, v in self.conversation_variables.items() if name not in self.published_conv_names
            ],
        )
        self.published = DraftGraph(
            nodes=list(self.nodes.values()),
            links=self.links,
            environment_variables=list(self.environment_variables.values()),
            conversation_variables=list(self.conversation_variables.values()),
        )
        self.published_env_names = set(self.environment_variables)
        self.published_conv_names = set(self.conversation_variables)
        self.placements = []
        return changes
