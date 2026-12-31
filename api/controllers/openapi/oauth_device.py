"""Device-flow HTTP adapters under ``/openapi/v1/oauth/device/*``.

Protocol endpoints are public and rate-limited. Approval endpoints use
Console account admission. The SSO branch lives in ``oauth_device_sso.py``.
"""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, ValidationError
from werkzeug.exceptions import BadRequest

from configs import dify_config
from controllers.common.schema import query_params_from_model
from controllers.console.flask_admission import console_account_admission
from controllers.openapi import openapi_ns
from controllers.openapi._models import (
    DeviceCodeRequest,
    DeviceCodeResponse,
    DeviceFlowError,
    DeviceFlowErrorResponse,
    DeviceLookupQuery,
    DeviceLookupResponse,
    DeviceMutateRequest,
    DeviceMutateResponse,
    DevicePollRequest,
    DeviceTokenResponse,
)
from extensions.ext_application_services import application_services
from libs.helper import dump_response, extract_remote_ip
from libs.rate_limit import RateLimit, RateLimitScope, rate_limit
from machinery.context import RequestContext
from services.oauth_device_contracts import (
    AccessDeniedError,
    AlreadyResolvedError,
    ApprovalInProgressError,
    ApprovalOutcomeUnknownError,
    ApprovalSupersededError,
    AuthorizationPendingError,
    DeviceStateLostError,
    ExpiredOrUnknownError,
    ExpiredTokenError,
    OAuthDeviceError,
    PollTooFastError,
    UnsupportedClientError,
)

LIMIT_DEVICE_CODE_PER_IP = RateLimit(
    limit=dify_config.DEVICE_FLOW_RATE_LIMIT_PER_IP_PER_HOUR,
    window=timedelta(hours=1),
    scopes=(RateLimitScope.IP,),
    bucket="device_flow_start",
)
LIMIT_LOOKUP_PUBLIC = RateLimit(
    60,
    timedelta(minutes=5),
    (RateLimitScope.IP,),
    bucket="device_lookup",
)
LIMIT_DEVICE_FLOW_APPROVE = RateLimit(
    limit=dify_config.DEVICE_FLOW_APPROVE_RATE_LIMIT_PER_HOUR,
    window=timedelta(hours=1),
    scopes=(RateLimitScope.SESSION,),
    bucket="device_flow_approve",
)


def _validate_json[M: BaseModel](model: type[M]) -> M:
    body = request.get_json(silent=True) or {}
    try:
        return model.model_validate(body)
    except ValidationError as error:
        raise BadRequest(str(error)) from error


def _validate_query[M: BaseModel](model: type[M]) -> M:
    try:
        return model.model_validate(request.args.to_dict(flat=True))
    except ValidationError as error:
        raise BadRequest(str(error)) from error


def _error_response(error: OAuthDeviceError) -> tuple[dict[str, DeviceFlowError], int]:
    match error:
        case UnsupportedClientError():
            return {"error": DeviceFlowError.UNSUPPORTED_CLIENT}, HTTPStatus.BAD_REQUEST
        case PollTooFastError():
            return {"error": DeviceFlowError.SLOW_DOWN}, HTTPStatus.BAD_REQUEST
        case ExpiredTokenError():
            return {"error": DeviceFlowError.EXPIRED_TOKEN}, HTTPStatus.BAD_REQUEST
        case AuthorizationPendingError():
            return {"error": DeviceFlowError.AUTHORIZATION_PENDING}, HTTPStatus.BAD_REQUEST
        case AccessDeniedError():
            return {"error": DeviceFlowError.ACCESS_DENIED}, HTTPStatus.BAD_REQUEST
        case ApprovalSupersededError():
            return {"error": DeviceFlowError.APPROVAL_SUPERSEDED}, HTTPStatus.BAD_REQUEST
        case ExpiredOrUnknownError():
            return {"error": DeviceFlowError.EXPIRED_OR_UNKNOWN}, HTTPStatus.NOT_FOUND
        case AlreadyResolvedError():
            return {"error": DeviceFlowError.ALREADY_RESOLVED}, HTTPStatus.CONFLICT
        case ApprovalInProgressError():
            return {"error": DeviceFlowError.APPROVE_IN_PROGRESS}, HTTPStatus.CONFLICT
        case ApprovalOutcomeUnknownError():
            return {"error": DeviceFlowError.APPROVAL_OUTCOME_UNKNOWN}, HTTPStatus.SERVICE_UNAVAILABLE
        case DeviceStateLostError():
            return {"error": DeviceFlowError.STATE_LOST}, HTTPStatus.CONFLICT
    raise RuntimeError(f"unmapped OAuth device error: {type(error).__name__}")


