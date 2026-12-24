"""Creator resolution keeps tenant/app ownership and native trigger attribution."""

from dataclasses import dataclass
from typing import override
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.plugin.entities.plugin_daemon import CredentialType
from models.account import Account, TenantAccountJoin, TenantAccountRole
from models.enums import CreatorUserRole, EndUserType
from models.model import App, AppMode, EndUser
from models.trigger import TriggerSubscription
from services.account_errors import AccountNotFoundError
from services.app_scoped_end_user_service import AppScopedEndUserService
from services.enterprise.trigger_creator import (
    TriggerCreatorService,
    TriggerCreatorType,
)


class _FakeEndUserService(AppScopedEndUserService[EndUser]):
    def __init__(self) -> None:
        self.calls: list[tuple[EndUserType, str, str, str | None]] = []
        self.error: Exception | None = None

    @override
    def get_or_create_end_user_by_type(
        self,
        type: EndUserType,
        tenant_id: str,
        app_id: str,
        user_id: str | None = None,
    ) -> EndUser:
        self.calls.append((type, tenant_id, app_id, user_id))
        if self.error is not None:
            raise self.error
        return EndUser(id="end-user")


@dataclass(frozen=True, slots=True)
class _AppScopedEndUsers:
    commands: object


@dataclass(frozen=True, slots=True)
class _TriggerApplicationServices:
    app_scoped_end_users: _AppScopedEndUsers


def _seed_app(session: Session, *, tenant_id: str, app_id: str) -> None:
    session.add(
        App(
            id=app_id,
            tenant_id=tenant_id,
            name="Trigger App",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
        )
    )


def _seed_account(session: Session, *, tenant_id: str, account_id: str, role: TenantAccountRole) -> None:
    account = Account(name="Owner", email=f"{account_id}@example.com")
    account.id = account_id
    session.add(account)
    session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=account_id, role=role))


def _seed_subscription(session: Session, *, tenant_id: str, subscription_id: str, user_id: str) -> None:
    subscription = TriggerSubscription(
        name="Sub",
        tenant_id=tenant_id,
        user_id=user_id,
        provider_id="provider",
        endpoint_id="endpoint",
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.API_KEY,
    )
    subscription.id = subscription_id
    session.add(subscription)


def _build_service(sqlite_session_factory: sessionmaker[Session]) -> tuple[TriggerCreatorService, _FakeEndUserService]:
    users = _FakeEndUserService()
    return TriggerCreatorService(sessions=sqlite_session_factory, end_users=users), users


def test_schedule_uses_account_without_provisioning_user(sqlite_session_factory: sessionmaker[Session]) -> None:
    tenant_id, app_id, owner_id = str(uuid4()), str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        _seed_app(session, tenant_id=tenant_id, app_id=app_id)
        _seed_account(session, tenant_id=tenant_id, account_id=owner_id, role=TenantAccountRole.OWNER)
    service, users = _build_service(sqlite_session_factory)
    actor = service.resolve(
        tenant_id=tenant_id, app_id=app_id, trigger_type=TriggerCreatorType.SCHEDULE, subscription_id=""
    )
    assert (actor.id, actor.role) == (owner_id, CreatorUserRole.ACCOUNT)
    assert users.calls == []


def test_schedule_without_account_fails(sqlite_session_factory: sessionmaker[Session]) -> None:
    tenant_id, app_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        _seed_app(session, tenant_id=tenant_id, app_id=app_id)
    service, _ = _build_service(sqlite_session_factory)
    with pytest.raises(AccountNotFoundError):
        service.resolve(
            tenant_id=tenant_id, app_id=app_id, trigger_type=TriggerCreatorType.SCHEDULE, subscription_id=""
        )


def test_trigger_creator_controller_maps_missing_account_to_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    import inspect

    from flask import Flask
    from werkzeug.exceptions import NotFound

    from controllers.inner_api.app.trigger_creator import TriggerCreator

    flask_app = Flask(__name__)
    monkeypatch.setattr(
        "controllers.inner_api.app.trigger_creator.application_services",
        lambda: _TriggerApplicationServices(app_scoped_end_users=_AppScopedEndUsers(commands=object())),
    )

    def raise_missing(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AccountNotFoundError("Account not found")

    monkeypatch.setattr(
        "controllers.inner_api.app.trigger_creator.TriggerCreatorService.resolve",
        raise_missing,
    )
    with flask_app.test_request_context(json={"tenant_id": str(uuid4()), "trigger_type": "trigger-schedule"}):
        with pytest.raises(NotFound):
            inspect.unwrap(TriggerCreator.post)(TriggerCreator(), uuid4())


def test_webhook_uses_app_scoped_trigger_user(sqlite_session_factory: sessionmaker[Session]) -> None:
    tenant_id, app_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        _seed_app(session, tenant_id=tenant_id, app_id=app_id)
    service, users = _build_service(sqlite_session_factory)
    actor = service.resolve(
        tenant_id=tenant_id, app_id=app_id, trigger_type=TriggerCreatorType.WEBHOOK, subscription_id=""
    )
    assert (actor.id, actor.role) == ("end-user", CreatorUserRole.END_USER)
    assert users.calls == [(EndUserType.TRIGGER, tenant_id, app_id, None)]


def test_plugin_falls_back_to_subscription_creator(sqlite_session_factory: sessionmaker[Session]) -> None:
    tenant_id, app_id, sub_id, owner_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        _seed_app(session, tenant_id=tenant_id, app_id=app_id)
        _seed_subscription(session, tenant_id=tenant_id, subscription_id=sub_id, user_id=owner_id)
    service, users = _build_service(sqlite_session_factory)
    users.error = RuntimeError("provisioning failed")
    actor = service.resolve(
        tenant_id=tenant_id, app_id=app_id, trigger_type=TriggerCreatorType.PLUGIN, subscription_id=sub_id
    )
    assert (actor.id, actor.role) == (owner_id, CreatorUserRole.ACCOUNT)


@pytest.mark.parametrize(("seed_app", "kind"), [(False, "trigger-webhook"), (True, "trigger-plugin")])
def test_unknown_owner_reference_never_provisions(
    sqlite_session_factory: sessionmaker[Session], seed_app: bool, kind: str
) -> None:
    tenant_id, app_id, sub_id = str(uuid4()), str(uuid4()), str(uuid4())
    if seed_app:
        with sqlite_session_factory.begin() as session:
            _seed_app(session, tenant_id=tenant_id, app_id=app_id)
    service, users = _build_service(sqlite_session_factory)
    with pytest.raises(LookupError):
        service.resolve(
            tenant_id=tenant_id,
            app_id=app_id,
            trigger_type=TriggerCreatorType(kind),
            subscription_id=sub_id,
        )
    assert users.calls == []
