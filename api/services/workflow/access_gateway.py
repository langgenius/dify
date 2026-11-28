"""Workflow collaboration visibility and asset delivery adapters."""

from collections.abc import Sequence

from configs import dify_config
from services.account_avatar_service import AccountAvatarService
from machinery.context import RequestContext
from services.app.access import resolve_app_access_filter
from services.app.console_service import ConsoleAppAccess
from services.rbac.members import MemberService


class WorkflowAccessGateway:
    def __init__(self, *, avatars: AccountAvatarService, apps: ConsoleAppAccess, members: MemberService) -> None:
        self._avatars = avatars
        self._apps = apps
        self._members = members

    def accessible_app_ids(self, context: RequestContext, maintainers: dict[str, str | None]) -> set[str]:
        if not dify_config.RBAC_ENABLED:
            return set(maintainers)
        permissions = self._members.permissions(context.active_workspace_id, context.account_id)
        access = resolve_app_access_filter(
            context.active_workspace_id,
            context.account_id,
            permissions=permissions,
        )
        return {
            app_id
            for app_id, maintainer in maintainers.items()
            if access.is_app_accessible(app_id, maintainer, context.account_id)
        }

    def permission_keys(self, context: RequestContext, app_id: str) -> list[str]:
        return self._apps.created_permissions(context, app_id)

    def avatar_urls(self, account_ids: Sequence[str]) -> dict[str, str]:
        return self._avatars.resolve_current_for_accounts(account_ids=account_ids)
