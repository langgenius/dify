"""An App package (``.ifpkg``) as a folder an agent can edit, and the folder back as a package.

The folder holds what a person would edit and nothing the server makes:

  app.yaml                                    the App DSL; Agents' skills and files listed by name only
  agents/<agent>/skills/<skill>/...           an Agent's own skills, unzipped
  agents/<agent>/workspace_skills/<skill>/... shared skills the Agent uses, read only here
  agents/<agent>/files/<file>                 an Agent's files
  icons/<icon>                                image icons, by their package name

Each Agent's folder is named after the Agent. Resource ids, sizes and checksums are not in the folder;
packing makes them from its contents. The web page's settings (``site``) are not edited here.
"""

from __future__ import annotations

import hashlib
import io
import mimetypes
import posixpath
import re
import unicodedata
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final

import yaml
from pydantic import ValidationError

from domain.workflow.agent_node import iter_agent_v2_nodes
from services.agent.roster_package_entities import (
    PackageIcon,
    PackageSkillScope,
    RosterAgentPackageApp,
    RosterAgentPackageFile,
    RosterAgentPackageSkill,
)
from services.app_package_service import AppPackageManifest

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
_AGENT_PACKAGES_KEY: Final = "agent_packages"
_PACKAGE_REF_KEY: Final = "package_ref"
_AGENT_BINDING_KEY: Final = "agent_binding"
_AGENT_JOB_KEY: Final = "agent_job"
_SESSION_GENERATION_KEYS: Final = ("agent_session_generation",)
_JOB_SESSION_GENERATION_KEY: Final = "session_generation"
_SERVER_FIELDS: Final = frozenset({"file_id", "size", "hash", "description", "is_missing"})
_UPLOAD_FILE_KIND: Final = "upload_file"
_DEFAULT_MIME: Final = "application/octet-stream"
_FILE_EXTENSION: Final = re.compile(r"\.[a-z0-9]{1,16}")
_FALLBACK_EXTENSION: Final = ".bin"
_FOLDER_NAME_JUNK: Final = re.compile(r"[^\w]+")
_FIXED_ZIP_TIME: Final = (1980, 1, 1, 0, 0, 0)
_SKILL_ID_PREFIX: Final = "s"
_FILE_ID_PREFIX: Final = "f"


@dataclass(frozen=True)
class FolderProblem:
    """Why a folder cannot become a package; ``path`` is the folder path it is about."""

    path: str
    message: str


class FolderRefusedError(Exception):
    def __init__(self, problems: list[FolderProblem]) -> None:
        super().__init__("; ".join(f"{problem.path}: {problem.message}" for problem in problems))
        self.problems = problems


class _ReadableDumper(yaml.SafeDumper):
    """Writes prompts and code as readable lines instead of one escaped string."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


_ReadableDumper.add_representer(str, _represent_str)


def dump_yaml(data: object) -> bytes:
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
    """The folder's ``app.yaml`` as a mapping. Raises FolderRefusedError when it is missing or not a mapping."""
    content = folder.get(APP_FILE)
    if content is None:
        raise FolderRefusedError([FolderProblem(APP_FILE, "is missing")])
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise FolderRefusedError([FolderProblem(APP_FILE, str(error).splitlines()[0])]) from error
    if not isinstance(data, dict):
        raise FolderRefusedError([FolderProblem(APP_FILE, "must be a YAML mapping")])
    return data


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _segment(name: object) -> str | None:
    """``name`` as one path segment, or None when it cannot be one."""
    if not isinstance(name, str) or name in {"", ".", ".."}:
        return None
    if any(char in "/\\" or ord(char) < 0x20 for char in name):
        return None
    return unicodedata.normalize("NFC", name)


