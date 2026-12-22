"""An App package (``.ifpkg``) as a folder an agent can edit, and the folder back as a package.

The folder holds what a person would edit and nothing the server makes:

  app.yaml                                    the App DSL; Agents' skills and files listed by name only
  agents/<agent>/skills/<skill>/...           an Agent's own skills, unzipped
  agents/<agent>/workspace_skills/<skill>/... shared skills the Agent uses, read only here
  agents/<agent>/files/<file>                 an Agent's files
  icons/<icon>                                image icons of the app and its Agents, by their package name

The folder of a standalone Agent is the same without ``agents/<agent>/``, since it has one Agent. ``_FolderForm`` holds
every difference between the two.

Invariants:
- Packing a folder and unpacking the package gives the same folder back.
- Every folder path is accounted for: packing either uses it or reports it. Nothing is dropped silently.
- Server-made values never travel in the folder: resource ids, sizes, checksums, Agent session generations
  and the web page's settings (``site``). Packing refuses them instead of ignoring them.
- What an Agent's settings show is decided by ``services.agent.editing_view`` alone.
- Folder paths obey the folder upload's path rules (``StrictPathPolicy``), on export as on check.
"""

from __future__ import annotations

import hashlib
import io
import mimetypes
import posixpath
import re
import unicodedata
import zipfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Final, override
from uuid import uuid4

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from constants.dsl_version import CURRENT_APP_DSL_VERSION
from domain.workflow.agent_node import AGENT_NODE_KIND, AGENT_NODE_VERSION, iter_agent_v2_nodes
from enums import IconType
from libs.archive_writer import ArchiveEntry, ArchivePathError, StrictPathPolicy
from services.agent.editing_view import refused_settings, shown_settings, unconnected_settings, with_hidden_settings
from services.agent.package_resource import package_file_extension
from services.agent.package_store import package_icon_ids
from services.agent.roster_package_entities import (
    ROSTER_AGENT_PACKAGE_FORMAT,
    ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
    AgentPackageResources,
    PackageIcon,
    PackageSkillScope,
    RosterAgentPackageApp,
    RosterAgentPackageFile,
    RosterAgentPackageManifest,
    RosterAgentPackageSkill,
)
from services.agent.roster_package_reader import load_package_yaml
from services.app_package_service import AppPackageManifest
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_version import check_version_compatibility
from services.entities.dsl_entities import ImportStatus
from services.workflow.agent_job_fields import with_settings_in_job, with_settings_once
from services.workflow.graph_check import well_formed_parts
from services.workflow.graph_completion import CANVAS_VIEW_KEY, ToolDefaultsOf, complete_graph, no_tool_defaults
from services.workflow.http_keys import TypedKey, without_saved_key
from services.workflow.kept_values import canonical

type Folder = Mapping[str, bytes]

APP_FILE: Final = "app.yaml"
MANIFEST_FILE: Final = "manifest.yaml"
AGENTS_DIR: Final = "agents"
FILES_DIR: Final = "files"
ICONS_DIR: Final = "icons"
SKILL_ENTRY_FILE: Final = "SKILL.md"
NOT_EDITED_KEYS: Final = ("site",)

_APP_FORMAT: Final = "dify.app"
_APP_FORMAT_VERSION: Final = 2
_APP_KEY: Final = "app"
_MODE_KEY: Final = "mode"
_VERSION_KEY: Final = "version"
_WORKFLOW_KEY: Final = "workflow"
_GRAPH_KEY: Final = "graph"
_AGENT_PACKAGES_KEY: Final = "agent_packages"
_DEPENDENCIES_KEY: Final = "dependencies"
_SOUL_KEY: Final = "soul"
_METADATA_KEY: Final = "metadata"
_TOOLS_KEY: Final = "tools"
_DIFY_TOOLS_KEY: Final = "dify_tools"
_CLI_TOOLS_KEY: Final = "cli_tools"
_ID_KEY: Final = "id"
# A folder never says which account a tool uses, so a packed tool says it has none.
_CREDENTIAL_TYPE_KEY: Final = "credential_type"
_NO_CREDENTIAL: Final = "unauthorized"
_CONFIG_SKILLS_KEY: Final = "config_skills"
_CONFIG_FILES_KEY: Final = "config_files"
_WORKSPACE_SKILLS_KEY: Final = "workspace_skills"
_PACKAGE_REF_KEY: Final = "package_ref"
_AGENT_BINDING_KEY: Final = "agent_binding"
_AGENT_JOB_KEY: Final = "agent_job"
_USES_AN_AGENT: Final = (
    f"a step uses one with type agent, version {AGENT_NODE_VERSION!r}, agent_node_kind {AGENT_NODE_KIND} "
    "and the Agent's name in agent_binding.package_ref"
)
_NODE_SESSION_GENERATION_KEY: Final = "agent_session_generation"
_JOB_SESSION_GENERATION_KEY: Final = "session_generation"
_NAME_KEY: Final = "name"
_IS_MISSING_KEY: Final = "is_missing"
_FILE_ID_KEY: Final = "file_id"
_ICON_KEY: Final = "icon"
_ICON_TYPE_KEY: Final = "icon_type"
_ICON_PREFIX: Final = "i"
_IMAGE_ICON_TYPE: Final = "image"
_AGENT_KEY: Final = "agent"
_AGENT_MODE: Final = "agent"
# The settings a standalone Agent shares with its app.
_AGENT_SETTINGS_OF_APP: Final = (_NAME_KEY, "description", _ICON_TYPE_KEY, _ICON_KEY, "icon_background")
# Packing writes these on every present skill or file entry, so a folder that sets them is refused.
_SERVER_ENTRY_FIELDS: Final = (_FILE_ID_KEY, "size", "hash", "description")
_FILE_KIND_KEY: Final = "file_kind"
_MIME_TYPE_KEY: Final = "mime_type"
_UPLOAD_FILE_KIND: Final = "upload_file"
_TOOL_FILE_KIND: Final = "tool_file"
_ZIP_MIME: Final = "application/zip"
_DEFAULT_MIME: Final = "application/octet-stream"
_FOLDER_NAME_JUNK: Final = re.compile(r"[^\w]+")
_FIXED_ZIP_TIME: Final = (1980, 1, 1, 0, 0, 0)
_SKILL_ID_PREFIX: Final = "s"
_FILE_ID_PREFIX: Final = "f"
_SKILL_EXTENSION: Final = ".zip"
_PARENT_SEGMENT: Final = ".."
_DEFAULT_SOURCE_HANDLE: Final = "source"
_REFUSED_VERSION_STATUSES: Final = frozenset({ImportStatus.FAILED, ImportStatus.PENDING})
_SKILL_ENTRY_DEFAULTS: Final = {_FILE_KIND_KEY: _TOOL_FILE_KIND, _MIME_TYPE_KEY: _ZIP_MIME}


@dataclass(frozen=True)
class FolderProblem:
    """Why a folder cannot become a package, or cannot be saved over its app; ``path`` is the folder path."""

    path: str
    message: str


class FolderRefusedError(Exception):
    def __init__(self, problems: list[FolderProblem]) -> None:
        super().__init__("; ".join(f"{problem.path}: {problem.message}" for problem in problems))
        self.problems = problems


class _ReadableDumper(yaml.SafeDumper):
    """Writes prompts and code as readable lines instead of one escaped string, and never an alias: the package
    reader refuses them, so a value used twice is written twice."""

    @override
    def ignore_aliases(self, data: object) -> bool:
        return True


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


