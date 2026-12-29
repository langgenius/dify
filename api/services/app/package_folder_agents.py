"""What a check says about each Agent of an app folder: a model that cannot be used, and mentions that find nothing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Protocol

from pydantic import ValidationError

from domain.app_folder.document import APP_FILE, NAME_KEY, SOUL_KEY, WORKSPACE_SKILLS_KEY, AppFolder
from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from services.agent.composer_validator import ComposerConfigValidator
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.app.package_folder_plugins import ASSET_LISTS
from services.workflow.graph_check import IssueCode

_STORED_FILE: Final = {"file_kind": "tool_file"}


class UsableModels(Protocol):
    def problem(self, context: RequestContext, *, provider: str, model: str) -> str | None:
        """Why the workspace cannot run this text model now; None when it can."""
        ...


def agent_model_issues(context: RequestContext, folder: AppFolder, models: UsableModels) -> list[FolderIssue]:
    """A warning for each Agent whose model the workspace lacks, as an LLM step gets."""
    return [
        FolderIssue(IssueCode.RESOURCE_UNAVAILABLE, f"Agent {name!r}: {problem}", APP_FILE)
        for name, package in folder.agent_packages.items()
        if (soul := _soul(package)) is not None
        and soul.model is not None
        and (problem := models.problem(context, provider=soul.model.model_provider, model=soul.model.model))
    ]


def agent_mention_issues(folder: AppFolder) -> list[FolderIssue]:
    """A warning for each mention in an Agent's prompt that finds nothing.

    Precondition: ``folder`` still has what its Agents hide, since people are mentioned by hidden ids.
    """
    return [
        FolderIssue(FolderIssueCode.MENTION_MISSING, f"Agent {name!r}: {problem}", APP_FILE)
        for name, package in folder.agent_packages.items()
        if (soul := _soul(package)) is not None
        for problem in ComposerConfigValidator.mention_problems(
            soul, shared_skills={skill[NAME_KEY] for skill in package.get(WORKSPACE_SKILLS_KEY) or []}
        )
    ]


def _soul(package: Mapping[str, Any]) -> AgentSoulConfig | None:
    """The Agent's settings, or None when they cannot be read, which the package check reports.

    A folder lists skills and files by name only, so the name stands in for the stored file.
    """
    soul = package[SOUL_KEY]
    try:
        named = {
            key: [{**_STORED_FILE, "file_id": asset[NAME_KEY], **asset} for asset in soul.get(key) or []]
            for key in ASSET_LISTS
        }
        return AgentSoulConfig.model_validate({**soul, **named})
    except ValidationError:
        return None
