"""The problems a check of an edited app folder reports, and which of them stop a save.

An unfinished app is saved with its problems, as the canvas saves an unfinished draft. Only a folder that cannot be
read, or a graph the console refuses to save, stops a save; publishing stays strict.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from constants.dsl_version import CURRENT_APP_DSL_VERSION
from domain.app_folder.document import APP_FILE, AppFolder, FolderProblem
from domain.app_folder.edit_rules import edit_problems
from services.agent.editing_view import refused_settings
from services.dsl_version import check_version_compatibility
from services.entities.dsl_entities import (
    DRAFT_FOLLOW_UP_FAILED,
    OLDER_DSL_VERSION_WARNING_CODE,
    DslImportWarning,
)
from services.entities.dsl_import_status import ImportStatus
from services.workflow.draft_structure import DraftStructureIssue
from services.workflow.graph_check import GraphIssue, IssueCode, IssueSeverity
from services.workflow_variable_reference_validator import VariableReferenceIssue


class FolderIssueCode(StrEnum):
    # Annotation-only names are not members; they declare what `__new__` attaches.
    severity: IssueSeverity
    stops_save: bool

    FOLDER_INVALID = ("folder_invalid", IssueSeverity.ERROR, True)
    PACKAGE_INVALID = ("package_invalid", IssueSeverity.ERROR, True)
    SKILL_INVALID = ("skill_invalid", IssueSeverity.ERROR, True)
    APP_UNREADABLE = ("app_unreadable", IssueSeverity.ERROR, True)
    DRAFT_REFUSED = ("draft_refused", IssueSeverity.ERROR, True)
    SAVE_FAILED = ("save_failed", IssueSeverity.ERROR, True)
    OUTPUT_MISSING = ("output_missing", IssueSeverity.ERROR, False)
    KNOWLEDGE_BASE_UNUSABLE = ("knowledge_base_unusable", IssueSeverity.ERROR, False)
    AGENT_UNUSABLE = ("agent_unusable", IssueSeverity.ERROR, True)
    AGENT_NOT_CHOSEN = ("agent_not_chosen", IssueSeverity.ERROR, False)
    OUTPUT_UNKNOWN = ("output_unknown", IssueSeverity.WARNING, False)
    KEY_MISSING = ("key_missing", IssueSeverity.ERROR, False)
    SECRET_VISIBLE = ("secret_visible", IssueSeverity.WARNING, False)
    OUTPUT_SKIPPABLE = ("output_skippable", IssueSeverity.WARNING, False)
    STEP_UNREACHABLE = ("step_unreachable", IssueSeverity.WARNING, False)
    PLUGIN_MISSING = ("plugin_missing", IssueSeverity.ERROR, False)
    PLUGINS_UNKNOWN = ("plugins_unknown", IssueSeverity.WARNING, False)
    ACCOUNT_IGNORED = ("account_ignored", IssueSeverity.WARNING, False)
    ACCOUNT_LOST = ("account_lost", IssueSeverity.WARNING, False)
    KNOWLEDGE_REFUSED = ("knowledge_refused", IssueSeverity.ERROR, True)
    NAME_TAKEN = ("name_taken", IssueSeverity.ERROR, True)
    NOT_PUBLISHABLE = ("not_publishable", IssueSeverity.ERROR, False)
    MENTION_MISSING = ("mention_missing", IssueSeverity.WARNING, False)
    CHANGES_AT_ONCE = ("changes_at_once", IssueSeverity.WARNING, False)
    BUILD_COPY = ("build_copy", IssueSeverity.WARNING, False)
    NEEDS_CONNECTING = ("needs_connecting", IssueSeverity.WARNING, False)
    TOOL_DEFAULTS_UNKNOWN = ("tool_defaults_unknown", IssueSeverity.WARNING, False)
    OLDER_VERSION = ("older_version", IssueSeverity.WARNING, False)
    SAVE_UNFINISHED = ("save_unfinished", IssueSeverity.WARNING, False)

    def __new__(cls, value: str, severity: IssueSeverity, stops_save: bool) -> FolderIssueCode:
        member = str.__new__(cls, value)
        member._value_ = value
        member.severity = severity
        member.stops_save = stops_save
        return member


# The console saves a draft with any other graph problem and refuses it at publish.
_GRAPH_CODES_STOPPING_A_SAVE: Final = frozenset({IssueCode.GRAPH_INVALID, IssueCode.MODE_INCOMPATIBLE})

_REFUSED_VERSIONS: Final = frozenset({ImportStatus.FAILED, ImportStatus.PENDING})

# Every other import warning names something of the app a person must connect.
_CODE_OF_WARNING: Final = {
    DRAFT_FOLLOW_UP_FAILED: FolderIssueCode.SAVE_UNFINISHED,
    OLDER_DSL_VERSION_WARNING_CODE: FolderIssueCode.OLDER_VERSION,
}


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
        return self.code.stops_save

    @classmethod
    def of_step(cls, code: FolderIssueCode, message: str, node_id: str, *loc: str | int) -> FolderIssue:
        """A problem of one step, at ``loc`` inside its settings."""
        return cls(code, message, APP_FILE, node_id, ("nodes", node_id, "data", *loc))

    @classmethod
    def of_graph(cls, issue: GraphIssue) -> FolderIssue:
        return cls(code=issue.code, message=issue.message, path=APP_FILE, node_id=issue.node_id, loc=issue.loc)

    @classmethod
    def of_reference(cls, issue: VariableReferenceIssue) -> FolderIssue:
        message = (
            f"It reads step {issue.referenced_node_title!r}, which another branch can skip. The value is then empty: "
            "handle that, or join the branches with a variable-aggregator step"
        )
        return cls.of_step(FolderIssueCode.OUTPUT_SKIPPABLE, message, issue.node_id)

    @classmethod
    def of_draft(cls, issue: DraftStructureIssue) -> FolderIssue:
        loc = () if issue.node_id is None else ("nodes", issue.node_id, "data", *issue.path)
        return cls(FolderIssueCode.DRAFT_REFUSED, issue.message, APP_FILE, issue.node_id, loc)

    @classmethod
    def of_warning(cls, warning: DslImportWarning) -> FolderIssue:
        """What a save warns about, in ``app.yaml``, or in no file for a step after the save that failed."""
        code = _CODE_OF_WARNING.get(warning.code, FolderIssueCode.NEEDS_CONNECTING)
        return cls(code, warning.message, None if code is FolderIssueCode.SAVE_UNFINISHED else APP_FILE)

    @classmethod
    def of_problem(cls, problem: FolderProblem) -> FolderIssue:
        return cls(code=FolderIssueCode.FOLDER_INVALID, message=problem.message, path=problem.path)


def package_issues(
    error: str | None, invalid_skills: Mapping[str, str], sources: Mapping[str, str]
) -> list[FolderIssue]:
    """What an import refuses about a packed folder. ``sources`` names the folder path of each packed skill."""
    whole = [] if error is None else [FolderIssue(FolderIssueCode.PACKAGE_INVALID, error, None)]
    skills = [
        FolderIssue(FolderIssueCode.SKILL_INVALID, f"The skill is invalid: {reason}", sources[resource])
        for resource, reason in invalid_skills.items()
    ]
    return [*whole, *skills]


def problem_issues(problems: Iterable[FolderProblem]) -> list[FolderIssue]:
    return [FolderIssue.of_problem(problem) for problem in problems]


def edit_issues(current: AppFolder, sent: AppFolder) -> list[FolderIssue]:
    """What ``sent`` changes that a folder may not change; ``current`` is the app's folder with the same Agent names."""
    return problem_issues(
        edit_problems(current, sent, accepts_version=_accepts_version, hidden_settings=refused_settings)
    )


def _accepts_version(version: str) -> bool:
    """Whether an app of this DSL version is saved without asking."""
    return check_version_compatibility(version, CURRENT_APP_DSL_VERSION) not in _REFUSED_VERSIONS
