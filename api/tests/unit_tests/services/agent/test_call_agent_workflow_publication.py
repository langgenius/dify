"""Workflow publication uses direct dependencies from its actual immutable source releases."""

from dataclasses import dataclass
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.workflow import Workflow
from repositories.workflow_agent_composer_queries import WorkflowComposerRepository
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from services.agent_call_publication import (
    CallAgentFindingReason,
    CallAgentPublicationError,
    PublicationCheckStatus,
)
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant
from tests.helpers.unit.model_factories import make_workflow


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
        name="Published direct target",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        active_config_snapshot_id=snapshot.id,
        active_config_has_model=True,
    )
    session.add(agent)
    session.flush()
    return agent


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
