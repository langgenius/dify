"""Shared roster queries that run within the caller's session."""

from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from libs.helper import escape_like_pattern, to_timestamp
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentScope,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.enums import AppStatus
from models.model import App
from models.workflow import Workflow
from services.agent.agent_app_contracts import AgentAppReference, AgentReferencingWorkflow
from services.agent.build_session_store import AgentDraftSummary


def unique_roster_name(session: Session, *, tenant_id: str, requested: str) -> str:
    """Choose the first unused import name within the caller's transaction.

    Only active roster Agents in the target workspace reserve names. The write
    transaction must still enforce the unique-name constraint at commit.
    """
    candidates = [requested]
    for index in range(1, 100):
        suffix = " import" if index == 1 else f" import {index}"
        candidates.append(f"{requested[: 255 - len(suffix)]}{suffix}")
    existing = set(
        session.scalars(
            select(Agent.name).where(
                Agent.tenant_id == tenant_id,
                Agent.scope == AgentScope.ROSTER,
                Agent.status == AgentStatus.ACTIVE,
                Agent.name.in_(candidates),
            )
        ).all()
    )
    return next(candidate for candidate in candidates if candidate not in existing)


def find_agent_draft(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    draft_type: AgentConfigDraftType,
    account_id: str | None,
    for_update: bool = False,
) -> AgentConfigDraft | None:
    """Load the latest owner-scoped draft. A locking read refreshes cached state without flushing it."""
    stmt = select(AgentConfigDraft).where(
        AgentConfigDraft.tenant_id == tenant_id,
        AgentConfigDraft.agent_id == agent_id,
        AgentConfigDraft.draft_type == draft_type,
        AgentConfigDraft.account_id == (account_id if draft_type == AgentConfigDraftType.DEBUG_BUILD else None),
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True, autoflush=False)
    return session.scalar(stmt.order_by(AgentConfigDraft.updated_at.desc()).limit(1))


def find_roster_package_draft(session: Session, *, tenant_id: str, agent_id: str) -> AgentConfigDraft | None:
    """Load the package's normal draft by its shared owner key, without changing it."""
    return session.scalar(
        select(AgentConfigDraft)
        .where(
            AgentConfigDraft.tenant_id == tenant_id,
            AgentConfigDraft.agent_id == agent_id,
            AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT,
            AgentConfigDraft.draft_owner_key == "",
        )
        .limit(1)
    )


def project_agent_draft_summary(draft: AgentConfigDraft) -> AgentDraftSummary:
    """Project a loaded draft into detached metadata, with audit timestamps in epoch seconds."""
    return AgentDraftSummary(
        id=draft.id,
        agent_id=draft.agent_id,
        draft_type=draft.draft_type.value,
        account_id=draft.account_id,
        base_snapshot_id=draft.base_snapshot_id,
        created_by=draft.created_by,
        updated_by=draft.updated_by,
        created_at=to_timestamp(draft.created_at),
        updated_at=to_timestamp(draft.updated_at),
    )


@dataclass(frozen=True)
class PublishedWorkflowReference:
    """A current published workflow and its referencing nodes for one roster Agent."""

    app: App
    workflow_id: str
    workflow_version: str
    node_ids: tuple[str, ...]


def project_referencing_workflow(reference: PublishedWorkflowReference) -> AgentReferencingWorkflow:
    """Detach the published workflow's presentation fields while its App is loaded."""
    app = reference.app
    return AgentReferencingWorkflow(
        app_id=app.id,
        app_name=app.name,
        app_icon_type=app.icon_type.value if app.icon_type else None,
        app_icon=app.icon,
        app_icon_background=app.icon_background,
        app_mode=str(app.mode),
        app_status=app.status,
        app_updated_at=to_timestamp(app.updated_at),
        workflow_id=reference.workflow_id,
        workflow_version=reference.workflow_version,
        node_ids=list(reference.node_ids),
    )


def build_roster_agents_stmt(*, tenant_id: str, keyword: str | None = None) -> Select[tuple[Agent]]:
    """Build the non-archived roster query for one tenant, optionally filtered by name."""
    stmt = select(Agent).where(
        Agent.tenant_id == tenant_id,
        Agent.scope == AgentScope.ROSTER,
        Agent.status != AgentStatus.ARCHIVED,
    )
    if keyword:
        escaped_keyword = escape_like_pattern(keyword)
        stmt = stmt.where(Agent.name.ilike(f"%{escaped_keyword}%", escape="\\"))
    return stmt.order_by(Agent.updated_at.desc())


