"""What saving one folder over another would change, named the way a person would name it."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from domain.app_folder.document import (
    AGENT_PACKAGES_KEY,
    APP_FILE,
    APP_KEY,
    CONVERSATION_VARIABLES_KEY,
    ENVIRONMENT_VARIABLES_KEY,
    GRAPH_KEY,
    NAME_KEY,
    WORKFLOW_KEY,
    AppFolder,
    items,
    mapping,
)
from domain.app_folder.forms import Subject, SubjectKey, form_of
from domain.workflow.canvas import CANVAS_VIEW_KEY, SOURCE_HANDLE
from libs.canonical_json import canonical, same_value

# What a save never takes from a folder, beside the canvas view: the list of plugins.
_DEPENDENCIES_KEY: Final = "dependencies"
_NAMED_LISTS: Final = (
    (ENVIRONMENT_VARIABLES_KEY, "environment variable"),
    (CONVERSATION_VARIABLES_KEY, "conversation variable"),
)


class ChangeKind(StrEnum):
    ADDED = "added"
    CHANGED = "changed"
    REMOVED = "removed"


@dataclass(frozen=True, slots=True)
class FolderChange:
    """One thing saving the folder would change; ``subject`` names it the way a person would."""

    kind: ChangeKind
    subject: str


def folder_changes(before: AppFolder, after: AppFolder) -> list[FolderChange]:
    """What saving ``after`` over ``before`` would change. Empty exactly when nothing would.

    ``app.yaml`` is compared by its content, so layout and quoting differences are no change. A difference the named
    parts do not show is still reported, as ``app.yaml``.
    """
    changes = _changes_between(_subjects(before), _subjects(after))
    if not changes and not same_value(_editable(before), _editable(after)):
        changes = [FolderChange(ChangeKind.CHANGED, APP_FILE)]
    return [*changes, *_changes_between(_file_subjects(before), _file_subjects(after))]


def _file_subjects(folder: AppFolder) -> dict[SubjectKey, Subject]:
    return {(path,): Subject(path, hashlib.sha256(data).hexdigest()) for path, data in folder.files.items()}


def _editable(folder: AppFolder) -> dict[str, object]:
    app = dict(folder.app)
    if folder.graph:
        app = dict(folder.with_graph({key: value for key, value in folder.graph.items() if key != CANVAS_VIEW_KEY}).app)
    return {key: value for key, value in app.items() if key != _DEPENDENCIES_KEY}


def _changes_between(before: Mapping[SubjectKey, Subject], after: Mapping[SubjectKey, Subject]) -> list[FolderChange]:
    return [
        *(
            FolderChange(ChangeKind.CHANGED, subject.label)
            for key, subject in after.items()
            if key in before and canonical(before[key].value) != canonical(subject.value)
        ),
        *(FolderChange(ChangeKind.ADDED, subject.label) for key, subject in after.items() if key not in before),
        *(FolderChange(ChangeKind.REMOVED, subject.label) for key, subject in before.items() if key not in after),
    ]


def _subjects(folder: AppFolder) -> dict[SubjectKey, Subject]:
    """Every part of ``app.yaml`` a person would name, by what identifies it."""
    found: dict[SubjectKey, Subject] = {}
    for key, subject in [
        *_graph_subjects(folder),
        *_workflow_subjects(folder),
        *(
            named
            for name, package in folder.agent_packages.items()
            for named in form_of(folder).subjects(name, package).items()
        ),
        *(((APP_KEY, key), Subject(f"app {key}", value)) for key, value in folder.settings.items()),
        *(
            ((key,), Subject(key, value))
            for key, value in _editable(folder).items()
            if key not in {WORKFLOW_KEY, AGENT_PACKAGES_KEY, APP_KEY}
        ),
    ]:
        _put(found, key, subject)
    return found


def _graph_subjects(folder: AppFolder) -> list[tuple[SubjectKey, Subject]]:
    graph = folder.graph
    nodes = [node for node in items(graph.get("nodes")) if isinstance(node, dict)]
    titles = {str(node.get("id")): str(mapping(node.get("data")).get("title") or node.get("id")) for node in nodes}
    steps: list[tuple[SubjectKey, Subject]] = [
        (("step", node_id), Subject(f"step {titles[node_id]}", node))
        for node_id, node in ((str(node.get("id")), node) for node in nodes)
    ]
    connections = [_connection(edge, titles) for edge in items(graph.get("edges")) if isinstance(edge, dict)]
    others: list[tuple[SubjectKey, Subject]] = [
        ((GRAPH_KEY, key), Subject(f"graph {key}", value))
        for key, value in graph.items()
        if key not in {"nodes", "edges", CANVAS_VIEW_KEY}
    ]
    return [*steps, *connections, *others]


def _connection(edge: Mapping[str, object], titles: Mapping[str, str]) -> tuple[SubjectKey, Subject]:
    source, target = str(edge.get("source")), str(edge.get("target"))
    handle, target_handle = edge.get("sourceHandle"), edge.get("targetHandle")
    branch = f" ({handle})" if handle not in (None, SOURCE_HANDLE) else ""
    label = f"connection {titles.get(source, source)} -> {titles.get(target, target)}{branch}"
    return ("connection", source, str(handle), target, str(target_handle)), Subject(label, edge)


def _workflow_subjects(folder: AppFolder) -> list[tuple[SubjectKey, Subject]]:
    workflow = mapping(folder.app.get(WORKFLOW_KEY))
    return [
        *(
            ((key, name), Subject(f"{label} {name}", variable))
            for key, label in _NAMED_LISTS
            for name, variable in ((str(mapping(one).get(NAME_KEY)), one) for one in items(workflow.get(key)))
        ),
        *(
            ((WORKFLOW_KEY, key), Subject(f"workflow {key}", value))
            for key, value in workflow.items()
            if key not in {GRAPH_KEY, *(name for name, _ in _NAMED_LISTS)}
        ),
    ]


def _put(found: dict[SubjectKey, Subject], key: SubjectKey, subject: Subject) -> None:
    """Add ``subject`` under ``key``, numbering repeats of one key so none hides another."""
    repeats = (key if index == 0 else (*key, str(index)) for index in range(len(found) + 1))
    found[next(candidate for candidate in repeats if candidate not in found)] = subject
