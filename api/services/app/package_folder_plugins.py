"""Which plugins the steps and Agents of an app folder need, and which of them the workspace does not have."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol

from werkzeug.exceptions import NotFound

from core.workflow.llm_environment_variable import should_resolve_llm_model_selector
from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from services.agent.dependency_service import extract_agent_soul_dependencies
from services.app.package_folder import APP_FILE
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.plugin.dependencies_analysis import DependenciesAnalysisService

# An Agent's skills and files are listed by name only in a folder, and need no plugin.
_ASSET_LISTS: Final = frozenset({"config_skills", "config_files"})


class InstalledPlugins(Protocol):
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


def _known(read: Callable[[], Iterable[object]]) -> list[str]:
    """What ``read`` finds; nothing for settings that cannot be read, which other checks report."""
    try:
        return sorted({plugin_id for plugin_id in read() if isinstance(plugin_id, str) and plugin_id})
    except (ValueError, NotFound):
        return []


def _of_step(data: Mapping[str, Any]) -> list[str]:
    # An environment variable chooses the model, so the one the step names itself is not used.
    if should_resolve_llm_model_selector(data.get("model_selector")):
        return []
    return _known(lambda: DependenciesAnalysisService.extract_node_dependencies(data))


def _of_agent(package: Mapping[str, Any]) -> list[str]:
    soul = {key: value for key, value in package["soul"].items() if key not in _ASSET_LISTS}
    return _known(lambda: extract_agent_soul_dependencies(AgentSoulConfig.model_validate(soul)))


def _needs(app: Mapping[str, Any]) -> list[_Need]:
    nodes = app["workflow"]["graph"]["nodes"]
    return [
        *(_Need(plugin_id, f"Step {n['id']!r}", n["id"]) for n in nodes for plugin_id in _of_step(n["data"])),
        *(
            _Need(plugin_id, f"Agent {ref!r}", None)
            for ref, package in (app.get("agent_packages") or {}).items()
            for plugin_id in _of_agent(package)
        ),
    ]


def plugin_report(context: RequestContext, app: Mapping[str, Any], plugins: InstalledPlugins) -> PluginReport:
    """An error for each step and Agent whose plugin is not installed.

    Precondition: ``app`` is the ``app.yaml`` of a folder that packs, with a well-formed graph.
    """
    needs = _needs(app)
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