def load_published_workflows_by_agent_id(
    session: Session, *, tenant_id: str, agent_ids: list[str]
) -> dict[str, tuple[PublishedWorkflowReference, ...]]:
    """Group current published workflow references within a tenant and the caller's session.

    The caller projects the loaded Apps before closing its session. Each workflow
    appears once per Agent, with unique, sorted node IDs.
    """
    if not agent_ids:
        return {}

    bindings = list(
        session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == tenant_id,
                WorkflowAgentNodeBinding.agent_id.in_(agent_ids),
                WorkflowAgentNodeBinding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT,
                WorkflowAgentNodeBinding.workflow_version != Workflow.VERSION_DRAFT,
            )
        ).all()
    )
    if not bindings:
        return {}

    app_ids = {binding.app_id for binding in bindings}
    apps = {
        app.id: app
        for app in session.scalars(
            select(App).where(
                App.tenant_id == tenant_id,
                App.id.in_(app_ids),
                App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
            )
        ).all()
    }

    grouped: dict[str, dict[tuple[str, str], tuple[App, str, list[str]]]] = {}
    for binding in bindings:
        app = apps.get(binding.app_id)
        if binding.agent_id and app is not None and app.workflow_id == binding.workflow_id:
            by_workflow = grouped.setdefault(binding.agent_id, {})
            key = (binding.app_id, binding.workflow_id)
            _, _, node_ids = by_workflow.setdefault(key, (app, binding.workflow_version, []))
            node_ids.append(binding.node_id)

    result: dict[str, tuple[PublishedWorkflowReference, ...]] = {}
    for agent_id, by_workflow in grouped.items():
        references = [
            PublishedWorkflowReference(
                app=app,
                workflow_id=workflow_id,
                workflow_version=workflow_version,
                node_ids=tuple(sorted(set(node_ids))),
            )
            for (_, workflow_id), (app, workflow_version, node_ids) in by_workflow.items()
        ]
        references.sort(key=lambda item: (-(to_timestamp(item.app.updated_at) or 0), item.app.name.lower()))
        result[agent_id] = tuple(references)
    return result


def load_reference_counts_by_agent_id(
    session: Session,
    *,
    tenant_id: str,
    agent_ids: list[str],
    calling_apps: dict[str, list[AgentAppReference]],
) -> dict[str, int]:
    """Count the union by public App ID, even if multiple paths point to the same App."""
    referenced_app_ids_by_agent_id = {
        target: {item["app_id"] for item in parents} for target, parents in calling_apps.items()
    }
    if not agent_ids:
        return {}

    bindings = list(
        session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == tenant_id,
                WorkflowAgentNodeBinding.agent_id.in_(agent_ids),
                WorkflowAgentNodeBinding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT,
            )
        ).all()
    )
    if not bindings:
        return {target: len(ids) for target, ids in referenced_app_ids_by_agent_id.items()}

    app_ids = {binding.app_id for binding in bindings}
    apps = {
        app.id: app
        for app in session.scalars(
            select(App).where(
                App.tenant_id == tenant_id,
                App.id.in_(app_ids),
                App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
            )
        ).all()
    }
    workflow_ids = {binding.workflow_id for binding in bindings}
    workflows = {
        workflow.id: workflow
        for workflow in session.scalars(
            select(Workflow).where(
                Workflow.tenant_id == tenant_id,
                Workflow.id.in_(workflow_ids),
            )
        ).all()
    }

    for binding in bindings:
        app = apps.get(binding.app_id)
        workflow = workflows.get(binding.workflow_id)
        if (
            binding.agent_id
            and app is not None
            and workflow is not None
            and workflow.app_id == binding.app_id
            and workflow.version == binding.workflow_version
            and (workflow.version == Workflow.VERSION_DRAFT or app.workflow_id == workflow.id)
        ):
            referenced_app_ids_by_agent_id.setdefault(binding.agent_id, set()).add(binding.app_id)

    return {agent_id: len(app_ids) for agent_id, app_ids in referenced_app_ids_by_agent_id.items()}
