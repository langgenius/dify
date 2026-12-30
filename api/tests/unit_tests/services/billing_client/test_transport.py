import inspect
import logging
from collections.abc import Callable
from typing import TypeAliasType, assert_type, get_args

import httpx
import pytest
import tenacity

from services.billing_client import billing, saas, transport
from services.errors.billing import (
    BillingUpstreamError,
    BillingUpstreamInvalidResponseError,
    BillingUpstreamUnavailableError,
    UnknownErrorReason,
    UpstreamErrorBody,
)
from tests.unit_tests.services.billing_client.conftest import RespondWith


class _VirtualClock:
    """Advance tenacity's clock instead of sleeping, keeping the production retry policy."""

    def __init__(self) -> None:
        self.elapsed = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.elapsed

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.elapsed += seconds


def _list_groups() -> saas.ListNetworkAccessGroupsReply:
    """Use the configured test transport and return the groups or propagate the network access error."""
    return saas.network_access_policy_list_network_access_groups(tenant_id="t", actor_account_id="a")


def _release_quota() -> billing.QuotaReleaseReply:
    """Release a sample reservation through the test transport and propagate any quota error."""
    return billing.quota_release(
        body=billing.QuotaReleaseReq(tenant_id="t", feature_key="app_runs", reservation_id="r", bucket="")
    )


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, BillingUpstreamInvalidResponseError),
        (408, BillingUpstreamUnavailableError),
        (429, BillingUpstreamUnavailableError),
        (503, BillingUpstreamUnavailableError),
    ],
)
def test_non_ok_status_maps_to_upstream_errors(respond_with: RespondWith, status: int, error: type[Exception]) -> None:
    respond_with(
        httpx.Response(status, json={"code": status, "reason": "NETWORK_ACCESS_VERSION_CONFLICT", "message": "over"})
    )

    with pytest.raises(error) as exc_info:
        _list_groups()

    assert isinstance(exc_info.value, BillingUpstreamError)
    assert exc_info.value.status_code == status
    assert exc_info.value.body == UpstreamErrorBody(code=status, message="over")
    assert isinstance(exc_info.value, saas.SaasNetworkAccessPolicyUpstreamError)
    assert exc_info.value.reason == "NETWORK_ACCESS_VERSION_CONFLICT"


@pytest.mark.parametrize(
    ("content", "body", "reason"),
    [
        (b"upstream crashed", None, None),
        (b"[]", None, None),
        (
            b'{"code": "x", "reason": "NETWORK_ACCESS_GROUP_NAME_CONFLICT", "metadata": {"k": 1}}',
            UpstreamErrorBody(),
            "NETWORK_ACCESS_GROUP_NAME_CONFLICT",
        ),
        (b'{"code": 409, "reason": 409, "message": "taken"}', UpstreamErrorBody(code=409, message="taken"), None),
        (b'{"code": 409, "message": "taken"}', UpstreamErrorBody(code=409, message="taken"), None),
        (b'{"reason": ""}', UpstreamErrorBody(), ""),
    ],
)
def test_error_body_keeps_well_typed_fields(
    respond_with: RespondWith, content: bytes, body: UpstreamErrorBody | None, reason: str | None
) -> None:
    respond_with(httpx.Response(409, content=content))

    with pytest.raises(saas.SaasNetworkAccessPolicyUpstreamInvalidResponseError) as exc_info:
        _list_groups()

    assert exc_info.value.body == body
    assert exc_info.value.reason == reason


@pytest.mark.parametrize(
    ("status", "error"), [(409, BillingUpstreamInvalidResponseError), (503, BillingUpstreamUnavailableError)]
)
def test_unknown_reason_is_kept_apart_and_reported(
    respond_with: RespondWith, caplog: pytest.LogCaptureFixture, status: int, error: type[Exception]
) -> None:
    respond_with(httpx.Response(status, json={"code": status, "reason": "SHIPPED_LATER", "message": "new"}))

    with caplog.at_level(logging.ERROR, logger=transport.__name__), pytest.raises(error) as exc_info:
        _list_groups()

    assert isinstance(exc_info.value, saas.SaasNetworkAccessPolicyUpstreamError)
    assert exc_info.value.reason == UnknownErrorReason("SHIPPED_LATER")
    assert exc_info.value.body == UpstreamErrorBody(code=status, message="new")
    [record] = caplog.records
    assert record.levelno == logging.ERROR
    assert (
        record.getMessage()
        == "Unknown network_access error reason SHIPPED_LATER from GET /tenants/{tenant_id}/network-access-groups: "
        "regenerate the billing client, or the billing service returned a reason outside this service's declared set"
    )


