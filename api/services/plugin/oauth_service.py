import json
import uuid
from collections.abc import Mapping
from hmac import compare_digest
from types import MappingProxyType
from typing import Any

from core.plugin.impl.base import BasePluginClient
from extensions.ext_redis import redis_client
from services.plugin.oauth_state import OAuthStateError


class OAuthProxyService(BasePluginClient):
    # Default max age for proxy context parameter in seconds
    __MAX_AGE__ = 5 * 60  # 5 minutes
    __KEY_PREFIX__ = "oauth_proxy_context:"

    @staticmethod
    def validate_plugin_context(
        context: Mapping[str, Any], *, plugin_id: str, provider: str, plugin_unique_identifier: str
    ) -> None:
        if context.get("plugin_id") != plugin_id or context.get("provider") != provider:
            raise ValueError("OAuth context belongs to another provider")
        expected_identifier = context.get("plugin_unique_identifier")
        if expected_identifier is not None and expected_identifier != plugin_unique_identifier:
            raise ValueError("Plugin changed during OAuth authorization; restart authorization")

    @staticmethod
    def create_proxy_context(
        user_id: str,
        tenant_id: str,
        plugin_id: str,
        provider: str,
        extra_data: Mapping[str, Any] = MappingProxyType({}),
        credential_id: str | None = None,
    ):
        """
        Create a proxy context for an OAuth 2.0 authorization request.

        This parameter is a crucial security measure to prevent Cross-Site Request
        Forgery (CSRF) attacks. It works by generating a unique nonce and storing it
        in a distributed cache (Redis) along with the user's session context.

        The returned nonce should be included as the 'proxy_context' parameter in the
        authorization URL. Upon callback, the `use_proxy_context` method
        is used to verify the state, ensuring the request's integrity and authenticity,
        and mitigating replay attacks.
        """
        context_id = str(uuid.uuid4())
        data = {
            **extra_data,
            "user_id": user_id,
            "plugin_id": plugin_id,
            "tenant_id": tenant_id,
            "provider": provider,
        }
        if credential_id:
            data["credential_id"] = credential_id
        redis_client.setex(
            f"{OAuthProxyService.__KEY_PREFIX__}{context_id}",
            OAuthProxyService.__MAX_AGE__,
            json.dumps(data),
        )
        return context_id

    @staticmethod
    def use_proxy_context(context_id: str):
        """
        Validate the proxy context parameter.
        This checks if the context_id is valid and not expired.
        """
        if not context_id:
            raise ValueError("context_id is required")
        key = f"{OAuthProxyService.__KEY_PREFIX__}{context_id}"
        data = redis_client.getdel(key)
        if not data:
            raise ValueError("context_id is invalid")
        return json.loads(data)

    @classmethod
    def bind_state(cls, kind: str, digest: str, context_id: str) -> str:
        """Reserve the state through expiry, including after the bound nonce has been consumed."""
        if not redis_client.set(f"{kind}_oauth_state:{digest}", context_id, nx=True, ex=cls.__MAX_AGE__):
            cls.use_proxy_context(context_id)
            raise OAuthStateError("Provider reused an OAuth state")
        return context_id

    @classmethod
    def consume_bound_context(cls, kind: str, digest: str, context_id: str | None) -> dict[str, Any]:
        """Consume a nonce exactly once, after verifying the surface, provider state and browser cookie."""
        bound = redis_client.get(f"{kind}_oauth_state:{digest}") if context_id else None
        if isinstance(bound, str):
            bound = bound.encode()
        if not context_id or not isinstance(bound, bytes) or not compare_digest(bound, context_id.encode()):
            raise OAuthStateError("Invalid OAuth attempt")
        try:
            return cls.use_proxy_context(context_id)
        except ValueError as error:
            raise OAuthStateError(str(error)) from error
