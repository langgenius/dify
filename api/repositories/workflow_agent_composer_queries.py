"""Tenant-scoped Workflow and Snippet Composer persistence."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from core.workflow.graph_topology import WorkflowGraphTopology, parse_workflow_graph
from core.workflow.variable_prefixes import SYSTEM_VARIABLE_NODE_ID
from domain.app_quota import AppQuotaAllowance
from domain.workflow.agent_node import is_dify_agent_node_data
from models.agent import (
    Agent,
    AgentConfigDraftType,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentCallCandidateRef,
    AgentSoulConfig,
    WorkflowNodeJobConfig,
    effective_declared_outputs,
)
from models.agent_soul_state import agent_soul_has_model
from models.model import AppMode
from models.snippet import CustomizedSnippet
from models.workflow import Workflow, WorkflowDraftVariable
from repositories.agent.agent_app_composer_queries import (
    composer_identity,
    composer_snapshot,
    find_composer_agent,
    read_composer_dataset_labels,
    read_composer_state,
    require_native_composer_agent,
)
from repositories.agent.agent_debug_conversations import count_agent_debug_conversation_messages
from repositories.agent.agent_drafts import (
    create_composer_snapshot,
    find_agent_snapshot,
    preserve_omitted_config_files,
    rebase_workflow_only_normal_draft,
)
from repositories.agent.agent_roster_queries import find_agent_draft
from repositories.agent.agent_runtime_app import create_workflow_only_agent, get_or_create_agent_build_conversation
from repositories.agent.agent_skill_bindings import copy_agent_bindings, publish_agent_bindings
from repositories.agent.composer_candidate_repository import (
    INITIAL_REVISION,
    add_call_candidate,
    advance_composer_revision,
    agent_composer_scope,
    check_composer_revision,
    delegation_config_changed,
    load_candidate_receipt,
    merge_composer_call_agents,
    read_composer_revision,
    record_candidate_receipt,
    workflow_composer_scope,
)
from repositories.agent.workflow_composer_roster import prepare_roster_save, stage_roster_save
from repositories.agent_call_publication import require_valid_call_agents
from repositories.app.console_visibility import find_console_app
from repositories.file.upload_file_repository import lock_added_upload_file_references
from services.agent.app_composer_store import AgentComposerAgentMissingError, AgentComposerSnapshotMissingError
from services.agent.composer_candidate_contracts import ComposerCandidateUnavailableError, ComposerRevisionConflictError
from services.agent.session_policy import (
    apply_workflow_agent_session_policy_to_node_data,
    merge_workflow_agent_session_policy,
)
from services.agent.workflow_composer_store import (
    WorkflowAgentImpact,
    WorkflowAgentReference,
    WorkflowComposerAppMissingError,
    WorkflowComposerBinding,
    WorkflowComposerBindingChangedError,
    WorkflowComposerCandidateSource,
    WorkflowComposerCopyRejectedError,
    WorkflowComposerRosterSaved,
    WorkflowComposerRosterSource,
    WorkflowComposerSnippetMissingError,
    WorkflowComposerSourceSnapshotChangedError,
    WorkflowComposerState,
    WorkflowComposerTarget,
    WorkflowComposerTargetKind,
)
from services.agent_call_publication import CallAgentCheckSource
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant
from services.entities.app_entities import AppCreationSettings

if TYPE_CHECKING:
    from repositories.knowledge_fs_app_bindings import StageAgentPublicationBindings

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _ComposerDraftWrite:
    """Keep the locked draft and pre-edit node metadata inside one repository operation."""

    session: Session
    workflow: Workflow
    binding: WorkflowAgentNodeBinding | None
    previous_node_job: WorkflowNodeJobConfig | None
    previous_node_job_payload: dict[str, object] | None


@dataclass(frozen=True, slots=True)
class _DelegationSave:
    """Track the locked source revision separately from a replacement binding's new scope."""

    payload: ComposerSavePayload
    scope: str | None
    writes_source: bool
    changed: bool


