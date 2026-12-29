from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml
from sqlalchemy.orm import Session

from models import AppMode
from services.workflow.graph_check import IssueCode, IssueSeverity, check_graph, credential_check
from services.workflow_service import WorkflowService


def _node(node_id: str, data: dict[str, object]) -> dict[str, object]:
    return {"id": node_id, "data": data}


START = _node("start", {"type": "start", "title": "Start", "variables": []})
END = _node("end", {"type": "end", "title": "End", "outputs": []})


def _human_input_v2(**overrides: object) -> dict[str, object]:
    return _node(
        "approval",
        {
            "type": "human-input",
            "version": "2",
            "title": "Approval",
            "recipients_spec": [{"type": "initiator"}],
            "message_template": {"subject": "Review", "body": "Review {{#url#}}"},
            "debug_mode": {"enabled": False, "channels": []},
            "form_content": "Please approve",
            "inputs": [],
            "user_actions": [{"id": "approve", "title": "Approve"}],
            **overrides,
        },
    )


@pytest.mark.parametrize(
    ("overrides", "loc"),
    [
        ({"recipients_spec": []}, ("recipients_spec",)),
        ({"message_template": {"subject": "Review"}}, ("message_template", "body")),
        ({"message_template": {"body": "{{#url#}}"}}, ("message_template", "subject")),
        ({"message_template": {"subject": " ", "body": "{{#url#}}"}}, ("message_template", "subject")),
        ({"message_template": {"subject": "Review", "body": " "}}, ("message_template", "body")),
        ({"message_template": {"subject": "Review", "body": "Review"}}, ("message_template", "body")),
        (
            {"message_template": {"subject": "Review", "body": "{{#url#}} {{#url#}}"}},
            ("message_template", "body"),
        ),
        ({"debug_mode": {"enabled": True, "channels": []}}, ("debug_mode", "channels")),
        ({"debug_mode": "invalid"}, ("debug_mode",)),
    ],
)
def test_human_input_v2_errors_locate_the_invalid_field(overrides: dict[str, object], loc: tuple[str, ...]) -> None:
    issues = check_graph({"nodes": [_human_input_v2(**overrides)], "edges": []}, mode=AppMode.WORKFLOW)
    errors = [issue for issue in issues if issue.code.severity is IssueSeverity.ERROR]
    assert [(issue.code, issue.loc) for issue in errors] == [
        (IssueCode.NODE_DATA_INVALID, ("nodes", "approval", "data", *loc))
    ]


def test_human_input_v2_reports_each_missing_field() -> None:
    node = _node("approval", {"type": "human-input", "version": "2", "title": "Approval"})
    issues = check_graph({"nodes": [node], "edges": []}, mode=AppMode.WORKFLOW)
    assert {issue.loc for issue in issues if issue.code is IssueCode.NODE_DATA_INVALID} == {
        ("nodes", "approval", "data", field) for field in ("recipients_spec", "message_template", "debug_mode")
    }


@pytest.mark.parametrize("version", ["1", "2"])
def test_human_input_check_accepts_each_versions_own_configuration(version: str) -> None:
    node = (
        _human_input_v2()
        if version == "2"
        else _node("approval", {"type": "human-input", "version": "1", "title": "Approval"})
    )
    issues = check_graph({"nodes": [node], "edges": []}, mode=AppMode.WORKFLOW)
    assert not [issue for issue in issues if issue.code.severity is IssueSeverity.ERROR]


def _template(selector: list[str]) -> dict[str, object]:
    return _node(
        "t",
        {
            "type": "template-transform",
            "title": "T",
            "template": "{{ x }}",
            "variables": [{"variable": "x", "value_selector": selector}],
        },
    )


def _codes(graph: Mapping[str, object], mode: AppMode = AppMode.WORKFLOW) -> list[IssueCode]:
    return [issue.code for issue in check_graph(graph, mode=mode)]


