"""Backend-neutral interfaces for pluggable AgentLoop sandboxes.

Invariants:
- ``AgentSandboxManager`` interacts with physical sandboxes exclusively through
  ``AgentSandboxBackend`` and ``SandboxHandle``; backend-specific transport,
  provisioning, hibernation, and snapshot mechanics stay encapsulated in each
  backend implementation.
- ``SandboxHandle`` is operation-scoped and carries the canonical POSIX
  ``SandboxLayout`` (``home_dir`` and ``workspace_dir``) used for tool execution
  and Managed Skills materialization.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable


class SandboxMode(StrEnum):
    """Lifecycle policy for an AgentLoop sandbox."""

    EPHEMERAL = "ephemeral"
    PERSISTENT = "persistent"


class SandboxStatus(StrEnum):
    """Persisted lifecycle state for a sandbox scope."""

    NONE = "none"
    ACTIVE = "active"
    HIBERNATED = "hibernated"
    DESTROYED = "destroyed"


@dataclass(frozen=True, slots=True)
class SandboxScope:
    """Tenant- and execution-scoped identity for an AgentLoop sandbox.

    Preconditions:
    - ``tenant_id``, ``app_id``, ``run_id``, and ``context_id`` are non-empty.
    - When ``mode`` is ``SandboxMode.PERSISTENT``, ``conversation_id`` identifies
      the durable conversation scope; if absent, backends degrade to run-scoped
      ephemeral isolation.
    """

    tenant_id: str
    app_id: str
    run_id: str
    conversation_id: str | None
    context_id: str
    mode: SandboxMode = SandboxMode.EPHEMERAL
    home_snapshot_ref: str | None = None

    @property
    def is_persistent(self) -> bool:
        return self.mode == SandboxMode.PERSISTENT and bool(self.conversation_id)


@dataclass(frozen=True, slots=True)
class SandboxLayout:
    """Canonical POSIX Home and Workspace directories inside a sandbox."""

    home_dir: str
    workspace_dir: str


@dataclass(frozen=True, slots=True)
class SandboxHandle:
    """Opaque reference to a ready sandbox instance returned by a backend."""

    handle_id: str
    layout: SandboxLayout
    backend_kind: str


@dataclass(frozen=True, slots=True)
class SandboxExecResult:
    """Structured result of executing a shell script inside a sandbox."""

    exit_code: int | None
    output: str
    truncated: bool = False
    job_id: str = ""


@dataclass(frozen=True, slots=True)
class PersistedSandboxState:
    """Durable state persisted across turns or HITL pause/resume boundaries."""

    state_key: str | None
    status: str


@runtime_checkable
class StoragePort(Protocol):
    """Minimal object storage interface implemented by ``extensions.ext_storage.storage``."""

    def save(self, filename: str, data: bytes) -> None: ...

    def load_once(self, filename: str) -> bytes: ...

    def exists(self, filename: str) -> bool: ...


@runtime_checkable
class SandboxStateStore(Protocol):
    """Persistence port for mapping a ``SandboxScope`` to its backend state key."""

    def load_state(self, scope: SandboxScope) -> PersistedSandboxState | None:
        """Load the persisted sandbox state for ``scope``, or ``None`` if absent."""
        ...

    def save_state(self, scope: SandboxScope, *, state_key: str | None, status: str) -> None:
        """Persist updated sandbox state for ``scope``."""
        ...


@runtime_checkable
class AgentSandboxBackend(Protocol):
    """Pluggable provider contract for AgentLoop sandboxes (Local, Enterprise, E2B, etc.).

    Implementations own:
    - Provisioning, waking, and verifying the physical sandbox for a ``SandboxScope``.
    - Executing shell scripts inside the sandbox's canonical layout.
    - Hibernating persistent sandboxes at turn end without losing workspace files.
    - Idempotently destroying ephemeral or retired sandboxes.
    """

    @property
    def backend_kind(self) -> str:
        """Stable identifier of this backend implementation (e.g. ``'local'``, ``'enterprise'``)."""
        ...

    def ensure_ready(self, scope: SandboxScope) -> SandboxHandle:
        """Provision or wake a ready sandbox for ``scope``.

        Postconditions:
        - The returned ``SandboxHandle`` points to an accessible sandbox whose
          ``layout.workspace_dir`` exists and accepts command execution.
        - Any backend-managed persistent state is updated in the configured
          ``SandboxStateStore`` when a new sandbox is created or woken.
        """
        ...

    def exec_command(
        self,
        handle: SandboxHandle,
        *,
        script: str,
        cwd: str | None = None,
        timeout: float = 60.0,
    ) -> SandboxExecResult:
        """Execute a POSIX shell script inside ``handle`` and return its bounded output.

        Preconditions:
        - ``handle`` was produced by this backend.
        - ``script`` is non-empty.
        """
        ...

    def hibernate(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Hibernate a persistent sandbox at turn end while preserving workspace state.

        Postconditions:
        - Workspace state remains recoverable by a subsequent ``ensure_ready(scope)`` call.
        - If no sandbox has been provisioned for ``scope`` yet, returns a no-op message
          without provisioning a new sandbox.
        - Returns a concise human-readable status message.
        """
        ...

    def destroy(self, scope: SandboxScope, handle: SandboxHandle | None = None) -> str:
        """Permanently delete a sandbox and clear its ephemeral/retired state.

        Postconditions:
        - Safe to retry and idempotent when the physical sandbox is already absent.
        - Returns a concise human-readable status message.
        """
        ...


@runtime_checkable
class HomeSnapshotCapableBackend(Protocol):
    """Optional extension interface for backends supporting immutable Home Snapshots.

    Compatible with the Dify Enterprise Sandbox Gateway snapshot endpoints.
    """

    def create_home_snapshot(
        self,
        *,
        handle: SandboxHandle,
        tenant_id: str,
        agent_id: str,
        home_snapshot_id: str,
    ) -> str:
        """Capture ``handle``'s home directory into an immutable snapshot and return its ref."""
        ...

    def delete_home_snapshot(self, snapshot_ref: str) -> None:
        """Idempotently delete an immutable home snapshot by ref."""
        ...


__all__ = [
    "AgentSandboxBackend",
    "HomeSnapshotCapableBackend",
    "PersistedSandboxState",
    "SandboxExecResult",
    "SandboxHandle",
    "SandboxLayout",
    "SandboxMode",
    "SandboxScope",
    "SandboxStateStore",
    "SandboxStatus",
    "StoragePort",
]