class WorkflowComposerRepository:
    """Own Composer read, save, and roster-to-inline copy transactions."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        stage_publication_bindings: StageAgentPublicationBindings | None = None,
    ) -> None:
        """Use bounded sessions and stage authorized KnowledgeFS bindings with version writes."""
        self._sessions = session_factory
        self._stage_publication_bindings = stage_publication_bindings

    def get(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        snapshot_id: str | None,
    ) -> WorkflowComposerState:
        """Resolve the owned target and commit any new Build conversation before returning detached state."""
        with self._sessions.begin() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            return read_workflow_composer_state(
                session=session,
                tenant_id=tenant_id,
                app_id=app_id,
                node_id=node_id,
                account_id=account_id,
                snapshot_id=snapshot_id,
            )

    def save_node_job(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> WorkflowComposerState:
        """Commit the admitted job, inline configuration, editor conversation, and graph together."""
        with self._write_draft(tenant_id=tenant_id, target=target, node_id=node_id) as draft:
            delegation = _prepare_delegation_save(draft, payload)
            payload = delegation.payload
            binding = stage_workflow_node_job(
                session=draft.session,
                tenant_id=tenant_id,
                app_id=draft.workflow.app_id,
                workflow_id=draft.workflow.id,
                node_id=node_id,
                account_id=account_id,
                binding=draft.binding,
                payload=payload,
            )
            _advance_delegation_save(draft, binding, delegation)
            return _finish_save(draft, binding=binding, account_id=account_id, payload=payload)

    def add_call_agent(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> WorkflowComposerState:
        """Commit a narrow typed Add and its receipt atomically, or replay without restoring removal."""
        with self._write_draft(tenant_id=tenant_id, target=target, node_id=node_id) as draft:
            session, binding = draft.session, draft.binding
            if binding is None or binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT:
                raise ComposerCandidateUnavailableError("Configure Call agents on an inline or source Agent.")
            agent = require_native_composer_agent(
                session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=True
            )
            if (
                agent.scope != AgentScope.WORKFLOW_ONLY
                or agent.status != AgentStatus.ACTIVE
                or agent.app_id != draft.workflow.app_id
                or agent.workflow_id != draft.workflow.id
                or agent.workflow_node_id != node_id
            ):
                raise ComposerCandidateUnavailableError("The inline Agent does not belong to this workflow node.")
            if (
                payload.candidate_agent_id is None
                or payload.idempotency_key is None
                or payload.expected_config_revision is None
            ):
                raise ComposerCandidateUnavailableError("Adding a Call agent requires a target, key and revision.")
            scope = workflow_composer_scope(binding.id)
            receipt = load_candidate_receipt(
                session,
                tenant_id=tenant_id,
                scope=scope,
                account_id=account_id,
                operation_key=payload.idempotency_key,
                candidate_agent_id=str(payload.candidate_agent_id),
                candidate_kind=payload.candidate_kind,
                expected_revision=payload.expected_config_revision,
            )
            if receipt is None:
                check_composer_revision(
                    session, tenant_id=tenant_id, scope=scope, expected=payload.expected_config_revision
                )
                version = find_agent_snapshot(
                    session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
                )
                if version is None:
                    raise AgentComposerSnapshotMissingError
                current = AgentSoulConfig.model_validate(
                    _read_workflow_agent_soul(session, agent=agent, version=version, include_draft_files=True)
                )
                soul, applied = add_call_candidate(
                    session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    parent_agent_id=agent.id,
                    soul=current,
                    candidate_agent_id=str(payload.candidate_agent_id),
                    candidate_kind=payload.candidate_kind,
                )
                if applied:
                    binding = stage_workflow_node_job(
                        session=session,
                        tenant_id=tenant_id,
                        app_id=draft.workflow.app_id,
                        workflow_id=draft.workflow.id,
                        node_id=node_id,
                        account_id=account_id,
                        binding=binding,
                        payload=ComposerSavePayload(
                            variant=ComposerVariant.WORKFLOW,
                            save_strategy=ComposerSaveStrategy.NODE_JOB_ONLY,
                            agent_soul=soul,
                        ),
                    )
                revision = advance_composer_revision(session, tenant_id=tenant_id, scope=scope, managed=True)
                receipt = record_candidate_receipt(
                    session,
                    tenant_id=tenant_id,
                    scope=scope,
                    account_id=account_id,
                    operation_key=payload.idempotency_key,
                    candidate_agent_id=str(payload.candidate_agent_id),
                    candidate_kind=payload.candidate_kind,
                    expected_revision=payload.expected_config_revision,
                    applied=applied,
                    revision=revision,
                )
            state = _finish_save(draft, binding=binding, account_id=account_id, payload=payload)
            return replace(state, candidate_operation=receipt)

    def version_publication_app_id(
        self, *, tenant_id: str, target: WorkflowComposerTarget, node_id: str, payload: ComposerSavePayload
    ) -> str | None:
        """Resolve the owned version source before its publication authorization, without writing."""
        with self._sessions() as session:
            _workflow, binding = _read_save_draft(
                session, tenant_id=tenant_id, target=target, node_id=node_id, for_update=False
            )
            agent, _snapshot, _soul = _read_version_save(
                session, tenant_id=tenant_id, binding=binding, payload=payload, for_update=False
            )
            return _version_publication_app_id(agent)

    def save_version(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        payload: ComposerSavePayload,
        expected_publication_app_id: str | None,
    ) -> WorkflowComposerState:
        """Commit the authorized version and its Skill, KnowledgeFS, and draft graph changes together.

        The publication App must still match preflight under the Workflow,
        binding, and Agent locks. An inline Agent has no publication App.
        """
        with self._write_draft(tenant_id=tenant_id, target=target, node_id=node_id) as draft:
            delegation = _prepare_delegation_save(draft, payload)
            payload = delegation.payload
            binding = draft.binding
            if binding is None:
                raise ValueError("Workflow agent binding not found")
            self._stage_version_save(
                draft.session,
                tenant_id=tenant_id,
                account_id=account_id,
                binding=binding,
                payload=payload,
                expected_publication_app_id=expected_publication_app_id,
            )
            _advance_delegation_save(draft, binding, delegation)
            return _finish_save(draft, binding=binding, account_id=account_id, payload=payload)

    def roster_save_source(
        self, *, tenant_id: str, target: WorkflowComposerTarget, node_id: str, payload: ComposerSavePayload
    ) -> WorkflowComposerRosterSource:
        """Read the owned draft and detached creation inputs for authorization and App preparation."""
        with self._sessions() as session:
            workflow, binding = _read_save_draft(
                session, tenant_id=tenant_id, target=target, node_id=node_id, for_update=False
            )
            delegation = _prepare_delegation_save(
                _ComposerDraftWrite(session, workflow, binding, None, None), payload, for_update=False
            )
            return prepare_roster_save(
                session, tenant_id=tenant_id, workflow_id=workflow.id, binding=binding, payload=delegation.payload
            )

    def save_roster(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        payload: ComposerSavePayload,
        source: WorkflowComposerRosterSource,
        settings: AppCreationSettings,
        default_model: tuple[str, str] | None,
        quota: AppQuotaAllowance,
    ) -> WorkflowComposerRosterSaved:
        """Create and bind the authorized roster Agent and return the committed notification data."""
        with self._write_draft(tenant_id=tenant_id, target=target, node_id=node_id) as draft:
            delegation = _prepare_delegation_save(draft, payload)
            payload = delegation.payload
            latest = prepare_roster_save(
                draft.session,
                tenant_id=tenant_id,
                workflow_id=draft.workflow.id,
                binding=draft.binding,
                payload=payload,
            )
            if latest != source:
                raise WorkflowComposerBindingChangedError
            if self._stage_publication_bindings is None:
                raise RuntimeError("Workflow Composer publication requires a KnowledgeFS binding participant")
            previous = draft.binding
            displaced = (
                previous.agent_id
                if previous is not None and previous.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                else None
            )
            binding, created_app = stage_roster_save(
                draft.session,
                tenant_id=tenant_id,
                app_id=draft.workflow.app_id,
                workflow_id=draft.workflow.id,
                node_id=node_id,
                account_id=account_id,
                binding=previous,
                payload=payload,
                source=source,
                settings=settings,
                default_model=default_model,
                quota=quota,
                stage_publication_bindings=self._stage_publication_bindings,
            )
            _advance_delegation_save(draft, binding, delegation)
            return WorkflowComposerRosterSaved(
                state=_finish_save(draft, binding=binding, account_id=account_id, payload=payload),
                created_app=created_app,
                displaced_inline_agent_id=displaced,
            )

    @contextmanager
    def _write_draft(
        self, *, tenant_id: str, target: WorkflowComposerTarget, node_id: str
    ) -> Generator[_ComposerDraftWrite]:
        """Lock the owned draft and binding before a save and roll back on any staging failure."""
        with self._sessions.begin() as session, session.no_autoflush:
            workflow, binding = _read_save_draft(
                session, tenant_id=tenant_id, target=target, node_id=node_id, for_update=True
            )
            previous_node_job_payload = binding.node_job_config_dict if binding is not None else None
            previous_node_job = (
                WorkflowNodeJobConfig.model_validate(previous_node_job_payload)
                if previous_node_job_payload is not None
                else None
            )
            yield _ComposerDraftWrite(
                session=session,
                workflow=workflow,
                binding=binding,
                previous_node_job=previous_node_job,
                previous_node_job_payload=previous_node_job_payload,
            )

    def _stage_version_save(
        self,
        session: Session,
        *,
        tenant_id: str,
        account_id: str,
        binding: WorkflowAgentNodeBinding,
        payload: ComposerSavePayload,
        expected_publication_app_id: str | None,
    ) -> None:
        """Append a snapshot under the Agent lock and stage publication in the caller's transaction."""
        agent, snapshot, soul = _read_version_save(
            session, tenant_id=tenant_id, binding=binding, payload=payload, for_update=True
        )
        publication_app_id = _version_publication_app_id(agent)
        if publication_app_id != expected_publication_app_id:
            raise WorkflowComposerBindingChangedError
        require_valid_call_agents(
            session,
            tenant_id=tenant_id,
            sources=(
                CallAgentCheckSource(
                    agent_id=agent.id,
                    soul=soul,
                    node_id=binding.node_id,
                    source_name=agent.name,
                    source_version_id=snapshot.id,
                    maintainer_id=agent.updated_by or agent.created_by,
                    inline=binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT,
                ),
            ),
        )
        operation = (
            AgentConfigRevisionOperation.SAVE_CURRENT_VERSION
            if payload.save_strategy == ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION
            else AgentConfigRevisionOperation.SAVE_NEW_VERSION
        )
        version = create_composer_snapshot(
            session,
            tenant_id=tenant_id,
            agent_id=agent.id,
            account_id=account_id,
            agent_soul=soul,
            operation=operation,
            version_note=payload.version_note,
            previous_snapshot_id=snapshot.id,
            home_snapshot_id=snapshot.home_snapshot_id,
            summary=agent.description or None,
        )
        agent.active_config_snapshot_id = version.id
        agent.active_config_has_model = agent_soul_has_model(soul)
        agent.active_config_is_published = True
        agent.updated_by = account_id
        if publication_app_id is not None:
            if self._stage_publication_bindings is None:
                raise RuntimeError("Workflow Composer publication requires a KnowledgeFS binding participant")
            self._stage_publication_bindings(
                session,
                tenant_id=tenant_id,
                account_id=account_id,
                app_id=publication_app_id,
                control_space_ids=[space.control_space_id for space in soul.knowledge.spaces],
            )
        publish_agent_bindings(
            session, tenant_id=tenant_id, agent_id=agent.id, snapshot_id=version.id, user_id=account_id
        )
        binding.current_snapshot_id = version.id
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        binding.updated_by = account_id

    def copy_from_roster(
        self,
        *,
        tenant_id: str,
        target: WorkflowComposerTarget,
        node_id: str,
        account_id: str,
        source_agent_id: str,
        source_snapshot_id: str | None,
        idempotency_key: str | None,
    ) -> WorkflowComposerState:
        """Commit the inline Agent, binding, Skills, and Build conversation together.

        The admitted target must have a draft binding. A retry key lets an
        already-inline binding reuse its Agent. Source rejection or write failure
        rolls back any changes in this operation.
        """
        with self._sessions.begin() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            workflow = require_workflow_composer_draft(session, tenant_id=tenant_id, app_id=app_id, for_update=True)
            binding = find_workflow_composer_binding(
                session, tenant_id=tenant_id, workflow_id=workflow.id, node_id=node_id, for_update=True
            )
            if binding is None:
                raise ValueError("Workflow agent binding not found")

            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and idempotency_key:
                agent = find_composer_agent(session, tenant_id=tenant_id, agent_id=binding.agent_id)
                version = (
                    find_agent_snapshot(
                        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
                    )
                    if agent is not None
                    else None
                )
            else:
                agent, version = _copy_roster_snapshot_to_binding(
                    session,
                    binding=binding,
                    app_id=app_id,
                    account_id=account_id,
                    source_agent_id=source_agent_id,
                    source_snapshot_id=source_snapshot_id,
                )
                advance_composer_revision(
                    session,
                    tenant_id=tenant_id,
                    scope=workflow_composer_scope(binding.id),
                    managed=delegation_config_changed(
                        AgentSoulConfig(), AgentSoulConfig.model_validate(version.config_snapshot_dict)
                    ),
                )

            return project_workflow_composer_state(
                session,
                binding=binding,
                agent=agent,
                version=version,
                account_id=account_id,
                include_draft_files=True,
            )

    def impact(self, *, tenant_id: str, target: WorkflowComposerTarget, snapshot_id: str | None) -> WorkflowAgentImpact:
        """Require a tenant-owned target and return detached impact without writing."""
        with self._sessions() as session:
            require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            return read_workflow_agent_impact(session, tenant_id=tenant_id, current_snapshot_id=snapshot_id or None)

    def require_target(self, *, tenant_id: str, target: WorkflowComposerTarget) -> None:
        """Require the owned App or Snippet even when the target has no draft yet."""
        with self._sessions() as session:
            require_workflow_composer_target(session, tenant_id=tenant_id, target=target)

    def missing_composer_datasets(self, *, tenant_id: str, dataset_ids: list[str]) -> list[str]:
        """Find malformed, missing, or foreign dataset IDs without writing."""
        with self._sessions() as session:
            datasets = read_composer_dataset_labels(session, tenant_id=tenant_id, dataset_ids=dataset_ids)
        return [dataset_id for dataset_id in dataset_ids if dataset_id not in datasets]

    def call_agent_source(
        self, *, tenant_id: str, target: WorkflowComposerTarget, node_id: str
    ) -> tuple[str | None, tuple[AgentCallCandidateRef, ...]]:
        """Read only the current tenant-owned Agent and its effective snapshot references."""
        with self._sessions() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            workflow = require_workflow_composer_draft(session, tenant_id=tenant_id, app_id=app_id, for_update=False)
            binding = find_workflow_composer_binding(
                session, tenant_id=tenant_id, workflow_id=workflow.id, node_id=node_id
            )
            if binding is None:
                return None, ()
            agent = find_composer_agent(session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=False)
            version = _select_workflow_composer_snapshot(session, tenant_id, binding, agent, None)
            if agent is None or version is None:
                raise AgentComposerSnapshotMissingError
            return agent.id, tuple(AgentSoulConfig.model_validate(version.config_snapshot_dict).call_agents)

    def candidate_source(
        self, *, tenant_id: str, target: WorkflowComposerTarget, node_id: str, account_id: str
    ) -> WorkflowComposerCandidateSource:
        """Read only the admitted draft, editor's variables, and tenant-owned Soul labels."""
        with self._sessions() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            try:
                workflow = require_workflow_composer_draft(session, tenant_id=tenant_id, app_id=app_id)
            except ValueError:
                return WorkflowComposerCandidateSource()

            graph = workflow.graph_dict
            upstream = WorkflowGraphTopology.from_graph(parse_workflow_graph(graph)).upstream_node_ids(node_id)
            nodes = graph.get("nodes")
            upstream_agent_ids = {
                upstream_id
                for node in (nodes if isinstance(nodes, list) else [])
                if isinstance(node, Mapping)
                and isinstance(upstream_id := node.get("id"), str)
                and upstream_id in upstream
                and isinstance(data := node.get("data"), Mapping)
                and is_dify_agent_node_data(data)
            }
            bindings = {
                binding.node_id: binding
                for binding in session.scalars(
                    select(WorkflowAgentNodeBinding).where(
                        WorkflowAgentNodeBinding.tenant_id == tenant_id,
                        WorkflowAgentNodeBinding.app_id == app_id,
                        WorkflowAgentNodeBinding.workflow_id == workflow.id,
                        WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
                        WorkflowAgentNodeBinding.node_id.in_(upstream_agent_ids | {node_id}),
                    )
                )
            }
            binding = bindings.pop(node_id, None)
            node_job = _read_candidate_node_job(binding) if binding is not None else None
            soul = _read_candidate_soul(session, tenant_id=tenant_id, binding=binding) if binding is not None else None
            upstream_jobs = {
                upstream_id: job
                for upstream_id, upstream_binding in bindings.items()
                if (job := _read_candidate_node_job(upstream_binding)) is not None
            }
            variables = _read_candidate_variables(
                session, app_id=app_id, account_id=account_id, node_ids=upstream - upstream_jobs.keys()
            )
            return WorkflowComposerCandidateSource(
                graph=graph,
                node_job=node_job,
                agent_soul=soul,
                upstream_jobs=upstream_jobs,
                draft_variables=variables,
                system_variables=variables.get(SYSTEM_VARIABLE_NODE_ID, []),
                datasets=read_composer_dataset_labels(
                    session, tenant_id=tenant_id, dataset_ids=soul.knowledge.dataset_ids() if soul is not None else []
                ),
            )


