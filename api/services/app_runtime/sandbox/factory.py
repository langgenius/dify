"""Factory and extension registry for pluggable AgentLoop sandbox backends."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from configs.extra.agent_sandbox_config import AgentSandboxBackendKind, AgentSandboxConfig
from services.app_runtime.sandbox.enterprise import EnterpriseGatewaySandboxBackend
from services.app_runtime.sandbox.local import LocalShellctlSandboxBackend
from services.app_runtime.sandbox.protocols import AgentSandboxBackend, SandboxStateStore

SandboxBackendBuilder = Callable[
    [AgentSandboxConfig, SandboxStateStore | None, Any],
    AgentSandboxBackend,
]

_CUSTOM_BUILDERS: dict[str, SandboxBackendBuilder] = {}


def register_sandbox_backend(kind: str, builder: SandboxBackendBuilder) -> None:
    """Register a custom ``AgentSandboxBackend`` builder by backend kind name.

    Preconditions:
    - ``kind`` is a non-empty normalized identifier (case-insensitive).
    """
    normalized = kind.strip().lower()
    if not normalized:
        raise ValueError("Sandbox backend kind must be non-empty")
    _CUSTOM_BUILDERS[normalized] = builder


def unregister_sandbox_backend(kind: str) -> None:
    """Remove a previously registered custom sandbox backend builder."""
    _CUSTOM_BUILDERS.pop(kind.strip().lower(), None)


def _validate_http_url(value: str, *, field_name: str) -> str:
    cleaned = value.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{field_name} must be a valid http(s) URL")
    return cleaned.rstrip("/")


def create_agent_sandbox_backend(
    *,
    config: AgentSandboxConfig | None = None,
    state_store: SandboxStateStore | None = None,
    storage: Any = None,
) -> AgentSandboxBackend:
    """Construct the deployment-selected ``AgentSandboxBackend`` instance.

    Preconditions:
    - When ``config`` is omitted, loads settings via ``configs.dify_config``.
    - For ``enterprise``, ``AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT`` must be
      a valid ``http(s)`` URL.

    Postconditions:
    - Returns a ready ``AgentSandboxBackend`` implementation matching
      ``config.AGENT_SANDBOX_BACKEND``.
    """
    if config is None:
        from configs import dify_config

        cfg: AgentSandboxConfig = dify_config
    else:
        cfg = config

    kind = (cfg.AGENT_SANDBOX_BACKEND or AgentSandboxBackendKind.LOCAL).strip().lower()

    custom = _CUSTOM_BUILDERS.get(kind)
    if custom is not None:
        return custom(cfg, state_store, storage)

    if kind == AgentSandboxBackendKind.ENTERPRISE:
        endpoint = cfg.AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT or ""
        if not endpoint.strip():
            raise ValueError(
                "AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT (or DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_ENDPOINT) "
                "is required when AGENT_SANDBOX_BACKEND='enterprise'"
            )
        normalized_endpoint = _validate_http_url(
            endpoint,
            field_name="AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT",
        )
        return EnterpriseGatewaySandboxBackend(
            gateway_endpoint=normalized_endpoint,
            auth_token=cfg.AGENT_SANDBOX_ENTERPRISE_GATEWAY_AUTH_TOKEN,
            gateway_timeout=cfg.AGENT_SANDBOX_ENTERPRISE_GATEWAY_TIMEOUT,
            proxy_timeout=cfg.AGENT_SANDBOX_ENTERPRISE_PROXY_TIMEOUT,
            snapshot_timeout=cfg.AGENT_SANDBOX_ENTERPRISE_SNAPSHOT_TIMEOUT,
            state_store=state_store,
        )

    if kind == AgentSandboxBackendKind.LOCAL:
        normalized_endpoint = _validate_http_url(
            cfg.AGENT_SANDBOX_LOCAL_ENDPOINT,
            field_name="AGENT_SANDBOX_LOCAL_ENDPOINT",
        )
        return LocalShellctlSandboxBackend(
            endpoint=normalized_endpoint,
            auth_token=cfg.AGENT_SANDBOX_LOCAL_AUTH_TOKEN,
            workspace_root=cfg.AGENT_SANDBOX_LOCAL_WORKSPACE_ROOT,
            state_store=state_store,
            storage=storage,
        )

    raise ValueError(f"Unsupported AGENT_SANDBOX_BACKEND: {kind!r}")


__all__ = [
    "SandboxBackendBuilder",
    "create_agent_sandbox_backend",
    "register_sandbox_backend",
    "unregister_sandbox_backend",
]
