"""The folder of a standalone Agent: the same rules as a workflow's folder, with its one Agent at the root."""

import io

import pytest

from domain.app_folder.comparison import ChangeKind, FolderChange
from domain.app_folder.document import APP_FILE, FolderProblem
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.app.package_folder import FolderRefusedError, dump_yaml
from tests.helpers.unit.services.app_folders import (
    app_document,
    edit_problems,
    folder_changes,
    folder_of_package,
    package_of_folder,
    with_hidden_agent_settings,
)

_SKILL_MD = b"---\nname: research\ndescription: Look things up\n---\nSearch first.\n"
_HOUSE_STYLE_MD = b"---\nname: house-style\ndescription: How we write\n---\nShort sentences.\n"
_SHARED_SKILL = {"name": "house-style", "display_name": "House Style", "description": "Shared", "priority": 0}
_PNG = b"\x89PNG\r\n\x1a\n"


def _document(
    *,
    settings: dict[str, object] | None = None,
    soul: dict[str, object] | None = None,
    package: dict[str, object] | None = None,
) -> bytes:
    return dump_yaml(
        {
            "app": {
                "mode": "agent",
                "name": "Market watch",
                "description": "Follows prices",
                "icon": "robot",
                "icon_type": "emoji",
                **(settings or {}),
            },
            "kind": "app",
            "version": "0.7.0",
            "agent": {"package_ref": "agent_1"},
            "agent_packages": {
                "agent_1": {
                    "soul": {
                        "schema_version": 1,
                        "prompt": {"system_prompt": "Watch the market."},
                        "config_skills": [{"name": "research"}],
                        "config_files": [{"name": "guide.txt"}],
                        **(soul or {}),
                    },
                    "workspace_skills": [_SHARED_SKILL],
                    **(package or {}),
                }
            },
        }
    )


def _folder(document: bytes | None = None) -> dict[str, bytes]:
    return {
        APP_FILE: document or _document(),
        "skills/research/SKILL.md": _SKILL_MD,
        "skills/research/scripts/run.py": b"print('search')\n",
        "workspace_skills/house-style/SKILL.md": _HOUSE_STYLE_MD,
        "files/guide.txt": b"Returns within 30 days.\n",
    }


def _shown(folder: dict[str, bytes]) -> dict[str, bytes]:
    return folder_of_package(package_of_folder(folder).package)


def _problems(folder: dict[str, bytes]) -> list[FolderProblem]:
    with pytest.raises(FolderRefusedError) as caught:
        package_of_folder(folder)
    return caught.value.problems


def test_the_folder_packs_into_a_package_the_agent_import_accepts() -> None:
    prepared = RosterAgentPackageReader().read(io.BytesIO(package_of_folder(_folder()).package))

    with prepared:
        assert prepared.invalid_skills == {}
        [app] = prepared.apps.values()
        assert app.app["name"] == "Market watch"
        assert (app.package.metadata.name, app.package.metadata.description) == ("Market watch", "Follows prices")
        assert (app.package.metadata.icon_type, app.package.metadata.icon) == ("emoji", "robot")
        assert [(skill.scope, skill.name) for skill in prepared.manifest.skills] == [
            ("agent_config", "research"),
            ("workspace", "house-style"),
        ]
        assert [item.file_id for item in app.package.soul.config_files] == [prepared.manifest.files[0].id]


def test_a_shown_folder_survives_another_round_trip_and_shows_the_name_once() -> None:
    shown = _shown(_folder())

    assert _shown(shown) == shown
    assert set(shown) == set(_folder())
    assert shown[APP_FILE].count(b"Market watch") == 1


def test_an_image_icon_is_shared_by_the_app_and_its_agent() -> None:
    folder = {
        **_folder(_document(settings={"icon_type": "image", "icon": "i_000001"})),
        "icons/i_000001.png": _PNG,
    }

    prepared = RosterAgentPackageReader().read(io.BytesIO(package_of_folder(folder).package))
    with prepared:
        [app] = prepared.apps.values()
        assert app.app["icon"] == app.package.metadata.icon == "i_000001"
    assert _shown(folder)["icons/i_000001.png"] == _PNG


