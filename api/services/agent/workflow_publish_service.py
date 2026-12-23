from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from functools import cache
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from core.db.session_factory import sessionmaker_for
from core.workflow.nodes.agent_v2.validators import (
    UnavailableRosterAgentError,
    WorkflowAgentNodeValidationError,
    WorkflowAgentNodeValidator,
    retains_draft_roster_binding,
)
from libs.uuid_utils import canonical_uuid_or_none
from models.account import TenantAccountJoin
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentSoulConfig,
    WorkflowNodeJobConfig,
    WorkflowOutputRoutes,
    WorkflowPreviousNodeOutputRef,
)
from models.workflow import Workflow
from repositories.agent.composer_candidate_repository import (
    advance_composer_revision,
    is_managed_composer,
    workflow_composer_scope,
)
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from repositories.agent_call_publication import check_call_agents, require_valid_call_agents
from repositories.app.availability import agent_quota_disabled
from repositories.external_agents.workflow_bindings import project_external_bindings, sync_external_bindings
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import InvalidComposerConfigError
from services.agent.prompt_mentions import (
    extract_workflow_node_output_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from services.agent.session_policy import (
    apply_workflow_agent_session_policy_to_node_data,
    merge_workflow_agent_session_policy,
)
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.agent.tool_parameters import REMEDIATION
from services.agent.tool_validation import ToolIssue, validate_tools
from services.agent_call_publication import (
    CallAgentCheckSource,
    CallAgentFindingReason,
    CallAgentPublicationError,
    PublicationCheckResult,
    incomplete_publication_check,
)
from services.entities.agent_entities import (
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerSoulLockPayload,
    ComposerVariant,
)
from services.external_agents.workflow_portability import iter_external_nodes
from services.file_reference_parser import added_trusted_upload_file_ids, trusted_upload_file_ids


class _InlineAgentUnavailableError(ValueError):
    pass


class _InlineAgentOwnershipError(ValueError):
    pass


class _InlineAgentSnapshotError(ValueError):
    pass


def _graph_reference(session: Session, value: str, field: str) -> str:
    """Validate graph-supplied IDs before native UUID binds, preserving legacy text-column IDs."""
    if not session.get_bind().dialect.supports_native_uuid:
        return value
    reference = canonical_uuid_or_none(value)
    if reference is None:
        raise WorkflowAgentNodeValidationError(f"Invalid Workflow Agent {field}.")
    return reference


class WorkflowAgentPublishService:
    """Validate and freeze Workflow Agent v2 bindings during workflow publish."""

    _DRAFT_WORKFLOW_VERSION = Workflow.VERSION_DRAFT
    _AGENT_BINDING_KEY = "agent_binding"
    _AGENT_TASK_KEY = "agent_task"
    _AGENT_DECLARED_OUTPUTS_KEY = "agent_declared_outputs"
    _AGENT_OUTPUT_ROUTES_KEY = "agent_output_routes"

    @classmethod
    def project_draft_bindings_to_graph(
        cls, *, session: Session, draft_workflow: Workflow, binding_version: str = Workflow.VERSION_DRAFT
    ) -> dict[str, Any]:
        """Return the workflow graph with persisted Agent binding fields projected into node data.

        Reads the binding rows of ``binding_version``. The default is the draft;
        a DSL export passes the exported workflow's own version.

        Workflow draft graph is the front-end's editing source of truth, while
        runtime/publish reads WorkflowAgentNodeBinding. This
        response-only projection keeps reads aligned without writing binding
        details back into the stored graph JSON.

        Preconditions: the caller has admitted the workflow owner and binding
        version. Postconditions: copied node session fields equal the persisted
        jobs and cannot come from untrusted graph generation values; the input
        workflow graph and live session resources are not modified.
        """
        graph = project_external_bindings(
            session=session,
            workflow=draft_workflow,
            graph=copy.deepcopy(draft_workflow.graph_dict),
            binding_version=binding_version,
        )
        agent_nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(graph))
        if not agent_nodes:
            return graph

        bindings = session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == binding_version,
                WorkflowAgentNodeBinding.node_id.in_(list(agent_nodes.keys())),
            )
        ).all()
        roster_ids = {
            binding.agent_id
            for binding in bindings
            if binding_version == Workflow.VERSION_DRAFT
            and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            and binding.agent_id
        }
        available = (
            set(
                session.scalars(
                    select(Agent.id).where(
                        Agent.tenant_id == draft_workflow.tenant_id,
                        Agent.id.in_(roster_ids),
                        Agent.scope == AgentScope.ROSTER,
                        Agent.agent_kind == AgentKind.DIFY_AGENT,
                        Agent.status == AgentStatus.ACTIVE,
                        workflow_callable_active_snapshot_filter(),
                    )
                )
            )
            if roster_ids
            else set()
        )
        for binding in bindings:
            node_data = agent_nodes.get(binding.node_id)
            if not isinstance(node_data, dict):
                continue
            graph_binding = node_data.get(cls._AGENT_BINDING_KEY)
            is_pending_inline_graph_binding = (
                isinstance(graph_binding, Mapping)
                and graph_binding.get("binding_type") == WorkflowAgentBindingType.INLINE_AGENT.value
                and (not graph_binding.get("agent_id") or not graph_binding.get("current_snapshot_id"))
            )
            if not is_pending_inline_graph_binding or binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
                node_data[cls._AGENT_BINDING_KEY] = {
                    "binding_type": binding.binding_type.value,
                    "agent_id": binding.agent_id,
                    "current_snapshot_id": binding.current_snapshot_id,
                }
                if binding.agent_id in roster_ids and binding.agent_id not in available:
                    node_data[cls._AGENT_BINDING_KEY]["is_unavailable"] = True
            node_job = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
            apply_workflow_agent_session_policy_to_node_data(node_data=node_data, node_job=node_job)
            if node_job.workflow_prompt is not None:
                node_data[cls._AGENT_TASK_KEY] = node_job.workflow_prompt
            node_data[cls._AGENT_OUTPUT_ROUTES_KEY] = node_job.output_routes.model_dump(mode="json")
            node_data[cls._AGENT_DECLARED_OUTPUTS_KEY] = [
                output.model_dump(mode="json") for output in node_job.declared_outputs
            ]
        return graph

    @classmethod
    def prepare_tool_checks(cls, *, session: Session, tenant_id: str, app_id: str) -> dict[str, list[ToolIssue]]:
        """Check detached immutable snapshots before taking the draft write lock.

        A concurrent binding change cannot publish an unchecked snapshot: the locked
        pass below requires the effective snapshot ID to have a matching result.
        """
        app_id = _graph_reference(session, app_id, "app_id")
        sessions = sessionmaker_for(session)
        with sessions() as reader:
            draft = reader.scalar(
                select(Workflow).where(
                    Workflow.tenant_id == tenant_id,
                    Workflow.app_id == app_id,
                    Workflow.version == Workflow.VERSION_DRAFT,
                )
            )
            if draft is None:
                return {}
            souls = {
                snapshot.id: AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
                for binding in cls._publish_bindings(session=reader, draft_workflow=draft)
                if (snapshot := cls._publish_snapshot(session=reader, binding=binding)) is not None
            }
        catalog = AgentToolCatalog(AgentToolCatalogRepository(sessions))
        try:
            for soul in souls.values():
                catalog.require_app_access(tenant_id, soul)
        except InvalidComposerConfigError as exc:
            raise WorkflowAgentNodeValidationError(exc.description) from exc
        # The cache lives for one publication and never crosses a workspace or request.
        lookup = cache(catalog)
        return {key: validate_tools(tenant_id, soul, lookup) for key, soul in souls.items()}

    @classmethod
    def validate_agent_nodes_for_publish(
        cls, *, session: Session, draft_workflow: Workflow, tool_checks: dict[str, list[ToolIssue]] | None = None
    ) -> None:
        """Check the exact locked source releases before staging any new Workflow version.

        The caller owns the draft lock and the transaction. Source Agent locks
        remain held through binding copy, so a Roster source cannot switch its
        active release between validation and freezing the published binding.
        """
        try:
            sources = cls._call_agent_check_sources(session=session, draft_workflow=draft_workflow, lock=True)
        except (SQLAlchemyError, ValueError) as exc:
            raise CallAgentPublicationError(incomplete_publication_check()) from exc
        require_valid_call_agents(session, tenant_id=draft_workflow.tenant_id, sources=sources)
        WorkflowAgentNodeValidator.validate_published_workflow(session=session, workflow=draft_workflow)
        for binding in cls._publish_bindings(session=session, draft_workflow=draft_workflow):
            snapshot = cls._publish_snapshot(session=session, binding=binding)
            if snapshot is not None:
                cls._validate_binding_composer_config_for_publish(
                    session=session,
                    binding=binding,
                    snapshot=snapshot,
                    tool_checks=tool_checks or {},
                )

    @classmethod
    def check_call_agent_references(cls, *, session: Session, draft_workflow: Workflow) -> PublicationCheckResult:
        """Return the same direct-reference report for Checklist without changing configuration."""
        try:
            sources = cls._call_agent_check_sources(session=session, draft_workflow=draft_workflow, lock=False)
        except (SQLAlchemyError, ValueError):
            return incomplete_publication_check()
        return check_call_agents(session, tenant_id=draft_workflow.tenant_id, sources=sources)

    @classmethod
    def _call_agent_check_sources(
        cls, *, session: Session, draft_workflow: Workflow, lock: bool
    ) -> tuple[CallAgentCheckSource, ...]:
        """Select persisted inline snapshots or current published Roster snapshots, never source drafts.

        Missing unconfigured nodes remain owned by existing Workflow validation.
        An existing binding whose authoritative source cannot be read contributes
        an incomplete source instead of a fabricated asset-deletion finding.
        """
        nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(draft_workflow.graph_dict))
        if not nodes:
            return ()
        statement = (
            select(WorkflowAgentNodeBinding)
            .where(
                WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == draft_workflow.version,
                WorkflowAgentNodeBinding.node_id.in_(tuple(nodes)),
            )
            .order_by(WorkflowAgentNodeBinding.node_id, WorkflowAgentNodeBinding.id)
        )
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True, autoflush=False)
        bindings = tuple(session.scalars(statement))
        identifiers = tuple(sorted({binding.agent_id for binding in bindings if binding.agent_id}))
        agents_query = (
            select(Agent)
            .where(
                Agent.tenant_id == draft_workflow.tenant_id,
                Agent.id.in_(identifiers),
            )
            .order_by(Agent.id)
        )
        if lock:
            agents_query = agents_query.with_for_update().execution_options(populate_existing=True, autoflush=False)
        agents = {agent.id: agent for agent in session.scalars(agents_query)}
        sources: list[CallAgentCheckSource] = []
        for binding in bindings:
            agent = agents.get(binding.agent_id or "")
            if agent is not None and agent.agent_kind != AgentKind.DIFY_AGENT:
                agent = None
            title = nodes[binding.node_id].get("title")
            snapshot_id = None
            soul = None
            roster_issue = None
            if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT and (
                agent is None or agent.status != AgentStatus.ACTIVE
            ):
                roster_issue = CallAgentFindingReason.DELETED
            elif agent is not None:
                try:
                    if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT:
                        _, snapshot_id = cls._resolve_roster_agent_graph_binding(
                            session=session,
                            draft_workflow=draft_workflow,
                            node_id=binding.node_id,
                            agent_id=agent.id,
                        )
                    elif binding.current_snapshot_id is not None:
                        cls._resolve_inline_agent_graph_binding(
                            session=session,
                            draft_workflow=draft_workflow,
                            node_id=binding.node_id,
                            agent_id=agent.id,
                            current_snapshot_id=binding.current_snapshot_id,
                        )
                        snapshot_id = binding.current_snapshot_id
                    if snapshot_id is not None:
                        snapshot = session.scalar(
                            select(AgentConfigSnapshot).where(
                                AgentConfigSnapshot.tenant_id == binding.tenant_id,
                                AgentConfigSnapshot.agent_id == agent.id,
                                AgentConfigSnapshot.id == snapshot_id,
                            )
                        )
                        if snapshot is not None and snapshot.config_snapshot is not None:
                            soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
                except UnavailableRosterAgentError:
                    roster_issue = CallAgentFindingReason.UNPUBLISHED
                except ValueError:
                    # Known binding plus an unreadable/mismatched source cannot
                    # complete the child-reference check. Preserve its identity.
                    soul = None
            # The publication path keeps its deterministic node validation error
            # (HTTP 400). Checklist must still identify this node before publish.
            if not lock or roster_issue is None:
                sources.append(
                    CallAgentCheckSource(
                        agent_id=binding.agent_id,
                        soul=soul,
                        node_id=binding.node_id,
                        node_title=title if isinstance(title, str) else None,
                        source_name=agent.name if agent is not None and roster_issue is None else None,
                        source_version_id=snapshot_id,
                        maintainer_id=(agent.updated_by or agent.created_by)
                        if agent is not None and roster_issue is None
                        else None,
                        inline=binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT,
                        roster_issue=roster_issue,
                    )
                )
        return tuple(sources)

    @classmethod
    def validate_agent_nodes_for_draft_sync(cls, *, session: Session, draft_workflow: Workflow) -> None:
        WorkflowAgentNodeValidator.validate_draft_workflow(session=session, workflow=draft_workflow)

    @classmethod
    def _publish_bindings(cls, *, session: Session, draft_workflow: Workflow) -> list[WorkflowAgentNodeBinding]:
        node_ids = {
            node_id for node_id, _node_data in WorkflowAgentNodeValidator.iter_agent_v2_nodes(draft_workflow.graph_dict)
        }
        if not node_ids:
            return []

        bindings = session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == draft_workflow.version,
                WorkflowAgentNodeBinding.node_id.in_(node_ids),
            )
        ).all()
        return list(bindings)

    @staticmethod
    def _publish_snapshot(*, session: Session, binding: WorkflowAgentNodeBinding) -> AgentConfigSnapshot | None:
        if not binding.agent_id:
            return None

        agent = session.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == binding.tenant_id,
                Agent.id == binding.agent_id,
            )
            .limit(1)
        )
        if agent is None:
            return None

        snapshot_id = (
            agent.active_config_snapshot_id
            if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            else binding.current_snapshot_id
        )
        if snapshot_id is None:
            return None

        return session.scalar(
            select(AgentConfigSnapshot)
            .where(
                AgentConfigSnapshot.tenant_id == binding.tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
                AgentConfigSnapshot.id == snapshot_id,
            )
            .limit(1)
        )

    @classmethod
    def _validate_binding_composer_config_for_publish(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        snapshot: AgentConfigSnapshot,
        tool_checks: dict[str, list[ToolIssue]],
    ) -> None:
        snapshot_id = snapshot.id
        agent_soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        node_job = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)
        payload = ComposerSavePayload.model_construct(
            variant=ComposerVariant.WORKFLOW,
            save_strategy=ComposerSaveStrategy.NODE_JOB_ONLY,
            soul_lock=ComposerSoulLockPayload(locked=False),
            agent_soul=agent_soul,
            node_job=node_job,
        )
        ComposerConfigValidator.validate_publish_payload(payload)
        if any(tool.enabled for tool in agent_soul.tools.dify_tools):
            if snapshot_id not in tool_checks:
                raise WorkflowAgentNodeValidationError("Agent tools changed during validation. Retry publication.")
            for issue in tool_checks[snapshot_id]:
                if issue.blocking:
                    raise WorkflowAgentNodeValidationError(
                        f"Agent node {binding.node_id}: {issue.code} ({issue.tool_name or 'provider'}). "
                        f"{REMEDIATION[issue.code]}"
                    )
        cls._require_config_asset_refs_resolved_for_publish(
            session=session,
            binding=binding,
            snapshot_id=snapshot_id,
            agent_soul=agent_soul,
        )

    @classmethod
    def _require_config_asset_refs_resolved_for_publish(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        snapshot_id: str,
        agent_soul: AgentSoulConfig,
    ) -> None:
        from services.agent.prompt_mentions import MentionKind, parse_prompt_mentions
        from services.skill_management_service import SkillManagementService

        mentions = parse_prompt_mentions(agent_soul.prompt.system_prompt)
        configured_skill_names = {item.name for item in agent_soul.config_skills if not item.is_missing}
        has_unresolved_skill_ref = any(
            mention.kind == MentionKind.SKILL and mention.ref_id not in configured_skill_names for mention in mentions
        )
        if has_unresolved_skill_ref and binding.agent_id is not None:
            configured_skill_names.update(
                str(item["name"])
                for item in SkillManagementService(session=session).list_runtime_agent_skills(
                    tenant_id=binding.tenant_id,
                    agent_id=binding.agent_id,
                    config_snapshot_id=snapshot_id,
                )
            )
        configured_file_names = {item.name for item in agent_soul.config_files if not item.is_missing}
        missing_refs: list[str] = []
        for mention in mentions:
            if mention.kind not in {MentionKind.SKILL, MentionKind.FILE}:
                continue
            ref_name = mention.ref_id
            if mention.kind == MentionKind.SKILL and ref_name not in configured_skill_names:
                missing_refs.append(f"skill_ref_dangling: skill '{mention.label or ref_name}' is not configured.")
            if mention.kind == MentionKind.FILE and ref_name not in configured_file_names:
                missing_refs.append(f"file_ref_dangling: file '{mention.label or ref_name}' is not configured.")
        if missing_refs:
            raise WorkflowAgentNodeValidationError(
                f"Workflow Agent node {binding.node_id} has invalid Agent Soul config refs: {'; '.join(missing_refs)}"
            )

    @classmethod
    def sync_agent_bindings_for_draft(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        account_id: str,
    ) -> set[str]:
        """Synchronize admitted graph edits with binding-owned node jobs.

        Preconditions: the caller holds the owning draft row lock, or is creating
        a new draft in its transaction. Postconditions: each persisted session
        policy comes from trusted binding state plus an explicitly validated mode;
        graph generations are server-owned and match the saved node jobs. No
        working session resource is retired by a mode change. Failures leave
        commit or rollback to the caller.
        """
        graph = draft_workflow.graph_dict
        agent_nodes = dict(WorkflowAgentNodeValidator.iter_agent_v2_nodes(graph))
        external_node_ids = {identifier for identifier, _data in iter_external_nodes(graph)}
        existing_bindings = list(
            session.scalars(
                select(WorkflowAgentNodeBinding)
                .where(
                    WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                    WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                    WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                    WorkflowAgentNodeBinding.workflow_version == cls._DRAFT_WORKFLOW_VERSION,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        existing_by_node_id = {binding.node_id: binding for binding in existing_bindings}
        if external_node_ids:
            role = session.scalar(
                select(TenantAccountJoin.role).where(
                    TenantAccountJoin.tenant_id == draft_workflow.tenant_id,
                    TenantAccountJoin.account_id == account_id,
                )
            )
            if role not in {"owner", "admin", "editor"}:
                raise ValueError("Workspace editor access is required to bind an External Agent.")
        retirement_candidates: set[str] = set()

        for binding in existing_bindings:
            if binding.node_id not in agent_nodes and binding.node_id not in external_node_ids:
                if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id:
                    retirement_candidates.add(binding.agent_id)
                session.delete(binding)

        for node_id, node_data in agent_nodes.items():
            binding_payload = node_data.get(cls._AGENT_BINDING_KEY)
            if binding_payload is None:
                continue
            if not isinstance(binding_payload, Mapping):
                raise ValueError(f"Workflow Agent node {node_id} has invalid agent_binding.")
            if isinstance(binding_payload, dict):
                binding_payload.pop("is_unavailable", None)
            if binding_payload.get("binding_type") == WorkflowAgentBindingType.INLINE_AGENT.value and (
                not binding_payload.get("agent_id") or not binding_payload.get("current_snapshot_id")
            ):
                continue
            existing_binding = existing_by_node_id.get(node_id)
            replaced_inline_agent_id = (
                existing_binding.agent_id
                if existing_binding is not None
                and existing_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                and existing_binding.agent_id
                else None
            )
            saved_binding = cls._sync_agent_binding_for_node(
                session=session,
                draft_workflow=draft_workflow,
                node_id=node_id,
                node_data=node_data,
                node_binding=binding_payload,
                existing_binding=existing_binding,
                account_id=account_id,
            )
            existing_by_node_id[node_id] = saved_binding
            if (
                replaced_inline_agent_id
                and existing_binding is not None
                and (
                    existing_binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT
                    or existing_binding.agent_id != replaced_inline_agent_id
                )
            ):
                retirement_candidates.add(replaced_inline_agent_id)
        for node_id, node_data in agent_nodes.items():
            binding = existing_by_node_id.get(node_id)
            if isinstance(node_data, dict) and binding is not None:
                apply_workflow_agent_session_policy_to_node_data(
                    node_data=node_data,
                    node_job=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
                )
                if (
                    binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                    and binding.current_snapshot_id
                    and isinstance(node_data.get(cls._AGENT_BINDING_KEY), dict)
                    and node_data[cls._AGENT_BINDING_KEY].get("binding_type")
                    == WorkflowAgentBindingType.INLINE_AGENT.value
                ):
                    node_data[cls._AGENT_BINDING_KEY]["agent_id"] = binding.agent_id
                    node_data[cls._AGENT_BINDING_KEY]["current_snapshot_id"] = binding.current_snapshot_id
            elif isinstance(node_data, dict):
                node_data.pop("agent_session_generation", None)
        draft_workflow.graph = json.dumps(graph)
        sync_external_bindings(session=session, workflow=draft_workflow, account_id=account_id)
        session.flush()
        return retirement_candidates

    @classmethod
    def sync_roster_agent_bindings_for_draft(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        account_id: str,
    ) -> set[str]:
        return cls.sync_agent_bindings_for_draft(
            session=session,
            draft_workflow=draft_workflow,
            account_id=account_id,
        )

    @classmethod
    def _sync_agent_binding_for_node(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        node_id: str,
        node_data: Mapping[str, Any],
        node_binding: Mapping[str, Any],
        existing_binding: WorkflowAgentNodeBinding | None,
        account_id: str,
    ) -> WorkflowAgentNodeBinding:
        """Persist one graph node's binding and return its trusted node job owner.

        Preconditions: the caller owns the locked draft and has admitted the
        graph binding payload. Postconditions: the saved binding has a validated
        node job with a server-owned session generation. Only unchanged, already
        bound draft roster references may remain unavailable. Managed inline
        config and node-job changes require revision-aware Composer writes;
        graph autosave may echo their current state but cannot roll it back.
        """
        binding_type = node_binding.get("binding_type")
        agent_id = node_binding.get("agent_id")
        if not isinstance(agent_id, str) or not agent_id:
            raise ValueError(f"Workflow Agent node {node_id} agent binding requires agent_id.")
        agent_id = _graph_reference(session, agent_id, "agent_id")

        node_job_config = cls._node_job_config_from_node_data(
            existing_binding=existing_binding,
            node_data=node_data,
        )
        previous_node_job = existing_binding.node_job_config_dict if existing_binding is not None else None
        previous_inline_state = (
            (
                existing_binding.agent_id,
                existing_binding.current_snapshot_id,
                WorkflowNodeJobConfig.model_validate(existing_binding.node_job_config_dict),
            )
            if existing_binding is not None and existing_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            else None
        )
        if (
            existing_binding is not None
            and existing_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            and binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
            and agent_id != existing_binding.agent_id
            and is_managed_composer(
                session, tenant_id=draft_workflow.tenant_id, scope=workflow_composer_scope(existing_binding.id)
            )
        ):
            raise WorkflowAgentNodeValidationError(
                "The managed inline Agent changed. Reload and save through its revision-aware Composer."
            )

        managed_inline_same_agent = (
            existing_binding is not None
            and existing_binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            and binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
            and agent_id == existing_binding.agent_id
            and is_managed_composer(
                session, tenant_id=draft_workflow.tenant_id, scope=workflow_composer_scope(existing_binding.id)
            )
        )

        if binding_type == WorkflowAgentBindingType.ROSTER_AGENT.value:
            is_existing_roster_binding = (
                existing_binding is not None
                and existing_binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
                and existing_binding.agent_id == agent_id
            )
            try:
                agent, current_snapshot_id = cls._resolve_roster_agent_graph_binding(
                    session=session,
                    draft_workflow=draft_workflow,
                    node_id=node_id,
                    agent_id=agent_id,
                    allow_disabled=is_existing_roster_binding,
                )
                agent_id = agent.id
            except UnavailableRosterAgentError:
                if existing_binding is None or not retains_draft_roster_binding(
                    draft_workflow, node_id, node_binding, existing_binding
                ):
                    raise
                # Preserve the prior pointer as identity only. Runtime and publish
                # independently require a current callable roster release.
                agent_id = existing_binding.agent_id
                current_snapshot_id = existing_binding.current_snapshot_id
            resolved_binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        elif binding_type == WorkflowAgentBindingType.INLINE_AGENT.value:
            raw_current_snapshot_id = node_binding.get("current_snapshot_id")
            if not isinstance(raw_current_snapshot_id, str) or not raw_current_snapshot_id:
                raise ValueError(f"Workflow Agent node {node_id} inline_agent binding requires current_snapshot_id.")
            raw_current_snapshot_id = _graph_reference(session, raw_current_snapshot_id, "current_snapshot_id")
            # Preserve the latest Composer-managed snapshot so stale canvas autosaves
            # cannot silently roll back call_agents or fail node_job/task edits.
            current_snapshot_id = (
                existing_binding.current_snapshot_id
                if managed_inline_same_agent
                and existing_binding is not None
                and existing_binding.current_snapshot_id is not None
                else raw_current_snapshot_id
            )
            try:
                agent = cls._resolve_inline_agent_graph_binding(
                    session=session,
                    draft_workflow=draft_workflow,
                    node_id=node_id,
                    agent_id=agent_id,
                    current_snapshot_id=current_snapshot_id,
                )
            except (_InlineAgentUnavailableError, _InlineAgentOwnershipError):
                existing_agent = cls._resolve_existing_inline_binding_agent(
                    session=session,
                    draft_workflow=draft_workflow,
                    node_id=node_id,
                    existing_binding=existing_binding,
                )
                if existing_agent is not None and existing_binding is not None:
                    agent = existing_agent
                    current_snapshot_id = existing_binding.current_snapshot_id or current_snapshot_id
                else:
                    agent, current_snapshot_id = cls._clone_inline_graph_binding_for_node(
                        session=session,
                        draft_workflow=draft_workflow,
                        node_id=node_id,
                        source_agent_id=agent_id,
                        source_snapshot_id=current_snapshot_id,
                        account_id=account_id,
                    )
            agent_id = agent.id
            resolved_binding_type = WorkflowAgentBindingType.INLINE_AGENT
        else:
            raise ValueError(f"Workflow Agent node {node_id} has unsupported agent_binding type.")

        binding = existing_binding
        if binding is None:
            binding = WorkflowAgentNodeBinding(
                tenant_id=draft_workflow.tenant_id,
                app_id=draft_workflow.app_id,
                workflow_id=draft_workflow.id,
                workflow_version=cls._DRAFT_WORKFLOW_VERSION,
                node_id=node_id,
                binding_type=resolved_binding_type,
                node_job_config=node_job_config,
                created_by=account_id,
            )
            session.add(binding)
        else:
            binding.node_job_config = node_job_config

        binding.binding_type = resolved_binding_type
        binding.agent_id = agent_id
        binding.current_snapshot_id = current_snapshot_id
        binding.binding_epoch = None
        binding.external_job_config = {}
        binding.original_reference = None
        binding.updated_by = account_id
        session.flush()
        inline_state_changed = previous_inline_state is not None and (
            resolved_binding_type != WorkflowAgentBindingType.INLINE_AGENT
            or previous_inline_state != (agent_id, current_snapshot_id, node_job_config)
        )
        if inline_state_changed or (
            previous_inline_state is None and resolved_binding_type == WorkflowAgentBindingType.INLINE_AGENT
        ):
            advance_composer_revision(
                session, tenant_id=draft_workflow.tenant_id, scope=workflow_composer_scope(binding.id)
            )
        added_file_ids = added_trusted_upload_file_ids(
            previous=previous_node_job,
            current=binding.node_job_config_dict,
        )
        if added_file_ids:
            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=draft_workflow.tenant_id,
                upload_file_ids=tuple(added_file_ids),
            )
        return binding

    @classmethod
    def _resolve_existing_inline_binding_agent(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        node_id: str,
        existing_binding: WorkflowAgentNodeBinding | None,
    ) -> Agent | None:
        if (
            existing_binding is None
            or existing_binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT
            or not existing_binding.agent_id
            or not existing_binding.current_snapshot_id
        ):
            return None
        try:
            return cls._resolve_inline_agent_graph_binding(
                session=session,
                draft_workflow=draft_workflow,
                node_id=node_id,
                agent_id=existing_binding.agent_id,
                current_snapshot_id=existing_binding.current_snapshot_id,
            )
        except ValueError:
            return None

    @classmethod
    def _clone_inline_graph_binding_for_node(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        node_id: str,
        source_agent_id: str,
        source_snapshot_id: str,
        account_id: str,
    ) -> tuple[Agent, str]:
        source_agent = session.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == draft_workflow.tenant_id,
                Agent.id == source_agent_id,
                Agent.scope == AgentScope.WORKFLOW_ONLY,
                Agent.status == AgentStatus.ACTIVE,
            )
            .limit(1)
        )
        if source_agent is None:
            raise ValueError(f"Workflow Agent node {node_id} references an unavailable inline agent.")
        source_snapshot = session.scalar(
            select(AgentConfigSnapshot)
            .where(
                AgentConfigSnapshot.tenant_id == draft_workflow.tenant_id,
                AgentConfigSnapshot.agent_id == source_agent.id,
                AgentConfigSnapshot.id == source_snapshot_id,
            )
            .limit(1)
        )
        if source_snapshot is None:
            raise ValueError(f"Workflow Agent node {node_id} references a missing inline agent config snapshot.")

        from repositories.workflow.agent_package_import import clone_inline_workflow_agent

        agent, snapshot = clone_inline_workflow_agent(
            session,
            workflow=draft_workflow,
            node_id=node_id,
            source_agent=source_agent,
            source_snapshot=source_snapshot,
            account_id=account_id,
        )
        return agent, snapshot.id

    @classmethod
    def _resolve_roster_agent_graph_binding(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        node_id: str,
        agent_id: str,
        allow_disabled: bool = True,
    ) -> tuple[Agent, str]:
        """Resolve a roster Agent whose published snapshot is callable.

        New draft bindings reject quota-disabled native Roster Agents
        (``allow_disabled=False``); existing draft bindings, publish, and version
        restore preserve already-bound references (``allow_disabled=True``).
        """
        predicates = [
            Agent.tenant_id == draft_workflow.tenant_id,
            Agent.id == agent_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.agent_kind == AgentKind.DIFY_AGENT,
            Agent.status != AgentStatus.ARCHIVED,
            workflow_callable_active_snapshot_filter(),
        ]
        if not allow_disabled:
            predicates.append(~agent_quota_disabled())

        agent = session.scalar(select(Agent).where(*predicates).limit(1))
        if agent is None:
            raise UnavailableRosterAgentError(
                f"Workflow Agent node {node_id} references an unavailable or unpublished roster agent."
            )
        if agent.scope != AgentScope.ROSTER:
            raise ValueError(f"Workflow Agent node {node_id} roster_agent binding must reference a roster agent.")
        if not agent.active_config_snapshot_id:
            raise ValueError(f"Workflow Agent node {node_id} roster agent has no active config snapshot.")
        return agent, agent.active_config_snapshot_id

    @classmethod
    def _resolve_inline_agent_graph_binding(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        node_id: str,
        agent_id: str,
        current_snapshot_id: str,
    ) -> Agent:
        agent = session.scalar(
            select(Agent)
            .where(
                Agent.tenant_id == draft_workflow.tenant_id,
                Agent.id == agent_id,
                Agent.scope == AgentScope.WORKFLOW_ONLY,
                Agent.app_id == draft_workflow.app_id,
                Agent.workflow_id == draft_workflow.id,
                Agent.workflow_node_id == node_id,
                Agent.status == AgentStatus.ACTIVE,
            )
            .limit(1)
        )
        if agent is None:
            raise _InlineAgentUnavailableError(f"Workflow Agent node {node_id} references an unavailable inline agent.")
        if (
            agent.scope != AgentScope.WORKFLOW_ONLY
            or agent.app_id != draft_workflow.app_id
            or agent.workflow_id != draft_workflow.id
            or agent.workflow_node_id != node_id
        ):
            raise _InlineAgentOwnershipError(
                f"Workflow Agent node {node_id} inline_agent binding does not belong to this node."
            )

        snapshot = session.scalar(
            select(AgentConfigSnapshot)
            .where(
                AgentConfigSnapshot.tenant_id == draft_workflow.tenant_id,
                AgentConfigSnapshot.agent_id == agent.id,
                AgentConfigSnapshot.id == current_snapshot_id,
            )
            .limit(1)
        )
        if snapshot is None or snapshot.agent_id != agent.id:
            raise _InlineAgentSnapshotError(
                f"Workflow Agent node {node_id} references a missing inline agent config snapshot."
            )
        return agent

    @classmethod
    def _node_job_config_from_node_data(
        cls,
        *,
        existing_binding: WorkflowAgentNodeBinding | None,
        node_data: Mapping[str, Any],
    ) -> WorkflowNodeJobConfig:
        """Merge graph-owned inputs with a trusted binding's session policy.

        Preconditions: the binding belongs to the caller's locked draft, or is
        absent for a new node. Postconditions: omitted session mode preserves the
        saved value, mode changes rotate generation, and incoming generation is
        ignored. Invalid explicit modes raise ValidationError without mutation
        of the previous job.
        """
        previous_node_job = (
            WorkflowNodeJobConfig.model_validate(existing_binding.node_job_config_dict)
            if existing_binding is not None
            else None
        )
        node_job = cls.parse_draft_node_job_config(node_data=node_data, previous=previous_node_job)
        return merge_workflow_agent_session_policy(
            previous=previous_node_job,
            node_job=node_job,
            requested_enabled=node_job.continue_agent_session,
        )

    @classmethod
    def parse_draft_node_job_config(
        cls, *, node_data: Mapping[str, Any], previous: WorkflowNodeJobConfig | None
    ) -> WorkflowNodeJobConfig:
        """Parse candidate graph inputs against the trusted previous job, if any.

        Invalid inputs fail validation. The returned job leaves any previous
        generation intact and defers session policy changes to draft persistence.
        The input data and previous job are unchanged.
        """
        node_job = previous.model_copy(deep=True) if previous is not None else WorkflowNodeJobConfig()

        agent_task = node_data.get(cls._AGENT_TASK_KEY)
        if isinstance(agent_task, str):
            node_job.workflow_prompt = agent_task
            node_job.previous_node_output_refs = cls._previous_node_output_refs_from_prompt(agent_task)

        declared_outputs_payload = node_data.get(cls._AGENT_DECLARED_OUTPUTS_KEY)
        if declared_outputs_payload is not None:
            if not isinstance(declared_outputs_payload, list):
                raise ValueError("Workflow Agent node agent_declared_outputs must be a list.")
            try:
                node_job = WorkflowNodeJobConfig.model_validate(
                    {
                        **node_job.model_dump(mode="python"),
                        "declared_outputs": declared_outputs_payload,
                    }
                )
            except ValidationError as exc:
                raise ValueError("Workflow Agent node has invalid agent_declared_outputs.") from exc

        node_job.output_routes = WorkflowOutputRoutes.model_validate(node_data.get(cls._AGENT_OUTPUT_ROUTES_KEY, {}))
        if "continue_agent_session" in node_data:
            node_job.continue_agent_session = WorkflowNodeJobConfig.model_validate(
                {"continue_agent_session": node_data["continue_agent_session"]}
            ).continue_agent_session
        return node_job

    @classmethod
    def _previous_node_output_refs_from_prompt(cls, prompt: str) -> list[WorkflowPreviousNodeOutputRef]:
        """Derive persisted refs from the current frontend workflow markers only."""
        return workflow_previous_node_output_refs_from_selectors(extract_workflow_node_output_selectors(prompt))

    @classmethod
    def copy_agent_node_bindings_to_published(
        cls,
        *,
        session: Session,
        draft_workflow: Workflow,
        published_workflow: Workflow,
    ) -> None:
        """Copy all draft Roster and inline bindings to a published version.

        Only copied inline bindings add owners for workflow-only Agents.
        Publishing does not release existing draft or historical inline owners,
        produces no retirement candidates.

        Preconditions: the caller holds the refreshed source draft row lock.
        Postconditions: fresh source jobs, including mode and generation, are
        copied into the new version in the caller's transaction; concurrent
        draft writers cannot change the graph/job pair before it commits.
        """
        node_ids = {
            node_id for node_id, _node_data in WorkflowAgentNodeValidator.iter_agent_v2_nodes(draft_workflow.graph_dict)
        }
        external_node_ids = {node_id for node_id, _data in iter_external_nodes(draft_workflow.graph_dict)}
        node_ids.update(external_node_ids)
        if not node_ids:
            return

        bindings = session.scalars(
            select(WorkflowAgentNodeBinding)
            .where(
                WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == draft_workflow.version,
                WorkflowAgentNodeBinding.node_id.in_(node_ids),
            )
            .execution_options(populate_existing=True)
        ).all()
        if not bindings:
            return

        copied_file_ids: set[str] = set()
        for binding in bindings:
            current_snapshot_id = binding.current_snapshot_id
            if (
                binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
                and binding.agent_id
                and binding.node_id not in external_node_ids
            ):
                _, current_snapshot_id = cls._resolve_roster_agent_graph_binding(
                    session=session,
                    draft_workflow=draft_workflow,
                    node_id=binding.node_id,
                    agent_id=binding.agent_id,
                )
            copied = WorkflowAgentNodeBinding(
                tenant_id=binding.tenant_id,
                app_id=binding.app_id,
                workflow_id=published_workflow.id,
                workflow_version=published_workflow.version,
                node_id=binding.node_id,
                binding_type=binding.binding_type,
                agent_id=binding.agent_id,
                current_snapshot_id=current_snapshot_id,
                node_job_config=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
                binding_epoch=binding.binding_epoch,
                external_job_config=copy.deepcopy(binding.external_job_config),
                original_reference=copy.deepcopy(binding.original_reference),
                created_by=binding.created_by,
                updated_by=binding.updated_by,
            )
            session.add(copied)
            copied_file_ids.update(trusted_upload_file_ids(copied.node_job_config_dict))
        session.flush()
        if copied_file_ids:
            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=draft_workflow.tenant_id,
                upload_file_ids=tuple(copied_file_ids),
            )

    @classmethod
    def restore_agent_node_bindings_to_draft(
        cls,
        *,
        session: Session,
        source_workflow: Workflow,
        draft_workflow: Workflow,
        account_id: str,
    ) -> set[str]:
        """Replace draft bindings with the frozen bindings of a published workflow."""

        existing = session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == draft_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == draft_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == cls._DRAFT_WORKFLOW_VERSION,
            )
        ).all()
        retirement_candidates = {
            binding.agent_id
            for binding in existing
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id
        }
        source_bindings = session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == source_workflow.tenant_id,
                WorkflowAgentNodeBinding.app_id == source_workflow.app_id,
                WorkflowAgentNodeBinding.workflow_id == source_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == source_workflow.version,
            )
        ).all()
        source_external_ids = {identifier for identifier, _data in iter_external_nodes(source_workflow.graph_dict)}
        existing_by_node = {binding.node_id: binding for binding in existing}
        restored_file_ids: set[str] = set()
        for source in source_bindings:
            if (
                source.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
                and source.agent_id
                and source.node_id not in source_external_ids
            ):
                cls._resolve_roster_agent_graph_binding(
                    session=session,
                    draft_workflow=draft_workflow,
                    node_id=source.node_id,
                    agent_id=source.agent_id,
                )

        for binding in existing:
            session.delete(binding)
        session.flush()

        for source in source_bindings:
            agent_id = source.agent_id
            snapshot_id = source.current_snapshot_id
            existing_binding = existing_by_node.get(source.node_id)
            epoch = source.binding_epoch
            if source.node_id in source_external_ids:
                from libs.uuid_utils import uuidv7

                epoch = (
                    existing_binding.binding_epoch
                    if existing_binding and existing_binding.agent_id == agent_id
                    else str(uuidv7())
                    if agent_id
                    else None
                )
            if source.binding_type == WorkflowAgentBindingType.INLINE_AGENT and agent_id and snapshot_id:
                try:
                    cls._resolve_inline_agent_graph_binding(
                        session=session,
                        draft_workflow=draft_workflow,
                        node_id=source.node_id,
                        agent_id=agent_id,
                        current_snapshot_id=snapshot_id,
                    )
                except ValueError:
                    agent, snapshot_id = cls._clone_inline_graph_binding_for_node(
                        session=session,
                        draft_workflow=draft_workflow,
                        node_id=source.node_id,
                        source_agent_id=agent_id,
                        source_snapshot_id=snapshot_id,
                        account_id=account_id,
                    )
                    agent_id = agent.id
            restored = WorkflowAgentNodeBinding(
                tenant_id=draft_workflow.tenant_id,
                app_id=draft_workflow.app_id,
                workflow_id=draft_workflow.id,
                workflow_version=cls._DRAFT_WORKFLOW_VERSION,
                node_id=source.node_id,
                binding_type=source.binding_type,
                agent_id=agent_id,
                current_snapshot_id=snapshot_id,
                node_job_config=WorkflowNodeJobConfig.model_validate(source.node_job_config_dict),
                binding_epoch=epoch,
                external_job_config=copy.deepcopy(source.external_job_config),
                original_reference=copy.deepcopy(source.original_reference),
                created_by=account_id,
                updated_by=account_id,
            )
            session.add(restored)
            restored_file_ids.update(trusted_upload_file_ids(restored.node_job_config_dict))
        session.flush()
        if restored_file_ids:
            lock_and_validate_owned_upload_files_in_session(
                session,
                tenant_id=draft_workflow.tenant_id,
                upload_file_ids=tuple(restored_file_ids),
            )
        return retirement_candidates
