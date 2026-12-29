from copy import deepcopy
from dataclasses import replace

import pytest

from domain.app_folder.comparison import ChangeKind, FolderChange, folder_changes
from domain.app_folder.document import AppFolder, JsonMapping


def _folder(
    nodes: list[object],
    edges: list[object] | None = None,
    *,
    workflow: JsonMapping | None = None,
    name: str = "Support",
) -> AppFolder:
    return AppFolder(
        app={
            "app": {"mode": "workflow", "name": name},
            "workflow": {"graph": {"nodes": nodes, "edges": edges or []}, **(workflow or {})},
        },
        files={"agents/helper/files/guide.txt": b"30 days"},
    )


def _step(step_id: str, title: str, **data: object) -> dict[str, object]:
    return {"id": step_id, "data": {"type": "end", "title": title, **data}}


def test_steps_connections_settings_and_files_are_named_as_a_person_would() -> None:
    before = _folder([_step("a", "Answer")])
    after = _folder(
        [_step("a", "Refund"), _step("b", "Done")],
        [{"source": "a", "target": "b", "sourceHandle": "source"}],
        workflow={"environment_variables": [{"name": "region", "value": "eu"}]},
        name="Refunds",
    )
    after = replace(after, files={"agents/helper/files/faq.md": b"# FAQ"})

    assert folder_changes(before, after) == [
        FolderChange(ChangeKind.CHANGED, "step Refund"),
        FolderChange(ChangeKind.CHANGED, "app name"),
        FolderChange(ChangeKind.ADDED, "step Done"),
        FolderChange(ChangeKind.ADDED, "connection Refund -> Done"),
        FolderChange(ChangeKind.ADDED, "environment variable region"),
        FolderChange(ChangeKind.ADDED, "agents/helper/files/faq.md"),
        FolderChange(ChangeKind.REMOVED, "agents/helper/files/guide.txt"),
    ]


def test_a_standalone_agents_settings_are_named_one_by_one() -> None:
    def agent(prompt: str) -> AppFolder:
        return AppFolder(
            app={
                "app": {"mode": "agent"},
                "agent": {"package_ref": "agent_1"},
                "agent_packages": {"agent_1": {"soul": {"prompt": prompt, "model": "m"}}},
            },
            files={},
        )

    assert folder_changes(agent("Watch"), agent("Listen")) == [FolderChange(ChangeKind.CHANGED, "agent prompt")]


def test_steps_with_the_same_title_are_compared_by_id() -> None:
    before = _folder([_step("a", "Done"), _step("b", "Done")])
    after = _folder([_step("a", "Done"), _step("b", "Done", outputs=[])])

    assert folder_changes(before, after) == [FolderChange(ChangeKind.CHANGED, "step Done")]


def test_connections_are_told_apart_by_branch_and_target_handle() -> None:
    def edge(source_handle: str, target_handle: str, **more: object) -> dict[str, object]:
        return {
            "source": "a",
            "target": "a",
            "sourceHandle": source_handle,
            "targetHandle": target_handle,
            **more,
        }

    steps: list[object] = [_step("a", "Loop")]
    before = _folder(steps, [edge("source", "x"), edge("source", "y")])
    after = _folder(steps, [edge("source", "x", zIndex=3), edge("source", "y"), edge("true", "x")])

    assert folder_changes(before, after) == [
        FolderChange(ChangeKind.CHANGED, "connection Loop -> Loop"),
        FolderChange(ChangeKind.ADDED, "connection Loop -> Loop (true)"),
    ]


def test_true_and_one_are_different_values() -> None:
    assert folder_changes(_folder([_step("a", "A", retry=1)]), _folder([_step("a", "A", retry=True)])) == [
        FolderChange(ChangeKind.CHANGED, "step A")
    ]


@pytest.mark.parametrize(
    "unsaved",
    [{"dependencies": [{"type": "marketplace"}]}, {"viewport": {"x": 1}}],
    ids=["plugin list", "canvas view"],
)
def test_what_a_save_never_takes_is_no_change(unsaved: JsonMapping) -> None:
    before = _folder([_step("a", "A")])
    after = replace(before, app={**before.app, "dependencies": unsaved.get("dependencies", [])})
    after = after.with_graph({**after.graph, "viewport": unsaved.get("viewport")})

    assert folder_changes(before, after) == []


@pytest.mark.parametrize(
    "graph",
    [[], None, {"nodes": "x", "edges": 3}, {"nodes": [1, None, {"id": ["a"]}], "edges": ["e"]}],
)
def test_a_graph_of_any_shape_can_be_compared(graph: object) -> None:
    before = _folder([])
    after = replace(before, app={**deepcopy(dict(before.app)), "workflow": {"graph": graph}})

    assert folder_changes(after, after) == []
    folder_changes(before, after)
