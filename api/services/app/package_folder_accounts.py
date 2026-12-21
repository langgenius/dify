"""The line in an app folder that says which connected account a step uses.

It is there to be read, such as ``account: Team key (a041330f)``. A save never takes an account from it: the saved
step keeps its own, and a person connects another one in Dify.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from constants.trigger import TRIGGER_PLUGIN_NODE_TYPE
from graphon.enums import BuiltinNodeTypes
from services.app.package_folder import APP_FILE, Folder, folder_graph, with_graph
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.app.package_folder_rules import StepAccount

# The setting that holds the account's id, by step type. A folder never shows the id itself.
STEP_ACCOUNT_KEYS: Final[Mapping[str, str]] = {
    BuiltinNodeTypes.TOOL: "credential_id",
    TRIGGER_PLUGIN_NODE_TYPE: "subscription_id",
}
_LINE_KEY: Final = "account"


def with_account_lines(folder: Folder, accounts: Mapping[str, StepAccount]) -> Folder:
    """``folder`` with the account of each step in ``accounts``, by step id, written into the step.

    Precondition: ``folder`` is one the server made, so its ``app.yaml`` is readable.
    """
    if not accounts:
        return folder
    graph = folder_graph(folder)
    nodes = [
        {**node, "data": {**node["data"], _LINE_KEY: accounts[node["id"]].label}} if node["id"] in accounts else node
        for node in graph["nodes"]
    ]
    return with_graph(folder, {**graph, "nodes": nodes})


def _has_line(node: object) -> bool:
    data = node.get("data") if isinstance(node, dict) else None
    return isinstance(data, dict) and _LINE_KEY in data and str(data.get("type")) in STEP_ACCOUNT_KEYS


def without_account_lines(folder: Folder) -> tuple[Folder, dict[str, object]]:
    """``folder`` without its account lines, and the lines by step id. Precondition: ``app.yaml`` is readable."""
    graph = folder_graph(folder)
    nodes = graph.get("nodes")
    if not isinstance(nodes, list) or not any(_has_line(node) for node in nodes):
        return folder, {}
    lines = {str(node.get("id")): node["data"][_LINE_KEY] for node in nodes if _has_line(node)}
    bare = [
        {**node, "data": {key: value for key, value in node["data"].items() if key != _LINE_KEY}}
        if _has_line(node)
        else node
        for node in nodes
    ]
    return with_graph(folder, {**graph, "nodes": bare}), lines


def account_line_issues(lines: Mapping[str, object], accounts: Mapping[str, StepAccount]) -> list[FolderIssue]:
    """A warning for each line that names another account than the step's own, since a save does not use it."""
    own = {step_id: accounts[step_id].label if step_id in accounts else None for step_id in lines}
    return [
        FolderIssue(
            FolderIssueCode.ACCOUNT_IGNORED,
            f"Step {step_id!r} says it uses the account {line!r}, but a folder cannot choose an account. "
            + ("It has none of its own" if own[step_id] is None else f"It keeps {own[step_id]!r}")
            + "; a person can connect another one in Dify",
            APP_FILE,
            step_id,
            ("nodes", step_id, "data", _LINE_KEY),
        )
        for step_id, line in lines.items()
        if line and line != own[step_id]
    ]
