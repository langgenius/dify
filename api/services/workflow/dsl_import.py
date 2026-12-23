"""Workflow DSL import checks.

Draft imports check individual node settings. OpenAPI additionally refuses stale overwrites and
graph errors, fills editor defaults and keeps stored secrets when an export blanks them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol

import yaml
from pydantic import ValidationError

from constants import HIDDEN_VALUE
from factories import variable_factory
from graphon.variables import SecretVariable, SegmentType, VariableBase
from graphon.variables.exc import VariableError
from machinery.context import RequestContext
from models import AppMode, Workflow
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_source import fetch_yaml_url
from services.entities.dsl_entities import DslImportWarning
from services.entities.dsl_import_status import ImportMode
from services.errors.app import DraftChangedError
from services.workflow.graph_check import (
    GRAPH_MODES,
    GraphIssue,
    IssueSeverity,
    ResourceCheck,
    check_graph,
    is_canvas_note,
    validate_draft_node_schema,
)
from services.workflow.node_defaults import fill_graph


def _field_path(data: Mapping[str, Any], loc: tuple[str | int, ...], *, missing: bool) -> str:
    """Follow the supplied data so union branch labels never appear as DSL keys."""
    value: object = data
    path = ""
    for index, part in enumerate(loc):
        if isinstance(value, list) and isinstance(part, int) and 0 <= part < len(value):
            path += f"[{part}]"
            value = value[part]
        elif isinstance(value, Mapping) and (part in value or (missing and index == len(loc) - 1)):
            path = f"{path}.{part}" if path else str(part)
            value = value.get(part)
    return path


def _field_message(node: str, path: str, kind: str) -> str:
    """Explain a rejected setting without echoing input values or validator diagnostics."""
    if not path:
        return f"{node} has invalid settings."
    match kind:
        case "missing":
            return f"{node} is missing the required field {path}."
        case "uuid_parsing" | "uuid_type" | "uuid_version":
            return f"{node} requires a valid UUID for {path}."
        case "literal_error" | "enum" | "union_tag_invalid":
            return f"{node} has an unsupported value for {path}."
        case "list_type" | "sequence_str" | "tuple_type":
            return f"{node} requires a list for {path}."
        case "model_type" | "dict_type":
            return f"{node} requires an object for {path}."
        case "int_parsing" | "int_type" | "int_from_float":
            return f"{node} requires an integer for {path}."
        case "float_parsing" | "float_type":
            return f"{node} requires a number for {path}."
        case "bool_parsing" | "bool_type":
            return f"{node} requires true or false for {path}."
        case "string_type":
            return f"{node} requires text for {path}."
        case _:
            return f"{node} has an invalid value for {path}."


def _check_import_node(node_id: str, data: Mapping[str, Any]) -> list[DslImportWarning]:
    """Describe incomplete fields or raise a user-facing error for the first blocking field."""
    title = data.get("title")
    label = f"Node {title!r} ({node_id})" if isinstance(title, str) and title else f"Node {node_id!r}"
    try:
        missing = validate_draft_node_schema(node_id, data)
    except ValidationError as error:
        problems = error.errors(include_input=False, include_context=False, include_url=False)
        problem = next((p for p in problems if p["type"] != "missing"), problems[0])
        path = _field_path(data, problem["loc"], missing=problem["type"] == "missing")
        raise ValueError(_field_message(label, path, problem["type"])) from None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        # Some validators fail before they can attach a field location.
        raise ValueError(f"{label} has invalid settings.") from None
    paths = (_field_path(data, loc, missing=True) for loc in missing)
    return [
        DslImportWarning(
            code="node_field_missing",
            path=f"workflow.graph.nodes.{node_id}.data.{path}",
            message=_field_message(label, path, "missing"),
        )
        for path in paths
    ]


def validate_import_nodes(graph: Mapping[str, Any]) -> list[DslImportWarning]:
    """Check known node schemas before saving an imported draft, leaving the graph unchanged.

    Return warnings for incomplete nodes or raise ValueError for invalid settings. Graph-wide
    and resource checks belong to other callers.
    """
    warnings: list[DslImportWarning] = []
    for node in graph.get("nodes", []):
        if isinstance(node, Mapping) and not is_canvas_note(node) and isinstance(data := node.get("data"), Mapping):
            warnings.extend(_check_import_node(str(node.get("id", "")), data))
    return warnings


class DslNotCheckableError(ValueError):
    pass


class DslRefusedError(Exception):
    def __init__(self, issues: Sequence[GraphIssue]) -> None:
        super().__init__("The DSL has errors the import refuses")
        self.issues = list(issues)


def stored_secret_ids(draft: Workflow) -> set[str]:
    return {variable.id for variable in draft.environment_variables if isinstance(variable, SecretVariable)}


@dataclass(frozen=True)
class DslImportTarget:
    """What the import rules read from the app a DSL overwrites."""

    mode: str
    draft_token: str | None
    stored_secret_ids: frozenset[str]


class DslImportStore(Protocol):
    def load_target(self, context: RequestContext, app_id: str) -> DslImportTarget:
        """Raises ConsoleAppNotFoundError for an app outside the workspace."""
        ...

    def credential_check(
        self, workspace_id: str, environment: Mapping[str, VariableBase]
    ) -> AbstractContextManager[ResourceCheck]:
        """Publish's credential check, usable until the context exits."""
        ...


