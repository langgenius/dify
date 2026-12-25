"""Enterprise Built-in Environment suspension admission and deletion cleanup client."""

from __future__ import annotations

import atexit
import logging
import threading
from enum import Enum, auto
from http.cookiejar import CookieJar, DefaultCookiePolicy
from time import monotonic, sleep
from typing import Any
from urllib.parse import quote

import httpx

from configs import dify_config
from core.helper.trace_id_helper import generate_traceparent_header
from services.enterprise.base import EnterpriseRequest
from services.errors.app import AppDeploymentSuspendedError, AppDeploymentSuspensionCheckError
from services.system_feature_service import SystemFeatureService

logger = logging.getLogger(__name__)

_SUSPENSION_CHECK_TIMEOUT_SECONDS = 2.0
_DELETION_CLEANUP_TIMEOUT_SECONDS = 5.0

_client: httpx.Client | None = None
_client_lock = threading.Lock()


def _close_client() -> None:
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


def _get_client() -> httpx.Client:
    """Return a process-local pooled httpx.Client matching EnterpriseRequest._get_rbac_client."""
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                mounts=EnterpriseRequest._build_mounts(),
                cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
            )
        return _client


atexit.register(_close_client)


def supports_built_in_suspension() -> bool:
    """Return whether this deployment owns Built-in Environment suspension state."""
    return SystemFeatureService.can_deploy_apps()


def _request_headers(*, include_json_content_type: bool = False) -> dict[str, str]:
    headers: dict[str, str] = {
        EnterpriseRequest.secret_key_header: EnterpriseRequest.secret_key,
    }
    if include_json_content_type:
        headers["Content-Type"] = "application/json"
    try:
        traceparent = generate_traceparent_header()
        if traceparent:
            headers["traceparent"] = traceparent
    except Exception:
        logger.debug("Failed to generate traceparent header", exc_info=True)
    return headers


def ensure_built_in_not_suspended(
    *, tenant_id: str, app_id: str, timeout: float = _SUSPENSION_CHECK_TIMEOUT_SECONDS
) -> None:
    """Fail-closed admission check for Built-in Environment runs in Enterprise edition.

    No-op outside Enterprise edition so Community and Cloud deployments incur zero overhead.
    """
    if not supports_built_in_suspension():
        return

    url = f"{EnterpriseRequest.base_url}/app-deploy/apps/{quote(app_id, safe='')}/built-in-suspension"
    timeout = min(float(dify_config.ENTERPRISE_REQUEST_TIMEOUT), timeout)

    try:
        response = _get_client().request(
            "GET",
            url,
            params={"tenant_id": tenant_id},
            headers=_request_headers(),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        logger.warning(
            "Built-in suspension check failed (transport error): tenant_id=%s app_id=%s",
            tenant_id,
            app_id,
            exc_info=True,
        )
        raise AppDeploymentSuspensionCheckError(retryable=isinstance(exc, httpx.TransportError)) from exc

    if not response.is_success:
        logger.warning(
            "Built-in suspension check failed (status=%s): tenant_id=%s app_id=%s",
            response.status_code,
            tenant_id,
            app_id,
        )
        raise AppDeploymentSuspensionCheckError(
            retryable=response.status_code in (408, 429) or response.is_server_error
        )

    try:
        payload: Any = response.json()
    except ValueError as exc:
        logger.warning(
            "Built-in suspension check returned invalid JSON: tenant_id=%s app_id=%s",
            tenant_id,
            app_id,
            exc_info=True,
        )
        raise AppDeploymentSuspensionCheckError() from exc

    if not isinstance(payload, dict):
        logger.warning(
            "Built-in suspension check returned non-object payload: tenant_id=%s app_id=%s",
            tenant_id,
            app_id,
        )
        raise AppDeploymentSuspensionCheckError()

    if "suspended" not in payload or not isinstance(payload["suspended"], bool):
        logger.warning(
            "Built-in suspension check returned missing or non-boolean suspended field: tenant_id=%s app_id=%s",
            tenant_id,
            app_id,
        )
        raise AppDeploymentSuspensionCheckError()

    if payload["suspended"]:
        raise AppDeploymentSuspendedError()


class TriggerAdmission(Enum):
    ALLOWED = auto()
    SUSPENDED = auto()
    UNAVAILABLE = auto()


class TriggerSuspensionChecks:
    """Share a short retry window across a dispatch, without suppressing any app's first check."""

    def __init__(self) -> None:
        self._retry_deadline: float | None = None

    def check(self, *, tenant_id: str, app_id: str) -> TriggerAdmission:
        timeout = _SUSPENSION_CHECK_TIMEOUT_SECONDS
        for delay in (0.1, 0.2, None):
            try:
                ensure_built_in_not_suspended(tenant_id=tenant_id, app_id=app_id, timeout=timeout)
                return TriggerAdmission.ALLOWED
            except AppDeploymentSuspendedError:
                return TriggerAdmission.SUSPENDED
            except AppDeploymentSuspensionCheckError as exc:
                if not exc.retryable or delay is None:
                    break
            if self._retry_deadline is None:
                self._retry_deadline = monotonic() + _SUSPENSION_CHECK_TIMEOUT_SECONDS
            if monotonic() + delay >= self._retry_deadline:
                break
            sleep(delay)
            timeout = self._retry_deadline - monotonic()
            if timeout <= 0:
                break
        return TriggerAdmission.UNAVAILABLE


def complete_app_deletion(*, tenant_id: str, app_id: str) -> None:
    """Clean up Enterprise Built-in suspension rows after OSS app deletion commits."""
    if not supports_built_in_suspension():
        return

    url = f"{EnterpriseRequest.base_url}/app-deploy/lifecycle/app-deletion-complete"
    timeout = min(float(dify_config.ENTERPRISE_REQUEST_TIMEOUT), _DELETION_CLEANUP_TIMEOUT_SECONDS)
    response = _get_client().request(
        "POST",
        url,
        json={"tenant_id": tenant_id, "app_id": app_id},
        headers=_request_headers(include_json_content_type=True),
        timeout=timeout,
    )
    if not response.is_success:
        EnterpriseRequest._handle_error_response(response)
