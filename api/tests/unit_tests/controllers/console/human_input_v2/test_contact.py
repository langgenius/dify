"""HTTP authorization for Human Input Contact management and editor options."""

from typing import Never

import pytest
from flask import Flask, g
from flask.testing import FlaskClient
from flask_login import LoginManager
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.console import bp as console_bp
from controllers.console import wraps
from controllers.console.human_input_v2 import contact as controller
from enums import DeploymentEdition
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.human_input_v2 import (
    ContactSubjectType,
    HumanInputContactIdentity,
    HumanInputExternalContactProfile,
    HumanInputPlatformContactWorkspaceEntry,
)
from services.rbac import resource_access

_BASE_URL = "/console/api/workspaces/current/human-input/v2"
_CONTACT_ID = "00000000-0000-0000-0000-000000000123"
_MEMBER_CONTACT_COUNT_URL = f"{_BASE_URL}/member-contacts/count"
_MANAGEMENT_REQUESTS = (
    ("GET", "/contacts"),
    ("GET", f"/contacts/{_CONTACT_ID}"),
    ("GET", f"/contacts/batch?contact_ids={_CONTACT_ID}"),
    ("GET", "/organization-candidates"),
    ("POST", "/contacts/platform"),
    ("POST", "/contacts/external"),
    ("PATCH", f"/contacts/external/{_CONTACT_ID}"),
    ("POST", "/contacts/remove"),
    ("POST", "/im-sync-runs"),
    ("GET", "/im-sync-runs/latest"),
    ("GET", "/im-sync-runs/latest/results"),
    ("GET", "/im-identities"),
    ("PUT", f"/contacts/{_CONTACT_ID}/im-override"),
    ("DELETE", f"/contacts/{_CONTACT_ID}/im-override"),
    ("PUT", f"/contacts/{_CONTACT_ID}/im-bindings"),
    ("DELETE", f"/contacts/{_CONTACT_ID}/im-bindings"),
)


@pytest.fixture
def current_account(sqlite_session_factory: sessionmaker[Session]) -> Account:
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Contact authorization test")
        session.add(tenant)

    account = Account(name="Reviewer", email="reviewer@example.com", status=AccountStatus.ACTIVE)
    account.role = TenantAccountRole.OWNER
    account._current_tenant = tenant
    return account


@pytest.fixture(scope="module")
def console_app() -> Flask:
    """One app with the whole console blueprint, which takes a few hundred milliseconds to register.

    Each request logs in the account the running test stored under ``extensions["test_login_user"]``.
    """
    app = Flask(__name__)
    LoginManager().init_app(app)
    app.register_blueprint(console_bp)

    @app.before_request
    def authenticate() -> None:
        g._login_user = app.extensions["test_login_user"]

    return app


@pytest.fixture
def client(console_app: Flask, current_account: Account, monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.CLOUD)
    monkeypatch.setattr(dify_config, "LOGIN_DISABLED", True)
    monkeypatch.setattr(dify_config, "RBAC_ENABLED", False)
    monkeypatch.setitem(console_app.extensions, "test_login_user", current_account)
    return console_app.test_client()


@pytest.mark.parametrize(
    "role", [TenantAccountRole.EDITOR, TenantAccountRole.NORMAL, TenantAccountRole.DATASET_OPERATOR]
)
@pytest.mark.parametrize(("method", "path"), _MANAGEMENT_REQUESTS)
def test_management_rejects_non_administrators_before_business_work(
    client: FlaskClient,
    current_account: Account,
    monkeypatch: pytest.MonkeyPatch,
    role: TenantAccountRole,
    method: str,
    path: str,
) -> None:
    current_account.role = role

    def reject_business_work(*_args: object, **_kwargs: object) -> Never:
        raise AssertionError("Unauthorized requests must not enter Contact management")

    monkeypatch.setattr(controller, "_contact_service", reject_business_work)
    monkeypatch.setattr(controller, "build_enterprise_contact_management_service", reject_business_work)
    monkeypatch.setattr(controller, "build_im_contact_sync_application", reject_business_work)

    response = client.open(f"{_BASE_URL}{path}", method=method, json={})

    assert response.status_code == 403, response.get_json()


