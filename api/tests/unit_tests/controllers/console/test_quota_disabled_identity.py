"""Verify minimal identity metadata on Console quota-disabled App and Agent direct access."""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import select

from core.rbac import RBACPermission, RBACResourceScope
from enums.account import TenantAccountRole
from libs.datetime_utils import naive_utc_now
from models import Tenant, TenantAccountJoin
from models.account import TenantAccountJoinStatus
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus
from models.model import App, AppMode, IconType
from models.workflow import Workflow, WorkflowType
from services.enterprise.rbac_service import RBACService
from services.rbac import contracts as rbac_contracts
from tests.helpers.unit.config_override import config_overrides_context
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


def _create_disabled_app(
    harness: Harness,
    *,
    tenant_id: str | None = None,
    name: str = "Locked Workflow",
    icon_type: IconType | None = IconType.EMOJI,
    icon: str = "🤖",
    icon_background: str | None = "#FFEAD5",
    maintainer: str | None = None,
    with_workflow: bool = False,
) -> str:
    target_tenant_id = tenant_id or harness.tenant_id
    with harness.sessions.begin() as session:
        app = App(
            tenant_id=target_tenant_id,
            name=name,
            description="Secret app prompt and config description",
            mode=AppMode.WORKFLOW,
            status=AppStatus.DISABLED,
            icon_type=icon_type,
            icon=icon,
            icon_background=icon_background,
            created_by=harness.account_id,
            maintainer=maintainer if maintainer is not None else harness.account_id,
            enable_api=True,
            enable_site=True,
            api_rpm=60,
            api_rph=600,
        )
        session.add(app)
        session.flush()
        if with_workflow:
            workflow = Workflow.new(
                tenant_id=target_tenant_id,
                app_id=app.id,
                type=WorkflowType.WORKFLOW.value,
                version=Workflow.VERSION_DRAFT,
                graph='{"nodes": [], "edges": []}',
                features="{}",
                created_by=harness.account_id,
                environment_variables=[],
                conversation_variables=[],
                rag_pipeline_variables=[],
            )
            session.add(workflow)
        return app.id


