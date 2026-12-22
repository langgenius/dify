"""An App package (``.ifpkg``) as a folder an agent can edit, and the folder back as a package.

This module only translates: YAML, zip members, manifests, resource ids and checksums. What a folder holds and what an
edit of it means is ``domain.app_folder``.

The folder of a standalone Agent is the same without ``agents/<agent>/``, since it has one Agent
(``domain.app_folder.forms``).

Invariants:
- Packing a folder and unpacking the package gives the same folder back.
- Every folder path is accounted for: packing either uses it or reports it. Nothing is dropped silently.
- Server-made values never travel in the folder: resource ids, sizes, checksums, Agent session generations
  and the web page's settings (``site``). Packing refuses them instead of ignoring them.
- What an Agent's settings show is decided by ``services.agent.editing_view`` alone.
- Folder paths obey the folder upload's path rules (``StrictPathPolicy``), on export as on check.
"""

from __future__ import annotations

import copy
import hashlib
import io
import mimetypes
import posixpath
import unicodedata
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from itertools import repeat
from typing import Any, Final, Protocol, override
from uuid import uuid4

import yaml
from pydantic import BaseModel, ValidationError

from constants.dsl_version import CURRENT_APP_DSL_VERSION
from domain.app_folder.agents import (
    with_agent_settings,
    with_new_cli_tool_ids,
    with_saved_agent_parts,
    with_saved_cli_tool_ids,
)
from domain.app_folder.document import (
    AGENT_KEY,
    AGENT_PACKAGES_KEY,
    APP_FILE,
    APP_KEY,
    METADATA_KEY,
    NAME_KEY,
    PACKAGE_REF_KEY,
    SOUL_KEY,
    WORKSPACE_SKILLS_KEY,
    AppFolder,
    FolderProblem,
    items,
    mapping,
    package_ref,
)
from domain.app_folder.forms import AGENTS_DIR, STANDALONE_AGENT_FORM, WORKFLOW_FORM, AppForm, form_of
from domain.workflow.agent_node import AGENT_NODE_KIND, AGENT_NODE_VERSION
from libs.archive_writer import ArchiveEntry, ArchivePathError, StrictPathPolicy
from libs.canonical_json import canonical
from services.agent.editing_view import shown_settings, with_hidden_settings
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
from services.workflow.graph_completion import ToolDefaultsOf, complete_graph, no_tool_defaults
from services.workflow.http_keys import TypedKey, without_saved_key

# A folder as it travels: every file by its path, ``app.yaml`` among them.
type Folder = Mapping[str, bytes]

MANIFEST_FILE: Final = "manifest.yaml"
FILES_DIR: Final = "files"
ICONS_DIR: Final = "icons"
SKILL_ENTRY_FILE: Final = "SKILL.md"
NOT_EDITED_KEYS: Final = ("site",)

_APP_FORMAT: Final = "dify.app"
_APP_FORMAT_VERSION: Final = 2
_TOOLS_KEY: Final = "tools"
_DIFY_TOOLS_KEY: Final = "dify_tools"
_REFUSED_VERSION_STATUSES: Final = frozenset({ImportStatus.FAILED, ImportStatus.PENDING})
# A folder never says which account a tool uses, so a packed tool says it has none.
_CREDENTIAL_TYPE_KEY: Final = "credential_type"
_NO_CREDENTIAL: Final = "unauthorized"
_CONFIG_SKILLS_KEY: Final = "config_skills"
_CONFIG_FILES_KEY: Final = "config_files"
_AGENT_BINDING_KEY: Final = "agent_binding"
_AGENT_JOB_KEY: Final = "agent_job"
_USES_AN_AGENT: Final = (
    f"a step uses one with type agent, version {AGENT_NODE_VERSION!r}, agent_node_kind {AGENT_NODE_KIND} "
    "and the Agent's name in agent_binding.package_ref"
)
_NODE_SESSION_GENERATION_KEY: Final = "agent_session_generation"
_JOB_SESSION_GENERATION_KEY: Final = "session_generation"
_IS_MISSING_KEY: Final = "is_missing"
_FILE_ID_KEY: Final = "file_id"
_ICON_KEY: Final = "icon"
_ICON_PREFIX: Final = "i"
# Packing writes these on every present skill or file entry, so a folder that sets them is refused.
_SERVER_ENTRY_FIELDS: Final = (_FILE_ID_KEY, "size", "hash", "description")
_FILE_KIND_KEY: Final = "file_kind"
_MIME_TYPE_KEY: Final = "mime_type"
_UPLOAD_FILE_KIND: Final = "upload_file"
_TOOL_FILE_KIND: Final = "tool_file"
_ZIP_MIME: Final = "application/zip"
_DEFAULT_MIME: Final = "application/octet-stream"
_FIXED_ZIP_TIME: Final = (1980, 1, 1, 0, 0, 0)
_SKILL_ID_PREFIX: Final = "s"
_FILE_ID_PREFIX: Final = "f"
_SKILL_EXTENSION: Final = ".zip"
_PARENT_SEGMENT: Final = ".."
_SKILL_ENTRY_DEFAULTS: Final = {_FILE_KIND_KEY: _TOOL_FILE_KIND, _MIME_TYPE_KEY: _ZIP_MIME}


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


