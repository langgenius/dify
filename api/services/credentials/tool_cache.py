"""Tool credential cache shared by management, invocation and trusted runtime reads."""

from typing import Any, override

from core.helper.provider_cache import ProviderCredentialsCache
from extensions.ext_redis import RedisClientWrapper


class ToolProviderCredentialsCache(ProviderCredentialsCache):
    """Cache for tool provider credentials"""

    def __init__(
        self,
        tenant_id: str,
        provider: str,
        credential_id: str,
        *,
        fingerprint: str | None = None,
        redis: RedisClientWrapper | None = None,
    ) -> None:
        """Select a snapshot with a fingerprint, or the legacy entry without one.

        When no Redis wrapper is supplied, use the application wrapper.
        """
        super().__init__(redis=redis, tenant_id=tenant_id, provider=provider, credential_id=credential_id)
        self._legacy_cache_key = self.cache_key
        self._fingerprint = fingerprint
        if fingerprint is not None:
            self.cache_key += ":snapshot"

    @override
    def get(self) -> dict[str, Any] | None:
        """Return the legacy entry or a matching snapshot. Missing and mismatched snapshots yield None."""
        cached = super().get()
        if self._fingerprint is None or cached is None:
            return cached
        credentials = cached.get("credentials")
        if cached.get("fingerprint") == self._fingerprint and isinstance(credentials, dict):
            return credentials
        return None

    @override
    def set(self, config: dict[str, Any]) -> None:
        """Store the supplied values under the selected key, recording the fingerprint for snapshots."""
        if self._fingerprint is not None:
            config = {"fingerprint": self._fingerprint, "credentials": config}
        super().set(config)

    @override
    def delete(self) -> None:
        """Invalidate both entries for this credential, propagating Redis failures."""
        # Separate commands also work when Redis Cluster puts the entries in different slots.
        self._redis.delete(self._legacy_cache_key)
        self._redis.delete(f"{self._legacy_cache_key}:snapshot")

    @override
    def _generate_cache_key(self, **kwargs: Any) -> str:
        """Build the existing key from the required tenant, provider and credential identifiers."""
        tenant_id = kwargs["tenant_id"]
        provider = kwargs["provider"]
        credential_id = kwargs["credential_id"]
        return f"tool_credentials:tenant_id:{tenant_id}:provider:{provider}:credential_id:{credential_id}"