_ReadableDumper.add_representer(str, _represent_str)


def dump_yaml(data: object) -> bytes:
    """``data`` as YAML, keys in their given order, multi-line strings as literal blocks."""
    return yaml.dump(data, Dumper=_ReadableDumper, allow_unicode=True, sort_keys=False, width=1000).encode()


def zip_folder(folder: Folder) -> bytes:
    """The same folder always gives the same bytes: sorted names and a fixed date."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for path in sorted(folder):
            info = zipfile.ZipInfo(path, _FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, folder[path])
    return out.getvalue()


def load_app_document(folder: Folder) -> dict[str, Any]:
    """The folder's ``app.yaml`` as a mapping, read with the package reader's strict YAML rules.

    Raises FolderRefusedError when it is missing, over the DSL size limit, not YAML the package reader
    accepts (duplicate keys, aliases, non-string keys), or not a mapping.
    """
    content = folder.get(APP_FILE)
    if content is None:
        raise FolderRefusedError([FolderProblem(APP_FILE, "is missing")])
    if dsl_content_size(content) > DSL_MAX_SIZE:
        raise FolderRefusedError([FolderProblem(APP_FILE, f"is over {DSL_MAX_SIZE // (1024 * 1024)} MB")])
    try:
        data = load_package_yaml(content)
    except (yaml.YAMLError, ValueError) as error:
        raise FolderRefusedError([FolderProblem(APP_FILE, _yaml_problem(error))]) from error
    if not isinstance(data, dict):
        raise FolderRefusedError([FolderProblem(APP_FILE, "must be a YAML mapping")])
    return data


def _yaml_problem(error: yaml.YAMLError | ValueError) -> str:
    """What is wrong and on which line, without quoting the file, whose values may be secret."""
    if not isinstance(error, yaml.MarkedYAMLError):
        return str(error).splitlines()[0]
    problem = error.problem or error.context or "is not valid YAML"
    mark = error.problem_mark or error.context_mark
    return problem if mark is None else f"{problem} (line {mark.line + 1}, column {mark.column + 1})"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _segment(name: object) -> str | None:
    """``name`` as one NFC path segment, or None when it cannot be one."""
    if not isinstance(name, str) or name in {"", ".", _PARENT_SEGMENT}:
        return None
    if any(char in "/\\" or ord(char) < 0x20 for char in name):
        return None
    return unicodedata.normalize("NFC", name)


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _graph(app: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(_mapping(app.get(_WORKFLOW_KEY)).get(_GRAPH_KEY))


def _agent_steps(app: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every native Agent step, packaged or a roster link, with its id and mutable data."""
    return ((node_id, data) for node_id, data in iter_agent_v2_nodes(_graph(app)) if isinstance(data, dict))


def _package_ref(data: Mapping[str, Any]) -> str | None:
    """The Agent package a step uses; None for a roster link, which names a roster Agent instead."""
    reference = _mapping(data.get(_AGENT_BINDING_KEY)).get(_PACKAGE_REF_KEY)
    return reference if isinstance(reference, str) else None


def _agent_users(app: Mapping[str, Any]) -> dict[str | None, str]:
    """What uses each packaged Agent, with the Agent's name: every step by its id, a standalone Agent's app as None."""
    of_app = _mapping(app.get(_AGENT_KEY)).get(_PACKAGE_REF_KEY)
    users: dict[str | None, str] = {
        node_id: ref for node_id, data in _agent_steps(app) if (ref := _package_ref(data)) is not None
    }
    if isinstance(of_app, str):
        users[None] = of_app
    return users


def _session_generations(data: Mapping[str, Any]) -> list[str]:
    """The server-made session generation fields a step carries."""
    on_node = [_NODE_SESSION_GENERATION_KEY] if _NODE_SESSION_GENERATION_KEY in data else []
    on_job = (
        [f"{_AGENT_JOB_KEY}.{_JOB_SESSION_GENERATION_KEY}"]
        if _JOB_SESSION_GENERATION_KEY in _mapping(data.get(_AGENT_JOB_KEY))
        else []
    )
    return [*on_node, *on_job]


def _drop_session_generations(data: dict[str, Any]) -> None:
    data.pop(_NODE_SESSION_GENERATION_KEY, None)
    job = data.get(_AGENT_JOB_KEY)
    if isinstance(job, dict):
        job.pop(_JOB_SESSION_GENERATION_KEY, None)


def _agent_folder_names(packages: Mapping[str, Any], *, keep: Mapping[str, str]) -> dict[str, str]:
    """Folder name per package reference, unique ignoring case.

    ``keep`` proposes names by reference, from a folder already sent. A proposed name is kept only when no
    other reference took it first, so two packages never share a folder. Other Agents are named after
    their ``metadata.name``.
    """
    names: dict[str, str] = {}
    taken: set[str] = set()

    def claim(ref: str, base: str) -> None:
        candidates = (base if suffix == 1 else f"{base}-{suffix}" for suffix in range(1, len(packages) + 2))
        name = next(candidate for candidate in candidates if candidate.casefold() not in taken)
        names[ref] = name
        taken.add(name.casefold())

    for ref, name in keep.items():
        if ref in packages and name.casefold() not in taken:
            names[ref] = name
            taken.add(name.casefold())
    for ref, package in packages.items():
        if ref not in names:
            title = _mapping(_mapping(package).get(_METADATA_KEY)).get(_NAME_KEY)
            claim(ref, _FOLDER_NAME_JUNK.sub("-", str(title or ref).lower()).strip("-_") or ref)
    return names


def _implied_file_fields(name: str) -> dict[str, str]:
    """What packing writes for a file that ``app.yaml`` lists by name only."""
    return {_FILE_KIND_KEY: _UPLOAD_FILE_KIND, _MIME_TYPE_KEY: mimetypes.guess_type(name)[0] or _DEFAULT_MIME}


def _folder_entry(item: dict[str, Any], implied: Mapping[str, str]) -> dict[str, Any]:
    """An Agent's skill or file entry without what packing makes; a missing one stays as it is."""
    if item.get(_IS_MISSING_KEY):
        return item
    return {
        key: value
        for key, value in item.items()
        if key not in (*_SERVER_ENTRY_FIELDS, _IS_MISSING_KEY) and implied.get(key) != value
    }


