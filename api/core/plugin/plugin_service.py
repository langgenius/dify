"""Core plugin service and tenant-scoped plugin metadata cache ownership.

This module owns plugin daemon management calls that are shared by API services
and core runtimes. Plugin model provider discovery is cached here, alongside
plugin install, uninstall, and upgrade invalidation, so all cache mutations for
plugin-owned provider metadata stay tenant-scoped and in one place.
Provider cache payloads may be stored as prefixed zstd bytes; readers also
accept legacy plain JSON payloads for rolling upgrades and existing Redis keys.

The console plugin list also normalizes endpoint setup counters against live
endpoint records. Some plugin daemon builds return stale ``endpoints_*``
aggregates in ``management/list`` even while plugin-scoped endpoint queries are
current, so the API reconciles those counts before serving workspace plugin
metadata.
"""

import logging
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from hashlib import sha256
from mimetypes import guess_type
from threading import Lock
from typing import Literal, Protocol

import zstandard
from cachetools import LRUCache, cached
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, TypeAdapter
from redis import RedisError
from redis.exceptions import LockError
from sqlalchemy import delete, select, update
from yarl import URL

from configs import dify_config
from core.db.session_factory import session_factory
from core.helper import marketplace
from core.helper.download import download_with_size_limit
from core.helper.marketplace import download_plugin_pkg
from core.helper.model_provider_cache import ProviderCredentialsCache, ProviderCredentialsCacheType
from core.plugin.entities.bundle import PluginBundleDependency
from core.plugin.entities.plugin import (
    PluginCategory,
    PluginDeclaration,
    PluginEntity,
    PluginInstallation,
    PluginInstallationSource,
)
from core.plugin.entities.plugin_daemon import (
    PluginDecodeResponse,
    PluginInstallationSourceRecord,
    PluginInstallTask,
    PluginInstallTaskStatus,
    PluginListResponse,
    PluginListWithoutTotalResponse,
    PluginModelProviderBinding,
    PluginModelProviderDeclaration,
    PluginModelProviderEntity,
    PluginVerification,
)
from core.plugin.impl.asset import PluginAssetManager
from core.plugin.impl.debugging import PluginDebuggingClient
from core.plugin.impl.endpoint import PluginEndpointClient
from core.plugin.impl.exc import PluginDaemonClientSideError
from core.plugin.impl.model import PluginModelClient, PluginModelProviderListing
from core.plugin.impl.plugin import PluginInstaller
from enums import DeploymentEdition
from extensions.ext_redis import redis_client
from models.provider import Provider, ProviderCredential, TenantPreferredModelProvider
from models.provider_ids import GenericProviderID, ModelProviderID
from services.enterprise.plugin_manager_service import (
    PluginManagerService,
    PreUninstallPluginRequest,
)
from services.entities.feature_entities import PluginInstallationPermissionModel, PluginInstallationScope
from services.errors.plugin import PluginIncompatibleError, PluginInstallationForbiddenError
from services.system_feature_service import SystemFeatureService

logger = logging.getLogger(__name__)
_provider_entities_adapter: TypeAdapter[list[PluginModelProviderDeclaration]] = TypeAdapter(
    list[PluginModelProviderDeclaration]
)


class _RedisLock(Protocol):
    def acquire(self, *, blocking: bool = True, blocking_timeout: float | None = None) -> bool: ...

    def release(self) -> None: ...


class _ModelPluginIdentity(Protocol):
    plugin_id: str
    plugin_unique_identifier: str
    source: PluginInstallationSource