@pytest.mark.parametrize(
    ("path", "problem"),
    [
        ("skills/extra/SKILL.md", FolderProblem("skills/extra", "is not listed in app.yaml")),
        ("files/extra.txt", FolderProblem("files/extra.txt", "is not listed in app.yaml")),
    ],
)
def test_a_file_app_yaml_does_not_list_is_a_problem_at_its_own_path(path: str, problem: FolderProblem) -> None:
    assert _problems({**_folder(), path: b"---\nname: extra\ndescription: x\n---\n"}) == [problem]


def test_a_workflows_agent_folder_does_not_belong_here() -> None:
    [problem] = _problems({**_folder(), "agents/agent_1/files/guide.txt": b"x"})

    assert problem.path.startswith("agents")


def test_an_untouched_folder_has_no_edit_problems_and_no_changes() -> None:
    shown = _shown(_folder())

    assert edit_problems(shown, shown) == []
    assert folder_changes(shown, shown) == []


def test_changes_name_the_setting_and_the_file() -> None:
    before = _shown(_folder())
    after = {
        **_shown(_folder(_document(soul={"prompt": {"system_prompt": "Watch closely."}}))),
        "files/guide.txt": b"Returns within 60 days.\n",
    }

    changes = folder_changes(before, after)

    assert FolderChange(ChangeKind.CHANGED, "agent prompt") in changes
    assert len(changes) == 2


@pytest.mark.parametrize("skill", [_HOUSE_STYLE_MD + b"More.\n", None], ids=["edited", "dropped"])
def test_a_shared_skill_can_be_neither_edited_nor_dropped(skill: bytes | None) -> None:
    current = _shown(_folder())
    path = "workspace_skills/house-style/SKILL.md"
    sent = {name: data for name, data in current.items() if name != path}
    sent = sent if skill is None else {**sent, path: skill}

    assert [problem.path for problem in edit_problems(current, sent)] == ["workspace_skills/house-style"]


@pytest.mark.parametrize("listed", [[], [{**_SHARED_SKILL, "priority": 5}]], ids=["emptied", "reordered"])
def test_the_list_of_shared_skills_is_read_only(listed: list[object]) -> None:
    current = _shown(_folder())
    document = app_document(current)
    document["agent_packages"]["agent_1"]["workspace_skills"] = listed

    problems = edit_problems(current, {**current, APP_FILE: dump_yaml(document)})

    assert ["workspace_skills is read only" in problem.message for problem in problems] == [True]


def test_a_left_out_list_of_shared_skills_is_kept() -> None:
    current = _shown(_folder())
    document = app_document(current)
    del document["agent_packages"]["agent_1"]["workspace_skills"]
    sent = {**current, APP_FILE: dump_yaml(document)}

    assert edit_problems(current, sent) == []
    completed = app_document(with_hidden_agent_settings(sent, current))
    assert [skill["name"] for skill in completed["agent_packages"]["agent_1"]["workspace_skills"]] == ["house-style"]


def test_what_a_package_leaves_out_beside_its_settings_reads_as_no_change() -> None:
    empty: dict[str, object] = {"omitted_assets": [], "schema_version": 1, "workspace_skills": []}
    folder = {path: data for path, data in _folder().items() if not path.startswith("workspace_skills/")}
    current = _shown({**folder, APP_FILE: _document(package=empty)})
    document = app_document(current)
    package = document["agent_packages"]["agent_1"]
    document["agent_packages"]["agent_1"] = {"soul": package["soul"]}

    completed = with_hidden_agent_settings({**current, APP_FILE: dump_yaml(document)}, current)

    assert package.keys() >= empty.keys()
    assert folder_changes(current, completed) == []


def test_the_agents_own_name_and_reference_cannot_be_sent() -> None:
    current = _shown(_folder())
    renamed = app_document(current)
    renamed["agent"]["package_ref"] = "other"
    named_twice = app_document(current)
    named_twice["agent_packages"]["agent_1"]["metadata"] = {"name": "Other"}

    assert [
        [problem.message for problem in edit_problems(current, {**current, APP_FILE: dump_yaml(document)})]
        for document in (renamed, named_twice)
    ] == [
        ["agent must stay {'package_ref': 'agent_1'}"],
        ["metadata is not set here; the name and icon are in app"],
    ]