def _unzip_skill(content: bytes, root: str) -> dict[str, bytes]:
    """A packaged skill's files under ``root``. Raises ValueError for a member path that leaves the skill."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        unsafe = [
            info.filename
            for info in infos
            if info.filename.startswith("/") or "\\" in info.filename or _PARENT_SEGMENT in info.filename.split("/")
        ]
        if unsafe:
            raise ValueError(f"{root}: unsafe path {unsafe[0]!r} in a packaged skill")
        return {f"{root}/{posixpath.normpath(info.filename)}": archive.read(info) for info in infos}


def path_problems(folder: Folder) -> list[FolderProblem]:
    """The folder paths a folder upload would refuse; empty when every path is accepted."""
    try:
        StrictPathPolicy().admit([ArchiveEntry(path, lambda: iter(())) for path in folder])
    except ArchivePathError as error:
        return [FolderProblem(error.path, str(error))]
    return []


def _icon_owners(app: Mapping[str, Any], packages: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [_mapping(app.get(_APP_KEY)), *(_mapping(_mapping(p).get(_METADATA_KEY)) for p in packages.values())]


def _number_icons(app: Mapping[str, Any], packages: Mapping[str, Any]) -> dict[str, str]:
    """Rename the image icons in the order of ``packages``, so one picture has one name however it was sent.

    Postcondition: ``app`` and ``packages`` use the new ids, which are returned by the old ones.
    """
    owners = _icon_owners(app, packages)
    numbered = {
        icon: f"{_ICON_PREFIX}_{number:06d}" for number, icon in enumerate(dict.fromkeys(package_icon_ids(owners)), 1)
    }
    for owner in owners:
        if package_icon_ids([owner]):
            owner[_ICON_KEY] = numbered[owner[_ICON_KEY]]
    return numbered


class _FolderForm:
    """Where a workflow's Agents are in its folder, and how its package lists them."""

    drops_shared_skills: bool = True

    def home(self, ref: str) -> str:
        """The path before an Agent's own ``skills``, ``files`` and ``workspace_skills``."""
        return f"{AGENTS_DIR}/{ref}/"

    def names(self, app: Mapping[str, Any], like: Mapping[str, Any] | None) -> dict[str, str]:
        """The folder name of each Agent package; ``like`` keeps those of a folder already sent."""
        # A sent step may leave out what makes it an Agent step, so any step that names a package counts.
        steps = _items(_graph(like).get("nodes")) if like is not None else []
        sent = {
            step["id"]: ref
            for step in steps
            if isinstance(step, dict)
            and isinstance(step.get("id"), str)
            and (ref := _package_ref(_mapping(step.get("data")))) is not None
        }
        keep = {ref: sent[user] for user, ref in _agent_users(app).items() if user in sent}
        return _agent_folder_names(_mapping(app.get(_AGENT_PACKAGES_KEY)), keep=keep)

    def read_manifest(self, data: object, app: Mapping[str, Any]) -> _Contents:
        manifest = AppPackageManifest.model_validate(data)
        return _Contents(manifest.agent_resources, manifest.icons)

    def write_manifest(self, app_member: RosterAgentPackageApp, contents: _Contents) -> BaseModel:
        return AppPackageManifest(
            format=_APP_FORMAT,
            format_version=_APP_FORMAT_VERSION,
            apps=[app_member],
            agent_resources=dict(contents.agents),
            icons=contents.icons,
        )

    def shown_package(self, package: dict[str, Any]) -> dict[str, Any]:
        """An Agent's package without what the folder shows elsewhere."""
        return package

    def packed_package(self, package: dict[str, Any], app: Mapping[str, Any]) -> dict[str, Any]:
        """``shown_package`` undone, from the folder's ``app.yaml``."""
        return package

    def problems(self, current: Mapping[str, Any], sent: Mapping[str, Any]) -> list[FolderProblem]:
        """What only this form does not let a sent ``app.yaml`` change."""
        saved_refs = _saved_refs(sent, current)
        users: dict[str, list[str]] = {}
        for user, ref in _agent_users(sent).items():
            users.setdefault(ref, []).append(str(user))
        return [
            FolderProblem(
                APP_FILE,
                f"steps {', '.join(steps)} share the Agent {ref!r}, but each step has its own: give each one a "
                f"{_PACKAGE_REF_KEY} and an entry in {_AGENT_PACKAGES_KEY} of its own",
            )
            for ref, steps in users.items()
            if len(steps) > 1 and ref not in saved_refs
        ]

    def subjects(self, name: str, package: object) -> dict[tuple[str, ...], _Subject]:
        """What a person would name in an Agent's package."""
        return {(_AGENT_PACKAGES_KEY, name): _Subject(f"Agent {name}", package)}


class _StandaloneAgentForm(_FolderForm):
    """The app is one Agent: its skills and files are at the root, and it has the app's name and icon."""

    drops_shared_skills: bool = False

    @override
    def home(self, ref: str) -> str:
        return ""

    @override
    def names(self, app: Mapping[str, Any], like: Mapping[str, Any] | None) -> dict[str, str]:
        return {ref: ref for ref in _mapping(app.get(_AGENT_PACKAGES_KEY))}

    @override
    def read_manifest(self, data: object, app: Mapping[str, Any]) -> _Contents:
        manifest = RosterAgentPackageManifest.model_validate(data)
        return _Contents({app[_AGENT_KEY][_PACKAGE_REF_KEY]: manifest}, manifest.icons)

    @override
    def write_manifest(self, app_member: RosterAgentPackageApp, contents: _Contents) -> BaseModel:
        if len(contents.agents) != 1:
            raise FolderRefusedError([FolderProblem(APP_FILE, "needs its one Agent in agent and agent_packages")])
        [agent] = contents.agents.values()
        return RosterAgentPackageManifest(
            format=ROSTER_AGENT_PACKAGE_FORMAT,
            format_version=ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
            apps=[app_member],
            skills=agent.skills,
            files=agent.files,
            icons=contents.icons,
        )

    @override
    def shown_package(self, package: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in package.items() if key != _METADATA_KEY}

    @override
    def packed_package(self, package: dict[str, Any], app: Mapping[str, Any]) -> dict[str, Any]:
        settings = _mapping(app.get(_APP_KEY))
        shared = {key: settings[key] for key in _AGENT_SETTINGS_OF_APP if settings.get(key) is not None}
        return {_METADATA_KEY: shared, **package}

    @override
    def problems(self, current: Mapping[str, Any], sent: Mapping[str, Any]) -> list[FolderProblem]:
        if current.get(_AGENT_KEY) != sent.get(_AGENT_KEY):
            return [FolderProblem(APP_FILE, f"{_AGENT_KEY} must stay {current.get(_AGENT_KEY)!r}")]
        found: list[FolderProblem] = []
        for ref, package in _mapping(sent.get(_AGENT_PACKAGES_KEY)).items():
            saved = _mapping(_mapping(current.get(_AGENT_PACKAGES_KEY)).get(ref))
            shared = _mapping(package).get(_WORKSPACE_SKILLS_KEY)
            if shared is not None and canonical(shared) != canonical(saved.get(_WORKSPACE_SKILLS_KEY)):
                found.append(
                    FolderProblem(
                        APP_FILE,
                        f"{_WORKSPACE_SKILLS_KEY} is read only here; a person chooses an Agent's shared skills in Dify",
                    )
                )
            if _METADATA_KEY in _mapping(package):
                found.append(FolderProblem(APP_FILE, f"{_METADATA_KEY} is not set here; the name and icon are in app"))
        return found

    @override
    def subjects(self, name: str, package: object) -> dict[tuple[str, ...], _Subject]:
        parts = _mapping(package)
        named = {**_mapping(parts.get(_SOUL_KEY)), **{key: parts[key] for key in parts if key != _SOUL_KEY}}
        return {(_AGENT_PACKAGES_KEY, key): _Subject(f"agent {key}", value) for key, value in named.items()}


_WORKFLOW_FORM: Final = _FolderForm()
_STANDALONE_AGENT_FORM: Final = _StandaloneAgentForm()


def _form(app: Mapping[str, Any]) -> _FolderForm:
    mode = _mapping(app.get(_APP_KEY)).get(_MODE_KEY)
    return _STANDALONE_AGENT_FORM if mode == _AGENT_MODE else _WORKFLOW_FORM


def folder_of_package(package: bytes, *, like: Mapping[str, Any] | None = None) -> dict[str, bytes]:
    """The folder of an App package, as an agent gets it: ``unpacked_folder`` without what Agents hide."""
    return shown_folder(unpacked_folder(package, like=like))