def test_disabled_app_direct_access_returns_minimal_identity_for_emoji_and_image(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    emoji_app_id = _create_disabled_app(
        harness,
        name="Locked Emoji App",
        icon_type=IconType.EMOJI,
        icon="🔒",
        icon_background="#E0F2FE",
    )
    image_file_id = str(uuid4())
    image_app_id = _create_disabled_app(
        harness,
        name="Locked Image App",
        icon_type=IconType.IMAGE,
        icon=image_file_id,
        icon_background=None,
    )
    monkeypatch.setattr(
        "controllers.console.build_icon_url",
        lambda kind, icon: f"https://signed.example.test/{icon}" if kind == IconType.IMAGE.value else None,
    )

    emoji_response = harness.client.get(f"/console/api/apps/{emoji_app_id}", headers=harness.headers)
    assert emoji_response.status_code == HTTPStatus.FORBIDDEN
    assert emoji_response.get_json() == {
        "code": "app_disabled",
        "message": "App disabled by quota.",
        "status": HTTPStatus.FORBIDDEN,
        "details": {
            "id": emoji_app_id,
            "name": "Locked Emoji App",
            "icon_type": "emoji",
            "icon": "🔒",
            "icon_background": "#E0F2FE",
            "icon_url": None,
            "can_export": True,
        },
    }

    image_response = harness.client.get(f"/console/api/apps/{image_app_id}", headers=harness.headers)
    assert image_response.status_code == HTTPStatus.FORBIDDEN
    body = image_response.get_json()
    assert body == {
        "code": "app_disabled",
        "message": "App disabled by quota.",
        "status": HTTPStatus.FORBIDDEN,
        "details": {
            "id": image_app_id,
            "name": "Locked Image App",
            "icon_type": "image",
            "icon": image_file_id,
            "icon_background": None,
            "icon_url": f"https://signed.example.test/{image_file_id}",
            "can_export": True,
        },
    }
    assert "Secret app prompt" not in image_response.get_data(as_text=True)


def test_disabled_native_agent_direct_access_returns_minimal_identity(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_id, _ = harness.create_agent(published=True, name="Locked Roster Agent")
    image_file_id = str(uuid4())
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        agent.icon_type = AgentIconType.IMAGE
        agent.icon = image_file_id
        agent.icon_background = "#FEF3C7"
        agent.description = "Private agent instructions"

    monkeypatch.setattr(
        "controllers.console.build_icon_url",
        lambda kind, icon: f"https://signed.example.test/{icon}" if kind == "image" else None,
    )

    response = harness.client.get(f"/console/api/agent/{agent_id}", headers=harness.headers)
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.get_json() == {
        "code": "agent_disabled",
        "message": "Agent disabled by quota.",
        "status": HTTPStatus.FORBIDDEN,
        "details": {
            "id": agent_id,
            "name": "Locked Roster Agent",
            "icon_type": "image",
            "icon": image_file_id,
            "icon_background": "#FEF3C7",
            "icon_url": f"https://signed.example.test/{image_file_id}",
            "can_export": True,
        },
    }
    assert "Private agent instructions" not in response.get_data(as_text=True)


def test_disabled_app_and_agent_do_not_leak_identity_without_authentication_or_active_seat(
    harness: Harness,
) -> None:
    app_id = _create_disabled_app(harness, name="Confidential App", icon="🔐")
    agent_id, _ = harness.create_agent(name="Confidential Agent")
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        agent.icon_type = AgentIconType.EMOJI
        agent.icon = "🕵️"

    # Unauthenticated requests receive 401 with no resource identity.
    for path in (f"/console/api/apps/{app_id}", f"/console/api/agent/{agent_id}"):
        response = harness.client.get(path)
        assert response.status_code == HTTPStatus.UNAUTHORIZED
        raw = response.get_data(as_text=True)
        assert "Confidential App" not in raw
        assert "Confidential Agent" not in raw
        assert "details" not in (response.get_json() or {})

    # Disabled workspace member seats receive 403 workspace_member_disabled with no resource identity.
    with harness.sessions.begin() as session:
        join = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == harness.tenant_id,
                TenantAccountJoin.account_id == harness.account_id,
            )
        )
        assert join is not None
        join.status = TenantAccountJoinStatus.DISABLED

    for path in (f"/console/api/apps/{app_id}", f"/console/api/agent/{agent_id}"):
        response = harness.client.get(path, headers=harness.headers)
        assert response.status_code == HTTPStatus.FORBIDDEN
        body = response.get_json()
        assert body["code"] == "workspace_member_disabled"
        assert "details" not in body
        raw = response.get_data(as_text=True)
        assert "Confidential App" not in raw
        assert "Confidential Agent" not in raw


