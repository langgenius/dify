"""Exercise draft operations independently of model streaming and provider discovery."""

import pytest

from services.workflow_generation import fragment
from services.workflow_generation.editor import (
    DraftEditor,
    DraftGraph,
    DraftLink,
    DraftNode,
    DraftVariable,
    EditError,
    selector_type,
)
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
        (Op(kind="tool", id="a", inputs=[FragmentInput(name="other", value="x")]), "declared non-secret"),
        (Op(kind="update", id="s", node_type="start", config={"items": [{"secret": "x"}]}), "credentials"),
        (Op(kind="update", id="s", node_type="llm"), "type mismatch"),
        (Op(kind="bind_alias", id="a", target="missing"), "fresh"),
        (Op(kind="unlink", id="s", target="missing"), "missing connection"),
        (Op(kind="delete", id="missing"), "Unknown node"),
        (Op(kind="input", id="s", fields=[FragmentField(name="x", type="array[string]")]), "Start inputs must be new"),
        (Op(kind="replace_variable_reference", id="s", config={"old": "x", "new": []}), "two variable"),
        (Op(kind="replace_variable_reference", id="s", config={}), "Invalid node settings"),
    ],
)
# spec: workflow-point-and-talk/reject-invalid-edits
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
# spec: workflow-point-and-talk/reject-invalid-edits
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


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (Op(kind="bind_alias", id="sys", target="s"), "fresh alias"),
        (Op(kind="replace_variable_reference", id="a", config={"old": ["s", "x"]}), "old and new"),
        (Op(kind="replace_variable_reference", id="a", config={"old": ["s", "x"], "new": ["s", "x"]}), "distinct"),
    ],
)
# spec: workflow-point-and-talk/reject-invalid-edits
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


# spec: workflow-point-and-talk/add-loop-conversation-and-environment-variables
def test_add_variable_appends_loop_conversation_and_env_variables() -> None:
    """Append loop, conversation and non-secret env variables without overwriting existing ones."""
    initial = DraftGraph(
        nodes=[
            DraftNode(id="s", data={"type": "start", "variables": [{"variable": "q", "type": "string"}]}),
            DraftNode(
                id="loop",
                data={
                    "type": "loop",
                    "start_node_id": "loopstart",
                    "loop_count": 3,
                    "break_conditions": [],
                    "logical_operator": "and",
                    "loop_variables": [
                        {"id": "v0", "label": "existing", "var_type": "number", "value_type": "constant", "value": 1}
                    ],
                },
            ),
            DraftNode(id="loopstart", parent="loop", data={"type": "loop-start"}),
            DraftNode(id="ans", data={"type": "answer", "answer": "{{#sys.query#}}"}),
        ],
        links=[
            DraftLink(source="s", target="loop"),
            DraftLink(source="loop", target="ans"),
        ],
        environment_variables=[DraftVariable(id="e0", name="API_SECRET", value_type="secret")],
        conversation_variables=[DraftVariable(id="c0", name="history", value_type="array[string]")],
    )
    chat_editor = DraftEditor(
        initial,
        model={"name": "demo"},
        chat=True,
        available=[],
        tool=lambda _op: {"tool_parameters": {}, "paramSchemas": []},
        defaults=lambda _kind: {},
        schema=lambda _kind: None,
    )
    chat_editor.apply(
        [
            Op(
                kind="add_variable",
                id="loop",
                config={
                    "scope": "loop",
                    "name": "summary",
                    "value_type": "string",
                    "value_source": "variable",
                    "value": ["s", "q"],
                },
            ),
            Op(
                kind="add_variable",
                id="conversation",
                config={
                    "scope": "conversation",
                    "name": "turn_count",
                    "value_type": "number",
                    "value": 0,
                    "description": "Turns in conversation",
                },
            ),
            Op(
                kind="add_variable",
                id="env",
                config={
                    "scope": "environment",
                    "name": "MAX_RETRIES",
                    "value_type": "number",
                    "value": 3,
                    "description": "Retry budget",
                },
            ),
            Op(
                kind="node",
                id="inc",
                parent="loop",
                node_type="assigner",
                config={
                    "items": [
                        {
                            "variable_selector": ["conversation", "turn_count"],
                            "input_type": "constant",
                            "operation": "+=",
                            "value": 1,
                        }
                    ]
                },
            ),
            Op(kind="link", id="loop.start", target="inc"),
            Op(
                kind="update",
                id="ans",
                node_type="answer",
                config={"answer": "{{#loop.summary#}} / {{#env.MAX_RETRIES#}} / {{#conversation.turn_count#}}"},
            ),
        ]
    )
    assert not chat_editor.issues()
    loop_vars = chat_editor.nodes["loop"].data["loop_variables"]
    assert [v["label"] for v in loop_vars] == ["existing", "summary"]
    assert loop_vars[1]["value_type"] == "variable"
    assert loop_vars[1]["value"] == ["s", "q"]
    changes = chat_editor.changes(final=True)
    assert [(v.name, v.value_type, v.value) for v in changes.environment_variables] == [("MAX_RETRIES", "number", 3)]
    assert [(v.name, v.value_type, v.value) for v in changes.conversation_variables] == [("turn_count", "number", 0)]
    # A subsequent diff emits no duplicate variables.
    again = chat_editor.changes(final=True)
    assert again.environment_variables == []
    assert again.conversation_variables == []


