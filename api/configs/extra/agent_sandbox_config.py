from __future__ import annotations

from enum import StrEnum

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings


class AgentSandboxBackendKind(StrEnum):
    """Supported built-in AgentLoop sandbox backend implementations."""

    LOCAL = "local"
    ENTERPRISE = "enterprise"


class AgentSandboxConfig(BaseSettings):
    """Deployment-level sandbox backend settings for pure-workflow AgentLoop execution.

    Maintains environment-variable compatibility with legacy ``DIFY_AGENT_*``
    local and Enterprise Sandbox Gateway deployments while introducing clean
    ``AGENT_SANDBOX_*`` names.
    """

    AGENT_SANDBOX_BACKEND: str = Field(
        default=AgentSandboxBackendKind.LOCAL,
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_BACKEND",
            "DIFY_AGENT_RUNTIME_BACKEND",
        ),
        description="Selected AgentLoop sandbox backend kind (e.g. 'local' or 'enterprise').",
    )

    AGENT_SANDBOX_LOCAL_ENDPOINT: str = Field(
        default="http://local_sandbox:5004",
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_LOCAL_ENDPOINT",
            "AGENT_LOOP_SANDBOX_URL",
            "DIFY_AGENT_LOCAL_SANDBOX_ENDPOINT",
            "DIFY_AGENT_LOCAL_SANDBOX_URL",
            "DIFY_AGENT_SHELLCTL_ENTRYPOINT",
        ),
        description="Base HTTP URL of the local shellctl sandbox daemon.",
    )

    AGENT_SANDBOX_LOCAL_AUTH_TOKEN: str = Field(
        default="",
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_LOCAL_AUTH_TOKEN",
            "AGENT_LOOP_SANDBOX_TOKEN",
            "DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN",
            "DIFY_AGENT_SHELLCTL_AUTH_TOKEN",
            "SHELLCTL_AUTH_TOKEN",
        ),
        description="Bearer auth token for the local shellctl sandbox daemon.",
    )

    AGENT_SANDBOX_LOCAL_WORKSPACE_ROOT: str = Field(
        default="/workspace",
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_LOCAL_WORKSPACE_ROOT",
            "DIFY_AGENT_LOCAL_SANDBOX_WORKSPACE_ROOT",
        ),
        description="Root workspace directory inside the shared local shellctl sandbox.",
    )

    AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_ENTERPRISE_GATEWAY_ENDPOINT",
            "DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_ENDPOINT",
        ),
        description="Base HTTP(S) URL of the Dify Enterprise Sandbox Gateway.",
    )

    AGENT_SANDBOX_ENTERPRISE_GATEWAY_AUTH_TOKEN: str = Field(
        default="",
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_ENTERPRISE_GATEWAY_AUTH_TOKEN",
            "DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_AUTH_TOKEN",
        ),
        description="Shared inner API key / auth token for the Enterprise Sandbox Gateway.",
    )

    AGENT_SANDBOX_ENTERPRISE_GATEWAY_TIMEOUT: float = Field(
        default=30.0,
        gt=0,
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_ENTERPRISE_GATEWAY_TIMEOUT",
            "DIFY_AGENT_ENTERPRISE_SANDBOX_GATEWAY_TIMEOUT",
        ),
        description="HTTP timeout (seconds) for Enterprise Sandbox Gateway control-plane requests.",
    )

    AGENT_SANDBOX_ENTERPRISE_PROXY_TIMEOUT: float = Field(
        default=60.0,
        gt=0,
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_ENTERPRISE_PROXY_TIMEOUT",
            "DIFY_AGENT_ENTERPRISE_SANDBOX_PROXY_TIMEOUT",
        ),
        description="HTTP timeout (seconds) for Enterprise Sandbox Gateway proxied shellctl calls.",
    )

    AGENT_SANDBOX_ENTERPRISE_SNAPSHOT_TIMEOUT: float = Field(
        default=35.0,
        gt=0,
        validation_alias=AliasChoices(
            "AGENT_SANDBOX_ENTERPRISE_SNAPSHOT_TIMEOUT",
            "DIFY_AGENT_ENTERPRISE_SANDBOX_SNAPSHOT_TIMEOUT",
        ),
        description="HTTP timeout (seconds) for Enterprise Sandbox Gateway home snapshot calls.",
    )