def _prepare_delegation_save(
    draft: _ComposerDraftWrite, payload: ComposerSavePayload, *, for_update: bool = True
) -> _DelegationSave:
    """Resolve delegation against the latest owned source before staging any configuration write.

    The command path owns Workflow, binding and Agent locks. Read-only roster
    preflight prepares the same merged Soul without claiming a revision; its
    result and revision are rechecked by the later command transaction.
    """
    session, workflow, binding = draft.session, draft.workflow, draft.binding
    tenant_id = workflow.tenant_id
    inline = binding is not None and binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
    source_write = (
        binding is not None
        and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        and payload.save_strategy
        in (ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION, ComposerSaveStrategy.SAVE_AS_NEW_VERSION)
    )
    replaces_source = (
        binding is not None
        and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        and (
            payload.save_strategy in (ComposerSaveStrategy.SAVE_AS_NEW_AGENT, ComposerSaveStrategy.SAVE_TO_ROSTER)
            or (
                payload.binding is not None
                and payload.binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
            )
        )
    )
    scope = None
    agent = None
    current = AgentSoulConfig()
    if binding is not None and (inline or source_write or replaces_source):
        agent = require_native_composer_agent(
            session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=for_update
        )
        scope = workflow_composer_scope(binding.id) if inline else agent_composer_scope(agent.id)
        if for_update:
            check_composer_revision(
                session, tenant_id=tenant_id, scope=scope, expected=payload.expected_config_revision
            )
        start_scratch = (
            payload.binding is not None
            and payload.binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
            and not inline
        )
        if not start_scratch:
            snapshot = find_agent_snapshot(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                version_id=agent.active_config_snapshot_id if source_write else binding.current_snapshot_id,
            )
            if snapshot is None:
                raise AgentComposerSnapshotMissingError
            current = AgentSoulConfig.model_validate(
                _read_workflow_agent_soul(session, agent=agent, version=snapshot, include_draft_files=inline)
            )
            if source_write:
                editable = AgentSoulConfig.model_validate(read_composer_state(session, agent=agent).agent_soul)
                if delegation_config_changed(current, editable):
                    raise ComposerRevisionConflictError
    changed = False
    if payload.agent_soul is not None and (binding is None or inline or source_write or replaces_source):
        resolved, changed = merge_composer_call_agents(
            session,
            tenant_id=tenant_id,
            parent_agent_id=agent.id if agent is not None and (inline or source_write) else None,
            current=current,
            proposed=payload.agent_soul,
        )
        if source_write and changed:
            raise ComposerCandidateUnavailableError("Edit delegation settings in the source Agent Composer.")
        payload = payload.model_copy(update={"agent_soul": resolved})
    if for_update:
        if scope is not None and changed:
            check_composer_revision(
                session,
                tenant_id=tenant_id,
                scope=scope,
                expected=payload.expected_config_revision,
                require_expected=True,
            )
        elif (
            scope is None
            and binding is None
            and (
                (changed and payload.expected_config_revision is None)
                or (
                    payload.expected_config_revision is not None
                    and payload.expected_config_revision != INITIAL_REVISION
                )
            )
        ):
            raise ComposerRevisionConflictError
    return _DelegationSave(payload, scope, inline or source_write, changed)