def shown_folder(folder: Folder) -> dict[str, bytes]:
    """``folder`` without the Agent settings the folder does not show, and with each setting of an Agent step once.

    Its ``app.yaml`` is one the server made.
    """
    folder = _with_step_data(folder, with_settings_once)
    app = load_app_document(folder)
    packages = _mapping(app.get(_AGENT_PACKAGES_KEY))
    if not packages:
        return dict(folder)
    shown = {
        ref: {**package, _SOUL_KEY: shown_settings(_mapping(package.get(_SOUL_KEY)))}
        for ref, package in packages.items()
    }
    return {**folder, APP_FILE: dump_yaml({**app, _AGENT_PACKAGES_KEY: shown})}


def with_hidden_agent_settings(sent: Folder, saved: Folder) -> dict[str, bytes]:
    """``sent`` with the settings each step's Agent hides, or the sent folder leaves out, as ``saved`` has them.

    ``saved`` is the app's ``unpacked_folder``. An Agent that steps with different saved Agents use gets nothing, as it
    would reach each of those steps. A list of shared skills left out comes back with their files. A new CLI tool gets
    its id here, and one sent without its id takes the id of the only saved tool of that name.
    Preconditions: both have a readable ``app.yaml``, and the graph of ``sent`` is completed, so that every Agent step
    is known as one. A folder with no well-formed Agent comes back as sent.
    """
    app, saved_app = load_app_document(sent), load_app_document(saved)
    packages, saved_packages = _mapping(app.get(_AGENT_PACKAGES_KEY)), _saved_packages(app, saved_app)
    if not packages:
        return dict(sent)
    completed = {
        ref: _completed_package(package, saved_packages.get(ref, {}))
        if isinstance(package, dict) and isinstance(package.get(_SOUL_KEY), dict)
        else package
        for ref, package in packages.items()
    }
    return {
        **_kept_shared_skills(packages, saved, saved_refs=_saved_refs(app, saved_app), form=_form(saved_app)),
        **sent,
        APP_FILE: dump_yaml({**app, _AGENT_PACKAGES_KEY: completed}),
    }


def _completed_package(package: dict[str, Any], saved: Mapping[str, Any]) -> dict[str, Any]:
    completed = {**saved, **package}
    metadata, saved_metadata = completed.get(_METADATA_KEY), saved.get(_METADATA_KEY)
    if isinstance(metadata, dict) and isinstance(saved_metadata, dict):
        completed[_METADATA_KEY] = {**saved_metadata, **metadata}
    completed[_SOUL_KEY] = _completed_soul(package[_SOUL_KEY], _mapping(saved.get(_SOUL_KEY)))
    return completed


def _kept_shared_skills(
    packages: Mapping[str, Any], saved: Folder, *, saved_refs: Mapping[str, str], form: _FolderForm
) -> dict[str, bytes]:
    """The saved shared skill files of each Agent that leaves its list of them out, where the Agent has them now."""
    shared = f"{PackageSkillScope.WORKSPACE.folder}/"
    homes = [
        (f"{form.home(saved_refs[ref])}{shared}", f"{form.home(ref)}{shared}")
        for ref, package in packages.items()
        if ref in saved_refs and _WORKSPACE_SKILLS_KEY not in _mapping(package)
    ]
    return {
        f"{home}{path.removeprefix(saved_home)}": data
        for saved_home, home in homes
        for path, data in saved.items()
        if path.startswith(saved_home)
    }


def unconnected_agent_settings(folder: Folder, saved: Folder) -> dict[str, list[str]]:
    """By Agent, each tool, secret or contact of ``folder`` that is none of its saved ones, so nothing private stays.

    ``folder`` is a ``with_hidden_agent_settings`` over ``saved``.
    """
    app = load_app_document(folder)
    saved_packages = _saved_packages(app, load_app_document(saved))
    found = {
        ref: unconnected_settings(
            _mapping(saved_packages.get(ref, {}).get(_SOUL_KEY)), _mapping(_mapping(package).get(_SOUL_KEY))
        )
        for ref, package in _mapping(app.get(_AGENT_PACKAGES_KEY)).items()
    }
    return {ref: settings for ref, settings in found.items() if settings}


def _saved_refs(app: Mapping[str, Any], saved_app: Mapping[str, Any]) -> dict[str, str]:
    """The saved name of each Agent in ``app``, when everything that uses the Agent used that saved one."""
    saved_users = _agent_users(saved_app)
    used: dict[str, set[str | None]] = {}
    for user, ref in _agent_users(app).items():
        used.setdefault(ref, set()).add(saved_users.get(user))
    return {ref: saved for ref, found in used.items() for saved in found if len(found) == 1 and saved is not None}