def _parse(yaml_content: str) -> dict[str, Any]:
    # Measured before parsing: re-dumping drops comments, so a padded DSL could shrink under the import's limit.
    if dsl_content_size(yaml_content) > DSL_MAX_SIZE:
        raise DslNotCheckableError("File size exceeds the limit of 10MB")
    try:
        data = yaml.safe_load(yaml_content)
    except yaml.YAMLError as error:
        raise DslNotCheckableError(f"Invalid YAML: {error}") from error
    if not isinstance(data, dict):
        raise DslNotCheckableError("The DSL must be a YAML mapping")
    return data


def _section(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _graph(workflow: Mapping[str, Any]) -> Mapping[str, Any]:
    graph = workflow.get("graph")
    return graph if isinstance(graph, Mapping) else {}


def _graph_mode(data: Mapping[str, Any], target: DslImportTarget | None) -> AppMode:
    """The mode the graph must fit: the overwritten app's, else the DSL's own."""
    mode = target.mode if target is not None else _section(data, "app").get("mode")
    if mode not in GRAPH_MODES:
        raise DslNotCheckableError("Only workflow or advanced-chat DSLs can be checked")
    return AppMode(mode)


def _environment(workflow: Mapping[str, Any]) -> dict[str, VariableBase]:
    items = workflow.get("environment_variables") or []
    if not isinstance(items, list) or not all(isinstance(item, Mapping) for item in items):
        raise DslNotCheckableError("workflow.environment_variables must be a list of mappings")
    try:
        variables = [variable_factory.build_environment_variable_from_mapping(item) for item in items]
    except VariableError as error:
        raise DslNotCheckableError(str(error)) from error
    return {variable.name: variable for variable in variables}


def _keep_stored_secrets(workflow: Mapping[str, Any], stored: frozenset[str]) -> None:
    for variable in workflow.get("environment_variables") or []:
        if (
            isinstance(variable, dict)
            and variable.get("value_type") == SegmentType.SECRET
            and variable.get("value") == ""
            and variable.get("id") in stored
        ):
            variable["value"] = HIDDEN_VALUE


class DslImportService:
    def __init__(self, *, store: DslImportStore) -> None:
        self._store = store

    def _target(self, context: RequestContext, app_id: str | None) -> DslImportTarget | None:
        return self._store.load_target(context, app_id) if app_id else None

    def check(self, context: RequestContext, yaml_content: str, app_id: str | None) -> list[GraphIssue]:
        """Every issue, errors and credential warnings alike.

        Raises DslNotCheckableError for a DSL that is not a workflow graph or has a bad environment
        variable, ConsoleAppNotFoundError for an `app_id` outside the workspace.
        """
        data = _parse(yaml_content)
        workflow = _section(data, "workflow")
        mode = _graph_mode(data, self._target(context, app_id))
        environment = _environment(workflow)
        with self._store.credential_check(context.active_workspace_id, environment) as resources:
            return check_graph(_graph(workflow), mode=mode, resources=resources)

    def prepare(
        self, context: RequestContext, *, mode: ImportMode, source: str, app_id: str | None, draft_hash: str | None
    ) -> str:
        """The YAML to hand the import. A DSL the check can't read goes through unchanged, for the import to judge.

        A URL is fetched only after the target app and draft pass. Raises DraftChangedError, DslRefusedError,
        YamlUrlFetchError, or ConsoleAppNotFoundError for an `app_id` outside the workspace.
        """
        target = self._target(context, app_id)
        if draft_hash is not None and (target is None or target.draft_token != draft_hash):
            raise DraftChangedError()
        yaml_content = fetch_yaml_url(source) if mode == ImportMode.YAML_URL else source
        try:
            data = _parse(yaml_content)
            app_mode = _graph_mode(data, target)
        except DslNotCheckableError:
            return yaml_content
        workflow = _section(data, "workflow")
        errors = [i for i in check_graph(_graph(workflow), mode=app_mode) if i.code.severity is IssueSeverity.ERROR]
        if errors:
            raise DslRefusedError(errors)
        if "graph" in workflow:
            workflow["graph"] = fill_graph(_graph(workflow))
        if target is not None:
            _keep_stored_secrets(workflow, target.stored_secret_ids)
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
