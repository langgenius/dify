from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pytest_mock import MockerFixture

from core.helper.marketplace import (
    batch_fetch_plugin_by_ids,
    batch_fetch_plugin_manifests,
    download_plugin_pkg,
    fetch_global_plugin_manifest,
    get_plugin_pkg_url,
    record_install_plugin_event,
)
from core.plugin.entities.marketplace import MarketplacePluginSnapshot


def _response(payload: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json=payload, request=httpx.Request("POST", "https://marketplace.test"))


def test_get_plugin_pkg_url_uses_download_url_endpoint() -> None:
    """Given a checksum-bearing identifier, require the exact endpoint and lossless query encoding."""
    url = get_plugin_pkg_url("langgenius/openai:0.4.2@checksum")

    parsed = urlparse(url)
    assert parsed.path == "/api/v1/plugins/download-url"
    assert parse_qs(parsed.query) == {"unique_identifier": ["langgenius/openai:0.4.2@checksum"]}


def test_download_plugin_pkg_delegates_with_configured_size(
    mocker: MockerFixture, config_overrides: Callable[..., None]
) -> None:
    """Given a package size limit, pass the exact endpoint and identifier to the downloader."""
    mocked_download = mocker.patch("core.helper.marketplace.download_with_size_limit", return_value=b"pkg")
    config_overrides(PLUGIN_MAX_PACKAGE_SIZE=1234)

    result = download_plugin_pkg("langgenius/openai:0.4.2@checksum")

    assert result == b"pkg"
    mocked_download.assert_called_once()
    called_url, called_limit = mocked_download.call_args.args
    parsed = urlparse(called_url)
    assert parsed.path == "/api/v1/plugins/download-url"
    assert parse_qs(parsed.query) == {"unique_identifier": ["langgenius/openai:0.4.2@checksum"]}
    assert called_limit == 1234


def test_batch_fetch_plugin_by_ids_returns_empty_for_empty_input(mocker: MockerFixture) -> None:
    post_mock = mocker.patch("core.helper.marketplace.httpx.post")

    assert batch_fetch_plugin_by_ids([]) == []
    post_mock.assert_not_called()


def test_batch_fetch_plugin_by_ids_returns_plugins_from_response(mocker: MockerFixture) -> None:
    response = _response({"data": {"plugins": [{"id": "p1"}]}})
    check_status = mocker.spy(response, "raise_for_status")
    post_mock = mocker.patch("core.helper.marketplace.httpx.post", return_value=response)

    plugins = batch_fetch_plugin_by_ids(["p1"])

    assert plugins == [{"id": "p1"}]
    post_mock.assert_called_once()
    check_status.assert_called_once()


def test_batch_fetch_plugin_by_ids_rejects_invalid_plugins_response(mocker: MockerFixture) -> None:
    response = _response({"data": {"plugins": ["p1"]}})
    mocker.patch("core.helper.marketplace.httpx.post", return_value=response)

    with pytest.raises(ValueError, match="plugins list"):
        batch_fetch_plugin_by_ids(["p1"])


def test_batch_fetch_plugin_manifests_returns_empty_for_empty_input(mocker: MockerFixture) -> None:
    post_mock = mocker.patch("core.helper.marketplace.httpx.post")

    assert batch_fetch_plugin_manifests([]) == []
    post_mock.assert_not_called()


def _listed(plugin_id: str) -> dict[str, object]:
    org, _, name = plugin_id.partition("/")
    return {
        "name": name,
        "org": org,
        "plugin_id": plugin_id,
        "icon": "icon.svg",
        "label": {"en_US": name},
        "brief": {"en_US": name},
        "resource": {"memory": 1},
        "latest_version": "1.0.0",
        "latest_package_identifier": f"{plugin_id}:1.0.0@checksum",
        "status": "active",
        "deprecated_reason": "",
        "alternative_plugin_id": "",
    }


def test_batch_fetch_plugin_manifests_validates_and_returns_plugins(mocker: MockerFixture) -> None:
    response = _response({"data": {"plugins": [_listed("acme/p1"), _listed("acme/p2")]}})
    check_status = mocker.spy(response, "raise_for_status")
    post_mock = mocker.patch("core.helper.marketplace.httpx.post", return_value=response)

    result = batch_fetch_plugin_manifests(["acme/p1", "acme/p2"])

    assert [manifest.plugin_id for manifest in result] == ["acme/p1", "acme/p2"]
    post_mock.assert_called_once()
    check_status.assert_called_once()


@pytest.mark.parametrize("payload", [{}, {"data": None}, {"data": {"plugins": None}}, {"data": {"plugins": [{}]}}])
def test_an_odd_batch_answer_is_a_value_error(mocker: MockerFixture, payload: dict[str, object]) -> None:
    mocker.patch("core.helper.marketplace.httpx.post", return_value=_response(payload))

    with pytest.raises(ValueError, match="_MarketplaceBatchResponse"):
        batch_fetch_plugin_manifests(["acme/p1"])


def test_record_install_plugin_event_posts_and_checks_status(mocker: MockerFixture) -> None:
    response = _response({})
    check_status = mocker.spy(response, "raise_for_status")
    post_mock = mocker.patch("core.helper.marketplace.httpx.post", return_value=response)

    record_install_plugin_event("plugin.a")

    post_mock.assert_called_once()
    check_status.assert_called_once()


def test_fetch_global_plugin_manifest_caches_each_plugin(mocker: MockerFixture) -> None:
    snapshots = [
        MarketplacePluginSnapshot(
            org="test",
            name=name,
            latest_version="1.0.0",
            latest_package_identifier=f"test/{name}:1.0.0@checksum",
            latest_package_url=f"https://marketplace.test/{name}",
        )
        for name in ("a", "b")
    ]
    response = _response({"plugins": [snapshot.model_dump() for snapshot in snapshots]})
    mocker.patch("core.helper.marketplace.httpx.get", return_value=response)

    setex_mock = mocker.patch("core.helper.marketplace.redis_client.setex")

    cached_count = fetch_global_plugin_manifest("prefix:", 60)

    assert cached_count == 2
    for snapshot in snapshots:
        setex_mock.assert_any_call(name=f"prefix:{snapshot.plugin_id}", time=60, value=snapshot.model_dump_json())


def test_fetch_global_plugin_manifest_reports_zero_for_empty_snapshot(mocker: MockerFixture) -> None:
    """An empty snapshot must be reported so callers can fall back instead of upgrading nothing."""
    empty_plugins: list[dict[str, object]] = []
    response = _response({"metadata": {"plugin_count": 0}, "plugins": empty_plugins})
    mocker.patch("core.helper.marketplace.httpx.get", return_value=response)
    setex_mock = mocker.patch("core.helper.marketplace.redis_client.setex")

    cached_count = fetch_global_plugin_manifest("prefix:", 60)

    assert cached_count == 0
    setex_mock.assert_not_called()


def test_fetch_global_plugin_manifest_reports_zero_when_plugins_key_missing(mocker: MockerFixture) -> None:
    response = _response({"metadata": {"plugin_count": 0}})
    mocker.patch("core.helper.marketplace.httpx.get", return_value=response)
    setex_mock = mocker.patch("core.helper.marketplace.redis_client.setex")

    assert fetch_global_plugin_manifest("prefix:", 60) == 0
    setex_mock.assert_not_called()