def test_disabled_app_and_agent_do_not_leak_identity_across_workspaces_or_hidden_states(
    harness: Harness,
) -> None:
    with harness.sessions.begin() as session:
        other_tenant = Tenant(name="Other Workspace")
        session.add(other_tenant)
        session.flush()
        other_tenant_id = other_tenant.id

    foreign_app_id = _create_disabled_app(harness, tenant_id=other_tenant_id, name="Foreign App")
    foreign_agent_id, _ = harness.create_agent(tenant_id=other_tenant_id, name="Foreign Agent")
    with harness.sessions.begin() as session:
        session.get_one(Agent, foreign_agent_id).status = AgentStatus.DISABLED

    archived_agent_id, _ = harness.create_agent(name="Archived Agent")
    with harness.sessions.begin() as session:
        session.get_one(Agent, archived_agent_id).status = AgentStatus.ARCHIVED

    # Workflow-only backing app must remain hidden (404) even if disabled.
    hidden_app_id = _create_disabled_app(harness, name="Hidden Inline Agent App")
    with harness.sessions.begin() as session:
        hidden_app = session.get_one(App, hidden_app_id)
        hidden_app.mode = AppMode.AGENT
        session.add(
            Agent(
                tenant_id=harness.tenant_id,
                name="Inline Agent",
                backing_app_id=hidden_app_id,
                created_by=harness.account_id,
                scope=AgentScope.WORKFLOW_ONLY,
                source=AgentSource.WORKFLOW,
                status=AgentStatus.DISABLED,
            )
        )

    for path, forbidden_name in (
        (f"/console/api/apps/{foreign_app_id}", "Foreign App"),
        (f"/console/api/agent/{foreign_agent_id}", "Foreign Agent"),
        (f"/console/api/agent/{archived_agent_id}", "Archived Agent"),
        (f"/console/api/apps/{hidden_app_id}", "Hidden Inline Agent App"),
    ):
        response = harness.client.get(path, headers=harness.headers)
        assert response.status_code == HTTPStatus.NOT_FOUND
        body = response.get_json() or {}
        assert "details" not in body
        assert forbidden_name not in response.get_data(as_text=True)


def test_disabled_app_and_agent_honor_rbac_before_returning_identity(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_owner_id = str(uuid4())
    app_id = _create_disabled_app(harness, name="Restricted App", maintainer=other_owner_id)
    agent_id, _ = harness.create_agent(name="Restricted Agent")
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        agent.created_by = other_owner_id

    # Deny all RBAC checks and return empty permissions/whitelist for the caller.
    empty_permissions = rbac_contracts.MyPermissionsResponse()
    monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(lambda *_args, **_kwargs: False))
    monkeypatch.setattr(RBACService.MyPermissions, "get", staticmethod(lambda *_args, **_kwargs: empty_permissions))
    monkeypatch.setattr(
        RBACService.AppAccess,
        "whitelist_resources",
        staticmethod(
            lambda *_args, **_kwargs: rbac_contracts.ResourceWhitelistResources(unrestricted=False, resource_ids=[])
        ),
    )

    with config_overrides_context(RBAC_ENABLED=True):
        app_denied = harness.client.get(f"/console/api/apps/{app_id}", headers=harness.headers)
        agent_denied = harness.client.get(f"/console/api/agent/{agent_id}", headers=harness.headers)

        assert app_denied.status_code == HTTPStatus.FORBIDDEN
        assert app_denied.get_json().get("code") != "app_disabled"
        assert "details" not in (app_denied.get_json() or {})
        assert "Restricted App" not in app_denied.get_data(as_text=True)

        assert agent_denied.status_code == HTTPStatus.FORBIDDEN
        assert agent_denied.get_json().get("code") != "agent_disabled"
        assert "details" not in (agent_denied.get_json() or {})
        assert "Restricted Agent" not in agent_denied.get_data(as_text=True)

        # Granting RBAC access reveals minimal identity while still blocking full detail.
        monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(lambda *_args, **_kwargs: True))
        monkeypatch.setattr(
            RBACService.AppAccess,
            "whitelist_resources",
            staticmethod(
                lambda *_args, **_kwargs: rbac_contracts.ResourceWhitelistResources(
                    unrestricted=False, resource_ids=[app_id]
                )
            ),
        )

        app_allowed = harness.client.get(f"/console/api/apps/{app_id}", headers=harness.headers)
        agent_allowed = harness.client.get(f"/console/api/agent/{agent_id}", headers=harness.headers)

        assert app_allowed.status_code == HTTPStatus.FORBIDDEN
        assert app_allowed.get_json()["code"] == "app_disabled"
        assert app_allowed.get_json()["details"]["name"] == "Restricted App"
        assert app_allowed.get_json()["details"]["can_export"] is True

        assert agent_allowed.status_code == HTTPStatus.FORBIDDEN
        assert agent_allowed.get_json()["code"] == "agent_disabled"
        assert agent_allowed.get_json()["details"]["name"] == "Restricted Agent"
        assert agent_allowed.get_json()["details"]["can_export"] is True