def test_clean_graph_has_no_issues() -> None:
    graph = {
        "nodes": [START, END],
        "edges": [{"id": "e", "source": "start", "target": "end", "sourceHandle": "source"}],
    }
    assert _codes(graph) == []


def test_graph_without_nodes() -> None:
    assert _codes({"edges": []}) == [IssueCode.GRAPH_INVALID]
    assert _codes({"nodes": "x"}) == [IssueCode.GRAPH_INVALID]


@pytest.mark.parametrize(
    ("graph", "loc"),
    [
        ({"nodes": [{"id": "a", "data": None}], "edges": []}, ("nodes", "a", "data")),
        ({"nodes": [{"id": "a", "data": [1]}], "edges": []}, ("nodes", "a", "data")),
        ({"nodes": [{"id": "a"}], "edges": []}, ("nodes", "a", "data")),
        ({"nodes": [5], "edges": []}, ("nodes", 0)),
        ({"nodes": [START, None], "edges": []}, ("nodes", 1)),
        ({"nodes": [{"data": {"type": "start"}}], "edges": []}, ("nodes", 0, "id")),
        ({"nodes": [{"id": {"x": 1}, "data": {"type": "start"}}], "edges": []}, ("nodes", 0, "id")),
        ({"nodes": [{"id": "", "data": {"type": "start"}}], "edges": []}, ("nodes", 0, "id")),
        ({"nodes": [START, START], "edges": []}, ("nodes", 1, "id")),
        ({"nodes": [START, {"id": "start", "data": None}], "edges": []}, ("nodes", 1, "id")),
        ({"nodes": [START, {"id": "start", "type": "custom-note", "data": {}}], "edges": []}, ("nodes", 1, "id")),
        ({"nodes": [START], "edges": 5}, ("edges",)),
        ({"nodes": [START], "edges": "start->end"}, ("edges",)),
        ({"nodes": [START], "edges": [{"source": "start", "target": "end"}, 7]}, ("edges", 1)),
    ],
)
def test_malformed_shapes_are_graph_issues_not_errors(
    sqlite_session: Session, graph: Mapping[str, object], loc: tuple[object, ...]
) -> None:
    issues = check_graph(graph, mode=AppMode.WORKFLOW, resources=credential_check("ws-1", {}, sqlite_session))
    assert [(i.code, i.loc) for i in issues] == [(IssueCode.GRAPH_INVALID, loc)]


def test_every_repeat_of_a_node_id_is_reported() -> None:
    issues = check_graph({"nodes": [START, END, START, START], "edges": []}, mode=AppMode.WORKFLOW)
    assert [(i.code, i.node_id, i.loc) for i in issues] == [
        (IssueCode.GRAPH_INVALID, "start", ("nodes", 2, "id")),
        (IssueCode.GRAPH_INVALID, "start", ("nodes", 3, "id")),
    ]


def test_missing_edges_are_no_edges() -> None:
    assert _codes({"nodes": [START]}) == []


def test_mode_incompatible_nodes() -> None:
    answer = _node("a", {"type": "answer", "title": "A", "answer": "hi"})
    issues = check_graph({"nodes": [START, answer], "edges": []}, mode=AppMode.WORKFLOW)
    assert [(i.code, i.node_id) for i in issues] == [(IssueCode.MODE_INCOMPATIBLE, "a")]


def test_unknown_type_and_invalid_data_are_located() -> None:
    weird = _node("w", {"type": "future-node", "title": "W"})
    llm = _node("l", {"type": "llm", "title": "L"})
    issues = {i.node_id: i for i in check_graph({"nodes": [START, weird, llm], "edges": []}, mode=AppMode.WORKFLOW)}
    assert issues["w"].code is IssueCode.UNKNOWN_NODE_TYPE
    assert issues["l"].code is IssueCode.NODE_DATA_INVALID
    assert issues["l"].loc[:3] == ("nodes", "l", "data")


