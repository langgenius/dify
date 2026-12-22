from collections.abc import Callable
from functools import wraps

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from configs import dify_config
from core.db.session_factory import session_factory
from libs.login import current_account_with_tenant
from models.account import TenantPluginDebugPermission, TenantPluginInstallPermission, TenantPluginPermission
from services.plugin.plugin_permission_service import may_install_plugins


def plugin_permission_required(
    install_required: bool = False,
    debug_required: bool = False,
    *,
    session_maker: sessionmaker[Session] | None = None,
):
    def interceptor[**P, R](view: Callable[P, R]) -> Callable[P, R]:
        @wraps(view)
        def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
            if dify_config.RBAC_ENABLED:
                return view(*args, **kwargs)

            current_user, current_tenant_id = current_account_with_tenant()
            user = current_user
            tenant_id = current_tenant_id

            maker = session_maker or session_factory.get_session_maker()
            with maker() as session:
                permission = session.scalar(
                    select(TenantPluginPermission)
                    .where(
                        TenantPluginPermission.tenant_id == tenant_id,
                    )
                    .limit(1)
                )

                install_permission = (
                    permission.install_permission if permission else TenantPluginInstallPermission.ADMINS
                )
                debug_permission = permission.debug_permission if permission else TenantPluginDebugPermission.EVERYONE

            if install_required and not may_install_plugins(
                install_permission, is_admin_or_owner=user.is_admin_or_owner
            ):
                raise Forbidden()

            if debug_required:
                match debug_permission:
                    case TenantPluginDebugPermission.NOBODY:
                        raise Forbidden()
                    case TenantPluginDebugPermission.ADMINS:
                        if not user.is_admin_or_owner:
                            raise Forbidden()
                    case TenantPluginDebugPermission.EVERYONE:
                        pass

            return view(*args, **kwargs)

        return decorated

    return interceptor
