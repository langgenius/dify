"""Defaults every node needs so the workflow editor can open it; shared by DSL import and describe.node_type."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import UnionType
from typing import Any, Final, Union, get_args, get_origin

from pydantic import BaseModel, Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from core.human_input_v2.entities import DebugChannel
from core.workflow.human_input_adapter import DeliveryChannelConfig, EmailDeliveryConfig
from core.workflow.node_factory import resolve_workflow_node_class
from core.workflow.nodes.human_input.entities import HumanInputNodeData
from core.workflow.nodes.human_input_v2.entities import (
    HUMAN_INPUT_V2_VERSION,
    DebugModeConfig,
    MessageTemplateConfig,
    RecipientConfig,
)
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData as HumanInputV2NodeData
from domain.app_folder.steps import TOOL_NODE_VERSION
from domain.workflow.agent_node import AGENT_NODE_VERSION
from graphon.enums import BuiltinNodeTypes
from graphon.nodes.base.node import Node
from graphon.nodes.question_classifier.entities import ClassConfig, QuestionClassifierNodeData
from services.workflow.assigner_spec import AssignerNodeSpec
from services.workflow.tool_credentials import ToolNodeSpec

# Only empty containers: values the editor reads without a guard and that mean "none yet".
EDITOR_EMPTY: Final[Mapping[str, Mapping[str, object]]] = {
    BuiltinNodeTypes.START: {"variables": []},
    BuiltinNodeTypes.END: {"outputs": []},
    BuiltinNodeTypes.IF_ELSE: {"cases": []},
    BuiltinNodeTypes.CODE: {"variables": []},
    BuiltinNodeTypes.TEMPLATE_TRANSFORM: {"variables": []},
    BuiltinNodeTypes.HTTP_REQUEST: {"body": {"type": "none", "data": []}},
    BuiltinNodeTypes.TOOL: {"tool_parameters": {}, "tool_configurations": {}},
    BuiltinNodeTypes.LOOP: {"break_conditions": []},
    BuiltinNodeTypes.HUMAN_INPUT: {"delivery_methods": [], "user_actions": [], "inputs": []},
    BuiltinNodeTypes.DATASOURCE: {"datasource_parameters": {}},
}
# The same for a step type whose later version reads other settings.
_EDITOR_EMPTY_OF_VERSION: Final[Mapping[tuple[str, str], Mapping[str, object]]] = {
    (BuiltinNodeTypes.HUMAN_INPUT, HUMAN_INPUT_V2_VERSION): {"user_actions": [], "inputs": []},
    (BuiltinNodeTypes.AGENT, AGENT_NODE_VERSION): {
        "agent_declared_outputs": [],
        "agent_output_routes": {"enabled": False, "routes": []},
    },
}


class HumanInputNodeSpec(HumanInputNodeData):
    """Human-input data as the editor saves it; the run parses delivery methods beside the node data."""

    delivery_methods: list[DeliveryChannelConfig] = Field(default_factory=list)


class _HumanInputV2MessageTemplate(MessageTemplateConfig):
    @field_validator("subject")
    @classmethod
    def _require_subject(cls, subject: str) -> str:
        """Reject blank authoring input without normalizing the saved subject."""
        if not subject.strip():
            raise PydanticCustomError("subject_required", "Message subject must not be blank")
        return subject

    @field_validator("body")
    @classmethod
    def _require_request_url(cls, body: str) -> str:
        """Preserve valid bodies and reject missing or repeated Request URL slots."""
        if body.count(EmailDeliveryConfig.URL_PLACEHOLDER) != 1:
            raise PydanticCustomError("request_url_required", "Message body must contain exactly one Request URL")
        return body


class _HumanInputV2DebugMode(DebugModeConfig):
    @field_validator("channels")
    @classmethod
    def _require_enabled_channels(
        cls, channels: Sequence[DebugChannel], info: ValidationInfo
    ) -> Sequence[DebugChannel]:
        """Reject enabled debug drafts without a channel; leave disabled drafts intact."""
        if info.data.get("enabled") and not channels:
            raise PydanticCustomError("debug_channel_required", "Enabled debug mode requires at least one channel")
        return channels


class _HumanInputV2NodeSpec(HumanInputV2NodeData):
    """Validate complete CLI-authored configuration without activating runtime delivery."""

    recipients_spec: list[RecipientConfig] = Field(min_length=1)
    message_template: _HumanInputV2MessageTemplate
    debug_mode: _HumanInputV2DebugMode


class QuestionClassifierNodeSpec(QuestionClassifierNodeData):
    """The run falls back to the first class, so there must be one."""

    classes: list[ClassConfig] = Field(min_length=1)


# The v1 runtime parses delivery methods separately; v2 has its own authoring contract.
_DIFY_NODE_DATA: Final[Mapping[tuple[str, str], type[BaseModel]]] = {
    (BuiltinNodeTypes.HUMAN_INPUT, "1"): HumanInputNodeSpec,
    (BuiltinNodeTypes.HUMAN_INPUT, HUMAN_INPUT_V2_VERSION): _HumanInputV2NodeSpec,
    (BuiltinNodeTypes.TOOL, "1"): ToolNodeSpec,
    (BuiltinNodeTypes.VARIABLE_ASSIGNER, "2"): AssignerNodeSpec,
    (BuiltinNodeTypes.QUESTION_CLASSIFIER, "1"): QuestionClassifierNodeSpec,
}


def node_data_type(node_type: str, node_class: type[Node]) -> type[BaseModel]:
    """Return the requested runtime version's authoring schema, preserving legacy contracts."""
    return _DIFY_NODE_DATA.get((node_type, node_class.version())) or node_class._get_node_data_type()