@pytest.mark.parametrize(
    ("role", "expected_can_export"),
    [
        (TenantAccountRole.OWNER, True),
        (TenantAccountRole.ADMIN, True),
        (TenantAccountRole.EDITOR, True),
        (TenantAccountRole.NORMAL, False),
        (TenantAccountRole.DATASET_OPERATOR, False),
    ],
)
def test_disabled_app_can_export_matches_export_endpoint_without_rbac(
    harness: Harness,
    role: TenantAccountRole,
    expected_can_export: bool,
) -> None:
    app_id = _create_disabled_app(harness, name="Locked Workflow", with_workflow=True)
    with harness.sessions.begin() as session:
        join = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == harness.tenant_id,
                TenantAccountJoin.account_id == harness.account_id,
            )
        )
        assert join is not None
        join.role = role

    with config_overrides_context(RBAC_ENABLED=False):
        detail = harness.client.get(f"/console/api/apps/{app_id}", headers=harness.headers)
        assert detail.status_code == HTTPStatus.FORBIDDEN
        body = detail.get_json()
        assert body["code"] == "app_disabled"
        assert body["details"]["can_export"] is expected_can_export

        export = harness.client.get(f"/console/api/apps/{app_id}/export?include_secret=false", headers=harness.headers)
        if expected_can_export:
            assert export.status_code == HTTPStatus.OK
            with ZipFile(BytesIO(export.data)) as archive:
                assert "manifest.yaml" in archive.namelist()
        else:
            assert export.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize(
    ("is_maintainer", "rbac_allows_export", "expected_can_export"),
    [
        (False, False, False),
        (False, True, True),
        (True, False, True),
    ],
)
def test_disabled_plain_app_can_export_matches_export_endpoint_with_rbac(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    is_maintainer: bool,
    rbac_allows_export: bool,
    expected_can_export: bool,
) -> None:
    maintainer = harness.account_id if is_maintainer else str(uuid4())
    app_id = _create_disabled_app(harness, name="RBAC Workflow", maintainer=maintainer, with_workflow=True)

    monkeypatch.setattr(
        RBACService.MyPermissions,
        "get",
        staticmethod(lambda *_args, **_kwargs: rbac_contracts.MyPermissionsResponse()),
    )
    monkeypatch.setattr(
        RBACService.AppAccess,
        "whitelist_resources",
        staticmethod(
            lambda *_args, **_kwargs: rbac_contracts.ResourceWhitelistResources(
                unrestricted=False, resource_ids=[app_id]
            )
        ),
    )

    def check_access(
        _tenant_id: str,
        _account_id: str,
        *,
        scene: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
    ) -> bool:
        if scene == RBACPermission.APP_IMPORT_EXPORT_DSL:
            assert (resource_type, resource_id) == (RBACResourceScope.APP, app_id)
            return rbac_allows_export
        return False

    monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(check_access))

    with config_overrides_context(RBAC_ENABLED=True):
        detail = harness.client.get(f"/console/api/apps/{app_id}", headers=harness.headers)
        assert detail.status_code == HTTPStatus.FORBIDDEN
        body = detail.get_json()
        assert body["code"] == "app_disabled"
        assert body["details"]["can_export"] is expected_can_export

        export = harness.client.get(f"/console/api/apps/{app_id}/export?include_secret=false", headers=harness.headers)
        assert export.status_code == (HTTPStatus.OK if expected_can_export else HTTPStatus.FORBIDDEN)


