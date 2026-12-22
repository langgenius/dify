"""Space access backed by the capability broker shared with the other KnowledgeFS transports."""

from collections.abc import Callable
from typing import Protocol

from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_operations import is_operation_ready
from services.knowledge_fs.space_access.contracts import SpaceGrant


class InteractiveCapabilityIssuer(Protocol):
    """The one broker call a console request needs: a capability for one operation on one space."""

    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability: ...


class NamespaceCapabilityIssuer(Protocol):
    """The broker call for an operation on the workspace's namespace rather than one knowledge base."""

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability: ...


class CapabilitySpaceAccess:
    def __init__(self, *, load_issuer: Callable[[], InteractiveCapabilityIssuer]) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_issuer = load_issuer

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
        if not is_operation_ready(operation):
            raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation}")
        try:
            issued = self._load_issuer().issue_interactive(
                tenant_id=workspace_id,
                account_id=account_id,
                control_space_id=control_space_id,
                operation_id=operation,
                resource_id=resource_id,
                trace_id=trace_id,
            )
        except KnowledgeFSProductNotFoundError as error:
            raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
        except PermissionError as error:
            raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
        return SpaceGrant(
            operation=operation,
            workspace_id=workspace_id,
            knowledge_space_id=issued.knowledge_space_id,
            knowledge_space_revision=issued.knowledge_space_revision,
            capability_token=issued.token,
            trace_id=issued.trace_id,
            expires_at=issued.expires_at,
        )


class CapabilityWorkspaceAccess:
    def __init__(self, *, load_issuer: Callable[[], NamespaceCapabilityIssuer]) -> None:
        self._load_issuer = load_issuer

    def authorize(self, *, workspace_id: str, account_id: str, operation: KnowledgeFSOperation) -> SpaceGrant:
        if not is_operation_ready(operation):
            raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation}")
        try:
            issued = self._load_issuer().issue_namespace_interactive(
                tenant_id=workspace_id, account_id=account_id, operation_id=operation
            )
        except KnowledgeFSProductNotFoundError as error:
            raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
        except PermissionError as error:
            raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
        return SpaceGrant(
            operation=operation,
            workspace_id=workspace_id,
            knowledge_space_id=workspace_id,
            knowledge_space_revision=0,
            capability_token=issued.token,
            trace_id=issued.trace_id,
            expires_at=issued.expires_at,
        )
