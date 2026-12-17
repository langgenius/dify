import io
import zipfile

import pytest
import yaml

from services.agent.roster_package_entities import PackageSkillScope
from services.app.package_folder import (
    APP_FILE,
    ChangeKind,
    FolderChange,
    FolderProblem,
    FolderRefusedError,
    dump_yaml,
    folder_changes,
    folder_of_package,
    package_of_folder,
    zip_folder,
)
from services.app_package_service import AppPackageService

_SKILL_MD = b"---\nname: research\ndescription: Look things up\n---\nSearch first.\n"
_HOUSE_STYLE_MD = b"---\nname: house-style\ndescription: How we write\n---\nShort sentences.\n"


def _app(*, agents: dict[str, dict[str, object]], bound: list[str], extra: dict[str, object] | None = None) -> bytes:
    nodes: list[dict[str, object]] = [
        {
            "id": f"step-{ref}",
            "type": "custom",
            "position": {"x": 100.0, "y": 100.0},
            "data": {
                "type": "agent",
                "version": "2",
                "agent_node_kind": "dify_agent",
                "title": f"Agent {ref}",
                "agent_binding": {"binding_type": "inline_agent", "package_ref": ref},
            },
        }
        for ref in bound
    ]
    document: dict[str, object] = {
        "app": {"mode": "workflow", "name": "Support", "icon": "robot", "icon_type": "emoji"},
        "kind": "app",
        "version": "0.7.0",
        "workflow": {"graph": {"nodes": nodes, "edges": []}},
        "agent_packages": agents,
        **(extra or {}),
    }
    return dump_yaml(document)


def _agent(
    *,
    name: str = "Helper",
    skills: list[str] | None = None,
    files: list[dict[str, object]] | None = None,
    workspace_skills: list[str] | None = None,
) -> dict[str, object]:
    return {
        "metadata": {"name": name},
        "soul": {
            "schema_version": 1,
            "config_skills": [{"name": skill} for skill in skills or []],
            "config_files": files or [],
        },
        "workspace_skills": [
            {"name": skill, "display_name": skill.title(), "description": "Shared", "priority": 0}
            for skill in workspace_skills or []
        ],
    }


def _helper_folder() -> dict[str, bytes]:
    return {
        APP_FILE: _app(
            agents={
                "helper": _agent(skills=["research"], files=[{"name": "guide.txt"}], workspace_skills=["house-style"])
            },
            bound=["helper"],
        ),
        "agents/helper/skills/research/SKILL.md": _SKILL_MD,
        "agents/helper/skills/research/scripts/run.py": b"print('search')\n",
        "agents/helper/workspace_skills/house-style/SKILL.md": _HOUSE_STYLE_MD,
        "agents/helper/files/guide.txt": b"Returns within 30 days.\n",
    }


