"""HTTP controller, RBAC/role admission, and error-mapping tests for Agent difyctl PAT endpoints."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from uuid import uuid4

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.console.agent.difyctl_pat import AgentDifyctlPatApi
from controllers.console.wraps import _is_setup_completed
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_login import DifyLoginManager, load_user_from_request, unauthorized_handler
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, DifySetup, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole
from models.agent import Agent, AgentScope, AgentSource, AgentStatus
from models.engine import db
from models.model import App, AppMode
from models.personal_access_token import PersonalAccessToken
from services.personal_access_token_service import PersonalAccessTokenSigningKeyUnavailableError
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.log_export_fixtures import LogExportRedisIo
from tests.helpers.unit.rbac_fakes import RBACDomain


@dataclass(frozen=True)
class _Harness:
    client: FlaskClient
    sessions: sessionmaker[Session]
    account_id: str
    tenant_id: str
    headers: dict[str, str]
    app: Flask

    def create_agent(
        self,
        *,
        status: AgentStatus = AgentStatus.ACTIVE,
        tenant_id: str | None = None,
        name: str = "Ops Agent",
    ) -> str:
        resolved_tenant_id = tenant_id or self.tenant_id
        with self.sessions.begin() as session:
            app_row = App(
                tenant_id=resolved_tenant_id,
                name="Agent App",
                mode=AppMode.AGENT,
                created_by=self.account_id,
                maintainer=self.account_id,
                enable_api=False,
                enable_site=False,
                api_rpm=60,
                api_rph=600,
            )
            session.add(app_row)
            session.flush()
            agent = Agent(
                tenant_id=resolved_tenant_id,
                name=name,
                app_id=app_row.id,
                created_by=self.account_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                status=status,
            )
            session.add(agent)
            session.flush()
            return agent.id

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

    def get(self, agent_id: str) -> TestResponse:
        return self.client.get(f"/console/api/agent/{agent_id}/difyctl-pat", headers=self.headers)

    def post(self, agent_id: str) -> TestResponse:
        return self.client.post(f"/console/api/agent/{agent_id}/difyctl-pat", headers=self.headers)

    def delete(self, agent_id: str) -> TestResponse:
        return self.client.delete(f"/console/api/agent/{agent_id}/difyctl-pat", headers=self.headers)


def test_issue_does_not_log_caller_trace_header(harness: _Harness, caplog: pytest.LogCaptureFixture) -> None:
    agent_id = harness.create_agent()
    with caplog.at_level(logging.INFO, logger="services.personal_access_token_service"):
        response = harness.client.post(
            f"/console/api/agent/{agent_id}/difyctl-pat",
            headers={**harness.headers, "X-Trace-Id": "untrusted-audit-value"},
        )
    assert response.status_code == HTTPStatus.OK
    audit = next(record.getMessage() for record in caplog.records if record.getMessage().startswith("PAT created"))
    assert audit.endswith("trace_id=None")


@pytest.fixture(scope="module")
def _difyctl_pat_app() -> Flask:
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    manager = DifyLoginManager()
    manager.request_loader(load_user_from_request)
    manager.unauthorized_handler(unauthorized_handler)
    manager.init_app(app)
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    api.add_resource(AgentDifyctlPatApi, "/agent/<uuid:agent_id>/difyctl-pat")
    app.register_blueprint(blueprint)
    return app


@pytest.fixture
def harness(
    _difyctl_pat_app: Flask,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    log_export_redis: LogExportRedisIo,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_Harness]:
    monkeypatch.setattr(
        "extensions.application_services.agent.encrypt_token",
        lambda tenant_id, secret: f"enc:{tenant_id}:{secret}",
    )
    with config_overrides_context(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        RBAC_ENABLED=False,
        LOGIN_DISABLED=False,
        INIT_PASSWORD="",
        SECRET_KEY="difyctl-pat-controller-test-secret-32-bytes",
        CONSOLE_API_URL="https://console.example.test",
        CONSOLE_WEB_URL="",
        SERVICE_API_URL="https://api.example.test/v1",
    ):
        app = _difyctl_pat_app
        monkeypatch.setitem(db._app_engines, app, {None: sqlite_engine})
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=log_export_redis.client,
        )
        monkeypatch.setitem(app.extensions, "application_services", services)
        monkeypatch.setitem(app.extensions, "account_identity_loader", services.accounts.identity.load_user)

        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            account = Account(
                email="pat-owner@example.com",
                name="Alice",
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
            yield _Harness(client, sqlite_session_factory, account_id, tenant_id, headers, app)
        finally:
            _is_setup_completed.reset_success()
            with app.app_context():
                db.session.remove()


def test_get_post_rotate_delete_lifecycle_and_response_serialization(harness: _Harness) -> None:
    agent_id = harness.create_agent(name="Release Helper")

    initial = harness.get(agent_id)
    assert initial.status_code == HTTPStatus.OK
    assert initial.get_json() == {"enabled": False}

    issued = harness.post(agent_id)
    assert issued.status_code == HTTPStatus.OK
    issued_body = issued.get_json()
    assert issued_body["enabled"] is True
    assert issued_body["status"] == "active"
    assert isinstance(issued_body["secret_last_four"], str)
    assert len(issued_body["secret_last_four"]) == 4
    assert issued_body["last_used_at"] is None
    assert issued_body["is_owner"] is True
    assert issued_body["issuer_name"] == "Alice"
    assert "secret" not in issued_body

    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        first_pat_id = agent.difyctl_pat_id
        assert first_pat_id is not None
        first_pat = session.get_one(PersonalAccessToken, first_pat_id)
        first_pat.last_used_at = datetime(2026, 12, 8, 10, 0, 0)

    loaded = harness.get(agent_id)
    assert loaded.status_code == HTTPStatus.OK
    loaded_body = loaded.get_json()
    assert loaded_body["enabled"] is True
    assert loaded_body["status"] == "active"
    assert loaded_body["secret_last_four"] == issued_body["secret_last_four"]
    assert loaded_body["last_used_at"] == "2026-12-08T10:00:00Z"
    assert loaded_body["is_owner"] is True
    assert loaded_body["issuer_name"] == "Alice"

    rotated = harness.post(agent_id)
    assert rotated.status_code == HTTPStatus.OK
    rotated_body = rotated.get_json()
    assert rotated_body["enabled"] is True
    assert rotated_body["status"] == "active"
    with harness.sessions() as session:
        refreshed_agent = session.get_one(Agent, agent_id)
        second_pat_id = refreshed_agent.difyctl_pat_id
        assert second_pat_id is not None
        assert second_pat_id != first_pat_id
        assert session.get_one(PersonalAccessToken, first_pat_id).revoked_at is not None
        assert session.get_one(PersonalAccessToken, second_pat_id).revoked_at is None

    revoked = harness.delete(agent_id)
    assert revoked.status_code == HTTPStatus.OK
    assert revoked.get_json() == {"enabled": False}
    with harness.sessions() as session:
        refreshed_agent = session.get_one(Agent, agent_id)
        assert refreshed_agent.difyctl_pat_id is None
        assert refreshed_agent.difyctl_pat_encrypted is None
        assert session.get_one(PersonalAccessToken, second_pat_id).revoked_at is not None


def test_normal_role_can_read_but_cannot_mutate(harness: _Harness) -> None:
    agent_id = harness.create_agent()
    harness.set_role(TenantAccountRole.NORMAL)

    assert harness.get(agent_id).status_code == HTTPStatus.OK
    assert harness.post(agent_id).status_code == HTTPStatus.FORBIDDEN
    assert harness.delete(agent_id).status_code == HTTPStatus.FORBIDDEN


def test_rbac_denies_get_without_agent_preview_and_mutations_without_agent_edit(
    harness: _Harness,
    rbac_domain: RBACDomain,
) -> None:
    agent_id = harness.create_agent()
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.created_by = str(uuid4())
    rbac_domain.transport.response = {"allowed": False}

    with config_overrides_context(RBAC_ENABLED=True):
        get_res = harness.get(agent_id)
        post_res = harness.post(agent_id)
        delete_res = harness.delete(agent_id)

    assert get_res.status_code == HTTPStatus.FORBIDDEN
    assert post_res.status_code == HTTPStatus.FORBIDDEN
    assert delete_res.status_code == HTTPStatus.FORBIDDEN
    scenes = [req.json["scene"] for req in rbac_domain.transport.requests if req.json is not None]
    assert scenes == ["agent_preview", "agent_edit", "agent_edit"]


def test_post_maps_signing_key_unavailable_to_503(
    harness: _Harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_id = harness.create_agent()
    pat_service = harness.app.extensions["application_services"].personal_access_tokens

    def _fail_create(*_args: object, **_kwargs: object) -> object:
        raise PersonalAccessTokenSigningKeyUnavailableError()

    monkeypatch.setattr(pat_service, "create", _fail_create)

    response = harness.post(agent_id)
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE


def test_not_found_and_archived_error_status_mapping(harness: _Harness) -> None:
    missing_agent_id = str(uuid4())
    assert harness.get(missing_agent_id).status_code == HTTPStatus.NOT_FOUND
    assert harness.post(missing_agent_id).status_code == HTTPStatus.NOT_FOUND
    assert harness.delete(missing_agent_id).status_code == HTTPStatus.NOT_FOUND

    archived_agent_id = harness.create_agent(status=AgentStatus.ARCHIVED)
    assert harness.get(archived_agent_id).status_code == HTTPStatus.NOT_FOUND
    assert harness.post(archived_agent_id).status_code == HTTPStatus.CONFLICT
    assert harness.delete(archived_agent_id).status_code == HTTPStatus.CONFLICT
