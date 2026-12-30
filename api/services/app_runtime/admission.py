"""Pure feature-gated admission predicates shared across backend selection and RuntimeHost."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from dify_runner_core.constants import (
    AGENT_V2_EDITOR_NODE_TYPE,
    CUSTOM_NOTE_NODE_TYPE,
    ENV_VARIABLE_NAMESPACE,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    ToolProviderKind,
)

from graphon.enums import BuiltinNodeTypes
from graphon.variables.types import SegmentType

from ._host_contracts import (
    RuntimePolicy,
    UnsupportedWorkflowError,
    is_standalone_pausable_graph,
    is_supported_agent_v2_node,
    parse_llm_env_vars,
    published_dsl,
    text_tool,
)

_LOCAL_SECRET_BLOCKED_NODES = frozenset(
    {
        BuiltinNodeTypes.IF_ELSE,
        BuiltinNodeTypes.LOOP,
        BuiltinNodeTypes.END,
        BuiltinNodeTypes.ANSWER,
    }
)


def _node_references_secret(node_data: object, secret_names: set[str]) -> bool:
    if not secret_names:
        return False
    serialized = json.dumps(node_data)
    return any(
        f'"{ENV_VARIABLE_NAMESPACE}", "{name}"' in serialized
        or f"{{{{#{ENV_VARIABLE_NAMESPACE}.{name}#}}}}" in serialized
        for name in secret_names
    )


def has_unsupported_env_vars(env_vars_json: str | None, graph_dict: Mapping[str, Any]) -> bool:
    """Allow plain, secret (via host opaque handles), and llm env vars; reject malformed or local-compared secrets."""
    raw = json.loads(env_vars_json or "{}")
    if not raw:
        return False
    entries = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else ()
    secret_names: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            return True
        vtype = item.get("value_type")
        if vtype == SegmentType.SECRET:
            name = item.get("name")
            if not isinstance(name, str) or not name:
                return True
            secret_names.add(name)
    try:
        parse_llm_env_vars(env_vars_json)
    except UnsupportedWorkflowError:
        return True
    if secret_names:
        for node in graph_dict.get("nodes", []):
            if not isinstance(node, dict) or node.get("type") == CUSTOM_NOTE_NODE_TYPE:
                continue
            data = node.get("data")
            if isinstance(data, dict) and data.get("type") in _LOCAL_SECRET_BLOCKED_NODES:
                if _node_references_secret(data, secret_names):
                    return True
    return False


def has_unsupported_features(features_dict: Mapping[str, Any]) -> bool:
    """Admit all valid workflow/chatflow app features; reject malformed moderation configs lacking a rule type."""
    rule = features_dict.get("sensitive_word_avoidance")
    if isinstance(rule, Mapping) and rule.get("enabled"):
        rule_type = rule.get("type")
        if not isinstance(rule_type, str) or not rule_type.strip():
            return True
    return False


def has_enabled_tracing_config(tracing_json: str | None) -> bool:
    """External Ops Tracing is emitted asynchronously by RuntimeHost upon FinishRun."""
    _ = tracing_json
    return False


def has_remote_url_file_inputs(value: object) -> bool:
    """Return True if any Start input value carries a remote_url file transfer method."""
    transfer_method = getattr(value, "transfer_method", None)
    if transfer_method is not None:
        method_str = getattr(transfer_method, "value", str(transfer_method))
        if method_str == "remote_url":
            return True
    if isinstance(value, Mapping):
        raw_tm = value.get("transfer_method")
        if raw_tm == "remote_url" or getattr(raw_tm, "value", None) == "remote_url":
            return True
        return any(has_remote_url_file_inputs(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(has_remote_url_file_inputs(item) for item in value)
    return False


def is_admitted_graph(
    *,
    app_id: str,
    app_mode: str,
    workflow_type: str,
    is_draft: bool,
    is_standard_kind: bool,
    graph_json: str,
    env_vars_json: str | None,
    policy: RuntimePolicy,
    workflow_tools_pinned: Callable[[set[str]], bool] | None = None,
) -> bool:
    """Mirror SQLRuntimeStore._publication_data and _scheduling_graph admission rules identically."""
    try:
        graph_dict = json.loads(graph_json)
    except (TypeError, ValueError):
        return False
    if not isinstance(graph_dict, Mapping):
        return False
    nodes = [n for n in graph_dict.get("nodes", []) if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE]
    node_types = {n.get("data", {}).get("type") for n in nodes if isinstance(n.get("data"), dict)}
    for n in nodes:
        ndata = n.get("data")
        if isinstance(ndata, dict) and ndata.get("type") in (BuiltinNodeTypes.AGENT, AGENT_V2_EDITOR_NODE_TYPE):
            if not is_supported_agent_v2_node(ndata) or not policy.allow_agent_v2:
                return False
    if BuiltinNodeTypes.HUMAN_INPUT in node_types:
        if (
            (app_mode, workflow_type) not in {("workflow", "workflow"), ("advanced-chat", "chat")}
            or (workflow_type == "chat" and BuiltinNodeTypes.ANSWER not in node_types)
            or not is_standard_kind
            or not is_standalone_pausable_graph(
                graph_json,
                env_vars_json=env_vars_json or "",
                allow_human_input=policy.allow_human_input,
            )
        ):
            return False
    if (
        node_types & {BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL, KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE}
    ) and not policy.allow_knowledge:
        return False
    if BuiltinNodeTypes.TOOL in node_types:
        tool_nodes = [
            n for n in nodes if isinstance(n.get("data"), dict) and n["data"].get("type") == BuiltinNodeTypes.TOOL
        ]
        providers = {
            str(n["data"].get("provider_id") or "")
            for n in tool_nodes
            if n["data"].get("provider_type") == ToolProviderKind.WORKFLOW
        }
        if providers:
            if (
                (app_mode, workflow_type) not in {("workflow", "workflow"), ("advanced-chat", "chat")}
                or not (policy.allow_tools or policy.allow_workflow_tools)
                or workflow_tools_pinned is None
                or not workflow_tools_pinned(providers)
            ):
                return False
        elif not policy.allow_tools:
            if policy.read_only_tools:
                try:
                    text_tool(graph_json, policy.read_only_tools, app_id)
                    return True
                except UnsupportedWorkflowError:
                    return False
            return False
    try:
        llm_env_vars = parse_llm_env_vars(env_vars_json)
        published_dsl(graph_json, policy=policy, llm_env_vars=llm_env_vars)
        return True
    except UnsupportedWorkflowError:
        return False
