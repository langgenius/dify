"""Enterprise Sandbox Gateway backend implementing ``AgentSandboxBackend``.

Protocol contract (100% compatible with Dify Enterprise Sandbox Gateway):
- Control plane:
  - ``POST /v1/sandboxes`` with ``{"tenantId": ...}`` (and optional ``"homeSnapshotRef"``)
    -> returns ``{"sandboxId": "<id>"}``.
  - ``DELETE /v1/sandboxes/{sandboxId}`` (path-segment quoted; 404 treated as idempotent).
  - ``POST /v1/sandboxes/{sandboxId}/home-snapshots`` -> returns ``{"snapshotRef": "<ref>"}``.
  - ``DELETE /v1/home-snapshots/{snapshotRef}`` (404 with ``snapshot_not_found`` is idempotent).
  - Auth header: ``X-Inner-Api-Key: <auth_token>`` (when non-empty).
- Data plane (proxied shellctl):
  - Base URL: ``{gateway_endpoint}/proxy/``
  - Headers: ``X-Sandbox-Id: <sandboxId>``, ``X-Inner-Api-Key: <auth_token>``, and
    ``Authorization: Bearer <auth_token>`` (when non-empty).
  - ``GET /proxy/healthz`` wakes an auto-hibernated Enterprise sandbox.
  - ``POST /proxy/v1/jobs/run``, ``GET /proxy/v1/jobs/{jobId}/wait``, and
    ``DELETE /proxy/v1/jobs/{jobId}?force=true`` execute and clean up shell commands.
- Hibernation:
  - Enterprise Gateway natively owns pause/resume hibernation per sandbox ID, so
    ``hibernate()`` records ``state_key="enterprise:<sandboxId>"`` with
    ``status="hibernated"`` without deleting the sandbox.
"""

from __future__ import annotations

import logging
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from urllib.parse import quote

import httpx

from configs.extra.agent_sandbox_config import AgentSandboxBackendKind
from services.app_runtime.sandbox.errors import (
    SandboxAcquireError,
    SandboxCreateError,
    SandboxDestroyError,
    SandboxLostError,
    SandboxSnapshotError,
    SandboxSnapshotTooLargeError,
)
from services.app_runtime.sandbox.protocols import (
    SandboxExecResult,
    SandboxHandle,
    SandboxLayout,
    SandboxScope,
    SandboxStateStore,
    SandboxStatus,
)

logger = logging.getLogger(__name__)

_GATEWAY_AUTH_HEADER = "X-Inner-Api-Key"
_SANDBOX_ID_HEADER = "X-Sandbox-Id"
_STATE_KEY_PREFIX = "enterprise:"
_OUTPUT_LIMIT_BYTES = 262_144
_MAX_WAIT_POLLS = 120


class _GatewayStatusError(RuntimeError):
    """Failed Enterprise Sandbox Gateway HTTP call carrying Kratos-style error fields."""

    def __init__(self, response: httpx.Response) -> None:
        self.status_code = response.status_code
        self.reason = ""
        self.error_code = ""
        detail = response.text
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            reason = payload.get("reason")
            message = payload.get("message")
            if isinstance(reason, str):
                self.reason = reason
            if isinstance(message, str) and message:
                detail = message
            err_obj = payload.get("error")
            if isinstance(err_obj, dict):
                code = err_obj.get("code")
                err_msg = err_obj.get("message")
                if isinstance(code, str):
                    self.error_code = code
                if isinstance(err_msg, str) and err_msg:
                    detail = err_msg
        self.detail = detail
        label = self.reason or self.error_code or "gateway_error"
        super().__init__(f"{self.status_code} {label}: {detail}")


def _is_missing_sandbox_error(exc: _GatewayStatusError) -> bool:
    if exc.status_code == HTTPStatus.NOT_FOUND:
        return True
    missing_codes = {"not_found", "sandbox_expired", "sandbox_not_found"}
    return exc.error_code.casefold() in missing_codes or exc.reason.casefold() in missing_codes


def _is_missing_snapshot_error(exc: _GatewayStatusError) -> bool:
    return exc.status_code == HTTPStatus.NOT_FOUND and exc.reason.casefold() in {
        "not_found",
        "snapshot_not_found",
    }


