from __future__ import annotations

import pytest

from services.workflow_generation.editor import DraftEditor, DraftGraph, DraftNode, EditError
from services.workflow_generation.fragment import (
    FragmentOperation,
    _authoring_model,
    _read_guide,
    describe_node_type,
)
from services.workflow_generation.vocabulary import OperationKind


def _make_editor(*, chat: bool = False) -> DraftEditor:
    start_node = DraftNode(
        id="start-1",
        data={
            "type": "start",
            "title": "User Input",
            "desc": "",
            "variables": [
                {"variable": "task", "label": "Task", "type": "text-input", "required": True},
            ],
        },
    )
    available = [
        "start",
        "agent-loop",
        "agent-loop-end",
        "intent-executor",
        "llm",
        "if-else",
        "human-input-v2",
        "answer" if chat else "end",
    ]
    graph = DraftGraph(
        nodes=[start_node],
        links=[],
    )
    return DraftEditor(
        graph,
        chat=chat,
        available=available,
        model={"provider": "langgenius/deepseek/deepseek", "name": "deepseek-v4-flash", "mode": "chat"},
        defaults=lambda _kind: {},
        schema=lambda kind: _authoring_model(kind)[1],
        tool=lambda _op: {},
    )


def test_agent_loop_guide_and_node_schemas_are_exposed_to_point_and_talk() -> None:
    guide = _read_guide("/workflow/agent-loop.md")
    assert "agent-loop" in guide
    assert "intent-executor" in guide
    assert "agent-loop-end" in guide

    loop_desc = describe_node_type("agent-loop")
    assert "error" not in loop_desc
    assert "system_prompt" in loop_desc["schema"]["properties"]
    assert "sandbox" in loop_desc["schema"]["properties"]

    exec_desc = describe_node_type("intent-executor")
    assert "error" not in exec_desc
    assert "execution_mode" in exec_desc["schema"]["properties"]


def test_draft_editor_creates_valid_agent_loop_react_graph_with_zero_issues() -> None:
    editor = _make_editor(chat=False)

    editor.apply(
        [
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="agent-loop",
                id="agent",
                title="Research Agent",
                config={
                    "system_prompt": "Solve tasks using sandbox tools.",
                    "max_steps": 10,
                },
            ),
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="llm",
                id="agent_llm",
                parent="agent",
                title="Agent LLM",
                config={
                    "prompt_template": [{"role": "user", "text": "{{#start-1.task#}}"}],
                },
            ),
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="if-else",
                id="check_tools",
                parent="agent",
                title="Has Tool Calls?",
                config={
                    "cases": [
                        {
                            "case_id": "has_tools",
                            "logical_operator": "and",
                            "conditions": [
                                {
                                    "id": "c1",
                                    "variable_selector": ["agent_llm", "has_tool_calls"],
                                    "comparison_operator": "is",
                                    "varType": "boolean",
                                    "value": True,
                                }
                            ],
                        }
                    ]
                },
            ),
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="intent-executor",
                id="exec_tools",
                parent="agent",
                title="Execute Tools",
            ),
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="agent-loop-end",
                id="exit_agent",
                parent="agent",
                title="Exit Agent Loop",
            ),
            FragmentOperation(
                kind=OperationKind.NODE,
                node_type="end",
                id="final_end",
                title="Output",
                config={
                    "outputs": [
                        {"variable": "answer", "value_selector": ["agent", "text"]},
                    ]
                },
            ),
            FragmentOperation(kind=OperationKind.LINK, id="start-1", target="agent"),
            FragmentOperation(kind=OperationKind.LINK, id="agent.start", target="agent_llm"),
            FragmentOperation(kind=OperationKind.LINK, id="agent_llm", target="check_tools"),
            FragmentOperation(kind=OperationKind.LINK, id="check_tools", handle="has_tools", target="exec_tools"),
            FragmentOperation(kind=OperationKind.LINK, id="check_tools", handle="false", target="exit_agent"),
            FragmentOperation(kind=OperationKind.LINK, id="agent", target="final_end"),
        ]
    )

    assert editor.issues() == []
    changes = editor.changes(final=True)
    types_created = {node.data["type"] for node in changes.nodes}
    assert types_created == {
        "agent-loop",
        "agent-loop-start",
        "llm",
        "if-else",
        "intent-executor",
        "agent-loop-end",
        "end",
    }
    llm_node = next(node for node in changes.nodes if node.data["type"] == "llm")
    assert llm_node.data["use_loop_context"] is True
    assert llm_node.data["use_loop_tools"] is True


def test_draft_editor_enforces_agent_loop_end_parent_invariant() -> None:
    editor = _make_editor(chat=False)

    with pytest.raises(EditError, match="agent-loop parent"):
        editor.apply(
            [
                FragmentOperation(
                    kind=OperationKind.NODE,
                    node_type="agent-loop-end",
                    id="bad_end",
                    title="Invalid Exit",
                )
            ]
        )
