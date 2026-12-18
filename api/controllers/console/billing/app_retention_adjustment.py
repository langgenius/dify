"""Console endpoints for owner-only one-time workspace App & Roster Agent retention adjustment."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import assert_never
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, Field, computed_field, field_validator
from werkzeug.exceptions import NotFound

from controllers.common.schema import (
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.billing.error import (
    BillingOperationFailedError,
    BillingOperationFailedErrorResponse,
    BillingUnavailableError,
    BillingUnavailableErrorResponse,
    to_billing_request_error,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from domain.app_quota import ResourceKind
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.app_fields import Tag
from fields.base import ResponseModel
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import build_icon_url, dump_response
from machinery.context import RequestContext
from services.app_retention_adjustment_service import AppRetentionAdjustmentFeatureDisabledError
from services.billing_client import billing
from services.errors.billing import UnknownErrorReason
from services.feature_service import FeatureService

_WORKSPACE_OWNER_ROLES = frozenset({TenantAccountRole.OWNER})


class AppRetentionViewStatus(StrEnum):
    OPEN = "open"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"


class AppRetentionPhase(StrEnum):
    POST_DOWNGRADE = "post_downgrade"
    PRE_RENEWAL = "pre_renewal"


class AppRetentionAdjustmentForbiddenHTTPError(BaseHTTPException):
    error_code = "app_retention_selection_forbidden"
    description = "Only the workspace owner can perform this action."
    code = HTTPStatus.FORBIDDEN


class AppRetentionAdjustmentStaleHTTPError(BaseHTTPException):
    error_code = "app_retention_adjustment_stale"
    description = "This retention adjustment is no longer current. Refresh and try again."
    code = HTTPStatus.CONFLICT


class AppRetentionAdjustmentAlreadyConfirmedHTTPError(BaseHTTPException):
    error_code = "app_retention_adjustment_already_confirmed"
    description = "This workspace has already confirmed its retention selection for the current plan change."
    code = HTTPStatus.CONFLICT


class AppRetentionAdjustmentExpiredHTTPError(BaseHTTPException):
    error_code = "app_retention_adjustment_expired"
    description = "The seven-day retention adjustment window has expired."
    code = HTTPStatus.CONFLICT


class AppRetentionAdjustmentUnavailableHTTPError(BaseHTTPException):
    error_code = "app_retention_adjustment_unavailable"
    description = "Retention adjustment is not available because there are no quota-disabled resources."
    code = HTTPStatus.CONFLICT


class AppRetentionSelectionInvalidHTTPError(BaseHTTPException):
    error_code = "app_retention_selection_invalid"
    description = "The submitted retention selection contains invalid, duplicate, or out-of-scope resources."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AppRetentionSelectionLimitExceededHTTPError(BaseHTTPException):
    error_code = "app_retention_selection_limit_exceeded"
    description = "The submitted retention selection exceeds the current workspace app limit."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class ConfirmAppRetentionAdjustmentPayload(BaseModel):
    adjustment_id: UUID = Field(..., description="Opaque identifier for the current retention adjustment window")
    app_ids: list[UUID] = Field(default_factory=list, description="Ordinary App IDs to keep normal")
    agent_ids: list[UUID] = Field(default_factory=list, description="Native Roster Agent IDs to keep active")


class AppRetentionCandidateResponse(ResponseModel):
    kind: ResourceKind
    id: str
    name: str
    mode: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    status: str
    enabled: bool
    last_run_at: datetime | None = None
    updated_at: datetime
    created_at: datetime
    created_by: str | None = None
    author_name: str | None = None
    tags: list[Tag] = Field(default_factory=list)

    @computed_field
    @property
    def icon_url(self) -> str | None:
        return build_icon_url(self.icon_type, self.icon)

    @field_validator("last_run_at", "updated_at", "created_at")
    @classmethod
    def _utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


class AppRetentionAdjustmentResponse(ResponseModel):
    can_confirm: bool
    status: AppRetentionViewStatus
    phase: AppRetentionPhase | None = None
    adjustment_id: str | None = None
    window_started_at: datetime | None = None
    deadline_at: datetime | None = None
    confirmed_at: datetime | None = None
    limit: int
    total_count: int
    active_count: int
    disabled_count: int
    selected_app_ids: list[str]
    selected_agent_ids: list[str]
    candidates: list[AppRetentionCandidateResponse]

    @field_validator("window_started_at", "deadline_at", "confirmed_at")
    @classmethod
    def _utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


register_schema_models(console_ns, ConfirmAppRetentionAdjustmentPayload)
register_response_schema_models(
    console_ns,
    AppRetentionCandidateResponse,
    AppRetentionAdjustmentResponse,
    BillingOperationFailedErrorResponse,
    BillingUnavailableErrorResponse,
)


def _map_upstream_error(error: billing.BillingAppRetentionAdjustmentUpstreamError) -> BaseHTTPException:
    match error.reason:
        case "APP_RETENTION_ADJUSTMENT_FORBIDDEN":
            return AppRetentionAdjustmentForbiddenHTTPError()
        case "APP_RETENTION_ADJUSTMENT_STALE":
            return AppRetentionAdjustmentStaleHTTPError()
        case "APP_RETENTION_ADJUSTMENT_ALREADY_CONFIRMED":
            return AppRetentionAdjustmentAlreadyConfirmedHTTPError()
        case "APP_RETENTION_ADJUSTMENT_EXPIRED":
            return AppRetentionAdjustmentExpiredHTTPError()
        case "APP_RETENTION_ADJUSTMENT_UNAVAILABLE":
            return AppRetentionAdjustmentUnavailableHTTPError()
        case "APP_RETENTION_SELECTION_INVALID":
            return AppRetentionSelectionInvalidHTTPError()
        case "APP_RETENTION_SELECTION_LIMIT_EXCEEDED":
            return AppRetentionSelectionLimitExceededHTTPError()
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
            | "INVALID_APP_RETENTION_ADJUSTMENT_REQUEST"
        ):
            return to_billing_request_error(error)
        case UnknownErrorReason() | None:
            return to_billing_request_error(error)
        case unreachable:
            assert_never(unreachable)


@console_ns.route("/billing/app-retention-adjustment")
class AppRetentionAdjustmentApi(Resource):
    @error_responses(AppRetentionAdjustmentForbiddenHTTPError, BillingOperationFailedError, BillingUnavailableError)
    @console_ns.doc("get_app_retention_adjustment")
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AppRetentionAdjustmentResponse.__name__])
    @console_ns.response(HTTPStatus.FORBIDDEN, "Forbidden")
    @console_ns.response(HTTPStatus.NOT_FOUND, "Not available")
    @console_ns.response(
        HTTPStatus.BAD_GATEWAY,
        "Billing operation failed",
        console_ns.models[BillingOperationFailedErrorResponse.__name__],
    )
    @console_ns.response(
        HTTPStatus.SERVICE_UNAVAILABLE,
        "Billing unavailable",
        console_ns.models[BillingUnavailableErrorResponse.__name__],
    )
    @console_account_admission(
        require_feature=FeatureService.has_app_subscription_limits,
        allowed_roles=_WORKSPACE_OWNER_ROLES,
    )
    def get(self, request_context: RequestContext):
        """Return workspace retention adjustment state and preset-ordered candidates with enabled status."""
        try:
            view = application_services().app_retention_adjustment.get_adjustment(request_context)
        except AppRetentionAdjustmentFeatureDisabledError as error:
            raise NotFound() from error
        except billing.BillingAppRetentionAdjustmentUpstreamError as error:
            raise _map_upstream_error(error) from error
        return dump_response(AppRetentionAdjustmentResponse, view)


@console_ns.route("/billing/app-retention-adjustment/confirm")
class ConfirmAppRetentionAdjustmentApi(Resource):
    @error_responses(
        AppRetentionAdjustmentForbiddenHTTPError,
        AppRetentionAdjustmentStaleHTTPError,
        AppRetentionAdjustmentAlreadyConfirmedHTTPError,
        AppRetentionAdjustmentExpiredHTTPError,
        AppRetentionAdjustmentUnavailableHTTPError,
        AppRetentionSelectionInvalidHTTPError,
        AppRetentionSelectionLimitExceededHTTPError,
        BillingOperationFailedError,
        BillingUnavailableError,
    )
    @console_ns.doc("confirm_app_retention_adjustment")
    @console_ns.expect(console_ns.models[ConfirmAppRetentionAdjustmentPayload.__name__])
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AppRetentionAdjustmentResponse.__name__])
    @console_ns.response(HTTPStatus.FORBIDDEN, "Forbidden")
    @console_ns.response(HTTPStatus.NOT_FOUND, "Not available")
    @console_ns.response(HTTPStatus.CONFLICT, "Adjustment stale, expired, unavailable, or already confirmed")
    @console_ns.response(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid selection or limit exceeded")
    @console_ns.response(
        HTTPStatus.BAD_GATEWAY,
        "Billing operation failed",
        console_ns.models[BillingOperationFailedErrorResponse.__name__],
    )
    @console_ns.response(
        HTTPStatus.SERVICE_UNAVAILABLE,
        "Billing unavailable",
        console_ns.models[BillingUnavailableErrorResponse.__name__],
    )
    @console_account_admission(
        require_feature=FeatureService.has_app_subscription_limits,
        allowed_roles=_WORKSPACE_OWNER_ROLES,
    )
    @model_validate(ConfirmAppRetentionAdjustmentPayload)
    def post(self, req_data: ConfirmAppRetentionAdjustmentPayload, request_context: RequestContext):
        """Confirm the complete workspace App & Roster Agent retention list once for the current plan change."""
        try:
            view = application_services().app_retention_adjustment.confirm_adjustment(
                request_context,
                adjustment_id=str(req_data.adjustment_id),
                app_ids=[str(app_id) for app_id in req_data.app_ids],
                agent_ids=[str(agent_id) for agent_id in req_data.agent_ids],
            )
        except AppRetentionAdjustmentFeatureDisabledError as error:
            raise NotFound() from error
        except billing.BillingAppRetentionAdjustmentUpstreamError as error:
            raise _map_upstream_error(error) from error
        return dump_response(AppRetentionAdjustmentResponse, view)