@pytest.mark.parametrize("keyword", [None, "", " \t\u3000", "\x1c"])
def test_organization_candidates_return_an_empty_page_without_a_keyword(
    client: FlaskClient, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, keyword: str | None
) -> None:
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    directory_queries: list[str] = []

    def capture_statement(_connection: object, _cursor: object, statement: str, *_args: object) -> None:
        if "human_input_contact_identities" in statement:
            directory_queries.append(statement)

    query = {"page": "2", "limit": "15"}
    if keyword is not None:
        query["keyword"] = keyword

    event.listen(sqlite_engine, "before_cursor_execute", capture_statement)
    try:
        response = client.get(f"{_BASE_URL}/organization-candidates", query_string=query)
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", capture_statement)

    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"data": [], "page": 2, "limit": 15, "total": 0}
    assert directory_queries == []


@pytest.mark.parametrize("role", [TenantAccountRole.OWNER, TenantAccountRole.ADMIN])
def test_administrators_can_read_create_edit_and_remove_contacts(
    client: FlaskClient,
    current_account: Account,
    sqlite_session_factory: sessionmaker[Session],
    role: TenantAccountRole,
) -> None:
    current_account.role = role

    created = client.post(f"{_BASE_URL}/contacts/external", json={"name": "Reviewer", "email": "contact@example.com"})
    assert created.status_code == 200
    contact_id = created.get_json()["contact"]["id"]

    listed = client.get(f"{_BASE_URL}/contacts")
    assert listed.status_code == 200
    assert [contact["id"] for contact in listed.get_json()["data"]] == [contact_id]

    details = client.get(f"{_BASE_URL}/contacts/{contact_id}")
    assert details.status_code == 200
    assert details.get_json()["contact"]["id"] == contact_id

    edited = client.patch(f"{_BASE_URL}/contacts/external/{contact_id}", json={"name": "Updated reviewer"})
    assert edited.status_code == 200
    assert edited.get_json()["contact"]["name"] == "Updated reviewer"
    with sqlite_session_factory() as session:
        stored = session.scalar(
            select(HumanInputExternalContactProfile).where(HumanInputExternalContactProfile.contact_id == contact_id)
        )
        assert stored is not None
        assert stored.name == "Updated reviewer"

    removed = client.post(f"{_BASE_URL}/contacts/remove", json={"contact_ids": [contact_id]})
    assert removed.status_code == 200
    assert removed.get_json()["removed_contact_ids"] == [contact_id]
    with sqlite_session_factory() as session:
        assert session.scalar(select(HumanInputExternalContactProfile)) is None


@pytest.mark.parametrize("role", [TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR])
def test_editing_roles_can_select_contacts(
    client: FlaskClient, current_account: Account, role: TenantAccountRole
) -> None:
    created = client.post(f"{_BASE_URL}/contacts/external", json={"name": "Reviewer", "email": "contact@example.com"})
    assert created.status_code == 200
    contact_id = created.get_json()["contact"]["id"]
    current_account.role = role

    options = client.get(f"{_BASE_URL}/contact-options")
    assert options.status_code == 200
    assert options.get_json()["data"] == [
        {
            "id": contact_id,
            "type": "external",
            "name": "Reviewer",
            "email": "contact@example.com",
            "avatar_url": None,
            "im_providers": [],
        }
    ]

    resolved = client.get(f"{_BASE_URL}/contact-options/batch", query_string={"contact_ids": contact_id})
    assert resolved.status_code == 200
    assert resolved.get_json()["data"] == options.get_json()["data"]
    if role == TenantAccountRole.EDITOR:
        assert client.get(f"{_BASE_URL}/contacts").status_code == 403


@pytest.mark.parametrize("role", [TenantAccountRole.NORMAL, TenantAccountRole.DATASET_OPERATOR])
@pytest.mark.parametrize("path", ["/contact-options", f"/contact-options/batch?contact_ids={_CONTACT_ID}"])
def test_contact_options_reject_non_editing_roles_before_query(
    client: FlaskClient,
    current_account: Account,
    monkeypatch: pytest.MonkeyPatch,
    role: TenantAccountRole,
    path: str,
) -> None:
    current_account.role = role

    def reject_contact_query(*_args: object, **_kwargs: object) -> Never:
        raise AssertionError("Unauthorized requests must not query Contact options")

    monkeypatch.setattr(controller, "_contact_service", reject_contact_query)

    response = client.get(f"{_BASE_URL}{path}")

    assert response.status_code == 403, response.get_json()