class PluginService:
    class LatestPluginCache(BaseModel):
        plugin_id: str
        version: str
        unique_identifier: str
        status: Literal["active", "deleted"]
        deprecated_reason: str
        alternative_plugin_id: str

    REDIS_KEY_PREFIX = "plugin_service:latest_plugin:"
    REDIS_TTL = 60 * 5  # 5 minutes
    PLUGIN_MODEL_PROVIDERS_REDIS_KEY_PREFIX = "plugin_model_providers:tenant_id:"
    PLUGIN_MODEL_PROVIDERS_GENERATION_REDIS_KEY_PREFIX = "plugin_model_providers_generation:tenant_id:"
    PLUGIN_MODEL_PROVIDERS_LOCK_REDIS_KEY_PREFIX = "plugin_model_providers_refresh_lock:tenant_id:"
    PLUGIN_MODEL_PROVIDERS_REMOTE_DEBUG_REDIS_KEY_PREFIX = "plugin_model_providers_remote_debug:tenant_id:"
    PLUGIN_MODEL_PROVIDERS_LOCK_TTL = 30
    PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_TIMEOUT = 2.0
    PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL = 0.05
    PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_PREFIX = b"\x00dify-plugin-model-providers-zstd-v1:"
    PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_MIN_BYTES = 64 * 1024
    # Provider declarations are tenant-scoped but contain no tenant credentials. Cache the parsed tuple by payload
    # content so unchanged Redis data does not pay the Pydantic validation cost on every retrieval request. The cached
    # declarations are shared and consumers must treat them as read-only. A changed payload always has a different key,
    # while the small LRU bounds per-process memory usage.
    PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES = 8
    _parsed_plugin_model_providers_cache: LRUCache[tuple[int, bytes], tuple[PluginModelProviderDeclaration, ...]] = (
        LRUCache(maxsize=PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES)
    )
    _parsed_plugin_model_providers_cache_lock = Lock()
    # Declarations built from a daemon listing are a function of that listing and of the
    # installation sources resolved for it. With the Redis cache disabled the daemon is still
    # asked on every call; this only avoids rebuilding declarations from unchanged inputs.
    _daemon_listing_declarations_cache: LRUCache[
        tuple[tuple[int, bytes], tuple[tuple[str, str], ...]], tuple[PluginModelProviderDeclaration, ...]
    ] = LRUCache(maxsize=PLUGIN_MODEL_PROVIDERS_PARSED_CACHE_MAX_ENTRIES)
    _daemon_listing_declarations_cache_lock = Lock()
    PLUGIN_INSTALL_TASK_TERMINAL_STATUSES = (PluginInstallTaskStatus.Success, PluginInstallTaskStatus.Failed)
    # Mirror the detail-panel endpoint query size so list reconciliation and
    # the visible endpoint drawer exercise the same daemon pagination path.
    ENDPOINT_RECONCILIATION_PAGE_SIZE = 100

    @classmethod
    def _get_plugin_model_providers_cache_key(cls, tenant_id: str, generation: int | None = None) -> str:
        if generation is None:
            return f"{cls.PLUGIN_MODEL_PROVIDERS_REDIS_KEY_PREFIX}{tenant_id}"

        return f"{cls.PLUGIN_MODEL_PROVIDERS_REDIS_KEY_PREFIX}{tenant_id}:generation:{generation}"

    @classmethod
    def _get_plugin_model_providers_generation_cache_key(cls, tenant_id: str) -> str:
        return f"{cls.PLUGIN_MODEL_PROVIDERS_GENERATION_REDIS_KEY_PREFIX}{tenant_id}"

    @classmethod
    def _get_plugin_model_providers_lock_key(cls, tenant_id: str, generation: int) -> str:
        return f"{cls.PLUGIN_MODEL_PROVIDERS_LOCK_REDIS_KEY_PREFIX}{tenant_id}:generation:{generation}"

    @classmethod
    def _get_plugin_model_providers_remote_debug_cache_key(cls, tenant_id: str) -> str:
        return f"{cls.PLUGIN_MODEL_PROVIDERS_REMOTE_DEBUG_REDIS_KEY_PREFIX}{tenant_id}"

    @staticmethod
    def _get_provider_short_name_alias(provider: PluginModelProviderEntity) -> str:
        """
        Expose a bare provider alias only for the canonical provider mapping.

        Multiple plugins can publish the same short provider slug. If every
        provider entity keeps that slug in ``provider_name``, callers that still
        resolve by short name become order-dependent. Restrict the alias to the
        provider selected by ``ModelProviderID`` so legacy short-name lookups
        remain deterministic while the runtime surface stays canonical.
        """
        try:
            canonical_provider_id = ModelProviderID(provider.provider)
        except ValueError:
            return ""

        if canonical_provider_id.plugin_id != provider.plugin_id:
            return ""
        if canonical_provider_id.provider_name != provider.provider:
            return ""

        return provider.provider

    @classmethod
    def _to_provider_entity(
        cls,
        provider: PluginModelProviderEntity,
        installation_source: PluginInstallationSource | None,
    ) -> PluginModelProviderDeclaration:
        return PluginModelProviderDeclaration.model_validate(
            {
                **provider.declaration.model_dump(),
                "provider": f"{provider.plugin_id}/{provider.provider}",
                "provider_name": cls._get_provider_short_name_alias(provider),
                "plugin_unique_identifier": provider.plugin_unique_identifier,
                "installation_source": installation_source,
            }
        )

    @classmethod
    def _resolve_model_provider_installation_sources(
        cls,
        tenant_id: str,
        providers: Sequence[PluginModelProviderEntity],
    ) -> Mapping[str, PluginInstallationSource]:
        unresolved_plugin_ids = list(
            dict.fromkeys(provider.plugin_id for provider in providers if provider.installation_source is None)
        )
        if not unresolved_plugin_ids:
            return {}

        try:
            installations = cls.list_installation_sources_from_ids(tenant_id, unresolved_plugin_ids)
        except Exception:
            logger.warning(
                "Failed to resolve model provider installation sources for tenant %s.",
                tenant_id,
                exc_info=True,
            )
            return {}

        return {installation.plugin_unique_identifier: installation.source for installation in installations}

    @classmethod
    def _encode_plugin_model_providers_cache_payload(cls, payload: bytes) -> bytes:
        if len(payload) < cls.PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_MIN_BYTES:
            return payload

        return cls.PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_PREFIX + zstandard.compress(payload, level=1)

    @classmethod
    def _decode_plugin_model_providers_cache_payload(cls, payload: bytes | bytearray | str) -> bytes | bytearray | str:
        if isinstance(payload, str):
            return payload

        prefix = cls.PLUGIN_MODEL_PROVIDERS_CACHE_COMPRESSION_PREFIX
        if not payload.startswith(prefix):
            return payload

        try:
            return zstandard.decompress(payload[len(prefix) :])
        except zstandard.ZstdError as exc:
            raise ValueError("Invalid compressed plugin model providers cache payload.") from exc

    @staticmethod
    def _plugin_model_providers_payload_cache_key(payload: bytes | bytearray | str) -> tuple[int, bytes]:
        payload_bytes = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
        return len(payload_bytes), sha256(payload_bytes).digest()

    @classmethod
    def _store_parsed_plugin_model_providers_in_local_cache(
        cls,
        payload: bytes | bytearray | str,
        providers: tuple[PluginModelProviderDeclaration, ...],
    ) -> None:
        cache_key = cls._plugin_model_providers_payload_cache_key(payload)
        with cls._parsed_plugin_model_providers_cache_lock:
            cls._parsed_plugin_model_providers_cache[cache_key] = providers

    @classmethod
    def _parse_plugin_model_providers_cache_payload(
        cls, payload: bytes | bytearray | str
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        decoded_payload = cls._decode_plugin_model_providers_cache_payload(payload)
        return tuple(_provider_entities_adapter.validate_json(decoded_payload))

    @classmethod
    @cached(
        _parsed_plugin_model_providers_cache,
        key=lambda cls, payload: cls._plugin_model_providers_payload_cache_key(payload),
        lock=_parsed_plugin_model_providers_cache_lock,
    )
    def _get_or_parse_plugin_model_providers_cache_payload(
        cls, payload: bytes | bytearray | str
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        return cls._parse_plugin_model_providers_cache_payload(payload)

    @classmethod
    def _load_plugin_model_providers_generation(cls, tenant_id: str) -> int | None:
        cache_key = cls._get_plugin_model_providers_generation_cache_key(tenant_id)
        try:
            cached_generation = redis_client.get(cache_key)
        except (RedisError, RuntimeError):
            logger.warning("Failed to read plugin model provider generation for tenant %s.", tenant_id, exc_info=True)
            return None

        if cached_generation is None:
            return 0

        try:
            return int(cached_generation)
        except (TypeError, ValueError):
            logger.warning(
                "Invalid plugin model provider generation for tenant %s; deleting cache marker.",
                tenant_id,
                exc_info=True,
            )
            try:
                redis_client.delete(cache_key)
            except (RedisError, RuntimeError):
                logger.warning(
                    "Failed to delete invalid plugin model provider generation for tenant %s.",
                    tenant_id,
                    exc_info=True,
                )
            return None

    @classmethod
    def _load_cached_plugin_model_providers_for_generation(
        cls, tenant_id: str, generation: int | None
    ) -> tuple[tuple[PluginModelProviderDeclaration, ...] | None, bool]:
        if generation is None:
            return None, False

        cache_keys = [cls._get_plugin_model_providers_cache_key(tenant_id, generation)]

        try:
            cached_provider_entries = redis_client.mget(cache_keys)
        except (LockError, RedisError, RuntimeError):
            logger.warning("Failed to read cached plugin model providers for tenant %s.", tenant_id, exc_info=True)
            return None, False

        if len(cached_provider_entries) != len(cache_keys):
            logger.warning(
                "Unexpected cached plugin model providers response size for tenant %s.",
                tenant_id,
            )
            return None, False

        for cache_key, cached_providers in zip(cache_keys, cached_provider_entries, strict=False):
            if not cached_providers:
                continue

            try:
                providers = cls._get_or_parse_plugin_model_providers_cache_payload(cached_providers)
                return providers, True
            except (TypeError, ValueError):
                logger.warning(
                    "Invalid cached plugin model providers for tenant %s; deleting cache key %s.",
                    tenant_id,
                    cache_key,
                    exc_info=True,
                )
                try:
                    redis_client.delete(cache_key)
                except (RedisError, RuntimeError):
                    logger.warning(
                        "Failed to delete invalid cached plugin model providers for tenant %s.",
                        tenant_id,
                        exc_info=True,
                    )

        return None, True

    @classmethod
    def _store_cached_plugin_model_providers(
        cls, tenant_id: str, generation: int, providers: Sequence[PluginModelProviderDeclaration]
    ) -> None:
        cache_key = cls._get_plugin_model_providers_cache_key(tenant_id, generation)
        try:
            payload = cls._encode_plugin_model_providers_cache_payload(
                _provider_entities_adapter.dump_json(list(providers))
            )
            redis_client.setex(cache_key, dify_config.PLUGIN_MODEL_PROVIDERS_CACHE_TTL, payload)
            cls._store_parsed_plugin_model_providers_in_local_cache(payload, tuple(providers))
        except (RedisError, RuntimeError):
            logger.warning("Failed to cache plugin model providers for tenant %s.", tenant_id, exc_info=True)

    @classmethod
    def _get_remote_model_plugin_cache_marker(cls, plugins: Sequence[_ModelPluginIdentity]) -> str | None:
        remote_model_plugins = sorted(
            f"{plugin.plugin_id}:{plugin.plugin_unique_identifier}"
            for plugin in plugins
            if plugin.source == PluginInstallationSource.Remote
        )
        if not remote_model_plugins:
            return None

        return "\n".join(remote_model_plugins)

    @classmethod
    def _load_cached_remote_model_plugin_marker(cls, tenant_id: str) -> str | None:
        cache_key = cls._get_plugin_model_providers_remote_debug_cache_key(tenant_id)
        try:
            cached_marker = redis_client.get(cache_key)
        except (RedisError, RuntimeError):
            logger.warning("Failed to read remote debug model plugin marker for tenant %s.", tenant_id, exc_info=True)
            return None

        if cached_marker is None:
            return None
        if isinstance(cached_marker, bytes):
            try:
                return cached_marker.decode()
            except UnicodeDecodeError:
                logger.warning(
                    "Invalid remote debug model plugin marker for tenant %s; deleting cache marker.",
                    tenant_id,
                    exc_info=True,
                )
                try:
                    redis_client.delete(cache_key)
                except (RedisError, RuntimeError):
                    logger.warning(
                        "Failed to delete invalid remote debug model plugin marker for tenant %s.",
                        tenant_id,
                        exc_info=True,
                    )
                return None
        if isinstance(cached_marker, str):
            return cached_marker

        logger.warning("Invalid remote debug model plugin marker for tenant %s; deleting cache marker.", tenant_id)
        try:
            redis_client.delete(cache_key)
        except (RedisError, RuntimeError):
            logger.warning(
                "Failed to delete invalid remote debug model plugin marker for tenant %s.",
                tenant_id,
                exc_info=True,
            )
        return None

    @classmethod
    def _store_cached_remote_model_plugin_marker(cls, tenant_id: str, marker: str | None) -> None:
        cache_key = cls._get_plugin_model_providers_remote_debug_cache_key(tenant_id)
        try:
            if marker is None:
                redis_client.delete(cache_key)
            else:
                redis_client.setex(cache_key, dify_config.PLUGIN_MODEL_PROVIDERS_CACHE_TTL, marker)
        except (RedisError, RuntimeError):
            logger.warning("Failed to cache remote debug model plugin marker for tenant %s.", tenant_id, exc_info=True)

    @classmethod
    def _load_cached_plugin_model_provider_plugin_ids(cls, tenant_id: str) -> set[str] | None:
        """Return plugin ids represented by the current provider cache, or None when no usable cache exists."""
        generation = cls._load_plugin_model_providers_generation(tenant_id)
        cached_providers, _ = cls._load_cached_plugin_model_providers_for_generation(tenant_id, generation)
        if cached_providers is None:
            return None

        plugin_ids: set[str] = set()
        for provider in cached_providers:
            last_slash = provider.provider.rfind("/")
            if last_slash > 0:
                plugin_ids.add(provider.provider[:last_slash])

        return plugin_ids

    @classmethod
    def _should_invalidate_model_provider_cache_for_remote_model_plugins(
        cls,
        tenant_id: str,
        plugins: Sequence[_ModelPluginIdentity],
    ) -> bool:
        remote_model_plugin_marker = cls._get_remote_model_plugin_cache_marker(plugins)
        cached_remote_model_plugin_marker = cls._load_cached_remote_model_plugin_marker(tenant_id)
        if remote_model_plugin_marker is None:
            return cached_remote_model_plugin_marker is not None

        if remote_model_plugin_marker != cached_remote_model_plugin_marker:
            return True

        remote_model_plugin_ids = {
            plugin.plugin_id for plugin in plugins if plugin.source == PluginInstallationSource.Remote
        }
        cached_plugin_ids = cls._load_cached_plugin_model_provider_plugin_ids(tenant_id)
        if cached_plugin_ids is None:
            return False

        return not remote_model_plugin_ids.issubset(cached_plugin_ids)

    @classmethod
    @contextmanager
    def _plugin_model_providers_refresh_lock(
        cls, tenant_id: str, generation: int, *, wait_timeout: float
    ) -> Generator[bool]:
        lock_key = cls._get_plugin_model_providers_lock_key(tenant_id, generation)
        try:
            refresh_lock: _RedisLock = redis_client.lock(
                lock_key,
                timeout=cls.PLUGIN_MODEL_PROVIDERS_LOCK_TTL,
                sleep=cls.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_INTERVAL,
            )
        except (RedisError, RuntimeError):
            logger.warning(
                "Failed to create plugin model providers refresh lock for tenant %s.",
                tenant_id,
                exc_info=True,
            )
            yield False
            return

        try:
            lock_acquired = refresh_lock.acquire(blocking=True, blocking_timeout=wait_timeout)
        except LockError:
            logger.warning(
                "Provider refresh lock timed out; direct daemon fallback. tenant_id=%s generation=%s",
                tenant_id,
                generation,
                exc_info=True,
            )
            yield False
            return
        except (RedisError, RuntimeError):
            # Redis failures should not block provider discovery; callers fetch directly from the daemon.
            logger.warning(
                "Failed to acquire plugin model providers refresh lock for tenant %s.",
                tenant_id,
                exc_info=True,
            )
            yield False
            return

        if not lock_acquired:
            logger.warning(
                "Provider refresh lock timed out; direct daemon fallback. tenant_id=%s generation=%s",
                tenant_id,
                generation,
            )
            yield False
            return

        try:
            yield True
        finally:
            try:
                refresh_lock.release()
            except (LockError, RedisError, RuntimeError):
                # Release failures must not hide the daemon result or the original exception.
                logger.warning(
                    "Failed to release plugin model providers refresh lock for tenant %s generation %s.",
                    tenant_id,
                    generation,
                    exc_info=True,
                )

    @classmethod
    def _fetch_plugin_model_providers_uncached(
        cls, tenant_id: str, client: PluginModelClient | None
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        """Read the tenant's providers through to the daemon and build their declarations.

        The daemon request and the installation-source lookup happen on every call. Declarations
        are rebuilt only when the listing or the resolved sources differ from recent calls.
        Postcondition: the result equals the declarations built from this call's daemon answers.
        """
        model_client = client or PluginModelClient()
        providers = model_client.fetch_model_providers(tenant_id)
        installation_sources = cls._resolve_model_provider_installation_sources(tenant_id, providers)
        if isinstance(providers, PluginModelProviderListing):
            return cls._build_daemon_listing_declarations(providers, installation_sources)
        return cls._build_provider_declarations(providers, installation_sources)

    @classmethod
    def _build_provider_declarations(
        cls,
        providers: Sequence[PluginModelProviderEntity],
        installation_sources: Mapping[str, PluginInstallationSource],
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        return tuple(
            cls._to_provider_entity(
                provider,
                provider.installation_source or installation_sources.get(provider.plugin_unique_identifier),
            )
            for provider in providers
        )

    @classmethod
    @cached(
        _daemon_listing_declarations_cache,
        key=lambda cls, listing, installation_sources: (
            listing.payload_key,
            tuple(sorted((identifier, source.value) for identifier, source in installation_sources.items())),
        ),
        lock=_daemon_listing_declarations_cache_lock,
    )
    def _build_daemon_listing_declarations(
        cls,
        listing: PluginModelProviderListing,
        installation_sources: Mapping[str, PluginInstallationSource],
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        return cls._build_provider_declarations(listing, installation_sources)

    @classmethod
    def _fetch_and_cache_plugin_model_providers(
        cls, tenant_id: str, client: PluginModelClient | None, *, refresh_generation: int | None
    ) -> tuple[PluginModelProviderDeclaration, ...]:
        providers = cls._fetch_plugin_model_providers_uncached(tenant_id, client)
        generation = cls._load_plugin_model_providers_generation(tenant_id)
        if generation is not None and generation == refresh_generation:
            cls._store_cached_plugin_model_providers(tenant_id, generation, providers)
        return providers

    @classmethod
    def invalidate_plugin_model_providers_cache(cls, tenant_id: str) -> None:
        """Invalidate tenant-scoped provider metadata stored in Redis."""
        cache_key = cls._get_plugin_model_providers_cache_key(tenant_id)
        generation_key = cls._get_plugin_model_providers_generation_cache_key(tenant_id)
        try:
            pipe = redis_client.pipeline(transaction=False)
            pipe.delete(cache_key)
            pipe.incr(generation_key)
            pipe.execute()
        except (RedisError, RuntimeError):
            logger.warning("Failed to invalidate plugin model providers cache for tenant %s.", tenant_id, exc_info=True)

    @classmethod
    def fetch_plugin_model_providers(
        cls, *, tenant_id: str, client: PluginModelClient | None = None
    ) -> Sequence[PluginModelProviderDeclaration]:
        """
        Fetch plugin model providers through the tenant-scoped plugin cache.

        Plugin daemon provider discovery and plugin lifecycle cache invalidation
        are intentionally owned by this service so tenant isolation and cache
        expiry are handled in one place.
        """
        if not dify_config.PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED:
            return cls._fetch_plugin_model_providers_uncached(tenant_id, client)

        deadline = time.monotonic() + cls.PLUGIN_MODEL_PROVIDERS_LOCK_WAIT_TIMEOUT

        while True:
            generation = cls._load_plugin_model_providers_generation(tenant_id)
            cached_providers, cache_available = cls._load_cached_plugin_model_providers_for_generation(
                tenant_id, generation
            )
            if cached_providers is not None:
                return cached_providers

            if generation is None or not cache_available:
                return cls._fetch_and_cache_plugin_model_providers(
                    tenant_id,
                    client,
                    refresh_generation=generation,
                )

            wait_timeout = deadline - time.monotonic()
            if wait_timeout < 0:
                logger.warning(
                    "Provider refresh lock timed out; direct daemon fallback. tenant_id=%s generation=%s",
                    tenant_id,
                    generation,
                )
                return cls._fetch_and_cache_plugin_model_providers(
                    tenant_id,
                    client,
                    refresh_generation=generation,
                )

            with cls._plugin_model_providers_refresh_lock(
                tenant_id,
                generation,
                wait_timeout=wait_timeout,
            ) as lock_acquired:
                if not lock_acquired:
                    return cls._fetch_and_cache_plugin_model_providers(
                        tenant_id,
                        client,
                        refresh_generation=generation,
                    )

                latest_generation = cls._load_plugin_model_providers_generation(tenant_id)
                cached_providers, cache_available = cls._load_cached_plugin_model_providers_for_generation(
                    tenant_id, latest_generation
                )
                if cached_providers is not None:
                    return cached_providers
                if latest_generation is None or not cache_available:
                    return cls._fetch_and_cache_plugin_model_providers(
                        tenant_id,
                        client,
                        refresh_generation=latest_generation,
                    )
                if latest_generation != generation:
                    continue

                return cls._fetch_and_cache_plugin_model_providers(
                    tenant_id,
                    client,
                    refresh_generation=generation,
                )

    @staticmethod
    def fetch_latest_plugin_version(plugin_ids: Sequence[str]) -> Mapping[str, LatestPluginCache | None]:
        """
        Fetch the latest plugin version
        """
        result: dict[str, PluginService.LatestPluginCache | None] = {}

        try:
            cache_not_exists = []

            # Try to get from Redis first
            for plugin_id in plugin_ids:
                cached_data = redis_client.get(f"{PluginService.REDIS_KEY_PREFIX}{plugin_id}")
                if cached_data:
                    result[plugin_id] = PluginService.LatestPluginCache.model_validate_json(cached_data)
                else:
                    cache_not_exists.append(plugin_id)

            if cache_not_exists:
                if not dify_config.MARKETPLACE_ENABLED:
                    logger.info(
                        "Marketplace disabled; skipping latest-plugins metadata fetch for %d ids",
                        len(cache_not_exists),
                    )
                    for plugin_id in cache_not_exists:
                        result[plugin_id] = None
                else:
                    manifests = {
                        manifest.plugin_id: manifest
                        for manifest in marketplace.batch_fetch_plugin_manifests(cache_not_exists)
                    }

                    for plugin_id, manifest in manifests.items():
                        latest_plugin = PluginService.LatestPluginCache(
                            plugin_id=plugin_id,
                            version=manifest.latest_version,
                            unique_identifier=manifest.latest_package_identifier,
                            status=manifest.status,
                            deprecated_reason=manifest.deprecated_reason,
                            alternative_plugin_id=manifest.alternative_plugin_id,
                        )

                        # Store in Redis
                        redis_client.setex(
                            f"{PluginService.REDIS_KEY_PREFIX}{plugin_id}",
                            PluginService.REDIS_TTL,
                            latest_plugin.model_dump_json(),
                        )

                        result[plugin_id] = latest_plugin

                        # pop plugin_id from cache_not_exists
                        cache_not_exists.remove(plugin_id)

                    for plugin_id in cache_not_exists:
                        result[plugin_id] = None

            return result
        except Exception:
            logger.exception("failed to fetch latest plugin version")
            return result

    @staticmethod
    def _check_marketplace_only_permission() -> None:
        """
        Check if the marketplace only permission is enabled
        """
        permission = PluginService._get_plugin_installation_permission()
        if permission.restrict_to_marketplace_only:
            raise PluginInstallationForbiddenError("Plugin installation is restricted to marketplace only")

    @staticmethod
    def _get_plugin_installation_permission() -> PluginInstallationPermissionModel:
        """Resolve the validated policy and reject deny-all before any installation side effect."""
        permission = SystemFeatureService.get_plugin_installation_permission()
        if permission.plugin_installation_scope == PluginInstallationScope.NONE:
            raise PluginInstallationForbiddenError("Installing plugins is not allowed")
        return permission

    @staticmethod
    def _check_plugin_installation_scope(plugin_verification: PluginVerification | None) -> None:
        """
        Check the plugin installation scope
        """
        permission = PluginService._get_plugin_installation_permission()

        match permission.plugin_installation_scope:
            case PluginInstallationScope.OFFICIAL_ONLY:
                if (
                    plugin_verification is None
                    or plugin_verification.authorized_category != PluginVerification.AuthorizedCategory.Langgenius
                ):
                    raise PluginInstallationForbiddenError("Plugin installation is restricted to official only")
            case PluginInstallationScope.OFFICIAL_AND_SPECIFIC_PARTNERS:
                if plugin_verification is None or plugin_verification.authorized_category not in [
                    PluginVerification.AuthorizedCategory.Langgenius,
                    PluginVerification.AuthorizedCategory.Partner,
                ]:
                    raise PluginInstallationForbiddenError(
                        "Plugin installation is restricted to official and specific partners"
                    )
            case PluginInstallationScope.ALL:
                pass
            case _:
                raise PluginInstallationForbiddenError("Plugin installation policy is invalid")

    @staticmethod
    def _check_dify_version_compatibility(manifest: PluginDeclaration) -> None:
        """Reject a plugin whose manifest declares a newer minimum Dify version than this deployment.

        Callers must pass the manifest of the exact package they are about to install or upgrade to,
        before dispatching it or retaining the replaced version. Only the release numbers are
        compared, so a pre-release build accepts plugins that target its final release. A manifest
        without a minimum is accepted, as is any plugin on a build whose own version is not PEP 440.

        :raises PluginIncompatibleError: the deployment is older than the declared minimum.
        """
        minimum_version = manifest.meta.minimum_dify_version
        if minimum_version is None:
            return

        current_version = dify_config.project.version
        try:
            current_release = Version(Version(current_version).base_version)
        except InvalidVersion:
            logger.warning("Skipping plugin compatibility check: unrecognized Dify version %s", current_version)
            return

        if current_release < Version(Version(minimum_version).base_version):
            raise PluginIncompatibleError(
                f"Plugin {manifest.author}/{manifest.name} {manifest.version} requires Dify {minimum_version} "
                f"or later, but this deployment runs {current_version}. Upgrade Dify or choose an earlier "
                "version of the plugin."
            )

    @staticmethod
    def get_debugging_key(tenant_id: str) -> str:
        """
        get the debugging key of the tenant
        """
        manager = PluginDebuggingClient()
        return manager.get_debugging_key(tenant_id)

    @staticmethod
    def list_latest_versions(plugin_ids: Sequence[str]) -> Mapping[str, LatestPluginCache | None]:
        """
        List the latest versions of the plugins
        """
        return PluginService.fetch_latest_plugin_version(plugin_ids)

    @staticmethod
    def list(tenant_id: str) -> list[PluginEntity]:
        """
        list all plugins of the tenant
        """
        manager = PluginInstaller()
        plugins = manager.list_plugins(tenant_id)
        return plugins

    @staticmethod
    def list_installed_plugin_ids(tenant_id: str, category: PluginCategory) -> Sequence[str]:
        """List all currently installed plugin IDs in one category through the daemon's lightweight query."""
        manager = PluginInstaller()
        return manager.list_installed_plugin_ids(tenant_id, category)

    @staticmethod
    def list_model_provider_bindings(
        tenant_id: str, *, client: PluginModelClient | None = None
    ) -> Sequence[PluginModelProviderBinding]:
        """Return fresh model bindings and reconcile remote-debug provider metadata before it is read."""
        model_client = client or PluginModelClient()
        bindings = model_client.fetch_model_provider_bindings(tenant_id)
        if PluginService._should_invalidate_model_provider_cache_for_remote_model_plugins(tenant_id, bindings):
            PluginService.invalidate_plugin_model_providers_cache(tenant_id)

        marker = PluginService._get_remote_model_plugin_cache_marker(bindings)
        PluginService._store_cached_remote_model_plugin_marker(tenant_id, marker)
        return bindings

    @staticmethod
    def list_with_total(tenant_id: str, user_id: str, page: int, page_size: int) -> PluginListResponse:
        """List tenant plugins with endpoint counts reconciled from live records.

        The plugin daemon's ``management/list`` payload is tenant-scoped, but
        some daemon builds undercount or stale-cache plugin endpoint aggregates.
        The list response therefore refreshes counters from the daemon's
        tenant-scoped endpoint records before returning workspace plugin metadata.
        """
        manager = PluginInstaller()
        plugins = manager.list_plugins_with_total(tenant_id, page, page_size)
        PluginService._reconcile_endpoint_counts(tenant_id, user_id, plugins.list)
        return plugins

    @staticmethod
    def list_by_category(
        tenant_id: str,
        category: PluginCategory,
        page: int,
        page_size: int,
        *,
        query: str = "",
        tags: Sequence[str] = (),
        language: str = "en_US",
    ) -> PluginListWithoutTotalResponse:
        """
        List plugins in one category with a has-more cursor signal and without calculating total.

        The daemon applies category, search, and tag filters before pagination, then stops once it finds one extra
        match. Only a complete, unfiltered first page may reconcile the model-provider cache; the unpaginated model
        binding read is the authoritative marker source for larger result sets.
        """
        manager = PluginInstaller()
        plugins = manager.list_plugins_by_category(
            tenant_id,
            category,
            page,
            page_size,
            query=query,
            tags=tags,
            language=language,
        )
        if category == PluginCategory.Model and page == 1 and not plugins.has_more and not query and not tags:
            should_invalidate_model_provider_cache = (
                PluginService._should_invalidate_model_provider_cache_for_remote_model_plugins(
                    tenant_id,
                    plugins.list,
                )
            )
            if should_invalidate_model_provider_cache:
                PluginService.invalidate_plugin_model_providers_cache(tenant_id)

            remote_model_plugin_marker = PluginService._get_remote_model_plugin_cache_marker(plugins.list)
            PluginService._store_cached_remote_model_plugin_marker(tenant_id, remote_model_plugin_marker)

        return plugins

    @staticmethod
    def _normalize_endpoint_count(value: object) -> int:
        """Convert daemon endpoint counters to safe non-negative integers.

        Some daemon builds use ``-1`` as an "unknown / not synced yet" sentinel
        for endpoint counters. That value is acceptable internally as a daemon
        transport detail, but it must never leak through the console API because
        the UI displays these counters directly.
        """
        if value is None:
            return 0

        if isinstance(value, bool):
            return int(value)

        if isinstance(value, int):
            return max(0, value)

        if isinstance(value, str):
            try:
                return max(0, int(value))
            except ValueError:
                return 0

        return 0

    @classmethod
    def _normalize_plugin_endpoint_counts(cls, plugin: PluginEntity) -> None:
        """Clamp endpoint counters on plugin entities before returning them."""
        plugin.endpoints_setups = cls._normalize_endpoint_count(plugin.endpoints_setups)
        plugin.endpoints_active = cls._normalize_endpoint_count(plugin.endpoints_active)

    @classmethod
    def _reconcile_endpoint_counts(cls, tenant_id: str, user_id: str, plugins: Sequence[PluginEntity]) -> None:
        """Refresh endpoint counters from live plugin endpoint records.

        ``management/list`` is the source of truth for plugin installations, but
        some daemon versions lag when populating ``endpoints_setups`` and
        ``endpoints_active``. The plugin-scoped endpoint listing is the same
        tenant-scoped source the console detail panel uses after reinstall flows,
        so the list view recomputes counts per plugin instead of trusting stale
        daemon aggregates.
        """
        endpoint_client = PluginEndpointClient()

        for plugin in plugins:
            cls._normalize_plugin_endpoint_counts(plugin)

            if plugin.declaration.endpoint is None:
                continue

            page = 1
            endpoints_setups = 0
            endpoints_active = 0

            try:
                while True:
                    endpoints = endpoint_client.list_endpoints_for_single_plugin(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        plugin_id=plugin.plugin_id,
                        page=page,
                        page_size=cls.ENDPOINT_RECONCILIATION_PAGE_SIZE,
                    )
                    endpoints_setups += len(endpoints)
                    endpoints_active += sum(int(endpoint.enabled) for endpoint in endpoints)

                    if len(endpoints) < cls.ENDPOINT_RECONCILIATION_PAGE_SIZE:
                        break
                    page += 1
            except Exception:
                logger.warning(
                    (
                        "Failed to reconcile live endpoint counters for tenant %s plugin %s; "
                        "falling back to daemon plugin stats."
                    ),
                    tenant_id,
                    plugin.plugin_id,
                    exc_info=True,
                )
                continue

            plugin.endpoints_setups = cls._normalize_endpoint_count(endpoints_setups)
            plugin.endpoints_active = cls._normalize_endpoint_count(endpoints_active)

    @staticmethod
    def list_installations_from_ids(tenant_id: str, ids: Sequence[str]) -> Sequence[PluginInstallation]:
        """
        List plugin installations from ids
        """
        manager = PluginInstaller()
        return manager.fetch_plugin_installation_by_ids(tenant_id, ids)

    @staticmethod
    def list_installation_sources_from_ids(
        tenant_id: str, ids: Sequence[str]
    ) -> Sequence[PluginInstallationSourceRecord]:
        """List where the installations of ``ids`` were installed from, without their declarations."""
        manager = PluginInstaller()
        return manager.fetch_plugin_installation_sources_by_ids(tenant_id, ids)

    @classmethod
    def get_plugin_icon_url(cls, tenant_id: str, filename: str) -> str:
        url_prefix = (
            URL(dify_config.CONSOLE_API_URL or "/") / "console" / "api" / "workspaces" / "current" / "plugin" / "icon"
        )
        return str(url_prefix % {"tenant_id": tenant_id, "filename": filename})

    @staticmethod
    def get_asset(tenant_id: str, asset_file: str) -> tuple[bytes, str]:
        """
        get the asset file of the plugin
        """
        manager = PluginAssetManager()
        # guess mime type
        mime_type, _ = guess_type(asset_file)
        return manager.fetch_asset(tenant_id, asset_file), mime_type or "application/octet-stream"

    @staticmethod
    def extract_asset(tenant_id: str, plugin_unique_identifier: str, file_name: str) -> bytes:
        manager = PluginAssetManager()
        return manager.extract_asset(tenant_id, plugin_unique_identifier, file_name)

    @staticmethod
    def check_plugin_unique_identifier(tenant_id: str, plugin_unique_identifier: str) -> bool:
        """
        check if the plugin unique identifier is already installed by other tenant
        """
        manager = PluginInstaller()
        return manager.fetch_plugin_by_identifier(tenant_id, plugin_unique_identifier)

    @staticmethod
    def fetch_plugin_manifest(tenant_id: str, plugin_unique_identifier: str) -> PluginDeclaration:
        """
        Fetch plugin manifest
        """
        manager = PluginInstaller()
        return manager.fetch_plugin_manifest(tenant_id, plugin_unique_identifier)

    @staticmethod
    def is_plugin_verified(tenant_id: str, plugin_unique_identifier: str) -> bool:
        """
        Check if the plugin is verified
        """
        manager = PluginInstaller()
        try:
            return manager.fetch_plugin_manifest(tenant_id, plugin_unique_identifier).verified
        except Exception:
            return False

    @staticmethod
    def fetch_install_tasks(tenant_id: str, page: int, page_size: int) -> Sequence[PluginInstallTask]:
        """
        Fetch plugin installation tasks
        """
        manager = PluginInstaller()
        tasks = manager.fetch_plugin_installation_tasks(tenant_id, page, page_size)
        if any(task.status in PluginService.PLUGIN_INSTALL_TASK_TERMINAL_STATUSES for task in tasks):
            PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return tasks

    @staticmethod
    def fetch_install_task(tenant_id: str, task_id: str) -> PluginInstallTask:
        manager = PluginInstaller()
        task = manager.fetch_plugin_installation_task(tenant_id, task_id)
        if task.status in PluginService.PLUGIN_INSTALL_TASK_TERMINAL_STATUSES:
            PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return task

    @staticmethod
    def delete_install_task(tenant_id: str, task_id: str) -> bool:
        """
        Delete a plugin installation task
        """
        manager = PluginInstaller()
        return manager.delete_plugin_installation_task(tenant_id, task_id)

    @staticmethod
    def delete_all_install_task_items(
        tenant_id: str,
    ) -> bool:
        """
        Delete all plugin installation task items
        """
        manager = PluginInstaller()
        return manager.delete_all_plugin_installation_task_items(tenant_id)

    @staticmethod
    def delete_install_task_item(tenant_id: str, task_id: str, identifier: str) -> bool:
        """
        Delete a plugin installation task item
        """
        manager = PluginInstaller()
        return manager.delete_plugin_installation_task_item(tenant_id, task_id, identifier)

    @staticmethod
    def _retain_plugin_version_for_enterprise(tenant_id: str, plugin_unique_identifier: str) -> None:
        """Tell the enterprise plugin manager before a tenant drops a plugin version.

        Uninstalling and upgrading both remove a version from the tenant. When no tenant uses
        the version any more, the plugin daemon deletes its records, but nothing deletes the
        version's runtime (on Kubernetes: its DifyPlugin, Deployment and pods). The enterprise
        plugin manager therefore keeps the version referenced, so it stays listed in the
        enterprise console and its runtime is removed when an admin uninstalls it there.
        The call is synchronous and never raises: a failure is logged and the caller goes on.
        """
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
            return
        PluginManagerService.try_pre_uninstall_plugin(
            PreUninstallPluginRequest(
                tenant_id=tenant_id,
                plugin_unique_identifier=plugin_unique_identifier,
            )
        )

    @staticmethod
    def upgrade_plugin_with_marketplace(
        tenant_id: str, original_plugin_unique_identifier: str, new_plugin_unique_identifier: str
    ):
        """
        Upgrade plugin with marketplace
        """
        if not dify_config.MARKETPLACE_ENABLED:
            raise ValueError("marketplace is not enabled")

        if original_plugin_unique_identifier == new_plugin_unique_identifier:
            raise ValueError("you should not upgrade plugin with the same plugin")

        # check if plugin pkg is already downloaded
        manager = PluginInstaller()

        permission = PluginService._get_plugin_installation_permission()

        try:
            manager.fetch_plugin_manifest(tenant_id, new_plugin_unique_identifier)
        except Exception:
            # plugin not downloaded yet, download and upload pkg
            pkg = PluginService._download_plugin_pkg(new_plugin_unique_identifier)
            response = manager.upload_pkg(
                tenant_id,
                pkg,
                verify_signature=permission.restrict_to_marketplace_only,
            )

            # check if the plugin is available to install
            PluginService._check_plugin_installation_scope(response.verification)
            PluginService._check_dify_version_compatibility(response.manifest)
        else:
            # already downloaded, the cached pkg still has to satisfy the installation scope
            decode_response = manager.decode_plugin_from_identifier(tenant_id, new_plugin_unique_identifier)
            PluginService._check_plugin_installation_scope(decode_response.verification)
            PluginService._check_dify_version_compatibility(decode_response.manifest)
            marketplace.record_install_plugin_event(new_plugin_unique_identifier)

        PluginService._retain_plugin_version_for_enterprise(tenant_id, original_plugin_unique_identifier)
        result = manager.upgrade_plugin(
            tenant_id,
            original_plugin_unique_identifier,
            new_plugin_unique_identifier,
            PluginInstallationSource.Marketplace,
            {
                "plugin_unique_identifier": new_plugin_unique_identifier,
            },
        )
        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def upgrade_plugin_with_github(
        tenant_id: str,
        original_plugin_unique_identifier: str,
        new_plugin_unique_identifier: str,
        repo: str,
        version: str,
        package: str,
    ):
        """
        Upgrade plugin with github
        """
        PluginService._check_marketplace_only_permission()
        manager = PluginInstaller()
        decode_response = manager.decode_plugin_from_identifier(tenant_id, new_plugin_unique_identifier)
        PluginService._check_dify_version_compatibility(decode_response.manifest)
        PluginService._retain_plugin_version_for_enterprise(tenant_id, original_plugin_unique_identifier)
        result = manager.upgrade_plugin(
            tenant_id,
            original_plugin_unique_identifier,
            new_plugin_unique_identifier,
            PluginInstallationSource.Github,
            {
                "repo": repo,
                "version": version,
                "package": package,
            },
        )
        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def upload_pkg(tenant_id: str, pkg: bytes, verify_signature: bool = False) -> PluginDecodeResponse:
        """
        Upload plugin package files

        returns: plugin_unique_identifier
        """
        PluginService._check_marketplace_only_permission()
        manager = PluginInstaller()
        permission = PluginService._get_plugin_installation_permission()
        response = manager.upload_pkg(
            tenant_id,
            pkg,
            verify_signature=permission.restrict_to_marketplace_only,
        )
        PluginService._check_plugin_installation_scope(response.verification)

        return response

    @staticmethod
    def _download_plugin_pkg(plugin_unique_identifier: str) -> bytes:
        """Download a marketplace package, surfacing HTTP failures as client errors."""
        try:
            return download_plugin_pkg(plugin_unique_identifier)
        except ValueError as e:
            # download_with_size_limit() rejects 4xx/5xx responses. Let the controller translate
            # the status to the console instead of reporting a generic plugin operation failure.
            raise PluginDaemonClientSideError(str(e)) from e

    @staticmethod
    def upload_pkg_from_github(
        tenant_id: str, repo: str, version: str, package: str, verify_signature: bool = False
    ) -> PluginDecodeResponse:
        """
        Install plugin from github release package files,
        returns plugin_unique_identifier
        """
        PluginService._check_marketplace_only_permission()
        try:
            pkg = download_with_size_limit(
                f"https://github.com/{repo}/releases/download/{version}/{package}",
                dify_config.PLUGIN_MAX_PACKAGE_SIZE,
            )
        except ValueError as e:
            raise PluginDaemonClientSideError(str(e)) from e
        permission = PluginService._get_plugin_installation_permission()

        manager = PluginInstaller()
        response = manager.upload_pkg(
            tenant_id,
            pkg,
            verify_signature=permission.restrict_to_marketplace_only,
        )
        PluginService._check_plugin_installation_scope(response.verification)

        return response

    @staticmethod
    def upload_bundle(
        tenant_id: str, bundle: bytes, verify_signature: bool = False
    ) -> Sequence[PluginBundleDependency]:
        """
        Upload a plugin bundle and return the dependencies.
        """
        manager = PluginInstaller()
        PluginService._check_marketplace_only_permission()
        return manager.upload_bundle(tenant_id, bundle, verify_signature)

    @staticmethod
    def install_from_local_pkg(tenant_id: str, plugin_unique_identifiers: Sequence[str]):
        PluginService._check_marketplace_only_permission()

        manager = PluginInstaller()

        for plugin_unique_identifier in plugin_unique_identifiers:
            resp = manager.decode_plugin_from_identifier(tenant_id, plugin_unique_identifier)
            PluginService._check_plugin_installation_scope(resp.verification)
            PluginService._check_dify_version_compatibility(resp.manifest)

        result = manager.install_from_identifiers(
            tenant_id,
            plugin_unique_identifiers,
            PluginInstallationSource.Package,
            [
                {"plugin_unique_identifier": plugin_unique_identifier}
                for plugin_unique_identifier in plugin_unique_identifiers
            ],
        )
        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def install_from_github(tenant_id: str, plugin_unique_identifier: str, repo: str, version: str, package: str):
        """
        Install plugin from github release package files,
        returns plugin_unique_identifier
        """
        PluginService._check_marketplace_only_permission()

        manager = PluginInstaller()
        plugin_decode_response = manager.decode_plugin_from_identifier(tenant_id, plugin_unique_identifier)
        PluginService._check_plugin_installation_scope(plugin_decode_response.verification)
        PluginService._check_dify_version_compatibility(plugin_decode_response.manifest)

        result = manager.install_from_identifiers(
            tenant_id,
            [plugin_unique_identifier],
            PluginInstallationSource.Github,
            [
                {
                    "repo": repo,
                    "version": version,
                    "package": package,
                }
            ],
        )
        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def fetch_marketplace_pkg(tenant_id: str, plugin_unique_identifier: str) -> PluginDeclaration:
        """
        Fetch marketplace package
        """
        if not dify_config.MARKETPLACE_ENABLED:
            raise ValueError("marketplace is not enabled")

        permission = PluginService._get_plugin_installation_permission()

        manager = PluginInstaller()
        try:
            declaration = manager.fetch_plugin_manifest(tenant_id, plugin_unique_identifier)
        except Exception:
            pkg = PluginService._download_plugin_pkg(plugin_unique_identifier)
            response = manager.upload_pkg(
                tenant_id,
                pkg,
                verify_signature=permission.restrict_to_marketplace_only,
            )
            # check if the plugin is available to install
            PluginService._check_plugin_installation_scope(response.verification)
            declaration = response.manifest

        return declaration

    @staticmethod
    def install_from_marketplace_pkg(tenant_id: str, plugin_unique_identifiers: Sequence[str]):
        """
        Install plugin from marketplace package files,
        returns installation task id
        """
        if not dify_config.MARKETPLACE_ENABLED:
            raise ValueError("marketplace is not enabled")

        manager = PluginInstaller()

        # collect actual plugin_unique_identifiers
        actual_plugin_unique_identifiers = []
        metas = []
        permission = PluginService._get_plugin_installation_permission()

        # check if already downloaded
        for plugin_unique_identifier in plugin_unique_identifiers:
            try:
                manager.fetch_plugin_manifest(tenant_id, plugin_unique_identifier)
            except Exception:
                # plugin not downloaded yet, download and upload pkg
                pkg = PluginService._download_plugin_pkg(plugin_unique_identifier)
                response = manager.upload_pkg(
                    tenant_id,
                    pkg,
                    verify_signature=permission.restrict_to_marketplace_only,
                )
                # check if the plugin is available to install
                PluginService._check_plugin_installation_scope(response.verification)
                PluginService._check_dify_version_compatibility(response.manifest)
                # use response plugin_unique_identifier
                actual_plugin_unique_identifiers.append(response.unique_identifier)
                metas.append({"plugin_unique_identifier": response.unique_identifier})
            else:
                # already downloaded, the cached pkg still has to satisfy the installation scope
                plugin_decode_response = manager.decode_plugin_from_identifier(tenant_id, plugin_unique_identifier)
                PluginService._check_plugin_installation_scope(plugin_decode_response.verification)
                PluginService._check_dify_version_compatibility(plugin_decode_response.manifest)
                actual_plugin_unique_identifiers.append(plugin_unique_identifier)
                metas.append({"plugin_unique_identifier": plugin_unique_identifier})

        result = manager.install_from_identifiers(
            tenant_id,
            actual_plugin_unique_identifiers,
            PluginInstallationSource.Marketplace,
            metas,
        )
        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def uninstall(tenant_id: str, plugin_installation_id: str, *, preserve_credentials: bool = False) -> bool:
        """Uninstall a plugin and optionally retain model-provider credentials for replacement."""
        manager = PluginInstaller()

        # Resolve the trusted plugin ID before the daemon removes the installation record.
        plugins = manager.list_plugins(tenant_id)
        plugin = next((p for p in plugins if p.installation_id == plugin_installation_id), None)

        if not plugin:
            result = manager.uninstall(tenant_id, plugin_installation_id)
            if result:
                PluginService.invalidate_plugin_model_providers_cache(tenant_id)
            return result

        PluginService._retain_plugin_version_for_enterprise(tenant_id, plugin.plugin_unique_identifier)

        result = manager.uninstall(tenant_id, plugin_installation_id)
        if not result:
            return False

        if preserve_credentials:
            logger.info("Preserving credentials while replacing plugin: %s", plugin.plugin_id)
        else:
            plugin_id = plugin.plugin_id
            logger.info("Deleting credentials after uninstalling plugin: %s", plugin_id)
            provider_ids: Sequence[str] = []

            with session_factory.create_session() as session, session.begin():
                session.execute(
                    delete(TenantPreferredModelProvider).where(
                        TenantPreferredModelProvider.tenant_id == tenant_id,
                        TenantPreferredModelProvider.provider_name.like(f"{plugin_id}/%"),
                    )
                )

                credential_ids = session.scalars(
                    select(ProviderCredential.id).where(
                        ProviderCredential.tenant_id == tenant_id,
                        ProviderCredential.provider_name.like(f"{plugin_id}/%"),
                    )
                ).all()

                if not credential_ids:
                    logger.info("No credentials found for plugin: %s", plugin_id)
                else:
                    provider_ids = session.scalars(
                        select(Provider.id).where(
                            Provider.tenant_id == tenant_id,
                            Provider.provider_name.like(f"{plugin_id}/%"),
                            Provider.credential_id.in_(credential_ids),
                        )
                    ).all()

                    session.execute(update(Provider).where(Provider.id.in_(provider_ids)).values(credential_id=None))
                    session.execute(
                        delete(ProviderCredential).where(
                            ProviderCredential.id.in_(credential_ids),
                        )
                    )

                    logger.info(
                        "Completed deleting credentials and cleaning provider associations for plugin: %s",
                        plugin_id,
                    )

            for provider_id in provider_ids:
                ProviderCredentialsCache(
                    tenant_id=tenant_id,
                    identity_id=provider_id,
                    cache_type=ProviderCredentialsCacheType.PROVIDER,
                ).delete()

            from core.provider_manager import ProviderConfigurationCacheSource, ProviderManager

            ProviderManager.invalidate_configurations_cache(
                tenant_id,
                sources=(
                    ProviderConfigurationCacheSource.PREFERRED_MODEL_PROVIDERS,
                    ProviderConfigurationCacheSource.PROVIDER_CREDENTIALS,
                ),
            )

        PluginService.invalidate_plugin_model_providers_cache(tenant_id)
        return result

    @staticmethod
    def check_tools_existence(tenant_id: str, provider_ids: Sequence[GenericProviderID]) -> Sequence[bool]:
        """
        Check if the tools exist
        """
        manager = PluginInstaller()
        return manager.check_tools_existence(tenant_id, provider_ids)

    @staticmethod
    def fetch_plugin_readme(tenant_id: str, plugin_unique_identifier: str, language: str) -> str:
        """
        Fetch plugin readme
        """
        manager = PluginInstaller()
        return manager.fetch_plugin_readme(tenant_id, plugin_unique_identifier, language)
