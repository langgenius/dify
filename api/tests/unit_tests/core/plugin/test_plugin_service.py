import datetime
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

import pytest
import zstandard
from pydantic import TypeAdapter
from redis import RedisError
from sqlalchemy.orm import Session, sessionmaker

from core.helper.model_provider_cache import ProviderCredentialsCacheType
from core.plugin.entities.plugin import PluginCategory, PluginInstallationSource
from core.plugin.entities.plugin_daemon import (
    PluginInstallTask,
    PluginInstallTaskStatus,
    PluginModelProviderDeclaration,
    PluginModelProviderEntity,
)
from core.provider_manager import ProviderConfigurationCacheSource, ProviderManager
from enums import DeploymentEdition
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod, ProviderEntity
from models.provider import Provider, ProviderCredential, ProviderType, TenantPreferredModelProvider
from services.entities.feature_entities import PluginInstallationPermissionModel, PluginInstallationScope
from services.feature_service import ProviderCatalogBilling
from tests.helpers.unit.model_provider_daemon_fixtures import ModelProviderDaemon
from tests.unit_tests.services.plugin.conftest import mock_features as mock_features  # noqa: PLC0414
from tests.unit_tests.services.plugin.conftest import mock_installer as mock_installer  # noqa: PLC0414

MODULE = "core.plugin.plugin_service"
TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "33333333-3333-3333-3333-333333333333"


@pytest.fixture(autouse=True)
def _plugin_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        MARKETPLACE_ENABLED=True,
        PLUGIN_MODEL_PROVIDERS_CACHE_TTL=86400,
        PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=True,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
    )


@pytest.fixture(autouse=True)
def _clear_parsed_provider_cache() -> Iterator[None]:
    """Keep the process-local provider cache isolated between tests."""
    from core.plugin.plugin_service import PluginService

    with PluginService._parsed_plugin_model_providers_cache_lock:
        PluginService._parsed_plugin_model_providers_cache.clear()
    yield
    with PluginService._parsed_plugin_model_providers_cache_lock:
        PluginService._parsed_plugin_model_providers_cache.clear()


def _build_provider_entity(
    provider: str = "openai",
    installation_source: PluginInstallationSource | None = PluginInstallationSource.Marketplace,
) -> PluginModelProviderDeclaration:
    return PluginModelProviderDeclaration(
        provider=f"langgenius/{provider}/{provider}",
        plugin_unique_identifier=f"langgenius/{provider}:1.0.0@checksum",
        installation_source=installation_source,
        label=I18nObject(en_US=provider.title()),
        supported_model_types=[],
        configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
    )


def _build_plugin_model_provider(
    *,
    tenant_id: str = "tenant-1",
    provider: str = "openai",
    installation_source: PluginInstallationSource | None = PluginInstallationSource.Marketplace,
) -> PluginModelProviderEntity:
    return PluginModelProviderEntity(
        id=uuid.uuid4().hex,
        created_at=datetime.datetime.now(),
        updated_at=datetime.datetime.now(),
        provider=provider,
        tenant_id=tenant_id,
        plugin_unique_identifier=f"langgenius/{provider}:1.0.0@checksum",
        plugin_id=f"langgenius/{provider}",
        installation_source=installation_source,
        declaration=ProviderEntity(
            provider=provider,
            label=I18nObject(en_US=provider.title()),
            supported_model_types=[],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
        ),
    )


def _build_install_task(*, task_id: str = "task-1", status: PluginInstallTaskStatus) -> PluginInstallTask:
    now = datetime.datetime.now()
    return PluginInstallTask(
        id=task_id,
        created_at=now,
        updated_at=now,
        status=status,
        total_plugins=1,
        completed_plugins=1 if status != PluginInstallTaskStatus.Pending else 0,
        plugins=[],
    )


def _build_remote_model_plugin(
    *, plugin_id: str = "langgenius/debug-model", plugin_unique_identifier: str = "langgenius/debug-model:1.0.0"
) -> SimpleNamespace:
    return SimpleNamespace(
        plugin_id=plugin_id,
        plugin_unique_identifier=plugin_unique_identifier,
        source=PluginInstallationSource.Remote,
    )


def _provider_cache_key(tenant_id: str, generation: int | None = None) -> str:
    if generation is None:
        return f"plugin_model_providers:tenant_id:{tenant_id}"

    return f"plugin_model_providers:tenant_id:{tenant_id}:generation:{generation}"


def _provider_generation_key(tenant_id: str) -> str:
    return f"plugin_model_providers_generation:tenant_id:{tenant_id}"


class TestFetchLatestPluginVersion:
    def test_skips_marketplace_fetch_when_disabled(self, config_overrides: Callable[..., None]) -> None:
        """Cache misses stay None; marketplace is never called when disabled."""
        config_overrides(MARKETPLACE_ENABLED=False)
        with (
            patch(f"{MODULE}.redis_client") as mock_redis,
            patch(f"{MODULE}.marketplace") as mock_marketplace,
        ):
            mock_redis.get.return_value = None  # all cache misses

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_latest_plugin_version(["langgenius/openai", "langgenius/anthropic"])

        mock_marketplace.batch_fetch_plugin_manifests.assert_not_called()
        assert result == {"langgenius/openai": None, "langgenius/anthropic": None}

    def test_calls_marketplace_fetch_when_enabled(self) -> None:
        """Cache misses trigger marketplace fetch when enabled."""
        manifest = MagicMock()
        manifest.plugin_id = "langgenius/openai"
        manifest.latest_version = "1.0.0"
        manifest.latest_package_identifier = "langgenius/openai:1.0.0@abc"
        manifest.status = "active"
        manifest.deprecated_reason = ""
        manifest.alternative_plugin_id = ""

        with (
            patch(f"{MODULE}.redis_client") as mock_redis,
            patch(f"{MODULE}.marketplace") as mock_marketplace,
        ):
            mock_redis.get.return_value = None
            mock_marketplace.batch_fetch_plugin_manifests.return_value = [manifest]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_latest_plugin_version(["langgenius/openai"])

        # The list arg is mutated by remove() after the call, so check call count + result.
        mock_marketplace.batch_fetch_plugin_manifests.assert_called_once()
        assert result["langgenius/openai"] is not None
        assert result["langgenius/openai"].version == "1.0.0"


