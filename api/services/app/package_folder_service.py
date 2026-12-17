"""Edit a workflow or chatflow as a folder: export the folder, and check an edited one before saving it.

Export gives the app's draft as the folder of its package (``package_folder``), so an agent edits files instead
of calling one operation per change. Check turns an edited folder back into a package and reports, without
saving anything, every problem the package, its skills and its graph have, and what saving would change.
Roster Agent steps stay links, and a workflow called as a tool stays a reference: neither is edited here.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import BinaryIO, Protocol

from machinery.context import RequestContext
from services.agent.errors import InvalidRosterAgentPackageError, RosterAgentPackageTooLargeError
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.package_folder import (
    APP_FILE,
    Folder,
    FolderChange,
    FolderRefusedError,
    PackedFolder,
    folder_changes,
    folder_of_package,
    load_app_document,
    package_of_folder,
    zip_folder,
)
from services.app_package_service import PreparedAppPackage
from services.entities.app_entities import AppExportOptions
from services.workflow.dsl_import import DslNotCheckableError
from services.workflow.graph_check import GraphIssue, IssueCode, IssueSeverity

_FOLDER_EXTENSION = ".zip"
_PACKAGE_EXTENSION = ".ifpkg"
_EXPORT_OPTIONS = AppExportOptions(format="ifpkg", preserve_agent_bindings=True, bundle_workflow_tools=False)


class AppPackageExports(Protocol):
    def export_app_package(
        self, context: RequestContext, app_id: str, options: AppExportOptions
    ) -> RosterAgentPackageExport:
        """The package of an app in the caller's workspace; raises ConsoleAppNotFoundError for any other app."""
        ...


class AppPackageReader(Protocol):
    def read_package(self, source: BinaryIO, *, accept_roster_references: bool = False) -> PreparedAppPackage | None:
        """Validate a package; raises InvalidRosterAgentPackageError or RosterAgentPackageTooLargeError."""
        ...


class GraphCheck(Protocol):
    def check(self, context: RequestContext, yaml_content: str, app_id: str | None) -> list[GraphIssue]:
        """Every graph issue in an App DSL, checked against the app's mode; raises DslNotCheckableError."""
        ...


class FolderIssueCode(StrEnum):
    FOLDER_INVALID = "folder_invalid"
    PACKAGE_INVALID = "package_invalid"
    SKILL_INVALID = "skill_invalid"
    APP_UNREADABLE = "app_unreadable"

    @property
    def severity(self) -> IssueSeverity:
        return IssueSeverity.ERROR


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

    @classmethod
    def of_graph(cls, issue: GraphIssue) -> FolderIssue:
        return cls(code=issue.code, message=issue.message, path=APP_FILE, node_id=issue.node_id, loc=issue.loc)


@dataclass(frozen=True)
class FolderCheck:
    """``changes`` is empty when saving would change nothing, or when ``app.yaml`` could not be read."""

    changes: list[FolderChange]
    issues: list[FolderIssue]

    @property
    def valid(self) -> bool:
        return not any(issue.severity is IssueSeverity.ERROR for issue in self.issues)


@dataclass(frozen=True)
class FolderExport:
    filename: str
    content: bytes


def _refused(error: FolderRefusedError) -> list[FolderIssue]:
    return [FolderIssue(FolderIssueCode.FOLDER_INVALID, problem.message, problem.path) for problem in error.problems]


class AppPackageFolderService:
    def __init__(self, *, packages: AppPackageExports, reader: AppPackageReader, graph: GraphCheck) -> None:
        self._packages = packages
        self._reader = reader
        self._graph = graph

    def _current_package(self, context: RequestContext, app_id: str) -> RosterAgentPackageExport:
        return self._packages.export_app_package(context, app_id, _EXPORT_OPTIONS)

    def export_folder(self, context: RequestContext, app_id: str) -> FolderExport:
        """The app's draft as a zipped folder.

        Raises ConsoleAppNotFoundError, InvalidRosterAgentPackageError or RosterAgentPackageTooLargeError.
        """
        with self._current_package(context, app_id) as package:
            folder = folder_of_package(package.archive.read())
            filename = package.filename.removesuffix(_PACKAGE_EXTENSION) + _FOLDER_EXTENSION
        return FolderExport(filename=filename, content=zip_folder(folder))

    def check_folder(self, context: RequestContext, app_id: str, folder: Folder) -> FolderCheck:
        """Every problem saving ``folder`` over the app's draft would meet, and what it would change.

        Saves nothing. Raises what ``export_folder`` raises for the app itself.
        """
        with self._current_package(context, app_id) as package:
            current = package.archive.read()
        try:
            sent_app = load_app_document(folder)
        except FolderRefusedError as error:
            return FolderCheck(changes=[], issues=_refused(error))
        try:
            issues = self._package_issues(package_of_folder(folder))
        except FolderRefusedError as error:
            issues = _refused(error)
        issues.extend(self._graph_issues(context, app_id, folder[APP_FILE]))
        return FolderCheck(changes=folder_changes(folder_of_package(current, like=sent_app), folder), issues=issues)

    def _package_issues(self, packed: PackedFolder) -> list[FolderIssue]:
        try:
            prepared = self._reader.read_package(io.BytesIO(packed.package), accept_roster_references=True)
        except (InvalidRosterAgentPackageError, RosterAgentPackageTooLargeError) as error:
            return [FolderIssue(FolderIssueCode.PACKAGE_INVALID, str(error.description), None)]
        if prepared is None:
            return [FolderIssue(FolderIssueCode.PACKAGE_INVALID, "The folder is not an App folder", None)]
        with prepared:
            return [
                FolderIssue(FolderIssueCode.SKILL_INVALID, f"The skill is invalid: {reason}", packed.sources[resource])
                for resource, reason in prepared.invalid_skills.items()
            ]

    def _graph_issues(self, context: RequestContext, app_id: str, app_yaml: bytes) -> Sequence[FolderIssue]:
        try:
            issues = self._graph.check(context, app_yaml.decode("utf-8"), app_id)
        except (DslNotCheckableError, UnicodeDecodeError) as error:
            return [FolderIssue(FolderIssueCode.APP_UNREADABLE, str(error), APP_FILE)]
        return [FolderIssue.of_graph(issue) for issue in issues]