@pytest.mark.parametrize(
    ("chat", "operation", "message"),
    [
        (
            False,
            Op(kind="add_variable", id="env", config={"scope": "environment", "name": "TOKEN", "value_type": "secret"}),
            "secret",
        ),
        (
            False,
            Op(kind="add_variable", id="env", config={"scope": "environment", "name": "MODEL", "value_type": "llm"}),
            "string and number",
        ),
        (
            False,
            Op(
                kind="add_variable",
                id="env",
                config={"scope": "environment", "name": "API_SECRET", "value_type": "string", "value": "x"},
            ),
            "already exists",
        ),
        (
            False,
            Op(
                kind="add_variable",
                id="env",
                config={"scope": "environment", "name": "COUNT", "value_type": "number", "value": True},
            ),
            "Initial value",
        ),
        (
            False,
            Op(
                kind="add_variable",
                id="conversation",
                config={"scope": "conversation", "name": "topic", "value_type": "string", "value": ""},
            ),
            "Chatflow",
        ),
        (
            True,
            Op(
                kind="add_variable",
                id="s",
                config={"scope": "loop", "name": "count", "value_type": "number", "value": 0},
            ),
            "loop container",
        ),
    ],
)
# spec: workflow-point-and-talk/add-loop-conversation-and-environment-variables
def test_add_variable_rejects_disallowed_scopes_types_and_duplicates(chat: bool, operation: Op, message: str) -> None:
    """Reject secret/LLM env vars, workflow conversation vars, duplicates and wrong targets."""
    graph = DraftGraph(
        nodes=[DraftNode(id="s", data={"type": "start", "variables": []})],
        links=[],
        environment_variables=[DraftVariable(id="e0", name="API_SECRET", value_type="secret")],
    )
    draft_editor = DraftEditor(
        graph,
        model={"name": "demo"},
        chat=chat,
        available=[],
        tool=lambda _op: {"tool_parameters": {}, "paramSchemas": []},
        defaults=lambda _kind: {},
        schema=lambda _kind: None,
    )
    with pytest.raises(EditError, match=message):
        draft_editor.apply([operation])
    assert list(draft_editor.environment_variables) == ["API_SECRET"]
    assert not draft_editor.conversation_variables


def _iterate(selector: list[str]) -> list[Op]:
    return [
        Op(
            kind="node",
            id="it",
            node_type="iteration",
            config={"iterator_selector": selector, "output_selector": ["child", "text"]},
        ),
        Op(kind="llm", id="child", parent="it", prompt="{{#it.item#}}"),
        Op(kind="link", id="it", handle="start", target="child"),
        Op(kind="link", id="source", target="it"),
        Op(kind="end", id="out", inputs=[FragmentInput(name="result", source="it", output="output")]),
        Op(kind="link", id="it", target="out"),
    ]


_ARRAY_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": ["array", "null"], "items": {"type": "string"}}, "name": {"type": "string"}},
}


def _editor_with_source(data: dict[str, object], outputs: list[str] | None = None) -> DraftEditor:
    nodes = [DraftNode(id="source", data=data, outputs=outputs or [])]
    links = []
    if data["type"] != "start":
        nodes.append(DraftNode(id="s", data={"type": "start"}))
        links.append(DraftLink(source="s", target="source"))
    return DraftEditor(
        DraftGraph(nodes=nodes, links=links),
        chat=False,
        model={},
        available=[],
        defaults=lambda _: {},
        schema=lambda _: None,
        tool=lambda _: {},
    )


