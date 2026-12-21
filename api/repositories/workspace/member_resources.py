"""Effects of a member leaving a workspace that every removal path shares."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from models.account import TenantAccountJoin, TenantAccountRole
from models.dataset import Dataset
from models.model import App


def lock_workspace_owner(session: Session, workspace_id: str) -> str | None:
    """Return the workspace owner's account id under its membership row lock; None for an ownerless workspace.

    Raises ``ValueError`` when the workspace has more than one owner.
    """
    owner_ids = tuple(
        session.scalars(
            select(TenantAccountJoin.account_id)
            .where(TenantAccountJoin.tenant_id == workspace_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
            .order_by(TenantAccountJoin.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if len(owner_ids) > 1:
        raise ValueError(f"Workspace {workspace_id} has more than one owner.")
    return next(iter(owner_ids), None)


def hand_off_removed_member_resources(
    session: Session, *, workspace_id: str, account_id: str, owner_id: str, actor_account_id: str | None
) -> None:
    """Give a departing member's apps, datasets and KnowledgeFS Spaces to ``owner_id``, and revoke the
    member's KnowledgeFS access, inside the caller's transaction.

    Preconditions: the caller holds the member's and the owner's membership row locks and deletes the
    member's row before committing. ``actor_account_id`` is None when no Dify account requested the
    removal.
    """
    session.execute(
        update(App).where(App.tenant_id == workspace_id, App.maintainer == account_id).values(maintainer=owner_id)
    )
    session.execute(
        update(Dataset)
        .where(Dataset.tenant_id == workspace_id, Dataset.maintainer == account_id)
        .values(maintainer=owner_id)
    )
    from services.knowledge_fs.membership_changes import (
        KnowledgeFSWorkspaceMembershipChange,
        apply_workspace_membership_change,
    )

    apply_workspace_membership_change(
        session=session,
        tenant_id=workspace_id,
        actor_account_id=actor_account_id,
        account_ids=(account_id,),
        change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
        removed_account_id=account_id,
        replacement_owner_account_id=owner_id,
    )