def test_unknown_reason_is_logged_without_foreign_characters(
    respond_with: RespondWith, caplog: pytest.LogCaptureFixture
) -> None:
    reason = "SHIPPED_LATER\nERROR forged entry <script>" + "X" * 100
    respond_with(httpx.Response(409, json={"code": 409, "reason": reason}))

    with (
        caplog.at_level(logging.ERROR, logger=transport.__name__),
        pytest.raises(saas.SaasNetworkAccessPolicyUpstreamError) as exc_info,
    ):
        _list_groups()

    assert exc_info.value.reason == UnknownErrorReason(reason)
    [record] = caplog.records
    logged = record.getMessage().removeprefix("Unknown network_access error reason ").partition(" ")[0]
    assert logged == ("SHIPPED_LATERERROR" + "X" * 100)[:64]


@pytest.mark.parametrize(
    ("call", "own", "others"),
    [
        (
            lambda: billing.subscription_get_subscription_info(tenant_id="t", exclude_vector_space=False),
            billing.BillingSubscriptionUpstreamUnavailableError,
            (billing.BillingQuotaUpstreamError, saas.AccountUpstreamError),
        ),
        (
            lambda: billing.quota_get_quota_info(tenant_id="t"),
            billing.BillingQuotaUpstreamUnavailableError,
            (billing.BillingSubscriptionUpstreamError, saas.AccountUpstreamError),
        ),
        (
            lambda: saas.account_check_account_in_freeze(email="a@example.com"),
            saas.AccountUpstreamUnavailableError,
            (saas.SaasNetworkAccessPolicyUpstreamError, billing.BillingSubscriptionUpstreamError),
        ),
    ],
)
def test_generated_operation_raises_its_own_service_errors(
    respond_with: RespondWith,
    call: Callable[[], object],
    own: type[BillingUpstreamError],
    others: tuple[type[BillingUpstreamError], ...],
) -> None:
    respond_with(httpx.Response(503, json={"code": 503, "reason": ""}))

    with pytest.raises(BillingUpstreamUnavailableError) as exc_info:
        call()

    assert type(exc_info.value) is own
    assert not isinstance(exc_info.value, others)


def test_reason_from_another_service_is_unknown(respond_with: RespondWith) -> None:
    respond_with(httpx.Response(409, json={"code": 409, "reason": "COMPLIANCE_DOCUMENT_NOT_FOUND"}))

    with pytest.raises(billing.BillingEducationUpstreamInvalidResponseError) as exc_info:
        billing.education_get_education_identity_status(account_id="a")

    assert exc_info.value.reason == UnknownErrorReason("COMPLIANCE_DOCUMENT_NOT_FOUND")


def test_service_errors_type_their_own_reason() -> None:
    def read(
        network_access: saas.SaasNetworkAccessPolicyUpstreamError, education: billing.BillingEducationUpstreamError
    ) -> None:
        assert_type(network_access.reason, saas.SaasNetworkAccessPolicyErrorReason | UnknownErrorReason | None)
        assert_type(education.reason, billing.BillingEducationErrorReason | UnknownErrorReason | None)

    read(
        saas.SaasNetworkAccessPolicyUpstreamUnavailableError(reason="APP_NOT_FOUND"),
        billing.BillingEducationUpstreamInvalidResponseError(reason="EDUCATION_VERIFY_FAILED"),
    )
    read(
        saas.SaasNetworkAccessPolicyUpstreamError(),
        billing.BillingComplianceUpstreamError(),  # pyrefly: ignore[bad-argument-type]
    )
    billing.BillingEducationUpstreamError(reason="COMPLIANCE_DOCUMENT_NOT_FOUND")  # pyrefly: ignore[bad-argument-type]
    assert not hasattr(BillingUpstreamError(), "reason")


