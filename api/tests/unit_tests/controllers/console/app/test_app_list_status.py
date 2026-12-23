"""HTTP contracts for App status in Studio list, Recents, and Published Apps."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from uuid import uuid4

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.console.app.app import AppApi, AppListApi, RecentAppListApi
from controllers.console.datasets.datasets import DatasetRelatedAppListApi
from controllers.console.explore.installed_app import InstalledAppsListApi
from controllers.console.workspace.tool_providers import (
    ToolProviderListApi,
    ToolWorkflowListApi,
    ToolWorkflowProviderGetApi,
)
from controllers.console.wraps import _is_setup_completed
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_database import db
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.ext_redis import redis_client
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, DifySetup, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole, TenantStatus
from models.dataset import AppDatasetJoin, Dataset
from models.enums import AppStatus
from models.model import App, AppMode, AppModelConfig, IconType, InstalledApp
from models.tools import WorkflowToolProvider
from services.app import console_gateway as console_gateway_module
from services.enterprise import rbac_service as enterprise_rbac_service
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_workflow

_BASE_TIME = datetime(2026, 11, 1, 12, 0, 0)


@dataclass(frozen=True)
class _AppListHarness:
    client: FlaskClient
    sessions: sessionmaker[Session]
    engine: Engine
    account_id: str
    tenant_id: str
    headers: dict[str, str]

    def persist_app(
        self,
        *,
        name: str,
        status: AppStatus = AppStatus.NORMAL,
        mode: AppMode = AppMode.CHAT,
        tenant_id: str | None = None,
        maintainer: str | None = None,
        created_by: str | None = None,
        created_at: datetime = _BASE_TIME,
        updated_at: datetime = _BASE_TIME,
        last_run_at: datetime | None = None,
        published: bool = True,
        is_pinned: bool = False,
        last_used_at: datetime | None = None,
    ) -> tuple[str, str]:
        owner_tenant_id = tenant_id or self.tenant_id
        with self.sessions.begin() as session:
            app = App(
                id=str(uuid4()),
                tenant_id=owner_tenant_id,
                name=name,
                description=f"{name} description",
                mode=mode,
                status=status,
                icon_type=IconType.EMOJI,
                icon="🤖",
                icon_background="#FFFFFF",
                enable_site=True,
                enable_api=True,
                created_by=created_by,
                maintainer=maintainer,
                updated_by=created_by,
                use_icon_as_answer_icon=False,
            )
            session.add(app)
            session.flush()
            if published:
                config = AppModelConfig(app_id=app.id)
                session.add(config)
                session.flush()
                app.app_model_config_id = config.id
                session.flush()
            app.created_at = created_at
            app.updated_at = updated_at
            app.last_run_at = last_run_at
            installed = InstalledApp(
                tenant_id=owner_tenant_id,
                app_id=app.id,
                app_owner_tenant_id=owner_tenant_id,
                is_pinned=is_pinned,
                last_used_at=last_used_at,
            )
            session.add(installed)
            session.flush()
            return app.id, installed.id


def _authenticate(client: FlaskClient, account_id: str) -> dict[str, str]:
    csrf = generate_csrf_token(account_id)
    client.set_cookie(_real_cookie_name("csrf_token"), csrf)
    return {
        "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
        HEADER_NAME_CSRF_TOKEN: csrf,
    }


@pytest.fixture
def harness(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_AppListHarness]:
    monkeypatch.setattr(console_gateway_module, "notify_app_deleted", lambda *_args, **_kwargs: None)
    with config_overrides_context(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        RBAC_ENABLED=False,
        LOGIN_DISABLED=False,
        INIT_PASSWORD="",
        SECRET_KEY="app-list-status-test-secret-at-least-32-bytes",
        CONSOLE_API_URL="https://console.example.test",
        CONSOLE_WEB_URL="",
        SERVICE_API_URL="https://api.example.test/v1",
    ):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(app)
        services = build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.CLOUD,
            initialization_password="",
            redis=redis_client,
        )
        app.extensions["application_services"] = services
        bind_account_loader(app, services.accounts.identity.load_user)
        manager = DifyLoginManager()
        manager.request_loader(load_user_from_request)
        manager.unauthorized_handler(unauthorized_handler)
        manager.init_app(app)

        blueprint = Blueprint("console", __name__, url_prefix="/console/api")
        api = ExternalApi(blueprint)
        api.add_resource(AppListApi, "/apps")
        api.add_resource(RecentAppListApi, "/apps/recent")
        api.add_resource(AppApi, "/apps/<uuid:app_id>")
        api.add_resource(InstalledAppsListApi, "/installed-apps")
        api.add_resource(DatasetRelatedAppListApi, "/datasets/<uuid:dataset_id>/related-apps")
        api.add_resource(ToolProviderListApi, "/workspaces/current/tools")
        api.add_resource(ToolWorkflowListApi, "/workspaces/current/tools/workflow")
        api.add_resource(ToolWorkflowProviderGetApi, "/workspaces/current/tool-provider/workflow/get")
        app.register_blueprint(blueprint)

        now = naive_utc_now()
        with sqlite_session_factory.begin() as session:
            account = Account(
                email="owner@example.com",
                name="Workspace Owner",
                status=AccountStatus.ACTIVE,
                initialized_at=now,
            )
            account.last_active_at = now
            tenant = Tenant(name="Primary Workspace", status=TenantStatus.NORMAL)
            session.add_all([account, tenant, DifySetup(version="1.0.0")])
            session.flush()
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                    current=True,
                )
            )
            account_id = account.id
            tenant_id = tenant.id

        with app.app_context():
            _is_setup_completed.reset_success()
            assert _is_setup_completed()
            db.session.remove()
        client = app.test_client()
        headers = _authenticate(client, account_id)
        try:
            yield _AppListHarness(
                client=client,
                sessions=sqlite_session_factory,
                engine=sqlite_engine,
                account_id=account_id,
                tenant_id=tenant_id,
                headers=headers,
            )
        finally:
            _is_setup_completed.reset_success()
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


@pytest.mark.parametrize(
    ("sort_by", "expected_order"),
    [
        (
            "last_modified",
            [
                ("Normal Newer Edit", "normal"),
                ("Normal Older Edit", "normal"),
                ("Disabled Newest Edit", "disabled"),
                ("Disabled Older Edit", "disabled"),
            ],
        ),
        (
            "recently_created",
            [
                ("Normal Older Edit", "normal"),
                ("Normal Newer Edit", "normal"),
                ("Disabled Older Edit", "disabled"),
                ("Disabled Newest Edit", "disabled"),
            ],
        ),
        (
            "earliest_created",
            [
                ("Normal Newer Edit", "normal"),
                ("Normal Older Edit", "normal"),
                ("Disabled Newest Edit", "disabled"),
                ("Disabled Older Edit", "disabled"),
            ],
        ),
    ],
)
def test_studio_list_returns_status_and_orders_normal_before_disabled_across_pages(
    harness: _AppListHarness,
    sort_by: str,
    expected_order: list[tuple[str, str]],
) -> None:
    harness.persist_app(
        name="Normal Newer Edit",
        status=AppStatus.NORMAL,
        created_at=_BASE_TIME + timedelta(days=1),
        updated_at=_BASE_TIME + timedelta(days=2),
    )
    harness.persist_app(
        name="Normal Older Edit",
        status=AppStatus.NORMAL,
        created_at=_BASE_TIME + timedelta(days=2),
        updated_at=_BASE_TIME + timedelta(days=1),
    )
    harness.persist_app(
        name="Disabled Newest Edit",
        status=AppStatus.DISABLED,
        created_at=_BASE_TIME + timedelta(days=10),
        updated_at=_BASE_TIME + timedelta(days=20),
    )
    harness.persist_app(
        name="Disabled Older Edit",
        status=AppStatus.DISABLED,
        created_at=_BASE_TIME + timedelta(days=20),
        updated_at=_BASE_TIME + timedelta(days=10),
    )

    page_one = harness.client.get(
        f"/console/api/apps?page=1&limit=2&sort_by={sort_by}",
        headers=harness.headers,
    )
    page_two = harness.client.get(
        f"/console/api/apps?page=2&limit=2&sort_by={sort_by}",
        headers=harness.headers,
    )

    assert page_one.status_code == HTTPStatus.OK
    assert page_two.status_code == HTTPStatus.OK
    body_one = page_one.get_json()
    body_two = page_two.get_json()
    assert body_one["total"] == 4
    assert body_one["has_more"] is True
    assert body_two["total"] == 4
    assert body_two["has_more"] is False
    combined = [(item["name"], item["status"]) for item in (*body_one["data"], *body_two["data"])]
    assert combined == expected_order


def test_recent_apps_returns_status_preserving_modified_order_limit_and_single_projection(
    harness: _AppListHarness,
) -> None:
    harness.persist_app(
        name="Disabled Most Recent",
        status=AppStatus.DISABLED,
        updated_at=_BASE_TIME + timedelta(days=4),
        created_by=harness.account_id,
    )
    harness.persist_app(
        name="Normal Second",
        status=AppStatus.NORMAL,
        updated_at=_BASE_TIME + timedelta(days=3),
        created_by=harness.account_id,
    )
    harness.persist_app(
        name="Normal Third",
        status=AppStatus.NORMAL,
        updated_at=_BASE_TIME + timedelta(days=2),
        created_by=harness.account_id,
    )

    statements: list[str] = []

    def record_sql(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        statements.append(statement)

    event.listen(harness.engine, "before_cursor_execute", record_sql)
    try:
        response = harness.client.get("/console/api/apps/recent?limit=2", headers=harness.headers)
    finally:
        event.remove(harness.engine, "before_cursor_execute", record_sql)

    assert response.status_code == HTTPStatus.OK
    body = response.get_json()
    assert [(item["name"], item["status"]) for item in body["data"]] == [
        ("Disabled Most Recent", "disabled"),
        ("Normal Second", "normal"),
    ]
    app_queries = [stmt for stmt in statements if "FROM apps" in stmt]
    assert len(app_queries) == 1
    assert "app_model_configs" not in app_queries[0].lower()


def test_status_visibility_preserves_workspace_and_rbac_resource_isolation(
    harness: _AppListHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other_tenant_id = str(uuid4())
    other_maintainer_id = str(uuid4())

    maintained_disabled_id, _ = harness.persist_app(
        name="Maintained Disabled",
        status=AppStatus.DISABLED,
        maintainer=harness.account_id,
        updated_at=_BASE_TIME + timedelta(days=5),
    )
    permitted_normal_id, _ = harness.persist_app(
        name="Permitted Normal",
        status=AppStatus.NORMAL,
        maintainer=other_maintainer_id,
        updated_at=_BASE_TIME + timedelta(days=4),
    )
    permitted_disabled_id, _ = harness.persist_app(
        name="Permitted Disabled",
        status=AppStatus.DISABLED,
        maintainer=other_maintainer_id,
        updated_at=_BASE_TIME + timedelta(days=3),
    )
    harness.persist_app(
        name="Hidden Normal",
        status=AppStatus.NORMAL,
        maintainer=other_maintainer_id,
        updated_at=_BASE_TIME + timedelta(days=6),
    )
    harness.persist_app(
        name="Hidden Disabled",
        status=AppStatus.DISABLED,
        maintainer=other_maintainer_id,
        updated_at=_BASE_TIME + timedelta(days=7),
    )
    harness.persist_app(
        name="Foreign Normal",
        status=AppStatus.NORMAL,
        tenant_id=other_tenant_id,
        maintainer=harness.account_id,
        updated_at=_BASE_TIME + timedelta(days=8),
    )
    harness.persist_app(
        name="Foreign Disabled",
        status=AppStatus.DISABLED,
        tenant_id=other_tenant_id,
        maintainer=harness.account_id,
        updated_at=_BASE_TIME + timedelta(days=9),
    )

    permissions_snapshot = rbac_contracts.MyPermissionsResponse(
        workspace=rbac_contracts.WorkspacePermissionSnapshot(permission_keys=[]),
        app=rbac_contracts.ResourcePermissionSnapshot(
            default_permission_keys=[],
            overrides=[
                rbac_contracts.ResourcePermissionKeys(
                    resource_id=permitted_normal_id,
                    permission_keys=["app.acl.preview"],
                ),
                rbac_contracts.ResourcePermissionKeys(
                    resource_id=permitted_disabled_id,
                    permission_keys=["app.acl.preview"],
                ),
            ],
        ),
    )
    whitelist = rbac_contracts.ResourceWhitelistResources(
        unrestricted=False,
        resource_ids=[permitted_normal_id, permitted_disabled_id],
    )
    monkeypatch.setattr(
        enterprise_rbac_service.RBACService.MyPermissions,
        "get",
        classmethod(lambda _cls, *_args, **_kwargs: permissions_snapshot),
    )
    monkeypatch.setattr(
        enterprise_rbac_service.RBACService.AppAccess,
        "whitelist_resources",
        classmethod(lambda _cls, _tenant_id, _account_id: whitelist),
    )

    with config_overrides_context(RBAC_ENABLED=True):
        studio_resp = harness.client.get("/console/api/apps?limit=20", headers=harness.headers)
        recent_resp = harness.client.get("/console/api/apps/recent?limit=8", headers=harness.headers)

    assert studio_resp.status_code == HTTPStatus.OK
    assert recent_resp.status_code == HTTPStatus.OK

    studio_body = studio_resp.get_json()
    assert studio_body["total"] == 3
    assert [(item["id"], item["status"]) for item in studio_body["data"]] == [
        (permitted_normal_id, "normal"),
        (maintained_disabled_id, "disabled"),
        (permitted_disabled_id, "disabled"),
    ]
    assert [(item["id"], item["status"]) for item in recent_resp.get_json()["data"]] == [
        (maintained_disabled_id, "disabled"),
        (permitted_normal_id, "normal"),
        (permitted_disabled_id, "disabled"),
    ]

    installed_resp = harness.client.get("/console/api/installed-apps?limit=20", headers=harness.headers)
    assert installed_resp.status_code == HTTPStatus.OK
    installed_names = {item["app"]["name"] for item in installed_resp.get_json()["installed_apps"]}
    assert "Foreign Normal" not in installed_names
    assert "Foreign Disabled" not in installed_names


def test_deleting_normal_app_backfills_disabled_app_and_subsequent_lists_reflect_new_status(
    harness: _AppListHarness,
) -> None:
    deleted_app_id, _ = harness.persist_app(
        name="Active App",
        status=AppStatus.NORMAL,
        created_at=_BASE_TIME + timedelta(days=1),
        updated_at=_BASE_TIME + timedelta(days=1),
        last_used_at=_BASE_TIME + timedelta(days=1),
    )
    promoted_app_id, promoted_installed_id = harness.persist_app(
        name="Disabled Higher Ranked",
        status=AppStatus.DISABLED,
        created_at=_BASE_TIME + timedelta(days=2),
        updated_at=_BASE_TIME + timedelta(days=2),
        last_run_at=_BASE_TIME + timedelta(days=10),
        last_used_at=_BASE_TIME + timedelta(days=2),
    )
    still_disabled_app_id, still_disabled_installed_id = harness.persist_app(
        name="Disabled Lower Ranked",
        status=AppStatus.DISABLED,
        created_at=_BASE_TIME + timedelta(days=3),
        updated_at=_BASE_TIME + timedelta(days=3),
        last_run_at=_BASE_TIME + timedelta(days=5),
        is_pinned=True,
        last_used_at=_BASE_TIME + timedelta(days=5),
    )

    before_studio = harness.client.get("/console/api/apps?limit=20", headers=harness.headers)
    before_recent = harness.client.get("/console/api/apps/recent?limit=8", headers=harness.headers)
    before_installed = harness.client.get("/console/api/installed-apps?limit=20", headers=harness.headers)

    assert before_studio.status_code == HTTPStatus.OK
    assert before_recent.status_code == HTTPStatus.OK
    assert before_installed.status_code == HTTPStatus.OK
    assert [(item["id"], item["status"]) for item in before_studio.get_json()["data"]] == [
        (deleted_app_id, "normal"),
        (still_disabled_app_id, "disabled"),
        (promoted_app_id, "disabled"),
    ]
    assert [(item["id"], item["status"]) for item in before_recent.get_json()["data"]] == [
        (still_disabled_app_id, "disabled"),
        (promoted_app_id, "disabled"),
        (deleted_app_id, "normal"),
    ]
    assert [(item["app"]["id"], item["app"]["status"]) for item in before_installed.get_json()["installed_apps"]] == [
        (deleted_app_id, "normal"),
        (still_disabled_app_id, "disabled"),
        (promoted_app_id, "disabled"),
    ]

    delete_resp = harness.client.delete(f"/console/api/apps/{deleted_app_id}", headers=harness.headers)
    assert delete_resp.status_code == HTTPStatus.NO_CONTENT

    after_studio = harness.client.get("/console/api/apps?limit=20", headers=harness.headers)
    after_recent = harness.client.get("/console/api/apps/recent?limit=8", headers=harness.headers)
    after_installed = harness.client.get("/console/api/installed-apps?limit=20", headers=harness.headers)

    assert after_studio.status_code == HTTPStatus.OK
    assert after_recent.status_code == HTTPStatus.OK
    assert after_installed.status_code == HTTPStatus.OK
    assert [(item["id"], item["status"]) for item in after_studio.get_json()["data"]] == [
        (promoted_app_id, "normal"),
        (still_disabled_app_id, "disabled"),
    ]
    assert [(item["id"], item["status"]) for item in after_recent.get_json()["data"]] == [
        (still_disabled_app_id, "disabled"),
        (promoted_app_id, "normal"),
    ]
    assert [
        (item["id"], item["app"]["id"], item["app"]["status"]) for item in after_installed.get_json()["installed_apps"]
    ] == [
        (promoted_installed_id, promoted_app_id, "normal"),
        (still_disabled_installed_id, still_disabled_app_id, "disabled"),
    ]


def test_dataset_related_apps_returns_normal_and_disabled_app_statuses(harness: _AppListHarness) -> None:
    dataset_id = str(uuid4())
    normal_app_id, _ = harness.persist_app(name="Linked Active App", status=AppStatus.NORMAL)
    disabled_app_id, _ = harness.persist_app(name="Linked Disabled App", status=AppStatus.DISABLED)
    with harness.sessions.begin() as session:
        session.add_all(
            [
                Dataset(
                    id=dataset_id,
                    tenant_id=harness.tenant_id,
                    name="Shared Knowledge",
                    data_source_type="upload_file",
                    created_by=harness.account_id,
                ),
                AppDatasetJoin(app_id=normal_app_id, dataset_id=dataset_id),
                AppDatasetJoin(app_id=disabled_app_id, dataset_id=dataset_id),
            ]
        )

    response = harness.client.get(f"/console/api/datasets/{dataset_id}/related-apps", headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    body = response.get_json()
    assert body["total"] == 2
    assert {item["id"]: item["status"] for item in body["data"]} == {
        normal_app_id: "normal",
        disabled_app_id: "disabled",
    }


def test_workflow_tool_lists_and_detail_return_workflow_app_status(harness: _AppListHarness) -> None:
    normal_app_id, normal_wf_id, normal_tool_id = str(uuid4()), str(uuid4()), str(uuid4())
    disabled_app_id, disabled_wf_id, disabled_tool_id = str(uuid4()), str(uuid4()), str(uuid4())
    graph = {
        "nodes": [{"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}}],
        "edges": list[object](),
    }
    with harness.sessions.begin() as session:
        normal_app = App(
            id=normal_app_id,
            tenant_id=harness.tenant_id,
            name="Active Workflow App",
            mode=AppMode.WORKFLOW,
            status=AppStatus.NORMAL,
            workflow_id=normal_wf_id,
            enable_site=False,
            enable_api=False,
            created_by=harness.account_id,
            maintainer=harness.account_id,
        )
        disabled_app = App(
            id=disabled_app_id,
            tenant_id=harness.tenant_id,
            name="Disabled Workflow App",
            mode=AppMode.WORKFLOW,
            status=AppStatus.DISABLED,
            workflow_id=disabled_wf_id,
            enable_site=False,
            enable_api=False,
            created_by=harness.account_id,
            maintainer=harness.account_id,
        )
        normal_provider = WorkflowToolProvider(
            tenant_id=harness.tenant_id,
            user_id=harness.account_id,
            app_id=normal_app_id,
            name="active_wf_tool",
            label="Active WF Tool",
            icon='{"content": "🤖", "background": "#FFFFFF"}',
            version="1",
            description="Active workflow tool",
            parameter_configuration="[]",
        )
        normal_provider.id = normal_tool_id
        disabled_provider = WorkflowToolProvider(
            tenant_id=harness.tenant_id,
            user_id=harness.account_id,
            app_id=disabled_app_id,
            name="disabled_wf_tool",
            label="Disabled WF Tool",
            icon='{"content": "🤖", "background": "#FFFFFF"}',
            version="1",
            description="Disabled workflow tool",
            parameter_configuration="[]",
        )
        disabled_provider.id = disabled_tool_id
        session.add_all(
            [
                normal_app,
                disabled_app,
                make_workflow(
                    workflow_id=normal_wf_id,
                    tenant_id=harness.tenant_id,
                    app_id=normal_app_id,
                    version="1",
                    graph=graph,
                    created_by=harness.account_id,
                ),
                make_workflow(
                    workflow_id=disabled_wf_id,
                    tenant_id=harness.tenant_id,
                    app_id=disabled_app_id,
                    version="1",
                    graph=graph,
                    created_by=harness.account_id,
                ),
                normal_provider,
                disabled_provider,
            ]
        )

    workflow_list_resp = harness.client.get("/console/api/workspaces/current/tools/workflow", headers=harness.headers)
    assert workflow_list_resp.status_code == HTTPStatus.OK
    assert {item["workflow_app_id"]: item["workflow_app_status"] for item in workflow_list_resp.get_json()} == {
        normal_app_id: "normal",
        disabled_app_id: "disabled",
    }

    unified_list_resp = harness.client.get(
        "/console/api/workspaces/current/tools?type=workflow", headers=harness.headers
    )
    assert unified_list_resp.status_code == HTTPStatus.OK
    assert {item["workflow_app_id"]: item["workflow_app_status"] for item in unified_list_resp.get_json()} == {
        normal_app_id: "normal",
        disabled_app_id: "disabled",
    }

    detail_by_tool_resp = harness.client.get(
        f"/console/api/workspaces/current/tool-provider/workflow/get?workflow_tool_id={disabled_tool_id}",
        headers=harness.headers,
    )
    assert detail_by_tool_resp.status_code == HTTPStatus.OK
    assert detail_by_tool_resp.get_json()["workflow_app_status"] == "disabled"

    detail_by_app_resp = harness.client.get(
        f"/console/api/workspaces/current/tool-provider/workflow/get?workflow_app_id={normal_app_id}",
        headers=harness.headers,
    )
    assert detail_by_app_resp.status_code == HTTPStatus.OK
    assert detail_by_app_resp.get_json()["workflow_app_status"] == "normal"
