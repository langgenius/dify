"""Agent-dev first-workspace binding, exercised through real Billing request routing."""

from datetime import datetime

import httpx
import pytest
from sqlalchemy.orm import Session

from configs.feature import AgentDevTokenerEnvironment, TokenerSignupBillingCandidate
from core.db import session_factory as session_factory_module
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from enums.model_billing import ModelBillingSource
from models.account import Account, Tenant, TenantAccountJoin
from models.model_billing import TenantModelBillingProfile
from models.tokener import AccountTokenerSignupIntent, TenantTokenerIntegration
from repositories.tokener_signup_canary_repository import POSTED_SIGNUP_CANARY_BILLING_URL
from services import billing_service
from services.billing_service import BillingService, TokenerBootstrapUpstreamError
from services.errors.billing import BillingUpstreamInvalidResponseError, BillingUpstreamUnavailableError
from tests.helpers.unit.config_override import config_overrides_context

_EMAIL = "owner+posted@example.test"
_STAGING_UID = "langgenius/tokener-staging:0.4.5-test@" + "9" * 64
_SHARED_BASE = TokenerSignupBillingCandidate.SHARED_STAGING.value
_CONSUMED_AT = datetime(2026, 11, 30, 6, 30)


def _persist_signup(
    session: Session,
    *,
    email: str = _EMAIL,
    uid: str = _STAGING_UID,
    role: TenantAccountRole = TenantAccountRole.OWNER,
    billing_source: str | None = ModelBillingSource.TOKENER,
) -> tuple[Account, Tenant]:
    """Commit realistic account/tenant rows; re-reads use the real test DB."""
    account, tenant = Account(name="Exact signup owner", email=email), Tenant(name="First workspace")
    session.add_all([account, tenant])
    session.flush()
    session.add_all(
        [
            TenantAccountJoin(account_id=account.id, tenant_id=tenant.id, role=role),
            AccountTokenerSignupIntent(
                account_id=account.id,
                plugin_unique_identifier=uid,
                consumed_at=_CONSUMED_AT,
                consumed_tenant_id=tenant.id,
            ),
            TenantModelBillingProfile(tenant_id=tenant.id, model_billing_source=billing_source),
            TenantTokenerIntegration(tenant_id=tenant.id, plugin_unique_identifier=uid),
        ]
    )
    session.commit()
    return account, tenant


