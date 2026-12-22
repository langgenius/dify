from collections.abc import Callable, Iterator
from uuid import uuid4

import httpx
import pytest
from flask import Flask, Response
from flask_restx import Api
from sqlalchemy import event
from sqlalchemy.orm import Session

from controllers.console import flask_admission, wraps
from controllers.console.billing.billing import HostedCreditsAppsApi, HostedCreditsLedgerApi
from controllers.console.workspace.model_providers import ModelProviderCreditsApi, ModelProviderCreditsResponse
from controllers.console.workspace.workspace import CurrentWorkspaceSummaryApi, CurrentWorkspaceSummaryResponse
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from extensions.ext_login import DifyLoginManager
from libs.helper import dump_response
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.agent import Agent, AgentScope, AgentSource, AgentStatus
from models.model import App, AppMode
from services.billing_client import transport
from services.billing_service import BillingService
from services.credit_pool_service import CreditPoolBalance, CreditPoolService
from services.workspace.gateways import DeploymentWorkspaceFeatureGateway
from tests.helpers import billing_builders as builders

TENANT = str(uuid4())
OTHER_TENANT = str(uuid4())
APPS_URL = "/workspaces/current/hosted-credits/apps"
LEDGER_URL = "/workspaces/current/hosted-credits/ledger"
CREATED_AT = "2026-12-01T12:00:00Z"
CURSOR = "opaque/+?=cursor"


@pytest.fixture
def admitted_workspace(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    application_service_graph: ApplicationServices,
) -> tuple[Flask, Account]:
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
    app.extensions["application_services"] = application_service_graph
    api = Api(app)
    api.add_resource(HostedCreditsAppsApi, APPS_URL)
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
            "app_id": None,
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


def test_ledger_only_serializes_nonblank_display_metadata_for_non_invocations(
    admitted_workspace: tuple[Flask, Account], billing_reply: Callable[[httpx.Response], list[httpx.Request]]
) -> None:
    app, _ = admitted_workspace
    allowed = {
        "source": "allowance",
        "reason": "renewal",
        "from_period_start": "2026-11-01T00:00:00Z",
        "from_period_end": "2026-12-01T00:00:00Z",
        "from_cycle_id": str(uuid4()),
        "legacy_limit": "100",
        "legacy_used": "0",
        "legacy_remaining": "100",
        "plan": "team",
    }
    extra = {**allowed, "internal_secret": "x"}
    entries = [
        {**_entry(), "entry_type": "grant", "invocation": None, "detail_meta": extra},
        {**_entry(), "detail_meta": extra},
        {
            **_entry(),
            "entry_type": "admin_adjust",
            "invocation": None,
            "detail_meta": {"source": "", "reason": "  ", "internal_secret": "x"},
        },
    ]
    billing_reply(httpx.Response(200, json={"entries": entries, "next_cursor": "", "has_more": False}))

    response = app.test_client().get(LEDGER_URL)
    assert response.status_code == 200
    assert response.json is not None
    assert [entry["detail_meta"] for entry in response.json["entries"]] == [allowed, {}, {}]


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
        "app_name": None,
        "app_id": None,
        "detail_meta": {},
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
    assert app.test_client().get(APPS_URL).status_code == 403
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
    balances = billing_reply(
        httpx.Response(200, json={**_balance(), "exhausted_at": CREATED_AT, "period_end": "2027-01-01T00:00:00Z"})
    )
    summary = client.get("/workspaces/current/summary")
    credits = client.get("/workspaces/current/model-providers/credits")
    assert summary.status_code == credits.status_code == 200
    assert summary.json is not None
    assert credits.json is not None
    assert summary.json["metered_balance"] == credits.json["metered_balance"]
    assert credits.json["metered_balance"]["is_metered_v2"] is True
    assert credits.json["metered_balance"]["exhausted_at"] == "2026-12-01T12:00:00+00:00"
    assert credits.json["metered_balance"]["period_end"] == "2027-01-01T00:00:00+00:00"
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


@pytest.mark.parametrize(
    "filters",
    [
        {"app_id": "invalid"},
        {"app_id": "00000000-0000-0000-0000-000000000000"},
        {"app_id": uuid4().hex},
        {"start_time": ""},
        {"end_time": "2026-12-01"},
        {"start_time": "2026-02-29T12:00:00Z"},
        {"end_time": "2026-12-01T12:00:00"},
        {"start_time": "2026-12-01T12:00:00+00:60"},
        {"start_time": CREATED_AT, "end_time": "2026-12-01T12:00:00+01:00"},
        {"start_time": "2026-12-01T12:00:00.000000001Z", "end_time": CREATED_AT},
        {"end_time": "2026-12-01T12:00:00.1234567890Z"},
        {"start_time": "2026-12-01T12:00:00.0000000001Z", "end_time": CREATED_AT},
    ],
)
def test_ledger_rejects_invalid_usage_filters(
    admitted_workspace: tuple[Flask, Account],
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    filters: dict[str, str],
) -> None:
    app, _ = admitted_workspace
    requests = billing_reply(
        httpx.Response(
            400, json={"code": 400, "reason": "HOSTED_CREDITS_INVALID_REQUEST", "message": "Invalid filters"}
        )
    )
    assert app.test_client().get(LEDGER_URL, query_string=filters).status_code == 400
    assert requests == []


