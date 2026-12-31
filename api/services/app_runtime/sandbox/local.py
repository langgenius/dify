"""Local shellctl sandbox backend implementing ``AgentSandboxBackend``.

Lifecycle contract:
- Ephemeral (Workflow): isolates each run under ``<workspace_root>/wf_<hash>``
  and removes it on ``destroy``.
- Persistent (Chatflow): isolates each conversation context under
  ``<workspace_root>/conv_<hash>``, hibernates the workspace as a gzip tar
  archive in ``StoragePort`` on ``hibernate``, and transparently restores it
  on the next ``ensure_ready`` call.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from configs.extra.agent_sandbox_config import AgentSandboxBackendKind
from services.app_runtime.sandbox.errors import (
    SandboxAcquireError,
    SandboxDestroyError,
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

_DEFAULT_WORKSPACE_ROOT = "/workspace"
_DEFAULT_HOME_DIR = "/home/dify"
_MAX_ARCHIVE_BYTES = 20 << 20  # 20 MiB cold-hibernation archive cap
_OUTPUT_LIMIT_BYTES = 262_144
_MAX_WAIT_POLLS = 240


def workspace_dir_for(scope: SandboxScope, *, workspace_root: str = _DEFAULT_WORKSPACE_ROOT) -> tuple[str, str]:
    """Return ``(workspace_path, storage_archive_key)`` deterministically for ``scope``.

    Preconditions:
    - ``workspace_root`` is an absolute POSIX path.

    Postconditions:
    - Persistent scopes receive a conversation-scoped directory and archive key.
    - Ephemeral scopes receive a run-scoped directory and an empty archive key.
    """
    root = workspace_root.rstrip("/") or _DEFAULT_WORKSPACE_ROOT
    if scope.is_persistent and scope.conversation_id:
        raw = f"{scope.tenant_id}:{scope.app_id}:{scope.conversation_id}:{scope.context_id}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        ws = f"{root}/conv_{digest}"
        archive_key = f"agent-loop-sandbox/{scope.tenant_id}/{scope.conversation_id}/{scope.context_id}.tar.gz"
        return ws, archive_key
    raw = f"{scope.tenant_id}:{scope.run_id}:{scope.context_id}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    ws = f"{root}/wf_{digest}"
    return ws, ""


@dataclass
class LocalShellctlSandboxBackend:
    """Shared local ``shellctl`` daemon backend for AgentLoop sandboxes."""

    endpoint: str
    auth_token: str = ""
    workspace_root: str = _DEFAULT_WORKSPACE_ROOT
    home_dir: str = _DEFAULT_HOME_DIR
    state_store: SandboxStateStore | None = None
    storage: Any = None
    http_client_factory: Callable[[float], httpx.Client] | None = None

    @property
    def backend_kind(self) -> str:
        return str(AgentSandboxBackendKind.LOCAL)

    def _create_http_client(self, timeout: float) -> httpx.Client:
        if self.http_client_factory is not None:
            return self.http_client_factory(timeout)
        return httpx.Client(trust_env=False, timeout=timeout)

    def _run_shellctl(
        self,
        *,
        script: str,
        cwd: str,
        timeout: float = 60.0,
    ) -> SandboxExecResult:
        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        per_poll_timeout = min(timeout, 30.0)
        payload = {
            "script": script,
            "cwd": cwd,
            "mode": "stdio",
            "timeout": per_poll_timeout,
            "output_limit": _OUTPUT_LIMIT_BYTES,
        }
        base = self.endpoint.rstrip("/")
        deadline = time.monotonic() + timeout
        with self._create_http_client(max(per_poll_timeout + 15.0, 45.0)) as client:
            resp = client.post(f"{base}/v1/jobs/run", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise SandboxAcquireError(f"Sandbox shellctl error ({resp.status_code}): {resp.text[:400]}")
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
                            f"{base}/v1/jobs/{quote(job_id, safe='')}/wait",
                            headers=headers,
                            json={"offset": offset, "timeout": min(remaining, 30.0)},
                        )
                        if wait_resp.status_code >= 400:
                            raise SandboxAcquireError(
                                f"Sandbox shellctl wait error ({wait_resp.status_code}): {wait_resp.text[:400]}"
                            )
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
                            f"{base}/v1/jobs/{quote(job_id, safe='')}",
                            params={"force": "true"},
                            headers=headers,
                        )
                    except Exception:
                        logger.debug("Best-effort local shellctl job cleanup failed for job_id=%s", job_id)
            return SandboxExecResult(
                exit_code=exit_code if isinstance(exit_code, int) else None,
                output="".join(output_parts),
                truncated=truncated,
                job_id=job_id,
            )

    def ensure_ready(self, scope: SandboxScope) -> SandboxHandle:
        """Create the scoped workspace directory and restore any hibernated archive."""
        ws_dir, _ = workspace_dir_for(scope, workspace_root=self.workspace_root)
        self._run_shellctl(
            script=f"mkdir -p {shlex.quote(ws_dir)}",
            cwd=self.workspace_root,
            timeout=15.0,
        )
        if scope.is_persistent and self.state_store is not None and self.storage is not None:
            state = self.state_store.load_state(scope)
            if (
                state is not None
                and state.status == SandboxStatus.HIBERNATED
                and state.state_key
                and self.storage.exists(state.state_key)
            ):
                archive_bytes = self.storage.load_once(state.state_key)
                if len(archive_bytes) > _MAX_ARCHIVE_BYTES:
                    logger.warning("Skipping oversized hibernated sandbox archive: %s bytes", len(archive_bytes))
                else:
                    b64 = base64.b64encode(archive_bytes).decode("ascii")
                    restore_script = (
                        f"mkdir -p {shlex.quote(ws_dir)} && "
                        f"printf '%s' {shlex.quote(b64)} | base64 -d | tar -xzf - -C {shlex.quote(ws_dir)}"
                    )
                    self._run_shellctl(script=restore_script, cwd=self.workspace_root, timeout=30.0)
                    self.state_store.save_state(scope, state_key=state.state_key, status=SandboxStatus.ACTIVE)

        return SandboxHandle(
            handle_id=ws_dir,
            layout=SandboxLayout(home_dir=self.home_dir, workspace_dir=ws_dir),
            backend_kind=self.backend_kind,
        )

    def exec_command(
        self,
        handle: SandboxHandle,
        *,
        script: str,
        cwd: str | None = None,
        timeout: float = 60.0,
    ) -> SandboxExecResult:
        """Execute ``script`` inside ``handle`` via local shellctl."""
        if not script.strip():
            raise ValueError("script must be non-empty")
        target_cwd = cwd or handle.layout.workspace_dir
        return self._run_shellctl(script=script, cwd=target_cwd, timeout=timeout)

    def hibernate(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Archive workspace contents to ``StoragePort`` and free the live directory."""
        ws_dir, archive_key = workspace_dir_for(scope, workspace_root=self.workspace_root)
        if handle is not None:
            ws_dir = handle.layout.workspace_dir
        if not scope.is_persistent or self.storage is None or not archive_key:
            return "Sandbox hibernation skipped (storage unavailable)."
        check = self._run_shellctl(
            script=(
                f"if [ -d {shlex.quote(ws_dir)} ]; then "
                f"tar -czf - -C {shlex.quote(ws_dir)} . | base64 | tr -d '\\n'; "
                f"fi"
            ),
            cwd=self.workspace_root,
            timeout=45.0,
        )
        b64_output = check.output.strip()
        if b64_output:
            archive_bytes = base64.b64decode(b64_output)
            if len(archive_bytes) <= _MAX_ARCHIVE_BYTES:
                self.storage.save(archive_key, archive_bytes)
                self._run_shellctl(
                    script=f"rm -rf {shlex.quote(ws_dir)}",
                    cwd=self.workspace_root,
                    timeout=15.0,
                )
                if self.state_store is not None:
                    self.state_store.save_state(scope, state_key=archive_key, status=SandboxStatus.HIBERNATED)
                return f"Hibernated sandbox ({len(archive_bytes)} bytes archived)."
        return "Sandbox workspace was empty; nothing archived."

    def destroy(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Remove the scoped workspace directory idempotently."""
        ws_dir = handle.layout.workspace_dir if handle is not None else workspace_dir_for(
            scope, workspace_root=self.workspace_root
        )[0]
        try:
            self._run_shellctl(
                script=f"rm -rf {shlex.quote(ws_dir)}",
                cwd=self.workspace_root,
                timeout=15.0,
            )
        except Exception as exc:
            raise SandboxDestroyError(f"Failed removing local sandbox workspace '{ws_dir}': {exc}") from exc
        if self.state_store is not None:
            self.state_store.save_state(scope, state_key=None, status=SandboxStatus.DESTROYED)
        return "Ephemeral sandbox cleaned up."


__all__ = [
    "LocalShellctlSandboxBackend",
    "workspace_dir_for",
]
