"""Exact native-node reads keep unknown separate from false and scope subscriptions."""

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import NotFound

from controllers.inner_api.app.trigger_native import DeploymentSubscriptions, NativeTriggerStates
from core.plugin.entities.plugin_daemon import CredentialType
from extensions.application_services.app import AppServices
from models.account import Account, Tenant, TenantAccountJoin
from models.credential_permission import CredentialPermission
from models.credential_permission import CredentialType as PermissionType
from models.enums import AppTriggerStatus, AppTriggerType, PermissionEnum
from models.model import App, AppMode
from models.trigger import AppTrigger, TriggerSubscription
from repositories.app.enterprise_app_repository import EnterpriseAppRepository
from services.app.trigger_native import NativeTriggerNode, NativeTriggerState


@dataclass(frozen=True, slots=True)
class _EnterpriseApps:
    native_trigger_states: Callable[..., dict[str, NativeTriggerState]]


@dataclass(frozen=True, slots=True)
class _TriggerApplicationApps:
    enterprise: _EnterpriseApps


@dataclass(frozen=True, slots=True)
class _TriggerApplicationServices:
    apps: AppServices | _TriggerApplicationApps


def test_deployment_subscription_choices(
    app: Flask, app_services: AppServices, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An admitted normal member sees only current visible labels, never secrets or another tenant's choices."""
    tenant, other = Tenant(name="workspace"), Tenant(name="other")
    actor = Account(name="member", email="member@example.com")
    member = TenantAccountJoin(tenant_id=tenant.id, account_id=actor.id)
    workflow = App(tenant_id=tenant.id, name="app", mode=AppMode.WORKFLOW, enable_site=False, enable_api=False)
    foreign = App(tenant_id=other.id, name="other", mode=AppMode.WORKFLOW, enable_site=False, enable_api=False)
    sqlite_session.add_all([tenant, other, actor, member, workflow, foreign])

    def subscription(name: str, visibility: PermissionEnum) -> TriggerSubscription:
        """Stage one provider subscription with private material for the response allowlist check."""
        row = TriggerSubscription(
            name=name,
            tenant_id=tenant.id,
            user_id=str(uuid4()),
            provider_id="provider",
            endpoint_id=str(uuid4()),
            parameters={"key": "private"},
            properties={},
            credentials={"token": "private"},
            credential_type=CredentialType.API_KEY,
            visibility=visibility,
        )
        sqlite_session.add(row)
        return row

    own = subscription("mine", PermissionEnum.ONLY_ME)
    own.user_id = actor.id
    subscription("private", PermissionEnum.ONLY_ME)
    team = subscription("team", PermissionEnum.ALL_TEAM)
    subscription("foreign", PermissionEnum.ALL_TEAM).tenant_id = other.id
    subscription("unrequested", PermissionEnum.ALL_TEAM).provider_id = "unrequested"
    shared = subscription("shared", PermissionEnum.PARTIAL_TEAM)
    shared.provider_id = "second"
    grant = CredentialPermission(
        tenant_id=tenant.id,
        account_id=actor.id,
        credential_id=shared.id,
        credential_type=PermissionType.TRIGGER_SUBSCRIPTION,
    )
    sqlite_session.add(grant)
    sqlite_session.commit()
    monkeypatch.setattr(
        "controllers.inner_api.app.trigger_native.application_services",
        lambda: _TriggerApplicationServices(apps=app_services),
    )
    payload = {"tenant_id": tenant.id, "account_id": actor.id, "provider_ids": ["provider", "second", "provider"]}
    post = inspect.unwrap(DeploymentSubscriptions.post)
    with app.test_request_context(json=payload):
        assert post(DeploymentSubscriptions(), UUID(workflow.id)) == {
            "data": [
                {"provider_id": "provider", "subscription_id": own.id, "display_name": "mine"},
                {"provider_id": "provider", "subscription_id": team.id, "display_name": "team"},
                {"provider_id": "second", "subscription_id": shared.id, "display_name": "shared"},
            ]
        }
        assert post(DeploymentSubscriptions(), UUID(foreign.id)) == {"data": []}
        grant.has_permission = False
        sqlite_session.commit()
        assert [row["subscription_id"] for row in post(DeploymentSubscriptions(), UUID(workflow.id))["data"]] == [
            own.id,
            team.id,
        ]
        sqlite_session.delete(member)
        sqlite_session.commit()
        assert post(DeploymentSubscriptions(), UUID(workflow.id)) == {"data": []}


def test_native_endpoint_preserves_null_and_passes_exact_nodes(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Validated ownership and node references reach the use case; null remains null on the wire."""
    tenant_id, app_id = uuid4(), uuid4()

    def states(tenant: str, app: str, nodes: list[NativeTriggerNode]) -> dict[str, NativeTriggerState]:
        assert tenant == str(tenant_id)
        assert app == str(app_id)
        assert nodes == [NativeTriggerNode("plugin", "trigger-plugin", "subscription", "provider")]
        return {"plugin": NativeTriggerState(enabled=None, authorized=False)}

    monkeypatch.setattr(
        "controllers.inner_api.app.trigger_native.application_services",
        lambda: _TriggerApplicationServices(
            apps=_TriggerApplicationApps(enterprise=_EnterpriseApps(native_trigger_states=states))
        ),
    )
    with app.test_request_context(
        json={
            "tenant_id": str(tenant_id),
            "nodes": [
                {
                    "node_id": "plugin",
                    "trigger_type": "trigger-plugin",
                    "subscription_id": "subscription",
                    "provider_id": "provider",
                }
            ],
        }
    ):
        result = inspect.unwrap(NativeTriggerStates.post)(NativeTriggerStates(), UUID(str(app_id)))
    assert result == {"data": {"plugin": {"enabled": None, "authorized": False}}}


def test_native_state_and_subscription_deletion(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """A successful read preserves unknown nodes; deleting a subscription changes only authorization."""
    tenant_id = str(uuid4())
    app = App(tenant_id=tenant_id, name="native", mode=AppMode.WORKFLOW, enable_site=False, enable_api=False)
    sqlite_session.add(app)
    sqlite_session.flush()
    subscription = TriggerSubscription(
        name="native",
        tenant_id=tenant_id,
        user_id=str(uuid4()),
        provider_id="provider",
        endpoint_id=str(uuid4()),
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.API_KEY,
    )
    sqlite_session.add(subscription)
    sqlite_session.add_all(
        [
            AppTrigger(
                tenant_id=tenant_id,
                app_id=app.id,
                node_id="enabled",
                title="enabled",
                trigger_type=AppTriggerType.TRIGGER_WEBHOOK,
                status=AppTriggerStatus.ENABLED,
            ),
            AppTrigger(
                tenant_id=tenant_id,
                app_id=app.id,
                node_id="disabled",
                title="disabled",
                trigger_type=AppTriggerType.TRIGGER_SCHEDULE,
                status=AppTriggerStatus.DISABLED,
            ),
        ]
    )
    sqlite_session.commit()
    app_id, subscription_id = app.id, subscription.id
    nodes = [
        NativeTriggerNode("enabled", "trigger-webhook", "", ""),
        NativeTriggerNode("disabled", "trigger-schedule", "", ""),
        NativeTriggerNode("plugin", "trigger-plugin", subscription_id, "provider"),
        NativeTriggerNode("wrong-provider", "trigger-plugin", subscription_id, "other"),
        NativeTriggerNode("malformed-sub", "trigger-plugin", "not-a-uuid", "provider"),
        NativeTriggerNode("unknown", "trigger-webhook", "", ""),
    ]
    repo = EnterpriseAppRepository(session_factory=sqlite_session_factory, app_web_url="", service_api_url="")
    states = repo.native_trigger_states(tenant_id, app_id, nodes)
    assert states["enabled"].enabled is True
    assert states["disabled"].enabled is False
    assert states["unknown"].enabled is None
    assert states["unknown"].authorized is None
    assert states["plugin"].enabled is None
    assert states["plugin"].authorized is True
    assert states["wrong-provider"].authorized is False
    assert states["malformed-sub"].authorized is False
    sqlite_session.delete(subscription)
    sqlite_session.commit()
    assert repo.native_trigger_states(tenant_id, app_id, nodes)["plugin"].authorized is False
    with pytest.raises(LookupError, match="app not found"):
        repo.native_trigger_states(str(uuid4()), app_id, nodes)


def test_native_endpoint_maps_missing_app_to_not_found(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(_tenant: str, _app: str, _nodes: list[NativeTriggerNode]) -> dict[str, NativeTriggerState]:
        raise LookupError("app not found in tenant")

    monkeypatch.setattr(
        "controllers.inner_api.app.trigger_native.application_services",
        lambda: _TriggerApplicationServices(
            apps=_TriggerApplicationApps(enterprise=_EnterpriseApps(native_trigger_states=missing))
        ),
    )
    with app.test_request_context(json={"tenant_id": str(uuid4()), "nodes": []}):
        with pytest.raises(NotFound):
            inspect.unwrap(NativeTriggerStates.post)(NativeTriggerStates(), uuid4())
