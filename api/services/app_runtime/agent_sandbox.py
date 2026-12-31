"""Host-owned native Sandbox manager for pure-workflow AgentLoop execution.

Delegates all physical sandbox lifecycle operations (provisioning, wake/acquire,
command execution, hibernation, and destruction) to an ``AgentSandboxBackend``
implementation — supporting both ``LocalShellctlSandboxBackend`` and
``EnterpriseGatewaySandboxBackend`` (plus custom registered backends) through a
single backend-neutral contract.
"""

from __future__ import annotations

import base64
import io
import json
import posixpath
import shlex
import tarfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import JsonValue

from configs.extra.agent_sandbox_config import AgentSandboxConfig
from services.app_runtime import Run, ToolOutputEvent
from services.app_runtime.sandbox import (
    AgentSandboxBackend,
    HybridSandboxStateStore,
    SandboxHandle,
    SandboxMode,
    SandboxScope,
    StoragePort,
    create_agent_sandbox_backend,
)

_MAX_ARCHIVE_BYTES = 20 << 20  # 20 MiB skills archive cap


@dataclass(frozen=True, slots=True)
class MaterializedSkillBundle:
    """Host-loaded workspace Managed Skill files ready to initialize into a sandbox."""

    skill_id: str
    name: str
    display_name: str
    description: str
    hash_code: str = ""
    files: Mapping[str, bytes] = field(default_factory=dict)


def _safe_relpath(raw: str) -> str:
    """Normalize a relative sandbox path and reject traversal outside the workspace.

    Preconditions:
    - ``raw`` is a non-empty relative path string.

    Postconditions:
    - Returns a normalized relative POSIX path with no leading ``/`` or ``..`` traversal.
    """
    cleaned = raw.strip().lstrip("/")
    if not cleaned:
        raise ValueError("Path must be non-empty")
    normalized = posixpath.normpath(cleaned)
    if normalized == "." or normalized.startswith("..") or "/../" in normalized:
        raise ValueError(f"Path escapes sandbox workspace: {raw}")
    return normalized


def _parse_sandbox_mode(raw: object) -> SandboxMode:
    value = str(raw or SandboxMode.EPHEMERAL).strip().lower()
    if value == SandboxMode.PERSISTENT:
        return SandboxMode.PERSISTENT
    return SandboxMode.EPHEMERAL