@pytest.mark.parametrize("rbac_allows_export", [False, True])
def test_disabled_agent_backed_app_can_export_checks_agent_export_permission_with_rbac(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    rbac_allows_export: bool,
) -> None:
    other_creator = str(uuid4())
    agent_id, app_id = harness.create_agent(name="Locked Bound Agent")
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        agent.created_by = other_creator
        app = session.get_one(App, app_id)
        app.maintainer = other_creator

    def check_access(
        _tenant_id: str,
        _account_id: str,
        *,
        scene: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
    ) -> bool:
        assert (resource_type, resource_id) == (RBACResourceScope.AGENT, agent_id)
        if scene == RBACPermission.AGENT_PREVIEW:
            return True
        if scene == RBACPermission.AGENT_IMPORT_EXPORT_DSL:
            return rbac_allows_export
        return False

    monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(check_access))

    with config_overrides_context(RBAC_ENABLED=True):
        detail = harness.client.get(f"/console/api/apps/{app_id}", headers=harness.headers)
        assert detail.status_code == HTTPStatus.FORBIDDEN
        body = detail.get_json()
        assert body["code"] == "app_disabled"
        assert body["details"]["can_export"] is rbac_allows_export


@pytest.mark.parametrize(
    ("role", "expected_can_export"),
    [
        (TenantAccountRole.OWNER, True),
        (TenantAccountRole.ADMIN, True),
        (TenantAccountRole.EDITOR, True),
        (TenantAccountRole.NORMAL, False),
        (TenantAccountRole.DATASET_OPERATOR, False),
    ],
)
def test_disabled_agent_can_export_matches_export_endpoint_without_rbac(
    harness: Harness,
    role: TenantAccountRole,
    expected_can_export: bool,
) -> None:
    agent_id, app_id = harness.create_agent(published=True, name="Locked Roster Agent")
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        assert agent.active_config_snapshot_id is not None
        session.add(
            AgentConfigSnapshot(
                id=agent.active_config_snapshot_id,
                tenant_id=harness.tenant_id,
                agent_id=agent.id,
                version=1,
                config_snapshot=AgentSoulConfig(),
            )
        )
        join = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == harness.tenant_id,
                TenantAccountJoin.account_id == harness.account_id,
            )
        )
        assert join is not None
        join.role = role

    with config_overrides_context(RBAC_ENABLED=False):
        detail = harness.client.get(f"/console/api/agent/{agent_id}", headers=harness.headers)
        assert detail.status_code == HTTPStatus.FORBIDDEN
        body = detail.get_json()
        assert body["code"] == "agent_disabled"
        assert body["details"]["can_export"] is expected_can_export

        export = harness.client.get(f"/console/api/apps/{app_id}/export?include_secret=false", headers=harness.headers)
        if expected_can_export:
            assert export.status_code == HTTPStatus.OK
            with ZipFile(BytesIO(export.data)) as archive:
                assert "manifest.yaml" in archive.namelist()
        else:
            assert export.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("rbac_allows_export", [False, True])
def test_disabled_agent_detail_can_export_checks_agent_export_permission_with_rbac(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    rbac_allows_export: bool,
) -> None:
    other_creator = str(uuid4())
    agent_id, app_id = harness.create_agent(published=True, name="RBAC Locked Agent")
    with harness.sessions.begin() as session:
        agent = session.get_one(Agent, agent_id)
        agent.status = AgentStatus.DISABLED
        agent.created_by = other_creator
        assert agent.active_config_snapshot_id is not None
        session.add(
            AgentConfigSnapshot(
                id=agent.active_config_snapshot_id,
                tenant_id=harness.tenant_id,
                agent_id=agent.id,
                version=1,
                config_snapshot=AgentSoulConfig(),
            )
        )
        app = session.get_one(App, app_id)
        app.maintainer = other_creator

    def check_access(
        _tenant_id: str,
        _account_id: str,
        *,
        scene: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
    ) -> bool:
        assert (resource_type, resource_id) == (RBACResourceScope.AGENT, agent_id)
        if scene == RBACPermission.AGENT_PREVIEW:
            return True
        if scene == RBACPermission.AGENT_IMPORT_EXPORT_DSL:
            return rbac_allows_export
        return False

    monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(check_access))

    with config_overrides_context(RBAC_ENABLED=True):
        detail = harness.client.get(f"/console/api/agent/{agent_id}", headers=harness.headers)
        assert detail.status_code == HTTPStatus.FORBIDDEN
        body = detail.get_json()
        assert body["code"] == "agent_disabled"
        assert body["details"]["can_export"] is rbac_allows_export

        export = harness.client.get(f"/console/api/apps/{app_id}/export?include_secret=false", headers=harness.headers)
        assert export.status_code == (HTTPStatus.OK if rbac_allows_export else HTTPStatus.FORBIDDEN)