def _saved_packages(app: Mapping[str, Any], saved_app: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    packages = _mapping(saved_app.get(_AGENT_PACKAGES_KEY))
    return {ref: _mapping(packages.get(saved)) for ref, saved in _saved_refs(app, saved_app).items()}


def _completed_soul(sent: dict[str, Any], saved: dict[str, Any]) -> dict[str, Any]:
    saved_tools = _cli_tools(saved)
    named = _with_cli_tool_ids(sent, _ids_by_name(_cli_tools(sent), saved_tools))
    soul = with_hidden_settings(saved, named)
    new = {
        position: str(uuid4())
        for position, tool in enumerate(_cli_tools(soul))
        # One still as it was saved without an id is left alone.
        if isinstance(tool, dict) and not tool.get(_ID_KEY) and tool not in saved_tools
    }
    return _with_cli_tool_ids(soul, new)


def _ids_by_name(tools: list[Any], saved: list[Any]) -> dict[int, str]:
    """By position, the id of the saved tool of the same name for each of ``tools`` sent without one.

    A name two saved or two such sent tools have says nothing.
    """
    taken = {canonical(tool.get(_ID_KEY)) for tool in tools if isinstance(tool, dict)}
    free: dict[object, list[str]] = {}
    for tool in saved:
        if tool.get(_ID_KEY) and canonical(tool[_ID_KEY]) not in taken:
            free.setdefault(tool.get(_NAME_KEY), []).append(tool[_ID_KEY])
    unnamed: dict[object, list[int]] = {}
    for position, tool in enumerate(tools):
        if isinstance(tool, dict) and not tool.get(_ID_KEY):
            unnamed.setdefault(canonical(tool.get(_NAME_KEY)), []).append(position)
    return {
        positions[0]: ids[0]
        for name, ids in free.items()
        if name and len(ids) == 1 and len(positions := unnamed.get(canonical(name), [])) == 1
    }


def _with_cli_tool_ids(soul: dict[str, Any], ids: Mapping[int, str]) -> dict[str, Any]:
    if not ids:
        return soul
    tools = [{**tool, _ID_KEY: ids[at]} if at in ids else tool for at, tool in enumerate(_cli_tools(soul))]
    return {**soul, _TOOLS_KEY: {**_mapping(soul.get(_TOOLS_KEY)), _CLI_TOOLS_KEY: tools}}


def _cli_tools(soul: Mapping[str, Any]) -> list[Any]:
    return _items(_mapping(soul.get(_TOOLS_KEY)).get(_CLI_TOOLS_KEY))


def unpacked_folder(package: bytes, *, like: Mapping[str, Any] | None = None) -> dict[str, bytes]:
    """The folder of an App package this server exported or packed, with what its Agents hide still in it.

    ``like`` is the ``app.yaml`` of a folder already sent: its Agents keep their folder names, so a renamed
    Agent compares as a change, not as a removed and an added folder. Bundled workflow tools are left out;
    the steps that call them keep their plain references. Icons only the web page uses are left out with
    its settings. The package must be valid; its paths are checked with ``path_problems`` by the caller.
    """
    folder: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        app: dict[str, Any] = load_package_yaml(archive.read(APP_FILE))
        form = _form(app)
        contents = form.read_manifest(load_package_yaml(archive.read(MANIFEST_FILE)), app)
        packages: dict[str, Any] = app.get(_AGENT_PACKAGES_KEY) or {}
        names = form.names(app, like)
        for ref, resources in contents.agents.items():
            home = form.home(names[ref])
            soul = packages[ref][_SOUL_KEY]
            for skill in resources.skills:
                folder |= _unzip_skill(archive.read(skill.path), f"{home}{skill.scope.folder}/{skill.name}")
            file_paths = {item.id: item.path for item in resources.files}
            folder |= {
                f"{home}{FILES_DIR}/{item[_NAME_KEY]}": archive.read(file_paths[item[_FILE_ID_KEY]])
                for item in soul.get(_CONFIG_FILES_KEY) or []
                if not item.get(_IS_MISSING_KEY)
            }
            soul[_CONFIG_SKILLS_KEY] = [
                _folder_entry(item, _SKILL_ENTRY_DEFAULTS) for item in soul.get(_CONFIG_SKILLS_KEY) or []
            ]
            soul[_CONFIG_FILES_KEY] = [
                _folder_entry(item, _implied_file_fields(item[_NAME_KEY])) for item in soul.get(_CONFIG_FILES_KEY) or []
            ]
        by_name = {names[ref]: packages[ref] for ref in sorted(packages, key=lambda ref: names[ref])}
        icon_ids = _number_icons(app, by_name)
        folder |= {
            f"{ICONS_DIR}/{icon_ids[icon.id]}{icon.path.removeprefix(icon.id)}": archive.read(icon.path)
            for icon in contents.icons
            if icon.id in icon_ids
        }
    for _, data in _agent_steps(app):
        _drop_session_generations(data)
        ref = _package_ref(data)
        if ref is not None:
            data[_AGENT_BINDING_KEY][_PACKAGE_REF_KEY] = names[ref]
    if packages:
        app[_AGENT_PACKAGES_KEY] = {names[ref]: form.shown_package(value) for ref, value in packages.items()}
    for key in NOT_EDITED_KEYS:
        app.pop(key, None)
    folder[APP_FILE] = dump_yaml(app)
    return folder


@dataclass(frozen=True)
class _Contents:
    """What a package's manifest lists beside ``app.yaml``."""

    agents: Mapping[str, AgentPackageResources]
    icons: list[PackageIcon]


@dataclass
class _Packing:
    """The package being built: members, the next resource number per kind, each resource's folder path,
    the folder paths used, and the problems found so far."""

    folder: Folder
    members: dict[str, bytes] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    used: set[str] = field(default_factory=set)
    problems: list[FolderProblem] = field(default_factory=list)

    def next_id(self, prefix: str) -> str:
        """The id the next ``add`` with ``prefix`` gives, without taking it."""
        return f"{prefix}_{self.counts.get(prefix, 0) + 1:06d}"

    def add(self, prefix: str, extension: str, data: bytes, *, source: str) -> tuple[str, str]:
        """Postcondition: a new member named by the next ``prefix`` id, with ``source`` recorded for it."""
        resource_id = self.next_id(prefix)
        self.counts[prefix] = self.counts.get(prefix, 0) + 1
        path = f"{resource_id}{extension}"
        self.members[path] = data
        self.sources[resource_id] = source
        return resource_id, path

    def refuse(self, path: str, message: str) -> None:
        self.problems.append(FolderProblem(path, message))

    def children(self, prefix: str) -> dict[str, dict[str, bytes]]:
        """The entries directly under ``prefix``: each name with the files under it, by their path below it.

        A file named exactly ``prefix/name`` appears under the key ``""``.
        """
        found: dict[str, dict[str, bytes]] = {}
        for path, data in self.folder.items():
            name, _, rest = path.removeprefix(f"{prefix}/").partition("/")
            if path.startswith(f"{prefix}/"):
                found.setdefault(name, {})[rest] = data
        return found


@dataclass(frozen=True)
class PackedFolder:
    """A folder's package, and the folder path of each packaged resource, by resource id."""

    package: bytes
    sources: Mapping[str, str]


@dataclass(frozen=True)
class _Entry:
    """A validated skill or file entry an Agent lists in ``app.yaml``."""

    name: str
    data: dict[str, Any]

    @property
    def present(self) -> bool:
        return not self.data.get(_IS_MISSING_KEY)


def _entries(
    items: object, *, where: str, key: str, packing: _Packing, server_fields: tuple[str, ...] = _SERVER_ENTRY_FIELDS
) -> list[_Entry]:
    """The well-formed entries an Agent lists under ``key``; every malformed one is reported instead.

    Precondition: none on ``items``, which comes from the folder. Postcondition: entries have one-segment
    names, are unique by name, and set no server-made field unless the app already marks them missing.
    """
    if items is None:
        return []
    if not isinstance(items, list):
        packing.refuse(APP_FILE, f"{where}: {key} must be a list")
        return []
    found: list[_Entry] = []
    for item in items:
        name = _segment(item.get(_NAME_KEY)) if isinstance(item, dict) else None
        made = [
            made_field
            for made_field in server_fields
            if isinstance(item, dict) and not item.get(_IS_MISSING_KEY) and made_field in item
        ]
        if name is None:
            packing.refuse(APP_FILE, f"{where}: each entry in {key} needs a name that is one path segment")
        elif made:
            packing.refuse(APP_FILE, f"{where}: {key} entry {name!r} sets {', '.join(made)}, which the server makes")
        elif any(entry.name == name for entry in found):
            packing.refuse(APP_FILE, f"{where}: {key} lists {name!r} twice")
        else:
            found.append(_Entry(name, item))
    return found


def _pack_skill(
    packing: _Packing, *, scope: PackageSkillScope, path: str, name: str, tree: Mapping[str, bytes] | None
) -> RosterAgentPackageSkill | None:
    """One listed skill folder as a package member, or None after reporting why it cannot be one."""
    if tree is None:
        packing.refuse(path, f"the skill {name!r} is listed in app.yaml, but this folder does not exist")
        return None
    # The skill's files are accounted for by its resource or by the problem reported for it.
    packing.used.update(f"{path}/{member}".removesuffix("/") for member in tree)
    if "" in tree:
        packing.refuse(path, f"the skill {name!r} must be a folder")
        return None
    if SKILL_ENTRY_FILE not in tree:
        packing.refuse(f"{path}/{SKILL_ENTRY_FILE}", "does not exist")
        return None
    content = zip_folder(tree)
    resource_id = packing.next_id(_SKILL_ID_PREFIX)
    try:
        resource = RosterAgentPackageSkill(
            id=resource_id,
            path=f"{resource_id}{_SKILL_EXTENSION}",
            size=len(content),
            sha256=_digest(content),
            scope=scope,
            name=name,
        )
    except ValidationError as error:
        packing.refuse(path, _first_error(error))
        return None
    packing.add(_SKILL_ID_PREFIX, _SKILL_EXTENSION, content, source=path)
    return resource


def _pack_file(
    packing: _Packing, *, path: str, name: str, tree: Mapping[str, bytes] | None
) -> RosterAgentPackageFile | None:
    """One listed file as a package member, or None after reporting why it cannot be one."""
    if tree is None or set(tree) != {""}:
        packing.refuse(path, f"the file {name!r} is listed in app.yaml but is not a file here")
        return None
    content = tree[""]
    resource_id, member = packing.add(_FILE_ID_PREFIX, package_file_extension(name), content, source=path)
    packing.used.add(path)
    return RosterAgentPackageFile(id=resource_id, path=member, size=len(content), sha256=_digest(content))


def _pack_agent(packing: _Packing, *, home: str, where: str, package: dict[str, Any]) -> AgentPackageResources:
    """Pack one Agent's skills and files, fill their entries' ids, and return its resource index.

    Postcondition: every path under the Agent's folder that the Agent lists is in ``packing.used``; every
    other path there and every malformed entry is reported in ``packing.problems``.
    """
    soul = package[_SOUL_KEY]
    for tool in _items(_mapping(soul.get(_TOOLS_KEY)).get(_DIFY_TOOLS_KEY)):
        if isinstance(tool, dict):
            tool.setdefault(_CREDENTIAL_TYPE_KEY, _NO_CREDENTIAL)
    listed = {
        PackageSkillScope.AGENT_CONFIG: _entries(
            soul.get(_CONFIG_SKILLS_KEY), where=where, key=_CONFIG_SKILLS_KEY, packing=packing
        ),
        PackageSkillScope.WORKSPACE: _entries(
            package.get(_WORKSPACE_SKILLS_KEY),
            where=where,
            key=_WORKSPACE_SKILLS_KEY,
            packing=packing,
            server_fields=(),
        ),
    }
    own = {entry.name for entry in listed[PackageSkillScope.AGENT_CONFIG] if entry.present}
    shared = listed[PackageSkillScope.WORKSPACE]
    for name in sorted(own & {entry.name for entry in shared}):
        packing.refuse(APP_FILE, f"{where}: {name!r} is also the name of a skill shared with this Agent; use another")
    priorities = [canonical(entry.data.get("priority")) for entry in shared]
    if len(priorities) != len(set(priorities)):
        packing.refuse(APP_FILE, f"{where}: each entry in {_WORKSPACE_SKILLS_KEY} needs a priority of its own")
    listed[PackageSkillScope.WORKSPACE] = [entry for entry in shared if entry.name not in own]
    skills: list[RosterAgentPackageSkill] = []
    for scope, entries in listed.items():
        present = packing.children(f"{home}{scope.folder}")
        names = [entry.name for entry in entries if entry.present]
        packed = [
            _pack_skill(packing, scope=scope, path=f"{home}{scope.folder}/{name}", name=name, tree=present.get(name))
            for name in names
        ]
        skills.extend(skill for skill in packed if skill is not None)
    skill_ids = {skill.name: skill.id for skill in skills if skill.scope == PackageSkillScope.AGENT_CONFIG}
    for entry in listed[PackageSkillScope.AGENT_CONFIG]:
        if entry.name in skill_ids:
            entry.data[_FILE_ID_KEY] = skill_ids[entry.name]
    file_entries = _entries(soul.get(_CONFIG_FILES_KEY), where=where, key=_CONFIG_FILES_KEY, packing=packing)
    present_files = packing.children(f"{home}{FILES_DIR}")
    files: list[RosterAgentPackageFile] = []
    for entry in file_entries:
        resource = (
            _pack_file(
                packing, path=f"{home}{FILES_DIR}/{entry.name}", name=entry.name, tree=present_files.get(entry.name)
            )
            if entry.present
            else None
        )
        if resource is not None:
            files.append(resource)
            entry.data.update({**_implied_file_fields(entry.name), **entry.data, _FILE_ID_KEY: resource.id})
    return AgentPackageResources(skills=skills, files=files)


def _icon_problems(
    app: Mapping[str, Any], packages: Mapping[str, Any], icons: list[PackageIcon]
) -> list[FolderProblem]:
    """Image icons the app or an Agent names that are not in ``icons/``, and icons nothing names."""
    named = set(package_icon_ids(_icon_owners(app, packages)))
    present = {icon.id: icon.path for icon in icons}
    return [
        *(
            FolderProblem(APP_FILE, f"the image icon {icon!r} is not in {ICONS_DIR}/")
            for icon in sorted(named - set(present))
        ),
        *(
            FolderProblem(f"{ICONS_DIR}/{present[icon]}", "is not the icon of the app or an Agent")
            for icon in sorted(set(present) - named)
        ),
    ]


def _pack_icons(packing: _Packing) -> list[PackageIcon]:
    icons: list[PackageIcon] = []
    for name, tree in sorted(packing.children(ICONS_DIR).items()):
        path = f"{ICONS_DIR}/{name}"
        content = tree.get("")
        icon = _icon(name, content) if set(tree) == {""} and content is not None else None
        if icon is None:
            packing.refuse(path, "must be a file named i_ and six digits, with an image extension")
        else:
            icons.append(icon)
            packing.members[name] = tree[""]
            packing.used.add(path)
    return icons


def _icon(name: str, content: bytes) -> PackageIcon | None:
    try:
        return PackageIcon(id=name.partition(".")[0], path=name, size=len(content), sha256=_digest(content))
    except ValidationError:
        return None


def _app_problems(app: Mapping[str, Any]) -> list[FolderProblem]:
    """Server-made values ``app.yaml`` sets: the web page's settings and Agent session generations."""
    return [
        *(
            FolderProblem(APP_FILE, f"`{key}` (the web page's settings) is not edited in the folder")
            for key in NOT_EDITED_KEYS
            if key in app
        ),
        *(
            FolderProblem(APP_FILE, f"step {node_id!r} sets {name}, which the server makes")
            for node_id, data in _agent_steps(app)
            for name in _session_generations(data)
        ),
    ]


def _leftover_problem(path: str, packages: Mapping[str, Any], form: _FolderForm) -> FolderProblem:
    """The problem for a folder path packing did not use, named by the skill, file or Agent it belongs to."""
    parts = path.split("/")
    resource_dirs = {FILES_DIR, *(scope.folder for scope in PackageSkillScope)}
    if parts[0] == AGENTS_DIR and len(parts) > 2 and parts[1] not in packages:
        return FolderProblem("/".join(parts[:2]), "belongs to no Agent in app.yaml")
    own = max((home for home in map(form.home, packages) if path.startswith(home)), key=len, default=None)
    listed = path.removeprefix(own).split("/") if own is not None else []
    if len(listed) > 1 and listed[0] in resource_dirs:
        return FolderProblem(f"{own}{listed[0]}/{listed[1]}", "is not listed in app.yaml")
    return FolderProblem(path, "is not part of an App folder")


def package_of_folder(folder: Folder) -> PackedFolder:
    """The App package a folder describes.

    Raises FolderRefusedError listing every problem found, so a folder either becomes a package that keeps
    all of its files or is refused; a path the package would not keep is a problem, never dropped.
    """
    app = load_app_document(folder)
    packing = _Packing(folder=folder, problems=[*path_problems(folder), *_app_problems(app)])
    packages = app.get(_AGENT_PACKAGES_KEY) or {}
    if not isinstance(packages, dict) or not all(
        isinstance(package, dict) and isinstance(package.get(_SOUL_KEY), dict) for package in packages.values()
    ):
        raise FolderRefusedError(
            [*packing.problems, FolderProblem(APP_FILE, "each Agent in agent_packages needs a soul")]
        )
    form = _form(app)
    packages = {ref: form.packed_package(package, app) for ref, package in packages.items()}
    if packages:
        app[_AGENT_PACKAGES_KEY] = packages
    used_refs = set(_agent_users(app).values())
    for ref in sorted(used_refs - set(packages)):
        packing.refuse(APP_FILE, f"the Agent {ref!r} is used, but it is not in agent_packages")
    for ref in sorted(set(packages) - used_refs):
        packing.refuse(APP_FILE, f"nothing uses the Agent {ref!r}: {_USES_AN_AGENT}")
    for ref in packages:
        if _segment(ref) != ref:
            packing.refuse(APP_FILE, f"the Agent name {ref!r} must be one path segment")
    agent_resources = {
        ref: _pack_agent(packing, home=form.home(ref), where=f"Agent {ref!r}", package=package)
        for ref, package in packages.items()
        if _segment(ref) == ref
    }
    icons = _pack_icons(packing)
    packing.problems.extend(_icon_problems(app, packages, icons))
    packing.used.add(APP_FILE)
    reported = {problem.path for problem in packing.problems}
    leftovers = dict.fromkeys(
        _leftover_problem(path, packages, form)
        for path in sorted(set(folder) - packing.used)
        if not any(path == other or path.startswith(f"{other}/") for other in reported)
    )
    packing.problems.extend(leftovers)
    if packing.problems:
        raise FolderRefusedError(packing.problems)
    body = dump_yaml(app)
    try:
        manifest = form.write_manifest(
            RosterAgentPackageApp(path=APP_FILE, size=len(body), sha256=_digest(body)),
            _Contents(agent_resources, icons),
        )
    except ValidationError as error:
        raise FolderRefusedError([FolderProblem(APP_FILE, _first_error(error))]) from error
    members = {MANIFEST_FILE: dump_yaml(manifest.model_dump(mode="json", exclude_defaults=True)), APP_FILE: body}
    return PackedFolder(package=zip_folder({**members, **packing.members}), sources=packing.sources)


def _first_error(error: ValidationError) -> str:
    detail = error.errors()[0]
    return f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"


def folder_graph(folder: Folder) -> dict[str, Any]:
    """The workflow graph in a folder whose ``app.yaml`` is readable; empty when it has none."""
    return _graph(load_app_document(folder))


def with_graph(folder: Folder, graph: Mapping[str, Any]) -> dict[str, bytes]:
    """``folder`` with another graph. Precondition: its ``app.yaml`` is readable and has a workflow."""
    app = load_app_document(folder)
    return {**folder, APP_FILE: dump_yaml({**app, _WORKFLOW_KEY: {**app[_WORKFLOW_KEY], _GRAPH_KEY: graph}})}


def _with_step_data(folder: Folder, change: Callable[[Mapping[str, Any]], dict[str, Any]]) -> dict[str, bytes]:
    graph = folder_graph(folder)
    if not well_formed_parts(graph)[0]:
        return dict(folder)
    nodes = [
        {**node, "data": change(node["data"])} if well_formed_parts({"nodes": [node]})[0] else node
        for node in graph["nodes"]
    ]
    return dict(folder) if nodes == graph["nodes"] else with_graph(folder, {**graph, "nodes": nodes})


def with_complete_jobs(folder: Folder) -> dict[str, bytes]:
    """``folder`` with each Agent step's settings in its job too, as a package has them.

    Precondition: ``complete_folder`` made it, so every Agent step is known as one and has each setting once.
    """
    return _with_step_data(folder, with_settings_in_job)


def complete_folder(
    sent: Folder,
    current: Folder,
    *,
    tool_defaults: ToolDefaultsOf = no_tool_defaults,
    saved_keys: Mapping[str, TypedKey] | None = None,
) -> dict[str, bytes]:
    """``sent`` with the values Dify manages in its graph filled in (``services.workflow.graph_completion``).

    ``saved_keys`` are the API keys the saved steps hold; a step that writes its saved key gets it blank, as
    ``current`` has it.
    Precondition: both folders have a readable ``app.yaml`` and a well-formed graph. A folder with nothing to fill in
    comes back as sent.
    """
    graph = folder_graph(sent)
    if not graph:
        return dict(sent)
    keys = saved_keys or {}
    shown = folder_graph(current)
    shown_data = {node["id"]: node["data"] for node in well_formed_parts(shown)[0]}
    nodes = [
        {**node, "data": with_settings_once(without_saved_key(node["data"], keys.get(node["id"]), shown=was), was)}
        for node in graph["nodes"]
        for was in (shown_data.get(node["id"], {}),)
    ]
    completed = complete_graph({**graph, "nodes": nodes}, shown=shown, tool_defaults=tool_defaults)
    return dict(sent) if completed == graph else with_graph(sent, completed)


class _AppSettings(BaseModel):
    """What ``app`` in ``app.yaml`` may hold, with the console's limits. The mode has its own rule."""

    model_config = ConfigDict(extra="forbid", strict=True)

    mode: str
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=400)
    icon_type: Annotated[IconType, Field(strict=False)] | None = None
    icon: str | None = Field(default=None, max_length=255)
    icon_background: str | None = Field(default=None, max_length=255)
    use_icon_as_answer_icon: bool = False


