import re
from datetime import datetime
from typing import Literal, Self, assert_never
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, Field, field_serializer, model_validator
from werkzeug.exceptions import BadRequest

from controllers.common.rbac import RBACCheck, RBACPermission, Workspace
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.billing.error import (
    AnnualDiscountActiveError,
    AnnualDiscountActiveErrorResponse,
    BillingOperationFailedError,
    BillingOperationFailedErrorResponse,
    BillingUnavailableError,
    BillingUnavailableErrorResponse,
    BillingUnprocessableEntityErrorResponse,
    to_billing_request_error,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from models.account import TenantAccountRole
from services.billing_client import billing
from services.credit_pool_service import CreditPoolService
from services.errors.billing import BillingUpstreamError, UnknownErrorReason
from services.feature_service import FeatureService

_BILLING_PORTAL_ALLOWED_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN})
_LEDGER_DETAIL_KEYS = frozenset(
    {
        "source",
        "reason",
        "from_period_start",
        "from_period_end",
        "from_cycle_id",
        "legacy_limit",
        "legacy_used",
        "legacy_remaining",
        "plan",
    }
)
_BILLING_PLAN_MANAGE_CHECKS = (RBACCheck(RBACPermission.BILLING_MANAGE, Workspace()),)
_BILLING_PORTAL_MANAGE_CHECKS = (RBACCheck(RBACPermission.BILLING_SUBSCRIPTION_MANAGE, Workspace()),)


class SubscriptionQuery(BaseModel):
    plan: Literal[CloudPlan.PROFESSIONAL, CloudPlan.TEAM] = Field(..., description="Subscription plan")
    interval: Literal["month", "year"] = Field(..., description="Billing interval")


class BillingInvoiceResponse(ResponseModel):
    url: str


class BillingSubscriptionResponse(ResponseModel):
    url: str


def _ledger_time(value: str) -> tuple[datetime, str]:
    """Validate a zoned RFC3339 bound or raise 400. Preserve sub-microsecond ordering for Billing."""
    match = re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.([0-9]{1,9}))?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    )
    if match:
        try:
            return datetime.fromisoformat(value), (match[1] or "")[6:9].ljust(3, "0")
        except ValueError:
            pass
    raise BadRequest("Expected an RFC3339 timestamp with a timezone.")


class HostedCreditsLedgerQuery(BaseModel):
    bucket: billing.HostedCreditsBucket | None = None
    entry_type: billing.HostedCreditsLedgerEntryType | None = None
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = None
    app_id: str | None = Field(default=None, description="Nonzero application UUID, omit for all apps")
    start_time: str | None = Field(default=None, description="Inclusive RFC3339 start time")
    end_time: str | None = Field(default=None, description="Inclusive RFC3339 end time")

    @model_validator(mode="after")
    def validate_filters(self) -> Self:
        """Reject invalid filters before upstream I/O and normalize an empty app selector to all apps."""
        if self.app_id:
            try:
                app_id = UUID(self.app_id)
            except ValueError as error:
                raise BadRequest("Invalid app_id.") from error
            if not app_id.int or str(app_id) != self.app_id.lower():
                raise BadRequest("Expected a nonzero, hyphenated app UUID.")
            self.app_id = str(app_id)
        else:
            self.app_id = None
        start = _ledger_time(self.start_time) if self.start_time is not None else None
        end = _ledger_time(self.end_time) if self.end_time is not None else None
        if start and end and start > end:
            raise BadRequest("start_time must not be after end_time.")
        return self


class HostedCreditsAppQuery(BaseModel):
    after: UUID | None = None
    limit: int = Field(default=100, ge=1, le=100)


class HostedCreditsAppsResponse(ResponseModel):
    apps: dict[str, str]
    next_cursor: str | None


class HostedCreditsLedgerEntryResponse(billing.HostedCreditsLedgerEntry, ResponseModel):
    """Only an app in the admitted workspace can contribute a name."""

    app_name: str | None = None

    @field_serializer("detail_meta")
    def serialize_detail_meta(self, metadata: dict[str, str]) -> dict[str, str]:
        """Expose only nonblank display fields from Billing. Invocation metadata is caller-controlled."""
        if self.entry_type == billing.HostedCreditsLedgerEntryType.INVOCATION_COMMIT:
            return {}
        return {key: value for key, value in metadata.items() if key in _LEDGER_DETAIL_KEYS and value.strip()}


