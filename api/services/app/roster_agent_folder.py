"""A standalone Agent as an editable folder: how one is read, checked and saved.

The flow, the folder rules and what a folder hides are the ones workflows have. An Agent has no graph, so a check asks
instead what publishing it would still refuse. Its name, icon and description belong to the Agent itself and not to
its draft, so saving them changes them at once, as in the console. Its shared skills stay read only.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final, Protocol, override

from domain.app_folder.agents import unconnected_agent_settings
from domain.app_folder.comparison import folder_changes
from domain.app_folder.document import APP_FILE, AppFolder
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNameConflictError
from services.agent.app_composer import DraftProblems
from services.agent.dsl_entities import AgentPackage
from services.agent.editing_view import unconnected_settings
from services.agent.errors import (
    InvalidComposerConfigError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageResourceUnavailableError,
)
from services.agent.package_soul import SavedAgent
from services.agent.package_store import AgentEditingFacts
from services.agent.roster_package_entities import RosterAgentPackageExport
from services.app.package_folder import (
    ICONS_DIR,
    Folder,
    FolderRefusedError,
    folder_files,
    folder_of_package,
    package_of_folder,
    read_folder,
    shown_folder,
    unpacked_folder,
    with_hidden_agent_settings,
)
from services.app.package_folder_agents import UsableModels, agent_model_issues
from services.app.package_folder_issues import FolderIssue, FolderIssueCode, edit_issues, package_issues, problem_issues
from services.app.package_folder_plugins import InstalledPlugins, plugin_report
from services.app.package_folder_rules import unconnected_issues
from services.app.package_folder_service import CheckedFolder, CurrentFolder, FolderCheck, FolderKind, PackageSave
from services.app_package_service import AgentPackageValidation
from services.entities.dsl_entities import DslImportWarning

_PACKAGE_EXTENSION = ".ifpkg"
_REFUSALS: Final = (
    InvalidComposerConfigError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageResourceUnavailableError,
)
_IDENTITY_SETTINGS: Final = ("name", "description", "icon_type", "icon", "icon_background")


class AgentDraftExports(Protocol):
    def export_for_editing(self, *, tenant_id: str, app_id: str) -> RosterAgentPackageExport:
        """The draft of the standalone Agent behind an App, with its ``saved`` state. Raises AgentNotFoundError."""
        ...


class AgentEditingFactsReader(Protocol):
    def read_editing_facts(self, *, tenant_id: str, app_id: str, name: str) -> AgentEditingFacts:
        """Whether another Agent has ``name`` and whether a Build copy of this one exists."""
        ...


class AgentPackageValidator(Protocol):
    def validate_agent_package(self, package: bytes) -> AgentPackageValidation:
        """Every check an import makes before writing; never raises for an invalid package."""
        ...


class AgentDraftChecks(Protocol):
    def draft_problems(
        self, context: RequestContext, agent: AgentPackage, *, shared_skills: Collection[str]
    ) -> DraftProblems:
        """What a draft that is safe to save still lacks; writes nothing."""
        ...

    def authorize_knowledge(self, context: RequestContext, agent: AgentPackage) -> None:
        """Raise InvalidComposerConfigError unless the caller may use every knowledge space the Agent asks for."""
        ...

    def require_app_access(self, context: RequestContext, agent: AgentPackage) -> None:
        """Raise InvalidComposerConfigError when a tool setting names an App outside the workspace."""
        ...


class AgentDraftSaves(Protocol):
    def save(
        self, *, tenant_id: str, app_id: str, account_id: str, package: bytes, kept_token: str
    ) -> list[DslImportWarning]:
        """Save the Agent's own edited package over its draft, name, icon and description, keeping what it hides.

        Raises DraftChangedError when ``kept_token`` no longer names what is saved, AgentNotFoundError, and one of
        ``_REFUSALS`` for what it does not save.
        """
        ...


class RosterAgentFolder(FolderKind):
    def __init__(
        self,
        *,
        exports: AgentDraftExports,
        facts: AgentEditingFactsReader,
        validator: AgentPackageValidator,
        checks: AgentDraftChecks,
        saves: AgentDraftSaves,
        plugins: InstalledPlugins,
        models: UsableModels,
    ) -> None:
        self._exports = exports
        self._facts = facts
        self._validator = validator
        self._checks = checks
        self._saves = saves
        self._plugins = plugins
        self._models = models

    def _saved(self, context: RequestContext, app_id: str) -> tuple[bytes, str, SavedAgent]:
        """The Agent's package, its file name, and the state it was read from."""
        with self._exports.export_for_editing(tenant_id=context.active_workspace_id, app_id=app_id) as package:
            assert package.saved is not None
            return package.archive.read(), package.filename, package.saved

    @override
    def current(self, context: RequestContext, app_id: str) -> CurrentFolder:
        package, filename, _state = self._saved(context, app_id)
        return CurrentFolder(filename.removesuffix(_PACKAGE_EXTENSION), folder_files(folder_of_package(package)))

    @override
    def checked(self, context: RequestContext, app_id: str, folder: Folder) -> CheckedFolder:
        saved_package, _name, state = self._saved(context, app_id)
        saved_folder = unpacked_folder(saved_package)
        current = shown_folder(saved_folder)
        issues: list[FolderIssue] = []
        try:
            edited = read_folder(folder).with_kept_settings(current)
            issues.extend(edit_issues(current, edited))
            edited = with_hidden_agent_settings(edited, saved_folder)
            packed = package_of_folder(edited)
        except FolderRefusedError as error:
            issues.extend(problem_issues(error.problems))
            return CheckedFolder(FolderCheck(changes=[], issues=issues), None, state.token)
        issues.extend(unconnected_issues(unconnected_agent_settings(edited, saved_folder, unconnected_settings)))
        validation = self._validator.validate_agent_package(packed.package)
        issues.extend(package_issues(validation.error, validation.invalid_skills, packed.sources))
        if validation.agent is None:
            return CheckedFolder(FolderCheck(changes=[], issues=issues), None, state.token)
        compared = folder_of_package(packed.package)
        plugins = plugin_report(context, edited.app, self._plugins)
        issues.extend(plugins.issues)
        issues.extend(agent_model_issues(context, edited, self._models))
        # Contacts are mentioned by ids the package leaves out.
        issues.extend(self._agent_issues(context, state.with_hidden(validation.agent)))
        issues.extend(self._identity_issues(context, app_id, current=current, sent=compared))
        check = FolderCheck(folder_changes(current, compared), issues, plugins.missing)
        return CheckedFolder(check, packed.package, state.token)

    def _agent_issues(self, context: RequestContext, agent: AgentPackage) -> list[FolderIssue]:
        """Knowledge and Apps the caller may not use, and what the Agent still lacks."""
        refused: list[FolderIssue] = []
        for code, require_access in (
            (FolderIssueCode.KNOWLEDGE_REFUSED, self._checks.authorize_knowledge),
            (FolderIssueCode.DRAFT_REFUSED, self._checks.require_app_access),
        ):
            try:
                require_access(context, agent)
            except InvalidComposerConfigError as error:
                refused.append(FolderIssue(code, error.description or "", APP_FILE))
        found = self._checks.draft_problems(
            context, agent, shared_skills={skill.name for skill in agent.workspace_skills}
        )
        return [
            *refused,
            *(FolderIssue(FolderIssueCode.NOT_PUBLISHABLE, problem, APP_FILE) for problem in found.publishing),
            *(FolderIssue(FolderIssueCode.MENTION_MISSING, problem, APP_FILE) for problem in found.mentions),
        ]

    def _identity_issues(
        self, context: RequestContext, app_id: str, *, current: AppFolder, sent: AppFolder
    ) -> list[FolderIssue]:
        """A name in use, and what the owner should know before saving."""
        name = str(sent.settings["name"])
        facts = self._facts.read_editing_facts(tenant_id=context.active_workspace_id, app_id=app_id, name=name)
        found = {
            FolderIssueCode.NAME_TAKEN: (facts.name_taken, f"Another Agent is already named {name!r}"),
            FolderIssueCode.CHANGES_AT_ONCE: (
                _identity(current) != _identity(sent),
                "Name, icon and description change at once, without publishing",
            ),
            FolderIssueCode.BUILD_COPY: (
                facts.has_build_copy,
                "A Build copy of this Agent exists. Applying it later can replace this draft",
            ),
        }
        return [FolderIssue(code, message, APP_FILE) for code, (applies, message) in found.items() if applies]

    @override
    def save(self, context: RequestContext, app_id: str, package: bytes, *, token: str) -> PackageSave:
        try:
            warnings = self._saves.save(
                tenant_id=context.active_workspace_id,
                app_id=app_id,
                account_id=context.account_id,
                package=package,
                kept_token=token,
            )
        except _REFUSALS as error:
            return PackageSave(error=error.description or str(error), warnings=())
        except AgentAppNameConflictError:
            return PackageSave(error="Another Agent is already using this name", warnings=())
        return PackageSave(error=None, warnings=tuple(FolderIssue.of_warning(warning) for warning in warnings))


def _identity(folder: AppFolder) -> list[object]:
    settings = folder.settings
    icons = {path: data for path, data in folder.files.items() if path.startswith(f"{ICONS_DIR}/")}
    return [*(settings.get(key) for key in _IDENTITY_SETTINGS), icons]