_LEGACY_IF_CASE_ID: Final = "true"
_LEGACY_IF_KEYS: Final = frozenset({"conditions", "logical_operator"})
_DEFAULT_LOGICAL_OPERATOR: Final = "and"
_ENGINE_SWITCH: Final = "structured_output_switch_on"
_EDITOR_SWITCH: Final = "structured_output_enabled"


def _cases_from_legacy_conditions(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """Old if-else nodes keep one condition list and branch on "true"; the editor reads them as one case.

    The engine reads the old list only when there are no cases, so beside cases it is dropped.
    """
    if "conditions" not in data:
        return data
    current = {key: value for key, value in data.items() if key not in _LEGACY_IF_KEYS}
    if data.get("cases") is not None:
        return current
    case = {
        "case_id": _LEGACY_IF_CASE_ID,
        "logical_operator": data.get("logical_operator") or _DEFAULT_LOGICAL_OPERATOR,
        "conditions": data["conditions"],
    }
    return {**current, "cases": [case]}


def _editors_structured_output_switch(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """The engine reads an LLM step's switch under two names and lets the first win; the editor knows the second."""
    if _ENGINE_SWITCH not in data:
        return data
    return {
        **{key: value for key, value in data.items() if key != _ENGINE_SWITCH},
        _EDITOR_SWITCH: data[_ENGINE_SWITCH],
    }


# Rewrites of old shapes to the one the editor reads, applied before the empty defaults.
_NORMALIZERS: Final[Mapping[str, Callable[[Mapping[str, Any]], Mapping[str, Any]]]] = {
    BuiltinNodeTypes.IF_ELSE: _cases_from_legacy_conditions,
    BuiltinNodeTypes.LLM: _editors_structured_output_switch,
}


def current_shape(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """The step's settings under the names the editor uses today."""
    normalize = _NORMALIZERS.get(str(data.get("type")))
    return normalize(data) if normalize is not None else data


def _single_model(candidates: Iterable[object]) -> type[BaseModel] | None:
    models = [c for c in candidates if isinstance(c, type) and issubclass(c, BaseModel)]
    return models[0] if len(models) == 1 else None


@dataclass(frozen=True)
class _SubModels:
    """The model of a field's mapping value (direct or optional), and of each mapping in its list value."""

    value: type[BaseModel] | None
    item: type[BaseModel] | None


def _sub_models(annotation: object) -> _SubModels:
    arms = get_args(annotation) if get_origin(annotation) in (Union, UnionType) else (annotation,)
    is_sequence = get_origin(annotation) in (list, Sequence)
    return _SubModels(value=_single_model(arms), item=_single_model(get_args(annotation)) if is_sequence else None)


def _fill(model: type[BaseModel], value: Mapping[str, Any]) -> dict[str, Any]:
    # graph_diff fills stored graphs that were never validated, and some graphon validators raise KeyError and the
    # like on bad data instead of a ValidationError; a sub-object its model refuses is kept as it is.
    try:
        parsed = model.model_validate(value)
        # Only what the value leaves out: a field dumped under its alias would sit beside the same field as written.
        filled = parsed.model_dump(mode="json", exclude=parsed.model_fields_set)
    except Exception:
        return dict(value)
    return {**filled, **value}


def complete_sub_models(model: type[BaseModel], data: Mapping[str, Any]) -> dict[str, Any]:
    """Add the keys each sub-object's model defaults; keys already present win."""
    fields = model.model_fields
    completed = dict(data)
    for key, value in data.items():
        field = fields.get(key)
        if field is None:
            continue
        models = _sub_models(field.annotation)
        if isinstance(value, Mapping) and models.value:
            completed[key] = _fill(models.value, value)
        elif isinstance(value, list) and models.item:
            item_model = models.item
            completed[key] = [_fill(item_model, item) if isinstance(item, Mapping) else item for item in value]
    return completed


def editor_defaults(data: Mapping[str, Any]) -> dict[str, Any]:
    """Old shapes rewritten and the empty containers the editor reads added; keys already present win."""
    node_type = data.get("type")
    if not isinstance(node_type, str):
        return dict(data)
    data = current_shape(data)
    versioned = (node_type, str(data.get("version")))
    empty = _EDITOR_EMPTY_OF_VERSION.get(versioned) or EDITOR_EMPTY.get(node_type, {})
    return {**copy.deepcopy(dict(empty)), **data}


# What a new step gets for settings its author left out. A choice only the author can make is never here, so that a
# missing one is reported.
_NEW_STEP_SETTINGS: Final[Mapping[str, Mapping[str, Any]]] = {
    BuiltinNodeTypes.ANSWER: {"variables": []},
    BuiltinNodeTypes.LLM: {
        "context": {"enabled": False, "variable_selector": []},
        "vision": {"enabled": False},
    },
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: {
        "query_attachment_selector": [],
        "retrieval_mode": "multiple",
        "multiple_retrieval_config": {"top_k": 4, "score_threshold": None, "reranking_enable": False},
    },
    BuiltinNodeTypes.CODE: {"code_language": "python3"},
    BuiltinNodeTypes.QUESTION_CLASSIFIER: {"vision": {"enabled": False}},
    BuiltinNodeTypes.HTTP_REQUEST: {
        "variables": [],
        "authorization": {"type": "no-auth", "config": None},
        "headers": "",
        "params": "",
        "ssl_verify": True,
        "timeout": {"max_connect_timeout": 0, "max_read_timeout": 0, "max_write_timeout": 0},
        "retry_config": {"retry_enabled": True, "max_retries": 3, "retry_interval": 100},
    },
    BuiltinNodeTypes.TOOL: {"tool_node_version": TOOL_NODE_VERSION},
}

# Stand-ins for the author's own choices, only for a generated step whose choices the generator writes next.
_MODEL_PLACEHOLDER: Final = {
    "provider": "",
    "name": "",
    "mode": "chat",
    "completion_params": {"temperature": 0.7},
}
_GENERATED_PLACEHOLDERS: Final[Mapping[str, Mapping[str, Any]]] = {
    BuiltinNodeTypes.START: {},
    BuiltinNodeTypes.TEMPLATE_TRANSFORM: {},
    BuiltinNodeTypes.LLM: {"model": _MODEL_PLACEHOLDER, "prompt_template": [{"role": "system", "text": ""}]},
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: {"query_variable_selector": []},
    BuiltinNodeTypes.CODE: {"code": "", "outputs": {}},
    BuiltinNodeTypes.QUESTION_CLASSIFIER: {"model": _MODEL_PLACEHOLDER},
    BuiltinNodeTypes.HTTP_REQUEST: {"method": "get", "url": ""},
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: {"output_type": "any"},
}


def generated_node_defaults(node_type: str) -> dict[str, Any]:
    """The settings a generated step starts from, placeholders included; nothing for a type generation completes."""
    if node_type not in _GENERATED_PLACEHOLDERS and node_type not in _NEW_STEP_SETTINGS:
        return {}
    scaffold = {**_GENERATED_PLACEHOLDERS.get(node_type, {}), **_NEW_STEP_SETTINGS.get(node_type, {})}
    defaults = editor_defaults({"type": node_type, **copy.deepcopy(scaffold)})
    defaults.pop("type")
    return defaults


def fill_node_data(data: Mapping[str, Any]) -> dict[str, Any]:
    filled = editor_defaults(data)
    node_type = filled.get("type")
    if not isinstance(node_type, str):
        return filled
    try:
        node_class = resolve_workflow_node_class(
            node_type=node_type, node_version=str(filled.get("version", "1")), node_data=filled
        )
    except ValueError:
        return filled
    return complete_sub_models(node_data_type(node_type, node_class), filled)


def complete_new_node_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """The data of a step nobody saved yet, with the settings a new step gets on the canvas.

    A missing choice, such as the model or the prompt, stays missing so the graph check reports it.
    """
    return fill_node_data({**copy.deepcopy(dict(_NEW_STEP_SETTINGS.get(str(data.get("type")), {}))), **data})


def fill_graph(graph: Mapping[str, Any]) -> dict[str, Any]:
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return dict(graph)
    return {
        **graph,
        "nodes": [
            {**node, "data": fill_node_data(node["data"])}
            if isinstance(node, Mapping) and isinstance(node.get("data"), Mapping)
            else node
            for node in nodes
        ],
    }
