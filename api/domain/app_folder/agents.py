"""What a sent folder's Agents get from the saved ones: hidden settings, shared skill files and tool ids.

``forms.saved_agents`` decides which saved Agent a sent one is. Which settings are hidden is not decided here; the
caller passes that rule in.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any, Final

from domain.app_folder.document import (
    METADATA_KEY,
    NAME_KEY,
    SOUL_KEY,
    WORKSPACE_SKILLS_KEY,
    AppFolder,
    items,
    mapping,
)
from domain.app_folder.forms import form_of, saved_agents
from libs.canonical_json import canonical

type Settings = Mapping[str, Any]

_TOOLS_KEY: Final = "tools"
_CLI_TOOLS_KEY: Final = "cli_tools"
_ID_KEY: Final = "id"


def with_agent_settings(folder: AppFolder, change: Callable[[Settings], Settings]) -> AppFolder:
    """``folder`` with the settings of each Agent replaced. Precondition: the server made it."""
    if not folder.agent_packages:
        return folder
    return folder.with_agent_packages(
        {
            ref: {**package, SOUL_KEY: change(mapping(package.get(SOUL_KEY)))}
            for ref, package in folder.agent_packages.items()
        }
    )


def with_saved_agent_parts(
    sent: AppFolder, saved: AppFolder, restored: Callable[[Settings, Settings], Settings]
) -> AppFolder:
    """``sent`` with what each Agent leaves out as its saved Agent has it.

    ``restored(saved settings, sent settings)`` gives an Agent's settings with the hidden ones back. A list of shared
    skills left out comes back with their files. An Agent without one saved Agent gets nothing.
    Precondition: the graph of ``sent`` is completed, so that every Agent step is known as one.
    """
    if not sent.agent_packages:
        return sent
    packages = _saved_packages(sent, saved)
    completed = {
        ref: _completed(package, packages.get(ref, {}), restored)
        if isinstance(package, dict) and isinstance(package.get(SOUL_KEY), dict)
        else package
        for ref, package in sent.agent_packages.items()
    }
    return replace(sent.with_agent_packages(completed), files={**_kept_shared_skill_files(sent, saved), **sent.files})


def unconnected_agent_settings(
    folder: AppFolder, saved: AppFolder, unconnected: Callable[[Settings, Settings], list[str]]
) -> dict[str, list[str]]:
    """By Agent, what ``unconnected(saved settings, settings)`` names: private items nothing saved belongs to."""
    packages = _saved_packages(folder, saved)
    found = {
        ref: unconnected(mapping(packages.get(ref, {}).get(SOUL_KEY)), mapping(mapping(package).get(SOUL_KEY)))
        for ref, package in folder.agent_packages.items()
    }
    return {ref: settings for ref, settings in found.items() if settings}


def with_saved_cli_tool_ids(sent: Settings, saved: Settings) -> Settings:
    """``sent`` with the id of the saved tool of the same name for each tool sent without one.

    A name two saved or two such sent tools have says nothing.
    """
    tools, saved_tools = _cli_tools(sent), _cli_tools(saved)
    taken = {canonical(tool.get(_ID_KEY)) for tool in tools if isinstance(tool, dict)}
    free: dict[object, list[str]] = {}
    for tool in saved_tools:
        if tool.get(_ID_KEY) and canonical(tool[_ID_KEY]) not in taken:
            free.setdefault(tool.get(NAME_KEY), []).append(tool[_ID_KEY])
    unnamed: dict[object, list[int]] = {}
    for position, tool in enumerate(tools):
        if isinstance(tool, dict) and not tool.get(_ID_KEY):
            unnamed.setdefault(canonical(tool.get(NAME_KEY)), []).append(position)
    return _with_cli_tool_ids(
        sent,
        {
            positions[0]: ids[0]
            for name, ids in free.items()
            if name and len(ids) == 1 and len(positions := unnamed.get(canonical(name), [])) == 1
        },
    )


def with_new_cli_tool_ids(settings: Settings, saved: Settings, new_ids: Iterable[str]) -> Settings:
    """``settings`` with an id for each tool that has none; one still as it was saved without an id is left alone."""
    saved_tools = _cli_tools(saved)
    unnamed = [
        position
        for position, tool in enumerate(_cli_tools(settings))
        if isinstance(tool, dict) and not tool.get(_ID_KEY) and tool not in saved_tools
    ]
    # Not strict: there may be more ids on offer than tools.
    return _with_cli_tool_ids(settings, dict(zip(unnamed, new_ids, strict=False)))


def _completed(
    package: dict[str, Any], saved: dict[str, Any], restored: Callable[[Settings, Settings], Settings]
) -> dict[str, Any]:
    completed = {**saved, **package}
    metadata, saved_metadata = completed.get(METADATA_KEY), saved.get(METADATA_KEY)
    if isinstance(metadata, dict) and isinstance(saved_metadata, dict):
        completed[METADATA_KEY] = {**saved_metadata, **metadata}
    completed[SOUL_KEY] = restored(mapping(saved.get(SOUL_KEY)), package[SOUL_KEY])
    return completed


def _saved_packages(sent: AppFolder, saved: AppFolder) -> dict[str, dict[str, Any]]:
    return {ref: mapping(saved.agent_packages.get(name)) for ref, name in saved_agents(sent, saved).items()}


def _kept_shared_skill_files(sent: AppFolder, saved: AppFolder) -> dict[str, bytes]:
    """The saved shared skill files of each Agent that leaves its list of them out, where the Agent has them now."""
    form, names = form_of(saved), saved_agents(sent, saved)
    homes = [
        (f"{form.home(names[ref])}{WORKSPACE_SKILLS_KEY}/", f"{form.home(ref)}{WORKSPACE_SKILLS_KEY}/")
        for ref, package in sent.agent_packages.items()
        if ref in names and WORKSPACE_SKILLS_KEY not in mapping(package)
    ]
    return {
        f"{home}{path.removeprefix(saved_home)}": data
        for saved_home, home in homes
        for path, data in saved.files.items()
        if path.startswith(saved_home)
    }


def _with_cli_tool_ids(settings: Settings, ids: Mapping[int, str]) -> Settings:
    if not ids:
        return settings
    tools = [{**tool, _ID_KEY: ids[at]} if at in ids else tool for at, tool in enumerate(_cli_tools(settings))]
    return {**settings, _TOOLS_KEY: {**mapping(settings.get(_TOOLS_KEY)), _CLI_TOOLS_KEY: tools}}


def _cli_tools(settings: Settings) -> list[Any]:
    return items(mapping(settings.get(_TOOLS_KEY)).get(_CLI_TOOLS_KEY))
