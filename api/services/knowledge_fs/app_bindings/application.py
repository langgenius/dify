from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType
from machinery.context import RequestContext
from services.knowledge_fs.app_bindings.contracts import AppBinding, AppBindingRecords


class AppBindingsService:
    def __init__(self, *, records: AppBindingRecords) -> None:
        self._records = records

    def list_bindings(self, *, context: RequestContext, control_space_id: str) -> tuple[AppBinding, ...]:
        return self._records.list_bindings(
            workspace_id=context.active_workspace_id, account_id=context.account_id, control_space_id=control_space_id
        )

    def enable(
        self, *, context: RequestContext, control_space_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
    ) -> AppBinding:
        return self._records.enable(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            app_id=app_id,
            caller_kind=caller_kind,
        )

    def revoke(
        self, *, context: RequestContext, control_space_id: str, app_id: str, caller_kind: KnowledgeFSAppSpaceJoinType
    ) -> None:
        self._records.revoke(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            app_id=app_id,
            caller_kind=caller_kind,
        )
