"""Owner-scoped mutations shared by app and pipeline workflow versions."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from configs import dify_config
from libs.datetime_utils import naive_utc_now
from models.agent import WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.model import App
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowVersionCounter
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.workflow.reference import WorkflowRef


def find_draft_workflow(session: Session, *, tenant_id: str, app_id: str) -> Workflow | None:
    """Read the scoped App draft, if present, in the caller's active session."""
    return session.scalar(
        select(Workflow)
        .where(
            Workflow.tenant_id == tenant_id,
            Workflow.app_id == app_id,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
        .limit(1)
    )


def update_workflow(
    *,
    session: Session,
    account_id: str,
    data: dict[str, Any],
    workflow_ref: WorkflowRef,
) -> Workflow | None:
    """
    Update workflow attributes

    :param session: SQLAlchemy database session
    :param account_id: Account ID (for permission check)
    :param data: Dictionary containing fields to update
    :param workflow_ref: Owner-bound workflow reference
    :return: Updated workflow or None if not found
    """
    stmt = select(Workflow).where(
        Workflow.id == workflow_ref.workflow_id,
        Workflow.tenant_id == workflow_ref.tenant_id,
        Workflow.app_id == workflow_ref.owner_id,
    )
    workflow = session.scalar(stmt)

    if not workflow:
        return None

    allowed_fields = ["marked_name", "marked_comment"]

    for field, value in data.items():
        if field in allowed_fields:
            setattr(workflow, field, value)

    workflow.updated_by = account_id
    workflow.updated_at = naive_utc_now()

    return workflow


def delete_workflow(*, session: Session, workflow_ref: WorkflowRef, active_version_id: str | None = None) -> list[str]:
    """Stage a published Workflow and its binding owners for deletion.

    The exact owner key is tenant, App, Workflow, and Workflow version. The
    Workflow row lock serializes source-version reads and restoration with
    deletion. The caller must commit successfully before retiring the
    returned, sorted and deduplicated inline Agent candidates.

    :param session: SQLAlchemy database session
    :param workflow_ref: Owner-bound workflow reference
    :return: Inline Agent IDs whose owner binding is staged for deletion
    :raises: ValueError if workflow not found
    :raises: WorkflowInUseError if workflow is in use
    :raises: DraftWorkflowDeletionError if workflow is a draft version
    """
    stmt = (
        select(Workflow)
        .where(
            Workflow.id == workflow_ref.workflow_id,
            Workflow.tenant_id == workflow_ref.tenant_id,
            Workflow.app_id == workflow_ref.owner_id,
        )
        .with_for_update()
    )
    workflow = session.scalar(stmt)

    if not workflow:
        raise ValueError(f"Workflow with ID {workflow_ref.workflow_id} not found")

    if active_version_id == workflow.id:
        raise WorkflowInUseError("Cannot delete the active workflow version")

    # Check if workflow is a draft version
    if workflow.version == Workflow.VERSION_DRAFT:
        raise DraftWorkflowDeletionError("Cannot delete draft workflow versions")

    # Check if this workflow is currently referenced by an app
    app_stmt = select(App).where(App.workflow_id == workflow_ref.workflow_id)
    app = session.scalar(app_stmt)
    if app:
        # Cannot delete a workflow that's currently in use by an app
        raise WorkflowInUseError(f"Cannot delete workflow that is currently in use by app '{app.id}'")

    # Don't use workflow.tool_published as it's not accurate for specific workflow versions
    # Check if there's a tool provider using this specific workflow version
    tool_provider = session.scalar(
        select(WorkflowToolProvider).where(
            WorkflowToolProvider.tenant_id == workflow.tenant_id,
            WorkflowToolProvider.app_id == workflow.app_id,
            WorkflowToolProvider.version == workflow.version,
        )
    )

    if tool_provider:
        # Cannot delete a workflow that's published as a tool
        raise WorkflowInUseError("Cannot delete workflow that is published as a tool")

    bindings = session.scalars(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
            WorkflowAgentNodeBinding.app_id == workflow.app_id,
            WorkflowAgentNodeBinding.workflow_id == workflow.id,
            WorkflowAgentNodeBinding.workflow_version == workflow.version,
        )
    ).all()
    retirement_candidates = sorted(
        {
            binding.agent_id
            for binding in bindings
            if binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id
        }
    )
    for binding in bindings:
        session.delete(binding)
    session.delete(workflow)
    return retirement_candidates


def list_workflow_versions(
    session: Session,
    tenant_id: str,
    owner_id: str,
    page: int,
    limit: int,
    user_id: str | None,
    named_only: bool,
    *,
    include_draft: bool = True,
) -> tuple[Sequence[Workflow], bool]:
    """List owner-bound versions in editor order, with a stable tie breaker for paging."""
    stmt = (
        select(Workflow)
        .where(Workflow.tenant_id == tenant_id, Workflow.app_id == owner_id)
        # The draft leads the list; its `created_at` is the app's creation time, so it would
        # otherwise sort last. Published versions then order by publish time: `version` is a
        # stringified timestamp whose microseconds are omitted when zero, so ordering by it
        # misplaces versions across second boundaries, and `version_number` is NULL for
        # versions published before numbering was introduced.
        .order_by(
            (Workflow.version == Workflow.VERSION_DRAFT).desc(),
            Workflow.created_at.desc(),
            Workflow.id.desc(),
        )
        .limit(limit + 1)
        .offset((page - 1) * limit)
    )

    if user_id:
        stmt = stmt.where(Workflow.created_by == user_id)

    if named_only:
        stmt = stmt.where(Workflow.marked_name != "")

    if not include_draft:
        stmt = stmt.where(Workflow.version != Workflow.VERSION_DRAFT)

    workflows = session.scalars(stmt).all()

    has_more = len(workflows) > limit
    if has_more:
        workflows = workflows[:-1]

    return workflows, has_more


def allocate_version_number(*, session: Session, app_id: str) -> int:
    """Reserve and return the next version number for `app_id`.

    The upsert acquires a row lock that is held until the caller's transaction
    commits, so concurrent publishes of the same app serialize and never receive
    the same number. Callers must run inside a transaction; if it rolls back,
    both the counter update and workflow creation roll back, leaving the number
    available for the next successful publish.
    """
    # Dialect-specific upsert: the
    # ORM cannot express "insert or increment" and a read-then-write would race.
    # PostgreSQL returns the new value inline; MySQL has no RETURNING, so the
    # value is read back within the same transaction while the row is still
    # locked by the upsert.
    if dify_config.SQLALCHEMY_DATABASE_URI_SCHEME == "postgresql":
        stmt = (
            pg_insert(WorkflowVersionCounter)
            .values(app_id=app_id, last_version_number=1)
            .on_conflict_do_update(
                index_elements=[WorkflowVersionCounter.app_id],
                set_={"last_version_number": WorkflowVersionCounter.last_version_number + 1},
            )
            .returning(WorkflowVersionCounter.last_version_number)
        )
        version_number = session.scalar(stmt)
    else:
        insert_stmt = mysql_insert(WorkflowVersionCounter).values(app_id=app_id, last_version_number=1)
        session.execute(
            insert_stmt.on_duplicate_key_update(  # type: ignore[attr-defined]
                last_version_number=WorkflowVersionCounter.last_version_number + 1,
            )
        )
        version_number = session.scalar(
            select(WorkflowVersionCounter.last_version_number).where(WorkflowVersionCounter.app_id == app_id)
        )

    if version_number is None:
        raise ValueError(f"Failed to allocate a workflow version number for app {app_id}.")
    return version_number