def test_edges_must_point_at_nodes() -> None:
    graph = {"nodes": [START], "edges": [{"id": "e", "source": "start", "target": "ghost", "sourceHandle": "source"}]}
    assert _codes(graph) == [IssueCode.EDGE_ENDPOINT_MISSING]


def test_if_else_handles() -> None:
    branch = _node(
        "if",
        {"type": "if-else", "title": "If", "cases": [{"case_id": "c1", "logical_operator": "and", "conditions": []}]},
    )
    ok = {"id": "e1", "source": "if", "target": "end", "sourceHandle": "c1"}
    ok_false = {"id": "e2", "source": "if", "target": "end", "sourceHandle": "false"}
    bad = {"id": "e3", "source": "if", "target": "end", "sourceHandle": "true"}
    graph = {"nodes": [START, branch, END], "edges": [ok, ok_false, bad]}
    assert [(i.code, i.loc) for i in check_graph(graph, mode=AppMode.WORKFLOW)] == [
        (IssueCode.BRANCH_HANDLE_INVALID, ("edges", "e3", "sourceHandle"))
    ]


def test_references_to_missing_nodes() -> None:
    assert _codes({"nodes": [START, _template(["ghost", "text"])], "edges": []}) == [IssueCode.REFERENCE_MISSING]


def test_system_selectors_are_not_missing() -> None:
    assert _codes({"nodes": [START, _template(["sys", "user_id"])], "edges": []}) == []


def test_resource_problems_are_warnings() -> None:
    issues = check_graph({"nodes": [START, END], "edges": []}, mode=AppMode.WORKFLOW, resources=lambda _node: "no key")
    assert {i.code for i in issues} == {IssueCode.RESOURCE_UNAVAILABLE}
    assert all(i.code.severity is IssueSeverity.WARNING for i in issues)


def test_note_widgets_are_not_nodes() -> None:
    note = {"id": "n", "type": "custom-note", "data": {"type": "", "title": "", "text": "a note"}}
    assert _codes({"nodes": [START, note], "edges": []}) == []


def test_legacy_if_else_branches_on_true() -> None:
    branch = _node("if", {"type": "if-else", "title": "If", "logical_operator": "and", "conditions": []})
    edges = [
        {"id": "e1", "source": "if", "target": "end", "sourceHandle": "true"},
        {"id": "e2", "source": "if", "target": "end", "sourceHandle": "false"},
    ]
    assert _codes({"nodes": [START, branch, END], "edges": edges}) == []


def _unconnected(graph: Mapping[str, object]) -> list[str]:
    issues = check_graph(graph, mode=AppMode.WORKFLOW)
    return [i.message for i in issues if i.code is IssueCode.BRANCH_UNCONNECTED]


def test_fail_branch_classifier_is_not_asked_for_a_source_edge() -> None:
    classifier = _node(
        "qc",
        {
            "type": "question-classifier",
            "title": "Q",
            "classes": [{"id": "c1", "name": "a"}],
            "error_strategy": "fail-branch",
        },
    )
    edges = [
        {"id": "e0", "source": "start", "target": "qc", "sourceHandle": "source"},
        {"id": "e1", "source": "qc", "target": "end", "sourceHandle": "c1"},
        {"id": "e2", "source": "qc", "target": "end", "sourceHandle": "fail-branch"},
    ]
    assert _unconnected({"nodes": [START, classifier, END], "edges": edges}) == []


def test_fail_branch_ordinary_node_still_needs_its_source_edge() -> None:
    code = _node("c", {"type": "code", "title": "C", "error_strategy": "fail-branch"})
    edges = [
        {"id": "e0", "source": "start", "target": "c", "sourceHandle": "source"},
        {"id": "e1", "source": "c", "target": "end", "sourceHandle": "fail-branch"},
    ]
    [message] = _unconnected({"nodes": [START, code, END], "edges": edges})
    assert "'source'" in message


