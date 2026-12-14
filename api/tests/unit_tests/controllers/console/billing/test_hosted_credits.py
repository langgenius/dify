from collections.abc import Callable, Iterator
from uuid import uuid4

import httpx
import pytest
from flask import Flask, Response
from flask_restx import Api
from sqlalchemy.orm import Session

from controllers.console import flask_admission, wraps
from controllers.console.billing.billing import HostedCreditsLedgerApi
from controllers.console.workspace.model_providers import ModelProviderCreditsApi, ModelProviderCreditsResponse
from controllers.console.workspace.workspace import CurrentWorkspaceSummaryApi, CurrentWorkspaceSummaryResponse
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import DifyLoginManager
from libs.helper import dump_response
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from services.billing_client import transport
from services.billing_service import BillingService
from services.credit_pool_service import CreditPoolBalance, CreditPoolService
from services.workspace.gateways import DeploymentWorkspaceFeatureGateway
from tests.helpers import billing_builders as builders

TENANT = str(uuid4())
OTHER_TENANT = str(uuid4())
LEDGER_URL = "/workspaces/current/hosted-credits/ledger"
CREATED_AT = "2026-12-01T12:00:00Z"
CURSOR = "opaque/+?=cursor"


@pytest.fixture
def admitted_workspace(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> tuple[Flask, Account]:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        HOSTED_CREDITS_METERED_TENANT_IDS=TENANT,
        LOGIN_DISABLED=True,
        RBAC_ENABLED=False,
        BILLING_QUOTA_API_URL="http://quota.test/v1",
    )
    account = Account(name="Owner", email="owner@example.test", status=AccountStatus.ACTIVE)
    account.role = TenantAccountRole.OWNER
    app = Flask(__name__)
    api = Api(app)
    api.add_resource(HostedCreditsLedgerApi, LEDGER_URL)
    api.add_resource(CurrentWorkspaceSummaryApi, "/workspaces/current/summary")
    api.add_resource(ModelProviderCreditsApi, "/workspaces/current/model-providers/credits")
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: AccountWithTenant(account, TENANT))
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: AccountWithTenant(account, TENANT))
    monkeypatch.setattr(flask_admission, "get_request_id", lambda: "test-request")
    return app, account


@pytest.fixture
def billing_reply(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[httpx.Response], list[httpx.Request]]]:
    """Install an HTTP boundary while keeping request generation and response validation real."""
    clients: list[httpx.Client] = []

    def install(response: httpx.Response) -> list[httpx.Request]:
        requests: list[httpx.Request] = []

        def dispatch(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return response

        client = httpx.Client(transport=httpx.MockTransport(dispatch))
        clients.append(client)
        monkeypatch.setattr(transport, "_http_client", client)
        return requests

    yield install
    for client in clients:
        client.close()


def _entry(tenant: str = TENANT) -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "tenant_id": tenant,
        "bucket": "paid",
        "cycle_id": str(uuid4()),
        "entry_type": "invocation_commit",
        "source_type": "hosted_invocation",
        "source_id": str(uuid4()),
        "unit_version": "v2_micro_1e6",
        "created_at": CREATED_AT,
        "amount_delta": "-3152",
        "balance_after": "9007199254740993",
        "display_amount_delta": "-0.003152",
        "display_balance_after": "9007199254.740993",
        "invocation": {
            "invocation_id": str(uuid4()),
            "provider": "langgenius/openai/openai",
            "model_name": "gpt-4o-mini",
            "price_version_id": str(uuid4()),
            "actual_input_tokens": "9007199254740993",
            "actual_output_tokens": "12",
            "reserved_amount": "5000",
            "calculated_amount": "3152",
            "actual_amount": "3152",
            "released_amount": "1848",
            "display_actual_amount": "0.003152",
            "actual_tier_index": 0,
            "applied_input_rate": "0.150000",
            "applied_output_rate": "0.600000",
        },
    }


def test_ledger_uses_admitted_tenant_and_preserves_filters_cursor_and_invocation(
    admitted_workspace: tuple[Flask, Account], billing_reply: Callable[[httpx.Response], list[httpx.Request]]
) -> None:
    app, _ = admitted_workspace
    entry = _entry()
    requests = billing_reply(httpx.Response(200, json={"entries": [entry], "next_cursor": CURSOR, "has_more": True}))
    response = app.test_client().get(
        LEDGER_URL,
        query_string={
            "tenant_id": OTHER_TENANT,
            "bucket": "paid",
            "entry_type": "invocation_commit",
            "cursor": CURSOR,
            "limit": 5,
        },
    )
    assert response.status_code == 200
    assert len(requests) == 1
    assert requests[0].url.path == "/v1/hosted-credits/ledger"
    assert dict(requests[0].url.params) == {
        "tenant_id": TENANT,
        "bucket": "paid",
        "entry_type": "invocation_commit",
        "cursor": CURSOR,
        "limit": "5",
    }
    assert response.json is not None
    assert response.json["next_cursor"] == CURSOR
    assert response.json["has_more"] is True
    assert response.json["entries"][0]["invocation"] == entry["invocation"]
    assert response.json["entries"][0]["display_balance_after"] == "9007199254.740993"
    assert response.json["entries"][0]["balance_after"] == "9007199254740993"