def _advance_delegation_save(
    draft: _ComposerDraftWrite, binding: WorkflowAgentNodeBinding, delegation: _DelegationSave
) -> None:
    """Advance every modified configuration scope within the same draft transaction."""
    session, tenant_id = draft.session, draft.workflow.tenant_id
    if delegation.scope is not None and delegation.writes_source:
        advance_composer_revision(session, tenant_id=tenant_id, scope=delegation.scope, managed=delegation.changed)
    new_scope = (
        workflow_composer_scope(binding.id)
        if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        else agent_composer_scope(binding.agent_id)
        if binding.agent_id
        else None
    )
    independent_roster_job = (
        delegation.payload.save_strategy == ComposerSaveStrategy.NODE_JOB_ONLY
        and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
    )
    if new_scope is not None and new_scope != delegation.scope and not independent_roster_job:
        agent = require_native_composer_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
        snapshot = find_agent_snapshot(
            session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
        )
        if snapshot is None:
            raise AgentComposerSnapshotMissingError
        soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        advance_composer_revision(
            session, tenant_id=tenant_id, scope=new_scope, managed=delegation_config_changed(AgentSoulConfig(), soul)
        )


def _read_save_draft(
    session: Session,
    *,
    tenant_id: str,
    target: WorkflowComposerTarget,
    node_id: str,
    for_update: bool,
) -> tuple[Workflow, WorkflowAgentNodeBinding | None]:
    """Read the admitted draft and its binding, acquiring locks in that order for a write."""
    app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
    workflow = require_workflow_composer_draft(session, tenant_id=tenant_id, app_id=app_id, for_update=for_update)
    binding = find_workflow_composer_binding(
        session, tenant_id=tenant_id, workflow_id=workflow.id, node_id=node_id, for_update=for_update
    )
    return workflow, binding


