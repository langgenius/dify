"""Agent Workspace transaction participants and retirement/collection persistence."""

from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from typing import Self

from sqlalchemy import ColumnElement, and_, delete, or_, select, tuple_, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from core.agent.workspace import (
    AgentWorkspaceBindingGenerationMismatchError,
    AgentWorkspaceNotFoundError,
    WorkspaceOwnerScope,
)
from libs.datetime_utils import naive_utc_now
from libs.uuid_utils import uuidv7
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigRevision,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentHomeSnapshot,
    AgentScope,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from models.model import App, AppMode, Site
from models.personal_access_token import PersonalAccessToken
from models.workflow import Workflow, WorkflowNodeExecutionModel
from repositories.agent_build_collection_repository import AgentBuildCollectionRepository
from repositories.file.upload_file_repository import lock_added_snapshot_upload_references
from services.agent.resource_collection_store import (
    AgentBuildCollectionIntent,
    AgentDeletionInvariantError,
    AgentResourceCollectionError,
    RetiredBindingReference,
    RetiredWorkspaceReferences,
    WorkflowAgentRetirementPlan,
)
from services.agent.workspace_binding_store import CreatedWorkspaceBinding, WorkspaceBindingTarget
from services.agent_calls.contracts import ParentSurface, TargetKind


def validate_binding_generation(
    binding: AgentWorkspaceBinding,
    *,
    base_home_snapshot_id: str | None,
    agent_config_version_id: str,
    agent_config_version_kind: AgentConfigVersionKind,
) -> None:
    """Require an owner-checked binding to match the expected Agent config and Home generation."""
    if (
        binding.base_home_snapshot_id != base_home_snapshot_id
        or binding.agent_config_version_id != agent_config_version_id
        or binding.agent_config_version_kind != agent_config_version_kind
    ):
        raise AgentWorkspaceBindingGenerationMismatchError(
            "ACTIVE Binding belongs to a different Agent config/Home generation"
        )


def workflow_tool_workspace_owned_by_app(tenant_id: str, app_id: str) -> ColumnElement[bool]:
    """Follow the persisted caller and Binding, independently of optional run-log storage."""
    return (
        select(WorkflowNodeExecutionModel.id)
        .join(
            AgentWorkspaceBinding,
            AgentWorkspaceBinding.id == WorkflowNodeExecutionModel.agent_workspace_binding_id,
        )
        .where(
            WorkflowNodeExecutionModel.workflow_tool_owned_by_app(tenant_id=tenant_id, app_id=app_id),
            WorkflowNodeExecutionModel.workflow_run_id == AgentWorkspace.owner_id,
            WorkflowNodeExecutionModel.app_id == AgentWorkspace.app_id,
            AgentWorkspace.owner_type == AgentWorkspaceOwnerType.WORKFLOW_RUN,
            AgentWorkspaceBinding.tenant_id == tenant_id,
            AgentWorkspaceBinding.app_id == AgentWorkspace.app_id,
            AgentWorkspaceBinding.workspace_id == AgentWorkspace.id,
        )
        .exists()
    )


def has_owned_home_snapshot(session: Session, *, agent: Agent, home_snapshot_id: str) -> bool:
    """Check whether the active Agent owns the active Home snapshot referenced by its configuration."""
    if agent.status != AgentStatus.ACTIVE:
        return False
    return (
        session.scalar(
            select(AgentHomeSnapshot.id).where(
                AgentHomeSnapshot.id == home_snapshot_id,
                AgentHomeSnapshot.tenant_id == agent.tenant_id,
                AgentHomeSnapshot.agent_id == agent.id,
                AgentHomeSnapshot.status == AgentWorkingResourceStatus.ACTIVE,
            )
        )
        is not None
    )


def _temporary_context_workspace_owned_by(
    tenant_id: str, app_id: str, *owner_filters: ColumnElement[bool]
) -> ColumnElement[bool]:
    """Follow the exact private Context owner; a bare matching conversation/run ID never grants retirement scope."""
    return (
        select(AgentCallContext.id)
        .where(
            AgentWorkspace.owner_type == AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT,
            AgentWorkspace.app_id == app_id,
            AgentCallContext.id == AgentWorkspace.owner_id,
            AgentCallContext.tenant_id == tenant_id,
            AgentCallContext.tenant_id == AgentWorkspace.tenant_id,
            AgentCallContext.app_id == app_id,
            AgentCallContext.app_id == AgentWorkspace.app_id,
            AgentCallContext.target_kind == TargetKind.TEMPORARY.value,
            *owner_filters,
        )
        .correlate(AgentWorkspace)
        .exists()
    )


def _direct_native_context_workspace_owned_by(
    tenant_id: str, app_id: str, *owner_filters: ColumnElement[bool]
) -> ColumnElement[bool]:
    """Match direct Native (dify) child Conversation workspaces owned by the parent execution."""
    return (
        select(AgentCallContext.id)
        .where(
            AgentWorkspace.owner_type == AgentWorkspaceOwnerType.CONVERSATION,
            AgentCallContext.id == AgentWorkspace.owner_id,
            AgentCallContext.tenant_id == tenant_id,
            AgentCallContext.tenant_id == AgentWorkspace.tenant_id,
            AgentCallContext.app_id == app_id,
            AgentCallContext.target_kind == TargetKind.DIFY.value,
            *owner_filters,
        )
        .correlate(AgentWorkspace)
        .exists()
    )


