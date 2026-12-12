"""What a KnowledgeFS use case needs before it may forward one operation."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation


@dataclass(frozen=True, slots=True)
class SpaceGrant:
    """Permission to run one operation on one Agent Knowledge Base, valid until ``expires_at``."""

    operation: KnowledgeFSOperation
    workspace_id: str
    knowledge_space_id: str
    knowledge_space_revision: int
    capability_token: str = field(repr=False)
    trace_id: str
    expires_at: datetime


class SpaceAccess(Protocol):
    def authorize(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> SpaceGrant:
        """Grant the account one operation on a knowledge base of the workspace.

        ``trace_id`` renews an earlier grant under the same trace; ``None`` starts a new trace.

        Raises ``KnowledgeFSSpaceNotFoundError`` when the knowledge base is not visible to the
        account, ``KnowledgeFSAccessDeniedError`` when it is visible but the operation is not
        allowed, ``KnowledgeFSOperationUnavailableError`` when the deployment cannot run it, and
        ``KnowledgeFSCapabilityConfigurationError`` when capability signing is misconfigured.
        """
        ...


class WorkspaceAccess(Protocol):
    def authorize(self, *, workspace_id: str, account_id: str, operation: KnowledgeFSOperation) -> SpaceGrant:
        """Grant the account one workspace-wide operation, addressed as the workspace's own namespace.

        The grant names the workspace as its knowledge base, at revision 0, as KnowledgeFS expects for
        operations outside any knowledge base. Raises as ``SpaceAccess.authorize`` does.
        """
        ...


def authorize_request(
    space_access: SpaceAccess,
    context: RequestContext,
    control_space_id: str,
    operation: KnowledgeFSOperation,
    *,
    resource_id: str | None = None,
) -> SpaceGrant:
    """Grant the request's account one operation on a knowledge base of its active workspace.

    Raises as ``SpaceAccess.authorize`` does.
    """
    return space_access.authorize(
        workspace_id=context.active_workspace_id,
        account_id=context.account_id,
        control_space_id=control_space_id,
        operation=operation,
        resource_id=resource_id,
    )
