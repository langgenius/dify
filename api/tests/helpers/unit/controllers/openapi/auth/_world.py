"""The rows, tokens and subjects the auth-layer tests build their worlds from.

One copy: every module under `auth/` was carrying its own identical `App`,
`Tenant`, `Account` and `AuthContext` builders, so a column added to any of
those models had to be chased through six files.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Final, NoReturn, override
from unittest.mock import create_autospec, patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from constants.oauth_bearer import ACCOUNT_ISSUER_SENTINEL, SubjectType, TokenType
from controllers.common import bearer_rate_limit
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.router import subject_router
from controllers.openapi.auth.spec import CatalogMeta, EndpointSpec, Kind
from controllers.openapi.auth.subjects import AccountSubject, ExternalSsoSubject, Subject
from enums import DeploymentEdition
from extensions.application_services.authorization_server import authorization_url_settings
from extensions.ext_application_services import build_webapp_access
from libs.datetime_utils import utc_now
from libs.hashing import sha256_hex
from models import Account, App, OAuthAccessToken, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole, TenantStatus
from models.enums import AppStatus
from models.model import AppMode, IconType
from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from repositories.webapp_access_query_repository import WebAppAccessQueryRepository
from services.authorization_server.contracts import (
    AuthorizationUrlSettings,
    BearerVerifier,
    StoredGrant,
    VerifiedBearer,
)
from services.authorization_server.registry import ResourceRegistry
from services.authorization_server.verify import TokenVerifier
from services.enterprise.enterprise_service import WebAppSettings
from services.entities.feature_entities import (
    LicenseStatus,
    LicenseStatusModel,
    SystemFeatureModel,
    WebAppAuthModel,
)
from services.openapi_resource.profile import OPENAPI_RESOURCE
from services.webapp_access_adapters import EnterpriseWebAppAccessPolicyGateway
from services.webapp_access_query_service import WebAppAccessQueryService
from tests.helpers.unit.knowledge_agent import DeploymentSwitch, FakeRedis, openapi_server

APP_ID = "00000000-0000-0000-0000-000000000001"
TENANT_ID = "00000000-0000-0000-0000-000000000002"
ACCOUNT_ID = "00000000-0000-0000-0000-000000000003"
TOKEN_ID = "00000000-0000-0000-0000-000000000004"
SESSION_ID = "00000000-0000-0000-0000-000000000005"
OTHER_TENANT_ID = "00000000-0000-0000-0000-000000000006"
CLIENT_ID = "openapi-client"
ACCOUNT_EMAIL = "account@example.com"
SSO_EMAIL = "user@sso.com"
SSO_ISSUER = "https://idp.example"
GRANT_ID = "00000000-0000-0000-0000-000000000007"

SIGNED_IN_AT: Final = datetime(2026, 1, 2, tzinfo=UTC)

# Where openapi admission looks up the shared bearer check and the public URLs.
GRANT_ACCESS_SERVICES: Final = "controllers.openapi.auth.grant_access.application_services"
MOUNT: Final = "controllers.openapi.auth.pipelines._mount_flask_login"


def make_auth(token_type: TokenType, **overrides: object) -> AuthContext:
    """A live token of either kind. `overrides` names the one field a test varies."""
    is_account = token_type.subject is SubjectType.ACCOUNT
    fields: dict[str, object] = {
        "token_type": token_type,
        "subject_email": None if is_account else SSO_EMAIL,
        "subject_issuer": None if is_account else SSO_ISSUER,
        "account_id": uuid.UUID(ACCOUNT_ID) if is_account else None,
        "client_id": CLIENT_ID,
        "token_id": uuid.UUID(TOKEN_ID),
        "expires_at": None,
        "signed_in_at": SIGNED_IN_AT,
    }
    fields.update(overrides)
    return AuthContext(**fields)  # type: ignore[arg-type]


def grant_auth(*, scopes: set[str], tenant_id: str | None) -> AuthContext:
    """An account token bound to an OAuth grant of ``scopes``; ``tenant_id`` None reaches every workspace."""
    grant = StoredGrant(
        grant_id=GRANT_ID, resource=OPENAPI_RESOURCE.path, scopes=frozenset(scopes), tenant_id=tenant_id
    )
    return make_auth(TokenType.OAUTH_ACCOUNT, grant=grant)


def account_subject(**overrides: object) -> AccountSubject:
    return AccountSubject(make_auth(TokenType.OAUTH_ACCOUNT, **overrides))


def sso_subject(**overrides: object) -> ExternalSsoSubject:
    return ExternalSsoSubject(make_auth(TokenType.OAUTH_EXTERNAL_SSO, **overrides))


def make_app(
    *, app_id: str = APP_ID, tenant_id: str = TENANT_ID, enable_api: bool = True, mode: AppMode = AppMode.CHAT
) -> App:
    return App(
        id=app_id,
        tenant_id=tenant_id,
        name="OpenAPI app",
        description="",
        mode=mode,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#FFFFFF",
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=enable_api,
        max_active_requests=None,
    )


def make_tenant(*, tenant_id: str = TENANT_ID, status: TenantStatus = TenantStatus.NORMAL) -> Tenant:
    tenant = Tenant(name="OpenAPI tenant", status=status)
    tenant.id = tenant_id
    return tenant


def make_account(*, status: AccountStatus = AccountStatus.ACTIVE, email: str = ACCOUNT_EMAIL) -> Account:
    account = Account(name="OpenAPI account", email=email, status=status)
    account.id = ACCOUNT_ID
    return account


def make_membership(role: TenantAccountRole = TenantAccountRole.NORMAL) -> TenantAccountJoin:
    return TenantAccountJoin(tenant_id=TENANT_ID, account_id=ACCOUNT_ID, current=True, role=role)


def persist(session: Session, *models: object) -> None:
    session.add_all(models)
    session.commit()


def make_ctx(session: Session, subject: Subject | None = None, **view_args: str) -> Context:
    return Context(subject or account_subject(), session, dict(view_args), grant_scopes=frozenset())


def system_features(
    *,
    license_status: LicenseStatus = LicenseStatus.ACTIVE,
    webapp_auth: bool = False,
) -> SystemFeatureModel:
    return SystemFeatureModel(
        agent_tracing_api_collection_enabled=False,
        deployment_edition=DeploymentEdition.ENTERPRISE,
        license=LicenseStatusModel(status=license_status),
        webapp_auth=WebAppAuthModel(enabled=webapp_auth),
    )


def webapp_settings(access_mode: str) -> WebAppSettings:
    return WebAppSettings.model_validate({"accessMode": access_mode})


def never_reached(*_args: object, **_kwargs: object) -> NoReturn:
    """Stand-in for anything a test's own setup says the code under test must not reach."""
    raise AssertionError("reached a call this test's setup says nothing should have made")