def _read_version_save(
    session: Session,
    *,
    tenant_id: str,
    binding: WorkflowAgentNodeBinding | None,
    payload: ComposerSavePayload,
    for_update: bool,
) -> tuple[Agent, AgentConfigSnapshot, AgentSoulConfig]:
    """Require the version edit's Soul and owned snapshot, then optionally lock its native Agent."""
    if binding is None:
        raise ValueError("Workflow agent binding not found")
    soul = payload.agent_soul
    if payload.save_strategy == ComposerSaveStrategy.SAVE_AS_NEW_VERSION and (not binding.agent_id or soul is None):
        raise ValueError("agent_id and agent_soul are required")
    if soul is None:
        raise ValueError("agent_soul is required")
    snapshot = (
        find_agent_snapshot(
            session=session, tenant_id=tenant_id, agent_id=binding.agent_id, version_id=binding.current_snapshot_id
        )
        if binding.agent_id
        else None
    )
    if snapshot is None:
        raise AgentComposerSnapshotMissingError
    agent = require_native_composer_agent(
        session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=for_update
    )
    return agent, snapshot, soul


def _version_publication_app_id(agent: Agent) -> str | None:
    """Return the existing roster App whose published KnowledgeFS bindings follow this version."""
    if agent.scope != AgentScope.ROSTER or not agent.app_id:
        return None
    return agent.backing_app_id or agent.app_id


def _finish_save(
    draft: _ComposerDraftWrite,
    *,
    binding: WorkflowAgentNodeBinding,
    account_id: str,
    payload: ComposerSavePayload,
) -> WorkflowComposerState:
    """Synchronize session policy and file references, then detach state in the caller's write transaction."""
    session = draft.session
    tenant_id = draft.workflow.tenant_id
    binding.node_job_config = merge_workflow_agent_session_policy(
        previous=draft.previous_node_job,
        node_job=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
        requested_enabled=(
            payload.node_job.continue_agent_session
            if payload.node_job is not None and "continue_agent_session" in payload.node_job.model_fields_set
            else None
        ),
    )
    stage_workflow_session_policy(workflow=draft.workflow, binding=binding)
    lock_added_upload_file_references(
        session=session,
        tenant_id=tenant_id,
        previous=draft.previous_node_job_payload,
        current=binding.node_job_config_dict,
    )
    session.flush()
    agent = find_composer_agent(session, tenant_id=tenant_id, agent_id=binding.agent_id)
    version = _select_workflow_composer_snapshot(session, tenant_id, binding, agent, snapshot_id=None)
    return project_workflow_composer_state(
        session,
        binding=binding,
        agent=agent,
        version=version,
        account_id=account_id,
        include_draft_files=True,
    )


def _read_candidate_node_job(binding: WorkflowAgentNodeBinding) -> WorkflowNodeJobConfig | None:
    """Read an available job, falling back to recorded variables for malformed historical jobs."""
    try:
        return WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
    except (TypeError, ValueError):
        logger.warning("candidates: malformed node_job_config for binding %s", binding.id, exc_info=True)
        return None


def _read_candidate_soul(
    session: Session, *, tenant_id: str, binding: WorkflowAgentNodeBinding
) -> AgentSoulConfig | None:
    """Return the binding's tenant-owned snapshot Soul or None when missing or malformed."""
    agent = find_composer_agent(
        session,
        tenant_id=tenant_id,
        agent_id=binding.agent_id,
        allow_disabled=binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT,
    )
    if agent is None:
        return None
    snapshot = find_agent_snapshot(
        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
    )
    if snapshot is None:
        return None
    try:
        return AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
    except (TypeError, ValueError):
        logger.warning("candidates: malformed soul snapshot %s", snapshot.id, exc_info=True)
        return None


def _read_candidate_variables(
    session: Session, *, app_id: str, account_id: str, node_ids: set[str]
) -> dict[str, list[tuple[str, str | None]]]:
    """Read ordered labels from the admitted App and editor without accessing recorded values."""
    rows = session.execute(
        select(WorkflowDraftVariable.node_id, WorkflowDraftVariable.name, WorkflowDraftVariable.value_type)
        .where(
            WorkflowDraftVariable.app_id == app_id,
            WorkflowDraftVariable.user_id == account_id,
            WorkflowDraftVariable.node_id.in_(node_ids | {SYSTEM_VARIABLE_NODE_ID}),
        )
        .order_by(WorkflowDraftVariable.created_at.desc())
    )
    variables: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for node_id, name, value_type in rows:
        variables[node_id].append((name, value_type.value))
    return variables


