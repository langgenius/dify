"""Which apps read an Agent Knowledge Base, kept in Dify's control-plane records."""

from dataclasses import dataclass
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinStatus, KnowledgeFSAppSpaceJoinType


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
