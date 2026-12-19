"""Exercise draft operations independently of model streaming and provider discovery."""

import pytest

from services.workflow_generation import fragment
from services.workflow_generation.editor import DraftEditor, DraftGraph, DraftNode, EditError
from services.workflow_generation.fragment import FragmentField, FragmentInput
from services.workflow_generation.fragment import FragmentOperation as Op


@pytest.fixture
def editor() -> DraftEditor:
    """Start with an empty Workflow and a tool accepting one required query."""
    return DraftEditor(
        DraftGraph(nodes=[DraftNode(id="s", data={"type": "start"})], links=[]),
        chat=False,
        model={},
        available=[],
        defaults=lambda _: {},
        schema=lambda _: None,
        tool=lambda _: {
            "tool_parameters": {"query": None},
            "paramSchemas": [{"name": "query", "required": True, "form": "llm"}],
        },
    )


# spec: workflow-point-and-talk/reject-invalid-edits
@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (Op(kind="node", node_type="start", id="a"), "Reuse"),
        (Op(kind="node", node_type="loop-start", id="a"), "Unavailable"),
        (Op(kind="node", node_type="loop-end", id="a"), "loop parent"),
        (Op(kind="node", node_type="llm", id="a", parent="s"), "Invalid container"),
        (Op(kind="llm", id="sys"), "reserved"),
        (Op(kind="answer", id="a"), "Incompatible"),
        (Op(kind="end", id="a"), "requires a binding"),
        (Op(kind="code", id="a", inputs=[FragmentInput(name="x", value="literal")]), "variable bindings"),
        (Op(kind="llm", id="a", inputs=[FragmentInput(name="x", value="literal", source="s")]), "either"),
        (Op(kind="llm", id="a", inputs=[FragmentInput(name="x", source="s", output="x..y")]), "source=node"),
        (Op(kind="llm", id="a", fields=[FragmentField(name="x", type="object")]), "scalar"),
        (Op(kind="llm", id="a", fields=[FragmentField(name="__proto__", type="string")]), "reserved"),
        (Op(kind="llm", id="a", prompt="{{unknown}}"), "declared input"),
        (Op(kind="llm", id="a", prompt="{{#unfinished"), "Malformed"),
        (Op(kind="llm", id="a", config={"model": "bad"}), "model selection"),
        (Op(kind="tool", id="a", inputs=[FragmentInput(name="other", value="x")]), "declared string"),
        (Op(kind="update", id="s", node_type="start", config={"items": [{"secret": "x"}]}), "credentials"),
        (Op(kind="update", id="s", node_type="llm"), "type mismatch"),
        (Op(kind="bind_alias", id="a", target="missing"), "fresh"),
        (Op(kind="unlink", id="s", target="missing"), "missing connection"),
        (Op(kind="delete", id="missing"), "Unknown node"),
        (Op(kind="input", id="s", fields=[FragmentField(name="x", type="number")]), "new string"),
        (Op(kind="replace_variable_reference", id="s", config={"old": "x", "new": []}), "two variable"),
        (Op(kind="replace_variable_reference", id="s", config={}), "Invalid node settings"),
    ],
)
def test_invalid_group_rolls_back_placement_and_node(editor: DraftEditor, operation: Op, message: str) -> None:
    """A rejected second operation must leave no trace of an earlier successful creation."""
    with pytest.raises(EditError, match=message):
        editor.apply([Op(kind="llm", id="first"), operation])
    assert editor.resolve("first") == "first"
    assert set(editor.nodes) == {"s"}
    assert not editor.changes(final=True).placements


# spec: workflow-point-and-talk/map-results-inside-an-iteration
def test_iteration_infers_both_types_and_rejects_scalar_input(editor: DraftEditor) -> None:
    """The iteration collects scalar child outputs into an array and requires an array source."""
    editor.apply(
        [
            Op(kind="input", id="s", fields=[FragmentField(name="query", type="string")]),
            Op(
                kind="code",
                id="split",
                inputs=[FragmentInput(name="q", source="s", output="query")],
                fields=[FragmentField(name="words", type="array[string]")],
            ),
            Op(kind="node", id="it", node_type="iteration"),
            Op(kind="llm", id="translate", prompt="{{#it.item#}}"),
            Op(kind="link", id="s", target="split"),
            Op(kind="link", id="split", target="it"),
            Op(kind="link", id="it", handle="start", target="translate"),
            Op(kind="end", id="out", inputs=[FragmentInput(name="translations", source="it", output="output")]),
            Op(kind="link", id="it", target="out"),
        ]
    )
    assert "supply both iteration selectors" in str(editor.issues())
    editor.apply(
        [
            Op(
                kind="update",
                id="it",
                node_type="iteration",
                title="Translate",
                config={"iterator_selector": ["s", "query"], "output_selector": ["translate", "text"]},
            )
        ]
    )
    assert "iterator input must be an array" in str(editor.issues())
    editor.apply([Op(kind="update", id="it", node_type="iteration", config={"iterator_selector": ["split", "words"]})])
    data = editor.nodes[editor.resolve("it")].data
    assert data["iterator_input_type"] == data["output_type"] == "array[string]"
    assert data["title"] == "Translate"
    assert not editor.issues()