def stage_workflow_node_job(
    *,
    session: Session,
    tenant_id: str,
    app_id: str,
    workflow_id: str,
    node_id: str,
    account_id: str,
    binding: WorkflowAgentNodeBinding | None,
    payload: ComposerSavePayload,
) -> WorkflowAgentNodeBinding:
    """Stage a node job in its locked draft, preserving current inline files and rebasing its draft."""
    if binding:
        if (
            binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            and payload.binding is not None
            and payload.binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
        ):
            return _switch_roster_binding_to_inline_agent(
                session=session,
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                node_id=node_id,
                account_id=account_id,
                binding=binding,
                payload=payload,
            )
        if payload.agent_soul is not None and binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
            agent = require_native_composer_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
            session.flush([agent])
            agent = require_native_composer_agent(
                session=session,
                tenant_id=tenant_id,
                agent_id=binding.agent_id,
                for_update=True,
            )
            if agent.scope != AgentScope.WORKFLOW_ONLY:
                raise ValueError("Inline workflow agent binding must point to a workflow-only agent")
            binding = find_workflow_composer_binding(
                session,
                tenant_id=tenant_id,
                workflow_id=workflow_id,
                node_id=node_id,
                for_update=True,
            )
            if binding is None:
                raise ValueError("Workflow agent binding not found")
            if binding.agent_id != agent.id or binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT:
                raise WorkflowComposerBindingChangedError
            current_snapshot = find_agent_snapshot(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                version_id=binding.current_snapshot_id,
            )
            if current_snapshot is None:
                raise AgentComposerSnapshotMissingError
            normal_draft = find_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                for_update=True,
            )
            current_soul = AgentSoulConfig.model_validate(
                normal_draft.config_snapshot_dict
                if normal_draft is not None and normal_draft.base_snapshot_id == current_snapshot.id
                else current_snapshot.config_snapshot_dict
            )
            agent_soul = preserve_omitted_config_files(payload.agent_soul, current_soul)
            version = create_composer_snapshot(
                session=session,
                tenant_id=current_snapshot.tenant_id,
                agent_id=current_snapshot.agent_id,
                previous_snapshot_id=current_snapshot.id,
                home_snapshot_id=current_snapshot.home_snapshot_id,
                account_id=account_id,
                agent_soul=agent_soul,
                operation=AgentConfigRevisionOperation.SAVE_CURRENT_VERSION,
                version_note=payload.version_note,
            )
            agent.active_config_snapshot_id = version.id
            agent.active_config_has_model = agent_soul_has_model(agent_soul)
            agent.active_config_is_published = True
            agent.updated_by = account_id
            binding.current_snapshot_id = version.id
            if normal_draft is not None and rebase_workflow_only_normal_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft=normal_draft,
                snapshot=version,
                updated_by=account_id,
            ):
                session.flush()
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        binding.updated_by = account_id
        return binding

    agent_soul = payload.agent_soul or AgentSoulConfig()
    agent, snapshot = create_workflow_only_agent(
        session=session,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=workflow_id,
        node_id=node_id,
        account_id=account_id,
        agent_soul=agent_soul,
    )
    binding = WorkflowAgentNodeBinding(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=workflow_id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id=node_id,
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config=payload.node_job or WorkflowNodeJobConfig(),
        created_by=account_id,
        updated_by=account_id,
    )
    session.add(binding)
    session.flush()
    return binding


def _switch_roster_binding_to_inline_agent(
    *,
    session: Session,
    tenant_id: str,
    app_id: str,
    workflow_id: str,
    node_id: str,
    account_id: str,
    binding: WorkflowAgentNodeBinding,
    payload: ComposerSavePayload,
) -> WorkflowAgentNodeBinding:
    """Stage a fresh inline Agent for the admitted roster binding in the caller's transaction."""
    if payload.binding and (payload.binding.agent_id or payload.binding.current_snapshot_id):
        raise ValueError("Start from Scratch must not provide an existing inline agent binding.")

    agent_soul = payload.agent_soul or AgentSoulConfig()
    agent, snapshot = create_workflow_only_agent(
        session=session,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=workflow_id,
        node_id=node_id,
        account_id=account_id,
        agent_soul=agent_soul,
    )
    binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    binding.agent_id = agent.id
    binding.current_snapshot_id = snapshot.id
    binding.node_job_config = payload.node_job or binding.node_job_config
    binding.updated_by = account_id
    session.flush()
    return binding


def stage_workflow_session_policy(*, workflow: Workflow, binding: WorkflowAgentNodeBinding) -> None:
    """Write a saved node's session policy into the same locked draft graph.

    Preconditions: workflow and binding share the admitted owner and the
    owning draft is locked. Postconditions: matching node session fields
    equal the trusted job; other graph data and session resources remain
    unchanged. Missing graph nodes do not create new nodes.
    """
    node_job = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
    graph = workflow.graph_dict
    for node in graph.get("nodes", []):
        if isinstance(node, dict) and node.get("id") == binding.node_id and isinstance(node.get("data"), dict):
            apply_workflow_agent_session_policy_to_node_data(node_data=node["data"], node_job=node_job)
            if (
                binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                and binding.current_snapshot_id
                and isinstance(node["data"].get("agent_binding"), dict)
                and node["data"]["agent_binding"].get("binding_type") == WorkflowAgentBindingType.INLINE_AGENT.value
            ):
                node["data"]["agent_binding"]["agent_id"] = binding.agent_id
                node["data"]["agent_binding"]["current_snapshot_id"] = binding.current_snapshot_id
    workflow.graph = json.dumps(graph)


