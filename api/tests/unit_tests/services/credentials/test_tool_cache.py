"""Cache compatibility for credential snapshots and legacy AppRunner keys."""

import json
from unittest.mock import MagicMock

import pytest

from extensions.ext_redis import RedisClientWrapper
from services.credentials.tool_cache import ToolProviderCredentialsCache


def test_app_runner_reads_the_existing_credential_key() -> None:
    cache = ToolProviderCredentialsCache(tenant_id="tenant", provider="provider", credential_id="credential")
    assert cache.cache_key == "tool_credentials:tenant_id:tenant:provider:provider:credential_id:credential"


@pytest.mark.parametrize(("fingerprint", "expected"), [("current", {"api_key": "secret"}), ("stale", None)])
def test_get_preserves_snapshot_fingerprint_checks(
    fingerprint: str,
    expected: dict[str, str] | None,
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    """Given a snapshot entry, return credentials only for a matching fingerprint."""
    redis, commands = redis_transport
    cache = ToolProviderCredentialsCache(
        tenant_id="tenant", provider="provider", credential_id="credential", fingerprint="current", redis=redis
    )
    commands.return_value = json.dumps({"fingerprint": fingerprint, "credentials": {"api_key": "secret"}}).encode()

    assert cache.get() == expected