class TestPluginModelProviderCache:
    def test_reuses_parsed_provider_payload_without_revalidating_json(self) -> None:
        """An unchanged Redis payload should pay Pydantic validation only once per process."""
        from core.plugin.plugin_service import PluginService, _provider_entities_adapter

        payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([_build_provider_entity()])
        with patch.object(
            _provider_entities_adapter,
            "validate_json",
            wraps=_provider_entities_adapter.validate_json,
        ) as validate_json:
            first = PluginService._get_or_parse_plugin_model_providers_cache_payload(payload)
            second = PluginService._get_or_parse_plugin_model_providers_cache_payload(payload)

        assert second is first
        assert validate_json.call_count == 1

    def test_changed_provider_payload_is_parsed_separately(self) -> None:
        """Content-addressing must not return stale declarations after a Redis payload change."""
        from core.plugin.plugin_service import PluginService, _provider_entities_adapter

        first_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([_build_provider_entity()])
        second_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json(
            [_build_provider_entity(provider="anthropic")]
        )
        with patch.object(
            _provider_entities_adapter,
            "validate_json",
            wraps=_provider_entities_adapter.validate_json,
        ) as validate_json:
            first = PluginService._get_or_parse_plugin_model_providers_cache_payload(first_payload)
            second = PluginService._get_or_parse_plugin_model_providers_cache_payload(second_payload)

        assert first[0].provider == "langgenius/openai/openai"
        assert second[0].provider == "langgenius/anthropic/anthropic"
        assert validate_json.call_count == 2

    def test_parsed_provider_cache_is_bounded(self) -> None:
        """Distinct provider payloads should evict least-recently-used entries."""
        from core.plugin.plugin_service import PluginService

        for index in range(PluginService.PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES + 1):
            payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json(
                [_build_provider_entity(provider=f"provider-{index}")]
            )
            PluginService._get_or_parse_plugin_model_providers_cache_payload(payload)

        assert (
            len(PluginService._parsed_plugin_model_providers_cache)
            == PluginService.PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES
        )

    def test_store_cached_plugin_model_providers_compresses_large_payload(self) -> None:
        """Large provider metadata payloads are compressed before being stored in Redis."""
        large_provider = _build_provider_entity()
        large_provider.label = I18nObject(en_US="OpenAI " * 10000)
        raw_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([large_provider])
        cache_key = _provider_cache_key("tenant-1", 0)

        with patch(f"{MODULE}.redis_client") as redis_client:
            from core.plugin.plugin_service import PluginService

            PluginService._store_cached_plugin_model_providers("tenant-1", 0, [large_provider])

        redis_client.setex.assert_called_once()
        stored_key, ttl, stored_payload = redis_client.setex.call_args.args
        assert stored_key == cache_key
        assert ttl == 86400
        assert isinstance(stored_payload, bytes)
        prefix = PluginService.PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_PREFIX
        assert stored_payload.startswith(prefix)
        assert len(stored_payload) < len(raw_payload)
        assert zstandard.decompress(stored_payload[len(prefix) :]) == raw_payload

    def test_fetch_plugin_model_providers_reads_compressed_cached_provider_without_calling_daemon(self) -> None:
        """Compressed tenant cache entries are decoded before provider schema validation."""
        cached_provider = _build_provider_entity()
        cached_provider.label = I18nObject(en_US="OpenAI " * 10000)
        cached_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([cached_provider])
        generation_key = _provider_generation_key("tenant-1")
        cache_key = _provider_cache_key("tenant-1", 0)

        from core.plugin.plugin_service import PluginService

        compressed_payload = PluginService.PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_PREFIX + zstandard.compress(
            cached_payload, level=1
        )

        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.return_value = [compressed_payload]
            client = Mock()

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]
        assert result[0].plugin_unique_identifier == "langgenius/openai:1.0.0@checksum"
        assert result[0].label.en_us == "OpenAI " * 10000
        client.fetch_model_providers.assert_not_called()
        redis_client.setex.assert_not_called()
        redis_client.get.assert_called_once_with(generation_key)
        redis_client.mget.assert_called_once_with([cache_key])

    def test_fetch_plugin_model_providers_returns_cached_provider_without_calling_daemon(
        self, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """A cached package source remains available to the system configuration guard."""
        cached_provider = _build_provider_entity(installation_source=PluginInstallationSource.Package)
        cached_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([cached_provider])
        generation_key = _provider_generation_key("tenant-1")
        cache_key = _provider_cache_key("tenant-1", 0)

        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.return_value = [cached_payload]

            from core.plugin.plugin_service import PluginService

            client = Mock()
            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]
        assert result[0].installation_source == PluginInstallationSource.Package
        provider_manager = ProviderManager(model_runtime=Mock(), session_maker=sqlite_session_factory)
        with (
            patch(
                "core.provider_manager.ext_hosting_provider.hosting_configuration.provider_map",
                {result[0].provider: SimpleNamespace(enabled=True)},
            ),
            patch("core.plugin.plugin_service.PluginService.is_plugin_verified") as is_plugin_verified,
        ):
            system_configuration = provider_manager._to_system_configuration(
                ProviderCatalogBilling("tenant-1"), result[0], []
            )

        assert system_configuration.enabled is False
        is_plugin_verified.assert_not_called()
        client.fetch_model_providers.assert_not_called()
        redis_client.setex.assert_not_called()
        redis_client.get.assert_called_once_with(generation_key)
        redis_client.mget.assert_called_once_with([cache_key])

    def test_fetch_plugin_model_providers_invalidates_legacy_cache_without_plugin_identity(self) -> None:
        """Legacy provider cache entries are refreshed before they can reach system configuration."""
        legacy_provider = ProviderEntity(
            provider="langgenius/openai/openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
        )
        legacy_payload = TypeAdapter(list[ProviderEntity]).dump_json([legacy_provider])
        generation_key = _provider_generation_key("tenant-1")
        cache_key = _provider_cache_key("tenant-1", 0)
        with (
            patch(f"{MODULE}.redis_client") as redis_client,
        ):
            redis_client.get.side_effect = [None, None, None]
            redis_client.mget.side_effect = [[legacy_payload], [None]]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        redis_client.delete.assert_called_once_with(cache_key)
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == cache_key
        assert redis_client.setex.call_args.args[1] == 86400
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]
        redis_client.get.assert_has_calls([call(generation_key), call(generation_key), call(generation_key)])
        assert redis_client.mget.call_args_list == [
            call([cache_key]),
            call([cache_key]),
        ]

    def test_fetch_plugin_model_providers_bypasses_redis_when_cache_disabled(
        self, config_overrides: Callable[..., None]
    ) -> None:
        """With the cache disabled the daemon is the only source, and Redis is never touched."""
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        with patch(f"{MODULE}.redis_client") as redis_client:
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            first = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)
            second = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert [provider.provider for provider in first] == ["langgenius/openai/openai"]
        assert [provider.provider for provider in second] == ["langgenius/openai/openai"]
        assert first[0].plugin_unique_identifier == "langgenius/openai:1.0.0@checksum"
        assert client.fetch_model_providers.call_count == 2
        assert second[0] is not first[0]
        redis_client.get.assert_not_called()
        redis_client.mget.assert_not_called()
        redis_client.setex.assert_not_called()
        redis_client.lock.assert_not_called()

    def test_fetch_plugin_model_providers_resolves_missing_installation_source(
        self, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        provider = _build_plugin_model_provider(installation_source=None)
        installation = SimpleNamespace(
            plugin_unique_identifier=provider.plugin_unique_identifier,
            source=PluginInstallationSource.Package,
        )

        from core.plugin.plugin_service import PluginService

        with (
            patch.object(
                PluginService, "list_installation_sources_from_ids", return_value=[installation]
            ) as list_installations,
        ):
            client = Mock()
            client.fetch_model_providers.return_value = [provider]

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        list_installations.assert_called_once_with("tenant-1", [provider.plugin_id])
        assert result[0].installation_source == PluginInstallationSource.Package

    def test_uncached_fetch_reuses_declarations_while_the_daemon_answers_stay_the_same(
        self, config_overrides: Callable[..., None], model_provider_daemon: ModelProviderDaemon
    ) -> None:
        """The daemon is read on every call; declarations are rebuilt only when its answers change."""
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        provider = _build_plugin_model_provider(installation_source=None)
        model_provider_daemon.serve_providers(provider)
        model_provider_daemon.serve_installations(
            {
                "plugin_unique_identifier": provider.plugin_unique_identifier,
                "source": "package",
                "declaration": {"this": "is never validated"},
            }
        )

        from core.plugin.plugin_service import PluginService

        first = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")
        second = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert [declaration.provider for declaration in first] == ["langgenius/openai/openai"]
        assert first[0].installation_source == PluginInstallationSource.Package
        assert second is first
        assert len(model_provider_daemon.listing_requests) == 2
        assert model_provider_daemon.installation_requests == [
            ("tenant-1", {"plugin_ids": [provider.plugin_id]}),
            ("tenant-1", {"plugin_ids": [provider.plugin_id]}),
        ]

    def test_uncached_fetch_rebuilds_declarations_when_the_listing_changes(
        self, config_overrides: Callable[..., None], model_provider_daemon: ModelProviderDaemon
    ) -> None:
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        openai = _build_plugin_model_provider()
        model_provider_daemon.serve_providers(openai)

        from core.plugin.plugin_service import PluginService

        before = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")
        model_provider_daemon.serve_providers(openai, _build_plugin_model_provider(provider="anthropic"))
        after = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert [declaration.provider for declaration in before] == ["langgenius/openai/openai"]
        assert [declaration.provider for declaration in after] == [
            "langgenius/openai/openai",
            "langgenius/anthropic/anthropic",
        ]
        # Sources carried by the listing need no installation lookup.
        assert model_provider_daemon.installation_requests == []

    def test_uncached_fetch_rebuilds_declarations_when_an_installation_source_changes(
        self, config_overrides: Callable[..., None], model_provider_daemon: ModelProviderDaemon
    ) -> None:
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        provider = _build_plugin_model_provider(installation_source=None)
        model_provider_daemon.serve_providers(provider)
        model_provider_daemon.serve_installations(
            {"plugin_unique_identifier": provider.plugin_unique_identifier, "source": "package"}
        )

        from core.plugin.plugin_service import PluginService

        from_package = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")
        model_provider_daemon.serve_installations(
            {"plugin_unique_identifier": provider.plugin_unique_identifier, "source": "github"}
        )
        from_github = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert from_package[0].installation_source == PluginInstallationSource.Package
        assert from_github[0].installation_source == PluginInstallationSource.Github

    def test_uncached_fetch_does_not_reuse_declarations_built_without_installation_sources(
        self, config_overrides: Callable[..., None], model_provider_daemon: ModelProviderDaemon
    ) -> None:
        """A failed source lookup yields declarations without a source, and must not hide a later success."""
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)
        provider = _build_plugin_model_provider(installation_source=None)
        model_provider_daemon.serve_providers(provider)
        model_provider_daemon.installations_body = b"not json"

        from core.plugin.plugin_service import PluginService

        without_source = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")
        model_provider_daemon.serve_installations(
            {"plugin_unique_identifier": provider.plugin_unique_identifier, "source": "marketplace"}
        )
        with_source = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert without_source[0].installation_source is None
        assert with_source[0].installation_source == PluginInstallationSource.Marketplace

    def test_uncached_fetch_keeps_only_the_most_recent_listings(
        self, config_overrides: Callable[..., None], model_provider_daemon: ModelProviderDaemon
    ) -> None:
        """The process keeps a bounded number of listings, dropping the least recently used one."""
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False)

        from core.plugin.plugin_service import PluginService

        capacity = PluginService.PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES
        listings = [(_build_plugin_model_provider(provider=f"provider-{index}"),) for index in range(capacity + 1)]

        model_provider_daemon.serve_providers(*listings[0])
        oldest = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")
        newest = oldest
        for listing in listings[1:]:
            model_provider_daemon.serve_providers(*listing)
            newest = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert PluginService.fetch_plugin_model_providers(tenant_id="tenant-1") is newest
        model_provider_daemon.serve_providers(*listings[0])
        rebuilt = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1")

        assert rebuilt is not oldest
        assert [declaration.provider for declaration in rebuilt] == [declaration.provider for declaration in oldest]
        assert len(PluginService._daemon_listing_declarations_cache) == capacity

    def test_fetch_plugin_model_providers_refetches_when_cache_read_fails(self) -> None:
        """Redis read failures do not block provider discovery for the tenant."""
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.side_effect = RedisError("redis unavailable")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        client.fetch_model_providers.assert_called_once_with("tenant-1")
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_refetches_when_cached_payload_batch_read_fails(self) -> None:
        """Redis mget failures do not block provider discovery for the tenant."""
        cache_key = _provider_cache_key("tenant-1", 0)
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.side_effect = RedisError("redis unavailable")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.mget.assert_called_once_with([cache_key])
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_returns_fresh_result_when_cache_write_fails(self) -> None:
        """Redis write failures are non-fatal after fresh provider data has been fetched."""
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.setex.side_effect = RedisError("redis unavailable")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        client.fetch_model_providers.assert_called_once_with("tenant-1")
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_waits_for_concurrent_refresh_cache_fill(self) -> None:
        """A cache miss waits for the active tenant refresh instead of stampeding the daemon."""
        cached_provider = _build_provider_entity()
        cached_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([cached_provider])
        cache_key = _provider_cache_key("tenant-1", 0)

        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.side_effect = [[None], [cached_payload]]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider(provider="anthropic")]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        redis_client.lock.assert_called_once_with(
            PluginService._get_plugin_model_providers_lock_key("tenant-1", 0),
            timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
            sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
        )
        redis_client.lock.return_value.acquire.assert_called_once_with(
            blocking=True,
            blocking_timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_TIMEOUT,
        )
        assert redis_client.mget.call_args_list == [
            call([cache_key]),
            call([cache_key]),
        ]
        redis_client.lock.return_value.release.assert_called_once()
        client.fetch_model_providers.assert_not_called()
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_falls_back_when_refresh_lock_wait_times_out(self) -> None:
        """A request should stop waiting and fetch directly instead of surfacing lock contention."""
        cache_key = _provider_cache_key("tenant-1", 0)
        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_TIMEOUT", 0),
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.lock.return_value.acquire.return_value = False
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        redis_client.lock.assert_called_once_with(
            PluginService._get_plugin_model_providers_lock_key("tenant-1", 0),
            timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
            sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
        )
        redis_client.lock.return_value.acquire.assert_called_once_with(blocking=True, blocking_timeout=0)
        redis_client.lock.return_value.release.assert_not_called()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == cache_key
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_restarts_lock_path_after_generation_changes(self) -> None:
        """Waiters re-read provider generation before trying to become the next refresh owner."""
        generation_key = _provider_generation_key("tenant-1")
        stale_cache_key = _provider_cache_key("tenant-1", 0)
        new_cache_key = _provider_cache_key("tenant-1", 1)
        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", side_effect=[100.0, 100.0, 100.5, 101.0]),
        ):
            redis_client.get.side_effect = [None, b"1", b"1", b"1", b"1"]
            redis_client.mget.side_effect = [[None], [None], [None], [None]]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider(provider="anthropic")]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert redis_client.get.call_args_list == [
            call(generation_key),
            call(generation_key),
            call(generation_key),
            call(generation_key),
            call(generation_key),
        ]
        assert redis_client.mget.call_args_list == [
            call([stale_cache_key]),
            call([new_cache_key]),
            call([new_cache_key]),
            call([new_cache_key]),
        ]
        assert redis_client.lock.call_args_list == [
            call(
                PluginService._get_plugin_model_providers_lock_key("tenant-1", 0),
                timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
                sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
            ),
            call(
                PluginService._get_plugin_model_providers_lock_key("tenant-1", 1),
                timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
                sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
            ),
        ]
        assert redis_client.lock.return_value.acquire.call_args_list == [
            call(blocking=True, blocking_timeout=2.0),
            call(blocking=True, blocking_timeout=1.5),
        ]
        assert redis_client.lock.return_value.release.call_count == 2
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == new_cache_key
        assert [provider.provider for provider in result] == ["langgenius/anthropic/anthropic"]

    def test_fetch_plugin_model_providers_falls_back_when_generation_retries_exhaust_wait_budget(self) -> None:
        """Generation retry loops share one request-local lock wait deadline before direct fetch fallback."""
        generation_key = _provider_generation_key("tenant-1")
        stale_cache_key = _provider_cache_key("tenant-1", 0)
        new_cache_key = _provider_cache_key("tenant-1", 1)

        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", side_effect=[100.0, 100.0, 102.1]),
        ):
            redis_client.get.side_effect = [None, b"1", b"1", b"1"]
            redis_client.mget.side_effect = [[None], [None], [None]]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider(provider="anthropic")]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert redis_client.get.call_args_list == [
            call(generation_key),
            call(generation_key),
            call(generation_key),
            call(generation_key),
        ]
        assert redis_client.mget.call_args_list == [
            call([stale_cache_key]),
            call([new_cache_key]),
            call([new_cache_key]),
        ]
        redis_client.lock.assert_called_once_with(
            PluginService._get_plugin_model_providers_lock_key("tenant-1", 0),
            timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
            sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
        )
        redis_client.lock.return_value.acquire.assert_called_once_with(blocking=True, blocking_timeout=2.0)
        redis_client.lock.return_value.release.assert_called_once()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == new_cache_key
        assert [provider.provider for provider in result] == ["langgenius/anthropic/anthropic"]

    def test_fetch_plugin_model_providers_releases_owned_refresh_lock_after_store(self) -> None:
        """The refresh owner releases only its token after storing provider metadata."""
        cache_key = _provider_cache_key("tenant-1", 0)

        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        redis_client.lock.assert_called_once_with(
            PluginService._get_plugin_model_providers_lock_key("tenant-1", 0),
            timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
            sleep=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
        )
        redis_client.lock.return_value.acquire.assert_called_once_with(
            blocking=True,
            blocking_timeout=PluginService.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_TIMEOUT,
        )
        assert redis_client.mget.call_args_list == [
            call([cache_key]),
            call([cache_key]),
        ]
        redis_client.lock.return_value.release.assert_called_once()
        redis_client.eval.assert_not_called()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_returns_fresh_result_when_refresh_lock_release_fails(self) -> None:
        """Release failures are logged, not allowed to hide a successful daemon refresh."""
        cache_key = _provider_cache_key("tenant-1", 0)

        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.lock.return_value.release.side_effect = RedisError("release failed")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert redis_client.mget.call_args_list == [
            call([cache_key]),
            call([cache_key]),
        ]
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_called_once()
        redis_client.lock.return_value.release.assert_called_once()
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_releases_owned_refresh_lock_when_fetch_fails(self) -> None:
        """Release failures must not hide the daemon failure that happened while owning the lock."""
        cache_key = _provider_cache_key("tenant-1", 0)

        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.lock.return_value.release.side_effect = RedisError("release failed")
            client = Mock()
            client.fetch_model_providers.side_effect = RuntimeError("daemon failed")

            from core.plugin.plugin_service import PluginService

            with pytest.raises(RuntimeError, match="daemon failed"):
                PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert redis_client.mget.call_args_list == [
            call([cache_key]),
            call([cache_key]),
        ]
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_not_called()
        redis_client.lock.return_value.release.assert_called_once()

    def test_fetch_plugin_model_providers_falls_back_when_refresh_lock_acquire_fails(self) -> None:
        """Redis acquire failures degrade to a direct daemon fetch instead of hiding provider data."""
        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.monotonic", return_value=100.0),
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.lock.return_value.acquire.side_effect = RedisError("redis unavailable")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        redis_client.lock.return_value.acquire.assert_called_once()
        redis_client.lock.return_value.release.assert_not_called()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_skips_wait_when_refresh_lock_fails(self) -> None:
        """Lock API failures should fall back directly instead of adding timeout latency."""
        with (
            patch(f"{MODULE}.redis_client") as redis_client,
            patch(f"{MODULE}.time.sleep") as sleep,
        ):
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            redis_client.lock.side_effect = RedisError("redis unavailable")
            redis_client.set.side_effect = AssertionError("raw redis set must not be used for refresh locks")
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider()]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        sleep.assert_not_called()
        redis_client.lock.assert_called_once()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        assert [provider.provider for provider in result] == ["langgenius/openai/openai"]

    def test_fetch_plugin_model_providers_caches_empty_provider_list(self) -> None:
        """An empty provider list is still a valid refresh result for single-flight waiters."""
        cache_key = _provider_cache_key("tenant-1", 0)
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.return_value = [None]
            client = Mock()
            client.fetch_model_providers.return_value = list[object]()

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert result == ()
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == cache_key
        redis_client.lock.return_value.release.assert_called_once()

    def test_fetch_plugin_model_providers_skips_cache_write_when_generation_changes_during_refresh(self) -> None:
        """A refresh that started before invalidation must not populate the newer generation cache."""
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.side_effect = [None, None, "1"]
            redis_client.mget.return_value = [None]
            client = Mock()
            client.fetch_model_providers.return_value = list[object]()

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert result == ()
        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.setex.assert_not_called()
        redis_client.lock.return_value.release.assert_called_once()

    def test_fetch_plugin_model_providers_reuses_cached_empty_provider_list(self) -> None:
        """A cached empty list should prevent repeated daemon fetches for tenants without plugin models."""
        empty_payload = TypeAdapter(list[PluginModelProviderDeclaration]).dump_json([])
        cache_key = _provider_cache_key("tenant-1", 0)

        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.return_value = None
            redis_client.mget.return_value = [empty_payload]
            client = Mock()

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        assert result == ()
        redis_client.mget.assert_called_once_with([cache_key])
        client.fetch_model_providers.assert_not_called()

    def test_invalidate_plugin_model_providers_cache_uses_redis_pipeline(self) -> None:
        with patch(f"{MODULE}.redis_client") as redis_client:
            pipe = redis_client.pipeline.return_value

            from core.plugin.plugin_service import PluginService

            PluginService.invalidate_plugin_model_providers_cache("tenant-1")

        redis_client.pipeline.assert_called_once_with(transaction=False)
        pipe.delete.assert_called_once_with(_provider_cache_key("tenant-1"))
        pipe.incr.assert_called_once_with(_provider_generation_key("tenant-1"))
        pipe.execute.assert_called_once_with()

    def test_invalidate_plugin_model_providers_cache_ignores_redis_pipeline_failure(self) -> None:
        with patch(f"{MODULE}.redis_client") as redis_client:
            pipe = redis_client.pipeline.return_value
            pipe.execute.side_effect = RedisError("redis unavailable")

            from core.plugin.plugin_service import PluginService

            PluginService.invalidate_plugin_model_providers_cache("tenant-1")

        redis_client.pipeline.assert_called_once_with(transaction=False)
        pipe.delete.assert_called_once_with(_provider_cache_key("tenant-1"))
        pipe.incr.assert_called_once_with(_provider_generation_key("tenant-1"))
        pipe.execute.assert_called_once_with()

    def test_fetch_plugin_model_providers_uses_new_generation_cache_after_generation_bump(self) -> None:
        generation_key = _provider_generation_key("tenant-1")
        new_cache_key = _provider_cache_key("tenant-1", 1)
        with patch(f"{MODULE}.redis_client") as redis_client:
            redis_client.get.side_effect = [b"1", b"1", b"1"]
            redis_client.mget.return_value = [None]
            client = Mock()
            client.fetch_model_providers.return_value = [_build_plugin_model_provider(provider="anthropic")]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_plugin_model_providers(tenant_id="tenant-1", client=client)

        client.fetch_model_providers.assert_called_once_with("tenant-1")
        redis_client.get.assert_has_calls([call(generation_key), call(generation_key), call(generation_key)])
        assert redis_client.mget.call_args_list == [
            call([new_cache_key]),
            call([new_cache_key]),
        ]
        redis_client.setex.assert_called_once()
        assert redis_client.setex.call_args.args[0] == new_cache_key
        redis_client.lock.return_value.acquire.assert_called_once()
        redis_client.lock.return_value.release.assert_called_once()
        assert [provider.provider for provider in result] == ["langgenius/anthropic/anthropic"]


