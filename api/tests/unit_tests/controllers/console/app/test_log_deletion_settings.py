"""Console controller tests for the per-application Service API log-deletion toggle."""

from __future__ import annotations

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from flask import Flask
from pydantic import ValidationError
from werkzeug.exceptions import ServiceUnavailable, UnprocessableEntity

from controllers.common.errors import ForbiddenError, PaidPlanRequiredError
from controllers.common.rbac import RBAC_CHECKS_ATTR, AgentBehindApp, PlainApp
from controllers.console.app import log_deletion_settings as controller_module
from controllers.console.app.error import AppNotFoundError, LogDeletionUnsupportedAppModeHTTPError
from controllers.console.app.log_deletion_settings import (
    AppApiLogDeletionStatusApi,
    AppApiLogDeletionStatusPayload,
)
from controllers.console.wraps import RBACPermission
from machinery.context import RequestContext
from services.log_deletion import (
    AppApiLogDeletionSettings,
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionForbiddenError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionUnsupportedAppModeAppError,
)

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_APP_ID = UUID("22222222-2222-2222-2222-222222222222")
_ACCOUNT_ID = "33333333-3333-3333-3333-333333333333"


def _context() -> RequestContext:
    return RequestContext(
        account_id=_ACCOUNT_ID,
        active_workspace_id=_TENANT_ID,
        request_id="req-1",
        trace_id="trace-1",
    )


@pytest.fixture
def settings_service(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = MagicMock()
    monkeypatch.setattr(
        controller_module,
        "application_services",
        lambda: SimpleNamespace(log_deletion_settings=service),
    )
    return service


def test_rbac_checks_are_declared_for_plain_apps_and_agents() -> None:
    expected = [
        (RBACPermission.APP_RELEASE_AND_VERSION, PlainApp),
        (RBACPermission.AGENT_ACCESS_POINT_MANAGE, AgentBehindApp),
    ]
    get_checks = [
        (check.scene, type(check.locator)) for check in getattr(AppApiLogDeletionStatusApi.get, RBAC_CHECKS_ATTR)
    ]
    post_checks = [
        (check.scene, type(check.locator)) for check in getattr(AppApiLogDeletionStatusApi.post, RBAC_CHECKS_ATTR)
    ]
    assert get_checks == expected
    assert post_checks == expected


def test_payload_rejects_extra_and_missing_fields() -> None:
    with pytest.raises(ValidationError):
        AppApiLogDeletionStatusPayload.model_validate({})

    with pytest.raises(ValidationError):
        AppApiLogDeletionStatusPayload.model_validate({"enable_api_log_deletion": True, "unexpected": 1})

    parsed = AppApiLogDeletionStatusPayload.model_validate({"enable_api_log_deletion": True})
    assert parsed.enable_api_log_deletion is True


def test_get_returns_serialized_toggle_state(settings_service: MagicMock) -> None:
    settings_service.get_settings.return_value = AppApiLogDeletionSettings(
        app_id=str(_APP_ID), enable_api_log_deletion=False
    )

    response = unwrap(AppApiLogDeletionStatusApi.get)(AppApiLogDeletionStatusApi(), _context(), _APP_ID)

    assert response == {"enable_api_log_deletion": False}
    settings_service.get_settings.assert_called_once_with(_context(), str(_APP_ID))


def test_post_updates_toggle_and_returns_serialized_state(settings_service: MagicMock) -> None:
    settings_service.set_enabled.return_value = AppApiLogDeletionSettings(
        app_id=str(_APP_ID), enable_api_log_deletion=True
    )
    payload = AppApiLogDeletionStatusPayload(enable_api_log_deletion=True)

    response = unwrap(AppApiLogDeletionStatusApi.post)(AppApiLogDeletionStatusApi(), payload, _context(), _APP_ID)

    assert response == {"enable_api_log_deletion": True}
    settings_service.set_enabled.assert_called_once_with(_context(), str(_APP_ID), enabled=True)


@pytest.mark.parametrize(
    ("service_error", "expected_http_error"),
    [
        (LogDeletionAppNotFoundError("App not found."), AppNotFoundError),
        (LogDeletionForbiddenError("Forbidden."), ForbiddenError),
        (LogDeletionPaidPlanRequiredAppError("Paid plan required."), PaidPlanRequiredError),
        (LogDeletionUnsupportedAppModeAppError("Unsupported mode."), LogDeletionUnsupportedAppModeHTTPError),
        (LogDeletionEntitlementUnavailableError("Billing down."), ServiceUnavailable),
    ],
)
def test_post_translates_application_errors_to_http_errors(
    settings_service: MagicMock,
    service_error: Exception,
    expected_http_error: type[Exception],
) -> None:
    settings_service.set_enabled.side_effect = service_error
    payload = AppApiLogDeletionStatusPayload(enable_api_log_deletion=True)

    with pytest.raises(expected_http_error):
        unwrap(AppApiLogDeletionStatusApi.post)(AppApiLogDeletionStatusApi(), payload, _context(), _APP_ID)


@pytest.mark.parametrize(
    ("service_error", "expected_http_error"),
    [
        (LogDeletionAppNotFoundError("App not found."), AppNotFoundError),
        (LogDeletionForbiddenError("Forbidden."), ForbiddenError),
        (LogDeletionUnsupportedAppModeAppError("Unsupported mode."), LogDeletionUnsupportedAppModeHTTPError),
    ],
)
def test_get_translates_application_errors_to_http_errors(
    settings_service: MagicMock,
    service_error: Exception,
    expected_http_error: type[Exception],
) -> None:
    settings_service.get_settings.side_effect = service_error

    with pytest.raises(expected_http_error):
        unwrap(AppApiLogDeletionStatusApi.get)(AppApiLogDeletionStatusApi(), _context(), _APP_ID)


def test_post_model_validate_rejects_invalid_json_body(settings_service: MagicMock) -> None:
    app = Flask(__name__)
    view = unwrap(
        AppApiLogDeletionStatusApi.post,
        stop=lambda fn: "model_validate" in fn.__code__.co_qualname,
    )
    with app.test_request_context(method="POST", json={"enable_api_log_deletion": "not-a-bool", "extra": True}):
        with pytest.raises(UnprocessableEntity):
            view(AppApiLogDeletionStatusApi(), _context(), _APP_ID)
    settings_service.set_enabled.assert_not_called()
