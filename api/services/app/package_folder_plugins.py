"""Which plugins the steps and Agents of an app folder need, and which of them the workspace does not have."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, Protocol

from werkzeug.exceptions import NotFound

from core.workflow.llm_environment_variable import (
    LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE,
    parse_llm_model_selector,
    should_resolve_llm_model_selector,
)
from domain.app_folder.document import APP_FILE
from domain.plugins.provider_id import is_plugin_id
from domain.workflow.canvas import is_canvas_note
from graphon.enums import BuiltinNodeTypes
from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.plugin.dependencies_analysis import DependenciesAnalysisService

# An Agent's skills and files are listed by name only in a folder, and need no plugin.
_ASSET_LISTS: Final = frozenset({"config_skills", "config_files"})


class InstalledPlugins(Protocol):
    def ships(self, tool_provider: str) -> bool:
        """Whether Dify itself brings the tools of this provider, such as ``time``."""
        ...

    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str] | None:
        """Those of ``plugin_ids`` the workspace does not have; None when that could not be looked up."""
        ...


@dataclass(frozen=True)
class _Need:
    plugin_id: str
    who: str
    node_id: str | None


@dataclass(frozen=True)
class PluginReport:
    issues: list[FolderIssue]
    missing: tuple[str, ...]


NO_PLUGINS: Final = PluginReport([], ())


@dataclass(frozen=True)
class _App:
    """What a step's plugin depends on beside the step itself."""

    ships: Callable[[str], bool]
    models: Mapping[str, Mapping[str, Any]]


def _tool_as_run(data: Mapping[str, Any], app: _App) -> Mapping[str, Any] | None:
    """A run finds the tool by its provider and never reads the step's own ``plugin_id``."""
    if app.ships(str(data.get("provider_id"))):
        return None
    return {key: value for key, value in data.items() if key != "plugin_id"}


def _llm_as_run(data: Mapping[str, Any], app: _App) -> Mapping[str, Any] | None:
    """An environment variable may choose the model instead of the step."""
    if not should_resolve_llm_model_selector(data.get("model_selector")):
        return data
    _, variable = parse_llm_model_selector(data["model_selector"])
    chosen = app.models.get(variable)
    return None if chosen is None else {**data, "model": chosen}


def _retrieval_as_run(data: Mapping[str, Any], app: _App) -> Mapping[str, Any]:
    """A step keeps its reranker while reranking is off."""
    config = data.get("multiple_retrieval_config")
    reranks = not isinstance(config, Mapping) or config.get("reranking_enable") is not False
    return data if reranks else {**data, "multiple_retrieval_config": None}


# The settings a run reads, for the step types that also keep some it does not; None when no plugin is needed.
_AS_RUN: Final[Mapping[str, Callable[[Mapping[str, Any], _App], Mapping[str, Any] | None]]] = {
    BuiltinNodeTypes.TOOL: _tool_as_run,
    BuiltinNodeTypes.LLM: _llm_as_run,
    BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL: _retrieval_as_run,
}


def _known(read: Callable[[], Iterable[object]]) -> list[str]:
    """What ``read`` finds; nothing for settings that cannot be read, which other checks report."""
    try:
        return sorted({plugin_id for plugin_id in read() if isinstance(plugin_id, str) and is_plugin_id(plugin_id)})
    except (ValueError, TypeError, NotFound):
        return []


def _of_step(data: Mapping[str, Any], app: _App) -> list[str]:
    as_run = _AS_RUN.get(str(data.get("type")))
    used = data if as_run is None else as_run(data, app)
    return [] if used is None else DependenciesAnalysisService.extract_node_dependencies(used)


def _of_agent(package: Mapping[str, Any], app: _App) -> list[str]:
    soul = AgentSoulConfig.model_validate(
        {key: value for key, value in package["soul"].items() if key not in _ASSET_LISTS}
    )
    soul.tools.dify_tools = [
        tool for tool in soul.tools.dify_tools if tool.enabled and not app.ships(tool.provider_id or "")
    ]
    return extract_agent_soul_dependencies(soul)


def _chosen_models(workflow: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """The model of each environment variable that holds one, by the variable's name.

    Malformed variables are left out: the graph check reports them.
    """
    variables = workflow.get("environment_variables")
    return {
        str(variable.get("name")): variable["value"]
        for variable in (variables if isinstance(variables, list) else [])
        if isinstance(variable, Mapping)
        and variable.get("value_type") == LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE
        and isinstance(variable.get("value"), Mapping)
    }


def _needs(document: Mapping[str, Any], plugins: InstalledPlugins) -> list[_Need]:
    # A standalone Agent has no workflow.
    workflow = document.get("workflow") or {"graph": {"nodes": []}}
    app = _App(ships=plugins.ships, models=_chosen_models(workflow))
    steps = [node for node in workflow["graph"]["nodes"] if not is_canvas_note(node)]
    return [
        *(
            _Need(plugin_id, f"Step {step['id']!r}", step["id"])
            for step in steps
            for plugin_id in _known(partial(_of_step, step["data"], app))
        ),
        *(
            _Need(plugin_id, f"Agent {ref!r}", None)
            for ref, package in (document.get("agent_packages") or {}).items()
            for plugin_id in _known(partial(_of_agent, package, app))
        ),
    ]


def plugin_report(context: RequestContext, app: Mapping[str, Any], plugins: InstalledPlugins) -> PluginReport:
    """An error for each step and Agent whose plugin is not installed.

    Precondition: ``app`` is the ``app.yaml`` of a folder that packs, with a well-formed graph.
    """
    needs = _needs(app, plugins)
    missing = plugins.missing(context, sorted({need.plugin_id for need in needs})) if needs else ()
    if missing is None:
        message = "Dify could not look up the installed plugins, so missing ones are not reported. Check again later"
        return PluginReport([FolderIssue(FolderIssueCode.PLUGINS_UNKNOWN, message, APP_FILE)], ())
    issues = [
        FolderIssue(
            FolderIssueCode.PLUGIN_MISSING,
            f"{need.who} needs the plugin {need.plugin_id!r}, which is not installed here",
            APP_FILE,
            need.node_id,
            () if need.node_id is None else ("nodes", need.node_id),
        )
        for need in needs
        if need.plugin_id in missing
    ]
    return PluginReport(issues, tuple(sorted(missing)))
