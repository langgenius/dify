import json
from dataclasses import asdict
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import Account
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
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
from models.agent_soul_state import agent_soul_has_model, backfill_cli_tool_ids
from models.workflow import Workflow
from repositories.agent.agent_app_composer_queries import read_composer_state
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_drafts import (
    agent_soul_matches_active_config,
    create_composer_snapshot,
    find_agent_snapshot,
    get_or_create_agent_draft,
    next_composer_revision,
    preserve_omitted_config_files,
    rebase_workflow_only_normal_draft,
    save_agent_draft,
)
from repositories.agent.agent_roster_queries import find_agent_draft, project_agent_draft_summary
from repositories.agent.agent_runtime_app import create_workflow_only_agent
from repositories.agent.composer_candidate_repository import (
    INITIAL_REVISION,
    add_call_candidate,
    advance_composer_revision,
    agent_composer_scope,
    check_composer_revision,
    delegation_config_changed,
    load_candidate_receipt,
    merge_composer_call_agents,
    record_candidate_receipt,
    workflow_composer_scope,
)
from repositories.file.upload_file_repository import lock_added_upload_file_references
from repositories.workflow_agent_composer_queries import (
    find_workflow_composer_agent,
    find_workflow_composer_binding,
    project_workflow_composer_state,
    require_workflow_composer_draft,
)
from services.agent.app_composer import composer_validation_findings
from services.agent.app_composer_store import AgentComposerAgentMissingError, AgentComposerSnapshotMissingError
from services.agent.build_session_store import AgentBuildAgentNotFoundError, AgentBuildBaseUnavailableError
from services.agent.composer_candidate_contracts import ComposerRevisionConflictError
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import (
    AgentNameConflictError,
    AgentNotFoundError,
    AgentVersionConflictError,
    AgentVersionNotFoundError,
    InvalidComposerConfigError,
)
from services.agent.knowledge_datasets import (
    list_missing_tenant_knowledge_dataset_ids,
)
from services.agent.knowledge_spaces import sync_agent_app_knowledge_bindings, validate_agent_knowledge_spaces
from services.agent.retirement_service import WorkflowAgentRetirementService
from services.agent.session_policy import (
    apply_workflow_agent_session_policy_to_node_data,
    merge_workflow_agent_session_policy,
)
from services.agent.workflow_composer_store import render_workflow_composer_state
from services.app_service import AppService, CreateAppParams
from services.entities.agent_entities import (
    AgentSoulConfig,
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerVariant,
    WorkflowNodeJobConfig,
)
from services.skill_management_service import SkillManagementService

# WorkflowAgentNodeBinding.workflow_version tag for the draft workflow row.
# Mirrors Workflow.version when it is "draft" (see models/workflow.py).
_DRAFT_WORKFLOW_VERSION = "draft"
_PUBLISH_SAVE_STRATEGIES = frozenset(
    {
        ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
        ComposerSaveStrategy.SAVE_AS_NEW_AGENT,
        ComposerSaveStrategy.SAVE_TO_ROSTER,
    }
)


def _validate_composer_payload_for_strategy(payload: ComposerSavePayload) -> None:
    if payload.save_strategy in _PUBLISH_SAVE_STRATEGIES:
        ComposerConfigValidator.validate_publish_payload(payload)
        return
    ComposerConfigValidator.validate_draft_save_payload(payload)


