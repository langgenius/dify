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

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, Protocol

from machinery.context import RequestContext
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.editor_notices import EditorNotices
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
    folder_graph,
    folder_of_package,
    load_app_document,
    package_of_folder,
    path_problems,
    shown_folder,
    unconnected_agent_settings,
    unpacked_folder,
    with_hidden_agent_settings,
    with_kept_app_settings,
    zip_folder,
)
from services.app.package_folder_accounts import account_issues, with_account_lines, without_accounts_sent
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.app.package_folder_plugins import InstalledPlugins, plugin_report
from services.app.package_folder_rules import (
    KnowledgeBases,
    SavedSignIns,
    StepSignIns,
    kept_setting_issues,
    rule_issues,
    unconnected_issues,
    unreadable_parts,
)
from services.app_package_service import PackageValidation
from services.entities.app_entities import AppExportOptions
from services.errors.app import DraftChangedError
from services.workflow.draft_structure import draft_structure_issues
from services.workflow.dsl_import import DslNotCheckableError
from services.workflow.graph_check import GraphReport, IssueSeverity
from services.workflow.graph_completion import ToolDefaults, kept_settings

_FOLDER_EXTENSION = ".zip"
_PACKAGE_EXTENSION = ".ifpkg"
_EXPORT_OPTIONS = AppExportOptions(
    format="ifpkg", preserve_agent_bindings=True, bundle_workflow_tools=False, for_editing=True
)
# A save is bound to the draft its folder was completed from; another save landing in between makes it start again.
_SAVE_ATTEMPTS: Final = 3


class AppPackageExports(Protocol):
    def export_app_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport:
        """The package of an app in the caller's workspace; one made for editing has a ``kept_token``.

        Raises ConsoleAppNotFoundError for any other app and WorkflowNotFoundError when it has no draft.
        """
        ...


class AppPackageValidator(Protocol):
    def validate_package(self, package: bytes) -> PackageValidation:
        """Every check an import makes before writing; never raises for an invalid package."""
        ...


@dataclass(frozen=True)
class PackageSave:
    """What saving a package in place did. ``error`` is absent when it saved; ``warnings`` name what is left to do,
    such as connecting a new tool's account, or a step after the save that failed."""

    error: str | None
    warnings: tuple[FolderIssue, ...]


class AppPackageSaves(Protocol):
    def save_app_package(self, context: RequestContext, app_id: str, package: bytes, *, kept_token: str) -> PackageSave:
        """Save the app's own edited package over its draft in place, keeping what the package does not show.

        ``kept_token`` came with the export the package was made from. Raises DraftChangedError when the draft is no
        longer that one, ConsoleAppNotFoundError for an app outside the caller's workspace and NoPermissionError when
        the caller may not overwrite it.
        """
        ...


class GraphCheck(Protocol):
    def inspect(self, context: RequestContext, yaml_content: str, app_id: str | None) -> GraphReport:
        """Every graph issue in an App DSL, checked against the app's mode; raises DslNotCheckableError."""
        ...


class StepToolDefaults(Protocol):
    @property
    def unavailable(self) -> Collection[str]:
        """The provider types asked about so far whose tools could not be listed."""
        ...

    def of(self, data: Mapping[str, Any]) -> ToolDefaults:
        """The defaults of the tool a step calls; none for a tool that is not here or could not be listed."""
        ...


class StepTools(Protocol):
    def defaults(self, context: RequestContext) -> StepToolDefaults: ...


def _tool_defaults_unknown(provider_type: str) -> FolderIssue:
    return FolderIssue(
        code=FolderIssueCode.TOOL_DEFAULTS_UNKNOWN,
        message=f"Dify could not list the installed tools of type {provider_type!r}, so inputs left out of their steps "
        "did not get the tool's defaults. Check again later, or write every input that describe.tool lists.",
        path=APP_FILE,
    )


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
class _CurrentApp:
    """The app's package as it is saved now; ``token`` names the draft it was read from."""

    package: bytes
    filename: str
    token: str


@dataclass(frozen=True)
class _Checked:
    """A check of a sent folder with what saving it needs: its package, absent when it does not pack."""

    check: FolderCheck
    packed: PackedFolder | None
    token: str


