"""A folder never chooses the connected account of a step: a saved step keeps its own on every save."""

from __future__ import annotations

from domain.app_folder.document import APP_FILE, AppFolder, JsonMapping
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.workflow.step_accounts import without_accounts


def without_accounts_sent(folder: AppFolder, shown: AppFolder) -> tuple[AppFolder, list[FolderIssue]]:
    """``folder`` without the accounts its steps name, and a warning for each step that names one.

    ``shown`` is the app's folder as it is now, which tells the type of a step that leaves it out. A warning does not
    repeat what was written, which may be a key someone pasted.
    """
    types = {step_id: data.get("type") for step_id, data in shown.steps()}
    issues: list[FolderIssue] = []

    def bare(step_id: str, data: JsonMapping) -> JsonMapping:
        without = without_accounts(data, types.get(step_id))
        # A trigger step always has the setting, so an empty one that was added names no account.
        if {**without, **data} != without:
            issues.append(_ignored(step_id))
        return without

    return folder.with_step_data(bare), issues


def _ignored(step_id: str) -> FolderIssue:
    return FolderIssue(
        FolderIssueCode.ACCOUNT_IGNORED,
        f"Step {step_id!r} names an account, but a folder cannot choose one, so that was ignored. "
        "set.console_app.credential chooses one for a tool step, set.console_app.subscription for a trigger",
        APP_FILE,
        step_id,
        ("nodes", step_id, "data"),
    )
