"""Which apps read an Agent Knowledge Base, kept in Dify's control-plane records."""

from dataclasses import dataclass
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinStatus, KnowledgeFSAppSpaceJoinType
from services.knowledge_fs.errors import KnowledgeFSAppBindingManagementError


@dataclass(frozen=True, slots=True)
class AppBinding:
    id: str
    app_id: str
    caller_kind: KnowledgeFSAppSpaceJoinType
    status: KnowledgeFSAppSpaceJoinStatus
    revision: int


class AppBindingRecords(Protocol):
    """Dify's records of app bindings; each call checks the caller may configure access."""

    def list_bindings(self, *, workspace_id: str, account_id: str, control_space_id: str) -> tuple[AppBinding, ...]: ...

    def enable(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> AppBinding: ...

    def revoke(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None: ...


def normalize_binding_ids(control_space_ids: list[str] | tuple[str, ...]) -> list[str]:
    """Validate the number and shape of distinct requested control spaces."""
    normalized_space_ids = list(dict.fromkeys(space_id.strip() for space_id in control_space_ids))
    if any(not space_id for space_id in normalized_space_ids):
        raise KnowledgeFSAppBindingManagementError("KnowledgeFS control-space ids must be non-empty")
    if len(normalized_space_ids) > 10:
        raise KnowledgeFSAppBindingManagementError("An application can bind at most 10 KnowledgeFS Spaces")
    return normalized_space_ids
