"""Workflow publication uses direct dependencies from its actual immutable source releases."""

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidationError
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.model import App, AppMode
from models.workflow import Workflow
from repositories.workflow_agent_composer_queries import WorkflowComposerRepository, read_workflow_composer_state
from services.agent.app_composer_store import AgentComposerSnapshotMissingError
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from services.agent_call_publication import (
    CallAgentFindingReason,
    CallAgentPublicationError,
    PublicationCheckStatus,
)
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_app, make_workflow


def _id() -> str:
    return str(uuid4())


def _soul(*, target_id: str | None = None, prompt: str = "") -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "model": {"plugin_id": "fixture/provider", "model_provider": "fixture/provider/model", "model": "fixture"},
            "prompt": {"system_prompt": prompt},
            "call_agents": [{"agent_id": target_id, "kind": "dify"}] if target_id else [],
        }
    )


@dataclass(frozen=True)
class _Subject:
    workflow: Workflow
    agent: Agent
    snapshot: AgentConfigSnapshot
    binding: WorkflowAgentNodeBinding


def _subject(session: Session, *, roster: bool = False, soul: AgentSoulConfig | None = None) -> _Subject:
    tenant, app_id, workflow_id, agent_id, snapshot_id = (_id() for _ in range(5))
    binding_type = WorkflowAgentBindingType.ROSTER_AGENT if roster else WorkflowAgentBindingType.INLINE_AGENT
    workflow = make_workflow(
        workflow_id=workflow_id,
        tenant_id=tenant,
        app_id=app_id,
        graph={
            "nodes": [
                {
                    "id": "parent",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "agent_node_kind": "dify_agent",
                        "title": "Parent node",
                        "agent_binding": {
                            "binding_type": binding_type.value,
                            "agent_id": agent_id,
                            "current_snapshot_id": snapshot_id,
                        },
                    },
                }
            ],
            "edges": [],
        },
    )
    agent = Agent(
        id=agent_id,
        tenant_id=tenant,
        name="Source Agent",
        scope=AgentScope.ROSTER if roster else AgentScope.WORKFLOW_ONLY,
        source=AgentSource.ROSTER if roster else AgentSource.WORKFLOW,
        app_id=_id() if roster else app_id,
        workflow_id=None if roster else workflow_id,
        workflow_node_id=None if roster else "parent",
        active_config_snapshot_id=snapshot_id,
        active_config_has_model=True,
        created_by=_id(),
    )
    snapshot = AgentConfigSnapshot(
        id=snapshot_id,
        tenant_id=tenant,
        agent_id=agent_id,
        version=1,
        config_snapshot=soul or _soul(),
    )
    binding = WorkflowAgentNodeBinding(
        tenant_id=tenant,
        app_id=app_id,
        workflow_id=workflow_id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="parent",
        binding_type=binding_type,
        agent_id=agent_id,
        current_snapshot_id=snapshot_id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    session.add_all([workflow, agent, snapshot, binding])
    session.flush()
    return _Subject(workflow, agent, snapshot, binding)


def _target(session: Session, *, tenant: str, identifier: str, soul: AgentSoulConfig | None = None) -> Agent:
    snapshot = AgentConfigSnapshot(
        tenant_id=tenant,
        agent_id=identifier,
        version=1,
        config_snapshot=soul or _soul(),
    )
    session.add(snapshot)
    session.flush()
    agent = Agent(
        id=identifier,
        tenant_id=tenant,
        name=f"Published target {identifier}",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        active_config_snapshot_id=snapshot.id,
        active_config_has_model=True,
    )
    session.add(agent)
    session.flush()
    return agent


def _roster_node(node_id: str, agent_id: str) -> dict[str, object]:
    return {
        "id": node_id,
        "data": {
            "title": f"Task {node_id}",
            "type": "agent",
            "version": "2",
            "agent_node_kind": "dify_agent",
            "agent_task": f"Process {node_id}",
            "agent_binding": {"binding_type": "roster_agent", "agent_id": agent_id},
        },
    }


def _save_graph(session: Session, workflow: Workflow, graph: Mapping[str, object]) -> None:
    """Save an admitted draft edit through normal graph sync and commit it for a fresh read."""
    app = session.get_one(App, workflow.app_id)
    WorkflowService(sessionmaker(bind=session.get_bind())).sync_draft_workflow(
        app_model=app,
        graph=dict(graph),
        features={},
        unique_hash=workflow.unique_hash,
        account=make_account(),
        environment_variables=[],
        conversation_variables=[],
        session=session,
        graph_only=True,
        commit=False,
    )
    session.commit()
    session.expire_all()


@pytest.mark.parametrize("failure", ["archive", "delete", "unpublish"])
# spec: agent-v2-workflow-execution/save-other-nodes-around-an-unavailable-reference
def test_save_other_nodes_around_an_unavailable_reference(sqlite_session: Session, failure: str) -> None:
    """A broken reference on A cannot block saving B or adding C, and cannot pass publication."""
    session = sqlite_session
    workflow = make_workflow(workflow_id=_id())
    session.add_all([workflow, make_app(mode=AppMode.WORKFLOW)])
    old = _target(session, tenant=workflow.tenant_id, identifier=_id())
    first_id = old.id
    old_snapshot_id = old.active_config_snapshot_id
    assert old_snapshot_id is not None
    previous = _target(session, tenant=workflow.tenant_id, identifier=_id())
    replacement = _target(session, tenant=workflow.tenant_id, identifier=_id(), soul=_soul(prompt="Published B"))
    session.commit()
    _save_graph(session, workflow, {"nodes": [_roster_node("A", old.id), _roster_node("B", previous.id)], "edges": []})
    graph = WorkflowAgentPublishService.project_draft_bindings_to_graph(session=session, draft_workflow=workflow)
    if failure == "archive":
        old.status = AgentStatus.ARCHIVED
    elif failure == "delete":
        session.delete(old)
    else:
        old.active_config_snapshot_id = None
    session.commit()
    graph["nodes"][1] = _roster_node("B", replacement.id)
    graph["nodes"].append(_roster_node("C", replacement.id))
    _save_graph(session, workflow, graph)
    restored = WorkflowAgentPublishService.project_draft_bindings_to_graph(session=session, draft_workflow=workflow)
    nodes = {node["id"]: node["data"] for node in restored["nodes"]}
    assert nodes["A"]["agent_binding"]["agent_id"] == first_id
    assert nodes["A"]["agent_binding"]["is_unavailable"] is True
    assert nodes["A"]["agent_task"] == "Process A"
    assert "is_unavailable" not in workflow.graph
    invalid = read_workflow_composer_state(
        session=session, tenant_id=workflow.tenant_id, app_id=workflow.app_id, node_id="A"
    )
    assert invalid.agent is None
    assert invalid.active_config_snapshot is None
    assert invalid.node_job["workflow_prompt"] == "Process A"
    with pytest.raises(AgentComposerSnapshotMissingError):
        read_workflow_composer_state(
            session=session,
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
            node_id="A",
            snapshot_id=old_snapshot_id,
        )
    for node_id in ("B", "C"):
        assert "is_unavailable" not in nodes[node_id]["agent_binding"]
        state = read_workflow_composer_state(
            session=session, tenant_id=workflow.tenant_id, app_id=workflow.app_id, node_id=node_id
        )
        assert state.binding is not None
        assert state.binding.agent_id == replacement.id
        assert state.binding.current_snapshot_id == replacement.active_config_snapshot_id
        assert AgentSoulConfig.model_validate(state.agent_soul).prompt.system_prompt == "Published B"
    _save_graph(session, workflow, restored)
    assert "is_unavailable" not in workflow.graph
    with pytest.raises(WorkflowAgentNodeValidationError, match="node A .*unavailable"):
        WorkflowAgentPublishService.validate_agent_nodes_for_publish(session=session, draft_workflow=workflow)
    report = WorkflowAgentPublishService.check_call_agent_references(session=session, draft_workflow=workflow)
    assert report.status == PublicationCheckStatus.INVALID
    assert [item.source.node_id for item in report.findings] == ["A"]
    assert report.findings[0].source.node_title == "Task A"
    assert report.findings[0].reason == (
        CallAgentFindingReason.UNPUBLISHED if failure == "unpublish" else CallAgentFindingReason.DELETED
    )
    restored["nodes"][0] = _roster_node("A", previous.id)
    _save_graph(session, workflow, restored)
    WorkflowAgentPublishService.validate_agent_nodes_for_publish(session=session, draft_workflow=workflow)


@pytest.mark.parametrize("case", ["removed", "copy", "rebind", "snapshot", "external", "version", "app", "job"])
def test_unavailable_draft_exception_cannot_authorize_other_bindings(sqlite_session: Session, case: str) -> None:
    """Require persisted identity, even when the graph claims an unavailable node is allowed."""
    session = sqlite_session
    subject = _subject(session, roster=True)
    workflow, binding = subject.workflow, subject.binding
    session.add(make_app(app_id=workflow.app_id, tenant_id=workflow.tenant_id, mode=AppMode.WORKFLOW))
    graph = WorkflowAgentPublishService.project_draft_bindings_to_graph(session=session, draft_workflow=workflow)
    subject.agent.status = AgentStatus.ARCHIVED
    session.commit()

    node = graph["nodes"][0]
    source = node["data"]["agent_binding"]
    source["is_unavailable"] = True
    if case == "removed":
        _save_graph(session, workflow, {"nodes": [], "edges": []})
        assert session.scalar(sa.select(WorkflowAgentNodeBinding.id)) is None
    elif case == "copy":
        node["id"] = "copied"
    elif case == "rebind":
        source["agent_id"] = _id()
        source.pop("current_snapshot_id")
    elif case == "snapshot":
        source["current_snapshot_id"] = _id()
    elif case == "external":
        binding.current_snapshot_id = None
        binding.binding_epoch = _id()
    elif case == "version":
        binding.workflow_version = "published"
    elif case == "app":
        binding.app_id = _id()
    else:
        node["data"]["agent_declared_outputs"] = [{"name": "x", "type": "string"}] * 2
    session.commit()
    prior_graph = workflow.graph
    with pytest.raises(
        ValueError, match="unavailable or unpublished roster agent|duplicate output name|invalid agent_declared_outputs"
    ):
        _save_graph(session, workflow, graph)
    session.rollback()
    assert workflow.graph == prior_graph


@pytest.mark.parametrize("roster", [False, True])
def test_all_saved_candidates_and_removed_prompt_references_are_checked_then_repairable(
    sqlite_session: Session, roster: bool
) -> None:
    deleted, removed = _id(), _id()
    subject = _subject(
        sqlite_session, roster=roster, soul=_soul(target_id=deleted, prompt=f"[§agent:{removed}:Retained§]")
    )
    report = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert report.status == PublicationCheckStatus.INVALID
    assert {finding.reason for finding in report.findings} == {
        CallAgentFindingReason.DELETED,
        CallAgentFindingReason.NOT_CONFIGURED,
    }
    assert all(finding.source.node_id == "parent" for finding in report.findings)
    assert all(finding.source.node_title == "Parent node" for finding in report.findings)
    assert all(finding.source.source_version_id == subject.snapshot.id for finding in report.findings)
    assert all(finding.source.inline is not roster for finding in report.findings)
    with pytest.raises(CallAgentPublicationError) as error:
        WorkflowAgentPublishService.validate_agent_nodes_for_publish(
            session=sqlite_session, draft_workflow=subject.workflow
        )
    assert error.value.report.status == PublicationCheckStatus.INVALID
    _target(sqlite_session, tenant=subject.workflow.tenant_id, identifier=deleted)
    subject.snapshot.config_snapshot = _soul(target_id=deleted)
    sqlite_session.flush()
    repaired = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert repaired.status == PublicationCheckStatus.VALID


def test_roster_uses_current_published_source_not_old_binding_or_unpublished_draft(sqlite_session: Session) -> None:
    subject = _subject(sqlite_session, roster=True)
    published_missing, draft_missing = _id(), _id()
    newer = AgentConfigSnapshot(
        tenant_id=subject.workflow.tenant_id,
        agent_id=subject.agent.id,
        version=2,
        config_snapshot=_soul(target_id=published_missing),
    )
    sqlite_session.add(newer)
    sqlite_session.flush()
    subject.agent.active_config_snapshot_id = newer.id
    subject.agent.active_config_is_published = False
    sqlite_session.add(
        AgentConfigDraft(
            tenant_id=subject.workflow.tenant_id,
            agent_id=subject.agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            base_snapshot_id=newer.id,
            config_snapshot=_soul(target_id=draft_missing),
        )
    )
    sqlite_session.flush()
    report = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert report.status == PublicationCheckStatus.INVALID
    assert len(report.findings) == 1
    assert report.findings[0].target is not None
    assert report.findings[0].target.id == published_missing
    assert report.findings[0].source.source_version_id == newer.id
    assert subject.binding.current_snapshot_id == subject.snapshot.id


def test_inline_uses_its_bound_snapshot_even_when_agent_active_pointer_differs(sqlite_session: Session) -> None:
    subject = _subject(sqlite_session)
    alternate = AgentConfigSnapshot(
        tenant_id=subject.workflow.tenant_id,
        agent_id=subject.agent.id,
        version=2,
        config_snapshot=_soul(target_id=_id()),
    )
    sqlite_session.add(alternate)
    sqlite_session.flush()
    subject.agent.active_config_snapshot_id = alternate.id
    sqlite_session.flush()
    report = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert report.status == PublicationCheckStatus.VALID


@pytest.mark.parametrize("failure", ["snapshot", "ownership", "malformed"])
def test_existing_binding_with_unreadable_authoritative_source_is_incomplete(
    sqlite_session: Session, failure: str
) -> None:
    subject = _subject(sqlite_session)
    if failure == "snapshot":
        subject.binding.current_snapshot_id = _id()
    elif failure == "ownership":
        subject.agent.workflow_node_id = "a-different-node"
    else:
        sqlite_session.execute(
            sa.text("UPDATE agent_config_snapshots SET config_snapshot=:bad WHERE id=:id"),
            {"bad": "not-json", "id": subject.snapshot.id},
        )
        sqlite_session.expire(subject.snapshot)
    sqlite_session.flush()
    report = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert report.status == PublicationCheckStatus.INCOMPLETE
    assert [finding.reason for finding in report.findings] == [CallAgentFindingReason.CHECK_INCOMPLETE]
    assert report.findings[0].source.node_id == "parent"
    with pytest.raises(CallAgentPublicationError) as error:
        WorkflowAgentPublishService.validate_agent_nodes_for_publish(
            session=sqlite_session, draft_workflow=subject.workflow
        )
    assert error.value.report.status == PublicationCheckStatus.INCOMPLETE


def test_unconfigured_node_stays_with_existing_checklist(
    sqlite_session: Session,
) -> None:
    subject = _subject(sqlite_session, roster=True)
    sqlite_session.delete(subject.binding)
    sqlite_session.flush()
    unconfigured = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert unconfigured.status == PublicationCheckStatus.VALID


def test_indirect_cycle_is_allowed_without_reading_a_childs_delegation_graph(sqlite_session: Session) -> None:
    subject = _subject(sqlite_session, roster=True)
    child_id = _id()
    _target(
        sqlite_session, tenant=subject.workflow.tenant_id, identifier=child_id, soul=_soul(target_id=subject.agent.id)
    )
    subject.snapshot.config_snapshot = _soul(target_id=child_id)
    sqlite_session.flush()
    report = WorkflowAgentPublishService.check_call_agent_references(
        session=sqlite_session, draft_workflow=subject.workflow
    )
    assert report.status == PublicationCheckStatus.VALID


def test_direct_composer_version_write_is_gated_before_creating_a_snapshot(sqlite_session: Session) -> None:
    subject = _subject(sqlite_session)
    repository = WorkflowComposerRepository(session_factory=sessionmaker(bind=sqlite_session.get_bind()))
    before = sqlite_session.scalar(sa.select(sa.func.count()).select_from(AgentConfigSnapshot))
    with pytest.raises(CallAgentPublicationError) as error:
        repository._stage_version_save(
            sqlite_session,
            tenant_id=subject.workflow.tenant_id,
            account_id=_id(),
            binding=subject.binding,
            payload=ComposerSavePayload(
                variant=ComposerVariant.WORKFLOW,
                save_strategy=ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
                agent_soul=_soul(target_id=_id()),
            ),
            expected_publication_app_id=None,
        )
    assert error.value.report.status == PublicationCheckStatus.INVALID
    assert sqlite_session.scalar(sa.select(sa.func.count()).select_from(AgentConfigSnapshot)) == before
    assert subject.binding.current_snapshot_id == subject.snapshot.id
    assert subject.agent.active_config_snapshot_id == subject.snapshot.id


def test_source_database_failure_returns_incomplete_instead_of_deleted() -> None:
    engine = sa.create_engine("sqlite://")
    workflow = make_workflow(
        graph={"nodes": [{"id": "parent", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}}]}
    )
    try:
        with Session(engine) as session:
            report = WorkflowAgentPublishService.check_call_agent_references(session=session, draft_workflow=workflow)
            assert report.status == PublicationCheckStatus.INCOMPLETE
            with pytest.raises(CallAgentPublicationError) as error:
                WorkflowAgentPublishService.validate_agent_nodes_for_publish(session=session, draft_workflow=workflow)
            assert error.value.report.status == PublicationCheckStatus.INCOMPLETE
    finally:
        engine.dispose()
