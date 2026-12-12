"""The ``auth:token:{hash}`` lookup cache, shared with the enterprise Go server, which reads and writes the same key."""

from typing import Protocol

TOKEN_CACHE_KEY_FMT = "auth:token:{hash}"


class TokenCacheClient(Protocol):
    def delete(self, *names: str | bytes) -> object: ...


def invalidate_oauth_token_cache(client: TokenCacheClient, token_hash: str) -> None:
    """Drop the cached lookup of ``token_hash``; every writer that revokes or rotates a row calls it."""
    client.delete(TOKEN_CACHE_KEY_FMT.format(hash=token_hash))
