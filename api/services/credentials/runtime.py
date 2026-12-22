"""Resolve trusted AppRunner batches in order without refreshing or changing stored credentials."""

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from services.credentials.query import ToolRuntimeCredential
from services.credentials.runtime_types import (
    InvalidRuntimeCredentialError,
    ModelSchemaLookup,
    ResolvedRuntimeCredential,
    RuntimeCredentialNotFoundError,
    RuntimeCredentialRequest,
    ToolDecryptor,
)

logger = logging.getLogger(__name__)


class RuntimeCredentialQuery(Protocol):
    """Trusted reads use exact IDs and return detached values after closing the read session."""

    def get_model_credential_config(
        self, *, workspace_id: str, providers: tuple[str, ...], credential_id: str
    ) -> str | None:
        """Return ciphertext for one matching workspace, provider and ID, or None when missing."""
        ...

    def get_tool_credential(
        self, *, workspace_id: str, providers: tuple[str, ...], credential_id: str
    ) -> ToolRuntimeCredential | None:
        """Return an exact scoped snapshot or None. An empty ID must never select the default."""
        ...


class RuntimeCredentialService:
    def __init__(
        self,
        *,
        queries: RuntimeCredentialQuery,
        load_models: Callable[[str], ModelSchemaLookup],
        load_tool: Callable[[str, str], ToolDecryptor],
        decrypt_token: Callable[[str, str], str],
    ) -> None:
        """Bind trusted readers and codecs without loading any tenant-specific state."""
        self._queries = queries
        self._load_models = load_models
        self._load_tool = load_tool
        self._decrypt_token = decrypt_token

    def resolve(
        self, *, workspace_id: str, credentials: Sequence[RuntimeCredentialRequest]
    ) -> list[ResolvedRuntimeCredential]:
        """Resolve an admitted workspace's ordered requests, stopping at the first error without partial results."""
        models = None
        result: list[ResolvedRuntimeCredential] = []
        for item in credentials:
            if item.kind == "model":
                if models is None:
                    models = self._load_models(workspace_id)
                values = self._model(workspace_id, item, models)
            elif item.kind == "tool":
                values = self._tool(workspace_id, item)
            else:
                raise InvalidRuntimeCredentialError(f"unsupported credential kind '{item.kind}'")
            result.append(ResolvedRuntimeCredential(item.credential_id, item.provider, item.kind, values))
        return result

    def _model(
        self, workspace_id: str, item: RuntimeCredentialRequest, models: ModelSchemaLookup
    ) -> Mapping[str, object]:
        """Check the provider before reading its config. Decrypt only present, non-null declared secrets."""
        schema = models(item.provider)
        if schema is None:
            raise RuntimeCredentialNotFoundError(f"provider '{item.provider}' not found")
        config = self._queries.get_model_credential_config(
            workspace_id=workspace_id, providers=schema.provider_names, credential_id=item.credential_id
        )
        if not config:
            raise RuntimeCredentialNotFoundError(f"credential '{item.credential_id}' not found")
        try:
            values = json.loads(config)
        except json.JSONDecodeError:
            raise InvalidRuntimeCredentialError(f"credential '{item.credential_id}' has invalid config") from None
        if not isinstance(values, dict):
            raise InvalidRuntimeCredentialError(f"credential '{item.credential_id}' has invalid config")
        try:
            for key in schema.secret_fields:
                if (token := values.get(key)) is not None:
                    values[key] = self._decrypt_token(workspace_id, token)
        except Exception as exc:
            raise _decrypt_error(workspace_id, item, exc) from None
        return values

    def _tool(self, workspace_id: str, item: RuntimeCredentialRequest) -> Mapping[str, object]:
        """Load the requested tool before its exact stored credential, without default selection or OAuth refresh."""
        try:
            decrypt = self._load_tool(workspace_id, item.provider)
        except Exception as exc:
            logger.warning(
                "failed to load runtime tool provider",
                extra={"provider": item.provider, "tenant_id": workspace_id, "error": type(exc).__name__},
            )
            raise RuntimeCredentialNotFoundError(f"tool provider '{item.provider}' not found") from None

        record = self._queries.get_tool_credential(
            workspace_id=workspace_id, providers=(item.provider,), credential_id=item.credential_id
        )
        if record is None:
            raise RuntimeCredentialNotFoundError(f"credential '{item.credential_id}' not found")
        try:
            return decrypt(record)
        except Exception as exc:
            raise _decrypt_error(workspace_id, item, exc) from None


def _decrypt_error(workspace_id: str, item: RuntimeCredentialRequest, exc: Exception) -> InvalidRuntimeCredentialError:
    """Log failure identity and exception class only, keeping provider error contents out of logs and responses."""
    logger.warning(
        "failed to resolve runtime %s credential",
        item.kind,
        extra={
            "credential_id": item.credential_id,
            "provider": item.provider,
            "tenant_id": workspace_id,
            "error": type(exc).__name__,
        },
    )
    return InvalidRuntimeCredentialError(f"credential '{item.credential_id}' decrypt failed")
