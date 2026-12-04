from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Never

import pytest

from core.dify_builder.contract import KnowledgeChoiceDisabledReason
from core.dify_builder.models import Graph
from models.knowledge_fs import KnowledgeFSControlSpaceState, KnowledgeFSControlSpaceVisibility
from services.dify_builder import knowledge_spaces
from services.dify_builder.agent import build, resources
from services.dify_builder.knowledge_spaces import KnowledgeSelectionError
from services.dify_builder.plan import WorkflowPlan
from services.knowledge_fs.product_dto import KnowledgeFSSpaceListItemResponse, KnowledgeFSTechnicalSummary
from services.knowledge_fs.product_operations import KnowledgeFSProductPermission
from services.workflow.graph_check import validate_runtime_node
from tests.helpers.unit.config_override import apply_config_overrides
from tests.unit_tests.core.dify_builder.fakes import FakeDifyPort, InMemoryRepository, StubAgent
from tests.unit_tests.services.dify_builder.test_bound_resource_plan_reconciliation import ReconciliationAgent
from tests.unit_tests.services.dify_builder.test_knowledge_discovery import confirm

SPACE = "019f0000-0000-7000-8000-000000000001"
SELECTED = knowledge_spaces.SPACE_PREFIX + SPACE


@pytest.fixture
def refund_space() -> KnowledgeFSSpaceListItemResponse:
    created = datetime(2026, 12, 2, tzinfo=UTC)
    return KnowledgeFSSpaceListItemResponse(
        control_space_id=SPACE,
        knowledge_space_id=SPACE,
        owner_account_id="member",
        created_at=created,
        updated_at=created,
        resource_version=1,
        linked_apps=0,
        state=KnowledgeFSControlSpaceState.ACTIVE,
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
        permission_keys=[KnowledgeFSProductPermission.READ, KnowledgeFSProductPermission.QUERY],
        technical_status="available",
        technical_summary=KnowledgeFSTechnicalSummary(
            knowledge_space_id=SPACE,
            revision=1,
            name="Refund policy",
            slug="refund-policy",
            document_count=1,
            model_profile={"embeddingProfile": None, "retrievalProfile": None},
        ),
    )


def test_manual_selection_reaches_approval_without_being_recommended(
    monkeypatch: pytest.MonkeyPatch, refund_space: KnowledgeFSSpaceListItemResponse
) -> None:
    monkeypatch.setattr(knowledge_spaces, "list_spaces", lambda *_args: [refund_space])
    monkeypatch.setattr(
        resources, "list_tenant_resources", lambda *_args, **_kwargs: resources.TenantResources([], [], [])
    )
    plan = WorkflowPlan(
        "Policy", "Question", "Grounded answer", [f"Retrieve from {SELECTED}"], used_resource_ids=[SELECTED]
    )

    def propose_plan(
        _model: object, _requirements: object, *, selected_resource_facts: Sequence[str], **_kwargs: object
    ) -> WorkflowPlan:
        assert "Refund policy" in selected_resource_facts[0]
        return plan

    monkeypatch.setattr(build, "propose_plan_v1", propose_plan)
    result = build.reconcile_resource_plan(
        object(), "tenant", plan, [SELECTED], account_id="member", goal_text="Use refund policy", requirements={}
    )
    assert result == plan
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

    lookups: list[tuple[str, str, list[str]]] = []

    def deny_access(tenant_id: str, account_id: str, ids: list[str]) -> Never:
        lookups.append((tenant_id, account_id, ids))
        raise KnowledgeSelectionError("permission revoked")

    monkeypatch.setattr(knowledge_spaces, "list_spaces", deny_access)
    with pytest.raises(KnowledgeSelectionError, match="confirmed"):
        knowledge_spaces.validate_space_changes({}, graph, tenant_id="tenant", account_id="member", confirmed_ids=[])
    with pytest.raises(KnowledgeSelectionError, match="revoked"):
        knowledge_spaces.validate_space_changes(
            {}, graph, tenant_id="tenant", account_id="member", confirmed_ids=[SELECTED]
        )
    knowledge_spaces.validate_space_changes(graph, graph, tenant_id="tenant", account_id="member", confirmed_ids=[])
    assert lookups == [("tenant", "member", [SPACE])]