class TestPluginListEndpointCounts:
    def test_list_with_total_reconciles_live_endpoint_counts_for_endpoint_plugins(self) -> None:
        """Endpoint-enabled plugins use plugin-scoped live endpoint records instead of stale daemon aggregates."""
        wecom_plugin = SimpleNamespace(
            plugin_id="langgenius/wecom-bot",
            endpoints_setups=0,
            endpoints_active=0,
            declaration=SimpleNamespace(endpoint=object()),
        )
        tool_plugin = SimpleNamespace(
            plugin_id="langgenius/openai",
            endpoints_setups=0,
            endpoints_active=0,
            declaration=SimpleNamespace(endpoint=None),
        )
        paged_plugins = SimpleNamespace(list=[wecom_plugin, tool_plugin], total=2)
        endpoints = [
            SimpleNamespace(plugin_id="langgenius/wecom-bot", enabled=True),
            SimpleNamespace(plugin_id="langgenius/wecom-bot", enabled=True),
            SimpleNamespace(plugin_id="langgenius/wecom-bot", enabled=True),
        ]

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginEndpointClient") as endpoint_client_cls,
        ):
            installer_cls.return_value.list_plugins_with_total.return_value = paged_plugins
            endpoint_client_cls.return_value.list_endpoints_for_single_plugin.return_value = endpoints

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_with_total("tenant-1", "user-1", 1, 100)

        assert result is paged_plugins
        assert wecom_plugin.endpoints_setups == 3
        assert wecom_plugin.endpoints_active == 3
        assert tool_plugin.endpoints_setups == 0
        assert tool_plugin.endpoints_active == 0
        endpoint_client_cls.return_value.list_endpoints_for_single_plugin.assert_called_once_with(
            tenant_id="tenant-1",
            user_id="user-1",
            plugin_id="langgenius/wecom-bot",
            page=1,
            page_size=PluginService.ENDPOINT_RECONCILIATION_PAGE_SIZE,
        )

    def test_list_with_total_falls_back_to_sanitized_daemon_counts_when_reconciliation_fails(self) -> None:
        """Best-effort reconciliation still clamps daemon sentinel values before returning the list response."""
        wecom_plugin = SimpleNamespace(
            plugin_id="langgenius/wecom-bot",
            endpoints_setups=-1,
            endpoints_active=-1,
            declaration=SimpleNamespace(endpoint=object()),
        )
        paged_plugins = SimpleNamespace(list=[wecom_plugin], total=1)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginEndpointClient") as endpoint_client_cls,
        ):
            installer_cls.return_value.list_plugins_with_total.return_value = paged_plugins
            endpoint_client_cls.return_value.list_endpoints_for_single_plugin.side_effect = RuntimeError(
                "endpoint daemon unavailable"
            )

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_with_total("tenant-1", "user-1", 1, 100)

        assert result is paged_plugins
        assert wecom_plugin.endpoints_setups == 0
        assert wecom_plugin.endpoints_active == 0

    def test_list_with_total_clamps_negative_daemon_counts_for_plugins_without_endpoints(self) -> None:
        """Plugins that do not expose endpoint setup APIs must still never return negative counters."""
        tool_plugin = SimpleNamespace(
            plugin_id="langgenius/openai",
            endpoints_setups=-1,
            endpoints_active=-1,
            declaration=SimpleNamespace(endpoint=None),
        )
        paged_plugins = SimpleNamespace(list=[tool_plugin], total=1)

        with patch(f"{MODULE}.PluginInstaller") as installer_cls:
            installer_cls.return_value.list_plugins_with_total.return_value = paged_plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_with_total("tenant-1", "user-1", 1, 100)

        assert result is paged_plugins
        assert tool_plugin.endpoints_setups == 0
        assert tool_plugin.endpoints_active == 0