def _encode_state_key(sandbox_id: str) -> str:
    return f"{_STATE_KEY_PREFIX}{sandbox_id}"


def _decode_state_key(state_key: str | None) -> str | None:
    if not state_key or not state_key.startswith(_STATE_KEY_PREFIX):
        return None
    sandbox_id = state_key[len(_STATE_KEY_PREFIX) :].strip()
    return sandbox_id or None


@dataclass
class EnterpriseGatewaySandboxBackend:
    """Enterprise Sandbox Gateway adapter implementing ``AgentSandboxBackend`` and ``HomeSnapshotCapableBackend``."""

    gateway_endpoint: str
    auth_token: str = ""
    gateway_timeout: float = 30.0
    proxy_timeout: float = 60.0
    snapshot_timeout: float = 35.0
    layout: SandboxLayout = field(
        default_factory=lambda: SandboxLayout(home_dir="/home/dify", workspace_dir="/workspace")
    )
    state_store: SandboxStateStore | None = None
    recreate_on_lost: bool = True
    http_client_factory: Callable[[str, dict[str, str], float], httpx.Client] | None = None

    @property
    def backend_kind(self) -> str:
        return str(AgentSandboxBackendKind.ENTERPRISE)

    def _create_client(self, *, base_url: str, headers: dict[str, str], timeout: float) -> httpx.Client:
        if self.http_client_factory is not None:
            return self.http_client_factory(base_url, headers, timeout)
        return httpx.Client(
            base_url=base_url,
            headers=headers,
            follow_redirects=True,
            trust_env=False,
            timeout=httpx.Timeout(timeout),
            transport=httpx.HTTPTransport(retries=3),
        )

    def _control_headers(self) -> dict[str, str]:
        return {_GATEWAY_AUTH_HEADER: self.auth_token} if self.auth_token else {}

    def _proxy_headers(self, sandbox_id: str) -> dict[str, str]:
        headers: dict[str, str] = {_SANDBOX_ID_HEADER: sandbox_id}
        if self.auth_token:
            headers[_GATEWAY_AUTH_HEADER] = self.auth_token
            headers["Authorization"] = f"Bearer {self.auth_token}"
        return headers

    def _gateway_request(
        self,
        *,
        method: str,
        path: str,
        timeout: float,
        json_body: dict[str, object] | None = None,
        absent_status: int | None = None,
    ) -> dict[str, object] | None:
        base_url = self.gateway_endpoint.rstrip("/")
        with self._create_client(base_url=base_url, headers=self._control_headers(), timeout=timeout) as client:
            response = client.request(method, path, json=json_body)
        if absent_status is not None and response.status_code == absent_status:
            return None
        if response.status_code >= 400:
            raise _GatewayStatusError(response)
        if not response.content:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    def _proxy_healthz(self, sandbox_id: str) -> None:
        proxy_base = f"{self.gateway_endpoint.rstrip('/')}/proxy"
        with self._create_client(
            base_url=proxy_base,
            headers=self._proxy_headers(sandbox_id),
            timeout=self.proxy_timeout,
        ) as client:
            response = client.get("/healthz")
            if response.status_code >= 400:
                raise _GatewayStatusError(response)

    def _proxy_run_script(
        self,
        *,
        sandbox_id: str,
        script: str,
        cwd: str,
        timeout: float,
    ) -> SandboxExecResult:
        proxy_base = f"{self.gateway_endpoint.rstrip('/')}/proxy"
        per_poll_timeout = min(timeout, 30.0)
        http_timeout = max(self.proxy_timeout, per_poll_timeout + 15.0)
        headers = self._proxy_headers(sandbox_id)
        payload = {
            "script": script,
            "cwd": cwd,
            "mode": "stdio",
            "timeout": per_poll_timeout,
            "output_limit": _OUTPUT_LIMIT_BYTES,
        }
        deadline = time.monotonic() + timeout
        with self._create_client(base_url=proxy_base, headers=headers, timeout=http_timeout) as client:
            resp = client.post("/v1/jobs/run", json=payload)
            if resp.status_code >= 400:
                raise _GatewayStatusError(resp)
            data = dict(resp.json())
            job_id = str(data.get("job_id") or "")
            output_parts = [str(data.get("output") or "")]
            done = bool(data.get("done", True))
            truncated = bool(data.get("truncated", False))
            offset = int(data.get("offset") or 0)
            exit_code = data.get("exit_code")
            try:
                polls = 0
                while (not done) and bool(job_id) and polls < _MAX_WAIT_POLLS:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        truncated = True
                        output_parts.append(f"\n[Command timed out after {int(timeout)}s]")
                        done = True
                    else:
                        polls += 1
                        wait_resp = client.post(
                            f"/v1/jobs/{quote(job_id, safe='')}/wait",
                            json={"offset": offset, "timeout": min(remaining, 30.0)},
                        )
                        if wait_resp.status_code >= 400:
                            raise _GatewayStatusError(wait_resp)
                        wait_data = dict(wait_resp.json())
                        chunk = str(wait_data.get("output") or "")
                        if chunk:
                            output_parts.append(chunk)
                        done = bool(wait_data.get("done", True))
                        truncated = truncated or bool(wait_data.get("truncated", False))
                        offset = int(wait_data.get("offset") or offset)
                        exit_code = wait_data.get("exit_code")
                        if sum(len(part.encode("utf-8")) for part in output_parts) >= _OUTPUT_LIMIT_BYTES:
                            truncated = True
                            done = True
            finally:
                if job_id:
                    try:
                        client.delete(
                            f"/v1/jobs/{quote(job_id, safe='')}",
                            params={"force": "true"},
                        )
                    except Exception:
                        logger.warning(
                            "Failed to delete transient Enterprise shellctl job %s",
                            job_id,
                            extra={"sandbox_id": sandbox_id},
                        )

            return SandboxExecResult(
                exit_code=exit_code if isinstance(exit_code, int) else None,
                output="".join(output_parts),
                truncated=truncated,
                job_id=job_id,
            )

    def _create_sandbox(self, scope: SandboxScope) -> SandboxHandle:
        """Provision a fresh Enterprise Gateway sandbox and initialize its canonical layout."""
        sandbox_id: str | None = None
        try:
            create_body: dict[str, object] = {"tenantId": scope.tenant_id}
            if scope.home_snapshot_ref is not None:
                create_body["homeSnapshotRef"] = scope.home_snapshot_ref
            timeout = self.snapshot_timeout if scope.home_snapshot_ref is not None else self.gateway_timeout
            payload = self._gateway_request(
                method="POST",
                path="/v1/sandboxes",
                timeout=timeout,
                json_body=create_body,
            )
            raw_id = payload.get("sandboxId") if isinstance(payload, dict) else None
            if not isinstance(raw_id, str) or not raw_id:
                raise SandboxCreateError("Enterprise Gateway returned an invalid sandboxId")
            sandbox_id = raw_id

            init_script = "\n".join(
                [
                    "set -eu",
                    f"mkdir -p {shlex.quote(self.layout.home_dir)} {shlex.quote(self.layout.workspace_dir)}",
                    f"find {shlex.quote(self.layout.workspace_dir)} -mindepth 1 -maxdepth 1 -exec rm -rf -- {{}} +",
                    f"chmod 700 {shlex.quote(self.layout.home_dir)} {shlex.quote(self.layout.workspace_dir)}",
                ]
            )
            init_res = self._proxy_run_script(
                sandbox_id=sandbox_id,
                script=init_script,
                cwd=self.layout.workspace_dir,
                timeout=30.0,
            )
            if init_res.exit_code != 0:
                raise SandboxCreateError(init_res.output or "Failed initializing Enterprise sandbox layout")

            if self.state_store is not None:
                self.state_store.save_state(
                    scope,
                    state_key=_encode_state_key(sandbox_id),
                    status=SandboxStatus.ACTIVE,
                )
            return SandboxHandle(
                handle_id=sandbox_id,
                layout=self.layout,
                backend_kind=self.backend_kind,
            )
        except SandboxCreateError:
            if sandbox_id is not None:
                self._delete_sandbox_best_effort(sandbox_id)
            raise
        except Exception as exc:
            if sandbox_id is not None:
                self._delete_sandbox_best_effort(sandbox_id)
            raise SandboxCreateError(str(exc)) from exc

    def acquire(self, sandbox_id: str) -> SandboxHandle:
        """Wake an existing Enterprise sandbox via ``/proxy/healthz`` and validate its layout.

        Raises:
            SandboxLostError: If the sandbox no longer exists or lost its canonical directories.
            SandboxAcquireError: If an upstream or transport failure prevents acquisition.
        """
        try:
            self._proxy_healthz(sandbox_id)
            check_script = "\n".join(
                [
                    "set -eu",
                    f"test -d {shlex.quote(self.layout.home_dir)}",
                    f"test -d {shlex.quote(self.layout.workspace_dir)}",
                ]
            )
            res = self._proxy_run_script(
                sandbox_id=sandbox_id,
                script=check_script,
                cwd=self.layout.workspace_dir,
                timeout=10.0,
            )
            if res.exit_code != 0:
                raise SandboxLostError(
                    f"Enterprise sandbox {sandbox_id!r} no longer contains its Home or Workspace"
                )
            return SandboxHandle(
                handle_id=sandbox_id,
                layout=self.layout,
                backend_kind=self.backend_kind,
            )
        except SandboxLostError:
            raise
        except _GatewayStatusError as exc:
            if _is_missing_sandbox_error(exc):
                raise SandboxLostError(f"Enterprise sandbox {sandbox_id!r} no longer exists") from exc
            raise SandboxAcquireError(str(exc)) from exc
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise SandboxAcquireError(str(exc)) from exc

    def ensure_ready(self, scope: SandboxScope) -> SandboxHandle:
        """Wake an existing Enterprise sandbox for ``scope`` or provision a new one."""
        persisted = self.state_store.load_state(scope) if self.state_store is not None else None
        existing_id = (
            _decode_state_key(persisted.state_key)
            if persisted is not None and persisted.status != SandboxStatus.DESTROYED
            else None
        )
        if existing_id is not None:
            try:
                handle = self.acquire(existing_id)
            except SandboxLostError:
                if not self.recreate_on_lost:
                    raise
                logger.warning(
                    "Enterprise sandbox %s expired or lost; provisioning replacement for tenant=%s",
                    existing_id,
                    scope.tenant_id,
                )
            else:
                if persisted is not None and persisted.status != SandboxStatus.ACTIVE and self.state_store is not None:
                    self.state_store.save_state(
                        scope,
                        state_key=_encode_state_key(existing_id),
                        status=SandboxStatus.ACTIVE,
                    )
                return handle
        return self._create_sandbox(scope)

    def exec_command(
        self,
        handle: SandboxHandle,
        *,
        script: str,
        cwd: str | None = None,
        timeout: float = 60.0,
    ) -> SandboxExecResult:
        """Execute ``script`` inside ``handle`` through the Enterprise Gateway shellctl proxy."""
        if handle.backend_kind != self.backend_kind:
            raise TypeError("EnterpriseGatewaySandboxBackend can only execute against its own SandboxHandle")
        if not script.strip():
            raise ValueError("script must be non-empty")
        try:
            return self._proxy_run_script(
                sandbox_id=handle.handle_id,
                script=script,
                cwd=cwd or handle.layout.workspace_dir,
                timeout=timeout,
            )
        except _GatewayStatusError as exc:
            if _is_missing_sandbox_error(exc):
                raise SandboxLostError(f"Enterprise sandbox {handle.handle_id!r} no longer exists") from exc
            raise SandboxAcquireError(str(exc)) from exc
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise SandboxAcquireError(str(exc)) from exc

    def hibernate(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Mark the Enterprise sandbox hibernated; the Gateway owns physical idle pause/resume."""
        sandbox_id: str | None = None
        if handle is not None:
            if handle.backend_kind != self.backend_kind:
                raise TypeError("EnterpriseGatewaySandboxBackend can only hibernate its own SandboxHandle")
            sandbox_id = handle.handle_id
        elif self.state_store is not None:
            persisted = self.state_store.load_state(scope)
            sandbox_id = _decode_state_key(persisted.state_key) if persisted is not None else None
        if not sandbox_id:
            return "Enterprise sandbox hibernation skipped (no active sandbox)."
        if self.state_store is not None:
            self.state_store.save_state(
                scope,
                state_key=_encode_state_key(sandbox_id),
                status=SandboxStatus.HIBERNATED,
            )
        return f"Enterprise sandbox '{sandbox_id}' marked hibernated (Gateway-managed)."

    def destroy(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Idempotently delete the Enterprise sandbox via ``DELETE /v1/sandboxes/{id}``."""
        sandbox_id: str | None = None
        if handle is not None:
            if handle.backend_kind != self.backend_kind:
                raise TypeError("EnterpriseGatewaySandboxBackend can only destroy its own SandboxHandle")
            sandbox_id = handle.handle_id
        elif self.state_store is not None:
            persisted = self.state_store.load_state(scope)
            sandbox_id = _decode_state_key(persisted.state_key) if persisted is not None else None

        if sandbox_id:
            try:
                self._delete_sandbox(sandbox_id)
            except (_GatewayStatusError, httpx.TimeoutException, httpx.RequestError) as exc:
                raise SandboxDestroyError(str(exc)) from exc
        if self.state_store is not None:
            self.state_store.save_state(scope, state_key=None, status=SandboxStatus.DESTROYED)
        return (
            f"Enterprise sandbox '{sandbox_id}' destroyed."
            if sandbox_id
            else "Enterprise sandbox cleanup skipped (no active sandbox)."
        )

    def create_home_snapshot(
        self,
        *,
        handle: SandboxHandle,
        tenant_id: str,
        agent_id: str,
        home_snapshot_id: str,
    ) -> str:
        """Capture ``handle``'s home directory via ``POST /v1/sandboxes/{id}/home-snapshots``."""
        if handle.backend_kind != self.backend_kind:
            raise SandboxSnapshotError("Enterprise Home Snapshot requires an Enterprise SandboxHandle")
        try:
            payload = self._gateway_request(
                method="POST",
                path=f"/v1/sandboxes/{quote(handle.handle_id, safe='')}/home-snapshots",
                timeout=self.snapshot_timeout,
                json_body={
                    "tenantId": tenant_id,
                    "agentId": agent_id,
                    "homeSnapshotId": home_snapshot_id,
                },
            )
        except _GatewayStatusError as exc:
            if exc.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
                raise SandboxSnapshotTooLargeError(exc.detail) from exc
            raise SandboxSnapshotError(str(exc)) from exc
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise SandboxSnapshotError(str(exc)) from exc
        snapshot_ref = payload.get("snapshotRef") if isinstance(payload, dict) else None
        if not isinstance(snapshot_ref, str) or not snapshot_ref:
            raise SandboxSnapshotError("Enterprise Gateway returned an invalid snapshotRef")
        return snapshot_ref

    def delete_home_snapshot(self, snapshot_ref: str) -> None:
        """Idempotently delete a snapshot via ``DELETE /v1/home-snapshots/{ref}``."""
        try:
            self._gateway_request(
                method="DELETE",
                path=f"/v1/home-snapshots/{quote(snapshot_ref, safe='/')}",
                timeout=self.snapshot_timeout,
            )
        except _GatewayStatusError as exc:
            if _is_missing_snapshot_error(exc):
                return
            raise SandboxDestroyError(str(exc)) from exc
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise SandboxDestroyError(str(exc)) from exc

    def _delete_sandbox(self, sandbox_id: str) -> None:
        self._gateway_request(
            method="DELETE",
            path=f"/v1/sandboxes/{quote(sandbox_id, safe='')}",
            timeout=self.gateway_timeout,
            absent_status=int(HTTPStatus.NOT_FOUND),
        )

    def _delete_sandbox_best_effort(self, sandbox_id: str) -> None:
        try:
            self._delete_sandbox(sandbox_id)
        except Exception:
            logger.warning(
                "Failed to delete Enterprise sandbox after creation error",
                exc_info=True,
                extra={"sandbox_id": sandbox_id},
            )


__all__ = [
    "EnterpriseGatewaySandboxBackend",
]