def test_disabled_agent_non_detail_endpoint_omits_can_export(harness: Harness) -> None:
    agent_id, _ = harness.create_agent(published=True, name="Locked Non-Detail Agent")
    with harness.sessions.begin() as session:
        session.get_one(Agent, agent_id).status = AgentStatus.DISABLED

    response = harness.client.get(f"/console/api/agent/{agent_id}/api-access", headers=harness.headers)
    assert response.status_code == HTTPStatus.FORBIDDEN
    body = response.get_json()
    assert body["code"] == "agent_disabled"
    assert body["details"]["id"] == agent_id
    assert "can_export" not in body["details"]


def test_console_agent_list_orders_disabled_agents_last_without_creating_debug_conversations(
    harness: Harness,
) -> None:
    base = naive_utc_now() - timedelta(days=5)
    older_active_id, older_active_app_id = harness.create_agent(published=True, name="Older Active Agent")
    newer_active_id, newer_active_app_id = harness.create_agent(published=True, name="Newer Active Agent")
    disabled_id, disabled_app_id = harness.create_agent(published=True, name="Newest Disabled Agent")

    with harness.sessions.begin() as session:
        session.get_one(App, older_active_app_id).created_at = base + timedelta(hours=1)
        session.get_one(App, older_active_app_id).updated_at = base + timedelta(hours=1)
        session.get_one(App, newer_active_app_id).created_at = base + timedelta(hours=2)
        session.get_one(App, newer_active_app_id).updated_at = base + timedelta(hours=2)
        # Disabled Roster Agent keeps App.status == NORMAL and has the newest timestamps.
        disabled_app = session.get_one(App, disabled_app_id)
        disabled_app.status = AppStatus.NORMAL
        disabled_app.created_at = base + timedelta(hours=3)
        disabled_app.updated_at = base + timedelta(hours=3)
        session.get_one(Agent, disabled_id).status = AgentStatus.DISABLED
        # Clear any existing debug conversations before testing list_apps read behavior.
        for row in session.scalars(select(AgentDebugConversation)).all():
            session.delete(row)

    response = harness.client.get("/console/api/agent?sort_by=last_modified", headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    items = response.get_json()["data"]
    assert [item["id"] for item in items] == [newer_active_id, older_active_id, disabled_id]
    assert [item["status"] for item in items] == [AgentStatus.ACTIVE, AgentStatus.ACTIVE, AgentStatus.DISABLED]
    assert items[0]["debug_conversation_id"] is not None
    assert items[1]["debug_conversation_id"] is not None
    assert items[2]["debug_conversation_id"] is None

    earliest = harness.client.get("/console/api/agent?sort_by=earliest_created", headers=harness.headers)
    assert earliest.status_code == HTTPStatus.OK
    assert [item["id"] for item in earliest.get_json()["data"]] == [older_active_id, newer_active_id, disabled_id]

    with harness.sessions() as session:
        disabled_conversations = session.scalars(
            select(AgentDebugConversation).where(AgentDebugConversation.agent_id == disabled_id)
        ).all()
        assert disabled_conversations == []