def with_kept_settings(sent: Folder, current: Folder) -> dict[str, bytes]:
    """``sent`` with each app and workflow setting it leaves out, such as its variables, as ``current`` has it.

    Both have a readable ``app.yaml``. An empty setting is one the editor cleared, and stays empty.
    """
    document, saved = load_app_document(sent), load_app_document(current)
    kept = {
        section: {**_mapping(saved[section]), **settings}
        for section in (_APP_KEY, _WORKFLOW_KEY)
        if section in saved and isinstance(settings := document.get(section, {}), dict)
    }
    completed = {**document, **kept}
    return dict(sent) if completed == document else {**sent, APP_FILE: dump_yaml(completed)}


def _app_setting_problems(current: Mapping[str, Any], sent: Mapping[str, Any]) -> list[FolderProblem]:
    """Changed app settings a save would refuse or bend. What the app already has is left alone."""
    try:
        _AppSettings.model_validate({**current, **sent})
    except ValidationError as error:
        return [
            FolderProblem(APP_FILE, f"app.{key}: {problem['msg']}")
            for problem in error.errors(include_url=False, include_input=False, include_context=False)
            if (key := problem["loc"][0]) in sent and (key not in current or current[key] != sent[key])
        ]
    return []


def edit_problems(current: Folder, sent: Folder) -> list[FolderProblem]:
    """What a sent folder changes that the folder may not change.

    Precondition: both folders have a readable ``app.yaml``; ``current`` is the app's folder exported with
    ``like`` set to the sent ``app.yaml``, so Agent folders line up. The app mode stays the app's; the DSL
    version must import without confirmation; shared skills are read only.
    """
    current_app, sent_app = load_app_document(current), load_app_document(sent)
    problems: list[FolderProblem] = []
    settings, sent_settings = _mapping(current_app.get(_APP_KEY)), _mapping(sent_app.get(_APP_KEY))
    if sent_settings.get(_MODE_KEY) != settings.get(_MODE_KEY):
        problems.append(
            FolderProblem(APP_FILE, f"app.mode must stay {settings.get(_MODE_KEY)!r}, the mode of this app")
        )
    else:
        problems.extend(_app_setting_problems(settings, sent_settings))
    version = sent_app.get(_VERSION_KEY)
    if (
        not isinstance(version, str)
        or check_version_compatibility(version, CURRENT_APP_DSL_VERSION) in _REFUSED_VERSION_STATUSES
    ):
        problems.append(
            FolderProblem(APP_FILE, f"version {version!r} cannot be saved here; keep the version export gave")
        )
    form = _form(current_app)
    problems.extend(form.problems(current_app, sent_app))
    problems.extend(_shared_skill_problems(current, sent, form))
    problems.extend(
        FolderProblem(
            APP_FILE,
            f"Agent {name!r}: {setting} cannot be set in the folder. Accounts, secret values, approvals and settings "
            "this folder does not show stay as they are; a person changes them in Dify",
        )
        for name, package in _mapping(sent_app.get(_AGENT_PACKAGES_KEY)).items()
        for setting in refused_settings(_mapping(_mapping(package).get(_SOUL_KEY)))
    )
    return problems


