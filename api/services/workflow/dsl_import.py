"""The openapi DSL import rules; the console import uses none of them.

Before an import: refuse a stale overwrite (draft_hash), refuse a graph with errors, fill the
defaults the editor needs, and keep the secrets the draft already stores (an export blanks them).
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Final, Protocol

import yaml

from constants import HIDDEN_VALUE
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.workflow.app_config_manager import WorkflowAppConfigManager
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from factories import variable_factory
from graphon.variables import FloatVariable, IntegerVariable, SecretVariable, SegmentType, StringVariable, VariableBase
from graphon.variables.exc import VariableError
from machinery.context import RequestContext
from models import AppMode, Workflow
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_source import fetch_yaml_url
from services.entities.dsl_import_status import ImportMode
from services.errors.app import DraftChangedError
from services.workflow.graph_check import (
    GRAPH_MODES,
    GraphIssue,
    GraphReport,
    IssueSeverity,
    ResourceCheck,
    check_graph,
    inspect_graph,
)
from services.workflow.node_defaults import fill_graph

_FEATURES: Final = {
    AppMode.ADVANCED_CHAT: AdvancedChatAppConfigManager,
    AppMode.WORKFLOW: WorkflowAppConfigManager,
}


_ENVIRONMENT_VARIABLES: Final = (
    StringVariable,
    IntegerVariable,
    FloatVariable,
    SecretVariable,
    LLMEnvironmentVariable,
)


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


def _variables(
    workflow: Mapping[str, Any], key: str, build: Callable[[Mapping[str, Any]], VariableBase]
) -> dict[str, VariableBase]:
    items = workflow.get(key, [])
    if not isinstance(items, list) or not all(isinstance(item, Mapping) for item in items):
        raise DslNotCheckableError(f"workflow.{key} must be a list of mappings")
    try:
        variables = [build(item) for item in items]
    except (VariableError, TypeError, ValueError) as error:
        raise DslNotCheckableError(f"workflow.{key}: {error}") from error
    _refuse_repeats(f"workflow.{key}: more than one variable is named", [variable.name for variable in variables])
    _refuse_repeats(f"workflow.{key}: more than one variable has the id", [variable.id for variable in variables])
    return {variable.name: variable for variable in variables}


def _refuse_repeats(problem: str, values: Sequence[str]) -> None:
    repeated = [value for value, count in Counter(values).items() if count > 1]
    if repeated:
        raise DslNotCheckableError(f"{problem} {', '.join(repeated)}")


def _environment_variable(item: Mapping[str, Any]) -> VariableBase:
    """The variable, when it has a type a saved workflow can be read back with."""
    variable = variable_factory.build_environment_variable_from_mapping(item)
    if not isinstance(variable, _ENVIRONMENT_VARIABLES):
        raise VariableError(f"{variable.name} can't have the type {variable.value_type}")
    return variable


def _check_features(workflow: Mapping[str, Any], mode: AppMode, tenant_id: str) -> None:
    features = workflow.get("features", {})
    if not isinstance(features, Mapping):
        raise DslNotCheckableError("workflow.features must be a mapping")
    try:
        _FEATURES[mode].config_validate(
            tenant_id=tenant_id, config=copy.deepcopy(dict(features)), only_structure_validate=True
        )
    except (TypeError, ValueError) as error:
        raise DslNotCheckableError(f"workflow.features: {error}") from error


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
        """Every issue ``inspect`` finds; raises what it raises."""
        return self.inspect(context, yaml_content, app_id).issues

    def inspect(self, context: RequestContext, yaml_content: str, app_id: str | None) -> GraphReport:
        """Every issue, errors and credential warnings alike, and the graph as the checks read it.

        Raises DslNotCheckableError for a DSL that is not a workflow graph or has a bad environment or
        conversation variable or feature, ConsoleAppNotFoundError for an `app_id` outside the workspace.
        """
        data = _parse(yaml_content)
        workflow = _section(data, "workflow")
        mode = _graph_mode(data, self._target(context, app_id))
        environment = _variables(workflow, "environment_variables", _environment_variable)
        # The import builds these too, and refuses what cannot be built.
        _variables(workflow, "conversation_variables", variable_factory.build_conversation_variable_from_mapping)
        _check_features(workflow, mode, context.active_workspace_id)
        with self._store.credential_check(context.active_workspace_id, environment) as resources:
            return inspect_graph(_graph(workflow), mode=mode, resources=resources)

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