def _bound_agent_steps(app: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each Agent step bound to a packaged Agent, with its id and data; roster links have no package reference."""
    workflow = app.get("workflow")
    graph = workflow.get("graph") if isinstance(workflow, dict) else None
    for node_id, data in iter_agent_v2_nodes(graph if isinstance(graph, dict) else {}):
        binding = data.get(_AGENT_BINDING_KEY)
        if isinstance(data, dict) and isinstance(binding, dict) and isinstance(binding.get(_PACKAGE_REF_KEY), str):
            yield node_id, data


def _node_agent_refs(app: Mapping[str, Any]) -> dict[str, str]:
    """Step id to the Agent package it uses."""
    return {node_id: data[_AGENT_BINDING_KEY][_PACKAGE_REF_KEY] for node_id, data in _bound_agent_steps(app)}


def _agent_folder_names(packages: Mapping[str, Any], *, keep: Mapping[str, str]) -> dict[str, str]:
    """Name each Agent's folder after the Agent. ``keep`` holds names already chosen, by package reference."""
    names = dict(keep)
    for ref, package in packages.items():
        if ref in names:
            continue
        metadata = package.get("metadata") if isinstance(package, dict) else None
        title = metadata.get("name") if isinstance(metadata, dict) else None
        base = _FOLDER_NAME_JUNK.sub("-", str(title or ref).lower()).strip("-_") or ref
        name, suffix = base, 2
        while name in names.values():
            name, suffix = f"{base}-{suffix}", suffix + 1
        names[ref] = name
    return names


def _implied_file_fields(name: str) -> dict[str, str]:
    """What packing writes for a file that ``app.yaml`` lists by name only."""
    return {"file_kind": _UPLOAD_FILE_KIND, "mime_type": mimetypes.guess_type(name)[0] or _DEFAULT_MIME}


def _implied_skill_fields() -> dict[str, str]:
    return {"file_kind": "tool_file", "mime_type": "application/zip"}


def _folder_entry(item: dict[str, Any], implied: Mapping[str, str]) -> dict[str, Any]:
    """An Agent's skill or file entry without what packing makes; a missing one stays as it is."""
    if item.get("is_missing"):
        return item
    return {key: value for key, value in item.items() if key not in _SERVER_FIELDS and implied.get(key) != value}


def _unzip_skill(content: bytes, root: str, out: dict[str, bytes]) -> None:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = posixpath.normpath(info.filename)
            if path.startswith(("/", "..")) or "\\" in path:
                raise ValueError(f"{root}: unsafe path {info.filename!r} in a packaged skill")
            out[f"{root}/{path}"] = archive.read(info)


def folder_of_package(package: bytes, *, like: Mapping[str, Any] | None = None) -> dict[str, bytes]:
    """The folder of an App package this server exported.

    ``like`` is the ``app.yaml`` of a folder already sent: its Agents keep their folder names, so a renamed
    Agent compares as a change, not as a removed and an added folder. Bundled workflow tools are left out;
    the steps that call them keep their plain references.
    """
    folder: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        manifest = AppPackageManifest.model_validate(yaml.safe_load(archive.read(MANIFEST_FILE)))
        app: dict[str, Any] = yaml.safe_load(archive.read(manifest.apps[0].path))
        packages: dict[str, Any] = app.get(_AGENT_PACKAGES_KEY) or {}
        sent_refs = _node_agent_refs(like) if like is not None else {}
        keep = {ref: sent_refs[node] for node, ref in _node_agent_refs(app).items() if node in sent_refs}
        names = _agent_folder_names(packages, keep=keep)
        for ref, resources in manifest.agent_resources.items():
            home = f"{AGENTS_DIR}/{names[ref]}"
            soul = packages[ref]["soul"]
            for skill in resources.skills:
                _unzip_skill(archive.read(skill.path), f"{home}/{skill.scope.folder}/{skill.name}", folder)
            file_paths = {item.id: item.path for item in resources.files}
            for item in soul.get("config_files") or []:
                if not item.get("is_missing"):
                    folder[f"{home}/{FILES_DIR}/{item['name']}"] = archive.read(file_paths[item["file_id"]])
            soul["config_skills"] = [
                _folder_entry(item, _implied_skill_fields()) for item in soul.get("config_skills") or []
            ]
            soul["config_files"] = [
                _folder_entry(item, _implied_file_fields(item["name"])) for item in soul.get("config_files") or []
            ]
        for icon in manifest.icons:
            folder[f"{ICONS_DIR}/{icon.path}"] = archive.read(icon.path)
    for _, data in _bound_agent_steps(app):
        data[_AGENT_BINDING_KEY][_PACKAGE_REF_KEY] = names[data[_AGENT_BINDING_KEY][_PACKAGE_REF_KEY]]
        for key in _SESSION_GENERATION_KEYS:
            data.pop(key, None)
        job = data.get(_AGENT_JOB_KEY)
        if isinstance(job, dict):
            job.pop(_JOB_SESSION_GENERATION_KEY, None)
    if packages:
        app[_AGENT_PACKAGES_KEY] = {names[ref]: value for ref, value in packages.items()}
    for key in NOT_EDITED_KEYS:
        app.pop(key, None)
    folder[APP_FILE] = dump_yaml(app)
    return folder


@dataclass
class _Packing:
    """The package members being built, the next resource number per kind, and where each resource came from."""

    members: dict[str, bytes] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)

    def add(self, prefix: str, extension: str, data: bytes, *, source: str) -> tuple[str, str]:
        self.counts[prefix] = self.counts.get(prefix, 0) + 1
        resource_id = f"{prefix}_{self.counts[prefix]:06d}"
        path = f"{resource_id}{extension}"
        self.members[path] = data
        self.sources[resource_id] = source
        return resource_id, path