class HostedCreditsLedgerResponse(ResponseModel):
    """A page of ledger entries with exact amounts and an opaque pagination cursor."""

    entries: list[HostedCreditsLedgerEntryResponse]
    next_cursor: str
    has_more: bool


register_schema_models(console_ns, SubscriptionQuery, HostedCreditsLedgerQuery, HostedCreditsAppQuery)
register_response_schema_models(
    console_ns,
    AnnualDiscountActiveErrorResponse,
    BillingOperationFailedErrorResponse,
    BillingUnprocessableEntityErrorResponse,
    BillingUnavailableErrorResponse,
    BillingInvoiceResponse,
    BillingSubscriptionResponse,
    HostedCreditsLedgerResponse,
    HostedCreditsAppsResponse,
)


def _subscription_portal_error(error: billing.BillingSubscriptionUpstreamError) -> BaseHTTPException:
    match error.reason:
        case "ANNUAL_DISCOUNT_ACTIVE":
            return AnnualDiscountActiveError()
        case (
            ""
            | "CODEC"
            | "VALIDATOR"
            | "UNKNOWN"
            | "INVALID_SECRET_KEY"
            | "REQUEST_IN_PROGRESS"
            | "MISSING_TENANT_ID"
            | "INVALID_TENANT_ID"
            | "MISSING_ACCOUNT_ID"
            | "INVALID_ACCOUNT_ID"
            | "MISSING_PREFILLED_EMAIL"
            | "INVALID_PAYMENT_LINK_REQUEST"
            | "MISSING_PLAN"
            | "MISSING_INTERVAL"
            | "INVALID_PLAN_INTERVAL"
            | "CREATE_SUBSCRIPTION_PAYMENT_LINK_FAILED"
            | "INVALID_KNOWLEDGE_RATE_LIMIT_REQUEST"
            | "TENANT_IDS_COUNT_TOO_LARGE"
            | "DOCUMENT_USAGE_UNAVAILABLE"
        ):
            return to_billing_request_error(error)
        case UnknownErrorReason() | None:
            return to_billing_request_error(error)
        case unreachable:
            assert_never(unreachable)


def _invoice_portal_error(error: billing.BillingInvoiceUpstreamError) -> BaseHTTPException:
    match error.reason:
        case (
            ""
            | "CODEC"
            | "VALIDATOR"
            | "UNKNOWN"
            | "INVALID_SECRET_KEY"
            | "REQUEST_IN_PROGRESS"
            | "MISSING_TENANT_ID"
            | "INVALID_TENANT_ID"
            | "MISSING_ACCOUNT_ID"
            | "INVALID_ACCOUNT_ID"
            | "MISSING_PREFILLED_EMAIL"
            | "INVALID_INVOICE_REQUEST"
            | "CREATE_INVOICE_PORTAL_FAILED"
        ):
            return to_billing_request_error(error)
        case UnknownErrorReason() | None:
            return to_billing_request_error(error)
        case unreachable:
            assert_never(unreachable)