@pytest.mark.parametrize(
    ("data", "selector", "expected"),
    [
        ({"type": "start", "variables": [{"variable": "docs", "type": "file-list"}]}, ["docs"], "array[file]"),
        (
            {"type": "llm", "structured_output_enabled": True, "structured_output": {"schema": _ARRAY_SCHEMA}},
            ["structured_output", "items"],
            "array[string]",
        ),
        ({"type": "tool", "output_schema": _ARRAY_SCHEMA}, ["items"], "array[string]"),
        (
            {"type": "tool", "output_schema": {"properties": {"data": _ARRAY_SCHEMA}}},
            ["data", "items"],
            "array[string]",
        ),
        ({"type": "document-extractor", "is_array_file": True}, ["text"], "array[string]"),
    ],
)
# spec: workflow-point-and-talk/map-results-inside-an-iteration
def test_iteration_accepts_declared_arrays(data: dict[str, object], selector: list[str], expected: str) -> None:
    editor = _editor_with_source(data)
    editor.apply(_iterate(["source", *selector]))
    assert editor.issues() == []
    assert editor.nodes[editor.resolve("it")].data["iterator_input_type"] == expected


@pytest.mark.parametrize(
    ("data", "selector"),
    [
        ({"type": "start", "variables": [{"variable": "doc", "type": "file"}]}, ["doc"]),
        (
            {"type": "llm", "structured_output_enabled": True, "structured_output": {"schema": _ARRAY_SCHEMA}},
            ["structured_output", "name"],
        ),
        ({"type": "tool", "output_schema": _ARRAY_SCHEMA}, ["name"]),
        ({"type": "document-extractor", "is_array_file": False}, ["text"]),
        ({"type": "document-extractor"}, ["text"]),
    ],
)
# spec: workflow-point-and-talk/map-results-inside-an-iteration
def test_iteration_still_rejects_declared_scalars(data: dict[str, object], selector: list[str]) -> None:
    editor = _editor_with_source(data)
    editor.apply(_iterate(["source", *selector]))
    assert "iterator input must be an array" in str(editor.issues())


@pytest.mark.parametrize(
    ("source", "selector", "is_array_file", "output_type"),
    [
        (
            {"type": "start", "variables": [{"variable": "docs", "type": "file-list"}]},
            ["source", "docs"],
            True,
            "array[string]",
        ),
        ({"type": "start", "variables": [{"variable": "doc", "type": "file"}]}, ["source", "doc"], False, "string"),
        ({"type": "list-operator"}, ["source", "result"], True, "array[string]"),
        ({"type": "start"}, ["sys", "files"], True, "array[string]"),
    ],
)
# spec: workflow-point-and-talk/map-results-inside-an-iteration
def test_document_extractor_follows_its_input_type(
    source: dict[str, object], selector: list[str], is_array_file: bool, output_type: str
) -> None:
    """A new extractor returns one text per file for file lists, as the canvas panel does."""
    editor = _editor_with_source(source)
    editor.apply(
        [
            Op(
                kind="node",
                id="extract",
                node_type="document-extractor",
                config={"variable_selector": selector},
            ),
            Op(kind="link", id="source", target="extract"),
        ]
    )
    node = editor.nodes[editor.resolve("extract")]
    assert node.data["is_array_file"] is is_array_file
    assert selector_type(node, [node.id, "text"]) == output_type


@pytest.mark.parametrize(
    ("data", "outputs", "output"),
    [
        ({"type": "http-request", "error_strategy": "default-value"}, [], "error_message"),
        ({"type": "http-request", "error_strategy": "default-value"}, [], "error_type"),
        ({"type": "llm"}, [], "usage"),
        ({"type": "llm"}, [], "reasoning_content"),
        ({"type": "tool", "output_schema": _ARRAY_SCHEMA}, [], "name"),
        ({"type": "tool"}, ["text", "answer"], "answer"),
    ],
)
# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_bind_runtime_outputs(data: dict[str, object], outputs: list[str], output: str) -> None:
    editor = _editor_with_source(data, outputs)
    editor.apply(
        [
            Op(kind="end", id="out", inputs=[FragmentInput(name="result", source="source", output=output)]),
            Op(kind="link", id="source", target="out"),
        ]
    )
    assert editor.issues() == []


# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_error_outputs_require_error_handling() -> None:
    editor = _editor_with_source({"type": "http-request"})
    editor.apply(
        [
            Op(kind="end", id="out", inputs=[FragmentInput(name="result", source="source", output="error_message")]),
            Op(kind="link", id="source", target="out"),
        ]
    )
    assert "unknown output source.error_message" in str(editor.issues())


# spec: workflow-point-and-talk/edit-and-validate-a-private-draft
def test_fail_branch_exposes_error_outputs() -> None:
    editor = _editor_with_source({"type": "http-request", "error_strategy": "fail-branch"})
    editor.apply(
        [
            Op(kind="end", id="out", inputs=[FragmentInput(name="result", source="source", output="error_message")]),
            Op(kind="link", id="source", handle="fail-branch", target="out"),
        ]
    )
    assert editor.issues() == []