def test_space_without_models_is_offered_as_needing_setup(
    monkeypatch: pytest.MonkeyPatch, refund_space: KnowledgeFSSpaceListItemResponse
) -> None:
    monkeypatch.setattr(knowledge_spaces, "list_spaces", lambda *_args: [refund_space])
    (ref,) = build._space_refs("tenant", "member")
    assert (ref.id, ref.label, ref.readiness) == (SELECTED, "Refund policy", "waiting_setup")


def test_no_substitution_for_required_retrieval() -> None:
    assert knowledge_spaces.bind_generated_retrieval({"nodes": [{"id": "llm", "data": {"type": "llm"}}]}, [SPACE])


def test_existing_waiting_card_can_rediscover_without_waiving_its_goal(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.dify_builder.models import Action, Actor, DifyBuilderContext, EntryMode, Session, Turn
    from core.dify_builder.state import PcState
    from services.dify_builder.application.handlers_build import handle_goal_analysis
    from services.dify_builder.application.runner import Env
    from services.dify_builder.service import _actions_for

    apply_config_overrides(monkeypatch, KNOWLEDGE_FS_ENABLED=True, KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True)
    context = DifyBuilderContext(
        goal_text="Use the refund policy",
        resource_selection={"knowledge_decision_pending": {"options": ["retain", "waive"]}},
    )
    assert [action.id for action in _actions_for(PcState.BUILD_GOAL_ANALYSIS, context)] == ["rediscover_resources"]
    turn = Turn(actor=Actor(account_id="member", tenant_id="tenant"), action=Action(kind="rediscover_resources"))
    result = handle_goal_analysis(
        Env(agent=StubAgent(), dify=FakeDifyPort(), repo=InMemoryRepository(), now=lambda: datetime.min),
        turn,
        Session(app_id="app", entry_mode=EntryMode.BUILD, current_state=PcState.BUILD_GOAL_ANALYSIS),
        context,
    )
    assert result.next == PcState.BUILD_INITIAL_PLAN
    assert context.resource_selection == {}
    assert context.goal_text == "Use the refund policy"


def test_classic_and_agent_candidates_share_recommendation_catalogue(
    monkeypatch: pytest.MonkeyPatch, refund_space: KnowledgeFSSpaceListItemResponse
) -> None:
    from dataclasses import replace

    classic = resources.ResourceRef(
        id=SPACE, label="退款政策知识库", availability={"scope": "retrieval", "use": "allowed"}
    )
    denied = replace(classic, id="hidden-for-use", availability={"scope": "retrieval", "use": "not_allowed"})
    monkeypatch.setattr(
        resources, "list_tenant_resources", lambda *_a, **_k: resources.TenantResources([], [denied, classic], [])
    )
    apply_config_overrides(monkeypatch, KNOWLEDGE_FS_ENABLED=True, KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True)
    monkeypatch.setattr(knowledge_spaces, "list_spaces", lambda *_args: [refund_space])
    dataset = "dataset:" + SPACE

    def recommend(_model: object, *, user: str, **_kwargs: object) -> dict[str, object]:
        assert dataset in user
        assert SELECTED in user
        assert denied.id not in user
        return {"resource_ids": [dataset], "selection_reasons": {dataset: "匹配退款政策"}}

    monkeypatch.setattr(build.llm, "invoke_json", recommend)
    options = build.discover_resources(object(), "tenant", [], goal_text="根据退款政策知识库回答", account_id="member")
    assert [option.id for option in options] == [dataset]


def test_catalogue_search_before_pagination_and_read_only_rows(
    monkeypatch: pytest.MonkeyPatch, refund_space: KnowledgeFSSpaceListItemResponse
) -> None:
    classic = resources.ResourceRef(id=SPACE, label="A classic", availability={"scope": "retrieval", "use": "allowed"})
    monkeypatch.setattr(resources, "list_dataset_resources", lambda *_args, **_kwargs: [classic])
    reason = KnowledgeChoiceDisabledReason.WORKFLOW_DISABLED
    monkeypatch.setattr(knowledge_spaces, "_visible_spaces", lambda *_args: [(refund_space, reason)])
    first, more = knowledge_spaces.search_choices("tenant", "member", "", 1, 1)
    assert more
    assert [item.id for item in first] == ["dataset:" + SPACE]
    found, more = knowledge_spaces.search_choices("tenant", "member", "REFUND", 1, 1)
    assert not more
    assert found == [knowledge_spaces.KnowledgeChoice(SELECTED, "Refund policy", reason)]


def test_mixed_native_bindings_replace_generated_ids_and_recheck_classic_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph: Graph = {
        "nodes": [
            {
                "id": "k1",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "[Classic] Policy",
                    "dataset_ids": ["invented"],
                    "query_variable_selector": ["s", "q"],
                },
            },
            {
                "id": "k2",
                "data": {
                    "type": "knowledge-retrieval",
                    "title": "[Agent] Rules",
                    "query_variable_selector": ["s", "q"],
                },
            },
        ],
        "edges": [],
    }
    assert knowledge_spaces.bind_generated_retrieval(graph, ["agent-space"], [SPACE]) == []
    classic_node, agent_node = graph["nodes"]
    assert classic_node["data"]["dataset_ids"] == [SPACE]
    assert validate_runtime_node(classic_node).type == "knowledge-retrieval"
    assert agent_node["data"]["control_space_ids"] == ["agent-space"]
    assert validate_runtime_node(agent_node).type == "knowledge-retrieval-v2"
    with pytest.raises(KnowledgeSelectionError, match="confirmed"):
        knowledge_spaces.validate_space_changes(
            {}, graph, tenant_id="tenant", account_id="member", confirmed_ids=[SELECTED]
        )
    monkeypatch.setattr(knowledge_spaces, "list_spaces", lambda *_args: [])
    monkeypatch.setattr(resources, "list_dataset_resources", lambda *_args, **_kwargs: [])
    with pytest.raises(KnowledgeSelectionError, match="unavailable"):
        knowledge_spaces.validate_space_changes(
            {},
            graph,
            tenant_id="tenant",
            account_id="member",
            confirmed_ids=["dataset:" + SPACE, "knowledge-fs:agent-space"],
        )