@dataclass(frozen=True)
class PackedFolder:
    """A folder's package, and the folder path of each packaged resource, by resource id."""

    package: bytes
    sources: Mapping[str, str]


def _children(folder: Folder, prefix: str) -> dict[str, dict[str, bytes]]:
    """The entries directly under ``prefix``: each name with the files under it, by their path below the name."""
    found: dict[str, dict[str, bytes]] = {}
    for path, data in folder.items():
        if not path.startswith(f"{prefix}/"):
            continue
        name, _, rest = path[len(prefix) + 1 :].partition("/")
        found.setdefault(name, {})[rest] = data
    return found


def _listed_names(items: object, *, where: str, key: str, problems: list[FolderProblem]) -> list[str]:
    """The names an Agent lists under ``key``, without the entries the app already marks missing."""
    names: list[str] = []
    for item in items if isinstance(items, list) else []:
        name = _segment(item.get("name")) if isinstance(item, dict) else None
        if name is None:
            problems.append(
                FolderProblem(APP_FILE, f"{where}: each entry in {key} needs a name that is one path segment")
            )
        elif not item.get("is_missing"):
            names.append(name)
    for name in sorted({name for name in names if names.count(name) > 1}):
        problems.append(FolderProblem(APP_FILE, f"{where}: {key} lists {name!r} twice"))
    return list(dict.fromkeys(names))


def _pack_agent(
    folder: Folder, *, ref: str, package: dict[str, Any], packing: _Packing, problems: list[FolderProblem]
) -> dict[str, Any]:
    """Pack one Agent's skills and files, fill their entries' ids, and return its resource index."""
    home, where = f"{AGENTS_DIR}/{ref}", f"Agent {ref!r}"
    soul = package["soul"]
    skills: list[RosterAgentPackageSkill] = []
    files: list[RosterAgentPackageFile] = []
    listed = {
        PackageSkillScope.AGENT_CONFIG: _listed_names(
            soul.get("config_skills"), where=where, key="config_skills", problems=problems
        ),
        PackageSkillScope.WORKSPACE: _listed_names(
            package.get("workspace_skills"), where=where, key="workspace_skills", problems=problems
        ),
    }
    for scope, names in listed.items():
        present = _children(folder, f"{home}/{scope.folder}")
        for name in names:
            tree = present.get(name)
            path = f"{home}/{scope.folder}/{name}"
            if tree is None or "" in tree:
                problems.append(
                    FolderProblem(path, f"{where} lists the skill {name!r}, but this folder does not exist")
                )
                continue
            if SKILL_ENTRY_FILE not in tree:
                problems.append(FolderProblem(f"{path}/{SKILL_ENTRY_FILE}", "does not exist"))
                continue
            content = zip_folder(tree)
            resource_id, member = packing.add(_SKILL_ID_PREFIX, ".zip", content, source=path)
            skills.append(
                RosterAgentPackageSkill(
                    id=resource_id, path=member, size=len(content), sha256=_digest(content), scope=scope, name=name
                )
            )
        problems.extend(
            FolderProblem(f"{home}/{scope.folder}/{name}", "is not listed in app.yaml")
            for name in sorted(set(present) - set(names))
        )
    skill_ids = {item.name: item.id for item in skills if item.scope == PackageSkillScope.AGENT_CONFIG}
    for item in soul.get("config_skills") or []:
        name = _segment(item.get("name"))
        if not item.get("is_missing") and name in skill_ids:
            item["file_id"] = skill_ids[name]
    file_names = _listed_names(soul.get("config_files"), where=where, key="config_files", problems=problems)
    present_files = _children(folder, f"{home}/{FILES_DIR}")
    file_ids: dict[str, str] = {}
    for name in file_names:
        tree = present_files.get(name)
        path = f"{home}/{FILES_DIR}/{name}"
        if tree is None or set(tree) != {""}:
            problems.append(FolderProblem(path, f"{where} lists the file {name!r}, but it is not a file here"))
            continue
        content = tree[""]
        extension = posixpath.splitext(name)[1].lower()
        resource_id, member = packing.add(
            _FILE_ID_PREFIX,
            extension if _FILE_EXTENSION.fullmatch(extension) else _FALLBACK_EXTENSION,
            content,
            source=path,
        )
        files.append(RosterAgentPackageFile(id=resource_id, path=member, size=len(content), sha256=_digest(content)))
        file_ids[name] = resource_id
    problems.extend(
        FolderProblem(f"{home}/{FILES_DIR}/{name}", "is not listed in app.yaml")
        for name in sorted(set(present_files) - set(file_names))
    )
    for item in soul.get("config_files") or []:
        name = _segment(item.get("name"))
        if not item.get("is_missing") and name in file_ids:
            item.update({**_implied_file_fields(name), **item, "file_id": file_ids[name]})
    return {"skills": skills, "files": files}


