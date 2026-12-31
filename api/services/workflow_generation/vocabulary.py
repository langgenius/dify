"""Shared canvas vocabulary for the planner (fragment) and the request-local draft editor.

Keep string literals that cross the planner/editor boundary here, so both sides agree on
node types, operation kinds, selector roots, handles, node settings and result bounds.
Canonical values already owned by ``core`` or ``graphon`` are imported instead of copied.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from core.entities.parameter_entities import CommonParameterType
from core.tools.entities.tool_entities import ToolParameter
from core.workflow.nodes.human_input.constants import (
    OUTPUT_FIELD_ACTION_ID,
    OUTPUT_FIELD_RENDERED_CONTENT,
)
from core.workflow.variable_prefixes import (
    CONVERSATION_VARIABLE_NODE_ID,
    ENVIRONMENT_VARIABLE_NODE_ID,
    RAG_PIPELINE_VARIABLE_NODE_ID,
    ROOT_VARIABLE_NODE_IDS,
    SYSTEM_VARIABLE_NODE_ID,
)
from graphon.enums import BuiltinNodeTypes, ErrorStrategy
from graphon.model_runtime.entities.llm_entities import LLMMode
from graphon.variables.input_entities import VariableEntityType

HUMAN_INPUT_ACTION_ID = OUTPUT_FIELD_ACTION_ID
HUMAN_INPUT_RENDERED_CONTENT = OUTPUT_FIELD_RENDERED_CONTENT

# --- Node types -------------------------------------------------------------------------------

# Catalog-only types that never appear as a native node `type` after creation.
START_PLACEHOLDER = "start-placeholder"
AGENT_V2 = "agent-v2"
HUMAN_INPUT_V2 = "human-input-v2"
KNOWLEDGE_INDEX = "knowledge-index"
TRIGGER_PREFIX = "trigger-"

# Pure-workflow AgentLoop node types (defined in dify_runner_core).
AGENT_LOOP = "agent-loop"
AGENT_LOOP_START = "agent-loop-start"
AGENT_LOOP_END = "agent-loop-end"
INTENT_EXECUTOR = "intent-executor"

# Catalog `*-v2` entries map to a native type stored with `version="2"`.
V2_VERSION = "2"
TOOL_NODE_VERSION = V2_VERSION
V2_CATALOG_TYPES: dict[str, str] = {
    AGENT_V2: BuiltinNodeTypes.AGENT,
    HUMAN_INPUT_V2: BuiltinNodeTypes.HUMAN_INPUT,
}

CONTAINER_TYPES = frozenset({BuiltinNodeTypes.LOOP, BuiltinNodeTypes.ITERATION, AGENT_LOOP})
CONTAINER_ENTRY_TYPES: dict[str, str] = {
    BuiltinNodeTypes.LOOP: BuiltinNodeTypes.LOOP_START,
    BuiltinNodeTypes.ITERATION: BuiltinNodeTypes.ITERATION_START,
    AGENT_LOOP: AGENT_LOOP_START,
}
ENTRY_TYPES = frozenset(CONTAINER_ENTRY_TYPES.values())
START_TYPES = frozenset({BuiltinNodeTypes.START, START_PLACEHOLDER})
HUMAN_INPUT_TYPES = frozenset({BuiltinNodeTypes.HUMAN_INPUT, HUMAN_INPUT_V2})
BRANCH_TYPES = frozenset({BuiltinNodeTypes.IF_ELSE, BuiltinNodeTypes.QUESTION_CLASSIFIER})
# Nodes whose settings carry a `model` selection.
MODEL_NODE_TYPES = frozenset(
    {BuiltinNodeTypes.LLM, BuiltinNodeTypes.QUESTION_CLASSIFIER, BuiltinNodeTypes.PARAMETER_EXTRACTOR}
)
# Types that are never authored as a mutable editor node.
UNSUPPORTED_EDITOR_NODE_TYPES = frozenset(
    {
        BuiltinNodeTypes.LOOP_START,
        BuiltinNodeTypes.ITERATION_START,
        AGENT_LOOP_START,
        BuiltinNodeTypes.DATASOURCE,
        KNOWLEDGE_INDEX,
    }
)


def native_node_type(catalog_type: str) -> str:
    """Map a catalog type such as `agent-v2` to the native node type it creates."""
    return V2_CATALOG_TYPES.get(catalog_type, catalog_type)


def catalog_node_type(kind: str, version: object) -> str:
    """Map a native node back to its catalog type, restoring the `-v2` suffix when applicable."""
    if kind in V2_CATALOG_TYPES.values() and str(version) == V2_VERSION:
        return f"{kind}-v2"
    return kind


def is_trigger(kind: str) -> bool:
    return kind.startswith(TRIGGER_PREFIX)


# --- Operation kinds --------------------------------------------------------------------------


class OperationKind(StrEnum):
    """Planner operation kinds. Order matters: it defines the JSON schema pattern sent to models."""

    TOOL = "tool"
    LLM = "llm"
    LINK = "link"
    UNLINK = "unlink"
    DELETE = "delete"
    MOVE = "move"
    INPUT = "input"
    CODE = "code"
    END = "end"
    ANSWER = "answer"
    INSTALL = "install"
    NODE = "node"
    UPDATE = "update"
    FAIL = "fail"
    MOVE_TO_CONTAINER = "move_to_container"
    REPLACE_VARIABLE_REFERENCE = "replace_variable_reference"
    BIND_ALIAS = "bind_alias"
    ADD_VARIABLE = "add_variable"


OPERATION_KIND_PATTERN = "^(" + "|".join(OperationKind) + ")$"
# Operations that allocate a new canvas node.
CREATE_KINDS = frozenset(
    {
        OperationKind.LLM,
        OperationKind.TOOL,
        OperationKind.NODE,
        OperationKind.ANSWER,
        OperationKind.END,
        OperationKind.FAIL,
        OperationKind.CODE,
    }
)
# Operations that carry native node settings in `config`.
NATIVE_CONFIG_KINDS = frozenset({OperationKind.NODE, OperationKind.UPDATE})


class EditTool(StrEnum):
    """Native tool-call names used to stream edits."""

    EMIT_OPERATION = "emit_operation"
    MOVE_TO_CONTAINER = "move_to_container"
    REPLACE_VARIABLE_REFERENCE = "replace_variable_reference"
    ADD_VARIABLE = "add_variable"
    APPLY_EDITS = "apply_edits"
    FINAL_RESULT = "final_result"


EDIT_TOOLS = frozenset(
    {
        EditTool.EMIT_OPERATION,
        EditTool.MOVE_TO_CONTAINER,
        EditTool.REPLACE_VARIABLE_REFERENCE,
        EditTool.ADD_VARIABLE,
        EditTool.APPLY_EDITS,
    }
)

# --- Selectors and variables ------------------------------------------------------------------

SYS = SYSTEM_VARIABLE_NODE_ID
ENV = ENVIRONMENT_VARIABLE_NODE_ID
CONVERSATION = CONVERSATION_VARIABLE_NODE_ID
RAG = RAG_PIPELINE_VARIABLE_NODE_ID
# Selector heads that never refer to a canvas node.
GLOBAL_ROOTS = ROOT_VARIABLE_NODE_IDS
SELECTOR_ROOTS = ROOT_VARIABLE_NODE_IDS | {RAG}
SYS_QUERY = "query"
MAX_SELECTOR_LENGTH = 8
MAX_ID_LENGTH = 128

VARIABLE_NAME_PATTERN = r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$"
VARIABLE_NAME = re.compile(VARIABLE_NAME_PATTERN)
SELECTOR_PART = re.compile(r"^[\w-]+$")
# Dify template token, e.g. {{#node.output#}} or {{#node.structured_output.field#}}.
TOKEN = re.compile(r"\{\{#([\w-]+(?:\.[\w-]+){1,7})#\}\}")


def format_token(selector: Sequence[str]) -> str:
    """Render a selector as a Dify template token."""
    return "{{#" + ".".join(selector) + "#}}"


def is_valid_selector(selector: Sequence[str]) -> bool:
    r"""A selector addresses a node output: 2..8 non-empty `[\w-]+` parts."""
    return 2 <= len(selector) <= MAX_SELECTOR_LENGTH and all(
        isinstance(part, str) and bool(SELECTOR_PART.fullmatch(part)) for part in selector
    )


class VariableScope(StrEnum):
    LOOP = "loop"
    CONVERSATION = "conversation"
    ENVIRONMENT = "environment"


class VariableValueType(StrEnum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ARRAY_STRING = "array[string]"
    ARRAY_NUMBER = "array[number]"
    ARRAY_BOOLEAN = "array[boolean]"
    ARRAY_OBJECT = "array[object]"


class VariableValueSource(StrEnum):
    CONSTANT = "constant"
    VARIABLE = "variable"


VARIABLE_TYPES = frozenset(VariableValueType)
ENV_VARIABLE_TYPES = frozenset({VariableValueType.STRING, VariableValueType.NUMBER})
# Selector root that receives a variable added in each global scope.
SCOPE_ROOTS: dict[VariableScope, str] = {VariableScope.ENVIRONMENT: ENV, VariableScope.CONVERSATION: CONVERSATION}


class VariableDeclarationIssue(StrEnum):
    """Rule violations shared by plan validation and draft application."""

    ENVIRONMENT_TYPE = "environment_type"
    NON_CONSTANT_SOURCE = "non_constant_source"
    LOOP_CONTAINER_REQUIRED = "loop_container_required"


def variable_declaration_issue(
    scope: str,
    value_type: str,
    value_source: str,
    container_id: str = "",
) -> VariableDeclarationIssue | None:
    """Check scope/type/source rules before either accepting a plan or mutating a draft."""
    if scope == VariableScope.ENVIRONMENT and value_type not in ENV_VARIABLE_TYPES:
        return VariableDeclarationIssue.ENVIRONMENT_TYPE
    if scope != VariableScope.LOOP and value_source != VariableValueSource.CONSTANT:
        return VariableDeclarationIssue.NON_CONSTANT_SOURCE
    if scope == VariableScope.LOOP and (not container_id or container_id in SELECTOR_ROOTS):
        return VariableDeclarationIssue.LOOP_CONTAINER_REQUIRED
    return None


# --- Model and tool inputs --------------------------------------------------------------------

MODEL_MODE_CHAT = LLMMode.CHAT
SECRET_INPUT_TYPE = CommonParameterType.SECRET_INPUT
TOOL_PARAM_FORM_LLM = ToolParameter.ToolParameterForm.LLM
TOOL_PARAM_FORM_FORM = ToolParameter.ToolParameterForm.FORM


class ToolInputType(StrEnum):
    """Value kinds of `tool_parameters` / `tool_configurations` entries."""

    MIXED = "mixed"
    VARIABLE = "variable"
    CONSTANT = "constant"


# --- Handles ----------------------------------------------------------------------------------

DEFAULT_HANDLE = "source"
CONTAINER_START_HANDLE = "start"
ELSE_HANDLE = "false"
FAIL_BRANCH = ErrorStrategy.FAIL_BRANCH
ITERATION_ITEM = "item"
ITERATION_INDEX = "index"


def container_entry_alias(container: str) -> str:
    """Alias of the automatic entry created inside a loop or iteration."""
    return f"{container}.start"


# --- Node output and setting keys -------------------------------------------------------------

DEFAULT_LLM_OUTPUT = "text"
STRUCTURED_OUTPUT = "structured_output"
ASSIGNER_APPEND = "append"
ASSIGNER_OVERWRITE = "overwrite"
ASSIGNER_NATIVE_OVERWRITE = "over-write"
VARIABLE_INPUT_TYPE = "variable"
LLM_BUILTIN_OUTPUTS = frozenset(
    {
        DEFAULT_LLM_OUTPUT,
        STRUCTURED_OUTPUT,
        "reasoning_content",
        "usage",
        "finish_reason",
        "files",
    }
)
STRUCTURED_OUTPUT_ENABLED = "structured_output_enabled"
STRUCTURED_OUTPUT_SWITCH_ON = "structured_output_switch_on"


def llm_has_structured_output(data: Mapping[str, Any]) -> bool:
    """Read either the legacy console flag or the current switch flag."""
    return bool(data.get(STRUCTURED_OUTPUT_ENABLED) or data.get(STRUCTURED_OUTPUT_SWITCH_ON))


def normalize_llm_structured_output_flags(data: dict[str, Any]) -> None:
    """Keep both structured-output flags in sync so the Console UI and runtime agree."""
    schema_props = (data.get(STRUCTURED_OUTPUT) or {}).get("schema", {}).get("properties")
    explicit_off = data.get(STRUCTURED_OUTPUT_SWITCH_ON) is False or data.get(STRUCTURED_OUTPUT_ENABLED) is False
    if data.get(STRUCTURED_OUTPUT_SWITCH_ON) is True or (
        isinstance(schema_props, dict) and schema_props and not explicit_off
    ):
        data[STRUCTURED_OUTPUT_ENABLED] = True
        data[STRUCTURED_OUTPUT_SWITCH_ON] = True
    elif explicit_off:
        data[STRUCTURED_OUTPUT_ENABLED] = False
        data[STRUCTURED_OUTPUT_SWITCH_ON] = False


# Canvas structure owned by the editor. Never authored or shown.
STRUCTURAL_KEYS = frozenset(
    {
        "id",
        "type",
        "version",
        "start_node_id",
        "parentId",
        "iteration_id",
        "loop_id",
        "isInIteration",
        "isInLoop",
    }
)
CREDENTIAL_KEYS = frozenset({"api_key", "credential_id", "password", "secret"})
# Fields the planner must not set through `config`; title and id live on the operation.
RESERVED_CONFIG_FIELDS = STRUCTURAL_KEYS | {"title", "credential_id", "plugin_unique_identifier"}
# Keys rejected anywhere in model-supplied config.
FORBIDDEN_CONFIG_KEYS = CREDENTIAL_KEYS | {"__proto__", "constructor", "prototype"}
# Keys dropped from config views returned to the model.
REDACTED_CONFIG_KEYS = (
    STRUCTURAL_KEYS
    | CREDENTIAL_KEYS
    | {
        "authorization",
        "headers",
        "cookies",
        "token",
        "plugin_unique_identifier",
        "paramSchemas",
        "parameters_schema",
        "output_schema",
    }
)

# Start field declarations accepted by `input` map to native Start variable types.
START_VARIABLE_TYPES: dict[str, VariableEntityType] = {
    "string": VariableEntityType.PARAGRAPH,
    "number": VariableEntityType.NUMBER,
    "integer": VariableEntityType.NUMBER,
    "boolean": VariableEntityType.CHECKBOX,
    "object": VariableEntityType.JSON_OBJECT,
}

# --- Bounded results and size limits ----------------------------------------------------------

DRAFT_NODE_LIMIT = 1000
DRAFT_LINK_LIMIT = 4000
DECLARED_VARIABLE_LIMIT = 256
MAX_OPERATIONS = 64
MAX_CONFIG_JSON_LENGTH = 24000

LINK_LIMIT = 32
REFERENCE_LIMIT = 32
ISSUE_LIMIT = 32
VARIABLE_LIMIT = 64
NODE_PAGE_SIZE = 20
MODEL_PAGE_SIZE = 30
SUMMARY_OUTPUT_LIMIT = 16


def bounded(key: str, items: list[Any], limit: int) -> dict[str, Any]:
    """Return at most `limit` items under `key` and whether more were available."""
    return {key: items[:limit], "more": len(items) > limit}


def paginate(key: str, items: list[Any], offset: int, size: int) -> dict[str, Any]:
    """Return one offset page under `key` with the total and the next offset, if any."""
    start = max(0, offset)
    end = start + size
    return {key: items[start:end], "total": len(items), "next_offset": end if end < len(items) else None}