def test_ledger_forwards_inclusive_bounds_and_requires_the_filtered_app(
    admitted_workspace: tuple[Flask, Account],
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
) -> None:
    app, _ = admitted_workspace
    app_id = str(uuid4())
    filters = {
        "start_time": "2026-12-01T20:00:00.0+08:00",
        "end_time": "2026-12-01T12:00:00.000000000Z",
        "app_id": app_id,
    }
    entry = {**_entry(), "app_id": app_id}
    requests = billing_reply(httpx.Response(200, json={"entries": [entry], "next_cursor": "", "has_more": False}))
    client = app.test_client()
    assert client.get(LEDGER_URL, query_string=filters).status_code == 200
    assert dict(requests[0].url.params) == {"tenant_id": TENANT, "limit": "20", **filters}
    assert client.get(LEDGER_URL, query_string={"app_id": str(uuid4())}).status_code == 502


def test_ledger_resolves_only_local_names_once_across_buckets(
    admitted_workspace: tuple[Flask, Account],
    sqlite_session: Session,
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
) -> None:
    app, _ = admitted_workspace
    local, foreign = str(uuid4()), str(uuid4())
    for app_id, tenant in [(local, TENANT), (foreign, OTHER_TENANT)]:
        sqlite_session.add(
            App(id=app_id, name=tenant, tenant_id=tenant, mode=AppMode.CHAT, enable_site=True, enable_api=True)
        )
    sqlite_session.commit()
    entries = [{**_entry(), "app_id": app_id} for app_id in [local, foreign, str(uuid4()), local]]
    entries.append(
        {**_entry(), "bucket": "trial", "entry_type": "grant", "invocation": None, "detail_meta": {"plan": "sandbox"}}
    )
    requests = billing_reply(httpx.Response(200, json={"entries": entries, "next_cursor": "", "has_more": False}))
    statements: list[str] = []

    def record_sql(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    engine = sqlite_session.get_bind()
    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        response = app.test_client().get(LEDGER_URL, query_string={"app_id": ""})
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert len([stmt for stmt in statements if "FROM apps" in stmt]) == 1
    assert dict(requests[0].url.params) == {"tenant_id": TENANT, "limit": "20"}
    assert response.json is not None
    rows = response.json["entries"]
    assert [row["app_name"] for row in rows] == [TENANT, None, None, TENANT, None]
    assert rows[0]["detail_meta"] == {}
    assert rows[-1]["detail_meta"] == {"plan": "sandbox"}


def test_app_selector_pages_all_workspace_modes_without_foreign_apps(
    admitted_workspace: tuple[Flask, Account], sqlite_session: Session, config_overrides: Callable[..., None]
) -> None:
    app, _ = admitted_workspace
    ids = sorted(str(uuid4()) for _ in range(3))
    for app_id, tenant, mode in [
        (ids[0], TENANT, AppMode.CHAT),
        (ids[1], OTHER_TENANT, AppMode.CHAT),
        (ids[2], TENANT, AppMode.AGENT),
    ]:
        sqlite_session.add(
            App(id=app_id, name=mode.value, tenant_id=tenant, mode=mode, enable_site=True, enable_api=True)
        )
    sqlite_session.add(
        Agent(tenant_id=TENANT, name="Public", scope=AgentScope.ROSTER, source=AgentSource.AGENT_APP, app_id=ids[2])
    )
    sqlite_session.commit()
    client = app.test_client()
    assert client.get(APPS_URL, query_string={"limit": 1, "tenant_id": OTHER_TENANT}).json == {
        "apps": {ids[0]: "chat"},
        "next_cursor": ids[0],
    }
    assert client.get(APPS_URL, query_string={"after": ids[0]}).json == {
        "apps": {ids[2]: "agent"},
        "next_cursor": None,
    }
    config_overrides(HOSTED_CREDITS_METERED_TENANT_IDS=OTHER_TENANT)
    assert client.get(APPS_URL).json == {"apps": {}, "next_cursor": None}


@pytest.mark.parametrize("status", [AgentStatus.ACTIVE, AgentStatus.ARCHIVED])
def test_app_selector_hides_workflow_backing_app_but_ledger_keeps_its_name(
    admitted_workspace: tuple[Flask, Account],
    sqlite_session: Session,
    billing_reply: Callable[[httpx.Response], list[httpx.Request]],
    status: AgentStatus,
) -> None:
    app, _ = admitted_workspace
    hidden_id, workflow_id = sorted([str(uuid4()), str(uuid4())])
    sqlite_session.add_all(
        [
            App(
                id=hidden_id, name="Runtime", tenant_id=TENANT, mode=AppMode.AGENT, enable_site=False, enable_api=False
            ),
            App(
                id=workflow_id,
                name="Workflow",
                tenant_id=TENANT,
                mode=AppMode.WORKFLOW,
                enable_site=True,
                enable_api=True,
            ),
            Agent(
                tenant_id=TENANT,
                name="Local agent",
                scope=AgentScope.WORKFLOW_ONLY,
                source=AgentSource.WORKFLOW,
                status=status,
                app_id=workflow_id,
                backing_app_id=hidden_id,
            ),
        ]
    )
    sqlite_session.commit()
    client = app.test_client()
    assert client.get(APPS_URL, query_string={"limit": 1}).json == {
        "apps": {workflow_id: "Workflow"},
        "next_cursor": None,
    }
    entry = {**_entry(), "app_id": hidden_id}
    billing_reply(httpx.Response(200, json={"entries": [entry], "next_cursor": "", "has_more": False}))
    response = client.get(LEDGER_URL)
    assert response.json is not None
    assert response.json["entries"][0]["app_name"] == "Runtime"