def test_transport_branches_on_no_specific_reason() -> None:
    source = inspect.getsource(transport)
    reason_types = [
        value
        for module in (billing, saas)
        for name, value in vars(module).items()
        if name.endswith("ErrorReason") and isinstance(value, TypeAliasType)
    ]
    reasons = {reason for reason_type in reason_types for reason in get_args(reason_type.__value__)}

    assert len(reason_types) == 10
    assert [reason for reason in reasons if reason and reason in source] == []


def test_unreachable_upstream_has_no_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr("services.billing_client.transport._send.retry.stop", tenacity.stop_after_attempt(1))
    monkeypatch.setattr(transport, "_http_client", httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(BillingUpstreamUnavailableError) as exc_info:
        _list_groups()

    assert exc_info.value.status_code is None
    assert exc_info.value.body is None


def test_request_error_is_retried_then_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        raise httpx.ConnectError("connection refused", request=request)

    clock = _VirtualClock()
    # Replace tenacity's module reference, not the process-wide time module.
    monkeypatch.setattr(tenacity, "time", clock)
    monkeypatch.setattr("services.billing_client.transport._send.retry.sleep", clock.sleep)
    monkeypatch.setattr(transport, "_http_client", httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(BillingUpstreamUnavailableError):
        _list_groups()

    # The next two-second wait would reach the ten-second stop boundary.
    assert len(attempts) == 5
    assert clock.sleeps == [2, 2, 2, 2]


@pytest.mark.parametrize(
    ("call", "payload", "quota_url", "expected"),
    [
        (
            lambda: billing.invoice_get_invoices(prefilled_email="a", tenant_id="t"),
            {"url": "invoice"},
            "http://quota/v1",
            "http://billing/v1/invoices?prefilled_email=a&tenant_id=t",
        ),
        (
            lambda: saas.account_check_account_in_freeze(email="a"),
            {"data": False, "freezeType": ""},
            "http://quota/v1",
            "http://billing/v1/account/in-freeze?email=a",
        ),
        (
            _release_quota,
            {"available": 1, "reserved": 0, "released": 1},
            "http://quota/v1",
            "http://quota/v1/quota/release",
        ),
        (
            _release_quota,
            {"available": 1, "reserved": 0, "released": 1},
            "",
            "http://billing/v1/quota/release",
        ),
    ],
)
def test_upstream_selects_base_url(
    config_overrides: Callable[..., None],
    respond_with: RespondWith,
    call: Callable[[], transport.BillingModel],
    payload: dict[str, object],
    quota_url: str,
    expected: str,
) -> None:
    config_overrides(BILLING_QUOTA_API_URL=quota_url)
    requests = respond_with(httpx.Response(200, json=payload))

    assert call().model_dump(by_alias=True) == payload
    assert str(requests[0].url) == expected


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("http://network-access/v1/", "http://network-access/v1/tenants/t/network-access-groups?actorAccountId=a"),
        ("", "http://billing/v1/tenants/t/network-access-groups?actorAccountId=a"),
    ],
)
def test_network_access_upstream_falls_back_to_billing_url(
    respond_with: RespondWith, config_overrides: Callable[..., None], configured: str, expected: str
) -> None:
    config_overrides(NETWORK_ACCESS_API_URL=configured)
    requests = respond_with(httpx.Response(200, json={"tenantId": "t", "entitled": True, "groups": []}))

    assert _list_groups().entitled is True

    assert str(requests[0].url) == expected