def _call_tree_workspace_owned_by_root(
    tenant_id: str, app_id: str, *root_filters: ColumnElement[bool]
) -> ColumnElement[bool]:
    """Match all descendant Native (CONVERSATION) and Temporary (AGENT_CALL_CONTEXT) workspaces in a root Call tree."""
    return (
        select(AgentCallContext.id)
        .join(
            AgentCall,
            and_(
                AgentCall.tenant_id == AgentCallContext.tenant_id,
                AgentCall.context_id == AgentCallContext.id,
            ),
        )
        .join(
            AgentCallParentRun,
            and_(
                AgentCallParentRun.tenant_id == AgentCall.tenant_id,
                AgentCallParentRun.root_run_id == AgentCall.root_run_id,
            ),
        )
        .where(
            AgentCallContext.tenant_id == tenant_id,
            AgentCallContext.tenant_id == AgentWorkspace.tenant_id,
            AgentCallContext.id == AgentWorkspace.owner_id,
            AgentCallParentRun.app_id == app_id,
            AgentCallParentRun.parent_call_id.is_(None),
            *root_filters,
            or_(
                and_(
                    AgentCallContext.target_kind == TargetKind.TEMPORARY.value,
                    AgentWorkspace.owner_type == AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT,
                    AgentWorkspace.app_id == AgentCallContext.app_id,
                ),
                and_(
                    AgentCallContext.target_kind == TargetKind.DIFY.value,
                    AgentWorkspace.owner_type == AgentWorkspaceOwnerType.CONVERSATION,
                ),
            ),
        )
        .correlate(AgentWorkspace)
        .exists()
    )


