"""Temporary, provider-scoped caller headers for standalone Agent App turns."""

import logging
from collections.abc import Callable, Generator, Mapping
from contextlib import ExitStack, contextmanager
from typing import Protocol
from uuid import uuid4

from dify_agent.layers.dify_core_tools import DifyCoreToolsLayerConfig
from dify_agent.protocol import CreateRunRequest
from pydantic import BaseModel, Field

from clients.agent_backend import DIFY_CORE_TOOLS_LAYER_ID
from core.app.entities.app_invoke_entities import DifyRunContext
from domain.agent.mcp_headers import HeaderSource, capture
from services.errors.agent_inner import AgentToolInvocationFailedError

logger = logging.getLogger(__name__)

# One default Agent run plus a minute of grace if the API worker exits without cleanup.
_TTL_SECONDS = 3660
_UNAVAILABLE = "MCP caller headers are unavailable."


class _Cache(Protocol):
    def set(self, name: str, value: str, *, ex: int, nx: bool) -> object: ...
    def get(self, name: str) -> object: ...
    def delete(self, name: str, /) -> object: ...


class _Binding(BaseModel):
    token: str
    tenant_id: str
    app_id: str
    user_id: str
    user_from: str
    provider_id: str
    values: dict[str, str] = Field(repr=False)

    def matches(self, caller: DifyRunContext, provider_id: str, token: str) -> bool:
        """Accept a decrypted record only for its original reference, principal, app and provider."""
        return (
            self.token == token
            and self.tenant_id == caller.tenant_id
            and self.app_id == caller.app_id
            and self.user_id == caller.user_id
            and self.user_from == caller.user_from.value
            and self.provider_id == provider_id
        )


class MCPHeaderBindings:
    """Redis adapter. Only ciphertext enters Redis, and only a random reference leaves the API."""

    def __init__(self, cache: _Cache, encrypt: Callable[[str, str], str], decrypt: Callable[[str, str], str]) -> None:
        """Use tenant encryption and a cache supporting atomic creation with expiry."""
        self._cache = cache
        self._encrypt = encrypt
        self._decrypt = decrypt

    @contextmanager
    def bind(
        self,
        request: CreateRunRequest,
        caller: DifyRunContext,
        headers: HeaderSource,
        templates: Callable[[str, str], Mapping[str, str]],
    ) -> Generator[CreateRunRequest]:
        """Prepare a detached run config and revoke all created references on every exit.

        The input must be an API-prepared turn. Look up each resolved MCP provider once.
        Never attach request values to a model argument, trace, or reusable session snapshot.
        """
        with ExitStack() as cleanup:
            layers = list(request.composition.layers)
            changed = False
            for index, layer in enumerate(layers):
                if layer.name == DIFY_CORE_TOOLS_LAYER_ID:
                    config = DifyCoreToolsLayerConfig.model_validate(layer.config)
                    refs: dict[str, str | None] = {}
                    for tool in config.tools:
                        if tool.provider_type == "mcp":
                            provider = tool.provider_id
                            if provider not in refs:
                                values = capture(templates(caller.tenant_id, provider), headers)
                                refs[provider] = (
                                    None if values is None else self._save(caller, provider, values, cleanup)
                                )
                            tool.mcp_header_token = refs[provider]
                    if any(refs.values()):
                        changed = True
                        layers[index] = layer.model_copy(update={"config": config.model_dump(mode="json")})
            if not changed:
                yield request
            else:
                composition = request.composition.model_copy(update={"layers": layers})
                yield request.model_copy(update={"composition": composition})

    def _save(self, caller: DifyRunContext, provider: str, values: dict[str, str], cleanup: ExitStack) -> str:
        """Create a fresh expiring reference or abort before dispatch, hiding underlying errors."""
        token = uuid4().hex
        key = f"agent:mcp-headers:{token}"
        record = _Binding(
            token=token,
            tenant_id=caller.tenant_id,
            app_id=caller.app_id,
            user_id=caller.user_id,
            user_from=caller.user_from.value,
            provider_id=provider,
            values=values,
        )
        try:
            ciphertext = self._encrypt(caller.tenant_id, record.model_dump_json())
            if not self._cache.set(key, ciphertext, ex=_TTL_SECONDS, nx=True):
                raise ValueError
        except Exception:
            raise AgentToolInvocationFailedError(_UNAVAILABLE) from None
        cleanup.callback(self._delete, key)
        return token

    def load(self, caller: DifyRunContext, provider: str, token: str) -> dict[str, str]:
        """Read one admitted provider's values without renewing expiry or falling back to another caller."""
        try:
            raw = self._cache.get(f"agent:mcp-headers:{token}")
            if not isinstance(raw, bytes | str):
                raise ValueError
            ciphertext = raw.decode() if isinstance(raw, bytes) else raw
            record = _Binding.model_validate_json(self._decrypt(caller.tenant_id, ciphertext))
            if not record.matches(caller, provider, token):
                raise ValueError
            return record.values
        except Exception:
            raise AgentToolInvocationFailedError(_UNAVAILABLE) from None

    def _delete(self, key: str) -> None:
        """Best-effort revocation. Expiry remains in force if cleanup fails."""
        try:
            self._cache.delete(key)
        except Exception:
            logger.warning("Could not remove an MCP caller header binding.")