@console_ns.route("/billing/subscription")
class Subscription(Resource):
    @error_responses(AnnualDiscountActiveError, BillingOperationFailedError, BillingUnavailableError)
    @console_ns.response(409, "Active discount", console_ns.models[AnnualDiscountActiveErrorResponse.__name__])
    @console_ns.doc(params=query_params_from_model(SubscriptionQuery))
    @console_ns.response(200, "Success", console_ns.models[BillingSubscriptionResponse.__name__])
    @console_ns.response(403, "Forbidden")
    @console_ns.response(
        422,
        "Invalid subscription query",
        console_ns.models[BillingUnprocessableEntityErrorResponse.__name__],
    )
    @console_ns.response(
        502,
        "Billing operation failed",
        console_ns.models[BillingOperationFailedErrorResponse.__name__],
    )
    @console_ns.response(
        503,
        "Billing unavailable",
        console_ns.models[BillingUnavailableErrorResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        allowed_roles=_BILLING_PORTAL_ALLOWED_ROLES,
        rbac_checks=_BILLING_PLAN_MANAGE_CHECKS,
    )
    @model_validate(SubscriptionQuery)
    def get(self, req_data: SubscriptionQuery, request_context: RequestContext):
        try:
            data = application_services().billing_portal.get_subscription(
                request_context,
                plan=req_data.plan,
                interval=req_data.interval,
            )
        except billing.BillingSubscriptionUpstreamError as error:
            raise _subscription_portal_error(error) from error
        return dump_response(BillingSubscriptionResponse, data)


@console_ns.route("/billing/invoices")
class Invoices(Resource):
    @error_responses(BillingOperationFailedError, BillingUnavailableError)
    @console_ns.response(200, "Success", console_ns.models[BillingInvoiceResponse.__name__])
    @console_ns.response(403, "Forbidden")
    @console_ns.response(
        502,
        "Billing operation failed",
        console_ns.models[BillingOperationFailedErrorResponse.__name__],
    )
    @console_ns.response(
        503,
        "Billing unavailable",
        console_ns.models[BillingUnavailableErrorResponse.__name__],
    )
    @console_account_admission(
        editions=frozenset({DeploymentEdition.CLOUD}),
        allowed_roles=_BILLING_PORTAL_ALLOWED_ROLES,
        rbac_checks=_BILLING_PORTAL_MANAGE_CHECKS,
    )
    def get(self, request_context: RequestContext):
        try:
            data = application_services().billing_portal.get_invoices(request_context)
        except billing.BillingInvoiceUpstreamError as error:
            raise _invoice_portal_error(error) from error
        return dump_response(BillingInvoiceResponse, data)


@console_ns.route("/workspaces/current/hosted-credits/apps")
class HostedCreditsAppsApi(Resource):
    @console_ns.doc(params=query_params_from_model(HostedCreditsAppQuery))
    @console_ns.response(200, "Success", console_ns.models[HostedCreditsAppsResponse.__name__])
    @console_account_admission(allowed_roles=_BILLING_PORTAL_ALLOWED_ROLES)
    @model_validate(HostedCreditsAppQuery)
    def get(self, args: HostedCreditsAppQuery, context: RequestContext):
        """List only IDs and names for admitted metered readers, returning an empty page outside rollout."""
        if not FeatureService.can_read_metered_hosted_credits(context.active_workspace_id):
            return dump_response(HostedCreditsAppsResponse, {"apps": {}, "next_cursor": None})
        apps, cursor = application_services().apps.console.ledger_app_page(
            context, str(args.after) if args.after else None, args.limit
        )
        return dump_response(HostedCreditsAppsResponse, {"apps": apps, "next_cursor": cursor})


@console_ns.route("/workspaces/current/hosted-credits/ledger")
class HostedCreditsLedgerApi(Resource):
    @error_responses(BillingOperationFailedError, BillingUnavailableError)
    @console_ns.doc(params=query_params_from_model(HostedCreditsLedgerQuery))
    @console_ns.response(200, "Success", console_ns.models[HostedCreditsLedgerResponse.__name__])
    @console_account_admission(allowed_roles=_BILLING_PORTAL_ALLOWED_ROLES)
    @model_validate(HostedCreditsLedgerQuery)
    def get(self, args: HostedCreditsLedgerQuery, context: RequestContext):
        """List metered ledger entries for the admitted workspace without changing its wallet."""
        try:
            page = CreditPoolService.list_metered_ledger(
                tenant_id=context.active_workspace_id,
                bucket=args.bucket,
                entry_type=args.entry_type,
                limit=args.limit,
                cursor=args.cursor,
                app_id=args.app_id,
                start_time=args.start_time,
                end_time=args.end_time,
            )
        except BillingUpstreamError as error:
            raise to_billing_request_error(error) from error
        app_ids = {entry.app_id for entry in page.entries if entry.app_id}
        names = application_services().apps.console.ledger_app_names(context, app_ids)
        response = HostedCreditsLedgerResponse.model_validate(page)
        for entry in response.entries:
            entry.app_name = names.get(entry.app_id) if entry.app_id else None
        return dump_response(HostedCreditsLedgerResponse, response)
