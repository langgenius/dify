"""The two forms an app folder has: a workflow with its Agents, or one standalone Agent.

``AppForm`` holds every difference between them. ``form_of`` picks the form by the app's mode.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, override

from domain.app_folder.document import (
    AGENT_KEY,
    AGENT_PACKAGES_KEY,
    APP_FILE,
    METADATA_KEY,
    MODE_KEY,
    NAME_KEY,
    SOUL_KEY,
    WORKSPACE_SKILLS_KEY,
    AppFolder,
    FolderProblem,
    JsonMapping,
    mapping,
    package_ref,
)
from domain.workflow.agent_node import AGENT_PACKAGE_REF_KEY
from libs.canonical_json import same_value

AGENTS_DIR: Final = "agents"
_AGENT_MODE: Final = "agent"
_FOLDER_NAME_JUNK: Final = re.compile(r"[^\w]+")
# The settings a standalone Agent shares with its app.
_AGENT_SETTINGS_OF_APP: Final = (NAME_KEY, "description", "icon_type", "icon", "icon_background")

type SubjectKey = tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Subject:
    """A part of an app a person would name, and its value."""

    label: str
    value: object


class AppForm:
    """Where a workflow's Agents are in its folder, and what the folder lets an editor do with them."""

    drops_shared_skills: bool = True

    def home(self, ref: str) -> str:
        """The path before an Agent's own ``skills``, ``files`` and ``workspace_skills``."""
        return f"{AGENTS_DIR}/{ref}/"

    def agent_names(self, folder: AppFolder, like: AppFolder | None) -> dict[str, str]:
        """The folder name of each Agent package; ``like``, a sent folder, keeps the names it uses."""
        return _unique_names(folder.agent_packages, keep={} if like is None else _names_used_in(like, folder))

    def shown_package(self, package: dict[str, Any]) -> dict[str, Any]:
        """An Agent's package without what the folder shows elsewhere."""
        return package

    def packed_package(self, package: dict[str, Any], folder: AppFolder) -> dict[str, Any]:
        """``shown_package`` undone, from the folder's ``app.yaml``."""
        return package

    def problems(self, current: AppFolder, sent: AppFolder) -> list[FolderProblem]:
        """What only this form does not let a sent ``app.yaml`` change."""
        known = saved_agents(sent, current)
        users: dict[str, list[str]] = {}
        for user, ref in sent.agent_users().items():
            users.setdefault(ref, []).append(str(user))
        return [
            FolderProblem(
                APP_FILE,
                f"steps {', '.join(steps)} share the Agent {ref!r}, but each step has its own: give each one a "
                f"{AGENT_PACKAGE_REF_KEY} and an entry in {AGENT_PACKAGES_KEY} of its own",
            )
            for ref, steps in users.items()
            if len(steps) > 1 and ref not in known
        ]

    def subjects(self, name: str, package: object) -> dict[SubjectKey, Subject]:
        """What a person would name in an Agent's package."""
        return {(AGENT_PACKAGES_KEY, name): Subject(f"Agent {name}", package)}


class StandaloneAgentForm(AppForm):
    """The app is one Agent: its skills and files are at the root, and it has the app's name and icon."""

    drops_shared_skills: bool = False

    @override
    def home(self, ref: str) -> str:
        return ""

    @override
    def agent_names(self, folder: AppFolder, like: AppFolder | None) -> dict[str, str]:
        return {ref: ref for ref in folder.agent_packages}

    @override
    def shown_package(self, package: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in package.items() if key != METADATA_KEY}

    @override
    def packed_package(self, package: dict[str, Any], folder: AppFolder) -> dict[str, Any]:
        settings = folder.settings
        shared = {key: settings[key] for key in _AGENT_SETTINGS_OF_APP if settings.get(key) is not None}
        return {METADATA_KEY: shared, **package}

    @override
    def problems(self, current: AppFolder, sent: AppFolder) -> list[FolderProblem]:
        agent = current.app.get(AGENT_KEY)
        if agent != sent.app.get(AGENT_KEY):
            return [FolderProblem(APP_FILE, f"{AGENT_KEY} must stay {agent!r}")]
        return [
            FolderProblem(APP_FILE, message)
            for ref, package in sent.agent_packages.items()
            for refused, message in (
                (
                    _changes_shared_skills(mapping(current.agent_packages.get(ref)), mapping(package)),
                    f"{WORKSPACE_SKILLS_KEY} is read only here. Keep it as exported, and export again if the "
                    "skills were changed since; set.roster_agent.skill chooses them",
                ),
                (
                    METADATA_KEY in mapping(package),
                    f"{METADATA_KEY} is not set here; the name and icon are in app",
                ),
            )
            if refused
        ]

    @override
    def subjects(self, name: str, package: object) -> dict[SubjectKey, Subject]:
        parts = mapping(package)
        named = {**mapping(parts.get(SOUL_KEY)), **{key: parts[key] for key in parts if key != SOUL_KEY}}
        return {(AGENT_PACKAGES_KEY, key): Subject(f"agent {key}", value) for key, value in named.items()}


WORKFLOW_FORM: Final = AppForm()
STANDALONE_AGENT_FORM: Final = StandaloneAgentForm()


def form_of(folder: AppFolder) -> AppForm:
    return STANDALONE_AGENT_FORM if folder.settings.get(MODE_KEY) == _AGENT_MODE else WORKFLOW_FORM


def saved_agents(sent: AppFolder, saved: AppFolder) -> dict[str, str]:
    """The saved name of each Agent in ``sent``, when everything that uses the Agent used that saved one.

    An Agent that steps with different saved Agents use has none: what is private to one must not reach the others.
    """
    saved_users = saved.agent_users()
    used: dict[str, set[str | None]] = {}
    for user, ref in sent.agent_users().items():
        used.setdefault(ref, set()).add(saved_users.get(user))
    return {ref: name for ref, found in used.items() for name in found if len(found) == 1 and name is not None}


def _changes_shared_skills(saved: JsonMapping, sent: JsonMapping) -> bool:
    shared = sent.get(WORKSPACE_SKILLS_KEY)
    return shared is not None and not same_value(shared, saved.get(WORKSPACE_SKILLS_KEY))


def _names_used_in(sent: AppFolder, folder: AppFolder) -> dict[str, str]:
    """The name ``sent`` gives each Agent of ``folder``, by the steps that use it."""
    # A sent step may leave out what makes it an Agent step, so any step that names a package counts.
    named = {step_id: ref for step_id, data in sent.steps() if (ref := package_ref(data)) is not None}
    return {ref: named[user] for user, ref in folder.agent_users().items() if user in named}


def _unique_names(packages: Mapping[str, Any], *, keep: Mapping[str, str]) -> dict[str, str]:
    """Folder name per package reference, unique ignoring case.

    A name in ``keep`` stays only when no other reference took it first, so two packages never share a folder. Other
    Agents are named after their ``metadata.name``.
    """
    names: dict[str, str] = {}
    taken: set[str] = set()

    def claim(ref: str, name: str) -> None:
        names[ref] = name
        taken.add(name.casefold())

    for ref, name in keep.items():
        if ref in packages and name.casefold() not in taken:
            claim(ref, name)
    for ref, package in packages.items():
        if ref not in names:
            title = mapping(mapping(package).get(METADATA_KEY)).get(NAME_KEY)
            base = _FOLDER_NAME_JUNK.sub("-", str(title or ref).lower()).strip("-_") or ref
            candidates = (base if suffix == 1 else f"{base}-{suffix}" for suffix in range(1, len(packages) + 2))
            claim(ref, next(candidate for candidate in candidates if candidate.casefold() not in taken))
    return names
