"""Edit an app as a folder: export the folder, check an edited one, and save it.

What a folder holds, how it is checked and how it is saved belong to its ``FolderKind``; the flow here is the same for
all of them. Check saves nothing. Import runs the same check and saves a folder that can be saved over the draft.

Invariants:
- Check reports ``valid`` only when the folder packs into a package that keeps all of its files, passes every
  check an import makes before writing, and changes nothing the folder may not change.
- Import saves only a folder check reports savable and changed. The last save wins: there is no merge with edits
  made since the folder was exported.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final, Protocol

from domain.app_folder.comparison import FolderChange
from domain.app_folder.document import APP_FILE, FolderProblem
from machinery.context import RequestContext
from services.app.package_folder import Folder, path_problems, zip_folder
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.errors.app import DraftChangedError
from services.workflow.graph_check import IssueSeverity

_FOLDER_EXTENSION = ".zip"
# A save is bound to the draft its folder was completed from; another save landing in between makes it start again.
_SAVE_ATTEMPTS: Final = 3


@dataclass(frozen=True)
class PackageSave:
    """What saving a package in place did. ``error`` is absent when it saved; ``warnings`` name what is left to do,
    such as connecting a new tool's account, or a step after the save that failed."""

    error: str | None
    warnings: tuple[FolderIssue, ...]


@dataclass(frozen=True)
class FolderLimits:
    """The most files and bytes a folder may hold; the folder upload enforces the same limits."""

    max_entries: int
    max_bytes: int


class FolderNotExportableError(Exception):
    """The app cannot be shown as a folder: ``problems`` says which paths or limits stand in the way."""

    def __init__(self, problems: list[FolderProblem]) -> None:
        super().__init__("; ".join(f"{problem.path}: {problem.message}" for problem in problems))
        self.problems = problems


@dataclass(frozen=True)
class FolderCheck:
    """``changes`` is empty when saving would change nothing, or when ``app.yaml`` could not be read."""

    changes: list[FolderChange]
    issues: list[FolderIssue]
    missing_plugins: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not any(issue.severity is IssueSeverity.ERROR for issue in self.issues)

    @property
    def savable(self) -> bool:
        """Whether import saves the folder; an unfinished app is savable but not valid, as on the canvas."""
        return not any(issue.stops_save for issue in self.issues)


@dataclass(frozen=True)
class FolderImport:
    """The check of a sent folder and whether it was saved. A folder that is not savable or has no changes is not
    saved; ``check`` then also carries why a save failed or what the saved app still needs connected."""

    check: FolderCheck
    saved: bool


@dataclass(frozen=True)
class FolderExport:
    filename: str
    content: bytes


@dataclass(frozen=True)
class CurrentFolder:
    """What an app has saved now, as the folder an agent gets. ``name`` is without a file extension."""

    name: str
    folder: Folder


@dataclass(frozen=True)
class CheckedFolder:
    """A check of a sent folder with what saving it needs: its package, absent when it does not pack.

    ``token`` names the saved state the folder was checked against.
    """

    check: FolderCheck
    package: bytes | None
    token: str


class FolderKind(Protocol):
    """What can be edited as a folder. Each method raises what its own reader raises for an app it cannot find."""

    def current(self, context: RequestContext, app_id: str) -> CurrentFolder: ...

    def checked(self, context: RequestContext, app_id: str, folder: Folder) -> CheckedFolder:
        """Every problem saving ``folder`` would meet and what it would change; writes nothing."""
        ...

    def save(self, context: RequestContext, app_id: str, package: bytes, *, token: str) -> PackageSave:
        """Save a package ``checked`` made. Raises DraftChangedError when ``token`` no longer names what is saved."""
        ...


class AppPackageFolderService:
    """The flow every kind of folder shares: export, check, import, and starting again after another save."""

    def __init__(self, *, kind: FolderKind, limits: FolderLimits) -> None:
        self._kind = kind
        self._limits = limits

    def export_folder(self, context: RequestContext, app_id: str) -> FolderExport:
        """The saved draft as a zipped folder that check accepts back unchanged.

        Raises FolderNotExportableError when the folder would break the folder upload's path rules or limits,
        and what the kind raises for the app itself.
        """
        current = self._kind.current(context, app_id)
        problems = [*path_problems(current.folder), *self._limit_problems(current.folder)]
        if problems:
            raise FolderNotExportableError(problems)
        return FolderExport(filename=current.name + _FOLDER_EXTENSION, content=zip_folder(current.folder))

    def _limit_problems(self, folder: Folder) -> list[FolderProblem]:
        entries = (
            []
            if len(folder) <= self._limits.max_entries
            else [
                FolderProblem(
                    APP_FILE, f"the folder would have {len(folder)} files; the limit is {self._limits.max_entries}"
                )
            ]
        )
        size = sum(len(data) for data in folder.values())
        too_big = (
            []
            if size <= self._limits.max_bytes
            else [FolderProblem(APP_FILE, f"the folder would hold {size} bytes; the limit is {self._limits.max_bytes}")]
        )
        return [*entries, *too_big]

    def check_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderCheck:
        """Every problem saving ``folder`` over the draft would meet, and what it would change. Saves nothing.

        Changes compare the saved folder with the sent folder after packing and unpacking it, so values packing fills
        in are no change.
        """
        return self._kind.checked(context, app_id, folder).check

    def import_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderImport:
        """Check ``folder`` and, when it is savable and changes something, save it over the app's draft in place.

        Postconditions: nothing is written unless the check is savable and has changes. A save that fails, for
        example on a skill the import cannot read, leaves the draft as it was and adds a ``save_failed`` error. A
        step after the save that fails, such as archiving Agents the draft no longer uses, keeps ``saved`` true and
        adds a ``save_unfinished`` warning.
        When another save lands while this one runs, the sent folder is checked again over the new draft, up to
        ``_SAVE_ATTEMPTS`` times in all, and then DraftChangedError is raised. Raises what the kind raises for the
        app.
        """
        return self._import(context, app_id, folder, attempts=_SAVE_ATTEMPTS)

    def _import(self, context: RequestContext, app_id: str, folder: Folder, *, attempts: int) -> FolderImport:
        checked = self._kind.checked(context, app_id, folder)
        check = checked.check
        if checked.package is None or not check.savable or not check.changes:
            return FolderImport(check=check, saved=False)
        try:
            result = self._kind.save(context, app_id, checked.package, token=checked.token)
        except DraftChangedError:
            if attempts <= 1:
                raise
            return self._import(context, app_id, folder, attempts=attempts - 1)
        failed = [] if result.error is None else [FolderIssue(FolderIssueCode.SAVE_FAILED, result.error, None)]
        saved_check = replace(check, issues=[*check.issues, *failed, *result.warnings])
        return FolderImport(check=saved_check, saved=result.error is None)