def read_folder(files: Folder) -> AppFolder:
    """The app in a folder's files, its ``app.yaml`` read with the package reader's strict YAML rules.

    Raises FolderRefusedError when that file is missing, over the DSL size limit, not YAML the package reader accepts
    (duplicate keys, aliases, non-string keys), or not a mapping.
    """
    content = files.get(APP_FILE)
    if content is None:
        raise FolderRefusedError([FolderProblem(APP_FILE, "is missing")])
    _refuse_oversized(content)
    try:
        app = load_package_yaml(content)
    except (yaml.YAMLError, ValueError) as error:
        raise FolderRefusedError([FolderProblem(APP_FILE, _yaml_problem(error))]) from error
    if not isinstance(app, dict):
        raise FolderRefusedError([FolderProblem(APP_FILE, "must be a YAML mapping")])
    return AppFolder(app=app, files={path: data for path, data in files.items() if path != APP_FILE})


def folder_files(folder: AppFolder) -> dict[str, bytes]:
    """The files of ``folder``, with its ``app.yaml`` written."""
    return {**folder.files, APP_FILE: dump_yaml(folder.app)}


def _refuse_oversized(app_file: bytes) -> None:
    if dsl_content_size(app_file) > DSL_MAX_SIZE:
        raise FolderRefusedError([FolderProblem(APP_FILE, f"is over {DSL_MAX_SIZE // (1024 * 1024)} MB")])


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


def _session_generations(data: Mapping[str, Any]) -> list[str]:
    """The server-made session generation fields a step carries."""
    on_node = [_NODE_SESSION_GENERATION_KEY] if _NODE_SESSION_GENERATION_KEY in data else []
    on_job = (
        [f"{_AGENT_JOB_KEY}.{_JOB_SESSION_GENERATION_KEY}"]
        if _JOB_SESSION_GENERATION_KEY in mapping(data.get(_AGENT_JOB_KEY))
        else []
    )
    return [*on_node, *on_job]


def _drop_session_generations(data: dict[str, Any]) -> None:
    data.pop(_NODE_SESSION_GENERATION_KEY, None)
    job = data.get(_AGENT_JOB_KEY)
    if isinstance(job, dict):
        job.pop(_JOB_SESSION_GENERATION_KEY, None)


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


def path_problems(paths: Iterable[str]) -> list[FolderProblem]:
    """Those of ``paths`` a folder upload would refuse; empty when every path is accepted."""
    try:
        StrictPathPolicy().admit([ArchiveEntry(path, lambda: iter(())) for path in paths])
    except ArchivePathError as error:
        return [FolderProblem(error.path, str(error))]
    return []