def _copy_roster_snapshot_to_binding(
    session: Session,
    *,
    binding: WorkflowAgentNodeBinding,
    app_id: str,
    account_id: str,
    source_agent_id: str,
    source_snapshot_id: str | None,
) -> tuple[Agent, AgentConfigSnapshot]:
    """Stage a snapshot and Skill copy for the admitted draft binding in the caller's transaction."""
    tenant_id = binding.tenant_id
    if binding.binding_type != WorkflowAgentBindingType.ROSTER_AGENT:
        raise WorkflowComposerCopyRejectedError("Workflow agent node must be bound to a roster agent.")
    if binding.agent_id != source_agent_id:
        raise WorkflowComposerCopyRejectedError("Source agent does not match the current workflow node binding.")

    source = find_composer_agent(
        session, tenant_id=tenant_id, agent_id=source_agent_id, agent_kind=AgentKind.DIFY_AGENT
    )
    if source is None:
        raise AgentComposerAgentMissingError
    if source.scope != AgentScope.ROSTER or source.status == AgentStatus.ARCHIVED:
        raise WorkflowComposerCopyRejectedError("Source agent must be an active roster agent.")
    if not agent_has_workflow_callable_active_snapshot(session=session, agent=source):
        raise WorkflowComposerCopyRejectedError("Source agent must have a published config snapshot.")
    source_version = find_agent_snapshot(
        session=session, tenant_id=tenant_id, agent_id=source.id, version_id=source.active_config_snapshot_id
    )
    if source_version is None:
        raise AgentComposerSnapshotMissingError
    if source_snapshot_id and source_snapshot_id != source_version.id:
        raise WorkflowComposerSourceSnapshotChangedError

    agent, version = create_workflow_only_agent(
        session,
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=binding.workflow_id,
        node_id=binding.node_id,
        account_id=account_id,
        agent_soul=AgentSoulConfig.model_validate(source_version.config_snapshot_dict),
        name=source.name,
        description=source.description,
        role=source.role,
        icon_type=source.icon_type,
        icon=source.icon,
        icon_background=source.icon_background,
    )
    copy_agent_bindings(
        session,
        tenant_id=tenant_id,
        source_agent_id=source.id,
        source_snapshot_id=source_version.id,
        target_agent_id=agent.id,
        target_snapshot_id=version.id,
        user_id=account_id,
    )
    binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    binding.agent_id = agent.id
    binding.current_snapshot_id = version.id
    binding.updated_by = account_id
    session.flush()

    return agent, version


def find_composer_snippet_id(session: Session, *, tenant_id: str, snippet_id: str) -> str | None:
    """Return the snippet ID if it belongs to the tenant, with no writes."""
    return session.scalar(
        select(CustomizedSnippet.id).where(CustomizedSnippet.tenant_id == tenant_id, CustomizedSnippet.id == snippet_id)
    )


def require_workflow_composer_target(session: Session, *, tenant_id: str, target: WorkflowComposerTarget) -> str:
    """Return the owned App or Snippet ID, preserving the target-specific missing errors."""
    if target.kind == WorkflowComposerTargetKind.SNIPPET:
        snippet_id = find_composer_snippet_id(session, tenant_id=tenant_id, snippet_id=target.id)
        if snippet_id is None:
            raise WorkflowComposerSnippetMissingError
        return snippet_id

    app = find_console_app(session, workspace_id=tenant_id, app_id=target.id)
    if app is None:
        raise WorkflowComposerAppMissingError
    if AppMode.value_of(app.mode) not in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT):
        raise WorkflowComposerAppMissingError("App mode is not in the supported list: {'workflow', 'advanced-chat'}")
    return app.id


