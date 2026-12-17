"""Stage Workflow Composer roster creation in the caller's draft transaction."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from domain.app_quota import AppQuotaAllowance
from models.account import Account
from models.agent import (
    AgentConfigRevisionOperation,
    AgentIconType,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.agent_soul_state import agent_soul_has_model, build_initial_agent_soul
from models.workflow import Workflow
from repositories.agent.agent_app_composer_queries import require_native_composer_agent
from repositories.agent.agent_drafts import create_composer_snapshot, find_agent_snapshot
from repositories.agent.agent_runtime_app import create_backing_agent_for_app
from repositories.agent.agent_skill_bindings import copy_agent_bindings
from repositories.agent_call_publication import require_valid_call_agents
from repositories.app.console_repository import ConsoleAppRepository
from repositories.knowledge_fs_app_bindings import StageAgentPublicationBindings
from services.agent.app_composer_store import AgentComposerSnapshotMissingError
from services.agent.workflow_composer_store import (
    WorkflowComposerBinding,
    WorkflowComposerCreatedApp,
    WorkflowComposerRosterNameConflictError,
    WorkflowComposerRosterSource,
)
from services.agent_call_publication import CallAgentCheckSource
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy
from services.entities.app_entities import AppCreationSettings, CreateAppParams


def prepare_roster_save(
    session: Session,
    *,
    tenant_id: str,
    workflow_id: str,
    binding: WorkflowAgentNodeBinding | None,
    payload: ComposerSavePayload,
) -> WorkflowComposerRosterSource:
    """Detach the admitted job's save inputs without creating an App or Agent.

    A save-to-roster request requires the bound Dify Agent and its scoped
    snapshot. An explicit Soul takes precedence over the snapshot's Soul.
    Re-read this source while holding the draft lock before staging writes.
    """
    binding_ref = (
        WorkflowComposerBinding(
            id=binding.id,
            binding_type=binding.binding_type.value,
            agent_id=binding.agent_id,
            current_snapshot_id=binding.current_snapshot_id,
            workflow_id=binding.workflow_id,
            node_id=binding.node_id,
        )
        if binding is not None
        else None
    )
    if payload.save_strategy == ComposerSaveStrategy.SAVE_AS_NEW_AGENT:
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        params = CreateAppParams(
            mode="agent",
            name=payload.new_agent_name or "Untitled Agent",
            description=payload.description or "",
            agent_role=payload.role or "",
            icon_type=payload.icon_type,
            icon=payload.icon,
            icon_background=payload.icon_background,
        )
        return WorkflowComposerRosterSource(workflow_id, binding_ref, params, payload.agent_soul.model_copy(deep=True))

    if payload.save_strategy != ComposerSaveStrategy.SAVE_TO_ROSTER:
        raise ValueError("Roster creation requires a roster save strategy")
    if binding is None:
        raise ValueError("Workflow agent binding not found")
    agent = require_native_composer_agent(session=session, tenant_id=tenant_id, agent_id=binding.agent_id)
    snapshot = find_agent_snapshot(
        session=session, tenant_id=tenant_id, agent_id=agent.id, version_id=binding.current_snapshot_id
    )
    if snapshot is None:
        raise AgentComposerSnapshotMissingError
    soul = (
        payload.agent_soul.model_copy(deep=True)
        if payload.agent_soul is not None
        else AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
    )
    params = CreateAppParams(
        mode="agent",
        name=payload.new_agent_name or agent.name,
        description=payload.description if payload.description is not None else agent.description,
        agent_role=payload.role if payload.role is not None else agent.role,
        icon_type=payload.icon_type if payload.icon_type is not None else agent.icon_type,
        icon=payload.icon if payload.icon is not None else agent.icon,
        icon_background=payload.icon_background if payload.icon_background is not None else agent.icon_background,
    )
    return WorkflowComposerRosterSource(workflow_id, binding_ref, params, soul)


def stage_roster_save(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    workflow_id: str,
    node_id: str,
    account_id: str,
    binding: WorkflowAgentNodeBinding | None,
    payload: ComposerSavePayload,
    source: WorkflowComposerRosterSource,
    settings: AppCreationSettings,
    default_model: tuple[str, str] | None,
    quota: AppQuotaAllowance,
    stage_publication_bindings: StageAgentPublicationBindings,
) -> tuple[WorkflowAgentNodeBinding, WorkflowComposerCreatedApp]:
    """Stage the roster App, published version, Skills and node binding atomically.

    The caller has authorized the effective Soul and confirmed the same source
    under the draft lock. The caller retains commit and rollback ownership and
    publishes App creation and retirement after a successful commit.
    """
    account = session.get(Account, account_id)
    if account is None:
        raise ValueError("Account not found")
    params = source.params
    initial_soul = build_initial_agent_soul(tenant_id, default_model)
    try:
        app = ConsoleAppRepository.insert_app_record(tenant_id, params, account, settings, session=session, quota=quota)
        agent = create_backing_agent_for_app(
            session,
            tenant_id=tenant_id,
            account_id=account_id,
            app_id=app.id,
            name=params.name,
            description=params.description or "",
            role=params.agent_role,
            icon_type=AgentIconType(params.icon_type) if params.icon_type else None,
            icon=params.icon,
            icon_background=params.icon_background,
            initial_soul=initial_soul,
            quota=quota,
        )
    except IntegrityError as exc:
        raise WorkflowComposerRosterNameConflictError from exc

    require_valid_call_agents(
        session,
        tenant_id=tenant_id,
        sources=(
            CallAgentCheckSource(
                agent_id=agent.id,
                soul=source.soul,
                node_id=node_id,
                source_name=agent.name,
                maintainer_id=account_id,
                inline=False,
            ),
        ),
    )
    operation = (
        AgentConfigRevisionOperation.SAVE_NEW_AGENT
        if payload.save_strategy == ComposerSaveStrategy.SAVE_AS_NEW_AGENT
        else AgentConfigRevisionOperation.SAVE_TO_ROSTER
    )
    version = create_composer_snapshot(
        session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        account_id=account_id,
        agent_soul=source.soul,
        operation=operation,
        version_note=payload.version_note,
        home_snapshot_id=None,
        previous_snapshot_id=agent.active_config_snapshot_id,
        summary=agent.description or None,
    )
    agent.active_config_snapshot_id = version.id
    agent.active_config_has_model = agent_soul_has_model(source.soul)
    agent.active_config_is_published = True
    agent.updated_by = account_id
    stage_publication_bindings(
        session,
        tenant_id=tenant_id,
        account_id=account_id,
        app_id=app.id,
        control_space_ids=[space.control_space_id for space in source.soul.knowledge.spaces],
    )

    if binding is not None and binding.agent_id and binding.current_snapshot_id:
        copy_skills = payload.save_strategy == ComposerSaveStrategy.SAVE_AS_NEW_AGENT or bool(
            require_native_composer_agent(
                session=session, tenant_id=tenant_id, agent_id=binding.agent_id
            ).active_config_snapshot_id
        )
        if copy_skills:
            copy_agent_bindings(
                session,
                tenant_id=tenant_id,
                source_agent_id=binding.agent_id,
                source_snapshot_id=binding.current_snapshot_id,
                target_agent_id=agent.id,
                target_snapshot_id=version.id,
                user_id=account_id,
            )

    if binding is None:
        binding = WorkflowAgentNodeBinding(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id=node_id,
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            node_job_config=WorkflowNodeJobConfig(),
            created_by=account_id,
        )
        session.add(binding)
    binding.binding_type = WorkflowAgentBindingType.ROSTER_AGENT
    binding.agent_id = agent.id
    binding.current_snapshot_id = version.id
    if payload.node_job is not None:
        binding.node_job_config = payload.node_job
    binding.updated_by = account_id
    return binding, WorkflowComposerCreatedApp(app_id=app.id, agent_id=agent.id)
