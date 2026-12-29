from collections.abc import Mapping, Sequence

import pytest
from sqlalchemy.orm import Session

from models.model import App, AppMode
from models.workflow import Workflow, WorkflowType
from services.workflow.graph_diff import WorkflowSnapshot, current_draft_token, diff_workflows, draft_token, same_graph
from services.workflow.node_defaults import fill_graph


def _snap(
    nodes: Sequence[Mapping[str, object]],
    edges: Sequence[Mapping[str, object]] = (),
    *,
    features: Mapping[str, object] | None = None,
    env: frozenset[str] = frozenset(),
) -> WorkflowSnapshot:
    return WorkflowSnapshot(
        graph={"nodes": list(nodes), "edges": list(edges)},
        features=features or {},
        environment_variable_names=env,
    )


A: dict[str, object] = {"id": "a", "position": {"x": 0}, "data": {"type": "llm", "title": "A", "prompt": "x"}}
B: dict[str, object] = {"id": "b", "data": {"type": "end", "title": "B"}}


def test_diff_without_published() -> None:
    diff = diff_workflows(None, _snap([A]))
    assert diff.published is False
    assert [n.id for n in diff.nodes_added] == ["a"]


def test_layout_changes_are_ignored() -> None:
    moved = {**A, "position": {"x": 99}, "width": 10, "selected": True}
    assert diff_workflows(_snap([A]), _snap([moved])) == diff_workflows(_snap([A]), _snap([A]))


def test_added_removed_changed() -> None:
    changed = {**A, "data": {"type": "llm", "title": "A", "prompt": "y"}}
    diff = diff_workflows(_snap([A, B]), _snap([changed]))
    assert [n.id for n in diff.nodes_removed] == ["b"]
    assert [(n.id, n.fields) for n in diff.nodes_changed] == [("a", ["prompt"])]


def test_edges_features_and_env() -> None:
    edge = {"id": "e", "source": "a", "target": "b", "sourceHandle": "source"}
    diff = diff_workflows(
        _snap([A, B], features={"x": 1}, env=frozenset({"K"})),
        _snap([A, B], [edge], env=frozenset({"K", "J"})),
    )
    assert diff.edges_added == ["a → b (source)"]
    assert diff.features_changed is True
    assert diff.env_added == ["J"]


def test_defaults_filled_by_import_are_not_changes() -> None:
    start = {"id": "s", "data": {"type": "start", "title": "Start"}}
    http = {"id": "h", "data": {"type": "http-request", "title": "H", "method": "get", "url": "https://x"}}
    published = _snap([start, http])
    draft = WorkflowSnapshot(graph=fill_graph(published.graph), features={}, environment_variable_names=frozenset())
    assert diff_workflows(published, draft) == diff_workflows(published, published)
    assert diff_workflows(draft, published) == diff_workflows(draft, draft)


def test_an_agent_step_saved_without_its_output_settings_has_the_empty_ones() -> None:
    data = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", "title": "Orders", "agent_task": "Go"}
    routes: dict[str, object] = {"enabled": False, "routes": []}
    outputs = [{"name": "total", "type": "number"}]
    old = _snap([{"id": "a", "data": data}])
    saved_again = _snap([{"id": "a", "data": {**data, "agent_declared_outputs": [], "agent_output_routes": routes}}])
    with_output = _snap([{"id": "a", "data": {**data, "agent_declared_outputs": outputs}}])

    assert diff_workflows(old, saved_again).nodes_changed == []
    assert same_graph(old.graph, saved_again.graph)
    assert [change.fields for change in diff_workflows(old, with_output).nodes_changed] == [["agent_declared_outputs"]]


def _workflow(version: str) -> Workflow:
    return Workflow(
        tenant_id="tenant-1",
        app_id="app-1",
        type=WorkflowType.WORKFLOW,
        version=version,
        graph='{"nodes": [], "edges": []}',
        _features="{}",
        created_by="account-1",
    )


def test_current_draft_token_hashes_the_stored_draft(sqlite_session: Session) -> None:
    sqlite_session.add(
        App(id="app-1", tenant_id="tenant-1", name="a", mode=AppMode.WORKFLOW, enable_site=True, enable_api=True)
    )
    draft = _workflow(Workflow.VERSION_DRAFT)
    sqlite_session.add_all([draft, _workflow("2026-10-14 00:00:00")])
    sqlite_session.commit()

    assert current_draft_token("tenant-1", "app-1") == draft_token(draft)


@pytest.mark.parametrize(("tenant_id", "with_draft"), [("tenant-1", False), ("tenant-2", True)])
def test_current_draft_token_is_none_without_a_draft_in_the_workspace(
    sqlite_session: Session, tenant_id: str, with_draft: bool
) -> None:
    sqlite_session.add(
        App(id="app-1", tenant_id="tenant-1", name="a", mode=AppMode.WORKFLOW, enable_site=True, enable_api=True)
    )
    if with_draft:
        sqlite_session.add(_workflow(Workflow.VERSION_DRAFT))
    sqlite_session.commit()

    assert current_draft_token(tenant_id, "app-1") is None
    assert current_draft_token(tenant_id, "missing-app") is None


_STARTS: list[dict[str, object]] = [
    {"id": "hook", "data": {"type": "trigger-webhook"}},
    {"id": "timer", "data": {"type": "trigger-schedule"}},
]
_WIRES: list[dict[str, object]] = [
    {"source": "hook", "target": "timer", "targetHandle": "target"},
    {"source": "timer", "target": "hook"},
]


@pytest.mark.parametrize(
    "changed",
    [
        {"nodes": _STARTS[::-1], "edges": _WIRES},
        {"nodes": _STARTS, "edges": _WIRES[::-1]},
        {"nodes": _STARTS, "edges": [{**_WIRES[0], "targetHandle": "other"}, _WIRES[1]]},
        {"nodes": [_STARTS[0], {**_STARTS[1], "parentId": "hook"}], "edges": _WIRES},
    ],
    ids=["first entry", "edge order", "target handle", "container"],
)
def test_what_changes_a_run_makes_another_graph(changed: dict[str, object]) -> None:
    saved: dict[str, object] = {"nodes": _STARTS, "edges": _WIRES}

    assert same_graph(saved, saved)
    assert not same_graph(changed, saved)


def test_true_and_one_are_different_settings() -> None:
    graphs: list[dict[str, object]] = [
        {"nodes": [{"id": "a", "data": {"type": "llm", "prompt": value}}]} for value in (True, 1)
    ]

    assert not same_graph(*graphs)