@dataclass
class AgentSandboxManager:
    """Executes AgentLoop sandbox tools against any ``AgentSandboxBackend`` implementation."""

    backend: AgentSandboxBackend
    skill_loader: Callable[[Run, list[str]], list[MaterializedSkillBundle]] | None = None

    @classmethod
    def from_config(
        cls,
        *,
        run: Run,
        config: AgentSandboxConfig | None = None,
        load_sandbox_state: Callable[..., Any] | None = None,
        save_sandbox_state: Callable[..., Any] | None = None,
        redis_client: Any = None,
        storage: StoragePort | Any = None,
        skill_loader: Callable[[Run, list[str]], list[MaterializedSkillBundle]] | None = None,
    ) -> AgentSandboxManager:
        """Build an ``AgentSandboxManager`` wired to the deployment-selected backend."""
        state_store = HybridSandboxStateStore(
            run=run,
            load_persistent_state=load_sandbox_state,
            save_persistent_state=save_sandbox_state,
            redis_client=redis_client,
        )
        backend = create_agent_sandbox_backend(
            config=config,
            state_store=state_store,
            storage=storage,
        )
        return cls(backend=backend, skill_loader=skill_loader)

    def _materialize_skills(
        self,
        *,
        run: Run,
        handle: SandboxHandle,
        skill_ids: list[str],
    ) -> list[JsonValue]:
        """Extract pinned workspace Managed Skills into ``<workspace_dir>/.skills/<name>/``."""
        if not skill_ids or self.skill_loader is None:
            return []
        bundles = self.skill_loader(run, skill_ids)
        if not bundles:
            return []
        ws_dir = handle.layout.workspace_dir
        tar_buf = io.BytesIO()
        catalog: list[JsonValue] = []
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
            for bundle in sorted(bundles, key=lambda b: (b.name, b.skill_id)):
                safe_name = _safe_relpath(bundle.name or bundle.skill_id).replace("/", "_")
                file_list: list[JsonValue] = []
                for raw_path, raw_bytes in sorted(bundle.files.items()):
                    rel: str | None = None
                    try:
                        rel = _safe_relpath(raw_path)
                    except ValueError:
                        rel = None
                    if rel is not None:
                        arcname = f".skills/{safe_name}/{rel}"
                        info = tarfile.TarInfo(name=arcname)
                        info.size = len(raw_bytes)
                        info.mode = 0o755 if rel.endswith(".sh") else 0o644
                        tar.addfile(info, io.BytesIO(raw_bytes))
                        file_list.append(rel)
                catalog.append(
                    {
                        "skill_id": bundle.skill_id,
                        "name": safe_name,
                        "display_name": bundle.display_name or safe_name,
                        "description": bundle.description,
                        "path": f".skills/{safe_name}",
                        "files": file_list,
                    }
                )
        archive_bytes = tar_buf.getvalue()
        if len(archive_bytes) > _MAX_ARCHIVE_BYTES:
            raise ValueError("Materialized skills archive exceeds size limit")
        b64 = base64.b64encode(archive_bytes).decode("ascii")
        extract_script = (
            f"mkdir -p {shlex.quote(ws_dir)} && "
            f"printf '%s' {shlex.quote(b64)} | base64 -d | tar -xzf - -C {shlex.quote(ws_dir)}"
        )
        res = self.backend.exec_command(handle, script=extract_script, cwd=ws_dir, timeout=30.0)
        if res.exit_code != 0:
            raise RuntimeError(f"Failed initializing skills in sandbox: {res.output}")
        return catalog

    def invoke(
        self,
        *,
        run: Run,
        tool_name: str,
        parameters: Mapping[str, JsonValue],
        conversation_id: str | None = None,
    ) -> Iterator[ToolOutputEvent]:
        """Execute a sandbox tool or lifecycle command and yield ``ToolOutputEvent`` items."""
        mode = _parse_sandbox_mode(parameters.get("__sandbox_mode__"))
        context_id = str(parameters.get("__sandbox_context_id__") or "default")
        raw_timeout = parameters.get("__sandbox_timeout__")
        cmd_timeout = float(raw_timeout) if isinstance(raw_timeout, (int, float, str)) else 60.0
        raw_snapshot_ref = parameters.get("__sandbox_home_snapshot_ref__")
        home_snapshot_ref = str(raw_snapshot_ref) if isinstance(raw_snapshot_ref, str) and raw_snapshot_ref else None
        scope = SandboxScope(
            tenant_id=run.revision.tenant_id,
            app_id=run.revision.app_id,
            run_id=run.run_id,
            conversation_id=conversation_id,
            context_id=context_id,
            mode=mode,
            home_snapshot_ref=home_snapshot_ref,
        )

        if tool_name == "sandbox_lifecycle":
            action = str(parameters.get("action") or "cleanup")
            if action == "init":
                handle = self.backend.ensure_ready(scope)
                raw_ids = parameters.get("__sandbox_skill_ids__")
                skill_ids = (
                    [str(sid) for sid in raw_ids if isinstance(sid, str) and sid]
                    if isinstance(raw_ids, list)
                    else []
                )
                catalog = self._materialize_skills(run=run, handle=handle, skill_ids=skill_ids)
                yield ToolOutputEvent(
                    event_type="json",
                    text=f"Initialized {len(catalog)} managed skill(s) in sandbox.",
                    payload={"json_object": {"skills": catalog}},
                )
                return
            if action == "hibernate" and scope.is_persistent:
                msg = self.backend.hibernate(scope)
                yield ToolOutputEvent(event_type="text", text=msg)
                return
            msg = self.backend.destroy(scope)
            yield ToolOutputEvent(event_type="text", text=msg)
            return

        handle = self.backend.ensure_ready(scope)
        ws_dir = handle.layout.workspace_dir

        if tool_name == "sandbox_exec":
            script = str(parameters.get("script") or "")
            if not script.strip():
                raise ValueError("sandbox_exec requires a non-empty script")
            rel_cwd = str(parameters.get("cwd") or "").strip()
            target_cwd = f"{ws_dir}/{_safe_relpath(rel_cwd)}" if rel_cwd else ws_dir
            # Redirect stderr to stdout (`exec 2>&1`) so shellctl stdio mode returns full
            # tracebacks and error diagnostics instead of silently dropping stderr.
            wrapped = (
                f"exec 2>&1\n"
                f"mkdir -p {shlex.quote(target_cwd)} && cd {shlex.quote(target_cwd)}\n"
                f"{script}"
            )
            res = self.backend.exec_command(handle, script=wrapped, cwd=ws_dir, timeout=cmd_timeout)
            formatted = f"exit_code={res.exit_code}\n{res.output}".strip()
            yield ToolOutputEvent(
                event_type="json",
                text=formatted,
                payload={
                    "json_object": {
                        "exit_code": res.exit_code,
                        "output": res.output,
                        "truncated": res.truncated,
                    }
                },
            )
            return

        if tool_name == "sandbox_read_file":
            rel_path = _safe_relpath(str(parameters.get("path") or ""))
            full_path = f"{ws_dir}/{rel_path}"
            quoted_path = shlex.quote(full_path)
            res = self.backend.exec_command(
                handle,
                script=f"exec 2>&1\nif [ ! -f {quoted_path} ]; then echo 'File not found'; exit 1; fi\ncat {quoted_path}",
                cwd=ws_dir,
                timeout=15.0,
            )
            if res.exit_code != 0:
                raise ValueError(f"Unable to read '{rel_path}': {res.output or 'not found'}")
            yield ToolOutputEvent(event_type="text", text=res.output)
            return

        if tool_name == "sandbox_write_file":
            rel_path = _safe_relpath(str(parameters.get("path") or ""))
            content = str(parameters.get("content") or "")
            full_path = f"{ws_dir}/{rel_path}"
            parent_dir = posixpath.dirname(full_path)
            b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
            script = (
                f"exec 2>&1\n"
                f"mkdir -p {shlex.quote(parent_dir)} && "
                f"printf '%s' {shlex.quote(b64)} | base64 -d > {shlex.quote(full_path)} && "
                f"wc -c < {shlex.quote(full_path)}"
            )
            res = self.backend.exec_command(handle, script=script, cwd=ws_dir, timeout=20.0)
            if res.exit_code != 0:
                raise RuntimeError(f"Failed writing '{rel_path}': {res.output}")
            written_bytes = res.output.strip()
            yield ToolOutputEvent(
                event_type="text",
                text=json.dumps({"path": rel_path, "bytes_written": int(written_bytes or len(content))}),
            )
            return

        raise ValueError(f"Unsupported sandbox tool: {tool_name}")


__all__ = [
    "AgentSandboxManager",
    "MaterializedSkillBundle",
    "StoragePort",
]
