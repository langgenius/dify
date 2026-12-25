"""Transaction-participant SQLAlchemy persistence for Workflow Agent package imports and inline clones."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.agent_soul_state import agent_soul_has_model
from models.model import UploadFile
from models.skill import AgentSkillBinding
from models.workflow import Workflow
from repositories.agent.agent_drafts import (
    find_agent_snapshot,
    rebase_workflow_only_normal_draft,
    save_agent_version,
)
from repositories.agent.agent_package_resources import load_package_soul_facts
from repositories.agent.agent_roster_queries import find_agent_draft
from repositories.agent.agent_runtime_app import create_hidden_backing_app
from repositories.agent.agent_skill_bindings import (
    copy_agent_bindings,
    exported_shared_skills,
    restore_package_workspace_skill_bindings,
)
from repositories.agent.composer_candidate_repository import (
    advance_composer_revision,
    delegation_config_changed,
    workflow_composer_scope,
)
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.agent.dsl_entities import AgentPackageMetadata, agent_package_metadata
from services.agent.package_store import PackageSoulFacts
from services.file_reference_parser import trusted_upload_file_ids
from services.workflow.agent_package_contracts import (
    MaterializedWorkflowAgentNodeBinding,
    PreparedWorkflowAgentNodeImport,
)


def _agent_icon_type(value: str | None) -> AgentIconType | None:
    return AgentIconType(value) if value else None


def _create_snapshot(
    session: Session,
    *,
    tenant_id: str,
    agent: Agent,
    account_id: str,
    soul: AgentSoulConfig,
    operation: AgentConfigRevisionOperation,
) -> AgentConfigSnapshot:
    """Create the initial versioned snapshot and revision for a newly staged workflow Agent.

    Preconditions: ``agent`` has already been flushed inside ``session`` under ``tenant_id``.
    Postconditions: flushes ``AgentConfigSnapshot`` and ``AgentConfigRevision`` and locks
    any trusted uploaded file references inside ``soul``. Does not commit ``session``.
    """
    next_version = (
        session.scalar(
            select(func.max(AgentConfigSnapshot.version)).where(
                AgentConfigSnapshot.tenant_id == tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
            )
        )
        or 0
    ) + 1
    snapshot = AgentConfigSnapshot(
        tenant_id=tenant_id,
        agent_id=agent.id,
        version=next_version,
        config_snapshot=soul,
        home_snapshot_id=None,
        created_by=account_id,
    )
    session.add(snapshot)
    session.flush()
    upload_file_ids = trusted_upload_file_ids(soul.model_dump(mode="json"))
    if upload_file_ids:
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=tenant_id,
            upload_file_ids=tuple(upload_file_ids),
        )
    revision = AgentConfigRevision(
        tenant_id=tenant_id,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        revision=1,
        operation=operation,
        created_by=account_id,
    )
    session.add(revision)
    session.flush()
    return snapshot


def _create_workflow_only_agent(
    session: Session,
    *,
    workflow: Workflow,
    node_id: str,
    account_id: str,
    metadata: AgentPackageMetadata,
    soul: AgentSoulConfig,
    source: AgentSource,
    operation: AgentConfigRevisionOperation,
) -> tuple[Agent, AgentConfigSnapshot]:
    """Create a hidden backing App, workflow-only Agent, and active snapshot in ``session``.

    Preconditions: ``workflow`` belongs to the caller's admitted tenant and uncommitted
    transaction.
    Postconditions: flushes the backing ``App``, ``Agent``, ``AgentConfigSnapshot``, and
    ``AgentConfigRevision`` rows with ``active_config_is_published=True``. Does not commit.
    """
    backing_app = create_hidden_backing_app(
        session,
        tenant_id=workflow.tenant_id,
        account_id=account_id,
        name=metadata.name,
        description=metadata.description,
        icon_type=metadata.icon_type,
        icon=metadata.icon,
        icon_background=metadata.icon_background,
    )
    agent = Agent(
        tenant_id=workflow.tenant_id,
        name=metadata.name,
        description=metadata.description,
        role=metadata.role,
        icon_type=_agent_icon_type(metadata.icon_type),
        icon=metadata.icon,
        icon_background=metadata.icon_background,
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=source,
        app_id=workflow.app_id,
        backing_app_id=backing_app.id,
        workflow_id=workflow.id,
        workflow_node_id=node_id,
        status=AgentStatus.ACTIVE,
        created_by=account_id,
        updated_by=account_id,
    )
    session.add(agent)
    session.flush()
    snapshot = _create_snapshot(
        session,
        tenant_id=workflow.tenant_id,
        agent=agent,
        account_id=account_id,
        soul=soul,
        operation=operation,
    )
    agent.active_config_snapshot_id = snapshot.id
    agent.active_config_has_model = agent_soul_has_model(soul)
    agent.active_config_is_published = True
    session.flush()
    return agent, snapshot


def clone_inline_workflow_agent(
    session: Session,
    *,
    workflow: Workflow,
    node_id: str,
    source_agent: Agent,
    source_snapshot: AgentConfigSnapshot,
    account_id: str,
) -> tuple[Agent, AgentConfigSnapshot]:
    """Clone a same-workspace Inline Agent and its Soul snapshot for a pasted workflow node.

    Preconditions: ``source_agent`` and ``source_snapshot`` have already been verified as
    active tenant-owned workflow-only resources inside ``session``.
    Postconditions: stages an independent hidden backing App, workflow-only ``Agent``,
    and active ``AgentConfigSnapshot`` inside the caller's uncommitted transaction.
    """
    soul = AgentSoulConfig.model_validate(source_snapshot.config_snapshot_dict)
    metadata = agent_package_metadata(source_agent)
    return _create_workflow_only_agent(
        session,
        workflow=workflow,
        node_id=node_id,
        account_id=account_id,
        metadata=metadata,
        soul=soul,
        source=AgentSource.WORKFLOW,
        operation=AgentConfigRevisionOperation.CREATE_VERSION,
    )


def _update_workflow_only_agent(
    session: Session,
    *,
    agent: Agent,
    binding: WorkflowAgentNodeBinding,
    account_id: str,
    item: PreparedWorkflowAgentNodeImport,
) -> tuple[AgentConfigSnapshot, tuple[str, ...]]:
    """Save an in-place update's settings as the private Agent's next version, as a canvas save does.

    Preconditions: ``agent`` is the step's active workflow-only Agent, locked in ``session``; ``binding`` is the
    step's draft binding. Postconditions: the Agent keeps its id, binding, home and history. Changed metadata is
    written onto it. Unchanged settings and shared skills make no new version and return the current snapshot;
    otherwise a new version is staged and the Agent's normal draft moves onto it. Shared skills it had stay bound
    by id, whatever they are called now; new ones are bound by name. Returns the snapshot the step uses and the
    shared skills the workspace no longer has.
    """
    tenant_id = agent.tenant_id
    current = find_agent_snapshot(
        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
    )
    if current is None:
        raise ValueError(f"The Agent of step {item.node_id} has no saved settings")
    if agent_package_metadata(agent) != item.metadata:
        agent.name, agent.description, agent.role = item.metadata.name, item.metadata.description, item.metadata.role
        agent.icon_type = _agent_icon_type(item.metadata.icon_type)
        agent.icon, agent.icon_background = item.metadata.icon, item.metadata.icon_background
    sent_shared = [skill.name for skill in sorted(item.workspace_skills, key=lambda skill: skill.priority)]
    kept_shared = exported_shared_skills(session, agent=agent, snapshot=current)
    same_shared = sent_shared == list(kept_shared)
    if same_shared and AgentSoulConfig.model_validate(current.config_snapshot_dict) == item.soul:
        return current, ()
    version = save_agent_version(
        session,
        agent=agent,
        previous=current,
        agent_soul=item.soul,
        account_id=account_id,
        operation=AgentConfigRevisionOperation.SAVE_CURRENT_VERSION,
        version_note=None,
    )
    draft = find_agent_draft(
        session=session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        for_update=True,
    )
    if draft is not None:
        rebase_workflow_only_normal_draft(
            session=session, tenant_id=tenant_id, agent=agent, draft=draft, snapshot=version, updated_by=account_id
        )
    if same_shared:
        copy_agent_bindings(
            session,
            tenant_id=tenant_id,
            source_agent_id=agent.id,
            source_snapshot_id=current.id,
            target_agent_id=agent.id,
            target_snapshot_id=version.id,
            user_id=account_id,
        )
        return version, ()
    session.execute(
        delete(AgentSkillBinding).where(
            AgentSkillBinding.tenant_id == tenant_id, AgentSkillBinding.agent_id == agent.id
        )
    )
    missing = restore_package_workspace_skill_bindings(
        session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        snapshot_id=version.id,
        workspace_skills=item.workspace_skills,
        account_id=account_id,
        kept=kept_shared,
    )
    return version, missing


class SQLAlchemyWorkflowAgentPackageImportStore:
    """Participate in the caller's draft Workflow DSL import transaction."""

    def __init__(self, *, session: Session, workflow: Workflow, account_id: str) -> None:
        """Bind import persistence to the caller's ``session``, ``workflow``, and ``account_id``.

        Preconditions: ``session`` is an open caller-owned transaction and ``workflow`` is
        attached to it.
        Postconditions: performs no database I/O during construction.
        """
        self._session = session
        self._workflow = workflow
        self._account_id = account_id

    def _kept_agents(
        self, bindings: Sequence[WorkflowAgentNodeBinding], *, items: Sequence[PreparedWorkflowAgentNodeImport]
    ) -> dict[str, tuple[WorkflowAgentNodeBinding, Agent]]:
        """Step id to the binding and locked Agent an in-place update keeps: active private Agents of imported steps."""
        imported = {item.node_id for item in items}
        found = {
            binding.node_id: (
                binding,
                self._session.scalar(
                    select(Agent)
                    .where(Agent.tenant_id == self._workflow.tenant_id, Agent.id == binding.agent_id)
                    .with_for_update()
                ),
            )
            for binding in bindings
            if binding.node_id in imported and binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        }
        return {
            node_id: (binding, agent)
            for node_id, (binding, agent) in found.items()
            if agent is not None and agent.scope == AgentScope.WORKFLOW_ONLY and agent.status == AgentStatus.ACTIVE
        }

    def load_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Read existing tenant-owned Soul references inside ``self._session``.

        Preconditions: ``tenant_id`` identifies the destination workspace.
        Postconditions: returns detached ``PackageSoulFacts`` without mutating rows.
        """
        return load_package_soul_facts(self._session, tenant_id=tenant_id, soul=soul)

    def replace_draft_bindings(
        self, *, items: Sequence[PreparedWorkflowAgentNodeImport], in_place: bool
    ) -> tuple[list[MaterializedWorkflowAgentNodeBinding], set[str]]:
        """Replace prior draft node bindings and stage imported inline Agents in ``self._session``.

        Preconditions: ``items`` have already passed schema validation, Soul localization,
        and destination session-policy calculation.
        Postconditions: deletes prior draft ``WorkflowAgentNodeBinding`` rows, stages each
        new workflow-only Agent, snapshot, workspace skill bindings, upload file usage
        flags, node binding, and node-job upload locks, and returns detached binding results
        in ``items`` order plus previously bound inline Agent IDs for post-commit retirement.
        With ``in_place``, an imported step whose binding points at an active workflow-only
        Agent keeps that binding and Agent (locked here), is updated by
        ``_update_workflow_only_agent`` and is not a retirement candidate. A step that uses a standalone Agent and is
        not in ``items`` keeps its binding too, since its chat history belongs to it; the draft sync settles it.
        """
        previous_bindings = self._session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == self._workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == self._workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == self._workflow.id,
                WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
            )
        ).all()
        retirement_candidates = {
            binding.agent_id
            for binding in previous_bindings
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id
        }
        kept = self._kept_agents(previous_bindings, items=items) if in_place else {}
        retirement_candidates -= {agent.id for _, agent in kept.values()}
        imported = {item.node_id for item in items}
        untouched_links = {
            binding.node_id
            for binding in previous_bindings
            if in_place
            and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            and binding.node_id not in imported
        }
        for previous_binding in previous_bindings:
            if previous_binding.node_id not in kept.keys() | untouched_links:
                self._session.delete(previous_binding)
        self._session.flush()

        materialized: list[MaterializedWorkflowAgentNodeBinding] = []
        for item in items:
            if item.node_id in kept:
                binding, agent = kept[item.node_id]
                snapshot, missing_skills = _update_workflow_only_agent(
                    self._session, agent=agent, binding=binding, account_id=self._account_id, item=item
                )
            else:
                agent, snapshot = _create_workflow_only_agent(
                    self._session,
                    workflow=self._workflow,
                    node_id=item.node_id,
                    account_id=self._account_id,
                    metadata=item.metadata,
                    soul=item.soul,
                    source=AgentSource.IMPORTED,
                    operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
                )
                missing_skills = restore_package_workspace_skill_bindings(
                    self._session,
                    tenant_id=self._workflow.tenant_id,
                    agent_id=agent.id,
                    snapshot_id=snapshot.id,
                    workspace_skills=item.workspace_skills,
                    account_id=self._account_id,
                )
                binding = WorkflowAgentNodeBinding(
                    tenant_id=self._workflow.tenant_id,
                    app_id=self._workflow.app_id,
                    workflow_id=self._workflow.id,
                    workflow_version=self._workflow.version,
                    node_id=item.node_id,
                    binding_type=WorkflowAgentBindingType.INLINE_AGENT,
                    agent_id=agent.id,
                    current_snapshot_id=snapshot.id,
                    node_job_config=item.node_job,
                    created_by=self._account_id,
                    updated_by=self._account_id,
                )
                self._session.add(binding)
            upload_file_ids = [
                file_ref.file_id
                for file_ref in item.soul.config_files
                if file_ref.file_kind == "upload_file" and not file_ref.is_missing
            ]
            if upload_file_ids:
                self._session.execute(
                    update(UploadFile)
                    .where(UploadFile.tenant_id == self._workflow.tenant_id, UploadFile.id.in_(upload_file_ids))
                    .values(used=True, used_by=self._account_id, used_at=naive_utc_now())
                )
            if binding.current_snapshot_id != snapshot.id or binding.node_job_config != item.node_job:
                self._advance_revision(binding, soul=item.soul)
            binding.current_snapshot_id = snapshot.id
            binding.node_job_config = item.node_job
            binding.updated_by = self._account_id
            self._session.flush()
            node_job_file_ids = trusted_upload_file_ids(item.node_job.model_dump(mode="json"))
            if node_job_file_ids:
                lock_and_validate_owned_upload_files_in_session(
                    self._session,
                    tenant_id=self._workflow.tenant_id,
                    upload_file_ids=tuple(node_job_file_ids),
                )
            materialized.append(
                MaterializedWorkflowAgentNodeBinding(
                    node_id=item.node_id,
                    agent_id=agent.id,
                    snapshot_id=snapshot.id,
                    missing_workspace_skills=missing_skills,
                )
            )
        return materialized, retirement_candidates

    def _advance_revision(self, binding: WorkflowAgentNodeBinding, *, soul: AgentSoulConfig) -> None:
        """Make an open editor of the kept ``binding``, still on its previous snapshot, reload before it saves."""
        previous = self._session.get(AgentConfigSnapshot, binding.current_snapshot_id)
        advance_composer_revision(
            self._session,
            tenant_id=binding.tenant_id,
            scope=workflow_composer_scope(binding.id),
            managed=previous is not None
            and delegation_config_changed(AgentSoulConfig.model_validate(previous.config_snapshot_dict), soul),
        )

    def persist_workflow_graph(self, *, graph: Mapping[str, Any]) -> None:
        """Write serialized ``graph`` onto ``self._workflow`` and flush inside ``self._session``.

        Preconditions: ``graph`` is JSON-serializable and matches staged node bindings.
        Postconditions: updates ``self._workflow.graph`` and flushes without committing.
        """
        self._workflow.graph = json.dumps(graph)
        self._session.flush()