@pytest.mark.parametrize("rbac_enabled", [False, True])
def test_member_contact_count_is_available_without_directory_or_edit_permission(
    client: FlaskClient,
    current_account: Account,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    rbac_enabled: bool,
) -> None:
    external = client.post(f"{_BASE_URL}/contacts/external", json={"name": "Guest", "email": "guest@example.com"})
    assert external.status_code == 200, external.get_json()

    tenant_id = current_account.current_tenant_id
    assert tenant_id is not None
    with sqlite_session_factory.begin() as session:
        other_workspace = Tenant(name="Other workspace")
        member = Account(name="Member", email="member@example.com", status=AccountStatus.ACTIVE)
        banned = Account(name="Banned member", email="banned@example.com", status=AccountStatus.BANNED)
        platform = Account(name="Platform member", email="platform@example.com", status=AccountStatus.ACTIVE)
        session.add_all((other_workspace, member, banned, platform))
        session.flush()
        platform_identity = HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=platform.id)
        session.add_all(
            (
                HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=member.id),
                HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=banned.id),
                platform_identity,
                TenantAccountJoin(tenant_id=tenant_id, account_id=banned.id),
                TenantAccountJoin(tenant_id=other_workspace.id, account_id=platform.id),
            )
        )
        session.flush()
        session.add(
            HumanInputPlatformContactWorkspaceEntry(
                tenant_id=tenant_id, contact_id=platform_identity.id, added_by_account_id=member.id
            )
        )
        member_id = member.id

    current_account.role = TenantAccountRole.NORMAL
    monkeypatch.setattr(dify_config, "RBAC_ENABLED", rbac_enabled)
    monkeypatch.setattr(resource_access.RBACService.CheckAccess, "check", lambda *_args, **_kwargs: False)
    assert client.get(f"{_BASE_URL}/contacts").status_code == 403
    assert client.get(f"{_BASE_URL}/contact-options").status_code == 403

    empty = client.get(_MEMBER_CONTACT_COUNT_URL)
    assert empty.status_code == 200, empty.get_json()
    assert empty.get_json() == {"total": 0}

    with sqlite_session_factory.begin() as session:
        session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=member_id))

    counted = client.get(_MEMBER_CONTACT_COUNT_URL)
    assert counted.status_code == 200, counted.get_json()
    assert counted.get_json() == {"total": 1}


def test_rbac_checks_contact_directory_writes_and_options_independently(
    client: FlaskClient, current_account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dify_config, "RBAC_ENABLED", True)
    current_account.role = TenantAccountRole.NORMAL
    granted: set[str] = set()

    def check(
        tenant_id: str, account_id: str | None, *, scene: str, resource_type: str | None, resource_id: str | None
    ) -> bool:
        assert tenant_id == current_account.current_tenant_id
        assert account_id == current_account.id
        assert resource_type is None
        assert resource_id is None
        return scene in granted

    monkeypatch.setattr(resource_access.RBACService.CheckAccess, "check", check)
    assert client.get(f"{_BASE_URL}/contacts").status_code == 403
    assert client.get(f"{_BASE_URL}/contact-options").status_code == 403
    assert client.get(f"{_BASE_URL}/contact-options/batch?contact_ids={_CONTACT_ID}").status_code == 403

    granted.add("contact_view")
    assert client.get(f"{_BASE_URL}/contacts").status_code == 200
    assert (
        client.post(f"{_BASE_URL}/contacts/external", json={"name": "Reviewer", "email": "x@example.com"}).status_code
        == 403
    )
    assert client.get(f"{_BASE_URL}/contact-options").status_code == 403

    granted.add("contact_manage")
    created = client.post(f"{_BASE_URL}/contacts/external", json={"name": "Reviewer", "email": "x@example.com"})
    assert created.status_code == 200
    contact_id = created.get_json()["contact"]["id"]

    granted.clear()
    granted.add("app_edit")
    assert client.get(f"{_BASE_URL}/contacts").status_code == 403
    assert client.get(f"{_BASE_URL}/contact-options").status_code == 200
    assert client.get(f"{_BASE_URL}/contact-options/batch?contact_ids={contact_id}").status_code == 200
