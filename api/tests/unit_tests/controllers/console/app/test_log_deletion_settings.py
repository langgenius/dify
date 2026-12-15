"""End-to-end HTTP admission, RBAC, entitlement, and persistence tests for the log-deletion toggle."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from http import HTTPStatus
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.common.errors import register_permission_error_handler
from controllers.console.app.log_deletion_settings import AppApiLogDeletionStatusApi
from controllers.console.wraps import _is_setup_completed
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_database import db
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.ext_redis import RedisClientWrapper
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, Agent, AgentScope, AgentSource, App, AppMode, DifySetup, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole
from services.enterprise.base import EnterpriseRequest
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.rbac_fakes import RBACTransport
from tests.helpers.unit.redis_commands import RedisCommandEmulator


@dataclass(frozen=True)
class _ToggleHarness:
    client: FlaskClient
    sessions: sessionmaker[Session]
    account_id: str
    tenant_id: str
    headers: dict[str, str]
    rbac_transport: RBACTransport

    def create_app(
        self,
        *,
        mode: AppMode = AppMode.WORKFLOW,
        tenant_id: str | None = None,
    ) -> str:
        """Create an app without a temporary grant and return its ID."""
        with self.sessions.begin() as session:
            app = App(
                tenant_id=tenant_id or self.tenant_id,
                name=f"App-{mode.value}",
                mode=mode,
                enable_site=False,
                enable_api=True,
            )
            session.add(app)
            session.flush()
            return app.id

    def create_roster_agent_app(self, *, created_by: str | None = None) -> tuple[str, str]:
        with self.sessions.begin() as session:
            app = App(
                tenant_id=self.tenant_id,
                name="Roster Agent App",
                mode=AppMode.AGENT,
                enable_site=False,
                enable_api=True,
            )
            session.add(app)
            session.flush()
            agent = Agent(
                tenant_id=self.tenant_id,
                app_id=app.id,
                name="Roster Agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                created_by=created_by or self.account_id,
            )
            session.add(agent)
            session.flush()
            return agent.id, app.id

    def set_role(self, role: TenantAccountRole) -> None:
        with self.sessions.begin() as session:
            join = session.scalar(
                select(TenantAccountJoin).where(
                    TenantAccountJoin.tenant_id == self.tenant_id,
                    TenantAccountJoin.account_id == self.account_id,
                )
            )
            assert join is not None
            join.role = role

    def get_toggle(self, app_id: str, *, include_auth: bool = True) -> TestResponse:
        headers = self.headers if include_auth else {}
        return self.client.get(f"/console/api/apps/{app_id}/api-log-deletion-enable", headers=headers)

    def set_toggle(self, app_id: str, body: dict[str, object], *, include_auth: bool = True) -> TestResponse:
        headers = self.headers if include_auth else {}
        return self.client.post(f"/console/api/apps/{app_id}/api-log-deletion-enable", headers=headers, json=body)


@pytest.fixture
def harness(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> Iterator[_ToggleHarness]:
    """Run Console settings requests against isolated SQL and in-memory Redis state."""
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    rbac_transport = RBACTransport(response={"allowed": True})
    monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", rbac_transport.send)
    with config_overrides_context(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        RBAC_ENABLED=False,
        LOGIN_DISABLED=False,
        INIT_PASSWORD="",
        SECRET_KEY="log-deletion-toggle-secret-at-least-32-bytes",
    ):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(app)
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        )
        app.extensions["application_services"] = services
        bind_account_loader(app, services.accounts.identity.load_user)
        manager = DifyLoginManager()
        manager.request_loader(load_user_from_request)
        manager.unauthorized_handler(unauthorized_handler)
        manager.init_app(app)

        blueprint = Blueprint("console", __name__, url_prefix="/console/api")
        api = ExternalApi(blueprint)
        register_permission_error_handler(api)
        api.add_resource(AppApiLogDeletionStatusApi, "/apps/<uuid:app_id>/api-log-deletion-enable")
        app.register_blueprint(blueprint)

        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            account = Account(
                email="toggle-owner@example.com",
                name="Owner",
                status=AccountStatus.ACTIVE,
                initialized_at=now,
            )
            account.last_active_at = now
            tenant = Tenant(name="Workspace")
            session.add_all([account, tenant, DifySetup(version="test")])
            session.flush()
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                    current=True,
                )
            )
            account_id, tenant_id = account.id, tenant.id

        with app.app_context():
            _is_setup_completed.reset_success()
            assert _is_setup_completed()
            db.session.remove()

        client = app.test_client()
        csrf = generate_csrf_token(account_id)
        client.set_cookie(_real_cookie_name("csrf_token"), csrf)
        headers = {
            "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
            HEADER_NAME_CSRF_TOKEN: csrf,
        }
        try:
            yield _ToggleHarness(
                client=client,
                sessions=sqlite_session_factory,
                account_id=account_id,
                tenant_id=tenant_id,
                headers=headers,
                rbac_transport=rbac_transport,
            )
        finally:
            _is_setup_completed.reset_success()
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


def test_http_toggle_grants_one_hour_per_app_and_revokes_immediately(
    harness: _ToggleHarness, redis_transport: tuple[RedisClientWrapper, MagicMock]
) -> None:
    """An Owner can grant one app an expiring key and remove it without affecting other apps."""
    app_id = harness.create_app(mode=AppMode.ADVANCED_CHAT)

    initial = harness.get_toggle(app_id)
    assert initial.status_code == HTTPStatus.OK
    assert initial.get_json() == {"enable_api_log_deletion": False}

    enabled = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
    assert enabled.status_code == HTTPStatus.OK
    assert enabled.get_json() == {"enable_api_log_deletion": True}

    key = f"log_deletion_gray:service_api:{harness.tenant_id}:{app_id}"
    commands = redis_transport[1]
    assert ("SET", key, "1", "EX", 3600) in [call.args for call in commands.call_args_list]
    assert harness.get_toggle(app_id).get_json() == {"enable_api_log_deletion": True}
    assert harness.get_toggle(harness.create_app()).get_json() == {"enable_api_log_deletion": False}

    disabled = harness.set_toggle(app_id, {"enable_api_log_deletion": False})
    assert disabled.status_code == HTTPStatus.OK
    assert disabled.get_json() == {"enable_api_log_deletion": False}
    assert harness.get_toggle(app_id).get_json() == {"enable_api_log_deletion": False}


def test_http_rejects_unauthenticated_and_non_privileged_callers(harness: _ToggleHarness) -> None:
    app_id = harness.create_app(mode=AppMode.CHAT)

    assert harness.get_toggle(app_id, include_auth=False).status_code == HTTPStatus.UNAUTHORIZED
    assert (
        harness.set_toggle(app_id, {"enable_api_log_deletion": True}, include_auth=False).status_code
        == HTTPStatus.UNAUTHORIZED
    )

    harness.set_role(TenantAccountRole.EDITOR)
    get_res = harness.get_toggle(app_id)
    post_res = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
    assert get_res.status_code == HTTPStatus.FORBIDDEN
    assert post_res.status_code == HTTPStatus.FORBIDDEN
    assert post_res.get_json()["code"] == "forbidden"


# spec: app-log-deletion/an-admin-with-log-permissions-cannot-manage-the-setting
@pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.AGENT])
def test_http_workspace_admin_cannot_manage_toggle_even_with_log_permission(
    harness: _ToggleHarness, mode: AppMode
) -> None:
    """An RBAC grant cannot let a workspace admin read or change the owner's setting."""
    app_id = harness.create_roster_agent_app()[1] if mode == AppMode.AGENT else harness.create_app(mode=mode)
    harness.set_role(TenantAccountRole.ADMIN)
    with config_overrides_context(RBAC_ENABLED=True):
        assert harness.get_toggle(app_id).status_code == HTTPStatus.FORBIDDEN
        assert harness.set_toggle(app_id, {"enable_api_log_deletion": True}).status_code == HTTPStatus.FORBIDDEN
        assert harness.set_toggle(app_id, {"enable_api_log_deletion": False}).status_code == HTTPStatus.FORBIDDEN
    harness.set_role(TenantAccountRole.OWNER)
    assert harness.get_toggle(app_id).get_json() == {"enable_api_log_deletion": False}


