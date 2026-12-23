"""What an editor may not change in an app folder: its mode and version, shared skills, and what the folder hides."""

from collections.abc import Callable, Mapping
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from domain.app_folder.document import (
    APP_FILE,
    MODE_KEY,
    SOUL_KEY,
    WORKSPACE_SKILLS_KEY,
    AppFolder,
    FolderProblem,
    mapping,
)
from domain.app_folder.forms import AppForm, form_of
from enums import IconType

_VERSION_KEY: Final = "version"


class _AppSettings(BaseModel):
    """What ``app`` in ``app.yaml`` may hold, with the console's limits. The mode has its own rule."""

    model_config = ConfigDict(extra="forbid", strict=True)

    mode: str
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=400)
    icon_type: Annotated[IconType, Field(strict=False)] | None = None
    icon: str | None = Field(default=None, max_length=255)
    icon_background: str | None = Field(default=None, max_length=255)
    use_icon_as_answer_icon: bool = False


def edit_problems(
    current: AppFolder,
    sent: AppFolder,
    *,
    accepts_version: Callable[[str], bool],
    hidden_settings: Callable[[Mapping[str, Any]], list[str]],
) -> list[FolderProblem]:
    """What ``sent`` changes that a folder may not change.

    ``accepts_version`` tells whether a DSL version imports without asking; ``hidden_settings`` names what an Agent's
    settings hold that a folder never shows.
    Precondition: ``current`` is the app's folder with the Agent names ``sent`` uses, so that they line up.
    """
    form = form_of(current)
    return [
        *_app_problems(current, sent),
        *_version_problems(sent, accepts_version),
        *form.problems(current, sent),
        *_shared_skill_problems(current, sent, form),
        *(
            FolderProblem(
                APP_FILE,
                f"Agent {name!r}: {setting} cannot be set in the folder. Check the spelling. Accounts, secret "
                "values, approvals and other settings an export leaves out stay as they are; a person changes them in "
                "Dify",
            )
            for name, package in sent.agent_packages.items()
            for setting in hidden_settings(mapping(mapping(package).get(SOUL_KEY)))
        ),
    ]


def _app_problems(current: AppFolder, sent: AppFolder) -> list[FolderProblem]:
    """A changed mode, or changed settings a save would refuse or bend. What the app already has is left alone."""
    before, after = current.settings, sent.settings
    if after.get(MODE_KEY) != before.get(MODE_KEY):
        return [FolderProblem(APP_FILE, f"app.mode must stay {before.get(MODE_KEY)!r}, the mode of this app")]
    try:
        _AppSettings.model_validate({**before, **after})
    except ValidationError as error:
        return [
            FolderProblem(APP_FILE, f"app.{key}: {problem['msg']}")
            for problem in error.errors(include_url=False, include_input=False, include_context=False)
            if (key := problem["loc"][0]) in after and (key not in before or before[key] != after[key])
        ]
    return []


def _version_problems(sent: AppFolder, accepts_version: Callable[[str], bool]) -> list[FolderProblem]:
    version = sent.app.get(_VERSION_KEY)
    if isinstance(version, str) and accepts_version(version):
        return []
    return [FolderProblem(APP_FILE, f"version {version!r} cannot be saved here; keep the version export gave")]


def _shared_skill_problems(current: AppFolder, sent: AppFolder, form: AppForm) -> list[FolderProblem]:
    """Shared skill folders the sent folder adds, edits or, where the form does not allow it, drops."""
    before, after = _shared_skills(current, form), _shared_skills(sent, form)
    return [
        FolderProblem(skill, "shared skills are read only here; change them with import.skill")
        for skill in sorted(after if form.drops_shared_skills else before | after)
        if before.get(skill) != after.get(skill)
    ]


def _shared_skills(folder: AppFolder, form: AppForm) -> dict[str, dict[str, bytes]]:
    depth = form.home("agent").count("/")
    found: dict[str, dict[str, bytes]] = {}
    for path, data in folder.files.items():
        parts = path.split("/")
        if len(parts) > depth + 2 and parts[depth] == WORKSPACE_SKILLS_KEY:
            found.setdefault("/".join(parts[: depth + 2]), {})["/".join(parts[depth + 2 :])] = data
    return found