def _icon_owners(app: Mapping[str, Any], packages: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [mapping(app.get(APP_KEY)), *(mapping(mapping(p).get(METADATA_KEY)) for p in packages.values())]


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


@dataclass(frozen=True)
class _Contents:
    """What a package's manifest lists beside ``app.yaml``."""

    agents: Mapping[str, AgentPackageResources]
    icons: list[PackageIcon]


class _ManifestFormat(Protocol):
    """How a package lists its contents."""

    def read(self, data: object, folder: AppFolder) -> _Contents: ...

    def write(self, app_member: RosterAgentPackageApp, contents: _Contents) -> BaseModel: ...


class _AppManifest(_ManifestFormat):
    @override
    def read(self, data: object, folder: AppFolder) -> _Contents:
        manifest = AppPackageManifest.model_validate(data)
        return _Contents(manifest.agent_resources, manifest.icons)

    @override
    def write(self, app_member: RosterAgentPackageApp, contents: _Contents) -> BaseModel:
        return AppPackageManifest(
            format=_APP_FORMAT,
            format_version=_APP_FORMAT_VERSION,
            apps=[app_member],
            agent_resources=dict(contents.agents),
            icons=contents.icons,
        )


class _StandaloneAgentManifest(_ManifestFormat):
    @override
    def read(self, data: object, folder: AppFolder) -> _Contents:
        manifest = RosterAgentPackageManifest.model_validate(data)
        return _Contents({folder.app[AGENT_KEY][PACKAGE_REF_KEY]: manifest}, manifest.icons)

    @override
    def write(self, app_member: RosterAgentPackageApp, contents: _Contents) -> BaseModel:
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


_MANIFEST_FORMATS: Final[Mapping[AppForm, _ManifestFormat]] = {
    WORKFLOW_FORM: _AppManifest(),
    STANDALONE_AGENT_FORM: _StandaloneAgentManifest(),
}


def folder_of_package(package: bytes, *, like: AppFolder | None = None) -> AppFolder:
    """The folder of an App package, as an agent gets it: ``unpacked_folder`` without what Agents hide."""
    return shown_folder(unpacked_folder(package, like=like))


def shown_folder(folder: AppFolder) -> AppFolder:
    """``folder`` without the Agent settings it does not show, and with each setting of an Agent step once.

    Precondition: the server made ``folder``.
    """
    return with_agent_settings(folder.with_step_data(lambda _id, data: with_settings_once(data)), shown_settings)


def with_hidden_agent_settings(sent: AppFolder, saved: AppFolder) -> AppFolder:
    """``sent`` with what each Agent hides or leaves out as ``saved``, the app's ``unpacked_folder``, has it.

    A new CLI tool gets its id here. Precondition: the graph of ``sent`` is completed.
    """
    return with_saved_agent_parts(sent, saved, _restored_settings)


def _restored_settings(saved: Mapping[str, Any], sent: Mapping[str, Any]) -> Mapping[str, Any]:
    restored = with_hidden_settings(saved, with_saved_cli_tool_ids(sent, saved))
    return with_new_cli_tool_ids(restored, saved, (str(uuid4()) for _ in repeat(None)))


def with_complete_jobs(folder: AppFolder) -> AppFolder:
    """``folder`` with each Agent step's settings in its job too, as a package has them.

    Precondition: ``complete_folder`` made it, so every Agent step is known as one and has each setting once.
    """
    return folder.with_step_data(lambda _id, data: with_settings_in_job(data))


def complete_folder(
    sent: AppFolder,
    current: AppFolder,
    *,
    tool_defaults: ToolDefaultsOf = no_tool_defaults,
    saved_keys: Mapping[str, TypedKey] | None = None,
) -> AppFolder:
    """``sent`` with the values Dify manages in its graph filled in (``services.workflow.graph_completion``).

    ``saved_keys`` are the API keys the saved steps hold; a step that writes its saved key gets it blank, as
    ``current`` has it. Precondition: both graphs are well formed.
    """
    if not sent.graph:
        return sent
    keys, shown = saved_keys or {}, dict(current.steps())

    def written(step_id: str, data: Mapping[str, Any]) -> Mapping[str, Any]:
        was = shown.get(step_id, {})
        return with_settings_once(without_saved_key(data, keys.get(step_id), shown=was), was)

    graph = sent.with_step_data(written).graph
    return sent.with_graph(complete_graph(graph, shown=current.graph, tool_defaults=tool_defaults))


def accepts_version(version: str) -> bool:
    """Whether an app of this DSL version is saved without asking."""
    return check_version_compatibility(version, CURRENT_APP_DSL_VERSION) not in _REFUSED_VERSION_STATUSES


def unpacked_folder(package: bytes, *, like: AppFolder | None = None) -> AppFolder:
    """The folder of an App package this server exported or packed, with what its Agents hide still in it.

    ``like`` is a folder already sent: its Agents keep their folder names, so a renamed
    Agent compares as a change, not as a removed and an added folder. Bundled workflow tools are left out;
    the steps that call them keep their plain references. Icons only the web page uses are left out with
    its settings. The package must be valid; its paths are checked with ``path_problems`` by the caller.
    """
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        app: dict[str, Any] = load_package_yaml(archive.read(APP_FILE))
        packed = AppFolder(app=app, files={})
        form = form_of(packed)
        contents = _MANIFEST_FORMATS[form].read(load_package_yaml(archive.read(MANIFEST_FILE)), packed)
        packages: dict[str, Any] = app.get(AGENT_PACKAGES_KEY) or {}
        names = form.agent_names(packed, like)
        for ref, resources in contents.agents.items():
            home = form.home(names[ref])
            soul = packages[ref][SOUL_KEY]
            for skill in resources.skills:
                files |= _unzip_skill(archive.read(skill.path), f"{home}{skill.scope.folder}/{skill.name}")
            file_paths = {item.id: item.path for item in resources.files}
            files |= {
                f"{home}{FILES_DIR}/{item[NAME_KEY]}": archive.read(file_paths[item[_FILE_ID_KEY]])
                for item in soul.get(_CONFIG_FILES_KEY) or []
                if not item.get(_IS_MISSING_KEY)
            }
            soul[_CONFIG_SKILLS_KEY] = [
                _folder_entry(item, _SKILL_ENTRY_DEFAULTS) for item in soul.get(_CONFIG_SKILLS_KEY) or []
            ]
            soul[_CONFIG_FILES_KEY] = [
                _folder_entry(item, _implied_file_fields(item[NAME_KEY])) for item in soul.get(_CONFIG_FILES_KEY) or []
            ]
        by_name = {names[ref]: packages[ref] for ref in sorted(packages, key=lambda ref: names[ref])}
        icon_ids = _number_icons(app, by_name)
        files |= {
            f"{ICONS_DIR}/{icon_ids[icon.id]}{icon.path.removeprefix(icon.id)}": archive.read(icon.path)
            for icon in contents.icons
            if icon.id in icon_ids
        }
    for _, data in packed.agent_steps():
        _drop_session_generations(data)
        ref = package_ref(data)
        if ref is not None:
            data[_AGENT_BINDING_KEY][PACKAGE_REF_KEY] = names[ref]
    if packages:
        app[AGENT_PACKAGES_KEY] = {names[ref]: form.shown_package(value) for ref, value in packages.items()}
    for key in NOT_EDITED_KEYS:
        app.pop(key, None)
    return AppFolder(app=app, files=files)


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
        name = _segment(item.get(NAME_KEY)) if isinstance(item, dict) else None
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
    soul = package[SOUL_KEY]
    for tool in items(mapping(soul.get(_TOOLS_KEY)).get(_DIFY_TOOLS_KEY)):
        if isinstance(tool, dict):
            tool.setdefault(_CREDENTIAL_TYPE_KEY, _NO_CREDENTIAL)
    listed = {
        PackageSkillScope.AGENT_CONFIG: _entries(
            soul.get(_CONFIG_SKILLS_KEY), where=where, key=_CONFIG_SKILLS_KEY, packing=packing
        ),
        PackageSkillScope.WORKSPACE: _entries(
            package.get(WORKSPACE_SKILLS_KEY),
            where=where,
            key=WORKSPACE_SKILLS_KEY,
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
        packing.refuse(APP_FILE, f"{where}: each entry in {WORKSPACE_SKILLS_KEY} needs a priority of its own")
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


def _app_problems(folder: AppFolder) -> list[FolderProblem]:
    """Server-made values ``app.yaml`` sets: the web page's settings and Agent session generations."""
    return [
        *(
            FolderProblem(APP_FILE, f"`{key}` (the web page's settings) is not edited in the folder")
            for key in NOT_EDITED_KEYS
            if key in folder.app
        ),
        *(
            FolderProblem(APP_FILE, f"step {node_id!r} sets {name}, which the server makes")
            for node_id, data in folder.agent_steps()
            for name in _session_generations(data)
        ),
    ]


def _leftover_problem(path: str, packages: Mapping[str, Any], form: AppForm) -> FolderProblem:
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


def package_of_folder(folder: AppFolder) -> PackedFolder:
    """The App package a folder describes.

    Raises FolderRefusedError listing every problem found, so a folder either becomes a package that keeps
    all of its files or is refused; a path the package would not keep is a problem, never dropped.
    """
    # Packing fills in what the server makes, on its own copy.
    app = copy.deepcopy(dict(folder.app))
    folder = replace(folder, app=app)
    packing = _Packing(
        folder=folder.files, problems=[*path_problems([*folder.files, APP_FILE]), *_app_problems(folder)]
    )
    packages = app.get(AGENT_PACKAGES_KEY) or {}
    if not isinstance(packages, dict) or not all(
        isinstance(package, dict) and isinstance(package.get(SOUL_KEY), dict) for package in packages.values()
    ):
        raise FolderRefusedError(
            [*packing.problems, FolderProblem(APP_FILE, "each Agent in agent_packages needs a soul")]
        )
    form = form_of(folder)
    packages = {ref: form.packed_package(package, folder) for ref, package in packages.items()}
    if packages:
        app[AGENT_PACKAGES_KEY] = packages
    used_refs = set(folder.agent_users().values())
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
    reported = {problem.path for problem in packing.problems}
    leftovers = dict.fromkeys(
        _leftover_problem(path, packages, form)
        for path in sorted(set(folder.files) - packing.used)
        if not any(path == other or path.startswith(f"{other}/") for other in reported)
    )
    packing.problems.extend(leftovers)
    if packing.problems:
        raise FolderRefusedError(packing.problems)
    body = dump_yaml(app)
    _refuse_oversized(body)
    try:
        manifest = _MANIFEST_FORMATS[form].write(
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
