"""Edit a workflow or chatflow as a folder: export the folder, check an edited one, and save it.

Export gives the app's draft as the folder of its package (``package_folder``), so an agent edits files instead
of calling one operation per change. Check turns an edited folder back into a package and reports, without
saving anything, every problem the package, its skills and its graph have, and what saving would change. Both
fill in what Dify manages first, so a folder need not carry it and nothing has to be read back after a save.
Import runs the same check and saves a valid folder over the draft in place, keeping accounts, secrets,
schedules and each Agent's history. Roster Agent steps stay links, shared skills stay read only, and a workflow
called as a tool stays a reference.

Invariants:
- Check reports ``valid`` only when the folder packs into a package that keeps all of its files, passes every
  check an import makes before writing, and changes nothing the folder may not change.
- Import saves only a folder check reports valid and changed. The last save wins: there is no merge with edits
  made since the folder was exported.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, Protocol

from machinery.context import RequestContext
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.package_folder import (
    APP_FILE,
    Folder,
    FolderChange,
    FolderProblem,
    FolderRefusedError,
    PackedFolder,
    complete_folder,
    edit_problems,
    folder_changes,
    folder_of_package,
    load_app_document,
    package_of_folder,
    path_problems,
    zip_folder,
)
from services.app_package_service import PackageValidation
from services.entities.app_entities import AppExportOptions
from services.errors.app import DraftChangedError
from services.workflow.dsl_import import DslNotCheckableError
from services.workflow.graph_check import GraphIssue, IssueCode, IssueSeverity

_FOLDER_EXTENSION = ".zip"
_PACKAGE_EXTENSION = ".ifpkg"
_EXPORT_OPTIONS = AppExportOptions(
    format="ifpkg", preserve_agent_bindings=True, bundle_workflow_tools=False, keep_schedules=True
)
# A save reads the values it keeps before its transaction; another save landing in between makes it read again.
_SAVE_ATTEMPTS: Final = 3


class AppPackageExports(Protocol):
    def export_app_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport:
        """The package of an app in the caller's workspace.

        Raises ConsoleAppNotFoundError for any other app and WorkflowNotFoundError when it has no draft.
        """
        ...


class AppPackageValidator(Protocol):
    def validate_package(self, package: bytes) -> PackageValidation:
        """Every check an import makes before writing; never raises for an invalid package."""
        ...


class FolderIssueCode(StrEnum):
    # Annotation-only names are not members; they declare what `__new__` attaches.
    severity: IssueSeverity

    FOLDER_INVALID = ("folder_invalid", IssueSeverity.ERROR)
    PACKAGE_INVALID = ("package_invalid", IssueSeverity.ERROR)
    SKILL_INVALID = ("skill_invalid", IssueSeverity.ERROR)
    APP_UNREADABLE = ("app_unreadable", IssueSeverity.ERROR)
    SAVE_FAILED = ("save_failed", IssueSeverity.ERROR)
    NEEDS_CONNECTING = ("needs_connecting", IssueSeverity.WARNING)
    OLDER_VERSION = ("older_version", IssueSeverity.WARNING)
    SAVE_UNFINISHED = ("save_unfinished", IssueSeverity.WARNING)

    def __new__(cls, value: str, severity: IssueSeverity) -> FolderIssueCode:
        member = str.__new__(cls, value)
        member._value_ = value
        member.severity = severity
        return member


# The console saves a draft with any other graph problem and refuses it at publish.
_GRAPH_CODES_STOPPING_A_SAVE: Final = frozenset({IssueCode.GRAPH_INVALID, IssueCode.MODE_INCOMPATIBLE})


@dataclass(frozen=True)
class FolderIssue:
    """One problem with an edited folder. ``path`` is the folder file it is about, absent for the whole package."""

    code: FolderIssueCode | IssueCode
    message: str
    path: str | None
    node_id: str | None = None
    loc: tuple[str | int, ...] = field(default_factory=tuple)

    @property
    def severity(self) -> IssueSeverity:
        return self.code.severity

    @property
    def stops_save(self) -> bool:
        if isinstance(self.code, IssueCode):
            return self.code in _GRAPH_CODES_STOPPING_A_SAVE
        return self.severity is IssueSeverity.ERROR

    @classmethod
    def of_graph(cls, issue: GraphIssue) -> FolderIssue:
        return cls(code=issue.code, message=issue.message, path=APP_FILE, node_id=issue.node_id, loc=issue.loc)

    @classmethod
    def of_problem(cls, problem: FolderProblem) -> FolderIssue:
        return cls(code=FolderIssueCode.FOLDER_INVALID, message=problem.message, path=problem.path)


@dataclass(frozen=True)
class PackageSave:
    """What saving a package in place did. ``error`` is absent when it saved; ``warnings`` name what is left to do,
    such as connecting a new tool's account, or a step after the save that failed."""

    error: str | None
    warnings: tuple[FolderIssue, ...]


class AppPackageSaves(Protocol):
    def save_app_package(self, context: RequestContext, app_id: str, package: bytes) -> PackageSave:
        """Save the app's own edited package over its draft in place, keeping what the package does not show.

        Raises DraftChangedError when a value the save keeps changed while it ran, ConsoleAppNotFoundError for an
        app outside the caller's workspace and NoPermissionError when the caller may not overwrite it.
        """
        ...