@openapi_ns.route("/oauth/device/code")
class OAuthDeviceCodeApi(Resource):
    @openapi_ns.expect(openapi_ns.models[DeviceCodeRequest.__name__])
    @openapi_ns.response(HTTPStatus.OK, "Device code created", openapi_ns.models[DeviceCodeResponse.__name__])
    @openapi_ns.response(
        HTTPStatus.BAD_REQUEST, "Unsupported client", openapi_ns.models[DeviceFlowErrorResponse.__name__]
    )
    @rate_limit(LIMIT_DEVICE_CODE_PER_IP)
    def post(self):
        payload = _validate_json(DeviceCodeRequest)
        try:
            authorization = application_services().oauth_device.start(
                client_id=payload.client_id,
                device_label=payload.device_label,
                created_ip=extract_remote_ip(request),
                request_origin=request.host_url,
            )
        except OAuthDeviceError as error:
            return _error_response(error)
        return dump_response(DeviceCodeResponse, authorization), HTTPStatus.OK


@openapi_ns.route("/oauth/device/token")
class OAuthDeviceTokenApi(Resource):
    """RFC 8628 poll endpoint."""

    @openapi_ns.expect(openapi_ns.models[DevicePollRequest.__name__])
    @openapi_ns.response(HTTPStatus.OK, "Device token", openapi_ns.models[DeviceTokenResponse.__name__])
    @openapi_ns.response(
        HTTPStatus.BAD_REQUEST,
        "Authorization pending, polling too fast, expired, denied, or superseded by a later approval",
        openapi_ns.models[DeviceFlowErrorResponse.__name__],
    )
    def post(self):
        payload = _validate_json(DevicePollRequest)
        try:
            token = application_services().oauth_device.poll(
                device_code=payload.device_code,
                poll_ip=extract_remote_ip(request),
            )
        except OAuthDeviceError as error:
            return _error_response(error)
        return dump_response(DeviceTokenResponse, token, exclude_unset=True), HTTPStatus.OK


@openapi_ns.route("/oauth/device/lookup")
class OAuthDeviceLookupApi(Resource):
    """Public pre-login validation for a high-entropy, short-lived user code."""

    @openapi_ns.doc(params=query_params_from_model(DeviceLookupQuery))
    @openapi_ns.response(HTTPStatus.OK, "Device lookup result", openapi_ns.models[DeviceLookupResponse.__name__])
    @rate_limit(LIMIT_LOOKUP_PUBLIC)
    def get(self):
        payload = _validate_query(DeviceLookupQuery)
        lookup = application_services().oauth_device.lookup(user_code=payload.user_code)
        return dump_response(DeviceLookupResponse, lookup), HTTPStatus.OK


@openapi_ns.route("/oauth/device/approve")
class DeviceApproveApi(Resource):
    @openapi_ns.expect(openapi_ns.models[DeviceMutateRequest.__name__])
    @openapi_ns.response(HTTPStatus.OK, "Approved", openapi_ns.models[DeviceMutateResponse.__name__])
    @openapi_ns.response(
        HTTPStatus.NOT_FOUND, "Unknown or expired user code", openapi_ns.models[DeviceFlowErrorResponse.__name__]
    )
    @openapi_ns.response(
        HTTPStatus.CONFLICT,
        "Already resolved, in progress, or state lost",
        openapi_ns.models[DeviceFlowErrorResponse.__name__],
    )
    @openapi_ns.response(
        HTTPStatus.SERVICE_UNAVAILABLE, "Approval outcome unknown", openapi_ns.models[DeviceFlowErrorResponse.__name__]
    )
    @console_account_admission(require_oauth_bearer_enabled=True, require_browser_session=True)
    @rate_limit(LIMIT_DEVICE_FLOW_APPROVE)
    def post(self, request_context: RequestContext):
        payload = _validate_json(DeviceMutateRequest)
        try:
            result = application_services().oauth_device.approve(request_context, user_code=payload.user_code)
        except OAuthDeviceError as error:
            return _error_response(error)
        return dump_response(DeviceMutateResponse, result), HTTPStatus.OK


@openapi_ns.route("/oauth/device/deny")
class DeviceDenyApi(Resource):
    @openapi_ns.expect(openapi_ns.models[DeviceMutateRequest.__name__])
    @openapi_ns.response(HTTPStatus.OK, "Denied", openapi_ns.models[DeviceMutateResponse.__name__])
    @openapi_ns.response(
        HTTPStatus.NOT_FOUND, "Unknown or expired user code", openapi_ns.models[DeviceFlowErrorResponse.__name__]
    )
    @openapi_ns.response(
        HTTPStatus.CONFLICT,
        "Already resolved, in progress, or state lost",
        openapi_ns.models[DeviceFlowErrorResponse.__name__],
    )
    @openapi_ns.response(
        HTTPStatus.SERVICE_UNAVAILABLE, "Approval outcome unknown", openapi_ns.models[DeviceFlowErrorResponse.__name__]
    )
    @console_account_admission(require_oauth_bearer_enabled=True, require_browser_session=True)
    @rate_limit(LIMIT_DEVICE_FLOW_APPROVE)
    def post(self, _request_context: RequestContext):
        payload = _validate_json(DeviceMutateRequest)
        try:
            result = application_services().oauth_device.deny(user_code=payload.user_code)
        except OAuthDeviceError as error:
            return _error_response(error)
        return dump_response(DeviceMutateResponse, result), HTTPStatus.OK
