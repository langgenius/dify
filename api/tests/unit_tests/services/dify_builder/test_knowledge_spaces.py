from unittest.mock import Mock

import pytest

from core.dify_builder.models import Graph
from services.dify_builder import knowledge_spaces
from services.dify_builder.agent import build, resources
from services.dify_builder.knowledge_spaces import KnowledgeSelectionError
from services.dify_builder.plan import WorkflowPlan
from services.workflow.graph_check import validate_runtime_node
from tests.unit_tests.services.dify_builder.test_bound_resource_plan_reconciliation import ReconciliationAgent
from tests.unit_tests.services.dify_builder.test_knowledge_discovery import confirm

SPACE = "019f0000-0000-7000-8000-000000000001"
SELECTED = knowledge_spaces.SPACE_PREFIX + SPACE


def test_manual_selection_reaches_approval_without_being_recommended(monkeypatch: pytest.MonkeyPatch) -> None:
    allowed = resources.ResourceRef(id=SELECTED, label="Refund policy")
    monkeypatch.setattr(build, "_space_refs", Mock(return_value=[allowed]))
    monkeypatch.setattr(build, "_inventory_for_selection", Mock(return_value=resources.TenantResources([], [], [])))
    plan = WorkflowPlan(
        "Policy", "Question", "Grounded answer", [f"Retrieve from {SELECTED}"], used_resource_ids=[SELECTED]
    )
    planner = Mock(return_value=plan)
    monkeypatch.setattr(build, "propose_plan_v1", planner)
    result = build.reconcile_resource_plan(
        object(), "tenant", plan, [SELECTED], account_id="member", goal_text="Use refund policy", requirements={}
    )
    assert result == plan
    assert "Refund policy" in planner.call_args.kwargs["selected_resource_facts"][0]
    session, context, _, _ = confirm(ReconciliationAgent(plan), offered=[], ids=[SELECTED])
    assert str(session.current_state) == "build.plan_approval"
    assert context.resource_selection["resource_ids"] == [SELECTED]


def test_native_graph_uses_only_confirmed_spaces_and_preserves_query_and_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph: Graph = {
        "nodes": [
            {
                "id": "kb",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "Refund policy",
                    "dataset_ids": ["invented"],
                    "query_variable_selector": ["start", "question"],
                },
            },
            {
                "id": "end",
                "data": {"type": "end", "outputs": [{"variable": "evidence", "value_selector": ["kb", "result"]}]},
            },
        ],
        "edges": [{"source": "kb", "target": "end", "data": {"sourceType": "knowledge-retrieval"}}],
    }
    assert knowledge_spaces.bind_generated_retrieval(graph, [SPACE]) == []
    node = graph["nodes"][0]
    assert validate_runtime_node(node).type == "knowledge-retrieval-v2"
    assert node["data"]["control_space_ids"] == [SPACE]
    assert "dataset_ids" not in node["data"]
    assert graph["edges"][0]["data"]["sourceType"] == node["data"]["type"]
    lookup = Mock(side_effect=KnowledgeSelectionError("permission revoked"))
    monkeypatch.setattr(knowledge_spaces, "list_spaces", lookup)
    with pytest.raises(KnowledgeSelectionError, match="confirmed"):
        knowledge_spaces.validate_space_changes({}, graph, tenant_id="tenant", account_id="member", confirmed_ids=[])
    lookup.assert_not_called()
    with pytest.raises(KnowledgeSelectionError, match="revoked"):
        knowledge_spaces.validate_space_changes(
            {}, graph, tenant_id="tenant", account_id="member", confirmed_ids=[SELECTED]
        )
    lookup.assert_called_once_with("tenant", "member", [SPACE])
    knowledge_spaces.validate_space_changes(graph, graph, tenant_id="tenant", account_id="member", confirmed_ids=[])


def test_space_without_models_is_offered_as_needing_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    summary = Mock(
        name="summary",
        model_profile={"embeddingProfile": None, "retrievalProfile": None},
        document_count=1,
        description="Refund policy",
    )
    summary.name = "Refund policy"
    monkeypatch.setattr(
        knowledge_spaces, "list_spaces", Mock(return_value=[Mock(control_space_id=SPACE, technical_summary=summary)])
    )
    (ref,) = build._space_refs("tenant", "member")
    assert (ref.id, ref.label, ref.readiness) == (SELECTED, "Refund policy", "waiting_setup")


def test_no_substitution_for_required_retrieval() -> None:
    assert knowledge_spaces.bind_generated_retrieval({"nodes": [{"id": "llm", "data": {"type": "llm"}}]}, [SPACE])


def test_existing_waiting_card_can_rediscover_without_waiving_its_goal(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.dify_builder.models import Action, Actor, DifyBuilderContext, EntryMode, Session, Turn
    from core.dify_builder.state import PcState
    from services.dify_builder.application.handlers_build import handle_goal_analysis
    from services.dify_builder.service import _actions_for
    from services.knowledge_fs import feature_service

    monkeypatch.setattr(feature_service, "get_knowledge_fs_features", Mock(return_value=Mock(enabled=True)))
    context = DifyBuilderContext(
        goal_text="Use the refund policy",
        resource_selection={"knowledge_decision_pending": {"options": ["retain", "waive"]}},
    )
    assert [action.id for action in _actions_for(PcState.BUILD_GOAL_ANALYSIS, context)] == ["rediscover_resources"]
    turn = Turn(actor=Actor(account_id="member", tenant_id="tenant"), action=Action(kind="rediscover_resources"))
    result = handle_goal_analysis(
        Mock(),
        turn,
        Session(app_id="app", entry_mode=EntryMode.BUILD, current_state=PcState.BUILD_GOAL_ANALYSIS),
        context,
    )
    assert result.next == PcState.BUILD_INITIAL_PLAN
    assert context.resource_selection == {}
    assert context.goal_text == "Use the refund policy"
