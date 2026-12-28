"""Integration coverage for the remaining WebAppAuthService responsibilities."""

import uuid

import pytest
from faker import Faker
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.exceptions import NotFound

from enums import IconType
from models import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.enums import AppStatus, CustomizeTokenStrategy
from models.model import App, AppMode, EndUser, Site
from services.webapp_auth_service import WebAppAuthService


def _create_account_and_tenant(session: Session) -> tuple[Account, Tenant]:
    fake = Faker()
    account = Account(
        email=f"test_{uuid.uuid4().hex[:8]}@example.com",
        name=fake.name(),
        interface_language="en-US",
        status=AccountStatus.ACTIVE,
    )
    tenant = Tenant(name=fake.company(), status=TenantStatus.NORMAL)
    session.add_all([account, tenant])
    session.flush()
    session.add(
        TenantAccountJoin(
            tenant_id=tenant.id,
            account_id=account.id,
            role=TenantAccountRole.OWNER,
            current=True,
        )
    )
    session.commit()
    return account, tenant


def _create_app_and_site(session: Session, tenant: Tenant) -> tuple[App, Site]:
    """Persist a chat app with a site that can be looked up by code."""
    fake = Faker()
    app = App(
        tenant_id=tenant.id,
        name=fake.company(),
        description=fake.text(max_nb_chars=100),
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="🤖",
        icon_background="#FF6B6B",
        api_rph=100,
        api_rpm=10,
        enable_site=True,
        enable_api=True,
    )
    session.add(app)
    session.flush()
    site = Site(
        app_id=app.id,
        title=fake.company(),
        code=fake.unique.lexify(text="??????"),
        description=fake.text(max_nb_chars=100),
        default_language="en-US",
        status=AppStatus.NORMAL,
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
    )
    session.add(site)
    session.commit()
    return app, site


def test_create_end_user(db_session_with_containers: Session) -> None:
    """A known site creates a non-anonymous browser user in the owning app."""
    _, tenant = _create_account_and_tenant(db_session_with_containers)
    app, site = _create_app_and_site(db_session_with_containers, tenant)

    assert site.code is not None
    result = WebAppAuthService.create_end_user(site.code, "test@example.com", db_session_with_containers)

    assert result.tenant_id == app.tenant_id
    assert result.app_id == app.id
    assert result.type == "browser"
    assert result.session_id == "test@example.com"

    # The public is_anonymous property always returns False, regardless of the stored flag.
    with Session(db_session_with_containers.get_bind()) as reader:
        stored_is_anonymous = reader.scalar(
            select(EndUser._is_anonymous).where(EndUser.tenant_id == tenant.id, EndUser.id == result.id)
        )
    assert result.is_anonymous is stored_is_anonymous
    assert stored_is_anonymous is False


def test_create_end_user_rejects_unknown_site(db_session_with_containers: Session) -> None:
    with pytest.raises(NotFound, match="Site not found"):
        WebAppAuthService.create_end_user("missing", "test@example.com", db_session_with_containers)
