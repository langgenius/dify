"""The public half of the keys Dify signs KnowledgeFS capability tokens with, current and previous."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PublicKey:
    """One RSA signing key as a JSON Web Key; the private parameters are never part of it."""

    kid: str
    kty: str
    alg: str
    use: str
    n: str
    e: str


class PublicKeySource(Protocol):
    def public_keys(self) -> tuple[PublicKey, ...] | None:
        """The keys, or None when this deployment signs no capability tokens.

        Raises ``CapabilityKeysUnavailableError`` when signing is configured but cannot be loaded.
        """
        ...