def _shared_skill_problems(current: Folder, sent: Folder, form: _FolderForm) -> list[FolderProblem]:
    """Shared skill folders the sent folder adds, edits or, where the form does not allow it, drops."""
    depth = form.home("agent").count("/")

    def shared(folder: Folder) -> dict[str, dict[str, bytes]]:
        found: dict[str, dict[str, bytes]] = {}
        for path, data in folder.items():
            parts = path.split("/")
            if len(parts) > depth + 2 and parts[depth] == PackageSkillScope.WORKSPACE.folder:
                found.setdefault("/".join(parts[: depth + 2]), {})["/".join(parts[depth + 2 :])] = data
        return found

    before, after = shared(current), shared(sent)
    return [
        FolderProblem(skill, "shared skills are read only here; change them with import.skill")
        for skill in sorted(after if form.drops_shared_skills else before | after)
        if before.get(skill) != after.get(skill)
    ]


class ChangeKind(StrEnum):
    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"


@dataclass(frozen=True)
class FolderChange:
    """One thing saving the folder would change; ``subject`` names it the way a person would."""

    kind: ChangeKind
    subject: str


_NAMED_LISTS: Final = (
    ("environment_variables", "environment variable"),
    ("conversation_variables", "conversation variable"),
)


@dataclass(frozen=True)
class _Subject:
    label: str
    value: object


