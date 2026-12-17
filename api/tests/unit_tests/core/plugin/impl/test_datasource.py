"""Plugin datasource dispatch tests drive the real daemon client over an injected transport."""

import json
from collections.abc import Callable, Iterable
from types import SimpleNamespace

import httpx
from pydantic import BaseModel, JsonValue
from pytest_mock import MockerFixture

from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    GetOnlineDocumentPageContentRequest,
    OnlineDocumentPagesMessage,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveBrowseFilesResponse,
    OnlineDriveDownloadFileRequest,
    OnlineDriveDownloadMessage,
    WebsiteCrawlMessage,
)
from core.plugin.entities.plugin_daemon import PluginDaemonRawResponse
from core.plugin.impl.datasource import DatasourceStreamPayload, PluginDatasourceManager

_Transformer = Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse]

_CRAWL_FRAME: JsonValue = {"result": {"status": "ready", "web_info_list": [], "total": 0, "completed": 0}}


def _raw_response(data: JsonValue) -> PluginDaemonRawResponse:
    return PluginDaemonRawResponse(code=0, message="", data=data)


def _stream_body(*frames: JsonValue) -> bytes:
    """Serve daemon stream frames: one JSON envelope per line, as the inner-API bridge emits them."""

    return b"".join(json.dumps({"code": 0, "message": "", "data": frame}).encode() + b"\n" for frame in frames)