def unlimited_bearers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the per-token rate limit off; the unit tests have no Redis to count in."""
    monkeypatch.setattr(
        bearer_rate_limit, "LIMIT_BEARER_PER_TOKEN", replace(bearer_rate_limit.LIMIT_BEARER_PER_TOKEN, limit=0)
    )


@dataclass(frozen=True)
class _BearerCheck:
    verifier: BearerVerifier
    urls: AuthorizationUrlSettings


@dataclass(frozen=True)
class AdmissionServices:
    """The application services openapi admission reads."""

    authorization_server: _BearerCheck


def verifying_with(verifier: BearerVerifier) -> AdmissionServices:
    """Admission over ``verifier``, with the public URLs as currently configured."""
    return AdmissionServices(authorization_server=_BearerCheck(verifier=verifier, urls=authorization_url_settings()))


def openapi_verifier(sessions: sessionmaker[Session]) -> BearerVerifier:
    """The shared bearer check over the test database, with no Redis entries and no MCP server registered.

    Only tokens with no grant (device tokens) pass it, as they do on openapi.
    """
    redis = FakeRedis()
    openapi = openapi_server(switch=DeploymentSwitch())
    return TokenVerifier(
        lookup=SQLAlchemyOAuthAccessTokenRepository(session_factory=sessions, redis_client=redis),
        resources=ResourceRegistry([openapi], default=openapi),
        ungranted_path=openapi.spec.path,
    )


def seed_token(sessions: sessionmaker[Session], auth: AuthContext, *, token: str | None = None) -> str:
    """A live device token row matching ``auth``, which must not be grant-bound; returns its bearer.

    ``token`` None mints a random one.
    """
    assert auth.grant is None, "a grant-bound token is issued through sign-in"
    token = token or auth.token_type.prefix + secrets.token_urlsafe(32)
    row = OAuthAccessToken(
        subject_email=auth.subject_email or ACCOUNT_EMAIL,
        client_id=auth.client_id or CLIENT_ID,
        device_label="laptop",
        prefix=auth.token_type.prefix,
        expires_at=auth.expires_at or utc_now() + timedelta(days=1),
        subject_issuer=auth.subject_issuer or ACCOUNT_ISSUER_SENTINEL,
        account_id=str(auth.account_id) if auth.account_id else None,
        token_hash=sha256_hex(token),
    )
    row.id = str(auth.token_id)
    with sessions.begin() as session:
        session.add(row)
    return token


def admit_for_real(
    monkeypatch: pytest.MonkeyPatch, sessions: sessionmaker[Session], auth: AuthContext, *, token: str | None = None
) -> str:
    """Seed a row for ``auth`` and point openapi admission at the real bearer check; returns the bearer."""
    unlimited_bearers(monkeypatch)
    monkeypatch.setattr(GRANT_ACCESS_SERVICES, lambda: verifying_with(openapi_verifier(sessions)))
    return seed_token(sessions, auth, token=token)


class AdmittingVerifier(BearerVerifier):
    """Verifies any bearer as ``auth``: what the shared check answers for a row and grant matching it."""

    def __init__(self, auth: AuthContext) -> None:
        self._auth = auth

    @override
    def verify(self, token: str, *, resource: str) -> VerifiedBearer:
        auth = self._auth
        verified = VerifiedBearer(
            token_type=auth.token_type,
            token_id=str(auth.token_id),
            account_id=str(auth.account_id) if auth.account_id else None,
            subject_email=auth.subject_email,
            subject_issuer=auth.subject_issuer,
            client_id=auth.client_id,
            created_at=auth.signed_in_at or SIGNED_IN_AT,
            expires_at=auth.expires_at,
            grant=auth.grant,
        )
        return verified


PROBE: Final = "/probe"
# Replays a read op, so its 401 comes from the operation, not from the MCP route's own admission.
CALL_READ_OP: Final[dict[str, object]] = {
    "jsonrpc": "2.0",
    "id": 2,
    "method": "tools/call",
    "params": {"name": "dify_read", "arguments": {"op": "get.workspace", "input": {}}},
}


def mount_probe(app: Flask) -> None:
    """A view behind the router at ``PROBE``, with and without a ``<workspace_id>``."""

    def probe(*, ctx: Context, workspace_id: str | None = None) -> dict[str, bool]:
        return {"ok": True}

    spec = EndpointSpec(requirements=(), catalog=CatalogMeta(op="test.probe", kind=Kind.OBJECT, summary="probe"))
    view = subject_router.guard(spec)(probe)
    methods = ["GET", "POST", "DELETE"]
    app.add_url_rule(PROBE, "probe", view, methods=methods)
    app.add_url_rule(f"{PROBE}/<workspace_id>", "probe_in_workspace", view, methods=methods)


def call_route(app: Flask, *, auth: AuthContext, method: str, path: str) -> TestResponse:
    """``method`` on ``path`` with a bearer that admission verifies as ``auth``."""
    with patch(GRANT_ACCESS_SERVICES, lambda: verifying_with(AdmittingVerifier(auth))):
        return app.test_client().open(
            path, method=method, headers={"Authorization": f"Bearer {auth.token_type.prefix}admitted"}
        )


@dataclass(frozen=True)
class _SignInServices:
    webapp_access: WebAppAccessQueryService


def outside_sso_last_changed(monkeypatch: pytest.MonkeyPatch, answer: datetime | Exception) -> None:
    """Make the outside SSO settings' last change ``answer``, or fail to tell it."""
    policy = create_autospec(EnterpriseWebAppAccessPolicyGateway, instance=True)
    if isinstance(answer, Exception):
        policy.sso_updated_at.side_effect = answer
    else:
        policy.sso_updated_at.return_value = answer
    webapp_access = build_webapp_access(
        webapp_access_repository=create_autospec(WebAppAccessQueryRepository, instance=True), webapp_auth_enabled=True
    )
    monkeypatch.setattr(webapp_access, "_policy", policy)
    monkeypatch.setattr(
        "controllers.openapi.auth.pipelines.application_services", lambda: _SignInServices(webapp_access)
    )