def _put(found: dict[tuple[str, ...], _Subject], key: tuple[str, ...], subject: _Subject) -> None:
    """Add ``subject`` under ``key``, numbering repeats of one key so none hides another."""
    repeats = (key if index == 0 else (*key, str(index)) for index in range(len(found) + 1))
    found[next(candidate for candidate in repeats if candidate not in found)] = subject


def _items(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _subjects(app: Mapping[str, Any]) -> dict[tuple[str, ...], _Subject]:
    """Every part of ``app.yaml`` a person would name, keyed by what identifies it, with its label and value."""
    found: dict[tuple[str, ...], _Subject] = {}
    workflow = _mapping(app.get(_WORKFLOW_KEY))
    graph = _mapping(workflow.get(_GRAPH_KEY))
    nodes = [node for node in _items(graph.get("nodes")) if isinstance(node, dict)]
    titles = {str(node.get("id")): str(_mapping(node.get("data")).get("title") or node.get("id")) for node in nodes}
    for node in nodes:
        node_id = str(node.get("id"))
        _put(found, ("step", node_id), _Subject(f"step {titles[node_id]}", node))
    for edge in (edge for edge in _items(graph.get("edges")) if isinstance(edge, dict)):
        source, target = str(edge.get("source")), str(edge.get("target"))
        handle, target_handle = edge.get("sourceHandle"), edge.get("targetHandle")
        branch = f" ({handle})" if handle not in (None, _DEFAULT_SOURCE_HANDLE) else ""
        label = f"connection {titles.get(source, source)} -> {titles.get(target, target)}{branch}"
        _put(found, ("connection", source, str(handle), target, str(target_handle)), _Subject(label, edge))
    for key, value in graph.items():
        if key not in {"nodes", "edges"}:
            _put(found, (_GRAPH_KEY, key), _Subject(f"graph {key}", value))
    for key, label in _NAMED_LISTS:
        for variable in _items(workflow.get(key)):
            name = str(_mapping(variable).get(_NAME_KEY))
            _put(found, (key, name), _Subject(f"{label} {name}", variable))
    for key, value in workflow.items():
        if key not in {_GRAPH_KEY, *(name for name, _ in _NAMED_LISTS)}:
            _put(found, (_WORKFLOW_KEY, key), _Subject(f"workflow {key}", value))
    form = _form(app)
    for name, package in _mapping(app.get(_AGENT_PACKAGES_KEY)).items():
        for key, subject in form.subjects(name, package).items():
            _put(found, key, subject)
    for key, value in _mapping(app.get(_APP_KEY)).items():
        _put(found, (_APP_KEY, key), _Subject(f"app {key}", value))
    for key, value in app.items():
        if key not in {_WORKFLOW_KEY, _AGENT_PACKAGES_KEY, _APP_KEY}:
            _put(found, (key,), _Subject(key, value))
    return found


def _editable(folder: Folder) -> dict[str, Any]:
    """The folder's app without what a save never takes from it: the canvas view and the list of plugins."""
    app = load_app_document(folder)
    workflow = _mapping(app.get(_WORKFLOW_KEY))
    graph = workflow.get(_GRAPH_KEY)
    if isinstance(graph, dict):
        viewless = {key: value for key, value in graph.items() if key != CANVAS_VIEW_KEY}
        app = {**app, _WORKFLOW_KEY: {**workflow, _GRAPH_KEY: viewless}}
    return {key: value for key, value in app.items() if key != _DEPENDENCIES_KEY}


def _changes_between[K](before: Mapping[K, _Subject], after: Mapping[K, _Subject]) -> list[FolderChange]:
    return [
        *(
            FolderChange(ChangeKind.CHANGED, subject.label)
            for key, subject in after.items()
            if key in before and canonical(before[key].value) != canonical(subject.value)
        ),
        *(FolderChange(ChangeKind.ADDED, subject.label) for key, subject in after.items() if key not in before),
        *(FolderChange(ChangeKind.REMOVED, subject.label) for key, subject in before.items() if key not in after),
    ]


def folder_changes(before: Folder, after: Folder) -> list[FolderChange]:
    """What saving ``after`` over ``before`` would change. Empty exactly when nothing would.

    ``app.yaml`` is compared by its content, so layout and quoting differences are no change. A difference
    the named parts do not show is still reported, as ``app.yaml``. Both folders must have a readable
    ``app.yaml``.
    """
    before_app, after_app = _editable(before), _editable(after)
    changes = _changes_between(_subjects(before_app), _subjects(after_app))
    if not changes and canonical(before_app) != canonical(after_app):
        changes = [FolderChange(ChangeKind.CHANGED, APP_FILE)]
    files_before = {(path,): _Subject(path, _digest(data)) for path, data in before.items() if path != APP_FILE}
    files_after = {(path,): _Subject(path, _digest(data)) for path, data in after.items() if path != APP_FILE}
    return [*changes, *_changes_between(files_before, files_after)]