def test_scalar_branch_lists_are_reported_not_raised() -> None:
    if_else = _node("if", {"type": "if-else", "title": "If", "cases": 5})
    classifier = _node("qc", {"type": "question-classifier", "title": "Q", "classes": 7})
    edges = [
        {"id": "e1", "source": "if", "target": "start", "sourceHandle": "true"},
        {"id": "e2", "source": "qc", "target": "start", "sourceHandle": "c1"},
    ]
    issues = check_graph({"nodes": [START, if_else, classifier], "edges": edges}, mode=AppMode.WORKFLOW)
    assert {i.node_id for i in issues if i.code is IssueCode.NODE_DATA_INVALID} == {"if", "qc"}


def test_unexpected_node_validation_error_is_located_and_later_nodes_are_checked() -> None:
    http = _node(
        "h",
        {
            "type": "http-request",
            "title": "H",
            "method": "get",
            "url": "https://x",
            "authorization": {"type": "oauth2", "config": {"type": "basic", "api_key": "k"}},
        },
    )
    llm = _node("l", {"type": "llm", "title": "L"})
    issues = check_graph({"nodes": [START, http, llm], "edges": []}, mode=AppMode.WORKFLOW)
    assert IssueCode.GRAPH_INVALID not in [i.code for i in issues]
    by_node = {i.node_id: i for i in issues}
    assert (by_node["h"].code, by_node["h"].loc) == (IssueCode.NODE_DATA_INVALID, ("nodes", "h", "data"))
    assert by_node["l"].code is IssueCode.NODE_DATA_INVALID


@pytest.fixture(autouse=True)
def service_without_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(WorkflowService, "__init__", lambda _self: None)
    monkeypatch.setattr(WorkflowService, "_is_load_balancing_enabled", lambda *_args: False)


def _validate_llm_raising(monkeypatch: pytest.MonkeyPatch, error: Exception) -> list[tuple[str, str, str]]:
    calls: list[tuple[str, str, str]] = []

    def validate(_self: WorkflowService, tenant_id: str, provider: str, model_name: str) -> None:
        calls.append((tenant_id, provider, model_name))
        raise error

    monkeypatch.setattr(WorkflowService, "validate_llm_model_config", validate)
    return calls


