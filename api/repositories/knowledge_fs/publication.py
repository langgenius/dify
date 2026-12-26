"""KnowledgeFS Agent bindings managed within a caller-owned transaction."""

from collections.abc import Callable
from typing import Protocol

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from enums.knowledge_fs import KnowledgeFSControlSpacePermissionRole
from models.agent import Agent, AgentConfigSnapshot, WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.agent_config_entities import AgentSoulConfig
from models.knowledge_fs import AppKnowledgeFSSpaceJoin, KnowledgeFSAppSpaceJoinType, KnowledgeFSControlSpace
from models.workflow import Workflow
from repositories.knowledge_fs.app_bindings import lock_app
from repositories.sqlalchemy_knowledge_fs_control_space_repository import resolve_local_roles
from services.knowledge_fs.app_bindings.contracts import normalize_binding_ids


class StageAgentPublicationBindings(Protocol):
    def __call__(
        self, session: Session, *, tenant_id: str, account_id: str, app_id: str, control_space_ids: list[str]
    ) -> None:
        """Stage previously authorized KnowledgeFS bindings in the same publication transaction."""
        ...


class KnowledgeFSAgentBindingStager(Protocol):
    def stage_authorized_bindings(
        self,
        *,
        session: Session,
        tenant_id: str,
        actor_account_id: str,
        app_id: str,
        control_space_ids: list[str],
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> object:
        """Reconcile authorized Agent bindings without committing the caller's transaction."""
        ...


def has_app_bindings(
    session: Session, *, tenant_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
) -> bool:
    """Serialize an empty-set publication with the first insert for the same App."""
    lock_app(session, tenant_id, app_id)
    return (
        session.scalar(
            select(AppKnowledgeFSSpaceJoin.id)
            .where(
                AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
                AppKnowledgeFSSpaceJoin.app_id == app_id,
                AppKnowledgeFSSpaceJoin.join_type == caller_kind,
            )
            .limit(1)
            .with_for_update()
        )
        is not None
    )


def stage_published_agent_knowledge_bindings(
    session: Session,
    *,
    tenant_id: str,
    account_id: str,
    app_id: str,
    control_space_ids: list[str],
    load_stager: Callable[[], KnowledgeFSAgentBindingStager],
) -> None:
    """Stage previously authorized bindings using the open publication transaction.

    An empty target list clears existing Agent bindings. With no targets and no
    existing bindings, return without loading KnowledgeFS. The caller commits.
    """
    if control_space_ids or has_app_bindings(
        session, tenant_id=tenant_id, app_id=app_id, caller_kind=KnowledgeFSAppSpaceJoinType.AGENT
    ):
        load_stager().stage_authorized_bindings(
            session=session,
            tenant_id=tenant_id,
            actor_account_id=account_id,
            app_id=app_id,
            control_space_ids=normalize_binding_ids(control_space_ids),
            caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
        )


def collect_workflow_agent_knowledge_space_ids(*, session: Session, workflow: Workflow) -> tuple[str, ...]:
    """Return space IDs from frozen, tenant/app/workflow-scoped Agent snapshots.

    The caller flushes newly staged bindings before reading and owns the publish
    transaction. Only bound snapshots contribute to the result; no writes occur.
    """
    # Publication freezes the *active* roster snapshot, not the one saved in the draft.
    snapshot_id = WorkflowAgentNodeBinding.current_snapshot_id
    if workflow.version == Workflow.VERSION_DRAFT:
        active = (
            select(Agent.active_config_snapshot_id)
            .where(Agent.tenant_id == workflow.tenant_id, Agent.id == WorkflowAgentNodeBinding.agent_id)
            .correlate(WorkflowAgentNodeBinding)
            .scalar_subquery()
        )
        snapshot_id = case(
            (WorkflowAgentNodeBinding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT, active),
            else_=snapshot_id,
        )
    snapshots = session.scalars(
        select(AgentConfigSnapshot)
        .join(
            WorkflowAgentNodeBinding,
            (
                (WorkflowAgentNodeBinding.tenant_id == AgentConfigSnapshot.tenant_id)
                & (WorkflowAgentNodeBinding.agent_id == AgentConfigSnapshot.agent_id)
                & (snapshot_id == AgentConfigSnapshot.id)
            ),
        )
        .where(
            WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
            WorkflowAgentNodeBinding.app_id == workflow.app_id,
            WorkflowAgentNodeBinding.workflow_id == workflow.id,
            WorkflowAgentNodeBinding.workflow_version == workflow.version,
        )
        .order_by(WorkflowAgentNodeBinding.node_id)
    )
    return tuple(
        dict.fromkeys(
            binding.control_space_id
            for snapshot in snapshots
            for binding in AgentSoulConfig.model_validate(snapshot.config_snapshot_dict).knowledge.spaces
        )
    )


def workflow_binding_roles(
    session: Session, *, tenant_id: str, actor_account_id: str, control_space_ids: list[str]
) -> dict[str, KnowledgeFSControlSpacePermissionRole | None]:
    """Read only the tenant's published targets in the caller's transaction, denying absent spaces."""
    spaces = session.scalars(
        select(KnowledgeFSControlSpace).where(
            KnowledgeFSControlSpace.tenant_id == tenant_id, KnowledgeFSControlSpace.id.in_(control_space_ids)
        )
    ).all()
    roles = resolve_local_roles(session, control_spaces=spaces, account_id=actor_account_id)
    return {space_id: roles.get(space_id) for space_id in control_space_ids}
