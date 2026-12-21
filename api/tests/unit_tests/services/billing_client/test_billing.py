import httpx
import pytest
from pydantic import ValidationError

from services.billing_client import billing
from services.billing_service import BillingService
from services.errors.billing import BillingUpstreamInvalidResponseError
from tests.unit_tests.services.billing_client.conftest import RespondWith


def test_response_coerces_int64_strings_and_ignores_unknown_fields(respond_with: RespondWith) -> None:
    requests = respond_with(
        httpx.Response(
            200,
            json={
                "available": "9007199254740993",
                "reserved": 0,
                "quota": "5",
                "usage": 1,
                "exhausted_at": "0",
                "added_later": True,
            },
        )
    )

    balance = billing.quota_get_balance(tenant_id="t1", feature_key="api_rate_limit", bucket="")

    assert balance.available == 9007199254740993
    assert balance.quota == 5
    assert str(requests[0].url) == "http://quota/v1/quota/balance?tenant_id=t1&feature_key=api_rate_limit&bucket="
    assert requests[0].headers["Billing-Api-Secret-Key"] == "secret"


def test_hosted_credit_balance_uses_quota_url_and_preserves_signed_int64(respond_with: RespondWith) -> None:
    payload = {
        "cycle_id": "cycle",
        "tenant_id": "tenant",
        "bucket": "paid",
        "unit_version": "v2_micro_1e6",
        "grant_amount": "9007199254740993",
        "carried_debt_in": "0",
        "debt_offset_amount": "0",
        "effective_quota": "9007199254740993",
        "carried_debt_out": "0",
        "settled_usage": "9007199254740994",
        "is_unlimited": False,
        "status": "active",
        "period_start": "2026-12-01T00:00:00Z",
        "reset_key": "december",
        "source_type": "test_grant",
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "signed_balance": "-1",
        "display_signed_credits": "-0.000001",
        "in_flight_reserved": "0",
        "available_for_reserve": "0",
        "display_reserved_credits": "0.000000",
        "display_available_credits": "0.000000",
    }
    requests = respond_with(httpx.Response(200, json=payload))
    balance = BillingService.get_hosted_credits_balance(tenant_id="tenant", bucket="paid")
    assert balance.signed_balance == -1
    assert balance.grant_amount == 9007199254740993
    assert balance.period_end is None
    assert str(requests[0].url) == "http://quota/v1/hosted-credits/balance?tenant_id=tenant&bucket=paid"
    payload.pop("signed_balance")
    respond_with(httpx.Response(200, json=payload))
    with pytest.raises(billing.BillingHostedCreditsUpstreamInvalidResponseError):
        BillingService.get_hosted_credits_balance(tenant_id="tenant", bucket="paid")


@pytest.mark.parametrize("invalid", [True, 1.5, "1.5", "1e2", str(2**63)])
def test_hosted_credit_int64_rejects_inexact_or_overflow_values(invalid: object) -> None:
    with pytest.raises(ValidationError, match="est_input_tokens"):
        billing.PrepareHostedModelInvocationReq.model_validate(
            {
                "tenant_id": "tenant",
                "invocation_id": "invocation",
                "bucket": "trial",
                "provider": "langgenius/openai/openai",
                "model_name": "gpt-4o-mini",
                "est_input_tokens": invalid,
                "output_token_cap": "16384",
                "meta": {},
            }
        )


def test_incomplete_app_runs_is_not_treated_as_unconfigured(respond_with: RespondWith) -> None:
    """Only an absent or null App Runs quota is unknown; a partial object is an invalid Billing reply."""
    quota = {"usage": "0", "limit": "1", "reset_date": "-1"}
    payload = {"trigger_event": quota, "api_rate_limit": quota, "app_runs": {"limit": "0"}}
    respond_with(httpx.Response(200, json=payload))

    with pytest.raises(billing.BillingQuotaUpstreamInvalidResponseError):
        billing.quota_get_quota_info(tenant_id="t1")


def test_request_body_is_serialized_from_the_model(respond_with: RespondWith) -> None:
    requests = respond_with(httpx.Response(200, json={"reservation_id": "r1", "available": "1", "reserved": "1"}))
    body = billing.QuotaReserveReq(
        tenant_id="t1", feature_key="trigger_event", request_id="req", amount=2, meta={}, bucket=""
    )

    billing.quota_reserve(body=body)

    assert requests[0].method == "POST"
    assert str(requests[0].url) == "http://quota/v1/quota/reserve"
    assert body.model_validate_json(requests[0].content) == body


def test_missing_required_balance_field_is_an_invalid_response(respond_with: RespondWith) -> None:
    respond_with(httpx.Response(200, json={"available": "1"}))

    with pytest.raises(BillingUpstreamInvalidResponseError):
        billing.quota_get_balance(tenant_id="t1", feature_key="api_rate_limit", bucket="")


def test_invalid_reservation_id_is_rejected_before_business_decisions(respond_with: RespondWith) -> None:
    respond_with(httpx.Response(200, json={"reservation_id": 123, "available": 99, "reserved": 1}))
    body = billing.QuotaReserveReq(
        tenant_id="t1", feature_key="trigger_event", request_id="req", amount=1, meta={}, bucket=""
    )

    with pytest.raises(BillingUpstreamInvalidResponseError):
        billing.quota_reserve(body=body)


def test_omitted_optional_field_parses_as_none(respond_with: RespondWith) -> None:
    respond_with(httpx.Response(200, json={"size": 1.25, "limit": "50"}))

    quota = billing.subscription_get_subscription_vector_space(tenant_id="t1", bypass_cache=False)

    assert quota.size == 1.25
    assert quota.limit == 50
    assert quota.usage_unknown is None