def _members(package: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _document(content: bytes) -> dict[str, object]:
    data = yaml.safe_load(content)
    assert isinstance(data, dict)
    return data


def _problems(folder: dict[str, bytes]) -> list[FolderProblem]:
    with pytest.raises(FolderRefusedError) as caught:
        package_of_folder(folder)
    return caught.value.problems


def test_skill_scopes_name_their_folders() -> None:
    assert {scope.value: scope.folder for scope in PackageSkillScope} == {
        "agent_config": "skills",
        "workspace": "workspace_skills",
    }


def test_a_folder_packs_into_a_package_the_package_reader_accepts() -> None:
    package = package_of_folder(_helper_folder()).package

    with AppPackageService().read_package(io.BytesIO(package)) as prepared:
        assert prepared is not None
        assert prepared.invalid_skills == {}
        resources = prepared.agent_resources["helper"]
        assert [(skill.id, skill.scope, skill.name) for skill in resources.skills] == [
            ("s_000001", "agent_config", "research"),
            ("s_000002", "workspace", "house-style"),
        ]
        assert [(item.id, item.path) for item in resources.files] == [("f_000001", "f_000001.txt")]
        soul = prepared.agents["helper"].soul
        assert [(item.name, item.file_id) for item in soul.config_skills] == [("research", "s_000001")]
        assert [(item.name, item.file_id, item.file_kind, item.mime_type) for item in soul.config_files] == [
            ("guide.txt", "f_000001", "upload_file", "text/plain")
        ]


def test_a_folder_survives_a_round_trip_through_its_package() -> None:
    folder = _helper_folder()

    assert folder_of_package(package_of_folder(folder).package) == folder


def test_packing_the_same_folder_twice_gives_the_same_bytes() -> None:
    assert package_of_folder(_helper_folder()).package == package_of_folder(_helper_folder()).package
    assert zip_folder({"b": b"2", "a": b"1"}) == zip_folder({"a": b"1", "b": b"2"})


def test_the_folder_leaves_out_what_the_server_makes() -> None:
    package = package_of_folder(_helper_folder()).package
    members = _members(package)
    app = _document(members[APP_FILE])
    app["site"] = {"title": "Support"}
    workflow = app["workflow"]
    assert isinstance(workflow, dict)
    workflow["graph"]["nodes"][0]["data"] |= {
        "agent_session_generation": "generation-1",
        "agent_job": {"session_generation": "generation-1", "instruction": "Answer briefly"},
    }
    members[APP_FILE] = dump_yaml(app)

    folder = folder_of_package(zip_folder(members))

    unpacked = _document(folder[APP_FILE])
    assert "site" not in unpacked
    agents = unpacked["agent_packages"]
    assert isinstance(agents, dict)
    assert agents["helper"]["soul"]["config_skills"] == [{"name": "research"}]
    assert agents["helper"]["soul"]["config_files"] == [{"name": "guide.txt"}]
    workflow = unpacked["workflow"]
    assert isinstance(workflow, dict)
    [node] = workflow["graph"]["nodes"]
    assert "agent_session_generation" not in node["data"]
    assert node["data"]["agent_job"] == {"instruction": "Answer briefly"}


def test_a_file_whose_kind_differs_from_the_default_keeps_it() -> None:
    folder = _helper_folder()
    folder[APP_FILE] = _app(
        agents={
            "helper": _agent(
                skills=["research"],
                files=[{"name": "guide.txt", "file_kind": "tool_file", "mime_type": "application/zip"}],
                workspace_skills=["house-style"],
            )
        },
        bound=["helper"],
    )

    unpacked = _document(folder_of_package(package_of_folder(folder).package)[APP_FILE])

    agents = unpacked["agent_packages"]
    assert isinstance(agents, dict)
    assert agents["helper"]["soul"]["config_files"] == [
        {"name": "guide.txt", "file_kind": "tool_file", "mime_type": "application/zip"}
    ]


def test_agent_folders_are_named_after_their_agents_and_stay_unique() -> None:
    folder = {
        APP_FILE: _app(
            agents={"ref-1": _agent(name="Returns Helper"), "ref-2": _agent(name="Returns helper")},
            bound=["ref-1", "ref-2"],
        )
    }
    members = _members(package_of_folder(folder).package)

    unpacked = _document(folder_of_package(zip_folder(members))[APP_FILE])

    agents = unpacked["agent_packages"]
    assert isinstance(agents, dict)
    assert list(agents) == ["returns-helper", "returns-helper-2"]


def test_a_renamed_agent_keeps_the_folder_name_the_sent_folder_used() -> None:
    sent = _helper_folder()
    members = _members(package_of_folder(sent).package)
    app = _document(members[APP_FILE])
    agents = app["agent_packages"]
    assert isinstance(agents, dict)
    agents["helper"]["metadata"]["name"] = "Refund Desk"
    members[APP_FILE] = dump_yaml(app)

    renamed = folder_of_package(zip_folder(members), like=_document(sent[APP_FILE]))
    fresh = folder_of_package(zip_folder(members))

    assert "agents/helper/files/guide.txt" in renamed
    assert "agents/refund-desk/files/guide.txt" in fresh


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        pytest.param(
            lambda folder: folder.pop(APP_FILE),
            [FolderProblem(APP_FILE, "is missing")],
            id="no app.yaml",
        ),
        pytest.param(
            lambda folder: folder.update({APP_FILE: b"- a list\n"}),
            [FolderProblem(APP_FILE, "must be a YAML mapping")],
            id="app.yaml is not a mapping",
        ),
        pytest.param(
            lambda folder: folder.pop("agents/helper/files/guide.txt"),
            [
                FolderProblem(
                    "agents/helper/files/guide.txt",
                    "Agent 'helper' lists the file 'guide.txt', but it is not a file here",
                )
            ],
            id="listed file is missing",
        ),
        pytest.param(
            lambda folder: folder.update({"agents/helper/files/extra.csv": b"a,b\n"}),
            [FolderProblem("agents/helper/files/extra.csv", "is not listed in app.yaml")],
            id="file not listed",
        ),
        pytest.param(
            lambda folder: folder.update({"agents/helper/skills/drafts/SKILL.md": _SKILL_MD}),
            [FolderProblem("agents/helper/skills/drafts", "is not listed in app.yaml")],
            id="skill not listed",
        ),
        pytest.param(
            lambda folder: folder.pop("agents/helper/skills/research/SKILL.md"),
            [FolderProblem("agents/helper/skills/research/SKILL.md", "does not exist")],
            id="skill without SKILL.md",
        ),
        pytest.param(
            lambda folder: folder.update({"agents/ghost/files/a.txt": b"a"}),
            [FolderProblem("agents/ghost", "belongs to no Agent in app.yaml")],
            id="folder of no agent",
        ),
        pytest.param(
            lambda folder: folder.update({"notes.md": b"todo"}),
            [FolderProblem("notes.md", "is not part of an App folder")],
            id="stray file",
        ),
        pytest.param(
            lambda folder: folder.update({"agents/helper/files/guide.txt/inner": b"a"}),
            [
                FolderProblem(
                    "agents/helper/files/guide.txt",
                    "Agent 'helper' lists the file 'guide.txt', but it is not a file here",
                )
            ],
            id="file is a folder",
        ),
    ],
)
def test_folder_problems_name_the_path_they_are_about(change: object, expected: list[FolderProblem]) -> None:
    folder = _helper_folder()
    assert callable(change)
    change(folder)

    assert _problems(folder) == expected