@pytest.mark.parametrize("mode", ["excluded", "empty", "unsupported", "debt_offset"])
def test_ledger_omits_unsupplied_filters_and_supports_empty_or_offset_response(
    admitted_workspace: tuple[Flask, Account],
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    config_overrides: Callable[..., None],
    mode: str,
) -> None:
    app, _ = admitted_workspace
    if mode == "excluded":
        config_overrides(HOSTED_CREDITS_METERED_TENANT_IDS=OTHER_TENANT)
    entry = {
        **_entry(),
        "entry_type": "debt_offset",
        "source_type": "hosted_cycle_debt_offset",
        "amount_delta": "0",
        "display_amount_delta": "0.000000",
        "debt_offset_amount": "3019",
        "display_debt_offset_amount": "0.003019",
        "invocation": None,
    }
    expected = {"entries": [entry] if mode == "debt_offset" else [], "next_cursor": "", "has_more": False}
    requests = billing_reply(httpx.Response(404 if mode == "unsupported" else 200, json=expected))
    response = app.test_client().get(LEDGER_URL)
    assert response.status_code == 200
    assert response.json == expected
    if mode == "excluded":
        assert requests == []
    else:
        assert dict(requests[0].url.params) == {"tenant_id": TENANT, "limit": "20"}


@pytest.mark.parametrize("query", ["?limit=0", "?limit=101", "?bucket=free", "?entry_type=unknown"])
def test_ledger_validates_filters_before_billing(
    admitted_workspace: tuple[Flask, Account],
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    query: str,
) -> None:
    requests = billing_reply(httpx.Response(404))
    app, _ = admitted_workspace
    assert app.test_client().get(LEDGER_URL + query).status_code == 422
    assert requests == []


def test_ledger_requires_billing_role(
    admitted_workspace: tuple[Flask, Account], billing_reply: Callable[[httpx.Response], list[httpx.Request]]
) -> None:
    app, account = admitted_workspace
    account.role = TenantAccountRole.NORMAL
    requests = billing_reply(httpx.Response(404))
    assert app.test_client().get(LEDGER_URL).status_code == 403
    assert requests == []


def test_ledger_requires_login(
    admitted_workspace: tuple[Flask, Account],
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    config_overrides: Callable[..., None],
) -> None:
    app, _ = admitted_workspace
    config_overrides(LOGIN_DISABLED=False)
    manager = DifyLoginManager(app)
    manager.request_loader(lambda _request: None)
    manager.unauthorized_handler(lambda: Response(status=401))
    requests = billing_reply(httpx.Response(404))

    assert app.test_client().get(LEDGER_URL).status_code == 401
    assert requests == []


@pytest.mark.parametrize(
    "mode", ["foreign", "wrong_bucket", "wrong_entry_type", "oversized", "cursor", "malformed", "outage"]
)
def test_ledger_rejects_untrusted_billing_responses(
    admitted_workspace: tuple[Flask, Account], billing_reply: Callable[[httpx.Response], list[httpx.Request]], mode: str
) -> None:
    app, _ = admitted_workspace
    entry = _entry(OTHER_TENANT if mode == "foreign" else TENANT)
    if mode == "wrong_bucket":
        entry["bucket"] = "trial"
    if mode == "wrong_entry_type":
        entry["entry_type"] = "grant"
    if mode == "malformed":
        entry["amount_delta"] = "3.152"
    entries = [entry, entry] if mode == "oversized" else [entry]
    billing_reply(
        httpx.Response(
            503 if mode == "outage" else 200,
            json={"entries": entries, "next_cursor": "", "has_more": mode == "cursor"},
        )
    )
    response = app.test_client().get(f"{LEDGER_URL}?bucket=paid&entry_type=invocation_commit&limit=1")
    assert response.status_code == (503 if mode == "outage" else 502)
    assert response.json is not None
    assert "entries" not in response.json


def _balance() -> dict[str, object]:
    return {
        "cycle_id": str(uuid4()),
        "tenant_id": TENANT,
        "bucket": "paid",
        "unit_version": "v2_micro_1e6",
        "grant_amount": "9007199254740993",
        "effective_quota": "9007199254740993",
        "carried_debt_in": "0",
        "debt_offset_amount": "0",
        "carried_debt_out": "0",
        "settled_usage": "9007199254744012",
        "is_unlimited": False,
        "status": "active",
        "period_start": CREATED_AT,
        "reset_key": "december",
        "source_type": "stripe_invoice",
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
        "signed_balance": "-3019",
        "display_signed_credits": "-0.003019",
        "in_flight_reserved": "1",
        "available_for_reserve": "0",
        "display_reserved_credits": "0.000001",
        "display_available_credits": "0.000000",
    }