def _daemon(handler: Callable[[httpx.Request], httpx.Response]) -> PluginDatasourceManager:
    """Wire a manager to a transport, so tests observe real request and response handling."""

    return PluginDatasourceManager(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _datasource_provider(name: str = "provider") -> SimpleNamespace:
    return SimpleNamespace(
        plugin_id="org/plugin",
        declaration=SimpleNamespace(
            identity=SimpleNamespace(name=name),
            datasources=[SimpleNamespace(identity=SimpleNamespace(provider=""))],
        ),
    )


class _DatasourceStreamRequesterFake:
    """Serve canned messages and record typed dispatch payloads."""

    def __init__(self, messages: list[BaseModel]) -> None:
        self.messages = messages
        self.calls: list[tuple[str, str, type[BaseModel], dict[str, str], DatasourceStreamPayload]] = []

    def request_stream[MessageT: BaseModel](
        self,
        method: str,
        path: str,
        response_model: type[MessageT],
        *,
        headers: dict[str, str],
        data: DatasourceStreamPayload,
    ) -> Iterable[MessageT]:
        self.calls.append((method, path, response_model, headers, data))
        return (message for message in self.messages if isinstance(message, response_model))


class TestPluginDatasourceManager:
    def test_fetch_datasource_providers(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        provider = _datasource_provider("remote")
        repack = mocker.patch("core.plugin.impl.datasource.ToolTransformService.repack_provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> list[SimpleNamespace]:
            payload = _raw_response(
                [
                    {
                        "declaration": {
                            "identity": {"name": "remote"},
                            "datasources": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/doc"}}],
                        }
                    }
                ]
            )
            transformed = transformer(payload)
            assert transformed.data == [
                {
                    "declaration": {
                        "identity": {"name": "remote"},
                        "datasources": [{"identity": {"provider": "remote"}, "output_schema": {"resolved": True}}],
                    }
                }
            ]
            return [provider]

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_datasource_providers("tenant-1")

        assert request_mock.call_count == 1
        assert len(result) == 2
        assert result[0].plugin_id == "langgenius/file"
        assert result[1].declaration.identity.name == "org/plugin/remote"
        assert result[1].declaration.datasources[0].identity.provider == "org/plugin/remote"
        repack.assert_called_once_with(tenant_id="tenant-1", provider=provider)

    def test_fetch_installed_datasource_providers(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        provider = _datasource_provider("remote")
        repack = mocker.patch("core.plugin.impl.datasource.ToolTransformService.repack_provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> list[SimpleNamespace]:
            payload = _raw_response(
                [
                    {
                        "declaration": {
                            "identity": {"name": "remote"},
                            "datasources": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/doc"}}],
                        }
                    }
                ]
            )
            transformed = transformer(payload)
            assert transformed.data == [
                {
                    "declaration": {
                        "identity": {"name": "remote"},
                        "datasources": [{"identity": {"provider": "remote"}, "output_schema": {"resolved": True}}],
                    }
                }
            ]
            return [provider]

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_installed_datasource_providers("tenant-1")

        assert request_mock.call_count == 1
        assert len(result) == 1
        assert result[0].declaration.identity.name == "org/plugin/remote"
        assert result[0].declaration.datasources[0].identity.provider == "org/plugin/remote"
        repack.assert_called_once_with(tenant_id="tenant-1", provider=provider)

    def test_fetch_datasource_provider_local_and_remote(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()

        local = manager.fetch_datasource_provider("tenant-1", "langgenius/file/file")
        assert local.plugin_id == "langgenius/file"

        remote = _datasource_provider("provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> SimpleNamespace:
            payload = _raw_response(
                {"declaration": {"datasources": [{"identity": {"provider": "old"}, "output_schema": {"$ref": "#/x"}}]}}
            )
            transformed = transformer(payload)
            assert transformed.data == {
                "declaration": {
                    "datasources": [{"identity": {"provider": "provider"}, "output_schema": {"resolved": True}}]
                }
            }
            return remote

        request_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response", side_effect=fake_request)

        result = manager.fetch_datasource_provider("tenant-1", "org/plugin/provider")

        assert request_mock.call_count == 1
        assert result.declaration.identity.name == "org/plugin/provider"
        assert result.declaration.datasources[0].identity.provider == "org/plugin/provider"

    def test_get_website_crawl_streaming(self) -> None:
        """Inputs: A crawl dispatch whose daemon stream yields one crawl frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed crawl message and posts the typed payload as the daemon body.
        Failure: A wrong route, header, payload shape, or frame type fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body(_CRAWL_FRAME))

        messages = list(
            _daemon(handler).get_website_crawl(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "crawl",
                {"k": "v"},
                {"url": "https://example.com"},
                "website",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], WebsiteCrawlMessage)
        assert messages[0].result.status == "ready"
        assert seen[0].method == "POST"
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/get_website_crawl"
        assert seen[0].headers["x-plugin-id"] == "org/plugin"
        assert json.loads(seen[0].content) == {
            "user_id": "user-1",
            "data": {
                "provider": "provider",
                "datasource": "crawl",
                "credentials": {"k": "v"},
                "datasource_parameters": {"url": "https://example.com"},
            },
        }

    def test_get_online_document_pages_streaming(self) -> None:
        """Inputs: A pages dispatch whose daemon stream yields one empty page list.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed pages message and posts the typed payload as the daemon body.
        Failure: A wrong route, payload shape, or frame type fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"result": []}))

        messages = list(
            _daemon(handler).get_online_document_pages(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "docs",
                {"k": "v"},
                {"workspace": "w1"},
                "online_document",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], OnlineDocumentPagesMessage)
        assert messages[0].result == []
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/get_online_document_pages"
        assert json.loads(seen[0].content) == {
            "user_id": "user-1",
            "data": {
                "provider": "provider",
                "datasource": "docs",
                "credentials": {"k": "v"},
                "datasource_parameters": {"workspace": "w1"},
            },
        }

    def test_get_online_document_page_content_streaming(self) -> None:
        """Inputs: A page-content dispatch whose daemon stream yields one text frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed text message and nests the request model under the page key.
        Failure: A wrong route, request shape, or frame type fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"type": "text", "message": {"text": "page body"}}))

        page = GetOnlineDocumentPageContentRequest(workspace_id="w", page_id="p", type="doc")
        messages = list(
            _daemon(handler).get_online_document_page_content(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "documents",
                {"k": "v"},
                page,
                "online_document",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], DatasourceMessage)
        assert isinstance(messages[0].message, DatasourceMessage.TextMessage)
        assert messages[0].message.text == "page body"
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/get_online_document_page_content"
        assert json.loads(seen[0].content) == {
            "user_id": "user-1",
            "data": {
                "provider": "provider",
                "datasource": "documents",
                "credentials": {"k": "v"},
                "page": {"workspace_id": "w", "page_id": "p", "type": "doc"},
            },
        }

    def test_online_drive_browse_files_streaming(self) -> None:
        """Inputs: A browse dispatch whose daemon stream yields one empty file list.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed browse message and nests the request model under the request key.
        Failure: A wrong route, request shape, or frame type fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"result": []}))

        messages = list(
            _daemon(handler).online_drive_browse_files(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                OnlineDriveBrowseFilesRequest(prefix="/"),
                "online_drive",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], OnlineDriveBrowseFilesResponse)
        assert messages[0].result == []
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/online_drive_browse_files"
        assert json.loads(seen[0].content)["data"]["request"]["prefix"] == "/"

    def test_online_drive_download_file_streaming(self) -> None:
        """Inputs: A download dispatch whose daemon stream yields one text frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns download messages and nests the request model under the request key.
        Failure: A wrong route, request shape, or frame type fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"type": "text", "message": {"text": "chunk"}}))

        messages = list(
            _daemon(handler).online_drive_download_file(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                OnlineDriveDownloadFileRequest(id="file-1"),
                "online_drive",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], OnlineDriveDownloadMessage)
        assert isinstance(messages[0].message, OnlineDriveDownloadMessage.TextMessage)
        assert messages[0].message.text == "chunk"
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/online_drive_download_file"
        assert json.loads(seen[0].content)["data"]["request"] == {"id": "file-1", "bucket": ""}

    def test_validate_provider_credentials_returns_true_when_stream_yields_result(self) -> None:
        """Inputs: A credentials dispatch whose daemon stream yields one boolean result.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the daemon result and posts the typed payload to the validate route.
        Failure: A wrong route, header, or payload shape fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"result": True}))

        validated = _daemon(handler).validate_provider_credentials(
            "tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}
        )

        assert validated is True
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/validate_credentials"
        assert seen[0].headers["x-plugin-id"] == "org/plugin"
        assert json.loads(seen[0].content) == {
            "user_id": "user-1",
            "data": {"provider": "provider", "credentials": {"k": "v"}},
        }

    def test_validate_provider_credentials_returns_false_when_stream_empty(self) -> None:
        """Inputs: A credentials dispatch whose daemon stream closes without a frame.
        Preconditions: The real stream client reads that empty body from an injected transport.
        Result/effects: Returns False because no result frame arrived.
        Failure: Treating an empty stream as valid fails the assertion.
        """
        validated = _daemon(lambda _request: httpx.Response(200, content=_stream_body())).validate_provider_credentials(
            "tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}
        )

        assert validated is False

    def test_injected_stream_requester_replaces_the_daemon_transport(self) -> None:
        """Inputs: An injected stream requester plus a transport that must stay idle.
        Preconditions: The manager receives both dependencies.
        Result/effects: Yields the requester's message without issuing a daemon request.
        Failure: A transport request or a missing message fails the test.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body(_CRAWL_FRAME))

        manager = PluginDatasourceManager(
            httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
            stream_requester=_DatasourceStreamRequesterFake([WebsiteCrawlMessage()]),
        )

        messages = list(
            manager.get_website_crawl(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "crawl",
                {"k": "v"},
                {"url": "https://example.com"},
                "website",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0], WebsiteCrawlMessage)
        assert seen == []

    def test_local_file_provider_template(self) -> None:
        manager = PluginDatasourceManager()

        payload = manager._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
