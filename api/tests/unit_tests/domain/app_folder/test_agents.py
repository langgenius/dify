from domain.app_folder.agents import (
    Settings,
    unconnected_agent_settings,
    with_new_cli_tool_ids,
    with_saved_agent_parts,
    with_saved_cli_tool_ids,
)
from domain.app_folder.document import AppFolder, JsonMapping


def _folder(users: dict[str, str], packages: JsonMapping, files: dict[str, bytes] | None = None) -> AppFolder:
    nodes = [
        {
            "id": step_id,
            "data": {
                "type": "agent",
                "version": "2",
                "agent_node_kind": "dify_agent",
                "agent_binding": {"package_ref": ref},
            },
        }
        for step_id, ref in users.items()
    ]
    return AppFolder(
        app={"app": {"mode": "workflow"}, "workflow": {"graph": {"nodes": nodes}}, "agent_packages": packages},
        files=files or {},
    )


def _restored(saved: Settings, sent: Settings) -> Settings:
    return {"account": saved.get("account"), **sent}


def test_a_renamed_agent_keeps_its_hidden_settings_and_shared_skills() -> None:
    saved = _folder(
        {"a": "helper"},
        {"helper": {"soul": {"account": "acc-1"}, "workspace_skills": [{"name": "style"}]}},
        {"agents/helper/workspace_skills/style/SKILL.md": b"Style"},
    )
    sent = _folder({"a": "desk"}, {"desk": {"soul": {"prompt": "Help"}}})

    completed = with_saved_agent_parts(sent, saved, _restored)

    assert completed.agent_packages == {
        "desk": {"soul": {"account": "acc-1", "prompt": "Help"}, "workspace_skills": [{"name": "style"}]}
    }
    assert completed.files == {"agents/desk/workspace_skills/style/SKILL.md": b"Style"}


def test_an_agent_made_of_two_saved_ones_gets_nothing_private() -> None:
    saved = _folder({"a": "one", "b": "two"}, {"one": {"soul": {"account": "1"}}, "two": {"soul": {"account": "2"}}})
    sent = _folder({"a": "one", "b": "one"}, {"one": {"soul": {}}})

    completed = with_saved_agent_parts(sent, saved, _restored)

    assert completed.agent_packages == {"one": {"soul": {"account": None}}}
    assert unconnected_agent_settings(sent, saved, lambda saved_settings, _sent: list(saved_settings)) == {}


def _tools(*tools: JsonMapping) -> Settings:
    return {"tools": {"cli_tools": list(tools)}}


def test_a_tool_sent_without_its_id_takes_the_one_saved_under_its_name() -> None:
    saved = _tools({"id": "t-1", "name": "search"}, {"id": "t-2", "name": "twice"}, {"id": "t-3", "name": "twice"})

    named = with_saved_cli_tool_ids(_tools({"name": "search"}, {"name": "twice"}), saved)

    assert named == _tools({"id": "t-1", "name": "search"}, {"name": "twice"})
    assert with_new_cli_tool_ids(named, saved, ["new"]) == _tools(
        {"id": "t-1", "name": "search"}, {"id": "new", "name": "twice"}
    )


def test_a_tool_saved_without_an_id_is_left_alone() -> None:
    saved = _tools({"name": "old"})

    assert with_new_cli_tool_ids(saved, saved, ["new"]) == saved