def test_wildcard_workspace_reads_wallet_and_ledger_independently_of_model_rollout(
    admitted_workspace: tuple[Flask, Account],
    application_service_graph: ApplicationServices,
    sqlite_session: Session,
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, account = admitted_workspace
    app.extensions["application_services"] = application_service_graph
    tenant = Tenant(name="Workspace")
    tenant.id = TENANT
    sqlite_session.add(tenant)
    sqlite_session.add(TenantAccountJoin(tenant_id=TENANT, account_id=account.id, role=TenantAccountRole.OWNER))
    sqlite_session.commit()
    config_overrides(HOSTED_CREDITS_METERED_TENANT_IDS="*", HOSTED_CREDITS_METERED_MODELS="")
    monkeypatch.setattr(
        BillingService, "get_info", lambda *_args, **_kwargs: builders.subscription_info(CloudPlan.TEAM)
    )
    monkeypatch.setattr(CreditPoolService, "get_pool", lambda **_kwargs: CreditPoolBalance(TENANT, "paid", 100, 100))
    client = app.test_client()
    balances = billing_reply(httpx.Response(200, json=_balance()))
    summary = client.get("/workspaces/current/summary")
    credits = client.get("/workspaces/current/model-providers/credits")
    assert summary.status_code == credits.status_code == 200
    assert summary.json is not None
    assert credits.json is not None
    assert summary.json["metered_balance"] == credits.json["metered_balance"]
    assert credits.json["metered_balance"]["is_metered_v2"] is True
    assert [request.url.params["tenant_id"] for request in balances] == [TENANT, TENANT]

    entry = _entry()
    ledger = billing_reply(httpx.Response(200, json={"entries": [entry], "next_cursor": "", "has_more": False}))
    response = client.get(LEDGER_URL, query_string={"tenant_id": OTHER_TENANT})
    assert response.status_code == 200
    assert response.json is not None
    assert response.json["entries"][0]["id"] == entry["id"]
    assert [request.url.params["tenant_id"] for request in ledger] == [TENANT]


@pytest.mark.parametrize(
    "mode", ["active", "legacy_billing", "closed", "outage", "no_cycle", "excluded", "other_edition"]
)
def test_console_wallet_keeps_legacy_shape_and_preserves_exact_debt(
    monkeypatch: pytest.MonkeyPatch,
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    config_overrides: Callable[..., None],
    mode: str,
) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY if mode == "other_edition" else DeploymentEdition.CLOUD,
        HOSTED_CREDITS_METERED_TENANT_IDS=OTHER_TENANT if mode == "excluded" else TENANT,
        BILLING_QUOTA_API_URL="http://quota.test/v1",
    )
    monkeypatch.setattr(
        BillingService, "get_info", lambda *_args, **_kwargs: builders.subscription_info(CloudPlan.TEAM)
    )
    monkeypatch.setattr(CreditPoolService, "get_pool", lambda **_kwargs: CreditPoolBalance(TENANT, "paid", 100, 100))
    payload = _balance()
    if mode == "active":
        payload.update(
            display_signed_balance="-0.003019",
            display_effective_quota="9007199254.740993",
            debt_amount="3019",
            display_debt_amount="0.003019",
        )
    elif mode == "closed":
        payload["status"] = "closed"
    elif mode == "legacy_billing":
        payload["display_signed_credits"] = ""
    status = 503 if mode == "outage" else 404 if mode == "no_cycle" else 200
    requests = billing_reply(httpx.Response(status, json=payload))
    credit_pool = DeploymentWorkspaceFeatureGateway().get_effective_credit_pool(TENANT)
    credits = dump_response(ModelProviderCreditsResponse, credit_pool)
    summary = dump_response(
        CurrentWorkspaceSummaryResponse,
        {
            "id": TENANT,
            "name": "Workspace",
            "role": "owner",
            "plan": credit_pool.plan,
            "credits": credit_pool.remaining_credits,
            "metered_balance": credit_pool.metered_balance,
        },
    )
    assert credits["remaining_credits"] == summary["credits"] == (None if mode == "other_edition" else 0)
    if mode in {"active", "legacy_billing"}:
        expected = {
            "unit_version": "v2_micro_1e6",
            "is_metered_v2": True,
            "bucket": "paid",
            "is_unlimited": False,
            "signed_balance": "-3019",
            "display_signed_balance": "-0.003019",
            "effective_quota": "9007199254740993",
            "display_effective_quota": "9007199254.740993",
            "debt_amount": "3019",
            "display_debt_amount": "0.003019",
            "in_flight_reserved": "1",
            "available_for_reserve": "0",
        }
        assert credits["metered_balance"] == summary["metered_balance"] == expected
    else:
        assert "metered_balance" not in credits
        assert "metered_balance" not in summary
    assert len(requests) == (0 if mode in {"excluded", "other_edition"} else 1)