def package_of_folder(folder: Folder) -> PackedFolder:
    """The App package a folder describes. Raises FolderRefusedError listing every problem found."""
    app = load_app_document(folder)
    problems = [
        FolderProblem(APP_FILE, f"`{key}` (the web page's settings) is not edited in the folder")
        for key in NOT_EDITED_KEYS
        if key in app
    ]
    packages = app.get(_AGENT_PACKAGES_KEY) or {}
    if not isinstance(packages, dict) or not all(
        isinstance(package, dict) and isinstance(package.get("soul"), dict) for package in packages.values()
    ):
        raise FolderRefusedError([*problems, FolderProblem(APP_FILE, "each Agent in agent_packages needs a soul")])
    used = set(_node_agent_refs(app).values())
    problems.extend(
        FolderProblem(APP_FILE, f"a step uses the Agent {ref!r}, which is not in agent_packages")
        for ref in sorted(used - set(packages))
    )
    problems.extend(FolderProblem(APP_FILE, f"no step uses the Agent {ref!r}") for ref in sorted(set(packages) - used))
    problems.extend(
        FolderProblem(f"{AGENTS_DIR}/{name}", "belongs to no Agent in app.yaml")
        for name in sorted(set(_children(folder, AGENTS_DIR)) - set(packages))
    )
    packing = _Packing()
    agent_resources = {
        ref: _pack_agent(folder, ref=ref, package=package, packing=packing, problems=problems)
        for ref, package in packages.items()
        if _segment(ref) == ref
    }
    problems.extend(
        FolderProblem(APP_FILE, f"the Agent name {ref!r} must be one path segment")
        for ref in packages
        if _segment(ref) != ref
    )
    icons: list[PackageIcon] = []
    for name, tree in sorted(_children(folder, ICONS_DIR).items()):
        path = f"{ICONS_DIR}/{name}"
        if set(tree) != {""}:
            problems.append(FolderProblem(path, "must be a file"))
            continue
        content = tree[""]
        try:
            icons.append(PackageIcon(id=name.partition(".")[0], path=name, size=len(content), sha256=_digest(content)))
        except ValidationError:
            problems.append(FolderProblem(path, "must be named i_ and six digits, with an image extension"))
            continue
        packing.members[name] = content
    known = {APP_FILE} | {path for path in folder if path.startswith((f"{AGENTS_DIR}/", f"{ICONS_DIR}/"))}
    problems.extend(FolderProblem(path, "is not part of an App folder") for path in sorted(set(folder) - known))
    if problems:
        raise FolderRefusedError(problems)
    body = dump_yaml(app)
    try:
        manifest = AppPackageManifest(
            format=_APP_FORMAT,
            format_version=_APP_FORMAT_VERSION,
            apps=[RosterAgentPackageApp(path=APP_FILE, size=len(body), sha256=_digest(body))],
            agent_resources=agent_resources,
            icons=icons,
        )
    except ValidationError as error:
        raise FolderRefusedError([FolderProblem(APP_FILE, _first_error(error))]) from error
    members = {MANIFEST_FILE: dump_yaml(manifest.model_dump(mode="json", exclude_defaults=True)), APP_FILE: body}
    return PackedFolder(package=zip_folder({**members, **packing.members}), sources=packing.sources)