# spec: workflow-point-and-talk/insert-a-guard-on-an-existing-path
def test_guard_requires_distinct_success_path_and_no_bypass(editor: DraftEditor) -> None:
    """A failure branch must be exclusive, and its predecessor cannot skip the guard."""
    editor.apply(
        [
            Op(kind="node", id="guard", node_type="if-else", config={"cases": [{"case_id": "yes"}]}),
            Op(kind="fail", id="reject", prompt="Invalid input"),
            Op(kind="llm", id="ok"),
            Op(kind="link", id="s", target="guard"),
            Op(kind="link", id="guard", handle="false", target="reject"),
            Op(kind="link", id="guard", handle="false", target="ok"),
            Op(kind="link", id="s", target="ok"),
        ]
    )
    issues = str(editor.issues())
    assert "separate success branch" in issues
    assert "also reaches success" in issues
    assert "bypasses the decision" in issues
    editor.apply(
        [
            Op(kind="unlink", id="s", target="ok"),
            Op(kind="unlink", id="guard", handle="false", target="ok"),
            Op(kind="link", id="guard", handle="yes", target="ok"),
        ]
    )
    assert not editor.issues()
    editor.apply([Op(kind="link", id="reject", target="ok")])
    assert "Invalid route" in str(editor.issues())
    assert not editor.changes(final=False).links


# spec: workflow-point-and-talk/repair-a-branch-inside-a-loop
def test_collect_tool_text_through_loop_without_rewriting_append(editor: DraftEditor) -> None:
    """Moving a tool into a loop reroutes external reads only through a matching append."""
    editor.apply(
        [
            Op(
                kind="node",
                id="loop",
                node_type="loop",
                config={"loop_variables": [{"label": "texts", "var_type": "array[string]"}]},
            ),
            Op(kind="tool", id="search", inputs=[FragmentInput(name="query", value="weather")]),
            Op(kind="llm", id="summary", prompt="{{#search.text#}}"),
            Op(
                kind="node",
                id="save",
                parent="loop",
                node_type="assigner",
                config={
                    "items": [
                        {
                            "operation": "append",
                            "input_type": "variable",
                            "value": ["search", "text"],
                            "variable_selector": ["loop", "texts"],
                        }
                    ]
                },
            ),
            Op(kind="link", id="s", target="loop"),
            Op(kind="link", id="loop", target="summary"),
            Op(kind="move_to_container", id="search", parent="loop"),
        ]
    )
    with pytest.raises(EditError, match="matching loop append"):
        editor.apply([Op(kind="link", id="loop.start", target="search", config={"collect_via": "summary"})])
    editor.apply(
        [
            Op(kind="link", id="loop.start", target="search", config={"collect_via": "save"}),
            Op(kind="link", id="search", target="save"),
        ]
    )
    assert not editor.issues()
    assert editor.inspect("summary")["node"]["references"] == [[editor.resolve("loop"), "texts"]]
    assert editor.find("search", "text")["matches"] == [
        {"consumer": editor.resolve("save"), "selector": [editor.resolve("search"), "text"]}
    ]
    with pytest.raises(EditError, match="isolated root"):
        editor.apply([Op(kind="move_to_container", id="summary", parent="loop")])
    editor.apply(
        [
            Op(
                kind="update",
                id="loop",
                node_type="loop",
                config={"loop_variables": [{"label": "texts", "var_type": "array[number]"}]},
            )
        ]
    )
    assert "cannot append string to array[number]" in str(editor.issues())


# spec: workflow-point-and-talk/check-references-at-completion
def test_replace_read_preserves_assignment_destination(editor: DraftEditor) -> None:
    """A replacement never changes the write target, even when it equals the old read."""
    editor.apply(
        [
            Op(
                kind="node",
                id="save",
                node_type="assigner",
                config={
                    "items": [
                        {
                            "variable_selector": ["conversation", "x"],
                            "input_type": "variable",
                            "value": ["conversation", "x"],
                        }
                    ]
                },
            ),
        ]
    )
    replace = Op(
        kind="replace_variable_reference", id="save", config={"old": ["conversation", "x"], "new": ["sys", "query"]}
    )
    editor.apply([replace])
    item = editor.nodes[editor.resolve("save")].data["items"][0]
    assert item["variable_selector"] == ["conversation", "x"]
    assert item["value"] == ["sys", "query"]
    assert "sys.query requires Chatflow" in str(editor.issues())
    with pytest.raises(EditError, match="does not read"):
        editor.apply([replace])


# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_partial_edits_keep_model_settings_and_publish_only_after_cycle_repair(editor: DraftEditor) -> None:
    """Unresolved edges and cycles must not advance the published graph."""
    editor.apply([Op(kind="link", id="s", target="a")])
    assert "Unknown node or alias" in str(editor.issues())
    assert not editor.changes(final=False).links
    editor.apply(
        [
            Op(
                kind="llm",
                id="a",
                prompt="Read {{q}} and {{#s.query#}}",
                inputs=[
                    FragmentInput(name="q", value="instructions"),
                    FragmentInput(name="text", source="s", output="query"),
                ],
                config={"model": {"name": "demo", "completion_params": {"temperature": 0.5}}},
            ),
            Op(kind="llm", id="b"),
            Op(kind="link", id="a", target="b"),
            Op(kind="link", id="b", target="a"),
        ]
    )
    assert not editor.changes(final=False).nodes
    editor.apply(
        [
            Op(kind="input", id="s", fields=[FragmentField(name="query", type="string")]),
            Op(kind="unlink", id="b", target="a"),
            Op(kind="move", id="b", target="a", dx=300),
            Op(kind="update", id="a", node_type="llm", config={"model": {"completion_params": {"temperature": 0}}}),
        ]
    )
    assert not editor.issues()
    changes = editor.changes(final=False)
    assert len(changes.links) == 2
    assert changes.placements[-1].target == editor.resolve("a")
    data = editor.nodes[editor.resolve("a")].data
    assert data["prompt_template"][0]["text"] == "Read instructions and {{#s.query#}}"
    assert data["model"] == {"name": "demo", "completion_params": {"temperature": 0}}
    editor.apply([Op(kind="delete", id="b"), Op(kind="delete", id="b"), Op(kind="unlink", id="a", target="b")])
    assert editor.changes(final=True).removed == [editor.resolve("b")]


# spec: workflow-point-and-talk/reject-invalid-edits
@pytest.mark.parametrize(
    ("operation", "diagnostic"),
    [
        (
            Op(kind="node", id="a", node_type="question-classifier", config={"classes": [{"id": "x"}, {"id": "x"}]}),
            "duplicate branch",
        ),
        (Op(kind="node", id="a", node_type="loop", config={"loop_count": 0}), "bounded loop"),
        (Op(kind="node", id="a", node_type="loop", config={"start_node_id": "bad"}), "Invalid automatic entry"),
        (Op(kind="node", id="a", node_type="assigner", config={"items": [{}]}), "writable"),
        (Op(kind="node", id="a", node_type="end"), "bind at least one"),
        (Op(kind="node", id="a", node_type="trigger-webhook"), "cannot coexist"),
        (Op(kind="node", id="a", node_type="if-else", config={"cases": [None]}), "Malformed node configuration"),
        (Op(kind="tool", id="a"), "missing tool input query"),
    ],
)
def test_incomplete_nodes_get_completion_feedback(editor: DraftEditor, operation: Op, diagnostic: str) -> None:
    """Allow a partial node to land in the draft and describe the repair at completion."""
    editor.apply([operation])
    assert diagnostic in str(editor.issues())


# spec: workflow-point-and-talk/reject-invalid-edits
def test_schema_diagnostic_does_not_disclose_literal_settings(editor: DraftEditor) -> None:
    """The native LLM schema reports a missing model without returning the prompt."""
    editor.schema = lambda kind: fragment._authoring_model(kind)[1]
    editor.apply([Op(kind="llm", id="a", prompt="private prompt")])
    diagnostics = str(editor.issues())
    assert "Use update" in diagnostics
    assert "private prompt" not in diagnostics


# spec: workflow-point-and-talk/reject-invalid-edits
@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (Op(kind="bind_alias", id="sys", target="s"), "fresh alias"),
        (Op(kind="replace_variable_reference", id="a", config={"old": ["s", "x"]}), "old and new"),
        (Op(kind="replace_variable_reference", id="a", config={"old": ["s", "x"], "new": ["s", "x"]}), "distinct"),
    ],
)
def test_invalid_repair_operations_fail_before_application(operation: Op, message: str) -> None:
    """Reject ambiguous repairs before applying them to either draft representation."""
    with pytest.raises(fragment.FragmentError, match=message):
        fragment._resolve_plan(fragment.FragmentPlan(operations=[operation]), {})


# spec: workflow-point-and-talk/check-references-at-completion
def test_reply_update_must_remove_deleted_selector() -> None:
    """Changing surrounding prose alone does not repair a dangling answer token."""
    nodes: dict[str, fragment._SnapshotNode] = {
        "a": {"type": "llm"},
        "reply": {"type": "answer", "references": [["a", "text"]]},
    }
    deletion = Op(kind="delete", id="a")
    update = Op(kind="update", id="reply", node_type="answer", config={"answer": "Result: {{#a.text#}}"})
    assert "Unresolved reference" in fragment._completion_issue(nodes, [], [deletion, update])
    update.config["answer"] = "Result: {{#sys.query#}}"
    assert not fragment._completion_issue(nodes, [], [deletion, update])
