import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pytest_mock import MockerFixture

from configs import dify_config
from core.helper.marketplace import (
    batch_fetch_plugin_by_ids,
    batch_fetch_plugin_manifests,
    download_plugin_pkg,
    fetch_global_plugin_manifest,
    get_plugin_pkg_url,
    record_install_plugin_event,
)
from core.plugin.entities.marketplace import MarketplacePluginDeclaration, MarketplacePluginSnapshot
from core.plugin.entities.plugin import PluginResourceRequirements
from core.tools.entities.common_entities import I18nObject


def _response(payload: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json=payload, request=httpx.Request("POST", "https://marketplace.test"))


type _MarketplaceStub = Callable[[Callable[[httpx.Request], httpx.Response]], None]


@pytest.fixture
def marketplace_post(mocker: MockerFixture) -> Iterator[_MarketplaceStub]:
    """Answer the module's POST requests from a handler instead of the network."""
    with ExitStack() as stack:

        def install(answer: Callable[[httpx.Request], httpx.Response]) -> None:
            client = stack.enter_context(httpx.Client(transport=httpx.MockTransport(answer)))
            mocker.patch("core.helper.marketplace.httpx.post", client.post)

        yield install


def _answer_once(
    path: str, body: dict[str, str] | dict[str, list[str]], response: httpx.Response
) -> Callable[[httpx.Request], httpx.Response]:
    """Return the response for the first request, which must be exactly the expected one."""
    responses = [response]

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == path
        assert json.loads(request.content) == body
        assert request.extensions["timeout"] == {"connect": 30, "read": 30, "write": 30, "pool": 30}
        if path == "/api/v1/plugins/batch":
            assert request.headers["X-Dify-Version"] == dify_config.project.version
        return responses.pop()

    return answer


def _declaration(name: str, memory: int) -> MarketplacePluginDeclaration:
    return MarketplacePluginDeclaration(
        name=name,
        org="test",
        plugin_id=f"test/{name}",
        icon=f"{name}.png",
        label=I18nObject(en_US=f"Plugin {name}"),
        brief=I18nObject(en_US=f"Brief {name}"),
        resource=PluginResourceRequirements(memory=memory),
        latest_version="1.0.0",
        latest_package_identifier=f"test/{name}:1.0.0@checksum",
        status="active",
        deprecated_reason="",
        alternative_plugin_id="",
    )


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


def test_batch_fetch_plugin_by_ids_returns_plugins_from_response(marketplace_post: _MarketplaceStub) -> None:
    response = httpx.Response(200, json={"data": {"plugins": [{"id": "p1"}]}})
    marketplace_post(_answer_once("/api/v1/plugins/batch", {"plugin_ids": ["p1"]}, response))

    assert batch_fetch_plugin_by_ids(["p1"]) == [{"id": "p1"}]


def test_batch_fetch_plugin_by_ids_rejects_invalid_plugins_response(mocker: MockerFixture) -> None:
    response = _response({"data": {"plugins": ["p1"]}})
    mocker.patch("core.helper.marketplace.httpx.post", return_value=response)

    with pytest.raises(ValueError, match="plugins list"):
        batch_fetch_plugin_by_ids(["p1"])


def test_batch_fetch_plugin_manifests_returns_empty_for_empty_input(mocker: MockerFixture) -> None:
    post_mock = mocker.patch("core.helper.marketplace.httpx.post")

    assert batch_fetch_plugin_manifests([]) == []
    post_mock.assert_not_called()


def test_batch_fetch_plugin_manifests_validates_and_returns_plugins(marketplace_post: _MarketplaceStub) -> None:
    plugins = [_declaration("a", memory=256), _declaration("b", memory=512)]
    response = httpx.Response(200, json={"data": {"plugins": [plugin.model_dump(mode="json") for plugin in plugins]}})
    marketplace_post(_answer_once("/api/v1/plugins/batch", {"plugin_ids": ["test/a", "test/b"]}, response))

    assert batch_fetch_plugin_manifests(["test/a", "test/b"]) == plugins


@pytest.mark.parametrize("payload", [{}, {"data": None}, {"data": {"plugins": None}}, {"data": {"plugins": [{}]}}])
def test_an_odd_batch_answer_is_a_value_error(marketplace_post: _MarketplaceStub, payload: dict[str, object]) -> None:
    marketplace_post(lambda _request: httpx.Response(200, json=payload))

    with pytest.raises(ValueError, match="_MarketplaceBatchResponse"):
        batch_fetch_plugin_manifests(["acme/p1"])


def test_record_install_plugin_event_posts_identifier(marketplace_post: _MarketplaceStub) -> None:
    response = httpx.Response(200, json={"data": "ok"})
    marketplace_post(
        _answer_once("/api/v1/stats/plugins/install_count", {"unique_identifier": "plugin.a"}, response),
    )

    record_install_plugin_event("plugin.a")

    # Only the stub's single answer gives the response a request, so the event was really sent.
    assert response.request.method == "POST"


@pytest.mark.parametrize("status_code", [302, 404, 500])
@pytest.mark.parametrize(
    "send",
    [
        lambda: batch_fetch_plugin_by_ids(["p1"]),
        lambda: batch_fetch_plugin_manifests(["p1"]),
        lambda: record_install_plugin_event("plugin.a"),
    ],
    ids=["by-ids", "manifests", "install-event"],
)
def test_marketplace_error_status_is_raised(
    marketplace_post: _MarketplaceStub, send: Callable[[], object], status_code: int
) -> None:
    marketplace_post(lambda _request: httpx.Response(status_code, json={"data": {"plugins": [{"id": "p1"}]}}))

    with pytest.raises(httpx.HTTPStatusError):
        send()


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
