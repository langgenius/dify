"""A workflow or chatflow as an editable folder: how one is read, checked and saved.

The draft is the folder of its package (``package_folder``), so an agent edits files instead of calling one operation
per change. A check turns an edited folder back into a package and reports every problem the package, its skills and
its graph have. It fills in what Dify manages first, so a folder need not carry it and nothing has to be read back
after a save. A save keeps accounts, secrets, schedules and each Agent's history. A step can use a standalone Agent,
shared skills stay read only, and a workflow called as a tool stays a reference.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol, override

from domain.app_folder.agents import unconnected_agent_settings
from domain.app_folder.comparison import folder_changes
from domain.app_folder.document import APP_FILE, AppFolder, JsonMapping
from domain.app_folder.edit import AppEdit
from domain.app_folder.steps import StepSchema, ToolDefaults
from domain.workflow.agent_job import with_settings_in_job
from machinery.context import RequestContext
from services.agent.editing_view import unconnected_settings
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.editor_notices import EditorNotices
from services.app.package_folder import (
    Folder,
    FolderRefusedError,
    dump_yaml,
    folder_files,
    folder_of_package,
    package_of_folder,
    read_folder,
    shown_folder,
    unpacked_folder,
    with_hidden_agent_settings,
)
from services.app.package_folder_accounts import account_issues, with_account_lines, without_accounts_sent
from services.app.package_folder_agents import UsableModels, agent_mention_issues, agent_model_issues
from services.app.package_folder_issues import FolderIssue, FolderIssueCode, edit_issues, package_issues, problem_issues
from services.app.package_folder_plugins import NO_PLUGINS, InstalledPlugins, plugin_report
from services.app.package_folder_references import FolderReferences
from services.app.package_folder_rules import (
    SavedSignIns,
    StepSignIns,
    kept_setting_issues,
    rule_issues,
    unconnected_issues,
    unreadable_parts,
)
from services.app.package_folder_service import CheckedFolder, CurrentFolder, FolderCheck, FolderKind, PackageSave
from services.app_package_service import PackageValidation
from services.entities.app_entities import AppExportOptions
from services.workflow.draft_structure import draft_structure_issues
from services.workflow.dsl_import import DslNotCheckableError
from services.workflow.graph_check import GraphReport

_PACKAGE_EXTENSION = ".ifpkg"
_EXPORT_OPTIONS = AppExportOptions(
    format="ifpkg", preserve_agent_bindings=True, bundle_workflow_tools=False, for_editing=True
)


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
class _Completed:
    """An edited app as the app stores it, but for what its Agents hide, and what completing it has to report."""

    folder: AppFolder
    issues: list[FolderIssue]


@dataclass(frozen=True)
class _Packed:
    """``folder`` is the edited app as its package gives it back, or as it was when it does not pack."""

    package: bytes | None
    folder: AppFolder
    issues: list[FolderIssue]


class WorkflowFolder(FolderKind):
    def __init__(
        self,
        *,
        packages: AppPackageExports,
        validator: AppPackageValidator,
        saves: AppPackageSaves,
        graph: GraphCheck,
        tools: StepTools,
        schema: StepSchema,
        sign_ins: StepSignIns,
        references: FolderReferences,
        plugins: InstalledPlugins,
        models: UsableModels,
        open_editors: EditorNotices,
    ) -> None:
        self._packages = packages
        self._validator = validator
        self._saves = saves
        self._graph = graph
        self._tools = tools
        self._schema = schema
        self._sign_ins = sign_ins
        self._references = references
        self._plugins = plugins
        self._models = models
        self._open_editors = open_editors

    def _saved(self, context: RequestContext, app_id: str) -> tuple[bytes, str, str]:
        """The app's package, its file name, and the token of the draft it was read from."""
        with self._packages.export_app_package(context, app_id, _EXPORT_OPTIONS) as package:
            assert package.kept_token is not None
            return package.archive.read(), package.filename, package.kept_token

    @override
    def current(self, context: RequestContext, app_id: str) -> CurrentFolder:
        package, filename, _token = self._saved(context, app_id)
        accounts = self._sign_ins.saved(context, app_id).accounts
        shown = self._references.shown(context, folder_of_package(package))
        return CurrentFolder(
            filename.removesuffix(_PACKAGE_EXTENSION), folder_files(with_account_lines(shown, accounts))
        )

    @override
    def checked(self, context: RequestContext, app_id: str, folder: Folder) -> CheckedFolder:
        saved_package, _name, saved_token = self._saved(context, app_id)
        try:
            sent = read_folder(folder)
        except FolderRefusedError as error:
            return CheckedFolder(FolderCheck(changes=[], issues=problem_issues(error.problems)), None, saved_token)
        saved = unpacked_folder(saved_package, like=sent)
        current = shown_folder(saved)
        shown = self._references.shown(context, current)
        sign_ins = self._sign_ins.saved(context, app_id)
        written, named_accounts = without_accounts_sent(sent.with_kept_settings(shown), current)
        edit = AppEdit(current=current, shown=shown, sent=written, typed_keys=sign_ins.typed_keys)
        accounts = account_issues(named_accounts, sign_ins.accounts)
        unreadable = unreadable_parts(written.graph)
        if unreadable:
            packed = self._packed(written, as_packed=written, like=sent)
            issues = [*edit_issues(current, written), *accounts, *packed.issues, *map(FolderIssue.of_graph, unreadable)]
            return CheckedFolder(FolderCheck(folder_changes(current, packed.folder), issues), None, saved_token)

        completed = self._completed(context, edit)
        whole = with_hidden_agent_settings(completed.folder, saved)
        sign_ins = replace(sign_ins, typed_keys=edit.keys_after(whole))
        as_packed = whole.with_step_data(self._with_whole_job)
        packed = self._packed(whole, as_packed=as_packed, like=sent)
        plugins = NO_PLUGINS if packed.package is None else plugin_report(context, whole.app, self._plugins)
        issues = [
            *edit_issues(current, completed.folder),
            *accounts,
            *unconnected_issues(unconnected_agent_settings(whole, saved, unconnected_settings)),
            *completed.issues,
            *packed.issues,
            *plugins.issues,
            *agent_model_issues(context, whole, self._models),
            *agent_mention_issues(whole),
            *self._graph_issues(context, app_id, sent=as_packed, current=current, sign_ins=sign_ins),
        ]
        check = FolderCheck(folder_changes(current, packed.folder), issues, plugins.missing)
        return CheckedFolder(check, packed.package, saved_token)

    def _completed(self, context: RequestContext, edit: AppEdit) -> _Completed:
        """Precondition: the graph of ``edit.sent`` is readable."""
        tools = self._tools.defaults(context)
        prepared = edit.prepare(self._schema)
        defaults = {step_id: tools.of(data) for step_id, data in prepared.tool_steps.items()}
        completed = edit.sent.with_graph(prepared.completed(defaults))
        stored, reference_issues = self._references.found(context, completed, saved=edit.current, shown=edit.shown)
        return _Completed(
            stored,
            [
                *map(_tool_defaults_unknown, sorted(tools.unavailable)),
                *kept_setting_issues(edit.kept_settings(completed, self._schema)),
                *reference_issues,
            ],
        )

    def _packed(self, edited: AppFolder, *, as_packed: AppFolder, like: AppFolder) -> _Packed:
        try:
            packed = package_of_folder(as_packed)
        except FolderRefusedError as error:
            return _Packed(None, shown_folder(edited), problem_issues(error.problems))
        validation = self._validator.validate_package(packed.package)
        issues = package_issues(validation.error, validation.invalid_skills, packed.sources)
        return _Packed(packed.package, folder_of_package(packed.package, like=like), issues)

    def _with_whole_job(self, _step_id: str, data: JsonMapping) -> JsonMapping:
        """The settings of a step as a package has them: a folder shows those of an Agent's job only once."""
        return with_settings_in_job(data, self._schema.outputs_read)

    def _graph_issues(
        self, context: RequestContext, app_id: str, *, sent: AppFolder, current: AppFolder, sign_ins: SavedSignIns
    ) -> list[FolderIssue]:
        """What the graph check, the draft's own rules and the folder rules find in a readable, completed graph."""
        try:
            report = self._graph.inspect(context, dump_yaml(sent.app).decode("utf-8"), app_id)
        except DslNotCheckableError as error:
            return [FolderIssue(FolderIssueCode.APP_UNREADABLE, str(error), APP_FILE)]
        rules = [] if report.view is None else rule_issues(graph=report.view, shown=current.graph, sign_ins=sign_ins)
        return [
            *(FolderIssue.of_graph(issue) for issue in report.issues),
            *(FolderIssue.of_draft(issue) for issue in draft_structure_issues(sent.graph)),
            *rules,
        ]

    @override
    def save(self, context: RequestContext, app_id: str, package: bytes, *, token: str) -> PackageSave:
        result = self._saves.save_app_package(context, app_id, package, kept_token=token)
        if result.error is None:
            self._open_editors.draft_imported(app_id)
        return result