def test_invalid_body_is_reported_and_kept_raw_while_observed(
    respond_with: RespondWith, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # This operation is now enforced in production. Exercise its observation phase here.
    monkeypatch.setattr(
        transport, "ENFORCED_RESPONSE_PATHS", transport.ENFORCED_RESPONSE_PATHS - {"/subscription/info"}
    )
    respond_with(
        httpx.Response(
            200,
            json={
                "enabled": True,
                "subscription": {"plan": "enterprise", "interval": "month", "education": "yes"},
                "members": {"size": "3", "limit": 5},
                "vector_space": None,
                "next_credit_reset_date": "1767225600",
            },
        )
    )

    with caplog.at_level(logging.ERROR, logger=transport.__name__):
        info = billing.subscription_get_subscription_info(tenant_id="t", exclude_vector_space=False)

    assert "GET /subscription/info" in caplog.text
    assert caplog.records[0].exc_info is not None
    assert info.subscription is not None
    assert info.subscription.plan == "enterprise"
    assert info.subscription.interval == "month"
    assert info.subscription.education is True
    assert info.subscription.paid_period_end is None
    assert info.members == billing.SubscriptionQuota(size=3, limit=5)
    assert info.vector_space is None
    assert info.next_credit_reset_date == 1767225600
    assert info.apps is None


@pytest.mark.parametrize(
    "call",
    [
        lambda: billing.subscription_get_subscription_info(tenant_id="t", exclude_vector_space=False),
        lambda: billing.subscription_get_subscription_vector_space(tenant_id="t", bypass_cache=False),
        lambda: billing.subscription_get_knowledge_rate_limit(tenant_id="t"),
        lambda: billing.subscription_get_subscription_payment_link(
            plan="team", interval="month", prefilled_email="a", tenant_id="t"
        ),
        billing.subscription_list_subscription_cleanup_whitelist,
        lambda: billing.model_provider_get_model_provider_payment_link(
            provider_name="p", tenant_id="t", account_id="a", prefilled_email="a"
        ),
        lambda: billing.invoice_get_invoices(prefilled_email="a", tenant_id="t"),
    ],
    ids=[
        "subscription-info",
        "vector-space",
        "knowledge-rate-limit",
        "subscription-payment-link",
        "cleanup-whitelist",
        "model-provider-payment-link",
        "invoices",
    ],
)
def test_migrated_reads_reject_missing_required_fields(respond_with: RespondWith, call: Callable[[], object]) -> None:
    respond_with(httpx.Response(200, json={}))

    with pytest.raises(BillingUpstreamInvalidResponseError):
        call()


@pytest.mark.parametrize(
    "call",
    [
        lambda: billing.quota_get_quota_info(tenant_id="t"),
        lambda: billing.quota_reserve(
            body=billing.QuotaReserveReq(
                tenant_id="t", feature_key="app_runs", request_id="q", amount=1, meta={}, bucket=""
            )
        ),
        lambda: billing.quota_commit(
            body=billing.QuotaCommitReq(
                tenant_id="t", feature_key="app_runs", reservation_id="r", actual_amount=1, meta={}, bucket=""
            )
        ),
        _release_quota,
        lambda: billing.quota_get_balance(tenant_id="t", feature_key="app_runs", bucket=""),
        lambda: billing.quota_consume_capped(
            body=billing.QuotaConsumeCappedReq(
                tenant_id="t", feature_key="app_runs", request_id="q", amount=1, meta={}, bucket=""
            )
        ),
    ],
    ids=["info", "reserve", "commit", "release", "balance", "consume-capped"],
)
def test_quota_responses_reject_missing_required_fields(respond_with: RespondWith, call: Callable[[], object]) -> None:
    respond_with(httpx.Response(200, json={}))

    with pytest.raises(BillingUpstreamInvalidResponseError):
        call()


def test_invalid_body_is_an_invalid_response_once_enforced(respond_with: RespondWith) -> None:
    respond_with(httpx.Response(200, json={"tenantId": "t", "entitled": "maybe", "groups": []}))

    with pytest.raises(BillingUpstreamInvalidResponseError):
        _list_groups()


@pytest.mark.parametrize("content", [b"not json", b"[]"])
def test_non_object_body_is_an_invalid_response(respond_with: RespondWith, content: bytes) -> None:
    respond_with(httpx.Response(200, content=content))

    with pytest.raises(BillingUpstreamInvalidResponseError):
        saas.account_check_account_in_freeze(email="a")


def test_pooled_billing_client_carries_bounded_timeout() -> None:
    """Regression for #39874: a stalled billing proxy must fail fast instead of pinning a worker."""
    assert transport._http_client.timeout.read == 30.0
    assert transport._http_client.timeout.connect == 5.0