class GraphCheck(Protocol):
    def check(self, context: RequestContext, yaml_content: str, app_id: str | None) -> list[GraphIssue]:
        """Every graph issue in an App DSL, checked against the app's mode; raises DslNotCheckableError."""
        ...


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


class AppPackageFolderService:
    def __init__(
        self,
        *,
        packages: AppPackageExports,
        validator: AppPackageValidator,
        saves: AppPackageSaves,
        graph: GraphCheck,
        limits: FolderLimits,
    ) -> None:
        self._packages = packages
        self._validator = validator
        self._saves = saves
        self._graph = graph
        self._limits = limits

    def _current_package(self, context: RequestContext, app_id: str) -> tuple[bytes, str]:
        with self._packages.export_app_package(context, app_id, _EXPORT_OPTIONS) as package:
            return package.archive.read(), package.filename

    def export_folder(self, context: RequestContext, app_id: str) -> FolderExport:
        """The app's draft as a zipped folder that check accepts back unchanged.

        Raises FolderNotExportableError when the folder would break the folder upload's path rules or limits,
        and what ``AppPackageExports`` raises for the app itself.
        """
        package, filename = self._current_package(context, app_id)
        folder = folder_of_package(package)
        problems = [*path_problems(folder), *self._limit_problems(folder)]
        if problems:
            raise FolderNotExportableError(problems)
        return FolderExport(
            filename=filename.removesuffix(_PACKAGE_EXTENSION) + _FOLDER_EXTENSION, content=zip_folder(folder)
        )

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
        """Every problem saving ``folder`` over the app's draft would meet, and what it would change.

        Saves nothing. Changes compare the app's folder with the sent folder after packing and unpacking it,
        so values packing fills in are no change. Raises what ``AppPackageExports`` raises for the app.
        """
        check, _ = self._checked(context, app_id, folder)
        return check

    def import_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderImport:
        """Check ``folder`` and, when it is savable and changes something, save it over the app's draft in place.

        Postconditions: nothing is written unless the check is savable and has changes. A save that fails, for
        example on a skill the import cannot read, leaves the draft as it was and adds a ``save_failed`` error. A
        step after the save that fails, such as archiving Agents the draft no longer uses, keeps ``saved`` true and
        adds a ``save_unfinished`` warning.
        When another save lands while this one runs, it is tried again up to ``_SAVE_ATTEMPTS`` times and then
        raises DraftChangedError. Raises what ``AppPackageExports`` and ``AppPackageSaves`` raise for the app.
        """
        check, packed = self._checked(context, app_id, folder)
        if packed is None or not check.savable or not check.changes:
            return FolderImport(check=check, saved=False)
        result = self._save(context, app_id, packed.package, attempts=_SAVE_ATTEMPTS)
        failed = [] if result.error is None else [FolderIssue(FolderIssueCode.SAVE_FAILED, result.error, None)]
        saved_check = FolderCheck(changes=check.changes, issues=[*check.issues, *failed, *result.warnings])
        return FolderImport(check=saved_check, saved=result.error is None)

    def _save(self, context: RequestContext, app_id: str, package: bytes, *, attempts: int) -> PackageSave:
        try:
            return self._saves.save_app_package(context, app_id, package)
        except DraftChangedError:
            if attempts <= 1:
                raise
            return self._save(context, app_id, package, attempts=attempts - 1)

    def _checked(self, context: RequestContext, app_id: str, folder: Folder) -> tuple[FolderCheck, PackedFolder | None]:
        """The check of ``folder``, and its package when the folder packs; None when it does not."""
        current_package, _ = self._current_package(context, app_id)
        try:
            sent_app = load_app_document(folder)
        except FolderRefusedError as error:
            return FolderCheck(changes=[], issues=[FolderIssue.of_problem(problem) for problem in error.problems]), None
        current = folder_of_package(current_package, like=sent_app)
        issues = [FolderIssue.of_problem(problem) for problem in edit_problems(current, folder)]
        folder = complete_folder(folder, current)
        packed: PackedFolder | None
        try:
            packed = package_of_folder(folder)
        except FolderRefusedError as error:
            issues.extend(FolderIssue.of_problem(problem) for problem in error.problems)
            packed = None
            compared = folder
        else:
            issues.extend(self._package_issues(packed))
            compared = folder_of_package(packed.package, like=sent_app)
        issues.extend(self._graph_issues(context, app_id, folder[APP_FILE]))
        return FolderCheck(changes=folder_changes(current, compared), issues=issues), packed

    def _package_issues(self, packed: PackedFolder) -> list[FolderIssue]:
        validation = self._validator.validate_package(packed.package)
        whole = (
            [] if validation.error is None else [FolderIssue(FolderIssueCode.PACKAGE_INVALID, validation.error, None)]
        )
        return [
            *whole,
            *(
                FolderIssue(FolderIssueCode.SKILL_INVALID, f"The skill is invalid: {reason}", packed.sources[resource])
                for resource, reason in validation.invalid_skills.items()
            ),
        ]

    def _graph_issues(self, context: RequestContext, app_id: str, app_yaml: bytes) -> list[FolderIssue]:
        try:
            issues = self._graph.check(context, app_yaml.decode("utf-8"), app_id)
        except (DslNotCheckableError, UnicodeDecodeError) as error:
            return [FolderIssue(FolderIssueCode.APP_UNREADABLE, str(error), APP_FILE)]
        return [FolderIssue.of_graph(issue) for issue in issues]
