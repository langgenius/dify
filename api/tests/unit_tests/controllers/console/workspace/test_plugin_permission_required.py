"""Unit tests for the console workspace plugin_permission_required decorator."""

from __future__ import annotations

import pytest
from flask import Flask, g
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from controllers.console.workspace import plugin_permission_required
from models.account import (
    Account,
    Tenant,
    TenantAccountRole,
    TenantPluginDebugPermission,
    TenantPluginInstallPermission,
    TenantPluginPermission,
)
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account

_TENANT_ID = "00000000-0000-4000-8000-000000000010"


@pytest.fixture
def app() -> Flask:
    flask_app = Flask(__name__)
    flask_app.config["TESTING"] = True
    return flask_app


def _persist_permission(
    sqlite_session_factory: sessionmaker[Session],
    *,
    tenant_id: str = _TENANT_ID,
    install_permission: TenantPluginInstallPermission = TenantPluginInstallPermission.ADMINS,
    debug_permission: TenantPluginDebugPermission = TenantPluginDebugPermission.EVERYONE,
) -> TenantPluginPermission:
    permission = TenantPluginPermission(
        tenant_id=tenant_id,
        install_permission=install_permission,
        debug_permission=debug_permission,
    )
    with sqlite_session_factory.begin() as session:
        session.add(permission)
    return permission


def _account_with_tenant(*, role: TenantAccountRole, tenant_id: str = _TENANT_ID) -> Account:
    account = make_account(name="Workspace User", email="workspace@example.com", role=role)
    tenant = Tenant(name="Workspace")
    tenant.id = tenant_id
    account._current_tenant = tenant
    return account


def test_rbac_enabled_skips_database_lookup(unbound_session_factory: sessionmaker[Session]) -> None:
    @plugin_permission_required(install_required=True, debug_required=True, session_maker=unbound_session_factory)
    def view() -> str:
        return "allowed"

    with config_overrides_context(RBAC_ENABLED=True):
        assert view() == "allowed"


def test_default_permissions_allow_admin_install_and_forbid_normal_member(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    @plugin_permission_required(install_required=True, session_maker=sqlite_session_factory)
    def install_view() -> str:
        return "installed"

    with app.test_request_context("/"), config_overrides_context(RBAC_ENABLED=False):
        g._login_user = _account_with_tenant(role=TenantAccountRole.ADMIN)
        assert install_view() == "installed"

        g._login_user = _account_with_tenant(role=TenantAccountRole.NORMAL)
        with pytest.raises(Forbidden):
            install_view()


def test_default_debug_permission_allows_normal_member_via_session_factory_fallback(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    del sqlite_session_factory

    @plugin_permission_required(debug_required=True)
    def debug_view() -> str:
        return "debugged"

    with app.test_request_context("/"), config_overrides_context(RBAC_ENABLED=False):
        g._login_user = _account_with_tenant(role=TenantAccountRole.NORMAL)
        assert debug_view() == "debugged"


@pytest.mark.parametrize(
    ("install_permission", "role", "allowed"),
    [
        (TenantPluginInstallPermission.EVERYONE, TenantAccountRole.NORMAL, True),
        (TenantPluginInstallPermission.ADMINS, TenantAccountRole.ADMIN, True),
        (TenantPluginInstallPermission.ADMINS, TenantAccountRole.NORMAL, False),
        (TenantPluginInstallPermission.NOBODY, TenantAccountRole.OWNER, False),
    ],
)
def test_explicit_install_permission_is_enforced(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    install_permission: TenantPluginInstallPermission,
    role: TenantAccountRole,
    allowed: bool,
) -> None:
    _persist_permission(sqlite_session_factory, install_permission=install_permission)

    @plugin_permission_required(install_required=True, session_maker=sqlite_session_factory)
    def install_view() -> str:
        return "ok"

    with app.test_request_context("/"), config_overrides_context(RBAC_ENABLED=False):
        g._login_user = _account_with_tenant(role=role)
        if allowed:
            assert install_view() == "ok"
        else:
            with pytest.raises(Forbidden):
                install_view()


@pytest.mark.parametrize(
    ("debug_permission", "role", "allowed"),
    [
        (TenantPluginDebugPermission.EVERYONE, TenantAccountRole.NORMAL, True),
        (TenantPluginDebugPermission.ADMINS, TenantAccountRole.ADMIN, True),
        (TenantPluginDebugPermission.ADMINS, TenantAccountRole.NORMAL, False),
        (TenantPluginDebugPermission.NOBODY, TenantAccountRole.OWNER, False),
    ],
)
def test_explicit_debug_permission_is_enforced(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    debug_permission: TenantPluginDebugPermission,
    role: TenantAccountRole,
    allowed: bool,
) -> None:
    _persist_permission(sqlite_session_factory, debug_permission=debug_permission)

    @plugin_permission_required(debug_required=True, session_maker=sqlite_session_factory)
    def debug_view() -> str:
        return "ok"

    with app.test_request_context("/"), config_overrides_context(RBAC_ENABLED=False):
        g._login_user = _account_with_tenant(role=role)
        if allowed:
            assert debug_view() == "ok"
        else:
            with pytest.raises(Forbidden):
                debug_view()
