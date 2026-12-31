"""Pluggable AgentLoop sandbox backend interfaces and built-in implementations."""

from services.app_runtime.sandbox.enterprise import EnterpriseGatewaySandboxBackend
from services.app_runtime.sandbox.errors import (
    SandboxAcquireError,
    SandboxCreateError,
    SandboxDestroyError,
    SandboxError,
    SandboxLostError,
    SandboxSnapshotError,
    SandboxSnapshotTooLargeError,
)
from services.app_runtime.sandbox.factory import (
    SandboxBackendBuilder,
    create_agent_sandbox_backend,
    register_sandbox_backend,
    unregister_sandbox_backend,
)
from services.app_runtime.sandbox.local import LocalShellctlSandboxBackend, workspace_dir_for
from services.app_runtime.sandbox.protocols import (
    AgentSandboxBackend,
    HomeSnapshotCapableBackend,
    PersistedSandboxState,
    SandboxExecResult,
    SandboxHandle,
    SandboxLayout,
    SandboxMode,
    SandboxScope,
    SandboxStateStore,
    SandboxStatus,
    StoragePort,
)
from services.app_runtime.sandbox.state_store import HybridSandboxStateStore, InMemorySandboxStateStore

__all__ = [
    "AgentSandboxBackend",
    "EnterpriseGatewaySandboxBackend",
    "HomeSnapshotCapableBackend",
    "HybridSandboxStateStore",
    "InMemorySandboxStateStore",
    "LocalShellctlSandboxBackend",
    "PersistedSandboxState",
    "SandboxAcquireError",
    "SandboxBackendBuilder",
    "SandboxCreateError",
    "SandboxDestroyError",
    "SandboxError",
    "SandboxExecResult",
    "SandboxHandle",
    "SandboxLayout",
    "SandboxLostError",
    "SandboxMode",
    "SandboxScope",
    "SandboxSnapshotError",
    "SandboxSnapshotTooLargeError",
    "SandboxStateStore",
    "SandboxStatus",
    "StoragePort",
    "create_agent_sandbox_backend",
    "register_sandbox_backend",
    "unregister_sandbox_backend",
    "workspace_dir_for",
]