class TestPluginCategoryList:
    def test_filtered_model_category_does_not_reconcile_from_a_partial_result(self) -> None:
        plugins = SimpleNamespace(list=[], has_more=False)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category(
                "tenant-1",
                PluginCategory.Model,
                1,
                100,
                query="openai",
                tags=[],
                language="en_US",
            )

        assert result is plugins
        invalidate_cache.assert_not_called()
        store_marker.assert_not_called()


class TestPluginModelProviderCacheInvalidation:
    def test_list_model_provider_bindings_reconciles_remote_provider_cache(self) -> None:
        """The summary binding read owns the remote marker once the full category list leaves the first-load path."""
        remote_binding = _build_remote_model_plugin()
        client = MagicMock()
        client.fetch_model_provider_bindings.return_value = [remote_binding]
        remote_plugin_marker = "langgenius/debug-model:langgenius/debug-model:1.0.0"

        with (
            patch(
                f"{MODULE}.PluginService._should_invalidate_model_provider_cache_for_remote_model_plugins",
                return_value=True,
            ) as should_invalidate,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            from core.plugin.plugin_service import PluginService

            result = PluginService.list_model_provider_bindings("tenant-1", client=client)

        assert result == [remote_binding]
        client.fetch_model_provider_bindings.assert_called_once_with("tenant-1")
        should_invalidate.assert_called_once_with("tenant-1", [remote_binding])
        invalidate_cache.assert_called_once_with("tenant-1")
        store_marker.assert_called_once_with("tenant-1", remote_plugin_marker)

    def test_get_debugging_key_does_not_invalidate_model_provider_cache(self) -> None:
        """Reading a debug key does not mean a debug runtime has registered a model provider."""
        with (
            patch(f"{MODULE}.PluginDebuggingClient") as debugging_client_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            debugging_client_cls.return_value.get_debugging_key.return_value = "debug-key"

            from core.plugin.plugin_service import PluginService

            result = PluginService.get_debugging_key("tenant-1")

        assert result == "debug-key"
        debugging_client_cls.return_value.get_debugging_key.assert_called_once_with("tenant-1")
        invalidate_cache.assert_not_called()

    def test_list_model_category_invalidates_when_remote_model_plugin_is_missing_from_provider_cache(self) -> None:
        """Remote model plugins are daemon-registered, so category reads repair a stale provider cache."""
        remote_plugin = _build_remote_model_plugin()
        remote_plugin_marker = "langgenius/debug-model:langgenius/debug-model:1.0.0"
        plugins = SimpleNamespace(list=[remote_plugin], has_more=False)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(
                f"{MODULE}.PluginService._load_cached_remote_model_plugin_marker",
                return_value=remote_plugin_marker,
            ),
            patch(
                f"{MODULE}.PluginService._load_cached_plugin_model_provider_plugin_ids",
                return_value={"langgenius/openai"},
            ),
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category("tenant-1", PluginCategory.Model, 1, 100)

        assert result is plugins
        installer_cls.return_value.list_plugins_by_category.assert_called_once_with(
            "tenant-1",
            PluginCategory.Model,
            1,
            100,
            query="",
            tags=(),
            language="en_US",
        )
        invalidate_cache.assert_called_once_with("tenant-1")
        store_marker.assert_called_once_with("tenant-1", remote_plugin_marker)

    def test_list_model_category_invalidates_when_remote_model_plugin_identity_changes(self) -> None:
        """A debug model plugin can share plugin_id with an installed plugin, so identity changes bust cache too."""
        remote_plugin = _build_remote_model_plugin(
            plugin_id="langgenius/openai",
            plugin_unique_identifier="langgenius/openai:debug",
        )
        remote_plugin_marker = "langgenius/openai:langgenius/openai:debug"
        plugins = SimpleNamespace(list=[remote_plugin], has_more=False)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(
                f"{MODULE}.PluginService._load_cached_remote_model_plugin_marker",
                return_value="langgenius/openai:langgenius/openai:1.0.0",
            ),
            patch(
                f"{MODULE}.PluginService._load_cached_plugin_model_provider_plugin_ids",
                return_value={"langgenius/openai"},
            ) as load_cached_provider_plugin_ids,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category("tenant-1", PluginCategory.Model, 1, 100)

        assert result is plugins
        invalidate_cache.assert_called_once_with("tenant-1")
        load_cached_provider_plugin_ids.assert_not_called()
        store_marker.assert_called_once_with("tenant-1", remote_plugin_marker)

    def test_list_model_category_keeps_provider_cache_when_remote_model_plugin_is_already_cached(self) -> None:
        """A connected remote model plugin should not force provider cache churn once represented."""
        remote_plugin = _build_remote_model_plugin()
        remote_plugin_marker = "langgenius/debug-model:langgenius/debug-model:1.0.0"
        plugins = SimpleNamespace(list=[remote_plugin], has_more=False)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(
                f"{MODULE}.PluginService._load_cached_remote_model_plugin_marker",
                return_value=remote_plugin_marker,
            ),
            patch(
                f"{MODULE}.PluginService._load_cached_plugin_model_provider_plugin_ids",
                return_value={"langgenius/debug-model"},
            ),
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category("tenant-1", PluginCategory.Model, 1, 100)

        assert result is plugins
        invalidate_cache.assert_not_called()
        store_marker.assert_called_once_with("tenant-1", remote_plugin_marker)

    @pytest.mark.parametrize(("page", "has_more"), [(1, True), (2, False)])
    def test_list_model_category_does_not_reconcile_partial_page(self, page: int, has_more: bool) -> None:
        """Only an unfiltered, complete first page may write the remote model marker."""
        installed_plugin = SimpleNamespace(
            plugin_id="langgenius/openai",
            plugin_unique_identifier="langgenius/openai:1.0.0",
            source=PluginInstallationSource.Marketplace,
        )
        plugins = SimpleNamespace(list=[installed_plugin], has_more=has_more)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(
                f"{MODULE}.PluginService._load_cached_remote_model_plugin_marker",
                return_value="langgenius/debug-model:langgenius/debug-model:1.0.0",
            ),
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category("tenant-1", PluginCategory.Model, page, 100)

        assert result is plugins
        invalidate_cache.assert_not_called()
        store_marker.assert_not_called()

    def test_list_model_category_complete_first_page_reconciles_remote_plugin_disconnect(self) -> None:
        installed_plugin = SimpleNamespace(
            plugin_id="langgenius/openai",
            plugin_unique_identifier="langgenius/openai:1.0.0",
            source=PluginInstallationSource.Marketplace,
        )
        plugins = SimpleNamespace(list=[installed_plugin], has_more=False)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(
                f"{MODULE}.PluginService._load_cached_remote_model_plugin_marker",
                return_value="langgenius/debug-model:langgenius/debug-model:1.0.0",
            ),
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch(f"{MODULE}.PluginService._store_cached_remote_model_plugin_marker") as store_marker,
        ):
            installer_cls.return_value.list_plugins_by_category.return_value = plugins

            from core.plugin.plugin_service import PluginService

            result = PluginService.list_by_category("tenant-1", PluginCategory.Model, 1, 100)

        assert result is plugins
        invalidate_cache.assert_called_once_with("tenant-1")
        store_marker.assert_called_once_with("tenant-1", None)

    def test_fetch_install_task_invalidates_model_provider_cache_when_finished(self) -> None:
        """Finished plugin install tasks invalidate tenant provider cache."""
        task = _build_install_task(status=PluginInstallTaskStatus.Success)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer_cls.return_value.fetch_plugin_installation_task.return_value = task

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_install_task("tenant-1", "task-1")

        assert result is task
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_fetch_install_tasks_invalidates_model_provider_cache_for_finished_tasks(self) -> None:
        """Finished tasks from task list polling also invalidate tenant provider cache."""
        task = _build_install_task(status=PluginInstallTaskStatus.Success)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer_cls.return_value.fetch_plugin_installation_tasks.return_value = [task]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_install_tasks("tenant-1", 1, 256)

        assert result == [task]
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_fetch_install_tasks_ignores_running_model_provider_cache_tasks(self) -> None:
        """Running plugin install tasks do not invalidate provider cache until they reach a terminal state."""
        task = _build_install_task(status=PluginInstallTaskStatus.Running)

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer_cls.return_value.fetch_plugin_installation_tasks.return_value = [task]

            from core.plugin.plugin_service import PluginService

            result = PluginService.fetch_install_tasks("tenant-1", 1, 256)

        assert result == [task]
        invalidate_cache.assert_not_called()

    def test_upgrade_plugin_with_marketplace_invalidates_model_provider_cache_for_tenant(self) -> None:
        """Marketplace upgrades invalidate only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.SystemFeatureService") as feature_service,
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.marketplace") as marketplace,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            feature_service.get_plugin_installation_permission.return_value = PluginInstallationPermissionModel(
                restrict_to_marketplace_only=False,
                plugin_installation_scope=PluginInstallationScope.ALL,
            )
            installer = installer_cls.return_value
            installer.fetch_plugin_manifest.return_value = MagicMock()
            decode_response = MagicMock()
            decode_response.verification = None
            installer.decode_plugin_from_identifier.return_value = decode_response
            installer.upgrade_plugin.return_value = "task-id"

            from core.plugin.plugin_service import PluginService

            result = PluginService.upgrade_plugin_with_marketplace("tenant-1", "old-uid", "new-uid")

        assert result == "task-id"
        marketplace.record_install_plugin_event.assert_called_once_with("new-uid")
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_install_from_local_pkg_invalidates_model_provider_cache_for_tenant(self) -> None:
        """Starting a plugin install invalidates only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.PluginService._check_marketplace_only_permission"),
            patch(f"{MODULE}.PluginService._check_plugin_installation_scope"),
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer = installer_cls.return_value
            decode_response = MagicMock()
            decode_response.verification = None
            installer.decode_plugin_from_identifier.return_value = decode_response
            installer.install_from_identifiers.return_value = "task-id"

            from core.plugin.plugin_service import PluginService

            result = PluginService.install_from_local_pkg(
                "tenant-1",
                [
                    "langgenius/openai:1.0.0",
                    "langgenius/tavily:1.0.0",
                ],
            )

        assert result == "task-id"
        installer.install_from_identifiers.assert_called_once_with(
            "tenant-1",
            [
                "langgenius/openai:1.0.0",
                "langgenius/tavily:1.0.0",
            ],
            PluginInstallationSource.Package,
            [
                {"plugin_unique_identifier": "langgenius/openai:1.0.0"},
                {"plugin_unique_identifier": "langgenius/tavily:1.0.0"},
            ],
        )
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_upgrade_plugin_with_github_invalidates_model_provider_cache_for_tenant(self) -> None:
        """Starting a plugin upgrade invalidates only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.PluginService._check_marketplace_only_permission"),
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer = installer_cls.return_value
            installer.upgrade_plugin.return_value = "task-id"

            from core.plugin.plugin_service import PluginService

            result = PluginService.upgrade_plugin_with_github(
                "tenant-1", "old-uid", "new-uid", "langgenius/openai", "1.0.0", "openai.difypkg"
            )

        assert result == "task-id"
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_install_from_github_invalidates_model_provider_cache_for_tenant(self) -> None:
        """GitHub installs invalidate only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.PluginService._check_marketplace_only_permission"),
            patch(f"{MODULE}.PluginService._check_plugin_installation_scope"),
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer = installer_cls.return_value
            decode_response = MagicMock()
            decode_response.verification = None
            installer.decode_plugin_from_identifier.return_value = decode_response
            installer.install_from_identifiers.return_value = "task-id"

            from core.plugin.plugin_service import PluginService

            result = PluginService.install_from_github(
                "tenant-1", "langgenius/openai:1.0.0", "langgenius/openai", "1.0.0", "openai.difypkg"
            )

        assert result == "task-id"
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_install_from_marketplace_pkg_invalidates_model_provider_cache_for_tenant(self) -> None:
        """Marketplace package installs invalidate only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.SystemFeatureService") as feature_service,
            patch(f"{MODULE}.PluginService._check_plugin_installation_scope"),
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            feature_service.get_plugin_installation_permission.return_value = SimpleNamespace(
                plugin_installation_scope=PluginInstallationScope.ALL, restrict_to_marketplace_only=False
            )
            installer = installer_cls.return_value
            installer.fetch_plugin_manifest.return_value = MagicMock()
            decode_response = MagicMock()
            decode_response.verification = None
            installer.decode_plugin_from_identifier.return_value = decode_response
            installer.install_from_identifiers.return_value = "task-id"

            from core.plugin.plugin_service import PluginService

            result = PluginService.install_from_marketplace_pkg("tenant-1", ["langgenius/openai:1.0.0"])

        assert result == "task-id"
        invalidate_cache.assert_called_once_with("tenant-1")

    def test_uninstall_invalidates_model_provider_cache_for_tenant(self) -> None:
        """Successful uninstall invalidates only the mutated tenant provider cache."""
        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = list[object]()
            installer.uninstall.return_value = True

            from core.plugin.plugin_service import PluginService

            result = PluginService.uninstall("tenant-1", "installation-1")

        assert result is True
        invalidate_cache.assert_called_once_with("tenant-1")

    @pytest.mark.parametrize(
        "sqlite_session", [(Provider, ProviderCredential, TenantPreferredModelProvider)], indirect=True
    )
    def test_uninstall_existing_plugin_invalidates_cache_after_credential_cleanup(
        self, sqlite_session: Session
    ) -> None:
        """Successful uninstall with plugin metadata also invalidates the mutated tenant provider cache."""
        plugin_id = "langgenius/openai"
        provider_name = f"{plugin_id}/openai"
        plugin = SimpleNamespace(
            installation_id="installation-1",
            plugin_id=plugin_id,
            plugin_unique_identifier="langgenius/openai:1.0.0",
        )
        credential = ProviderCredential(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            credential_name="Target credential",
            encrypted_config="{}",
            user_id=USER_ID,
        )
        other_credential = ProviderCredential(
            tenant_id=OTHER_TENANT_ID,
            provider_name=provider_name,
            credential_name="Other credential",
            encrypted_config="{}",
            user_id=USER_ID,
        )
        sqlite_session.add_all([credential, other_credential])
        sqlite_session.flush()
        provider = Provider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            provider_type=ProviderType.CUSTOM,
            credential_id=credential.id,
        )
        other_provider = Provider(
            tenant_id=OTHER_TENANT_ID,
            provider_name=provider_name,
            provider_type=ProviderType.CUSTOM,
            credential_id=other_credential.id,
        )
        preferred_provider = TenantPreferredModelProvider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            preferred_provider_type=ProviderType.CUSTOM,
        )
        other_preferred_provider = TenantPreferredModelProvider(
            tenant_id=OTHER_TENANT_ID,
            provider_name=provider_name,
            preferred_provider_type=ProviderType.CUSTOM,
        )
        sqlite_session.add_all([provider, other_provider, preferred_provider, other_preferred_provider])
        sqlite_session.commit()
        credential_id = credential.id
        other_credential_id = other_credential.id
        provider_id = provider.id
        other_provider_id = other_provider.id
        preferred_provider_id = preferred_provider.id
        other_preferred_provider_id = other_preferred_provider.id

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.ProviderCredentialsCache") as credentials_cache,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache") as invalidate_cache,
            patch("core.provider_manager.ProviderManager.invalidate_configurations_cache") as invalidate_configurations,
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = [plugin]
            installer.uninstall.return_value = True

            from core.plugin.plugin_service import PluginService

            result = PluginService.uninstall(TENANT_ID, "installation-1")

        assert result is True
        installer.uninstall.assert_called_once_with(TENANT_ID, "installation-1")
        invalidate_cache.assert_called_once_with(TENANT_ID)
        invalidate_configurations.assert_called_once_with(
            TENANT_ID,
            sources=(
                ProviderConfigurationCacheSource.PREFERRED_MODEL_PROVIDERS,
                ProviderConfigurationCacheSource.PROVIDER_CREDENTIALS,
            ),
        )
        credentials_cache.assert_called_once_with(
            tenant_id=TENANT_ID,
            identity_id=provider_id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        )
        credentials_cache.return_value.delete.assert_called_once_with()

        sqlite_session.expunge_all()
        assert sqlite_session.get(ProviderCredential, credential_id) is None
        persisted_provider = sqlite_session.get(Provider, provider_id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id is None
        assert sqlite_session.get(TenantPreferredModelProvider, preferred_provider_id) is None
        assert sqlite_session.get(ProviderCredential, other_credential_id) is not None
        persisted_other_provider = sqlite_session.get(Provider, other_provider_id)
        assert persisted_other_provider is not None
        assert persisted_other_provider.credential_id == other_credential_id
        assert sqlite_session.get(TenantPreferredModelProvider, other_preferred_provider_id) is not None


class TestPluginUninstallCredentialCleanup:
    def test_preserves_credentials_when_replacing_plugin(self, sqlite_session: Session) -> None:
        plugin_id = "org/myplugin"
        provider_name = f"{plugin_id}/model-provider"

        credential = ProviderCredential(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            credential_name="default",
            encrypted_config="{}",
            user_id=USER_ID,
        )
        sqlite_session.add(credential)
        sqlite_session.flush()

        provider = Provider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            provider_type=ProviderType.CUSTOM,
            credential_id=credential.id,
        )
        preferred_provider = TenantPreferredModelProvider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            preferred_provider_type=ProviderType.CUSTOM,
        )
        sqlite_session.add_all([provider, preferred_provider])
        sqlite_session.commit()

        plugin = SimpleNamespace(
            installation_id="install-1",
            plugin_id=plugin_id,
            plugin_unique_identifier=f"{plugin_id}:1.0.0",
        )

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch("tasks.plugin_credential_cleanup_task.cleanup_plugin_credentials_task.delay") as cleanup_retry,
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache"),
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = [plugin]
            installer.uninstall.return_value = True

            from core.plugin.plugin_service import PluginService

            result = PluginService.uninstall(TENANT_ID, "install-1", preserve_credentials=True)

        assert result is True
        cleanup_retry.assert_not_called()
        sqlite_session.expunge_all()
        assert sqlite_session.get(ProviderCredential, credential.id) is not None
        persisted_provider = sqlite_session.get(Provider, provider.id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id == credential.id
        assert sqlite_session.get(TenantPreferredModelProvider, preferred_provider.id) is not None

    def test_preserves_credentials_when_daemon_uninstall_fails(self, sqlite_session: Session) -> None:
        plugin_id = "org/myplugin"
        credential = ProviderCredential(
            tenant_id=TENANT_ID,
            provider_name=f"{plugin_id}/model-provider",
            credential_name="default",
            encrypted_config="{}",
            user_id=USER_ID,
        )
        sqlite_session.add(credential)
        sqlite_session.commit()

        plugin = SimpleNamespace(
            installation_id="install-1",
            plugin_id=plugin_id,
            plugin_unique_identifier=f"{plugin_id}:1.0.0",
        )

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch("tasks.plugin_credential_cleanup_task.cleanup_plugin_credentials_task.delay") as cleanup_retry,
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = [plugin]
            installer.uninstall.return_value = False

            from core.plugin.plugin_service import PluginService

            result = PluginService.uninstall(TENANT_ID, "install-1")

        assert result is False
        cleanup_retry.assert_not_called()
        sqlite_session.expunge_all()
        assert sqlite_session.get(ProviderCredential, credential.id) is not None

    def test_returns_success_and_queues_cleanup_retry_when_cleanup_fails(self) -> None:
        plugin_id = "org/myplugin"
        cleanup_error = RuntimeError("cache unavailable")
        plugin = SimpleNamespace(
            installation_id="install-1",
            plugin_id=plugin_id,
            plugin_unique_identifier=f"{plugin_id}:1.0.0",
        )

        from core.plugin.plugin_service import PluginService

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch.object(PluginService, "_cleanup_plugin_credentials", side_effect=cleanup_error) as cleanup,
            patch("tasks.plugin_credential_cleanup_task.cleanup_plugin_credentials_task.delay") as cleanup_retry,
            patch.object(PluginService, "invalidate_plugin_model_providers_cache") as invalidate_cache,
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = [plugin]
            installer.uninstall.return_value = True

            result = PluginService.uninstall(TENANT_ID, "install-1")

        assert result is True
        installer.uninstall.assert_called_once_with(TENANT_ID, "install-1")
        cleanup.assert_called_once_with(TENANT_ID, plugin_id)
        cleanup_retry.assert_called_once_with(TENANT_ID, plugin_id)
        invalidate_cache.assert_called_once_with(TENANT_ID)

    def test_cleanup_retry_dispatch_failure_does_not_fail_uninstall(self, caplog: pytest.LogCaptureFixture) -> None:
        plugin_id = "org/myplugin"
        plugin = SimpleNamespace(
            installation_id="install-1",
            plugin_id=plugin_id,
            plugin_unique_identifier=f"{plugin_id}:1.0.0",
        )

        from core.plugin.plugin_service import PluginService

        with (
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch.object(PluginService, "_cleanup_plugin_credentials", side_effect=RuntimeError("cleanup failed")),
            patch(
                "tasks.plugin_credential_cleanup_task.cleanup_plugin_credentials_task.delay",
                side_effect=RuntimeError("broker unavailable"),
            ),
            patch.object(PluginService, "invalidate_plugin_model_providers_cache") as invalidate_cache,
            caplog.at_level("ERROR", logger="core.plugin.plugin_service"),
        ):
            installer = installer_cls.return_value
            installer.list_plugins.return_value = [plugin]
            installer.uninstall.return_value = True

            result = PluginService.uninstall(TENANT_ID, "install-1")

        assert result is True
        invalidate_cache.assert_called_once_with(TENANT_ID)
        assert f"tenant_id={TENANT_ID}" in caplog.text
        assert f"plugin_id={plugin_id}" in caplog.text
        assert "Failed to schedule plugin credential cleanup retry" in caplog.text

    def test_cleanup_retry_is_idempotent_after_database_cleanup(self, sqlite_session: Session) -> None:
        plugin_id = "org/myplugin"
        provider_name = f"{plugin_id}/model-provider"

        credential = ProviderCredential(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            credential_name="default",
            encrypted_config="{}",
            user_id=USER_ID,
        )
        sqlite_session.add(credential)
        sqlite_session.flush()
        credential_id = credential.id
        provider = Provider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            provider_type=ProviderType.CUSTOM,
            credential_id=credential_id,
        )
        preferred_provider = TenantPreferredModelProvider(
            tenant_id=TENANT_ID,
            provider_name=provider_name,
            preferred_provider_type=ProviderType.CUSTOM,
        )
        sqlite_session.add_all([provider, preferred_provider])
        sqlite_session.commit()
        provider_id = provider.id
        preferred_provider_id = preferred_provider.id

        from core.plugin.plugin_service import PluginService

        with (
            patch(f"{MODULE}.ProviderCredentialsCache") as credentials_cache,
            patch("core.provider_manager.ProviderManager.invalidate_configurations_cache") as invalidate_configurations,
        ):
            credentials_cache.return_value.delete.side_effect = [RuntimeError("cache unavailable"), None]

            with pytest.raises(RuntimeError, match="cache unavailable"):
                PluginService._cleanup_plugin_credentials(TENANT_ID, plugin_id)

            sqlite_session.expunge_all()
            assert sqlite_session.get(ProviderCredential, credential_id) is None
            persisted_provider = sqlite_session.get(Provider, provider_id)
            assert persisted_provider is not None
            assert persisted_provider.credential_id is None
            assert sqlite_session.get(TenantPreferredModelProvider, preferred_provider_id) is None

            PluginService._cleanup_plugin_credentials(TENANT_ID, plugin_id)

        assert credentials_cache.call_args_list == [
            call(
                tenant_id=TENANT_ID,
                identity_id=provider_id,
                cache_type=ProviderCredentialsCacheType.PROVIDER,
            ),
            call(
                tenant_id=TENANT_ID,
                identity_id=provider_id,
                cache_type=ProviderCredentialsCacheType.PROVIDER,
            ),
        ]
        invalidate_configurations.assert_called_once_with(
            TENANT_ID,
            sources=(
                ProviderConfigurationCacheSource.PREFERRED_MODEL_PROVIDERS,
                ProviderConfigurationCacheSource.PROVIDER_CREDENTIALS,
            ),
        )


class TestEnterpriseRetainsReplacedPluginVersion:
    """Upgrades tell the enterprise plugin manager about the version they replace, like uninstalls do.

    Without the call the plugin daemon drops the replaced version once no tenant uses it, and its
    runtime (DifyPlugin and pods on Kubernetes) is left behind where the enterprise console cannot
    list or remove it.
    """

    @staticmethod
    def _upgrade(source: str) -> list[object]:
        """Run one upgrade and return what reached the plugin manager hook and the daemon, in order."""
        calls: list[object] = []

        def record_pre_uninstall(body: object) -> None:
            calls.append(body)

        def record_upgrade(*_args: object) -> str:
            calls.append("upgrade_plugin")
            return "task-id"

        with (
            patch(f"{MODULE}.SystemFeatureService") as feature_service,
            patch(f"{MODULE}.PluginService._check_marketplace_only_permission"),
            patch(f"{MODULE}.PluginInstaller") as installer_cls,
            patch(f"{MODULE}.marketplace"),
            patch(f"{MODULE}.PluginService.invalidate_plugin_model_providers_cache"),
            patch(f"{MODULE}.PluginManagerService.try_pre_uninstall_plugin", side_effect=record_pre_uninstall),
        ):
            feature_service.get_plugin_installation_permission.return_value = PluginInstallationPermissionModel(
                restrict_to_marketplace_only=False,
                plugin_installation_scope=PluginInstallationScope.ALL,
            )
            installer = installer_cls.return_value
            installer.decode_plugin_from_identifier.return_value.verification = None
            installer.upgrade_plugin.side_effect = record_upgrade

            from core.plugin.plugin_service import PluginService

            if source == "marketplace":
                result = PluginService.upgrade_plugin_with_marketplace(TENANT_ID, "old-uid", "new-uid")
            else:
                result = PluginService.upgrade_plugin_with_github(
                    TENANT_ID, "old-uid", "new-uid", "langgenius/openai", "1.0.0", "openai.difypkg"
                )

        assert result == "task-id"
        return calls

    @pytest.mark.parametrize("source", ["marketplace", "github"])
    def test_enterprise_upgrade_keeps_replaced_version_before_upgrading(
        self, source: str, config_overrides: Callable[..., None]
    ) -> None:
        from services.enterprise.plugin_manager_service import PreUninstallPluginRequest

        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

        calls = self._upgrade(source)

        assert calls == [
            PreUninstallPluginRequest(tenant_id=TENANT_ID, plugin_unique_identifier="old-uid"),
            "upgrade_plugin",
        ]

    @pytest.mark.parametrize("source", ["marketplace", "github"])
    def test_community_upgrade_does_not_call_enterprise_plugin_manager(self, source: str) -> None:
        assert self._upgrade(source) == ["upgrade_plugin"]
