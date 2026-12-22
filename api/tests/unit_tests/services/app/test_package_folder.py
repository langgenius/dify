import hashlib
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
    edit_problems,
    folder_changes,
    folder_of_package,
    load_app_document,
    package_of_folder,
    path_problems,
    with_kept_settings,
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

    prepared = AppPackageService().read_package(io.BytesIO(package))
    assert prepared is not None
    with prepared:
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

    unfinished = _document(sent[APP_FILE])
    workflow = unfinished["workflow"]
    assert isinstance(workflow, dict)
    for node in workflow["graph"]["nodes"]:
        node["data"].pop("version", None)
    assert folder_of_package(zip_folder(members), like=unfinished) == renamed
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
                    "the file 'guide.txt' is listed in app.yaml but is not a file here",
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
            lambda folder: folder.update(
                {"agents/helper/notes.md": b"todo", "agents/helper/skils/research/SKILL.md": _SKILL_MD}
            ),
            [
                FolderProblem("agents/helper/notes.md", "is not part of an App folder"),
                FolderProblem("agents/helper/skils/research/SKILL.md", "is not part of an App folder"),
            ],
            id="stray file in an Agent folder",
        ),
        pytest.param(
            lambda folder: folder.update({"agents/helper/files/guide.txt/inner": b"a"}),
            [
                FolderProblem(
                    "agents/helper/files/guide.txt",
                    "the file 'guide.txt' is listed in app.yaml but is not a file here",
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

    missing, idle = _problems(folder)
    assert missing == FolderProblem(APP_FILE, "the Agent 'missing' is used, but it is not in agent_packages")
    assert idle.message.startswith("nothing uses the Agent 'idle'")
    assert "agent_binding.package_ref" in idle.message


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


def test_the_order_agents_are_listed_in_does_not_renumber_their_icons() -> None:
    first, second = (
        {**_agent(), "metadata": {"name": name, "icon_type": "image", "icon": icon}}
        for name, icon in (("First", "i_000001"), ("Second", "i_000002"))
    )
    icons = {"icons/i_000001.png": b"\x89PNG 1", "icons/i_000002.png": b"\x89PNG 2"}
    listed, reordered = (
        {APP_FILE: _app(agents=agents, bound=["first", "second"]), **icons}
        for agents in ({"first": first, "second": second}, {"second": second, "first": first})
    )

    assert folder_changes(*(folder_of_package(package_of_folder(it).package) for it in (listed, reordered))) == []


def test_an_icon_with_another_name_is_refused() -> None:
    folder = _helper_folder()
    folder["icons/logo.png"] = b"\x89PNG"

    assert _problems(folder) == [
        FolderProblem("icons/logo.png", "must be a file named i_ and six digits, with an image extension")
    ]


def _edited(folder: dict[str, bytes], edit: object) -> dict[str, bytes]:
    app = _document(folder[APP_FILE])
    assert callable(edit)
    edit(app)
    return {**folder, APP_FILE: dump_yaml(app)}


def _at(value: object, *path: str | int) -> dict[str, object]:
    """The mapping reached by following ``path`` through nested mappings and lists."""
    current = value
    for key in path:
        if isinstance(key, int):
            assert isinstance(current, list)
            current = current[key]
        else:
            assert isinstance(current, dict)
            current = current[key]
    assert isinstance(current, dict)
    return current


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
        _at(graph, "nodes", 0, "data")["title"] = "Refund helper"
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
        _at(_graph(app), "nodes", 1, "data")["outputs"] = []

    before = _edited(_helper_folder(), two_steps)

    assert folder_changes(before, _edited(before, change_second)) == [FolderChange(ChangeKind.CHANGED, "step Done")]


def test_a_branch_connection_names_its_branch() -> None:
    def branch(app: dict[str, object]) -> None:
        _graph(app)["edges"] = [{"source": "step-helper", "target": "step-helper", "sourceHandle": "true"}]

    before = _helper_folder()

    assert folder_changes(before, _edited(before, branch)) == [
        FolderChange(ChangeKind.ADDED, "connection Agent helper -> Agent helper (true)")
    ]


def _roster_step(node_id: str, agent_id: str) -> dict[str, object]:
    return {
        "id": node_id,
        "data": {
            "type": "agent",
            "version": "2",
            "agent_node_kind": "dify_agent",
            "title": "Roster",
            "agent_binding": {"binding_type": "roster_agent", "agent_id": agent_id},
        },
    }


def test_two_steps_moved_onto_one_agent_keep_both_agents_apart() -> None:
    current = {APP_FILE: _app(agents={"ref-a": _agent(name="A"), "ref-b": _agent(name="B")}, bound=["ref-a", "ref-b"])}
    sent = _document(folder_of_package(package_of_folder(current).package)[APP_FILE])
    for node in _graph(sent)["nodes"]:
        _at(node, "data", "agent_binding")["package_ref"] = "b"

    names = folder_of_package(package_of_folder(current).package, like=sent)

    agents = _document(names[APP_FILE])["agent_packages"]
    assert isinstance(agents, dict)
    assert sorted(agents) == ["b", "b-2"]


def test_agent_folder_names_differ_ignoring_case() -> None:
    folder = {
        APP_FILE: _app(
            agents={"ref-1": _agent(name="Straße"), "ref-2": _agent(name="STRASSE")}, bound=["ref-1", "ref-2"]
        )
    }

    unpacked = _document(folder_of_package(package_of_folder(folder).package)[APP_FILE])

    agents = unpacked["agent_packages"]
    assert isinstance(agents, dict)
    assert [name.casefold() for name in agents] == ["strasse", "strasse-2"]


def test_an_icon_only_the_web_page_uses_leaves_with_the_web_page() -> None:
    members = _members(package_of_folder(_helper_folder()).package)
    app = _document(members[APP_FILE])
    app["site"] = {"title": "Support", "icon_type": "image", "icon": "i_000001"}
    members[APP_FILE] = dump_yaml(app)
    members["i_000001.png"] = b"\x89PNG"
    manifest = _document(members["manifest.yaml"])
    manifest["icons"] = [
        {"id": "i_000001", "path": "i_000001.png", "size": 4, "sha256": hashlib.sha256(b"\x89PNG").hexdigest()}
    ]
    members["manifest.yaml"] = dump_yaml(manifest)

    folder = folder_of_package(zip_folder(members))

    assert not [path for path in folder if path.startswith("icons/")]
    package_of_folder(folder)


def test_image_icons_must_be_in_the_folder_and_used() -> None:
    folder = _helper_folder()
    app = _document(folder[APP_FILE])
    app["app"] = {"mode": "workflow", "name": "Support", "icon": "logo-from-elsewhere", "icon_type": "image"}
    folder[APP_FILE] = dump_yaml(app)
    folder["icons/i_000002.png"] = b"\x89PNG"

    assert _problems(folder) == [
        FolderProblem(APP_FILE, "the image icon 'logo-from-elsewhere' is not in icons/"),
        FolderProblem("icons/i_000002.png", "is not the icon of the app or an Agent"),
    ]


def test_app_yaml_is_read_with_the_package_readers_strict_rules() -> None:
    folder = {**_helper_folder(), APP_FILE: b"app: {mode: workflow}\napp: {mode: chat}\n"}

    assert _problems(folder) == [FolderProblem(APP_FILE, "duplicate YAML key: app")]


@pytest.mark.parametrize(
    ("content", "line"),
    [
        pytest.param(b"app:\n  mode: workflow\n  name: [oops-secret\n", 4, id="a list that never ends"),
        pytest.param(b"app:\n  mode: workflow\n name: oops-secret\n", 3, id="wrong indentation"),
        pytest.param(b"app:\n\tname: oops-secret\n", 2, id="a tab"),
    ],
)
def test_a_yaml_mistake_says_its_line_and_quotes_nothing(content: bytes, line: int) -> None:
    (problem,) = _problems({**_helper_folder(), APP_FILE: content})

    assert f"(line {line}, " in problem.message
    assert "oops-secret" not in problem.message


def test_an_app_yaml_over_the_dsl_limit_is_refused_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.app.package_folder.DSL_MAX_SIZE", 1024 * 1024)
    folder = {**_helper_folder(), APP_FILE: b"#" * (1024 * 1024 + 1)}

    assert _problems(folder) == [FolderProblem(APP_FILE, "is over 1 MB")]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(123, "Agent 'helper': config_files must be a list", id="not a list"),
        pytest.param(
            [None], "Agent 'helper': each entry in config_files needs a name that is one path segment", id="null entry"
        ),
        pytest.param(
            [{"name": "guide.txt", "file_id": "f_000009", "size": 3}],
            "Agent 'helper': config_files entry 'guide.txt' sets file_id, size, which the server makes",
            id="server fields",
        ),
    ],
)
def test_malformed_resource_lists_are_problems_not_crashes(files: object, expected: str) -> None:
    folder = _helper_folder()
    app = _document(folder[APP_FILE])
    agents = app["agent_packages"]
    assert isinstance(agents, dict)
    agents["helper"]["soul"]["config_files"] = files
    folder[APP_FILE] = dump_yaml(app)
    folder.pop("agents/helper/files/guide.txt")

    assert FolderProblem(APP_FILE, expected) in _problems(folder)


def test_a_skill_name_the_package_refuses_is_a_problem() -> None:
    name = "a" * 65
    folder = {
        APP_FILE: _app(agents={"helper": _agent(skills=[name])}, bound=["helper"]),
        f"agents/helper/skills/{name}/SKILL.md": _SKILL_MD,
    }

    [problem] = _problems(folder)

    assert problem.path == f"agents/helper/skills/{name}"


def test_session_generations_are_left_out_of_roster_steps_and_refused_when_sent() -> None:
    members = _members(package_of_folder(_helper_folder()).package)
    app = _document(members[APP_FILE])
    roster = _roster_step("roster-1", "agent-1")
    data = roster["data"]
    assert isinstance(data, dict)
    data |= {"agent_session_generation": "g-1", "agent_job": {"session_generation": "g-1"}}
    _graph(app)["nodes"].append(roster)
    members[APP_FILE] = dump_yaml(app)

    folder = folder_of_package(zip_folder(members))
    folder_app = _document(folder[APP_FILE])
    [*_, exported_roster] = _graph(folder_app)["nodes"]

    exported = _at(exported_roster, "data")
    assert "agent_session_generation" not in exported
    assert exported["agent_job"] == {}
    exported |= {"agent_session_generation": "g-1", "agent_job": {"session_generation": "g-1"}}
    assert _problems({**folder, APP_FILE: dump_yaml(folder_app)}) == [
        FolderProblem(APP_FILE, "step 'roster-1' sets agent_session_generation, which the server makes"),
        FolderProblem(APP_FILE, "step 'roster-1' sets agent_job.session_generation, which the server makes"),
    ]


def test_paths_a_folder_upload_refuses_are_found_on_export_too() -> None:
    assert path_problems({"agents/a/files/Guide.txt": b"1", "agents/a/files/guide.txt": b"2"}) == [
        FolderProblem(
            "agents/a/files/guide.txt",
            "agents/a/files/guide.txt: path differs from another only by case or Unicode form "
            "(clashes with agents/a/files/Guide.txt)",
        )
    ]


def test_a_skill_file_whose_name_starts_with_two_dots_is_kept() -> None:
    folder = {**_helper_folder(), "agents/helper/skills/research/..notes": b"kept"}

    assert folder_of_package(package_of_folder(folder).package) == folder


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
    current = _helper_folder()

    def edit(app: dict[str, object]) -> None:
        app["app"] = {**_at(app, "app"), key: value}

    sent = _edited(current, edit)

    (problem,) = edit_problems(current, sent)
    assert problem.message.startswith(f"app.{key}: ")
    assert edit_problems(sent, sent) == []


def test_an_app_setting_left_out_is_kept() -> None:
    current = _helper_folder()

    def edit(app: dict[str, object]) -> None:
        app["app"] = {"description": "New"}

    kept = _document(with_kept_settings(_edited(current, edit), current)[APP_FILE])["app"]

    assert kept == {**_at(_document(current[APP_FILE]), "app"), "description": "New"}


def test_workflow_settings_left_out_are_kept_and_an_empty_list_clears() -> None:
    def fill(app: dict[str, object]) -> None:
        _at(app, "workflow").update(
            environment_variables=[{"id": "e", "name": "KEY"}], conversation_variables=[{"id": "c", "name": "seen"}]
        )

    current = _edited(_helper_folder(), fill)

    cleared: dict[str, list[object]] = {"conversation_variables": []}

    def edit(app: dict[str, object]) -> None:
        app["workflow"] = {"graph": _at(app, "workflow", "graph"), **cleared}

    kept = _document(with_kept_settings(_edited(current, edit), current)[APP_FILE])["workflow"]

    assert kept == {**_at(_document(current[APP_FILE]), "workflow"), "conversation_variables": []}
    assert with_kept_settings(current, current) == current


def test_edit_problems_keep_the_mode_the_version_roster_links_and_shared_skills() -> None:
    current = _helper_folder()
    current_app = _document(current[APP_FILE])
    _graph(current_app)["nodes"].append(_roster_step("roster-1", "agent-1"))
    current[APP_FILE] = dump_yaml(current_app)

    def edit(app: dict[str, object]) -> None:
        app["app"] = {"mode": "chat", "name": "Support"}
        app["version"] = 3
        nodes = _graph(app)["nodes"]
        _at(nodes[1], "data", "agent_binding")["agent_id"] = "agent-2"
        nodes.append(_roster_step("roster-2", "agent-3"))

    sent = _edited(current, edit)
    sent["agents/helper/workspace_skills/house-style/SKILL.md"] = (
        b"---\nname: house-style\ndescription: x\n---\nEdited\n"
    )
    sent["agents/helper/workspace_skills/new-shared/SKILL.md"] = _SKILL_MD

    assert edit_problems(current, sent) == [
        FolderProblem(APP_FILE, "app.mode must stay 'workflow', the mode of this app"),
        FolderProblem(APP_FILE, "version 3 cannot be saved here; keep the version export gave"),
        FolderProblem(
            APP_FILE,
            "step 'roster-1' can't be linked to a standalone Agent in the folder; a person links it on the canvas, "
            "or the step gets its own Agent (binding_type inline_agent)",
        ),
        FolderProblem(
            APP_FILE,
            "step 'roster-2' can't be linked to a standalone Agent in the folder; a person links it on the canvas, "
            "or the step gets its own Agent (binding_type inline_agent)",
        ),
        FolderProblem(
            "agents/helper/workspace_skills/house-style",
            "shared skills are read only here; change them with import.skill",
        ),
        FolderProblem(
            "agents/helper/workspace_skills/new-shared",
            "shared skills are read only here; change them with import.skill",
        ),
    ]


def test_dropping_a_shared_skill_and_keeping_everything_else_is_allowed() -> None:
    current = _helper_folder()
    sent = {path: data for path, data in current.items() if "/workspace_skills/" not in path}

    assert edit_problems(current, current) == []
    assert edit_problems(current, sent) == []


def test_changes_tell_apart_connections_by_target_handle_and_repeated_names() -> None:
    def two_edges(app: dict[str, object]) -> None:
        _graph(app)["edges"] = [
            {"source": "step-helper", "target": "step-helper", "sourceHandle": "source", "targetHandle": "a"},
            {"source": "step-helper", "target": "step-helper", "sourceHandle": "source", "targetHandle": "b"},
        ]

    def edit_first(app: dict[str, object]) -> None:
        _graph(app)["edges"][0]["zIndex"] = 3

    before = _edited(_helper_folder(), two_edges)

    assert folder_changes(before, _edited(before, edit_first)) == [
        FolderChange(ChangeKind.CHANGED, "connection Agent helper -> Agent helper")
    ]


def test_true_and_one_are_different_values() -> None:
    def flag(value: object) -> object:
        def edit(app: dict[str, object]) -> None:
            _at(_graph(app), "nodes", 0, "data")["retry"] = value

        return edit

    before = _edited(_helper_folder(), flag(1))

    assert folder_changes(before, _edited(before, flag(True))) == [
        FolderChange(ChangeKind.CHANGED, "step Agent helper")
    ]


def test_a_value_used_twice_is_written_so_the_package_reader_accepts_it() -> None:
    shared = {"x": 1.0, "y": 2.0}

    assert load_app_document({APP_FILE: dump_yaml({"a": shared, "b": shared})}) == {"a": shared, "b": shared}