def test_web_page_settings_are_refused() -> None:
    folder = _helper_folder()
    app = _document(folder[APP_FILE])
    app["site"] = {"title": "Support"}
    folder[APP_FILE] = dump_yaml(app)

    assert _problems(folder) == [
        FolderProblem(APP_FILE, "`site` (the web page's settings) is not edited in the folder")
    ]


def test_agents_and_the_steps_that_use_them_must_match() -> None:
    folder = {APP_FILE: _app(agents={"idle": _agent()}, bound=["missing"])}

    assert _problems(folder) == [
        FolderProblem(APP_FILE, "a step uses the Agent 'missing', which is not in agent_packages"),
        FolderProblem(APP_FILE, "no step uses the Agent 'idle'"),
    ]


def test_every_problem_is_reported_at_once() -> None:
    folder = _helper_folder()
    folder.pop("agents/helper/files/guide.txt")
    folder["notes.md"] = b"todo"

    assert [problem.path for problem in _problems(folder)] == ["agents/helper/files/guide.txt", "notes.md"]


def test_listed_names_must_be_one_path_segment_and_unique() -> None:
    folder = {
        APP_FILE: _app(
            agents={"helper": _agent(files=[{"name": "../escape.txt"}, {"name": "a.txt"}, {"name": "a.txt"}])},
            bound=["helper"],
        ),
        "agents/helper/files/a.txt": b"a",
    }

    assert _problems(folder) == [
        FolderProblem(APP_FILE, "Agent 'helper': each entry in config_files needs a name that is one path segment"),
        FolderProblem(APP_FILE, "Agent 'helper': config_files lists 'a.txt' twice"),
    ]


def test_multiline_text_is_written_as_readable_lines() -> None:
    assert dump_yaml({"prompt": "line one\nline two\n", "name": "plain"}) == (
        b"prompt: |\n  line one\n  line two\nname: plain\n"
    )


def test_packing_names_the_folder_each_resource_came_from() -> None:
    packed = package_of_folder(_helper_folder())

    assert packed.sources == {
        "s_000001": "agents/helper/skills/research",
        "s_000002": "agents/helper/workspace_skills/house-style",
        "f_000001": "agents/helper/files/guide.txt",
    }