def _first_error(error: ValidationError) -> str:
    detail = error.errors()[0]
    return f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"


class ChangeKind(StrEnum):
    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"


@dataclass(frozen=True)
class FolderChange:
    """One thing saving the folder would change; ``subject`` names it the way a person would."""

    kind: ChangeKind
    subject: str


_WORKFLOW_KEY: Final = "workflow"
_GRAPH_KEY: Final = "graph"
_NAMED_LISTS: Final = (
    ("environment_variables", "environment variable"),
    ("conversation_variables", "conversation variable"),
)


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


@dataclass(frozen=True)
class _Subject:
    label: str
    value: object


def _subjects(app: Mapping[str, Any]) -> dict[tuple[str, ...], _Subject]:
    """Every part of ``app.yaml`` a person would name, keyed by what identifies it, with its label and value."""
    found: dict[tuple[str, ...], _Subject] = {}
    workflow = _mapping(app.get(_WORKFLOW_KEY))
    graph = _mapping(workflow.get(_GRAPH_KEY))
    nodes = [node for node in graph.get("nodes") or [] if isinstance(node, dict)]
    titles = {str(node.get("id")): str(_mapping(node.get("data")).get("title") or node.get("id")) for node in nodes}
    for node in nodes:
        node_id = str(node.get("id"))
        found["step", node_id] = _Subject(f"step {titles[node_id]}", node)
    for edge in graph.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        source, target, handle = str(edge.get("source")), str(edge.get("target")), edge.get("sourceHandle")
        branch = f" ({handle})" if handle not in (None, "source") else ""
        label = f"connection {titles.get(source, source)} -> {titles.get(target, target)}{branch}"
        found["connection", source, str(handle), target] = _Subject(label, edge)
    for key, value in graph.items():
        if key not in {"nodes", "edges"}:
            found["graph", key] = _Subject(f"graph {key}", value)
    for key, label in _NAMED_LISTS:
        for variable in workflow.get(key) or []:
            name = str(_mapping(variable).get("name"))
            found[key, name] = _Subject(f"{label} {name}", variable)
    for key, value in workflow.items():
        if key not in {_GRAPH_KEY, *(name for name, _ in _NAMED_LISTS)}:
            found[_WORKFLOW_KEY, key] = _Subject(f"workflow {key}", value)
    for name, package in _mapping(app.get(_AGENT_PACKAGES_KEY)).items():
        found[_AGENT_PACKAGES_KEY, name] = _Subject(f"Agent {name}", package)
    for key, value in _mapping(app.get("app")).items():
        found["app", key] = _Subject(f"app {key}", value)
    for key, value in app.items():
        if key not in {_WORKFLOW_KEY, _AGENT_PACKAGES_KEY, "app"}:
            found[(key,)] = _Subject(key, value)
    return found


def _changes_between[K](before: Mapping[K, _Subject], after: Mapping[K, _Subject]) -> list[FolderChange]:
    return [
        *(
            FolderChange(ChangeKind.CHANGED, subject.label)
            for key, subject in after.items()
            if key in before and before[key].value != subject.value
        ),
        *(FolderChange(ChangeKind.ADDED, subject.label) for key, subject in after.items() if key not in before),
        *(FolderChange(ChangeKind.REMOVED, subject.label) for key, subject in before.items() if key not in after),
    ]


def folder_changes(before: Folder, after: Folder) -> list[FolderChange]:
    """What saving ``after`` over ``before`` would change. Empty means nothing would.

    ``app.yaml`` is compared by its content, so layout and quoting differences are no change.
    Both folders must have a readable ``app.yaml``.
    """
    changes = _changes_between(_subjects(load_app_document(before)), _subjects(load_app_document(after)))
    files_before = {path: _Subject(path, data) for path, data in before.items() if path != APP_FILE}
    files_after = {path: _Subject(path, data) for path, data in after.items() if path != APP_FILE}
    return [*changes, *_changes_between(files_before, files_after)]
