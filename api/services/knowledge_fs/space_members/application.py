from machinery.context import RequestContext
from services.knowledge_fs.space_members.contracts import (
    ExternalAccess,
    ExternalAccessChange,
    MemberGrant,
    Permission,
    SpaceMemberRecords,
)


class SpaceMembersService:
    def __init__(self, *, records: SpaceMemberRecords) -> None:
        self._records = records

    def list_permissions(self, *, context: RequestContext, control_space_id: str) -> tuple[Permission, ...]:
        return self._records.list_permissions(
            workspace_id=context.active_workspace_id, account_id=context.account_id, control_space_id=control_space_id
        )

    def replace_members(
        self, *, context: RequestContext, control_space_id: str, members: tuple[MemberGrant, ...]
    ) -> tuple[Permission, ...]:
        return self._records.replace_members(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            members=members,
        )

    def get_external_access(self, *, context: RequestContext, control_space_id: str) -> ExternalAccess:
        return self._records.get_external_access(
            workspace_id=context.active_workspace_id, account_id=context.account_id, control_space_id=control_space_id
        )

    def update_external_access(
        self, *, context: RequestContext, control_space_id: str, change: ExternalAccessChange
    ) -> ExternalAccess:
        return self._records.update_external_access(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            change=change,
        )
