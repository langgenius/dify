"""Members of an Agent Knowledge Base and the channels outside the console that may read it.

Both live only in Dify's control-plane records; nothing here reaches KnowledgeFS.
"""

from dataclasses import dataclass
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSControlSpacePermissionRole


@dataclass(frozen=True, slots=True)
class Permission:
    account_id: str
    role: KnowledgeFSControlSpacePermissionRole
    status: str
    revision: int


@dataclass(frozen=True, slots=True)
class MemberGrant:
    account_id: str
    role: KnowledgeFSControlSpacePermissionRole


@dataclass(frozen=True, slots=True)
class ExternalAccess:
    service_api_enabled: bool
    agent_enabled: bool
    workflow_enabled: bool
    mcp_enabled: bool
    personal_agent_enabled: bool
    revision: int


@dataclass(frozen=True, slots=True)
class ExternalAccessChange:
    """The channels to allow; ``personal_agent_enabled`` None keeps the stored value."""

    service_api_enabled: bool
    agent_enabled: bool
    workflow_enabled: bool
    mcp_enabled: bool
    personal_agent_enabled: bool | None


class SpaceMemberRecords(Protocol):
    """Dify's records of members and channels; each call checks the caller may configure access."""

    def list_permissions(
        self, *, workspace_id: str, account_id: str, control_space_id: str
    ) -> tuple[Permission, ...]: ...

    def replace_members(
        self, *, workspace_id: str, account_id: str, control_space_id: str, members: tuple[MemberGrant, ...]
    ) -> tuple[Permission, ...]: ...

    def get_external_access(self, *, workspace_id: str, account_id: str, control_space_id: str) -> ExternalAccess: ...

    def update_external_access(
        self, *, workspace_id: str, account_id: str, control_space_id: str, change: ExternalAccessChange
    ) -> ExternalAccess: ...
