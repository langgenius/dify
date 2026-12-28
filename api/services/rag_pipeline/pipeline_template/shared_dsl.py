"""DSL projection safe to share as a workspace pipeline template."""

from collections.abc import Callable, Mapping, Set
from typing import Any

import yaml

from core.entities.parameter_entities import CommonParameterType
from core.workflow.variable_prefixes import (
    CONVERSATION_VARIABLE_NODE_ID,
    ENVIRONMENT_VARIABLE_NODE_ID,
    RAG_PIPELINE_VARIABLE_NODE_ID,
)
from graphon.enums import BuiltinNodeTypes
from graphon.variables.template_resolution import VARIABLE_PATTERN
from services.rag_pipeline.datasource_parameters import datasource_reference_name

type ParameterTypes = Callable[[str, str, str, str], Mapping[str, str]]


def _is_selector(value: Any, kind: str, datasource_selectors: Set[tuple[str, ...]]) -> bool:
    """Keep only whole references. Datasource arrays may also be literals, so require a declared path."""
    if kind == BuiltinNodeTypes.DATASOURCE:
        if isinstance(value, str):
            value = {"value": value}
        if not isinstance(value, dict) or datasource_reference_name(value) is None:
            return False
        path = value.get("value")
        return not isinstance(path, list) or (
            all(isinstance(part, str) for part in path) and tuple(path) in datasource_selectors
        )
    if isinstance(value, dict) and isinstance(value.get("value"), dict):
        value = value["value"]
    if isinstance(value, dict):
        if value.get("type") == "variable" and isinstance(value.get("value"), list):
            return True
        value = value.get("value")
    return isinstance(value, str) and VARIABLE_PATTERN.fullmatch(value) is not None


def _share_inputs(
    schemas: list[dict],
    bindings: tuple[dict, ...],
    resolve: ParameterTypes | None,
    kind: str,
    provider: str,
    name: str,
    version: str = "",
    *,
    tool_lists: set[str] | None = None,
    datasource_selectors: Set[tuple[str, ...]] = frozenset(),
) -> None:
    declared = {schema["name"]: schema["type"] for schema in schemas if schema.get("name") and schema.get("type")}
    secret_fields = {key for key, field_type in declared.items() if field_type == CommonParameterType.SECRET_INPUT}
    # The installed declaration can identify secret inputs missing or mislabeled in stored graphs.
    if resolve and provider and name and (any(bindings) or any("default" in schema for schema in schemas)):
        declared.update(resolve(kind, provider, name, version))
    secret_fields.update(key for key, field_type in declared.items() if field_type == CommonParameterType.SECRET_INPUT)
    for schema in schemas:
        if schema.get("name") in secret_fields or schema.get("name") not in declared:
            schema.pop("default", None)
    for binding in bindings:
        for key, value in list(binding.items()):
            field_type = declared.get(key)
            if key in secret_fields or (not field_type and key not in (tool_lists or ())):
                if not _is_selector(value, kind, datasource_selectors):
                    del binding[key]
                elif kind == BuiltinNodeTypes.DATASOURCE and isinstance(value, dict):
                    binding[key] = {field: value[field] for field in ("type", "value") if field in value}


def _share_http_headers(headers: str, custom_header: str) -> str:
    credential_headers = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "x-auth-token",
        "x-token",
    }
    if custom_header:
        credential_headers.add(custom_header.lower())
    lines = []
    for line in headers.splitlines():
        name, separator, value = line.partition(":")
        if separator and name.strip().lower() in credential_headers:
            token = value.strip()
            scheme, _, remainder = token.partition(" ")
            if scheme.lower() in {"bearer", "basic"}:
                token = remainder.strip()
            if not VARIABLE_PATTERN.fullmatch(token):
                line = name + separator
        lines.append(line)
    return "\n".join(lines)