@pytest.mark.parametrize("source", ["posted", "other_email", "second_workspace", "off"])
def test_posted_route_for_bootstrap_and_metering(
    source: str,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a durable first-workspace proof for an exact email selects private Billing."""
    email = "owner+other@example.test" if source == "other_email" else _EMAIL.upper()
    account, tenant = _persist_signup(sqlite_session, email=email)
    if source == "second_workspace":
        tenant = Tenant(name="Second workspace")
        sqlite_session.add(tenant)
        sqlite_session.flush()
        sqlite_session.add(TenantAccountJoin(account_id=account.id, tenant_id=tenant.id, role=TenantAccountRole.OWNER))
        sqlite_session.commit()

    requests: list[tuple[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """Serve valid bootstrap/metering data only inside the HTTP transport fixture."""
        requests.append((request.method, str(request.url)))
        if request.method == "POST":
            return httpx.Response(httpx.codes.OK, json={"tenant_id": tenant.id, "status": "pending"})
        return httpx.Response(
            httpx.codes.OK,
            json={
                "tenant_id": tenant.id,
                "currency": "USD",
                "available_usd_micro": "446036",
                "balance_generated_at": "2026-11-30T06:30:00Z",
                "current_month": {
                    "status": "unavailable",
                    "start_date": "2026-11-01",
                    "end_date": "2026-11-30",
                    "error_code": "usage_sync_pending",
                },
            },
        )

    with (
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
            AGENT_DEV_TOKENER_ENVIRONMENT=AgentDevTokenerEnvironment.STAGING,
            TOKENER_POSTED_SIGNUP_CANARY_EMAIL=f"  {_EMAIL.upper()}  " if source != "off" else "",
            TOKENER_BILLING_API_URL=_SHARED_BASE,
            TOKENER_SIGNUP_VALIDATION_PLUGIN_UNIQUE_IDENTIFIER=_STAGING_UID,
        ),
        httpx.Client(transport=httpx.MockTransport(handle)) as client,
    ):
        monkeypatch.setattr(billing_service, "_http_client", client)
        assert BillingService.bootstrap_tokener_tenant(tenant.id, tenant.name)["status"] == "pending"
        assert BillingService.get_tokener_metering(tenant.id)["available_usd_micro"] == "446036"

    expected_base = POSTED_SIGNUP_CANARY_BILLING_URL if source == "posted" else _SHARED_BASE
    prefix = f"{expected_base}/internal/v1/tokener/tenants/{tenant.id}"
    assert requests == [("POST", f"{prefix}/bootstrap"), ("GET", f"{prefix}/metering")]


@pytest.mark.parametrize("failure", ["wrong_staging", "wrong_pin", "not_owned", "no_profile", "db_unavailable"])
def test_posted_binding_cannot_fall_back_on_error(
    failure: str,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uncertain candidate binding stops before any Billing request."""
    _, tenant = _persist_signup(
        sqlite_session,
        uid=_STAGING_UID[:-1] + "a" if failure == "wrong_pin" else _STAGING_UID,
        role=TenantAccountRole.NORMAL if failure == "not_owned" else TenantAccountRole.OWNER,
        billing_source=None if failure == "no_profile" else ModelBillingSource.TOKENER,
    )
    if failure == "db_unavailable":
        monkeypatch.setattr(session_factory_module, "_session_maker", None)

    def rejected_request(_request: httpx.Request) -> httpx.Response:
        """Any attempted request indicates a fail-open routing bug."""
        raise AssertionError("Billing must not receive a request for uncertain canary routing")

    with (
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
            AGENT_DEV_TOKENER_ENVIRONMENT=(
                AgentDevTokenerEnvironment.INHERIT if failure == "wrong_staging" else AgentDevTokenerEnvironment.STAGING
            ),
            TOKENER_POSTED_SIGNUP_CANARY_EMAIL=_EMAIL,
            TOKENER_BILLING_API_URL=_SHARED_BASE,
            TOKENER_SIGNUP_VALIDATION_PLUGIN_UNIQUE_IDENTIFIER=_STAGING_UID,
        ),
        httpx.Client(transport=httpx.MockTransport(rejected_request)) as client,
    ):
        monkeypatch.setattr(billing_service, "_http_client", client)
        with pytest.raises(TokenerBootstrapUpstreamError, match="tokener_bootstrap_unavailable"):
            BillingService.bootstrap_tokener_tenant(tenant.id, tenant.name)
        with pytest.raises(BillingUpstreamUnavailableError):
            BillingService.get_tokener_metering(tenant.id)


def test_posted_candidate_redirect_cannot_reach_shared_billing(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fixed candidate is the sole destination even when it responds with a redirect."""
    _, tenant = _persist_signup(sqlite_session)
    requests: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """Simulate a candidate that tries to redirect to the shared route."""
        requests.append(str(request.url))
        return httpx.Response(
            httpx.codes.TEMPORARY_REDIRECT,
            headers={"Location": str(request.url).replace(POSTED_SIGNUP_CANARY_BILLING_URL, _SHARED_BASE)},
        )

    with (
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
            AGENT_DEV_TOKENER_ENVIRONMENT=AgentDevTokenerEnvironment.STAGING,
            TOKENER_POSTED_SIGNUP_CANARY_EMAIL=_EMAIL,
            TOKENER_BILLING_API_URL=_SHARED_BASE,
            TOKENER_SIGNUP_VALIDATION_PLUGIN_UNIQUE_IDENTIFIER=_STAGING_UID,
        ),
        httpx.Client(transport=httpx.MockTransport(handle)) as client,
    ):
        monkeypatch.setattr(billing_service, "_http_client", client)
        with pytest.raises(TokenerBootstrapUpstreamError, match="tokener_bootstrap_http_error"):
            BillingService.bootstrap_tokener_tenant(tenant.id, tenant.name)
        with pytest.raises(BillingUpstreamInvalidResponseError):
            BillingService.get_tokener_metering(tenant.id)

    prefix = f"{POSTED_SIGNUP_CANARY_BILLING_URL}/internal/v1/tokener/tenants/{tenant.id}"
    assert requests == [f"{prefix}/bootstrap", f"{prefix}/metering"]
