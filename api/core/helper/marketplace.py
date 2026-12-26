import logging
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict
from yarl import URL

from configs import dify_config
from core.helper.download import download_with_size_limit
from core.plugin.entities.marketplace import MarketplacePluginDeclaration, MarketplacePluginSnapshot
from extensions.ext_redis import redis_client

marketplace_api_url = URL(str(dify_config.MARKETPLACE_API_URL))
logger = logging.getLogger(__name__)

MARKETPLACE_TIMEOUT = 30


def get_plugin_pkg_url(plugin_unique_identifier: str) -> str:
    query = urlencode({"unique_identifier": plugin_unique_identifier})
    return f"{marketplace_api_url / 'api/v1/plugins/download-url'}?{query}"


def download_plugin_pkg(plugin_unique_identifier: str) -> bytes:
    return download_with_size_limit(get_plugin_pkg_url(plugin_unique_identifier), dify_config.PLUGIN_MAX_PACKAGE_SIZE)


class _MarketplaceBatch(BaseModel):
    plugins: list[MarketplacePluginDeclaration]


class _MarketplaceBatchResponse(BaseModel):
    data: _MarketplaceBatch


def batch_fetch_plugin_manifests(
    plugin_ids: list[str], *, timeout: float = MARKETPLACE_TIMEOUT
) -> Sequence[MarketplacePluginDeclaration]:
    if len(plugin_ids) == 0:
        return []

    url = str(marketplace_api_url / "api/v1/plugins/batch")
    response = httpx.post(
        url,
        json={"plugin_ids": plugin_ids},
        headers={"X-Dify-Version": dify_config.project.version},
        timeout=timeout,
    )
    response.raise_for_status()

    return _MarketplaceBatchResponse.model_validate_json(response.content).data.plugins


def batch_fetch_plugin_by_ids(plugin_ids: list[str]) -> list[dict[str, Any]]:
    if not plugin_ids:
        return []

    url = str(marketplace_api_url / "api/v1/plugins/batch")
    response = httpx.post(
        url,
        json={"plugin_ids": plugin_ids},
        headers={"X-Dify-Version": dify_config.project.version},
        timeout=MARKETPLACE_TIMEOUT,
    )
    response.raise_for_status()

    data = response.json()
    plugins = data.get("data", {}).get("plugins", [])
    if not isinstance(plugins, list):
        raise ValueError("Marketplace did not return a valid plugins list")

    result: list[dict[str, Any]] = []
    for plugin in plugins:
        if not isinstance(plugin, dict) or not all(isinstance(key, str) for key in plugin):
            raise ValueError("Marketplace did not return a valid plugins list")
        result.append(plugin)
    return result


class MarketplaceVerification(BaseModel):
    model_config = ConfigDict(extra="ignore")

    authorized_category: str


class MarketplaceSearchItem(BaseModel):
    """The fields read from one marketplace search hit; the rest are ignored."""

    model_config = ConfigDict(extra="ignore")

    plugin_id: str
    latest_version: str
    latest_package_identifier: str
    category: str
    label: dict[str, str]
    brief: dict[str, str]
    verification: MarketplaceVerification | None = None
    install_count: int


class MarketplaceSearchPage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    plugins: list[MarketplaceSearchItem]
    total: int


class _MarketplaceSearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    data: MarketplaceSearchPage


class MarketplaceSearchUnavailableError(Exception):
    """The marketplace could not be reached or answered with something other than a search page."""


def search_plugins(
    *, query: str, category: str, page: int, page_size: int, timeout: float = MARKETPLACE_TIMEOUT
) -> MarketplaceSearchPage:
    """The marketplace's own search, with the body the web plugin page sends."""
    url = str(marketplace_api_url / "api/v1/plugins/search/advanced")
    try:
        response = httpx.post(
            url,
            json={
                "page": page,
                "page_size": page_size,
                "query": query,
                "category": category,
                "sort_by": "install_count",
                "sort_order": "DESC",
                "tags": [],
                "exclude": [],
                "type": "plugin",
            },
            headers={"X-Dify-Version": dify_config.project.version},
            timeout=timeout,
        )
        response.raise_for_status()
        return _MarketplaceSearchResponse.model_validate_json(response.content).data
    except (httpx.HTTPError, ValueError) as error:
        raise MarketplaceSearchUnavailableError(str(error)) from error


def record_install_plugin_event(plugin_unique_identifier: str) -> None:
    url = str(marketplace_api_url / "api/v1/stats/plugins/install_count")
    response = httpx.post(url, json={"unique_identifier": plugin_unique_identifier}, timeout=MARKETPLACE_TIMEOUT)
    response.raise_for_status()


def fetch_global_plugin_manifest(cache_key_prefix: str, cache_ttl: int) -> int:
    """
    Fetch all plugin manifests from marketplace and cache them in Redis.
    This should be called once per check cycle to populate the instance-level cache.

    Args:
        cache_key_prefix: Redis key prefix for caching plugin manifests
        cache_ttl: Cache TTL in seconds

    Returns:
        The number of plugin snapshots that were cached. Callers should treat ``0`` as an
        unusable snapshot rather than an empty marketplace, and fall back to per-plugin
        lookups instead of silently skipping upgrades.

    Raises:
        httpx.HTTPError: If the HTTP request fails
        Exception: If any other error occurs during fetching or caching
    """
    url = str(marketplace_api_url / "api/v1/dist/plugins/manifest.json")
    response = httpx.get(url, headers={"X-Dify-Version": dify_config.project.version}, timeout=MARKETPLACE_TIMEOUT)
    response.raise_for_status()

    raw_json = response.json()
    plugins_data = raw_json.get("plugins", [])

    # Parse and cache all plugin snapshots
    cached_count = 0
    for plugin_data in plugins_data:
        plugin_snapshot = MarketplacePluginSnapshot.model_validate(plugin_data)
        redis_client.setex(
            name=f"{cache_key_prefix}{plugin_snapshot.plugin_id}",
            time=cache_ttl,
            value=plugin_snapshot.model_dump_json(),
        )
        cached_count += 1

    return cached_count