# spec: app-log-deletion/free-and-downgraded-workspaces-cannot-use-cleanup
def test_http_cloud_paid_plan_gating_downgrade_disable_and_billing_outage(
    harness: _ToggleHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_id = harness.create_app(mode=AppMode.WORKFLOW)

    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        # Sandbox plan cannot enable.
        monkeypatch.setattr(FeatureService, "get_workspace_plan", classmethod(lambda _cls, _t: CloudPlan.SANDBOX))
        sandbox_res = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
        assert sandbox_res.status_code == HTTPStatus.FORBIDDEN
        assert sandbox_res.get_json()["code"] == "paid_plan_required"

        # Paid plan can enable.
        monkeypatch.setattr(FeatureService, "get_workspace_plan", classmethod(lambda _cls, _t: CloudPlan.PROFESSIONAL))
        paid_res = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
        assert paid_res.status_code == HTTPStatus.OK
        assert paid_res.get_json() == {"enable_api_log_deletion": True}

        # Billing outage fails closed when enabling.
        def _billing_outage(_cls: type[FeatureService], _tenant_id: str) -> CloudPlan | None:
            raise BillingError("billing down")

        monkeypatch.setattr(FeatureService, "get_workspace_plan", classmethod(_billing_outage))
        outage_res = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
        assert outage_res.status_code == HTTPStatus.SERVICE_UNAVAILABLE

        # Disabling still succeeds even after plan downgrade or billing outage.
        disable_res = harness.set_toggle(app_id, {"enable_api_log_deletion": False})
        assert disable_res.status_code == HTTPStatus.OK
        assert disable_res.get_json() == {"enable_api_log_deletion": False}


def test_http_rejects_unsupported_mode_missing_app_and_invalid_payload(harness: _ToggleHarness) -> None:
    pipeline_app_id = harness.create_app(mode=AppMode.RAG_PIPELINE)
    pipeline_res = harness.set_toggle(pipeline_app_id, {"enable_api_log_deletion": True})
    assert pipeline_res.status_code == HTTPStatus.BAD_REQUEST
    assert pipeline_res.get_json()["code"] == "log_deletion_unsupported_app_mode"

    missing_res = harness.get_toggle(str(uuid4()))
    assert missing_res.status_code == HTTPStatus.NOT_FOUND
    assert missing_res.get_json()["code"] == "app_not_found"

    valid_app_id = harness.create_app(mode=AppMode.COMPLETION)
    extra_field_res = harness.set_toggle(valid_app_id, {"enable_api_log_deletion": True, "unexpected": 1})
    assert extra_field_res.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    missing_field_res = harness.set_toggle(valid_app_id, {})
    assert missing_field_res.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


# spec: app-log-deletion/ee-application-permissions-restrict-the-setting
def test_http_ee_rbac_uses_app_log_and_annotation_for_plain_app(harness: _ToggleHarness) -> None:
    """An Owner needs the application's log permission to read or update its setting."""
    app_id = harness.create_app(mode=AppMode.WORKFLOW)
    harness.rbac_transport.response = {"allowed": False}

    with config_overrides_context(RBAC_ENABLED=True):
        assert harness.get_toggle(app_id).status_code == HTTPStatus.FORBIDDEN
        harness.rbac_transport.requests.clear()
        denied = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
    assert denied.status_code == HTTPStatus.FORBIDDEN
    check = harness.rbac_transport.only_request
    assert check.json is not None
    assert check.json["scene"] == "app_log_and_annotation"

    harness.rbac_transport.requests.clear()
    harness.rbac_transport.response = {"allowed": True}
    with config_overrides_context(RBAC_ENABLED=True):
        allowed = harness.set_toggle(app_id, {"enable_api_log_deletion": True})
    assert allowed.status_code == HTTPStatus.OK
    assert allowed.get_json() == {"enable_api_log_deletion": True}
    assert harness.rbac_transport.only_request.json is not None
    assert harness.rbac_transport.only_request.json["scene"] == "app_log_and_annotation"


# spec: app-log-deletion/ee-application-permissions-restrict-the-setting
def test_http_ee_rbac_uses_agent_log_manage_for_agent_app(harness: _ToggleHarness) -> None:
    """An Owner needs the Agent's log permission to read or update its setting."""
    _, agent_app_id = harness.create_roster_agent_app(created_by=str(uuid4()))
    harness.rbac_transport.response = {"allowed": False}

    with config_overrides_context(RBAC_ENABLED=True):
        assert harness.get_toggle(agent_app_id).status_code == HTTPStatus.FORBIDDEN
        harness.rbac_transport.requests.clear()
        denied = harness.set_toggle(agent_app_id, {"enable_api_log_deletion": True})
    assert denied.status_code == HTTPStatus.FORBIDDEN
    check = harness.rbac_transport.only_request
    assert check.json is not None
    assert check.json["scene"] == "agent_log_manage"

    harness.rbac_transport.requests.clear()
    harness.rbac_transport.response = {"allowed": True}
    with config_overrides_context(RBAC_ENABLED=True):
        allowed = harness.set_toggle(agent_app_id, {"enable_api_log_deletion": True})
    assert allowed.status_code == HTTPStatus.OK
    assert allowed.get_json() == {"enable_api_log_deletion": True}
    assert harness.rbac_transport.only_request.json is not None
    assert harness.rbac_transport.only_request.json["scene"] == "agent_log_manage"