def require_workflow_composer_draft(
    session: Session, *, tenant_id: str, app_id: str, for_update: bool = False
) -> Workflow:
    """Return the owned draft or raise ValueError. A locking read refreshes it without autoflush."""
    stmt = (
        select(Workflow)
        .where(
            Workflow.tenant_id == tenant_id,
            Workflow.app_id == app_id,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
        .limit(1)
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True, autoflush=False)
    workflow = session.scalar(stmt)
    if workflow is None:
        raise ValueError("Draft workflow not found")
    return workflow


def find_workflow_composer_binding(
    session: Session, *, tenant_id: str, workflow_id: str, node_id: str, for_update: bool = False
) -> WorkflowAgentNodeBinding | None:
    """Read only the draft node binding, optionally locking and refreshing it for a caller-owned write."""
    stmt = select(WorkflowAgentNodeBinding).where(
        WorkflowAgentNodeBinding.tenant_id == tenant_id,
        WorkflowAgentNodeBinding.workflow_id == workflow_id,
        WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
        WorkflowAgentNodeBinding.node_id == node_id,
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True, autoflush=False)
    return session.scalar(stmt.limit(1))


def read_workflow_composer_state(
    *,
    session: Session,
    tenant_id: str,
    app_id: str,
    node_id: str,
    account_id: str | None = None,
    snapshot_id: str | None = None,
) -> WorkflowComposerState:
    """Materialize the owned draft node in the caller's transaction, staging any needed Build conversation.

    The caller admits the App or Snippet and owns commit and rollback. Explicit
    snapshots must belong to the bound Agent and its expected scope.
    """
    workflow = require_workflow_composer_draft(
        session, tenant_id=tenant_id, app_id=app_id, for_update=snapshot_id is None
    )
    binding = find_workflow_composer_binding(session, tenant_id=tenant_id, workflow_id=workflow.id, node_id=node_id)
    if binding is None:
        if snapshot_id:
            raise AgentComposerSnapshotMissingError
        node_job = WorkflowNodeJobConfig()
        return WorkflowComposerState(
            app_id=app_id,
            workflow_id=workflow.id,
            node_id=node_id,
            agent_soul=AgentSoulConfig().model_dump(mode="json"),
            node_job=node_job.model_dump(mode="json"),
            effective_declared_outputs=_composer_outputs(node_job),
        )

    agent = find_composer_agent(
        session,
        tenant_id=tenant_id,
        agent_id=binding.agent_id,
        for_update=snapshot_id is None,
        allow_disabled=binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT,
    )
    # A retained draft reference identifies a node to repair, never a grant
    # to load an archived or unpublished Agent's current or historical Soul.
    if (
        binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        and agent is not None
        and (
            agent.agent_kind != AgentKind.DIFY_AGENT
            or agent.scope != AgentScope.ROSTER
            or agent.status == AgentStatus.ARCHIVED
            or not agent_has_workflow_callable_active_snapshot(session=session, agent=agent)
        )
    ):
        agent = None
    version = _select_workflow_composer_snapshot(session, tenant_id, binding, agent, snapshot_id)
    return project_workflow_composer_state(
        session,
        binding=binding,
        agent=agent,
        version=version,
        account_id=account_id,
        include_draft_files=snapshot_id is None,
    )


def _select_workflow_composer_snapshot(
    session: Session,
    tenant_id: str,
    binding: WorkflowAgentNodeBinding,
    agent: Agent | None,
    snapshot_id: str | None,
) -> AgentConfigSnapshot | None:
    """Resolve a valid explicit version or optionally read the bound Agent's default version."""
    if snapshot_id:
        if agent is None:
            raise AgentComposerSnapshotMissingError
        if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT:
            if agent.scope != AgentScope.ROSTER:
                raise AgentComposerSnapshotMissingError
        elif binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
            if (
                agent.scope != AgentScope.WORKFLOW_ONLY
                or agent.app_id != binding.app_id
                or agent.workflow_id != binding.workflow_id
                or agent.workflow_node_id != binding.node_id
            ):
                raise AgentComposerSnapshotMissingError
        else:
            raise AgentComposerSnapshotMissingError
        snapshot = find_agent_snapshot(session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=snapshot_id)
        if snapshot is None:
            raise AgentComposerSnapshotMissingError
        return snapshot
    if agent is None:
        return None
    version_id = (
        agent.active_config_snapshot_id
        if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        else binding.current_snapshot_id
    )
    return find_agent_snapshot(session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=version_id)


def project_workflow_composer_state(
    session: Session,
    *,
    binding: WorkflowAgentNodeBinding,
    agent: Agent | None,
    version: AgentConfigSnapshot | None,
    account_id: str | None,
    include_draft_files: bool,
) -> WorkflowComposerState:
    """Detach the admitted node's state after staging any Build conversation in the caller's transaction."""
    conversation_id = _prepare_inline_build_conversation(session, binding=binding, agent=agent, account_id=account_id)
    message_count = (
        count_agent_debug_conversation_messages(session, conversation_id=conversation_id) if conversation_id else 0
    )
    identity = composer_identity(agent) if agent is not None else None
    snapshot = composer_snapshot(version)
    soul = _read_workflow_agent_soul(session, agent=agent, version=version, include_draft_files=include_draft_files)
    node_job = binding.node_job_config_dict
    outputs = _composer_outputs(WorkflowNodeJobConfig.model_validate(node_job))
    return WorkflowComposerState(
        app_id=binding.app_id,
        workflow_id=binding.workflow_id,
        node_id=binding.node_id,
        agent_soul=soul,
        node_job=node_job,
        effective_declared_outputs=outputs,
        agent=identity,
        active_config_snapshot=snapshot,
        binding=WorkflowComposerBinding(
            id=binding.id,
            binding_type=binding.binding_type.value,
            agent_id=binding.agent_id,
            current_snapshot_id=version.id if version is not None else binding.current_snapshot_id,
            workflow_id=binding.workflow_id,
            node_id=binding.node_id,
        ),
        locked=agent is not None and agent.scope == AgentScope.ROSTER,
        impact_summary=read_workflow_agent_impact(session, tenant_id=binding.tenant_id, current_snapshot_id=version.id)
        if version is not None
        else None,
        backing_app_id=agent.backing_app_id if agent is not None else None,
        debug_conversation_id=conversation_id,
        debug_conversation_message_count=message_count,
        config_revision=read_composer_revision(
            session,
            tenant_id=binding.tenant_id,
            scope=workflow_composer_scope(binding.id)
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            else agent_composer_scope(agent.id)
            if agent is not None
            else workflow_composer_scope(binding.id),
        ),
    )


def _prepare_inline_build_conversation(
    session: Session, *, binding: WorkflowAgentNodeBinding, agent: Agent | None, account_id: str | None
) -> str | None:
    """Stage the editor's inline conversation or raise if its active Agent is unavailable."""
    if (
        not account_id
        or agent is None
        or binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT
        or agent.scope != AgentScope.WORKFLOW_ONLY
    ):
        return None
    conversation_id = get_or_create_agent_build_conversation(
        session, tenant_id=binding.tenant_id, agent_id=agent.id, account_id=account_id
    )
    if conversation_id is None:
        raise AgentComposerAgentMissingError
    return conversation_id


def _read_workflow_agent_soul(
    session: Session, *, agent: Agent | None, version: AgentConfigSnapshot | None, include_draft_files: bool
) -> dict[str, object]:
    """Overlay shared draft files only when they belong to the displayed inline snapshot."""
    if version is None:
        return AgentSoulConfig().model_dump(mode="json")
    soul: dict[str, object] = {**version.config_snapshot_dict, "app_features": {}, "app_variables": []}
    if include_draft_files and agent is not None and agent.scope == AgentScope.WORKFLOW_ONLY:
        draft = find_agent_draft(
            session=session,
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
        )
        if draft is not None and draft.base_snapshot_id == version.id:
            soul["config_files"] = draft.config_snapshot_dict.get("config_files", [])
    return soul


def _composer_outputs(node_job: WorkflowNodeJobConfig) -> list[dict[str, object]]:
    """Include custom declarations and system outputs enabled by the stored job."""
    return [
        output.model_dump(mode="json")
        for output in effective_declared_outputs(node_job.declared_outputs, node_job.output_routes)
    ]


def read_workflow_agent_impact(
    session: Session, *, tenant_id: str, current_snapshot_id: str | None
) -> WorkflowAgentImpact:
    """Return detached references to the snapshot or its roster Agent in the given tenant.

    A missing snapshot selection has no impact. Use the caller's transaction so a
    Composer save can also report bindings it has flushed but has yet to commit.
    """
    if current_snapshot_id is None:
        return {"current_snapshot_id": None, "workflow_node_count": 0, "bindings": []}

    agent_id = session.scalar(
        select(AgentConfigSnapshot.agent_id)
        .where(AgentConfigSnapshot.tenant_id == tenant_id, AgentConfigSnapshot.id == current_snapshot_id)
        .limit(1)
    )
    predicates = [WorkflowAgentNodeBinding.current_snapshot_id == current_snapshot_id]
    if agent_id:
        predicates.append(
            (WorkflowAgentNodeBinding.agent_id == agent_id)
            & (WorkflowAgentNodeBinding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT)
        )
    rows = session.execute(
        select(
            WorkflowAgentNodeBinding.app_id, WorkflowAgentNodeBinding.workflow_id, WorkflowAgentNodeBinding.node_id
        ).where(WorkflowAgentNodeBinding.tenant_id == tenant_id, or_(*predicates))
    )
    bindings: list[WorkflowAgentReference] = [
        {"app_id": app_id, "workflow_id": workflow_id, "node_id": node_id} for app_id, workflow_id, node_id in rows
    ]
    return {
        "current_snapshot_id": current_snapshot_id,
        "workflow_node_count": len(bindings),
        "bindings": bindings,
    }