def test_icons_travel_by_their_package_name() -> None:
    folder = _helper_folder()
    app = _document(folder[APP_FILE])
    app["app"] = {"mode": "workflow", "name": "Support", "icon": "i_000001", "icon_type": "image"}
    folder[APP_FILE] = dump_yaml(app)
    folder["icons/i_000001.png"] = b"\x89PNG"

    packed = package_of_folder(folder)

    assert _members(packed.package)["i_000001.png"] == b"\x89PNG"
    assert folder_of_package(packed.package) == folder


def test_an_icon_with_another_name_is_refused() -> None:
    folder = _helper_folder()
    folder["icons/logo.png"] = b"\x89PNG"

    assert _problems(folder) == [
        FolderProblem("icons/logo.png", "must be named i_ and six digits, with an image extension")
    ]


def _edited(folder: dict[str, bytes], edit: object) -> dict[str, bytes]:
    app = _document(folder[APP_FILE])
    assert callable(edit)
    edit(app)
    return {**folder, APP_FILE: dump_yaml(app)}


def _graph(app: dict[str, object]) -> dict[str, list[dict[str, object]]]:
    workflow = app["workflow"]
    assert isinstance(workflow, dict)
    graph = workflow["graph"]
    assert isinstance(graph, dict)
    return graph


def test_the_same_content_written_differently_is_no_change() -> None:
    folder = _helper_folder()
    rewritten = {**folder, APP_FILE: yaml.safe_dump(_document(folder[APP_FILE]), sort_keys=True).encode()}

    assert folder_changes(folder, rewritten) == []


def test_changes_name_steps_connections_settings_agents_and_files() -> None:
    before = _helper_folder()

    def edit(app: dict[str, object]) -> None:
        graph = _graph(app)
        graph["nodes"][0]["data"]["title"] = "Refund helper"
        graph["nodes"].append({"id": "end", "data": {"type": "end", "title": "Done"}})
        graph["edges"].append({"source": "step-helper", "target": "end", "sourceHandle": "source"})
        workflow = app["workflow"]
        assert isinstance(workflow, dict)
        workflow["environment_variables"] = [{"name": "region", "value": "eu"}]
        app["app"] = {**app["app"], "name": "Refunds"} if isinstance(app["app"], dict) else {}

    after = _edited(before, edit)
    after["agents/helper/files/guide.txt"] = b"Returns within 60 days.\n"
    after["agents/helper/files/faq.md"] = b"# FAQ\n"
    del after["agents/helper/skills/research/scripts/run.py"]

    assert folder_changes(before, after) == [
        FolderChange(ChangeKind.CHANGED, "step Refund helper"),
        FolderChange(ChangeKind.CHANGED, "app name"),
        FolderChange(ChangeKind.ADDED, "step Done"),
        FolderChange(ChangeKind.ADDED, "connection Refund helper -> Done"),
        FolderChange(ChangeKind.ADDED, "environment variable region"),
        FolderChange(ChangeKind.CHANGED, "agents/helper/files/guide.txt"),
        FolderChange(ChangeKind.ADDED, "agents/helper/files/faq.md"),
        FolderChange(ChangeKind.REMOVED, "agents/helper/skills/research/scripts/run.py"),
    ]


def test_steps_with_the_same_title_are_compared_by_id() -> None:
    def two_steps(app: dict[str, object]) -> None:
        graph = _graph(app)
        graph["nodes"] = [
            {"id": "a", "data": {"type": "end", "title": "Done"}},
            {"id": "b", "data": {"type": "end", "title": "Done"}},
        ]

    def change_second(app: dict[str, object]) -> None:
        _graph(app)["nodes"][1]["data"]["outputs"] = []

    before = _edited(_helper_folder(), two_steps)

    assert folder_changes(before, _edited(before, change_second)) == [FolderChange(ChangeKind.CHANGED, "step Done")]


def test_a_branch_connection_names_its_branch() -> None:
    def branch(app: dict[str, object]) -> None:
        _graph(app)["edges"] = [{"source": "step-helper", "target": "step-helper", "sourceHandle": "true"}]

    before = _helper_folder()

    assert folder_changes(before, _edited(before, branch)) == [
        FolderChange(ChangeKind.ADDED, "connection Agent helper -> Agent helper (true)")
    ]
