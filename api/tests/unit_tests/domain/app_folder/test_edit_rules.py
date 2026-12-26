from collections.abc import Callable
from dataclasses import replace

import pytest

from domain.app_folder.document import APP_FILE, AppFolder, FolderProblem, JsonMapping
from domain.app_folder.edit_rules import edit_problems

_SHARED = "agents/helper/workspace_skills/house-style"


def _folder() -> AppFolder:
    binding = {"binding_type": "inline_agent", "package_ref": "helper"}
    agent_step = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "agent_binding": binding}
    return AppFolder(
        app={
            "app": {"mode": "workflow", "name": "Support", "icon": "robot", "icon_type": "emoji"},
            "version": "0.7.0",
            "workflow": {"graph": {"nodes": [{"id": "a", "data": agent_step}], "edges": []}},
            "agent_packages": {"helper": {"soul": {"prompt": "Help"}}},
        },
        files={f"{_SHARED}/SKILL.md": b"Short sentences."},
    )


def _with(folder: AppFolder, **sections: object) -> AppFolder:
    return replace(folder, app={**folder.app, **sections})


def _problems(
    current: AppFolder, sent: AppFolder, *, hidden: Callable[[JsonMapping], list[str]] = lambda _settings: []
) -> list[FolderProblem]:
    return edit_problems(current, sent, accepts_version=lambda version: version == "0.7.0", hidden_settings=hidden)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("name", None),
        ("name", ""),
        ("name", "x" * 256),
        ("name", 12),
        ("description", None),
        ("description", ["a"]),
        ("description", "x" * 401),
        ("icon", 7),
        ("icon_type", "sun"),
        ("icon_background", "x" * 256),
        ("use_icon_as_answer_icon", "yes"),
        ("a_later_setting", 1),
    ],
)
def test_an_app_setting_a_save_would_bend_is_a_problem_unless_the_app_already_has_it(key: str, value: object) -> None:
    current = _folder()
    sent = _with(current, app={**current.settings, key: value})

    [problem] = _problems(current, sent)

    assert problem.message.startswith(f"app.{key}: ")
    assert _problems(sent, sent) == []


def test_the_mode_the_version_and_shared_skills_stay() -> None:
    current = _folder()
    sent = replace(
        _with(current, app={"mode": "chat", "name": "Support"}, version=3),
        files={f"{_SHARED}/SKILL.md": b"Edited", "agents/helper/workspace_skills/new/SKILL.md": b"New"},
    )

    assert _problems(current, sent) == [
        FolderProblem(APP_FILE, "app.mode must stay 'workflow', the mode of this app"),
        FolderProblem(APP_FILE, "version 3 cannot be saved here; keep the version export gave"),
        FolderProblem(_SHARED, "shared skills are read only here; change them with import.skill"),
        FolderProblem(
            "agents/helper/workspace_skills/new", "shared skills are read only here; change them with import.skill"
        ),
    ]


def test_a_workflow_may_drop_a_shared_skill() -> None:
    assert _problems(_folder(), replace(_folder(), files={})) == []


def test_a_setting_the_folder_hides_cannot_be_sent() -> None:
    [problem] = _problems(_folder(), _folder(), hidden=lambda settings: [f"tools of {settings['prompt']}"])

    assert problem.message.startswith("Agent 'helper': tools of Help cannot be set in the folder.")