class AgentComposerService:
    @classmethod
    def save_workflow_composer(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        node_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        """Save one node job while serializing session-policy changes with graph saves.

        Preconditions: the caller has admitted the tenant, App and account and
        validated the Composer payload. Postconditions: all save strategies use
        the persisted session generation, rotate it only for an actual mode
        change, and atomically update the graph fields captured by future runs.
        Inline writes share a config revision with candidate operations; stale
        full saves cannot erase a completed Add, and omitted candidates survive.
        Validation failures leave the transaction uncommitted and never retire
        running session resources.
        """
        # Read and lock the latest draft before any ORM autoflush can write a cached snapshot.
        with session.no_autoflush:
            if payload.variant != ComposerVariant.WORKFLOW:
                raise ValueError("Workflow composer endpoint only accepts workflow variant")

            backfill_cli_tool_ids(payload.agent_soul)
            _validate_composer_payload_for_strategy(payload)
            if payload.agent_soul is not None:
                validate_agent_knowledge_spaces(
                    session=session,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    agent_soul=payload.agent_soul,
                )
            if payload.save_strategy in _PUBLISH_SAVE_STRATEGIES:
                cls.validate_knowledge_datasets(session=session, tenant_id=tenant_id, agent_soul=payload.agent_soul)
            workflow = cls._get_draft_workflow(session=session, tenant_id=tenant_id, app_id=app_id, for_update=True)
            binding = cls._get_workflow_binding(
                session=session, tenant_id=tenant_id, workflow_id=workflow.id, node_id=node_id, for_update=True
            )
            if payload.save_strategy == ComposerSaveStrategy.ADD_CALL_AGENT:
                return cls._add_workflow_call_agent(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow=workflow,
                    node_id=node_id,
                    account_id=account_id,
                    binding=binding,
                    payload=payload,
                )
            initial_inline_scope = (
                workflow_composer_scope(binding.id)
                if binding is not None and binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                else None
            )
            if initial_inline_scope is not None:
                check_composer_revision(
                    session,
                    tenant_id=tenant_id,
                    scope=initial_inline_scope,
                    expected=payload.expected_config_revision,
                )
            changes_roster_source = (
                binding is not None
                and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
                and payload.save_strategy
                in {ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION, ComposerSaveStrategy.SAVE_AS_NEW_VERSION}
            )
            source_scope = None
            source = None
            if changes_roster_source and binding is not None:
                source = cls._require_agent(
                    session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=True
                )
                source_scope = agent_composer_scope(source.id)
                check_composer_revision(
                    session, tenant_id=tenant_id, scope=source_scope, expected=payload.expected_config_revision
                )
            writes_inline_soul = (
                binding is None
                or binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                or cls._is_start_from_scratch_request(binding=binding, payload=payload)
            )
            delegation_changed = False
            if payload.agent_soul is not None and (writes_inline_soul or changes_roster_source):
                current_soul = AgentSoulConfig()
                if binding is not None and not cls._is_start_from_scratch_request(binding=binding, payload=payload):
                    current_snapshot = cls._require_version(
                        session=session,
                        tenant_id=tenant_id,
                        agent_id=binding.agent_id,
                        version_id=source.active_config_snapshot_id
                        if source is not None
                        else binding.current_snapshot_id,
                    )
                    current_soul = AgentSoulConfig.model_validate(current_snapshot.config_snapshot_dict)
                    if source is not None:
                        editable_soul = AgentSoulConfig.model_validate(
                            read_composer_state(session, agent=source).agent_soul
                        )
                        if delegation_config_changed(current_soul, editable_soul):
                            raise ComposerRevisionConflictError
                resolved_soul, delegation_changed = merge_composer_call_agents(
                    session,
                    tenant_id=tenant_id,
                    parent_agent_id=binding.agent_id
                    if binding is not None and not cls._is_start_from_scratch_request(binding=binding, payload=payload)
                    else None,
                    current=current_soul,
                    proposed=payload.agent_soul,
                )
                if changes_roster_source and delegation_changed:
                    raise InvalidComposerConfigError("Edit Call agents and delegation in the source Agent Composer.")
                payload = payload.model_copy(update={"agent_soul": resolved_soul})
            if initial_inline_scope is not None and delegation_changed:
                check_composer_revision(
                    session,
                    tenant_id=tenant_id,
                    scope=initial_inline_scope,
                    expected=payload.expected_config_revision,
                    require_expected=True,
                )
            elif (
                initial_inline_scope is None
                and source_scope is None
                and (
                    (delegation_changed and payload.expected_config_revision is None)
                    or (
                        payload.expected_config_revision is not None
                        and payload.expected_config_revision != INITIAL_REVISION
                    )
                )
            ):
                raise ComposerRevisionConflictError
            previous_node_job = (
                WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict) if binding is not None else None
            )
            previous_node_job_payload = binding.node_job_config_dict if binding is not None else None
            retirement_candidates = (
                {binding.agent_id}
                if binding is not None
                and binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
                and binding.agent_id
                and payload.save_strategy
                in {
                    ComposerSaveStrategy.SAVE_AS_NEW_AGENT,
                    ComposerSaveStrategy.SAVE_TO_ROSTER,
                }
                else set()
            )

            match payload.save_strategy:
                case ComposerSaveStrategy.NODE_JOB_ONLY:
                    binding = cls._save_node_job_only(
                        session=session,
                        tenant_id=tenant_id,
                        app_id=app_id,
                        workflow_id=workflow.id,
                        node_id=node_id,
                        account_id=account_id,
                        binding=binding,
                        payload=payload,
                    )
                case ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION:
                    binding = cls._save_to_current_version(
                        session=session, tenant_id=tenant_id, account_id=account_id, binding=binding, payload=payload
                    )
                case ComposerSaveStrategy.SAVE_AS_NEW_VERSION:
                    binding = cls._save_as_new_version(
                        session=session, tenant_id=tenant_id, account_id=account_id, binding=binding, payload=payload
                    )
                case ComposerSaveStrategy.SAVE_AS_NEW_AGENT:
                    binding = cls._save_as_new_agent(
                        session=session,
                        tenant_id=tenant_id,
                        app_id=app_id,
                        workflow_id=workflow.id,
                        node_id=node_id,
                        account_id=account_id,
                        binding=binding,
                        payload=payload,
                    )
                case ComposerSaveStrategy.SAVE_TO_ROSTER:
                    binding = cls._save_to_roster(
                        session=session,
                        tenant_id=tenant_id,
                        account_id=account_id,
                        binding=binding,
                        payload=payload,
                    )
                case _:
                    raise InvalidComposerConfigError("Unsupported Composer save strategy.")

            binding.node_job_config = merge_workflow_agent_session_policy(
                previous=previous_node_job,
                node_job=WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict),
                requested_enabled=(
                    payload.node_job.continue_agent_session
                    if payload.node_job is not None and "continue_agent_session" in payload.node_job.model_fields_set
                    else None
                ),
            )
            cls._sync_workflow_session_policy_to_graph(workflow=workflow, binding=binding)
            lock_added_upload_file_references(
                session=session,
                tenant_id=tenant_id,
                previous=previous_node_job_payload,
                current=binding.node_job_config_dict,
            )
            session.flush()
            agent = cls._get_agent_if_present(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
            version_id = (
                agent.active_config_snapshot_id
                if agent and binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
                else binding.current_snapshot_id
            )
            version = cls._get_version_if_present(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id if agent else None,
                version_id=version_id,
            )
            state = cls._serialize_workflow_state(
                session=session,
                binding=binding,
                agent=agent,
                version=version,
                account_id=account_id,
                include_draft_files=True,
            )
            if initial_inline_scope is not None:
                revision = advance_composer_revision(
                    session, tenant_id=tenant_id, scope=initial_inline_scope, managed=delegation_changed
                )
                if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
                    state["config_revision"] = revision
            elif binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT:
                state["config_revision"] = advance_composer_revision(
                    session, tenant_id=tenant_id, scope=workflow_composer_scope(binding.id), managed=delegation_changed
                )
            elif source_scope is not None:
                state["config_revision"] = advance_composer_revision(session, tenant_id=tenant_id, scope=source_scope)
            state["validation"] = cls.collect_validation_findings(payload=payload)
            session.commit()
            WorkflowAgentRetirementService.retire_unowned(
                tenant_id=tenant_id,
                agent_ids=retirement_candidates,
                account_id=account_id,
            )
            return state

    @classmethod
    def _add_workflow_call_agent(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        workflow: Workflow,
        node_id: str,
        account_id: str,
        binding: WorkflowAgentNodeBinding | None,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        """Commit one inline candidate addition and its scoped replay receipt together.

        Preconditions: the caller admitted App edit access and locked the owned
        draft and binding. The request carries an Add key, target and expected
        revision. Postconditions: a first request changes only the candidate
        list; a replay returns the current state without reapplying an old Add.
        Roster sources and missing inline bindings are never mutated. A failed
        validation leaves the transaction uncommitted with no receipt.
        """
        if binding is None or binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT:
            raise InvalidComposerConfigError("Call agents must be configured on an inline Agent or its source Agent.")
        agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=True)
        if (
            agent.scope != AgentScope.WORKFLOW_ONLY
            or agent.status != AgentStatus.ACTIVE
            or agent.app_id != app_id
            or agent.workflow_id != workflow.id
            or agent.workflow_node_id != node_id
        ):
            raise InvalidComposerConfigError("The inline Agent does not belong to this workflow node.")
        if (
            payload.candidate_agent_id is None
            or not payload.idempotency_key
            or payload.expected_config_revision is None
        ):
            raise InvalidComposerConfigError(
                "Adding a Call agent requires a target, operation key and config revision."
            )
        scope = workflow_composer_scope(binding.id)
        receipt_args = {
            "tenant_id": tenant_id,
            "scope": scope,
            "account_id": account_id,
            "operation_key": payload.idempotency_key,
            "candidate_agent_id": str(payload.candidate_agent_id),
            "candidate_kind": payload.candidate_kind,
            "expected_revision": payload.expected_config_revision,
        }
        receipt = load_candidate_receipt(session, **receipt_args)
        version = cls._require_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=agent.id,
            version_id=binding.current_snapshot_id,
        )
        if receipt is None:
            check_composer_revision(
                session, tenant_id=tenant_id, scope=scope, expected=payload.expected_config_revision
            )
            current = project_workflow_composer_state(
                session,
                binding=binding,
                agent=agent,
                version=version,
                account_id=account_id,
                include_draft_files=True,
            )
            soul, applied = add_call_candidate(
                session,
                tenant_id=tenant_id,
                account_id=account_id,
                soul=AgentSoulConfig.model_validate(current.agent_soul),
                candidate_agent_id=str(payload.candidate_agent_id),
                candidate_kind=payload.candidate_kind,
                parent_agent_id=agent.id,
            )
            if applied:
                binding = cls._save_node_job_only(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id=workflow.id,
                    node_id=node_id,
                    account_id=account_id,
                    binding=binding,
                    payload=ComposerSavePayload(
                        variant=ComposerVariant.WORKFLOW,
                        save_strategy=ComposerSaveStrategy.NODE_JOB_ONLY,
                        agent_soul=soul,
                    ),
                )
                version = cls._require_version(
                    session=session,
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    version_id=binding.current_snapshot_id,
                )
            revision = advance_composer_revision(session, tenant_id=tenant_id, scope=scope, managed=True)
            receipt = record_candidate_receipt(session, **receipt_args, applied=applied, revision=revision)
        state = cls._serialize_workflow_state(
            session=session,
            binding=binding,
            agent=agent,
            version=version,
            account_id=account_id,
            include_draft_files=True,
        )
        state["candidate_operation"] = receipt.model_dump(mode="json")
        session.commit()
        return state

    @classmethod
    def load_agent_app_composer(cls, *, session: Session, tenant_id: str, app_id: str) -> dict[str, Any]:
        """Read the legacy App's newest backing Agent or raise AgentNotFoundError."""
        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_id, prefer_latest=True)
        if agent is None:
            raise AgentNotFoundError()
        return cls._load_agent_composer_for_agent(session=session, agent=agent)

    @classmethod
    def load_agent_composer(cls, *, session: Session, tenant_id: str, agent_id: str) -> dict[str, Any]:
        agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=agent_id)
        return cls._load_agent_composer_for_agent(session=session, agent=agent)

    @classmethod
    def _load_agent_composer_for_agent(cls, *, session: Session, agent: Agent) -> dict[str, Any]:
        """Read effective configuration without creating or rebasing persisted drafts.

        Stale workflow-only drafts read from the current snapshot. Their draft
        metadata still describes the persisted row; write paths own rebasing.
        """
        try:
            state = read_composer_state(session, agent=agent)
        except AgentComposerSnapshotMissingError as exc:
            raise AgentVersionNotFoundError() from exc
        return {
            **asdict(state),
            "variant": ComposerVariant.AGENT_APP.value,
            "save_options": [option.value for option in state.save_options],
        }

    @classmethod
    def save_agent_app_composer(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        try:
            with session.no_autoflush:
                return cls._save_agent_app_composer_impl(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    account_id=account_id,
                    payload=payload,
                )
        except IntegrityError as exc:
            raise AgentNameConflictError() from exc

    @classmethod
    def _save_agent_app_composer_impl(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        if payload.variant != ComposerVariant.AGENT_APP:
            raise ValueError("Agent App composer endpoint only accepts agent_app variant")
        if payload.save_strategy != ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION:
            raise InvalidComposerConfigError(
                "Agent App composer only saves the normal draft. Use the publish endpoint to create a version."
            )
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        backfill_cli_tool_ids(payload.agent_soul)
        _validate_composer_payload_for_strategy(payload)

        validate_agent_knowledge_spaces(
            session=session,
            tenant_id=tenant_id,
            account_id=account_id,
            agent_soul=payload.agent_soul,
        )

        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_id, prefer_latest=True)
        if not agent:
            agent = Agent(
                tenant_id=tenant_id,
                name=payload.new_agent_name or "Untitled Agent",
                description="",
                agent_kind=AgentKind.DIFY_AGENT,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                app_id=app_id,
                backing_app_id=app_id,
                status=AgentStatus.ACTIVE,
                created_by=account_id,
                updated_by=account_id,
            )
            session.add(agent)
            session.flush()
            initial_version = cls._create_config_version(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                account_id=account_id,
                agent_soul=AgentSoulConfig(),
                operation=AgentConfigRevisionOperation.CREATE_VERSION,
                version_note=None,
                home_snapshot_id=None,
            )
            agent.active_config_snapshot_id = initial_version.id
            agent.active_config_has_model = False
            agent.active_config_is_published = False
        return cls._save_agent_composer_for_agent(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            account_id=account_id,
            payload=payload,
        )

    @classmethod
    def _save_agent_composer_for_agent(
        cls, *, session: Session, tenant_id: str, agent: Agent, account_id: str, payload: ComposerSavePayload
    ) -> dict[str, Any]:
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        draft = cls._save_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            agent_soul=payload.agent_soul,
            account_id_for_audit=account_id,
        )
        agent.updated_by = account_id
        agent.active_config_is_published = agent_soul_matches_active_config(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            agent_soul=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
            home_snapshot_id=draft.home_snapshot_id,
        )

        session.flush()
        state = cls.load_agent_composer(session=session, tenant_id=tenant_id, agent_id=agent.id)
        state["validation"] = cls.collect_validation_findings(payload=payload)
        return state

    @classmethod
    def collect_validation_findings(
        cls,
        *,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        """Collect non-blocking composer validation findings."""
        return composer_validation_findings(payload)

    @classmethod
    def validate_knowledge_datasets(
        cls, *, session: Session, tenant_id: str, agent_soul: AgentSoulConfig | None
    ) -> None:
        """Hard-validate tenant-scoped knowledge set datasets before saving.

        DTO validators own set shape, duplicate set ids/names, and duplicate
        dataset ids within one set. This service-level check owns database
        existence and tenant ownership so invalid or cross-tenant datasets fail
        before Agent Soul snapshots are persisted.
        """
        if agent_soul is None:
            return
        missing_ids = list_missing_tenant_knowledge_dataset_ids(
            session=session, tenant_id=tenant_id, agent_soul=agent_soul
        )
        if missing_ids:
            raise InvalidComposerConfigError(
                "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
                + ", ".join(missing_ids)
            )

    @classmethod
    def _save_node_job_only(
        cls,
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
        """Stage the admitted node job and create its inline binding when needed."""
        if binding:
            if cls._is_start_from_scratch_request(binding=binding, payload=payload):
                return cls._switch_roster_binding_to_inline_agent(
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
                agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
                session.flush([agent])
                agent = cls._require_agent(
                    session=session, tenant_id=tenant_id, agent_id=binding.agent_id, for_update=True
                )
                if agent.scope != AgentScope.WORKFLOW_ONLY:
                    raise ValueError("Inline workflow agent binding must point to a workflow-only agent")
                binding = cls._require_binding(
                    cls._get_workflow_binding(
                        session=session,
                        tenant_id=tenant_id,
                        workflow_id=workflow_id,
                        node_id=node_id,
                        for_update=True,
                    )
                )
                if binding.agent_id != agent.id or binding.binding_type != WorkflowAgentBindingType.INLINE_AGENT:
                    raise AgentVersionConflictError()
                current_snapshot = cls._require_version(
                    session=session,
                    tenant_id=tenant_id,
                    agent_id=binding.agent_id,
                    version_id=binding.current_snapshot_id,
                )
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
                version = cls._update_current_version(
                    session=session,
                    current_snapshot=current_snapshot,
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
            workflow_version=_DRAFT_WORKFLOW_VERSION,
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

    @classmethod
    def _is_start_from_scratch_request(cls, *, binding: WorkflowAgentNodeBinding, payload: ComposerSavePayload) -> bool:
        return (
            binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
            and payload.binding is not None
            and payload.binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT.value
        )

    @staticmethod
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

    @classmethod
    def _save_to_current_version(
        cls,
        *,
        session: Session,
        tenant_id: str,
        account_id: str,
        binding: WorkflowAgentNodeBinding | None,
        payload: ComposerSavePayload,
    ) -> WorkflowAgentNodeBinding:
        binding = cls._require_binding(binding)
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        current_snapshot = cls._require_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=binding.agent_id,
            version_id=binding.current_snapshot_id,
        )
        version = cls._update_current_version(
            session=session,
            current_snapshot=current_snapshot,
            account_id=account_id,
            agent_soul=payload.agent_soul,
            operation=AgentConfigRevisionOperation.SAVE_CURRENT_VERSION,
            version_note=payload.version_note,
        )
        agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
        agent.active_config_snapshot_id = version.id
        agent.active_config_has_model = agent_soul_has_model(payload.agent_soul)
        agent.active_config_is_published = True
        agent.updated_by = account_id
        if agent.scope == AgentScope.ROSTER and agent.app_id:
            sync_agent_app_knowledge_bindings(
                session=session,
                tenant_id=tenant_id,
                account_id=account_id,
                agent=agent,
                agent_soul=payload.agent_soul,
            )
        SkillManagementService(session=session).publish_agent_bindings(
            tenant_id=tenant_id,
            agent_id=agent.id,
            snapshot_id=version.id,
            user_id=account_id,
        )
        binding.current_snapshot_id = version.id
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        binding.updated_by = account_id
        return binding

    @classmethod
    def _save_as_new_version(
        cls,
        *,
        session: Session,
        tenant_id: str,
        account_id: str,
        binding: WorkflowAgentNodeBinding | None,
        payload: ComposerSavePayload,
    ) -> WorkflowAgentNodeBinding:
        binding = cls._require_binding(binding)
        if not binding.agent_id or payload.agent_soul is None:
            raise ValueError("agent_id and agent_soul are required")
        current_snapshot = cls._require_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=binding.agent_id,
            version_id=binding.current_snapshot_id,
        )
        version = cls._create_config_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=binding.agent_id,
            account_id=account_id,
            agent_soul=payload.agent_soul,
            operation=AgentConfigRevisionOperation.SAVE_NEW_VERSION,
            version_note=payload.version_note,
            home_snapshot_id=current_snapshot.home_snapshot_id,
            previous_snapshot_id=current_snapshot.id,
        )
        agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
        agent.active_config_snapshot_id = version.id
        agent.active_config_has_model = agent_soul_has_model(payload.agent_soul)
        agent.active_config_is_published = True
        agent.updated_by = account_id
        if agent.scope == AgentScope.ROSTER and agent.app_id:
            sync_agent_app_knowledge_bindings(
                session=session,
                tenant_id=tenant_id,
                account_id=account_id,
                agent=agent,
                agent_soul=payload.agent_soul,
            )
        SkillManagementService(session=session).publish_agent_bindings(
            tenant_id=tenant_id,
            agent_id=agent.id,
            snapshot_id=version.id,
            user_id=account_id,
        )
        binding.current_snapshot_id = version.id
        binding.updated_by = account_id
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        return binding

    @classmethod
    def _save_as_new_agent(
        cls,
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
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        agent_name = payload.new_agent_name or "Untitled Agent"
        agent = cls._create_roster_agent_for_composer(
            session=session,
            tenant_id=tenant_id,
            account_id=account_id,
            name=agent_name,
            description=payload.description or "",
            role=payload.role or "",
            icon_type=payload.icon_type,
            icon=payload.icon,
            icon_background=payload.icon_background,
            agent_soul=payload.agent_soul,
            operation=AgentConfigRevisionOperation.SAVE_NEW_AGENT,
            version_note=payload.version_note,
        )
        source_agent_id = binding.agent_id if binding else None
        source_snapshot_id = binding.current_snapshot_id if binding else None
        if source_agent_id and source_snapshot_id and agent.active_config_snapshot_id:
            SkillManagementService(session=session).copy_agent_bindings(
                tenant_id=tenant_id,
                source_agent_id=source_agent_id,
                source_snapshot_id=source_snapshot_id,
                target_agent_id=agent.id,
                target_snapshot_id=agent.active_config_snapshot_id,
                user_id=account_id,
            )
        if not binding:
            binding = WorkflowAgentNodeBinding(
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id=workflow_id,
                workflow_version=_DRAFT_WORKFLOW_VERSION,
                node_id=node_id,
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                node_job_config=WorkflowNodeJobConfig(),
                created_by=account_id,
            )
            session.add(binding)
        binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        binding.agent_id = agent.id
        binding.current_snapshot_id = agent.active_config_snapshot_id
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        binding.updated_by = account_id
        session.flush()
        return binding

    @classmethod
    def _save_to_roster(
        cls,
        *,
        session: Session,
        tenant_id: str,
        account_id: str,
        binding: WorkflowAgentNodeBinding | None,
        payload: ComposerSavePayload,
    ) -> WorkflowAgentNodeBinding:
        binding = cls._require_binding(binding)
        source_agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
        source_version = cls._require_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=source_agent.id,
            version_id=binding.current_snapshot_id,
        )
        agent_soul = payload.agent_soul or AgentSoulConfig.model_validate(source_version.config_snapshot_dict)
        agent_name = payload.new_agent_name or source_agent.name
        roster_agent = cls._create_roster_agent_for_composer(
            session=session,
            tenant_id=tenant_id,
            account_id=account_id,
            name=agent_name,
            description=payload.description if payload.description is not None else source_agent.description,
            role=payload.role if payload.role is not None else source_agent.role,
            icon_type=payload.icon_type if payload.icon_type is not None else source_agent.icon_type,
            icon=payload.icon if payload.icon is not None else source_agent.icon,
            icon_background=payload.icon_background
            if payload.icon_background is not None
            else source_agent.icon_background,
            agent_soul=agent_soul,
            operation=AgentConfigRevisionOperation.SAVE_TO_ROSTER,
            version_note=payload.version_note,
        )
        if source_agent.active_config_snapshot_id and roster_agent.active_config_snapshot_id:
            SkillManagementService(session=session).copy_agent_bindings(
                tenant_id=tenant_id,
                source_agent_id=source_agent.id,
                source_snapshot_id=source_version.id,
                target_agent_id=roster_agent.id,
                target_snapshot_id=roster_agent.active_config_snapshot_id,
                user_id=account_id,
            )
        binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
        binding.agent_id = roster_agent.id
        binding.current_snapshot_id = roster_agent.active_config_snapshot_id
        binding.updated_by = account_id
        if payload.node_job is not None:
            binding.node_job_config = payload.node_job
        return binding

    @classmethod
    def _create_roster_agent_for_composer(
        cls,
        *,
        session: Session,
        tenant_id: str,
        account_id: str,
        name: str,
        agent_soul: AgentSoulConfig,
        operation: AgentConfigRevisionOperation,
        version_note: str | None,
        description: str = "",
        role: str = "",
        icon_type: AgentIconType | None = None,
        icon: str | None = None,
        icon_background: str | None = None,
    ) -> Agent:
        """Use the caller's session to create the roster App and configure its backing Agent."""
        account = cls._require_account(session=session, account_id=account_id)
        try:
            app = AppService().create_app(
                tenant_id,
                CreateAppParams(
                    name=name,
                    description=description,
                    mode="agent",
                    agent_role=role,
                    icon_type=icon_type.value if isinstance(icon_type, AgentIconType) else icon_type,
                    icon=icon,
                    icon_background=icon_background,
                ),
                account,
                session=session,
            )
        except IntegrityError as exc:
            raise AgentNameConflictError() from exc

        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app.id)
        if agent is None:
            raise AgentNotFoundError()

        current_snapshot = cls._require_version(
            session=session,
            tenant_id=tenant_id,
            agent_id=agent.id,
            version_id=agent.active_config_snapshot_id,
        )
        version = cls._update_current_version(
            session=session,
            current_snapshot=current_snapshot,
            account_id=account_id,
            agent_soul=agent_soul,
            operation=operation,
            version_note=version_note,
        )
        agent.active_config_snapshot_id = version.id
        agent.active_config_has_model = agent_soul_has_model(agent_soul)
        agent.active_config_is_published = True
        agent.updated_by = account_id
        sync_agent_app_knowledge_bindings(
            session=session,
            tenant_id=tenant_id,
            account_id=account_id,
            agent=agent,
            agent_soul=agent_soul,
        )
        return agent

    _create_config_version = staticmethod(create_composer_snapshot)

    @classmethod
    def _update_current_version(
        cls,
        *,
        session: Session,
        current_snapshot: AgentConfigSnapshot,
        account_id: str,
        agent_soul: AgentSoulConfig,
        operation: AgentConfigRevisionOperation,
        version_note: str | None,
    ) -> AgentConfigSnapshot:
        return cls._create_config_version(
            session=session,
            tenant_id=current_snapshot.tenant_id,
            agent_id=current_snapshot.agent_id,
            account_id=account_id,
            agent_soul=agent_soul,
            operation=operation,
            version_note=version_note,
            previous_snapshot_id=current_snapshot.id,
            home_snapshot_id=current_snapshot.home_snapshot_id,
        )

    _next_revision = staticmethod(next_composer_revision)

    @classmethod
    def get_or_create_normal_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        created_by: str | None,
    ) -> AgentConfigDraft:
        """Resolve the normal Draft, rebasing only stale WORKFLOW_ONLY DRAFT rows whose account_id is None.

        Roster and DEBUG_BUILD Drafts are never rebased.
        """
        return cls._get_or_create_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            created_by=created_by,
        )

    @classmethod
    def _get_or_create_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        draft_type: AgentConfigDraftType,
        account_id: str | None,
        created_by: str | None,
    ) -> AgentConfigDraft:
        """Resolve the draft in the legacy caller's transaction and preserve its error types."""
        try:
            return get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=draft_type,
                account_id=account_id,
                created_by=created_by,
            )
        except AgentBuildAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc

    @classmethod
    def _save_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        draft_type: AgentConfigDraftType,
        account_id: str | None,
        agent_soul: AgentSoulConfig,
        account_id_for_audit: str,
    ) -> AgentConfigDraft:
        """Stage a shared or personal draft update in the legacy caller's transaction."""
        try:
            return save_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=draft_type,
                account_id=account_id,
                agent_soul=agent_soul,
                account_id_for_audit=account_id_for_audit,
            )
        except AgentBuildAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc

    @classmethod
    def _serialize_draft(cls, draft: AgentConfigDraft | None) -> dict[str, Any] | None:
        """Return the shared draft metadata in the legacy response shape, or None if no draft was loaded."""
        return asdict(project_agent_draft_summary(draft)) if draft is not None else None

    @classmethod
    def _serialize_build_draft_state(cls, draft: AgentConfigDraft) -> dict[str, Any]:
        return {
            "variant": ComposerVariant.AGENT_APP.value,
            "draft": cls._serialize_draft(draft),
            "agent_soul": draft.config_snapshot_dict,
        }

    @classmethod
    def _get_draft_workflow(
        cls, *, session: Session, tenant_id: str, app_id: str, for_update: bool = False
    ) -> Workflow:
        """Load the owned draft, optionally serializing an admitted write.

        Preconditions: tenant and App identify the same admitted owner chain.
        Postconditions: reads return the draft or raise ValueError; writes lock
        and refresh it before policy and graph mutation, matching graph-save
        locking. The caller retains commit or rollback ownership.
        """
        return require_workflow_composer_draft(session, tenant_id=tenant_id, app_id=app_id, for_update=for_update)

    @staticmethod
    def _sync_workflow_session_policy_to_graph(*, workflow: Workflow, binding: WorkflowAgentNodeBinding) -> None:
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
        workflow.graph = json.dumps(graph)

    @classmethod
    def _get_workflow_binding(
        cls, *, session: Session, tenant_id: str, workflow_id: str, node_id: str, for_update: bool = False
    ) -> WorkflowAgentNodeBinding | None:
        return find_workflow_composer_binding(
            session, tenant_id=tenant_id, workflow_id=workflow_id, node_id=node_id, for_update=for_update
        )

    @classmethod
    def _require_binding(cls, binding: WorkflowAgentNodeBinding | None) -> WorkflowAgentNodeBinding:
        if not binding:
            raise ValueError("Workflow agent binding not found")
        return binding

    @classmethod
    def _require_agent(
        cls, *, session: Session, tenant_id: str, agent_id: str | None, for_update: bool = False
    ) -> Agent:
        """Require a tenant-owned Dify Agent and optionally lock it in the caller's session."""
        agent = find_workflow_composer_agent(
            session, tenant_id=tenant_id, agent_id=agent_id, agent_kind=AgentKind.DIFY_AGENT, for_update=for_update
        )
        if agent is None:
            raise AgentNotFoundError()
        return agent

    @classmethod
    def _require_account(cls, *, session: Session, account_id: str) -> Account:
        account = session.get(Account, account_id)
        if not account:
            raise ValueError("Account not found")
        return account

    @classmethod
    def _get_agent_if_present(cls, *, session: Session, tenant_id: str, agent_id: str | None) -> Agent | None:
        return find_workflow_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id)

    @classmethod
    def _require_version(
        cls, *, session: Session, tenant_id: str, agent_id: str | None, version_id: str | None
    ) -> AgentConfigSnapshot:
        """Require a version in the given tenant and Agent scope using the caller's session."""
        version = cls._get_version_if_present(
            session=session, tenant_id=tenant_id, agent_id=agent_id, version_id=version_id
        )
        if version is None:
            raise AgentVersionNotFoundError()
        return version

    @classmethod
    def _get_version_if_present(
        cls, *, session: Session, tenant_id: str, agent_id: str | None, version_id: str | None
    ) -> AgentConfigSnapshot | None:
        """Return a scoped snapshot, or None when either ID or the owned row is absent."""
        if not agent_id:
            return None
        return find_agent_snapshot(session=session, tenant_id=tenant_id, agent_id=agent_id, version_id=version_id)

    @classmethod
    def _serialize_workflow_state(
        cls,
        *,
        session: Session,
        binding: WorkflowAgentNodeBinding,
        agent: Agent | None,
        version: AgentConfigSnapshot | None,
        account_id: str | None = None,
        include_draft_files: bool,
    ) -> dict[str, Any]:
        """Render a resolved node binding and its editor state inside the caller's transaction."""
        try:
            state = project_workflow_composer_state(
                session,
                binding=binding,
                agent=agent,
                version=version,
                account_id=account_id,
                include_draft_files=include_draft_files,
            )
        except AgentComposerAgentMissingError as exc:
            raise AgentNotFoundError() from exc
        return render_workflow_composer_state(state)
