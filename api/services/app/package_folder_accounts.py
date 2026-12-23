"""The line in an app folder that says which connected account a step uses.

It is there to be read, such as ``account: Team key (a041330f)``. A save never takes an account from it: the saved
step keeps its own, and choosing another one is an operation of its own.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from domain.app_folder.document import APP_FILE, AppFolder
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.app.package_folder_rules import StepAccount
from services.workflow.step_accounts import without_accounts

# No step type may have a setting of this name.
ACCOUNT_LINE_KEY: Final = "account"


def with_account_lines(folder: AppFolder, accounts: Mapping[str, StepAccount]) -> AppFolder:
    """``folder`` with the account of each step in ``accounts``, by step id, written into the step."""
    return folder.with_step_data(
        lambda step_id, data: {**data, ACCOUNT_LINE_KEY: accounts[step_id].label} if step_id in accounts else data
    )


def without_accounts_sent(folder: AppFolder, shown: AppFolder) -> tuple[AppFolder, dict[str, list[object]]]:
    """``folder`` without the accounts its steps name, and what each step named, by step id.

    ``shown`` is the app's folder as it is now, which tells the type of a step that leaves it out.
    """
    graph = folder.graph
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return folder, {}
    types = {step_id: data.get("type") for step_id, data in shown.steps()}
    named: dict[str, list[object]] = {}
    bare = [_bare(node, types, named) for node in nodes]
    return (folder.with_graph({**graph, "nodes": bare}), named) if bare != nodes else (folder, named)


def _bare(node: object, types: Mapping[str, object], named: dict[str, list[object]]) -> object:
    data = node.get("data") if isinstance(node, dict) else None
    if not isinstance(node, dict) or not isinstance(data, dict):
        return node
    step_id = str(node.get("id"))
    unlined = {key: value for key, value in data.items() if key != ACCOUNT_LINE_KEY}
    bare = without_accounts(unlined, types.get(step_id))
    chosen = [data.get(ACCOUNT_LINE_KEY), *_removed(unlined, bare)]
    if any(chosen):
        named[step_id] = [value for value in chosen if value]
    return {**node, "data": bare}


def _removed(before: object, after: object) -> list[object]:
    """Every value inside ``before`` that ``after`` has not, at any depth."""
    if isinstance(before, Mapping) and isinstance(after, Mapping):
        return [found for key, value in before.items() for found in _removed(value, after.get(key))]
    if isinstance(before, list) and isinstance(after, list):
        return [found for old, new in zip(before, after, strict=True) for found in _removed(old, new)]
    return [] if before == after else [before]


def account_issues(named: Mapping[str, Sequence[object]], accounts: Mapping[str, StepAccount]) -> list[FolderIssue]:
    """A warning for each step that names another account than the one its folder shows, since a save ignores it.

    It does not repeat what was written, which may be a key someone pasted.
    """
    own = {step_id: accounts[step_id].label if step_id in accounts else None for step_id in named}
    return [
        FolderIssue(
            FolderIssueCode.ACCOUNT_IGNORED,
            f"Step {step_id!r} names an account, but a folder cannot choose one, so that was ignored. "
            "set.console_app.credential chooses one for a tool step, set.console_app.subscription for a trigger",
            APP_FILE,
            step_id,
            ("nodes", step_id, "data"),
        )
        for step_id, values in named.items()
        if any(value != own[step_id] for value in values)
    ]
