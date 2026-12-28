"""Members and channels kept by Dify's control-plane service."""

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from typing import Protocol

from pydantic import ValidationError

from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError, KnowledgeFSSpaceNotFoundError
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import (
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSExternalAccessResponse,
    KnowledgeFSMemberBindingPayload,
    KnowledgeFSPermissionListResponse,
)
from services.knowledge_fs.space_members.contracts import (
    ExternalAccess,
    ExternalAccessChange,
    MemberGrant,
    Permission,
)
from services.knowledge_fs.space_members.errors import SpaceMembersRequestInvalidError
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError


class _ControlPlane(Protocol):
    def list_permissions(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSPermissionListResponse: ...

    def replace_members(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        members: Sequence[KnowledgeFSMemberBindingPayload],
    ) -> KnowledgeFSPermissionListResponse: ...

    def get_external_access(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSExternalAccessResponse: ...

    def update_external_access(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSExternalAccessPayload
    ) -> KnowledgeFSExternalAccessResponse: ...


class ControlPlaneSpaceMembers:
    def __init__(self, *, load_control_plane: Callable[[], _ControlPlane]) -> None:
        self._load_control_plane = load_control_plane

    def list_permissions(self, *, workspace_id: str, account_id: str, control_space_id: str) -> tuple[Permission, ...]:
        with _member_errors():
            listing = self._load_control_plane().list_permissions(
                tenant_id=workspace_id, actor_account_id=account_id, control_space_id=control_space_id
            )
        return _permissions(listing)

    def replace_members(
        self, *, workspace_id: str, account_id: str, control_space_id: str, members: tuple[MemberGrant, ...]
    ) -> tuple[Permission, ...]:
        with _member_errors():
            listing = self._load_control_plane().replace_members(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                members=[
                    KnowledgeFSMemberBindingPayload(account_id=member.account_id, role=member.role)
                    for member in members
                ],
            )
        return _permissions(listing)

    def get_external_access(self, *, workspace_id: str, account_id: str, control_space_id: str) -> ExternalAccess:
        with _member_errors():
            access = self._load_control_plane().get_external_access(
                tenant_id=workspace_id, actor_account_id=account_id, control_space_id=control_space_id
            )
        return _external_access(access)

    def update_external_access(
        self, *, workspace_id: str, account_id: str, control_space_id: str, change: ExternalAccessChange
    ) -> ExternalAccess:
        with _member_errors():
            access = self._load_control_plane().update_external_access(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                payload=KnowledgeFSExternalAccessPayload(
                    service_api_enabled=change.service_api_enabled,
                    agent_enabled=change.agent_enabled,
                    workflow_enabled=change.workflow_enabled,
                    mcp_enabled=change.mcp_enabled,
                    personal_agent_enabled=change.personal_agent_enabled,
                ),
            )
        return _external_access(access)


def _permissions(listing: KnowledgeFSPermissionListResponse) -> tuple[Permission, ...]:
    return tuple(
        Permission(account_id=item.account_id, role=item.role, status=item.status, revision=item.revision)
        for item in listing.data
    )


def _external_access(access: KnowledgeFSExternalAccessResponse) -> ExternalAccess:
    return ExternalAccess(
        service_api_enabled=access.service_api_enabled,
        agent_enabled=access.agent_enabled,
        workflow_enabled=access.workflow_enabled,
        mcp_enabled=access.mcp_enabled,
        personal_agent_enabled=access.personal_agent_enabled,
        revision=access.revision,
    )


@contextmanager
def _member_errors() -> Generator[None]:
    """Translate what the control-plane records refuse with, as the console did for these routes."""
    try:
        yield
    except KnowledgeFSProductNotFoundError as error:
        raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
    except PermissionError as error:
        raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
    except (KnowledgeFSControlPlaneInvariantError, ValidationError) as error:
        raise SpaceMembersRequestInvalidError(str(error)) from error