def test_credential_check_reports_what_publish_refuses_for_a_node(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    llm = _node("l", {"type": "llm", "model": {"provider": "openai", "name": "gpt-4o"}})
    check = credential_check("ws-1", {}, sqlite_session)
    calls = _validate_llm_raising(monkeypatch, ValueError("no credential"))

    assert check(llm) == "no credential"
    assert calls == [("ws-1", "openai", "gpt-4o")]


def test_credential_check_wraps_unexpected_errors_with_the_node(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    llm = _node("l", {"type": "llm", "model": {"provider": "openai", "name": "gpt-4o"}})
    check = credential_check("ws-1", {}, sqlite_session)
    _validate_llm_raising(monkeypatch, RuntimeError("boom"))

    assert check(llm) == "Node l (llm): boom"


@pytest.mark.parametrize("node_type", ["knowledge-retrieval", "parameter-extractor", "question-classifier"])
def test_credential_check_matches_publish_for_model_nodes_publish_skips(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, node_type: str
) -> None:
    """Publish lists these types with underscores, so it never checks them; the release check must agree."""
    node = _node("n", {"type": node_type, "model": {"provider": "openai", "name": "gpt-4o"}})
    check = credential_check("ws-1", {}, sqlite_session)
    calls = _validate_llm_raising(monkeypatch, ValueError("no credential"))

    assert check(node) is None
    assert calls == []


def test_chatflow_starter_draft_only_lacks_a_model(sqlite_session: Session) -> None:
    from services.app.console_gateway import _STARTER_DRAFT_GRAPHS

    issues = check_graph(
        _STARTER_DRAFT_GRAPHS[AppMode.ADVANCED_CHAT],
        mode=AppMode.ADVANCED_CHAT,
        resources=credential_check("ws-1", {}, sqlite_session),
    )

    assert [(i.code, i.node_id, i.message) for i in issues] == [
        (IssueCode.RESOURCE_UNAVAILABLE, "llm", "Node llm (llm): Missing provider or model configuration")
    ]


def _loop_graph(*edges: dict[str, object], start: str = "in") -> dict[str, object]:
    loop = {"type": "loop", "title": "L", "loop_count": 1, "logical_operator": "and", "start_node_id": start}
    nodes = [START, {"id": "loop", "data": loop}, END]
    inner = [
        {"id": step_id, "data": {"type": "loop-start", "title": ""}, "parentId": "loop"} for step_id in ("in", "x")
    ]
    return {"nodes": [*nodes, *inner], "edges": list(edges)}


def _edge(source: object, target: object, edge_id: str) -> dict[str, object]:
    return {"id": edge_id, "source": source, "target": target}


def _places(graph: dict[str, object]) -> list[tuple[IssueCode, tuple[str | int, ...]]]:
    return [(issue.code, issue.loc) for issue in check_graph(graph, mode=AppMode.WORKFLOW)]


def test_a_connection_out_of_a_container_and_a_repeated_id_are_reported() -> None:
    assert _places(_loop_graph(_edge("start", "loop", "e"), _edge("in", "x", "e"), _edge("loop", "end", "f"))) == []
    assert _places(_loop_graph(_edge("start", "loop", "e"), _edge("x", "end", "f"), _edge("loop", "end", "e"))) == [
        (IssueCode.EDGE_CROSSES_CONTAINER, ("edges", "f")),
        (IssueCode.EDGE_ID_DUPLICATE, ("edges", 2, "id")),
    ]


def test_a_container_must_start_at_a_step_inside_it() -> None:
    place = ("nodes", "loop", "data", "start_node_id")

    assert _places(_loop_graph(start="in")) == []
    assert _places(_loop_graph(start="end")) == [(IssueCode.CONTAINER_START_MISSING, place)]
    assert _places(_loop_graph(start="gone")) == [(IssueCode.CONTAINER_START_MISSING, place)]


def test_a_step_whose_container_cannot_be_told_is_reported() -> None:
    lost: dict[str, object] = {"nodes": [START, {**END, "parentId": "gone"}], "edges": []}

    assert _places(lost) == [(IssueCode.CONTAINER_UNCLEAR, ("nodes", "end"))]


_APPS = sorted((Path(__file__).parents[3] / "fixtures" / "workflow").glob("*.yml"))


@pytest.mark.parametrize("path", _APPS, ids=lambda path: path.stem)
def test_no_real_app_has_a_container_or_connection_problem(path: Path) -> None:
    app = yaml.safe_load(path.read_text())
    found = {issue.code for issue in check_graph(app["workflow"]["graph"], mode=AppMode(app["app"]["mode"]))}

    assert not found & {
        IssueCode.CONTAINER_UNCLEAR,
        IssueCode.CONTAINER_START_MISSING,
        IssueCode.EDGE_CROSSES_CONTAINER,
        IssueCode.EDGE_ID_DUPLICATE,
    }


def test_a_classifier_without_a_class_is_reported() -> None:
    no_classes: list[object] = []
    data: dict[str, object] = {
        "type": "question-classifier",
        "title": "Sort",
        "query_variable_selector": ["start", "q"],
        "model": {"provider": "p", "name": "m", "mode": "chat", "completion_params": {"temperature": 0}},
        "classes": no_classes,
    }
    issues = check_graph({"nodes": [START, _node("sort", data)], "edges": []}, mode=AppMode.WORKFLOW)
    assert ("nodes", "sort", "data", "classes") in [
        issue.loc for issue in issues if issue.code is IssueCode.NODE_DATA_INVALID
    ]