def test_different_classic_index_methods_require_a_workspace_reranker(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.model_provider.service import ModelProviderService

    vector = resources.ResourceRef("hq", "Vector", binding={"indexing_technique": "high_quality"})
    keyword = resources.ResourceRef("eco", "Keywords", binding={"indexing_technique": "economy"})
    assert knowledge_spaces.classic_reranker("tenant", [vector, vector]) is None
    monkeypatch.setattr(knowledge_spaces.session_factory, "get_session_maker", lambda: None)
    monkeypatch.setattr(ModelProviderService, "resolve_default_model_selection", lambda *_, **__: None)
    with pytest.raises(KnowledgeSelectionError, match="different index methods"):
        knowledge_spaces.classic_reranker("tenant", [vector, keyword])
    monkeypatch.setattr(ModelProviderService, "resolve_default_model_selection", lambda *_, **__: ("provider", "model"))
    model = knowledge_spaces.classic_reranker("tenant", [vector, keyword])
    graph: Graph = {
        "nodes": [{"id": "kb", "data": {"type": "knowledge-retrieval", "query_variable_selector": ["s", "q"]}}]
    }
    assert not knowledge_spaces.bind_generated_retrieval(graph, [], ["hq", "eco"], reranker=model)
    node = graph["nodes"][0]
    assert validate_runtime_node(node).type == "knowledge-retrieval"
    assert node["data"]["multiple_retrieval_config"] == {
        "top_k": 4,
        "reranking_enable": True,
        "reranking_mode": "reranking_model",
        "reranking_model": {"provider": "provider", "model": "model"},
    }
