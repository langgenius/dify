"""Run-scoped DTOs for the Dify shell layer.

Server-only Agent Stub and redaction settings are injected by the runtime
services. The Sandbox dependency supplies the active shellctl data plane.
Product-level fields carry Agent Soul workspace settings (CLI tool bootstrap
commands, normal environment variables, secret environment variable names).
The optional ``difyctl_token`` field is a run-scoped plaintext credential
supplied by Dify API exclusively for server-side reverse-tunnel memory binding;
it is never written into sandbox env vars, files, bootstrap scripts, or
``AgentSoulConfig`` / DSL exports.
"""

import re
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator


_ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DifyShellEnvVarConfig(BaseModel):
    """One shell environment variable exported for every sandbox command."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    value: str = ""

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _ENV_NAME_PATTERN.fullmatch(value):
            raise ValueError("env var name must be a valid shell identifier")
        return value


class DifyShellSecretRefConfig(BaseModel):
    """Name of a secret env var expected to be supplied by the sandbox host."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    ref: str | None = Field(default=None, max_length=255)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _ENV_NAME_PATTERN.fullmatch(value):
            raise ValueError("secret env var name must be a valid shell identifier")
        return value


class DifyShellCliToolConfig(BaseModel):
    """One CLI tool declaration that can bootstrap itself in the sandbox."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=255)
    install_commands: list[str] = Field(default_factory=list)
    env: list[DifyShellEnvVarConfig] = Field(default_factory=list)
    secret_refs: list[DifyShellSecretRefConfig] = Field(default_factory=list)

    @field_validator("install_commands")
    @classmethod
    def _reject_blank_install_commands(cls, value: list[str]) -> list[str]:
        return [command for command in (item.strip() for item in value) if command]


class DifyShellLayerConfig(BaseModel):
    """Run configuration for the Sandbox-backed Dify Shell layer.

    ``difyctl_token`` is a server-side credential kept out of ``repr()``,
    sandbox environment variables, and persisted Agent Soul configs.
    """

    runtime: str = "runtime"
    execution_context: str | None = "execution_context"

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    cli_tools: list[DifyShellCliToolConfig] = Field(default_factory=list)
    env: list[DifyShellEnvVarConfig] = Field(default_factory=list)
    secret_refs: list[DifyShellSecretRefConfig] = Field(default_factory=list)
    redact_patterns: list[str] = Field(default_factory=list)
    output_directory: str | None = Field(
        default=None, pattern=r"^outputs/[0-9a-f-]{36}$", exclude_if=lambda value: value is None
    )
    difyctl_token: str | None = Field(default=None, repr=False)

    # Minimal harness profile: expose only ``shell_run`` to the model and omit
    # the shell tool guide from instructions; workspace facts remain.
    expose_shell_run_only: bool = False

    # Per-run upper bound for model-requested shell timeouts, in seconds. The
    # Agent Soul harness config owns the product range (default 3600, max 24h);
    # le=86400 mirrors the shellctl transport hard bound so a buggy caller cannot
    # set a ceiling the transport would silently clamp.
    timeout_ceiling_seconds: float = Field(default=3600.0, gt=0, le=86400.0)


__all__ = [
    "DifyShellCliToolConfig",
    "DifyShellEnvVarConfig",
    "DifyShellLayerConfig",
    "DifyShellSecretRefConfig",
]
