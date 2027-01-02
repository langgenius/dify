from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Final, Protocol, runtime_checkable

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from app_factory import create_flask_app_with_configs
from constants.oauth_bearer import TokenType
from controllers.openapi import bp as openapi_bp
from controllers.openapi._catalog import CATALOG_HEADER, catalog_for
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.spec import EndpointSpec
from controllers.openapi.auth.subjects import AccountSubject
from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from models import Account, App, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole, TenantStatus
from models.enums import AppStatus
from models.model import AppMode, IconType
from tests.helpers.unit.controllers.openapi.auth._world import (
    GRANT_ACCESS_SERVICES,
    MOUNT,
    admit_for_real,
    openapi_verifier,
    verifying_with,
)
from tests.helpers.unit.model_factories import make_account, make_tenant

# The bearer `admitted_bearer` seeds, fixed so tests that build their own Authorization header can name it.
ADMITTED_TOKEN: Final = "dfoa_admitted"


@runtime_checkable
class _DecoratedEndpoint(Protocol):
    """Metadata attached by the documented `@endpoint` test seam."""

    __handler__: Callable[..., object]
    __spec__: EndpointSpec


def openapi_handler(view: Callable[..., object]) -> Callable[..., object]:
    """Read the bare handler from the decorated function on the route class."""
    assert isinstance(view, _DecoratedEndpoint)
    handler = view.__handler__
    assert callable(handler)
    return handler


def openapi_endpoint_spec(view: Callable[..., object]) -> EndpointSpec:
    """Read the validated spec for route-wiring assertions."""
    assert isinstance(view, _DecoratedEndpoint)
    spec = view.__spec__
    assert isinstance(spec, EndpointSpec)
    return spec


def openapi_context(session: Session) -> Context:
    """Build the caller context shared by the OpenAPI provider unit tests."""
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, session, {"workspace_id": "ws"}, grant_scopes=frozenset())
    ctx._workspace = make_tenant(tenant_id="ws")
    ctx._caller = make_account(interface_language="en-US")
    return ctx


@pytest.fixture(scope="session")
def _cached_openapi_app() -> Flask:
    # the real factory: flask-restx wire behaviour (404 route suggestions) is app config
    app = create_flask_app_with_configs()
    app.config["TESTING"] = True
    app.register_blueprint(openapi_bp)
    return app


@pytest.fixture
def openapi_app(
    _cached_openapi_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    _sqlite_session_factory: sessionmaker[Session],
) -> Iterator[Flask]:
    monkeypatch.setattr(GRANT_ACCESS_SERVICES, lambda: verifying_with(openapi_verifier(_sqlite_session_factory)))
    saved_before_request = {bp: list(funcs) for bp, funcs in _cached_openapi_app.before_request_funcs.items()}
    saved_extensions = dict(_cached_openapi_app.extensions)
    try:
        yield _cached_openapi_app
    finally:
        _cached_openapi_app.before_request_funcs.clear()
        _cached_openapi_app.before_request_funcs.update(saved_before_request)
        _cached_openapi_app.extensions.clear()
        _cached_openapi_app.extensions.update(saved_extensions)


@pytest.fixture
def app() -> Flask:
    a = Flask(__name__)
    a.config["TESTING"] = True
    return a


@dataclass(frozen=True, slots=True)
class AdmittedWorld:
    """The ids a request needs to address the world `admitted_bearer` built."""

    client: FlaskClient
    workspace_id: str
    app_id: str
    member_id: str
    headers: dict[str, str]


@pytest.fixture
def admitted_bearer(
    openapi_app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> AdmittedWorld:
    """A caller every guarded route admits, so a request reaches `@accepts`.

    `@endpoint` stacks `@accepts` *inside* the guard, so a 422 is only observable
    on the wire once auth has passed. Everything here is world — one owner account
    in one workspace owning one API-enabled app — plus the two process seams the
    router already treats as pluggable: the shared bearer check, pointed at a real
    device token row, and the flask-login mount, which needs a real Flask login
    manager it has no reason to carry here.
    """
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, RBAC_ENABLED=False)

    account_id, workspace_id, app_id = (str(uuid.uuid4()) for _ in range(3))
    account = Account(name="caller", email="caller@example.com", status=AccountStatus.ACTIVE)
    account.id = account_id
    workspace = Tenant(name="caller workspace", status=TenantStatus.NORMAL)
    workspace.id = workspace_id
    sqlite_session.add_all(
        [
            account,
            workspace,
            TenantAccountJoin(
                tenant_id=workspace_id,
                account_id=account_id,
                current=True,
                role=TenantAccountRole.OWNER,
            ),
            App(
                id=app_id,
                tenant_id=workspace_id,
                name="caller app",
                description="",
                mode=AppMode.WORKFLOW,
                icon_type=IconType.EMOJI,
                icon="robot",
                icon_background="#FFFFFF",
                status=AppStatus.NORMAL,
                enable_site=True,
                enable_api=True,
                max_active_requests=None,
            ),
        ]
    )
    sqlite_session.commit()

    auth = AuthContext(
        subject_email=account.email,
        subject_issuer="dify:account",
        account_id=uuid.UUID(account_id),
        client_id="difyctl",
        token_id=uuid.uuid4(),
        token_type=TokenType.OAUTH_ACCOUNT,
        expires_at=None,
    )
    token = admit_for_real(monkeypatch, sqlite_session_factory, auth, token=ADMITTED_TOKEN)
    monkeypatch.setattr(MOUNT, lambda _user: None)

    return AdmittedWorld(
        client=openapi_app.test_client(),
        workspace_id=workspace_id,
        app_id=app_id,
        member_id=str(uuid.uuid4()),
        headers={"Authorization": f"Bearer {token}", CATALOG_HEADER: catalog_for(openapi_app)[1]},
    )


@pytest.fixture(autouse=True)
def _account_services(monkeypatch: pytest.MonkeyPatch, account_application_services: ApplicationServices) -> None:
    from controllers.openapi import workspaces
    from controllers.openapi.auth import loaders, requirements, subjects

    for module in (
        workspaces,
        loaders,
        requirements,
        subjects,
    ):
        monkeypatch.setattr(module, "application_services", lambda: account_application_services)
