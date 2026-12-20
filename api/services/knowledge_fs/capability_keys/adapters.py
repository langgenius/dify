"""Public keys read from the configured capability issuer."""

from collections.abc import Callable
from typing import Protocol

from pydantic import TypeAdapter

from services.knowledge_fs.capability_keys.contracts import PublicKey
from services.knowledge_fs.capability_keys.errors import CapabilityKeysUnavailableError
from services.knowledge_fs_capability import CapabilityPublicJwks, KnowledgeFSCapabilityConfigurationError

_PUBLIC_KEYS = TypeAdapter(tuple[PublicKey, ...])


class _PublishingIssuer(Protocol):
    def public_jwks(self) -> CapabilityPublicJwks: ...


class ConfiguredPublicKeySource:
    def __init__(self, *, load_issuer: Callable[[], _PublishingIssuer | None]) -> None:
        # Built per call, as the console route always did, so a configuration change needs no restart.
        self._load_issuer = load_issuer

    def public_keys(self) -> tuple[PublicKey, ...] | None:
        try:
            issuer = self._load_issuer()
        except KnowledgeFSCapabilityConfigurationError as error:
            raise CapabilityKeysUnavailableError(
                "Agent Knowledge Base capability issuance is not configured"
            ) from error
        if issuer is None:
            return None
        return _PUBLIC_KEYS.validate_python(issuer.public_jwks()["keys"])