def _share_agent_inputs(data: dict, resolve: ParameterTypes | None) -> None:
    bindings = data.get("agent_parameters") or {}
    tool_lists = set()
    for key, parameter in bindings.items():
        value = parameter.get("value") if isinstance(parameter, dict) else None
        tools = value if isinstance(value, list) else [value]
        if not tools or not all(
            isinstance(tool, dict) and any(k in tool for k in ("tool_name", "credential_id", "settings", "schemas"))
            for tool in tools
        ):
            continue
        tool_lists.add(key)
        for tool in tools:
            tool.pop("credential_id", None)
            tool.pop("test_credential_id", None)
            _share_inputs(
                tool.get("schemas") or [],
                (tool.get("settings") or {}, tool.get("parameters") or {}),
                resolve,
                "tool",
                tool.get("provider_name", ""),
                tool.get("tool_name", ""),
                tool.get("plugin_unique_identifier", ""),
            )
    _share_inputs(
        data.get("paramSchemas") or [],
        (bindings,),
        resolve,
        "agent",
        data.get("agent_strategy_provider_name", ""),
        data.get("agent_strategy_name", ""),
        data.get("plugin_unique_identifier", ""),
        tool_lists=tool_lists,
    )


def remove_workflow_credentials(workflow: Mapping[str, Any], resolve: ParameterTypes | None = None) -> None:
    """Redact a workflow in place, keeping datasource array references only for variables declared by the graph."""
    rag_variables = {
        (owner, name)
        for variable in workflow.get("rag_pipeline_variables") or []
        if isinstance(variable, Mapping)
        and isinstance(owner := variable.get("belong_to_node_id"), str)
        and isinstance(name := variable.get("variable"), str)
    }
    datasource_selectors: set[tuple[str, ...]] = set(rag_variables)
    datasource_selectors.update((RAG_PIPELINE_VARIABLE_NODE_ID, owner, name) for owner, name in rag_variables)
    for field, namespace in (
        ("environment_variables", ENVIRONMENT_VARIABLE_NODE_ID),
        ("conversation_variables", CONVERSATION_VARIABLE_NODE_ID),
    ):
        for variable in workflow.get(field) or []:
            if isinstance(name := variable.get("name"), str):
                datasource_selectors.add((namespace, name))
            if variable.get("value_type") == "secret":
                variable["value"] = ""
    for node in workflow.get("graph", {}).get("nodes", []):
        data = node.get("data", {})
        kind = data.get("type")
        if kind in {BuiltinNodeTypes.TOOL, BuiltinNodeTypes.DATASOURCE}:
            data.pop("credential_id", None)
            data.pop("test_credential_id", None)
            if kind == BuiltinNodeTypes.DATASOURCE:
                provider = data.get("provider_name") or ""
                if (plugin := data.get("plugin_id")) and "/" not in provider:
                    provider = f"{plugin}/{provider}"
                bindings = (data.get("datasource_configurations") or {}, data.get("datasource_parameters") or {})
                name = data.get("datasource_name", "")
            else:
                provider, name = data.get("provider_id", ""), data.get("tool_name", "")
                bindings = (data.get("tool_configurations") or {}, data.get("tool_parameters") or {})
            _share_inputs(
                data.get("paramSchemas") or [],
                bindings,
                resolve,
                kind,
                provider,
                name,
                data.get("plugin_unique_identifier", ""),
                datasource_selectors=datasource_selectors,
            )
        elif kind == BuiltinNodeTypes.HTTP_REQUEST:
            config = (data.get("authorization") or {}).get("config")
            if headers := data.get("headers"):
                data["headers"] = _share_http_headers(headers, (config or {}).get("header") or "")
            if config and (key := config.get("api_key")) and not VARIABLE_PATTERN.fullmatch(key):
                config["api_key"] = ""
        elif kind == BuiltinNodeTypes.AGENT:
            _share_agent_inputs(data, resolve)


def shared_template_content(content: str, resolve: ParameterTypes | None = None) -> tuple[str, dict[str, Any]]:
    """Rebuild both public representations, including for templates saved before redaction."""
    document = yaml.safe_load(content)
    workflow = document["workflow"]
    remove_workflow_credentials(workflow, resolve)
    return yaml.safe_dump(document, allow_unicode=True), workflow.get("graph", {})