class AgentWorkspaceRepository:
    """Stage Workspace changes in a supplied session, or open one with ``begin``."""

    def __init__(self, *, session: Session) -> None:
        self._session: Session = session

    @classmethod
    @contextmanager
    def begin(cls, session_factory: sessionmaker[Session]) -> Generator[Self]:
        """Open one transaction for a standalone Workspace operation.

        Use a factory bound to the owning database. The repository is valid
        inside the context, which commits on success and rolls back on error.
        """
        with session_factory.begin() as session:
            yield cls(session=session)

    def prepare_binding_target(
        self, *, scope: WorkspaceOwnerScope, agent_id: str, base_home_snapshot_id: str | None
    ) -> WorkspaceBindingTarget:
        """Read allocation references from the owner transaction without changing ledger rows.

        A supplied Home Snapshot must be active and belong to the tenant Agent.
        Reuse an active Workspace in the full owner scope or assign a new ID.
        """
        home_snapshot_ref = None
        if base_home_snapshot_id is not None:
            home_snapshot_ref = self._session.scalar(
                select(AgentHomeSnapshot.snapshot_ref).where(
                    AgentHomeSnapshot.id == base_home_snapshot_id,
                    AgentHomeSnapshot.tenant_id == scope.tenant_id,
                    AgentHomeSnapshot.agent_id == agent_id,
                    AgentHomeSnapshot.status == AgentWorkingResourceStatus.ACTIVE,
                )
            )
            if home_snapshot_ref is None:
                raise AgentWorkspaceNotFoundError("base Home Snapshot is unavailable")

        workspace = self._session.execute(
            select(AgentWorkspace.id, AgentWorkspace.backend_workspace_ref).where(
                AgentWorkspace.tenant_id == scope.tenant_id,
                AgentWorkspace.app_id == scope.app_id,
                AgentWorkspace.owner_type == scope.owner_type,
                AgentWorkspace.owner_id == scope.owner_id,
                AgentWorkspace.owner_scope_key == scope.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
        ).first()
        if workspace is None:
            return WorkspaceBindingTarget(str(uuidv7()), None, home_snapshot_ref)
        return WorkspaceBindingTarget(workspace.id, workspace.backend_workspace_ref, home_snapshot_ref)

    def stage_binding(
        self,
        *,
        scope: WorkspaceOwnerScope,
        agent_id: str,
        base_home_snapshot_id: str | None,
        agent_config_version_id: str,
        agent_config_version_kind: AgentConfigVersionKind,
        binding: CreatedWorkspaceBinding,
        new_workspace_ref: str | None,
    ) -> None:
        """Stage allocated rows for the prepared owner without committing.

        The allocation must correspond to the prepared target. A new Workspace
        ref is required only when the target represents a new Workspace.
        """
        if new_workspace_ref is not None:
            self._session.add(
                AgentWorkspace(
                    id=binding.workspace_id,
                    tenant_id=scope.tenant_id,
                    app_id=scope.app_id,
                    owner_type=scope.owner_type,
                    owner_id=scope.owner_id,
                    owner_scope_key=scope.owner_scope_key,
                    backend_workspace_ref=new_workspace_ref,
                    status=AgentWorkingResourceStatus.ACTIVE,
                    active_guard=1,
                )
            )
        self._session.add(
            AgentWorkspaceBinding(
                id=binding.id,
                tenant_id=scope.tenant_id,
                app_id=scope.app_id,
                workspace_id=binding.workspace_id,
                agent_id=agent_id,
                base_home_snapshot_id=base_home_snapshot_id,
                agent_config_version_id=agent_config_version_id,
                agent_config_version_kind=agent_config_version_kind,
                backend_binding_ref=binding.backend_binding_ref,
                status=AgentWorkingResourceStatus.ACTIVE,
            )
        )

    def resolve_active_binding_for_scope(
        self, *, scope: WorkspaceOwnerScope, agent_id: str
    ) -> AgentWorkspaceBinding | None:
        """Return the most recent active participant for this Agent and Workspace owner, if present."""
        return self._session.scalar(
            select(AgentWorkspaceBinding)
            .join(
                AgentWorkspace,
                (AgentWorkspace.tenant_id == AgentWorkspaceBinding.tenant_id)
                & (AgentWorkspace.id == AgentWorkspaceBinding.workspace_id),
            )
            .where(
                AgentWorkspaceBinding.tenant_id == scope.tenant_id,
                AgentWorkspaceBinding.app_id == scope.app_id,
                AgentWorkspaceBinding.agent_id == agent_id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                AgentWorkspace.tenant_id == scope.tenant_id,
                AgentWorkspace.app_id == scope.app_id,
                AgentWorkspace.owner_type == scope.owner_type,
                AgentWorkspace.owner_id == scope.owner_id,
                AgentWorkspace.owner_scope_key == scope.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .order_by(AgentWorkspaceBinding.created_at.desc())
            .limit(1)
        )

    def get_active_binding(
        self,
        *,
        tenant_id: str,
        binding_id: str,
        expected_owner_scope: WorkspaceOwnerScope,
        for_update: bool = False,
    ) -> AgentWorkspaceBinding | None:
        """Return the active owner-scoped binding, optionally locking it and its workspace for mutation."""
        stmt = (
            select(AgentWorkspaceBinding)
            .join(
                AgentWorkspace,
                (AgentWorkspace.tenant_id == AgentWorkspaceBinding.tenant_id)
                & (AgentWorkspace.id == AgentWorkspaceBinding.workspace_id),
            )
            .where(
                AgentWorkspaceBinding.id == binding_id,
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.app_id == expected_owner_scope.app_id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                AgentWorkspace.tenant_id == expected_owner_scope.tenant_id,
                AgentWorkspace.app_id == expected_owner_scope.app_id,
                AgentWorkspace.owner_type == expected_owner_scope.owner_type,
                AgentWorkspace.owner_id == expected_owner_scope.owner_id,
                AgentWorkspace.owner_scope_key == expected_owner_scope.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self._session.scalar(stmt)

    def save_binding_session_snapshot(self, *, tenant_id: str, binding_id: str, session_snapshot: str) -> None:
        """Stage a serialized session snapshot for an active binding in the tenant.

        Lock the binding and validate newly referenced uploads in this transaction.
        Raise if the binding is unavailable or a required file is outside the tenant.
        The caller's transaction controls commit and rollback.
        """
        binding = self._session.scalar(
            select(AgentWorkspaceBinding)
            .where(
                AgentWorkspaceBinding.id == binding_id,
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if binding is None:
            raise AgentWorkspaceNotFoundError("ACTIVE Binding is unavailable")
        lock_added_snapshot_upload_references(
            self._session,
            tenant_id=tenant_id,
            previous=binding.session_snapshot,
            current=session_snapshot,
        )
        binding.session_snapshot = session_snapshot

    def retire_binding(self, *, tenant_id: str, binding_id: str) -> str | None:
        """Retire the active tenant binding and its workspace if no active siblings remain."""
        binding = self._session.scalar(
            select(AgentWorkspaceBinding)
            .where(
                AgentWorkspaceBinding.id == binding_id,
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .with_for_update()
        )
        if binding is None:
            return None
        workspace = self._session.scalar(
            select(AgentWorkspace)
            .where(
                AgentWorkspace.id == binding.workspace_id,
                AgentWorkspace.tenant_id == tenant_id,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .with_for_update()
        )
        now = naive_utc_now()
        binding.status = AgentWorkingResourceStatus.RETIRED
        binding.retired_at = now
        if workspace is not None:
            other_binding = self._session.scalar(
                select(AgentWorkspaceBinding.id).where(
                    AgentWorkspaceBinding.tenant_id == tenant_id,
                    AgentWorkspaceBinding.workspace_id == workspace.id,
                    AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                    AgentWorkspaceBinding.id != binding.id,
                )
            )
            if other_binding is None:
                workspace.status = AgentWorkingResourceStatus.RETIRED
                workspace.active_guard = None
                workspace.retired_at = now
        return binding.id

    def retire_workspace(self, *, tenant_id: str, workspace_id: str) -> str | None:
        """Retire a workspace and its active bindings; return None if it is not active or not found."""
        workspace = self._session.scalar(
            select(AgentWorkspace)
            .where(
                AgentWorkspace.id == workspace_id,
                AgentWorkspace.tenant_id == tenant_id,
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
            .with_for_update()
        )
        if workspace is None:
            return None
        now = naive_utc_now()
        workspace.status = AgentWorkingResourceStatus.RETIRED
        workspace.active_guard = None
        workspace.retired_at = now
        bindings = self._session.scalars(
            select(AgentWorkspaceBinding).where(
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.workspace_id == workspace.id,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
            )
        ).all()
        for binding in bindings:
            binding.status = AgentWorkingResourceStatus.RETIRED
            binding.retired_at = now
        return workspace.id

    def retire_all_for_app(self, *, tenant_id: str, app_id: str) -> list[str]:
        """Retire active app Workspaces, including source-app participants in its Workflow runs."""

        workspaces = self._session.scalars(
            select(AgentWorkspace).where(
                AgentWorkspace.tenant_id == tenant_id,
                or_(
                    AgentWorkspace.app_id == app_id,
                    workflow_tool_workspace_owned_by_app(tenant_id, app_id),
                    _direct_native_context_workspace_owned_by(tenant_id, app_id),
                    _call_tree_workspace_owned_by_root(tenant_id, app_id),
                ),
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
        ).all()
        retired: list[str] = []
        for workspace in workspaces:
            workspace_id = self.retire_workspace(tenant_id=tenant_id, workspace_id=workspace.id)
            if workspace_id is not None:
                retired.append(workspace_id)
        return retired

    def retire_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> list[str]:
        """Stage retirement of the run's active Workspaces and their bindings.

        Scope the run to the tenant and owning App, including Workflow Tool
        participants and correlated Temporary contexts. Include already-retired
        IDs so callers can retry collection after committing the transaction.
        """
        workspaces = self._session.scalars(
            select(AgentWorkspace)
            .where(
                AgentWorkspace.tenant_id == tenant_id,
                or_(
                    and_(
                        or_(AgentWorkspace.app_id == app_id, workflow_tool_workspace_owned_by_app(tenant_id, app_id)),
                        AgentWorkspace.owner_type == AgentWorkspaceOwnerType.WORKFLOW_RUN,
                        AgentWorkspace.owner_id == workflow_run_id,
                    ),
                    _temporary_context_workspace_owned_by(
                        tenant_id,
                        app_id,
                        AgentCallContext.surface == ParentSurface.WORKFLOW.value,
                        AgentCallContext.workflow_run_id == workflow_run_id,
                    ),
                    _direct_native_context_workspace_owned_by(
                        tenant_id,
                        app_id,
                        AgentCallContext.surface == ParentSurface.WORKFLOW.value,
                        AgentCallContext.workflow_run_id == workflow_run_id,
                    ),
                    _call_tree_workspace_owned_by_root(
                        tenant_id,
                        app_id,
                        AgentCallParentRun.surface == ParentSurface.WORKFLOW.value,
                        AgentCallParentRun.workflow_run_id == workflow_run_id,
                    ),
                ),
                AgentWorkspace.status.in_((AgentWorkingResourceStatus.ACTIVE, AgentWorkingResourceStatus.RETIRED)),
            )
            # Use a current read after waiting on the lifecycle owner's lock,
            # including when the database has already established a snapshot.
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        retired: list[str] = []
        for workspace in workspaces:
            if workspace.status == AgentWorkingResourceStatus.RETIRED:
                retired.append(workspace.id)
            elif workspace_id := self.retire_workspace(tenant_id=tenant_id, workspace_id=workspace.id):
                retired.append(workspace_id)
        return retired

    def retire_all_for_conversations(
        self, *, tenant_id: str, app_id: str, conversation_ids: Sequence[str]
    ) -> list[str]:
        """Retire active conversation/Chatflow workspaces and their exact private Temporary contexts.

        Preconditions: every conversation id belongs to ``app_id`` under
        ``tenant_id``; the caller resolves ownership. Postconditions: matching
        ACTIVE workspaces and their ACTIVE bindings are RETIRED and their ids
        returned; empty ``conversation_ids`` retires nothing. Never commits.
        """
        if not conversation_ids:
            return []
        workspaces = self._session.scalars(
            select(AgentWorkspace)
            .where(
                AgentWorkspace.tenant_id == tenant_id,
                or_(
                    and_(
                        AgentWorkspace.app_id == app_id,
                        AgentWorkspace.owner_type == AgentWorkspaceOwnerType.CONVERSATION,
                        AgentWorkspace.owner_id.in_(conversation_ids),
                    ),
                    _temporary_context_workspace_owned_by(
                        tenant_id,
                        app_id,
                        AgentCallContext.surface == ParentSurface.AGENT_APP.value,
                        AgentCallContext.conversation_id.in_(conversation_ids),
                    ),
                    _direct_native_context_workspace_owned_by(
                        tenant_id,
                        app_id,
                        AgentCallContext.surface == ParentSurface.AGENT_APP.value,
                        AgentCallContext.conversation_id.in_(conversation_ids),
                    ),
                    _call_tree_workspace_owned_by_root(
                        tenant_id,
                        app_id,
                        AgentCallParentRun.surface == ParentSurface.AGENT_APP.value,
                        AgentCallParentRun.conversation_id.in_(conversation_ids),
                    ),
                ),
                AgentWorkspace.status == AgentWorkingResourceStatus.ACTIVE,
            )
            # Use a current read after waiting on the lifecycle owner's lock,
            # including when the database has already established a snapshot.
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        retired: list[str] = []
        for workspace in workspaces:
            workspace_id = self.retire_workspace(tenant_id=tenant_id, workspace_id=workspace.id)
            if workspace_id is not None:
                retired.append(workspace_id)
        return retired

    def retire_all_for_conversation(self, *, tenant_id: str, app_id: str, conversation_id: str) -> list[str]:
        """Retire active workspaces owned by the conversation, its Chatflow nodes and private Temporary contexts."""
        return self.retire_all_for_conversations(
            tenant_id=tenant_id, app_id=app_id, conversation_ids=(conversation_id,)
        )

    def retire_home_snapshots_for_agent(self, *, tenant_id: str, agent_id: str) -> list[str]:
        """Retire active tenant snapshots and return all matched ids for cleanup retries."""
        return self._retire_home_snapshots(
            AgentHomeSnapshot.tenant_id == tenant_id, AgentHomeSnapshot.agent_id == agent_id
        )

    def retire_home_snapshots_for_tenant(self, *, tenant_id: str) -> list[str]:
        """Retire the tenant's snapshots, including orphans, in the caller's transaction."""
        return self._retire_home_snapshots(AgentHomeSnapshot.tenant_id == tenant_id)

    def _retire_home_snapshots(self, *owner_filters: ColumnElement[bool]) -> list[str]:
        """Stage matched retirements and include already-retired IDs for retry."""
        rows = self._session.scalars(select(AgentHomeSnapshot).where(*owner_filters)).all()
        now = naive_utc_now()
        for row in rows:
            if row.status == AgentWorkingResourceStatus.ACTIVE:
                row.status = AgentWorkingResourceStatus.RETIRED
                row.retired_at = now
        return [row.id for row in rows]


class AgentResourceCollectionRepository:
    """Own short sessions for retirement, reads and finalization of retired resources."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Use the supplied factory so no read session remains open during backend I/O."""
        self._sessions = session_factory

    def retire_unowned_workflow_agents(
        self, *, tenant_id: str, agent_ids: tuple[str, ...], account_id: str | None
    ) -> WorkflowAgentRetirementPlan:
        """Archive orphan Agents, retire resources and delete hidden Apps in one transaction.

        Call only after the Workflow owner transaction commits. Retire tenant-owned
        candidates that lack an exact persisted Workflow owner. A None account ID
        indicates retirement without a user attribution. Include all cleanup IDs
        for retries even when an Agent is already archived or its App is missing.
        Never return a cleanup plan before commit; roll back the transaction on error.
        """
        if not agent_ids:
            return WorkflowAgentRetirementPlan((), (), (), (), ())

        retired_bindings: list[str] = []
        retired_workspaces: list[str] = []
        retired_snapshots: list[str] = []
        with self._sessions.begin() as session:
            retired_agents = self._archive_unowned_workflow_agents(
                session=session, tenant_id=tenant_id, agent_ids=agent_ids, account_id=account_id
            )
            retired_agent_ids = tuple(agent.id for agent in retired_agents)
            backing_app_ids = sorted({agent.backing_app_id for agent in retired_agents if agent.backing_app_id})
            workspaces = AgentWorkspaceRepository(session=session)
            for app_id in backing_app_ids:
                workspaces.retire_all_for_app(tenant_id=tenant_id, app_id=app_id)
                retired_workspaces.extend(
                    session.scalars(
                        select(AgentWorkspace.id).where(
                            AgentWorkspace.tenant_id == tenant_id,
                            AgentWorkspace.app_id == app_id,
                            AgentWorkspace.status == AgentWorkingResourceStatus.RETIRED,
                        )
                    ).all()
                )
            for agent_id in retired_agent_ids:
                bindings = session.scalars(
                    select(AgentWorkspaceBinding).where(
                        AgentWorkspaceBinding.tenant_id == tenant_id,
                        AgentWorkspaceBinding.agent_id == agent_id,
                    )
                ).all()
                for binding in bindings:
                    if binding.status == AgentWorkingResourceStatus.ACTIVE:
                        workspaces.retire_binding(tenant_id=tenant_id, binding_id=binding.id)
                    retired_bindings.append(binding.id)
                retired_snapshots.extend(
                    workspaces.retire_home_snapshots_for_agent(tenant_id=tenant_id, agent_id=agent_id)
                )
            if backing_app_ids:
                backing_apps = session.scalars(
                    select(App)
                    .where(
                        App.tenant_id == tenant_id,
                        App.id.in_(backing_app_ids),
                        App.mode == AppMode.AGENT,
                    )
                    .order_by(App.icon, App.id)
                ).all()
                stored_app_ids = tuple(app.id for app in backing_apps)
                if stored_app_ids:
                    sites = session.scalars(
                        select(Site).where(Site.app_id.in_(stored_app_ids)).order_by(Site.icon, Site.id)
                    ).all()
                    for site in sites:
                        session.delete(site)
                    for app in backing_apps:
                        session.delete(app)

        return WorkflowAgentRetirementPlan(
            app_ids=tuple(backing_app_ids),
            workspace_ids=tuple(retired_workspaces),
            binding_ids=tuple(retired_bindings),
            home_snapshot_ids=tuple(retired_snapshots),
            agent_ids=retired_agent_ids,
        )

    def _archive_unowned_workflow_agents(
        self, *, session: Session, tenant_id: str, agent_ids: tuple[str, ...], account_id: str | None
    ) -> list[Agent]:
        """Stage archival and return candidate rows for the same retirement transaction.

        The supplied IDs are normalized, nonempty candidates. Preserve archival
        audit fields on retries. Do not commit or archive an owned Agent; return
        the already-loaded rows so the caller can derive cleanup IDs without re-querying.
        """
        agents = session.scalars(
            select(Agent).where(
                Agent.tenant_id == tenant_id,
                Agent.id.in_(agent_ids),
                Agent.scope == AgentScope.WORKFLOW_ONLY,
                Agent.status.in_((AgentStatus.ACTIVE, AgentStatus.ARCHIVED)),
            )
        ).all()
        retained_agent_ids = self._retained_workflow_agent_ids(
            session=session, tenant_id=tenant_id, agent_ids=[agent.id for agent in agents]
        )
        now = naive_utc_now()
        cleanup_candidates: list[Agent] = []
        for agent in agents:
            if agent.id not in retained_agent_ids:
                if agent.status == AgentStatus.ACTIVE:
                    agent.status = AgentStatus.ARCHIVED
                    agent.archived_by = account_id
                    agent.archived_at = now
                    agent.updated_by = account_id or agent.updated_by
                    agent.updated_at = now
                cleanup_candidates.append(agent)
        session.flush()
        return cleanup_candidates

    @staticmethod
    def _retained_workflow_agent_ids(*, session: Session, tenant_id: str, agent_ids: list[str]) -> set[str]:
        """Read Agents with an exact persisted Workflow owner without changing state.

        The owner key is tenant, App, Workflow, and Workflow version. Draft and
        every published version, whether current or historical, count equally;
        the App's current-Workflow pointer is not part of ownership.
        """
        if not agent_ids:
            return set()
        values = session.scalars(
            select(WorkflowAgentNodeBinding.agent_id)
            .join(
                Workflow,
                (Workflow.tenant_id == WorkflowAgentNodeBinding.tenant_id)
                & (Workflow.app_id == WorkflowAgentNodeBinding.app_id)
                & (Workflow.id == WorkflowAgentNodeBinding.workflow_id)
                & (Workflow.version == WorkflowAgentNodeBinding.workflow_version),
            )
            .where(
                WorkflowAgentNodeBinding.tenant_id == tenant_id,
                WorkflowAgentNodeBinding.agent_id.in_(agent_ids),
            )
            .distinct()
        ).all()
        return {agent_id for agent_id in values if agent_id}

    def get_retired_binding_reference(self, *, tenant_id: str, binding_id: str) -> RetiredBindingReference | None:
        """Read detached references for a retired binding in the given tenant.

        A retired parent ID directs collection to the entire workspace.
        Missing, foreign, and active bindings return None.
        """
        retired_workspace_id = (
            select(AgentWorkspace.id)
            .where(
                AgentWorkspace.id == AgentWorkspaceBinding.workspace_id,
                AgentWorkspace.tenant_id == tenant_id,
                AgentWorkspace.status == AgentWorkingResourceStatus.RETIRED,
            )
            .scalar_subquery()
        )
        with self._sessions() as session:
            row = (
                session.execute(
                    select(AgentWorkspaceBinding.backend_binding_ref, retired_workspace_id).where(
                        AgentWorkspaceBinding.id == binding_id,
                        AgentWorkspaceBinding.tenant_id == tenant_id,
                        AgentWorkspaceBinding.status == AgentWorkingResourceStatus.RETIRED,
                    )
                )
                .tuples()
                .one_or_none()
            )
            return RetiredBindingReference(*row) if row is not None else None

    def get_retired_workspace_references(
        self, *, tenant_id: str, workspace_id: str
    ) -> RetiredWorkspaceReferences | None:
        """Read one retired workspace and its retired bindings, oldest first.

        The detached result is safe to use after closing the session. A retired
        workspace can have an empty collection plan, which the caller handles.
        """
        with self._sessions() as session:
            workspace_ref = session.scalar(
                select(AgentWorkspace.backend_workspace_ref).where(
                    AgentWorkspace.id == workspace_id,
                    AgentWorkspace.tenant_id == tenant_id,
                    AgentWorkspace.status == AgentWorkingResourceStatus.RETIRED,
                )
            )
            if workspace_ref is None:
                return None
            bindings = session.execute(
                select(AgentWorkspaceBinding.id, AgentWorkspaceBinding.backend_binding_ref)
                .where(
                    AgentWorkspaceBinding.tenant_id == tenant_id,
                    AgentWorkspaceBinding.workspace_id == workspace_id,
                    AgentWorkspaceBinding.status == AgentWorkingResourceStatus.RETIRED,
                )
                .order_by(AgentWorkspaceBinding.created_at)
            ).tuples()
            return RetiredWorkspaceReferences(
                workspace_ref,
                tuple((binding_id, backend_ref) for binding_id, backend_ref in bindings),
            )

    def get_retired_home_snapshot_ref(self, *, tenant_id: str, home_snapshot_id: str) -> str | None:
        """Return the backend reference of an owned retired snapshot, or None if unavailable."""
        with self._sessions() as session:
            return session.scalar(
                select(AgentHomeSnapshot.snapshot_ref).where(
                    AgentHomeSnapshot.id == home_snapshot_id,
                    AgentHomeSnapshot.tenant_id == tenant_id,
                    AgentHomeSnapshot.status == AgentWorkingResourceStatus.RETIRED,
                )
            )

    def get_build_collection_attempt(self, *, tenant_id: str, binding_id: str) -> int | None:
        """Read the Build cleanup claim generation before backend I/O."""
        attempts = AgentBuildCollectionRepository(self._sessions)
        with self._sessions() as session:
            return attempts.current_attempt(session=session, tenant_id=tenant_id, binding_id=binding_id)

    def get_build_collection_attempts(self, *, tenant_id: str, binding_ids: Iterable[str]) -> dict[str, int | None]:
        """Read all requested Build cleanup claim generations from one session."""
        attempts = AgentBuildCollectionRepository(self._sessions)
        with self._sessions() as session:
            return attempts.current_attempts(session=session, tenant_id=tenant_id, binding_ids=binding_ids)

    def settle_build_collection_attempt(self, *, tenant_id: str, binding_id: str) -> None:
        """Settle the observed Build cleanup claim when the retired binding is already gone."""
        attempts = AgentBuildCollectionRepository(self._sessions)
        with self._sessions() as session:
            expected_attempt = attempts.current_attempt(session=session, tenant_id=tenant_id, binding_id=binding_id)
            attempts.complete(
                session=session,
                tenant_id=tenant_id,
                binding_id=binding_id,
                expected_attempt=expected_attempt,
            )
            session.commit()

    def pending_binding_ids(self, *, tenant_id: str, binding_ids: set[str]) -> set[str]:
        """Return the persisted Build subset without changing dispatch state."""
        return AgentBuildCollectionRepository(self._sessions).pending_binding_ids(
            tenant_id=tenant_id, binding_ids=binding_ids
        )

    def claim_next(
        self,
        *,
        tenant_id: str | None = None,
        binding_id: str | None = None,
        excluded_binding_ids: set[str] | None = None,
        retry_interval_seconds: float = 300.0,
        max_attempts: int = 100,
    ) -> AgentBuildCollectionIntent | None:
        """Commit at most one monotonic claim for the next eligible intent."""
        return AgentBuildCollectionRepository(self._sessions).claim_next(
            tenant_id=tenant_id,
            binding_id=binding_id,
            excluded_binding_ids=excluded_binding_ids,
            retry_interval_seconds=retry_interval_seconds,
            max_attempts=max_attempts,
        )

    def record_error(self, *, intent: AgentBuildCollectionIntent, error_type: str) -> None:
        """Record only an exception type on the matching claim generation."""
        AgentBuildCollectionRepository(self._sessions).record_error(intent=intent, error_type=error_type)

    def exhausted(self, *, max_attempts: int) -> list[AgentBuildCollectionIntent]:
        """Return up to 100 retained exhausted intents for operator review."""
        return AgentBuildCollectionRepository(self._sessions).exhausted(max_attempts=max_attempts)

    def delete_retired_binding(
        self, *, tenant_id: str, binding_id: str, backend_binding_ref: str, expected_attempt: int | None
    ) -> None:
        """Commit removal of the exact retired binding whose backend resource was destroyed.

        A still-retired row with a changed reference raises so the collector
        can retry before aggregate purge. Absent or active rows are skipped.
        The Build intent observed before backend I/O settles in the same
        transaction, including when a concurrent collector already removed the row.
        """
        retired_binding = (
            AgentWorkspaceBinding.id == binding_id,
            AgentWorkspaceBinding.tenant_id == tenant_id,
            AgentWorkspaceBinding.status == AgentWorkingResourceStatus.RETIRED,
        )
        attempts = AgentBuildCollectionRepository(self._sessions)
        with self._sessions() as session:
            result = session.execute(
                delete(AgentWorkspaceBinding).where(
                    *retired_binding, AgentWorkspaceBinding.backend_binding_ref == backend_binding_ref
                )
            )
            if isinstance(result, CursorResult) and result.rowcount != 0:
                attempts.complete(
                    session=session, tenant_id=tenant_id, binding_id=binding_id, expected_attempt=expected_attempt
                )
                session.commit()
            elif session.scalar(select(AgentWorkspaceBinding.id).where(*retired_binding)) is not None:
                raise AgentResourceCollectionError(f"Retired Binding {binding_id} changed during collection")
            else:
                attempts.complete(
                    session=session, tenant_id=tenant_id, binding_id=binding_id, expected_attempt=expected_attempt
                )
                session.commit()

    def delete_retired_workspace(
        self,
        *,
        tenant_id: str,
        workspace_id: str,
        references: RetiredWorkspaceReferences,
        expected_attempts: dict[str, int | None],
    ) -> None:
        """Commit removal of the retired workspace and collected bindings in one transaction.

        Call after backend cleanup succeeds. The tenant, retired status and
        backend references must still match the collection plan, and no binding
        for this tenant and workspace may remain visible to the final delete.
        Remaining bindings or changed references roll back both deletes for
        retry. Binding inserts that commit after the final check require
        coordination with the insert path.
        """
        retired_workspace = (
            AgentWorkspace.id == workspace_id,
            AgentWorkspace.tenant_id == tenant_id,
            AgentWorkspace.status == AgentWorkingResourceStatus.RETIRED,
        )
        workspace_match = (*retired_workspace, AgentWorkspace.backend_workspace_ref == references.backend_workspace_ref)
        remaining_bindings = (
            select(AgentWorkspaceBinding.id)
            .where(
                AgentWorkspaceBinding.tenant_id == tenant_id,
                AgentWorkspaceBinding.workspace_id == workspace_id,
            )
            .exists()
        )
        with self._sessions.begin() as session:
            session.execute(
                delete(AgentWorkspaceBinding).where(
                    AgentWorkspaceBinding.tenant_id == tenant_id,
                    AgentWorkspaceBinding.workspace_id == workspace_id,
                    AgentWorkspaceBinding.status == AgentWorkingResourceStatus.RETIRED,
                    tuple_(AgentWorkspaceBinding.id, AgentWorkspaceBinding.backend_binding_ref).in_(
                        references.bindings
                    ),
                    select(AgentWorkspace.id).where(*workspace_match).exists(),
                )
            )
            attempts = AgentBuildCollectionRepository(self._sessions)
            for binding_id, expected_attempt in expected_attempts.items():
                attempts.complete(
                    session=session, tenant_id=tenant_id, binding_id=binding_id, expected_attempt=expected_attempt
                )
            result = session.execute(delete(AgentWorkspace).where(*workspace_match, ~remaining_bindings))
            if (
                isinstance(result, CursorResult)
                and result.rowcount == 0
                and session.scalar(select(AgentWorkspace.id).where(*retired_workspace)) is not None
            ):
                raise AgentResourceCollectionError(f"Retired Workspace {workspace_id} changed during collection")

    def delete_retired_home_snapshot(self, *, tenant_id: str, home_snapshot_id: str, snapshot_ref: str) -> None:
        """Commit removal of the exact retired snapshot after backend deletion.

        A still-retired snapshot with a changed reference raises so collection
        retries before aggregate purge. Absent or active rows are skipped.
        """
        retired_snapshot = (
            AgentHomeSnapshot.id == home_snapshot_id,
            AgentHomeSnapshot.tenant_id == tenant_id,
            AgentHomeSnapshot.status == AgentWorkingResourceStatus.RETIRED,
        )
        with self._sessions() as session:
            result = session.execute(
                delete(AgentHomeSnapshot).where(*retired_snapshot, AgentHomeSnapshot.snapshot_ref == snapshot_ref)
            )
            if isinstance(result, CursorResult) and result.rowcount != 0:
                session.commit()
            elif session.scalar(select(AgentHomeSnapshot.id).where(*retired_snapshot)) is not None:
                raise AgentResourceCollectionError(
                    f"Retired Home Snapshot {home_snapshot_id} changed during collection"
                )

    def purge_archived_agents(self, *, tenant_id: str, agent_ids: Iterable[str]) -> None:
        """Idempotently hard-delete eligible archived Agent aggregates.

        Lock existing targets by Agent ID to serialize concurrent purges.
        Missing targets are a no-op. Every stored target must be ``ARCHIVED``,
        have no ACTIVE Workspace Binding or Home Snapshot, and all dependent rows
        and Agents are deleted and committed in one transaction; an exception
        before commit leaves the transaction to roll back without a partial
        aggregate deletion. Any bound ``difyctl_pat_id`` Personal Access Tokens are
        atomically bulk-revoked in the same transaction before hard-deleting Agents.
        Workflow-owned binding references are retained.
        """
        candidates = tuple(sorted({agent_id for agent_id in agent_ids if agent_id}))
        if not candidates:
            return

        with self._sessions.begin() as session:
            agents = session.scalars(
                select(Agent)
                .where(Agent.tenant_id == tenant_id, Agent.id.in_(candidates))
                .order_by(Agent.id)
                .with_for_update()
            ).all()
            if not agents:
                return

            stored_ids = [agent.id for agent in agents]
            non_archived_ids = [agent.id for agent in agents if agent.status != AgentStatus.ARCHIVED]
            if non_archived_ids:
                raise AgentDeletionInvariantError(
                    f"Agents must be ARCHIVED before deletion: {', '.join(non_archived_ids)}"
                )

            active_binding_id = session.scalar(
                select(AgentWorkspaceBinding.id)
                .where(
                    AgentWorkspaceBinding.tenant_id == tenant_id,
                    AgentWorkspaceBinding.agent_id.in_(stored_ids),
                    AgentWorkspaceBinding.status == AgentWorkingResourceStatus.ACTIVE,
                )
                .limit(1)
            )
            if active_binding_id is not None:
                raise AgentDeletionInvariantError(f"Agent aggregate still has ACTIVE Binding {active_binding_id}")

            active_home_id = session.scalar(
                select(AgentHomeSnapshot.id)
                .where(
                    AgentHomeSnapshot.tenant_id == tenant_id,
                    AgentHomeSnapshot.agent_id.in_(stored_ids),
                    AgentHomeSnapshot.status == AgentWorkingResourceStatus.ACTIVE,
                )
                .limit(1)
            )
            if active_home_id is not None:
                raise AgentDeletionInvariantError(f"Agent aggregate still has ACTIVE Home Snapshot {active_home_id}")

            difyctl_pat_ids = [agent.difyctl_pat_id for agent in agents if agent.difyctl_pat_id]
            if difyctl_pat_ids:
                session.execute(
                    update(PersonalAccessToken)
                    .where(
                        PersonalAccessToken.id.in_(difyctl_pat_ids),
                        PersonalAccessToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=naive_utc_now())
                )

            for model in (
                AgentDebugConversation,
                AgentConfigRevision,
                AgentConfigDraft,
                AgentConfigSnapshot,
                AgentHomeSnapshot,
                AgentWorkspaceBinding,
            ):
                session.execute(
                    delete(model).where(
                        model.tenant_id == tenant_id,
                        model.agent_id.in_(stored_ids),
                    )
                )
            for agent in sorted(agents, key=lambda item: (item.icon or "", item.id)):
                session.delete(agent)
