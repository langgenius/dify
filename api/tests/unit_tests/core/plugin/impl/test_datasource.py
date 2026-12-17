from collections.abc import Callable, Iterable
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, JsonValue, ValidationError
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
from core.plugin.entities.plugin_daemon import PluginBasicBooleanResponse, PluginDaemonRawResponse
from core.plugin.impl.datasource import (
    DatasourceCredentials,
    DatasourceParametersPayload,
    DatasourceParametersStreamPayload,
    DatasourceStreamPayload,
    OnlineDocumentPageContentPayload,
    OnlineDocumentPageContentStreamPayload,
    OnlineDriveBrowseFilesPayload,
    OnlineDriveBrowseFilesStreamPayload,
    OnlineDriveDownloadFilePayload,
    OnlineDriveDownloadStreamPayload,
    PluginDatasourceManager,
    ValidateProviderCredentialsPayload,
    ValidateProviderCredentialsStreamPayload,
)

_Transformer = Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse]


def _raw_response(data: JsonValue) -> PluginDaemonRawResponse:
    return PluginDaemonRawResponse(code=0, message="", data=data)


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


def _credentials() -> DatasourceCredentials:
    return DatasourceCredentials.model_validate({"k": "v"})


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
        message = WebsiteCrawlMessage()
        requester = _DatasourceStreamRequesterFake([message])
        manager = PluginDatasourceManager(stream_requester=requester)

        assert list(
            manager.get_website_crawl(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "crawl",
                {"k": "v"},
                {"url": "https://example.com"},
                "website",
            )
        ) == [message]

        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/get_website_crawl",
                WebsiteCrawlMessage,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                DatasourceParametersStreamPayload(
                    user_id="user-1",
                    data=DatasourceParametersPayload(
                        provider="provider",
                        datasource="crawl",
                        credentials=_credentials(),
                        datasource_parameters={"url": "https://example.com"},
                    ),
                ),
            )
        ]

    def test_get_online_document_pages_streaming(self) -> None:
        message = OnlineDocumentPagesMessage(result=[])
        requester = _DatasourceStreamRequesterFake([message])
        manager = PluginDatasourceManager(stream_requester=requester)

        assert list(
            manager.get_online_document_pages(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "docs",
                {"k": "v"},
                {"workspace": "w1"},
                "online_document",
            )
        ) == [message]

        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/get_online_document_pages",
                OnlineDocumentPagesMessage,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                DatasourceParametersStreamPayload(
                    user_id="user-1",
                    data=DatasourceParametersPayload(
                        provider="provider",
                        datasource="docs",
                        credentials=_credentials(),
                        datasource_parameters={"workspace": "w1"},
                    ),
                ),
            )
        ]

    def test_get_online_document_page_content_streaming(self) -> None:
        message = DatasourceMessage(message=DatasourceMessage.TextMessage(text="content"))
        requester = _DatasourceStreamRequesterFake([message])
        manager = PluginDatasourceManager(stream_requester=requester)
        page = GetOnlineDocumentPageContentRequest(workspace_id="w", page_id="p", type="doc")

        assert list(
            manager.get_online_document_page_content(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "docs",
                {"k": "v"},
                page,
                "online_document",
            )
        ) == [message]

        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/get_online_document_page_content",
                DatasourceMessage,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                OnlineDocumentPageContentStreamPayload(
                    user_id="user-1",
                    data=OnlineDocumentPageContentPayload(
                        provider="provider",
                        datasource="docs",
                        credentials=_credentials(),
                        page=page,
                    ),
                ),
            )
        ]

    def test_online_drive_browse_files_streaming(self) -> None:
        message = OnlineDriveBrowseFilesResponse(result=[])
        requester = _DatasourceStreamRequesterFake([message])
        manager = PluginDatasourceManager(stream_requester=requester)
        request = OnlineDriveBrowseFilesRequest(prefix="/")

        assert list(
            manager.online_drive_browse_files(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                request,
                "online_drive",
            )
        ) == [message]

        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/online_drive_browse_files",
                OnlineDriveBrowseFilesResponse,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                OnlineDriveBrowseFilesStreamPayload(
                    user_id="user-1",
                    data=OnlineDriveBrowseFilesPayload(
                        provider="provider",
                        datasource="drive",
                        credentials=_credentials(),
                        request=request,
                    ),
                ),
            )
        ]

    def test_online_drive_download_file_streaming(self) -> None:
        download = OnlineDriveDownloadMessage(message=OnlineDriveDownloadMessage.TextMessage(text="download"))
        request = OnlineDriveDownloadFileRequest(id="file-1")
        requester = _DatasourceStreamRequesterFake([download])
        manager = PluginDatasourceManager(stream_requester=requester)

        assert list(
            manager.online_drive_download_file(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                request,
                "online_drive",
            )
        ) == [download]

        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/online_drive_download_file",
                OnlineDriveDownloadMessage,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                OnlineDriveDownloadStreamPayload(
                    user_id="user-1",
                    data=OnlineDriveDownloadFilePayload(
                        provider="provider",
                        datasource="drive",
                        credentials=_credentials(),
                        request=request,
                    ),
                ),
            )
        ]

    def test_validate_provider_credentials_returns_true_when_stream_yields_result(self) -> None:
        requester = _DatasourceStreamRequesterFake([PluginBasicBooleanResponse(result=True)])
        manager = PluginDatasourceManager(stream_requester=requester)

        assert manager.validate_provider_credentials("tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}) is True
        assert requester.calls == [
            (
                "POST",
                "plugin/tenant-1/dispatch/datasource/validate_credentials",
                PluginBasicBooleanResponse,
                {"X-Plugin-ID": "org/plugin", "Content-Type": "application/json"},
                ValidateProviderCredentialsStreamPayload(
                    user_id="user-1",
                    data=ValidateProviderCredentialsPayload(
                        provider="provider",
                        credentials=_credentials(),
                    ),
                ),
            )
        ]

    def test_validate_provider_credentials_returns_false_when_stream_empty(self) -> None:
        manager = PluginDatasourceManager(stream_requester=_DatasourceStreamRequesterFake([]))

        assert (
            manager.validate_provider_credentials("tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}) is False
        )

    def test_stream_fallback_serializes_typed_payload(self, mocker: MockerFixture) -> None:
        """Inputs: No injected stream requester and one typed dispatch payload.
        Preconditions: The daemon transport is patched on the manager.
        Result/effects: Forwards the route, response model, headers, and serialized payload body.
        Failure: Transport or serialization errors fail the test.
        """
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter([WebsiteCrawlMessage()])

        assert list(
            manager.get_website_crawl(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "crawl",
                {"k": "v"},
                {"url": "https://example.com"},
                "website",
            )
        ) == [WebsiteCrawlMessage()]

        assert stream_mock.call_count == 1
        assert stream_mock.call_args.args == (
            "POST",
            "plugin/tenant-1/dispatch/datasource/get_website_crawl",
            WebsiteCrawlMessage,
        )
        assert stream_mock.call_args.kwargs["data"] == {
            "user_id": "user-1",
            "data": {
                "provider": "provider",
                "datasource": "crawl",
                "credentials": {"k": "v"},
                "datasource_parameters": {"url": "https://example.com"},
            },
        }

    def test_stream_fallback_serializes_nested_payload(self, mocker: MockerFixture) -> None:
        """Inputs: No injected stream requester and one payload with a nested request model.
        Preconditions: The daemon transport is patched on the manager.
        Result/effects: Serializes the nested BaseModel into the same dict shape the old literal body used.
        Failure: Transport or serialization errors fail the test.
        """
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter([DatasourceMessage(message=DatasourceMessage.TextMessage(text="content"))])
        page = GetOnlineDocumentPageContentRequest(workspace_id="w", page_id="p", type="doc")

        assert list(
            manager.get_online_document_page_content(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "documents",
                {"k": "v"},
                page,
                "online_document",
            )
        ) == [DatasourceMessage(message=DatasourceMessage.TextMessage(text="content"))]

        assert stream_mock.call_args.args == (
            "POST",
            "plugin/tenant-1/dispatch/datasource/get_online_document_page_content",
            DatasourceMessage,
        )
        assert stream_mock.call_args.kwargs["data"] == {
            "user_id": "user-1",
            "data": {
                "provider": "provider",
                "datasource": "documents",
                "credentials": {"k": "v"},
                "page": {"workspace_id": "w", "page_id": "p", "type": "doc"},
            },
        }

    def test_credentials_validation_error_hides_input(self) -> None:
        """Inputs: Credentials containing a value that is not JSON serializable.
        Preconditions: The dispatch boundary parses credentials into DatasourceCredentials.
        Result/effects: Raises ValidationError without echoing the rejected value.
        Failure: A message containing the secret fails the test.
        """
        secret = b"sk-live-SECRET-abc123"

        with pytest.raises(ValidationError) as excinfo:
            DatasourceCredentials.model_validate({"api_key": secret})

        assert "SECRET" not in str(excinfo.value)

    def test_local_file_provider_template(self) -> None:
        manager = PluginDatasourceManager()

        payload = manager._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