class AppPackageFolderService:
    def __init__(
        self,
        *,
        packages: AppPackageExports,
        validator: AppPackageValidator,
        saves: AppPackageSaves,
        graph: GraphCheck,
        tools: StepTools,
        sign_ins: StepSignIns,
        knowledge_bases: KnowledgeBases,
        plugins: InstalledPlugins,
        open_editors: EditorNotices,
        limits: FolderLimits,
    ) -> None:
        self._packages = packages
        self._validator = validator
        self._saves = saves
        self._graph = graph
        self._tools = tools
        self._sign_ins = sign_ins
        self._knowledge_bases = knowledge_bases
        self._plugins = plugins
        self._open_editors = open_editors
        self._limits = limits

    def _current_app(self, context: RequestContext, app_id: str) -> _CurrentApp:
        with self._packages.export_app_package(context, app_id, _EXPORT_OPTIONS) as package:
            assert package.kept_token is not None
            return _CurrentApp(package.archive.read(), package.filename, package.kept_token)

    def export_folder(self, context: RequestContext, app_id: str) -> FolderExport:
        """The app's draft as a zipped folder that check accepts back unchanged.

        Raises FolderNotExportableError when the folder would break the folder upload's path rules or limits,
        and what ``AppPackageExports`` raises for the app itself.
        """
        current = self._current_app(context, app_id)
        accounts = self._sign_ins.saved(context, app_id).accounts
        folder = with_account_lines(folder_of_package(current.package), accounts)
        problems = [*path_problems(folder), *self._limit_problems(folder)]
        if problems:
            raise FolderNotExportableError(problems)
        return FolderExport(
            filename=current.filename.removesuffix(_PACKAGE_EXTENSION) + _FOLDER_EXTENSION, content=zip_folder(folder)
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
        return self._checked(context, app_id, folder).check

    def import_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderImport:
        """Check ``folder`` and, when it is savable and changes something, save it over the app's draft in place.

        Postconditions: nothing is written unless the check is savable and has changes. A save that fails, for
        example on a skill the import cannot read, leaves the draft as it was and adds a ``save_failed`` error. A
        step after the save that fails, such as archiving Agents the draft no longer uses, keeps ``saved`` true and
        adds a ``save_unfinished`` warning.
        When another save lands while this one runs, the sent folder is checked again over the new draft, up to
        ``_SAVE_ATTEMPTS`` times in all, and then DraftChangedError is raised. Raises what ``AppPackageExports`` and
        ``AppPackageSaves`` raise for the app.
        """
        return self._import(context, app_id, folder, attempts=_SAVE_ATTEMPTS)

    def _import(self, context: RequestContext, app_id: str, folder: Folder, *, attempts: int) -> FolderImport:
        checked = self._checked(context, app_id, folder)
        check = checked.check
        if checked.packed is None or not check.savable or not check.changes:
            return FolderImport(check=check, saved=False)
        try:
            result = self._saves.save_app_package(context, app_id, checked.packed.package, kept_token=checked.token)
        except DraftChangedError:
            if attempts <= 1:
                raise
            return self._import(context, app_id, folder, attempts=attempts - 1)
        if result.error is None:
            self._open_editors.draft_imported(app_id)
        failed = [] if result.error is None else [FolderIssue(FolderIssueCode.SAVE_FAILED, result.error, None)]
        saved_check = replace(check, issues=[*check.issues, *failed, *result.warnings])
        return FolderImport(check=saved_check, saved=result.error is None)

    def _checked(self, context: RequestContext, app_id: str, folder: Folder) -> _Checked:
        saved = self._current_app(context, app_id)
        try:
            sent_app = load_app_document(folder)
        except FolderRefusedError as error:
            refused = FolderCheck(changes=[], issues=[FolderIssue.of_problem(problem) for problem in error.problems])
            return _Checked(refused, None, saved.token)
        saved_folder = unpacked_folder(saved.package, like=sent_app)
        current = shown_folder(saved_folder)
        sign_ins = self._sign_ins.saved(context, app_id)
        folder, named_accounts = without_accounts_sent(with_kept_app_settings(folder, current), current)
        issues = [
            *(FolderIssue.of_problem(problem) for problem in edit_problems(current, folder)),
            *account_issues(named_accounts, sign_ins.accounts),
        ]
        sent_graph, shown_graph = folder_graph(folder), folder_graph(current)
        unreadable = unreadable_parts(sent_graph)
        if not unreadable:
            folder = with_hidden_agent_settings(folder, saved_folder)
            issues.extend(unconnected_issues(unconnected_agent_settings(folder, saved_folder)))
            tools = self._tools.defaults(context)
            folder = complete_folder(folder, current, tool_defaults=tools.of, saved_keys=sign_ins.typed_keys)
            issues.extend(_tool_defaults_unknown(provider_type) for provider_type in sorted(tools.unavailable))
            issues.extend(
                kept_setting_issues(kept_settings(sent_graph, completed=folder_graph(folder), shown=shown_graph))
            )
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
        missing_plugins: tuple[str, ...] = ()
        if packed is not None and not unreadable:
            report = plugin_report(context, load_app_document(folder), self._plugins)
            issues.extend(report.issues)
            missing_plugins = report.missing
        issues.extend(
            [FolderIssue.of_graph(issue) for issue in unreadable]
            or self._graph_issues(context, app_id, sent=folder, current=current, sign_ins=sign_ins)
        )
        check = FolderCheck(folder_changes(current, compared), issues, missing_plugins)
        return _Checked(check, packed, saved.token)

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

    def _graph_issues(
        self, context: RequestContext, app_id: str, *, sent: Folder, current: Folder, sign_ins: SavedSignIns
    ) -> list[FolderIssue]:
        """What the graph check, the draft's own rules and the folder rules find in a readable, completed graph."""
        try:
            report = self._graph.inspect(context, sent[APP_FILE].decode("utf-8"), app_id)
        except (DslNotCheckableError, UnicodeDecodeError) as error:
            return [FolderIssue(FolderIssueCode.APP_UNREADABLE, str(error), APP_FILE)]
        rules = (
            []
            if report.view is None
            else rule_issues(
                context,
                graph=report.view,
                shown=folder_graph(current),
                sign_ins=sign_ins,
                knowledge_bases=self._knowledge_bases,
            )
        )
        return [
            *(FolderIssue.of_graph(issue) for issue in report.issues),
            *(FolderIssue.of_draft(issue) for issue in draft_structure_issues(folder_graph(sent))),
            *rules,
        ]
