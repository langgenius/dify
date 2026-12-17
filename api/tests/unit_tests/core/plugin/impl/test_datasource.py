"""Datasource dispatch tests exercise the daemon client through its injected collaborators."""

import json
from collections.abc import Callable, Iterable

import httpx
from pydantic import BaseModel, JsonValue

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
from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from core.plugin.impl.datasource import DatasourceStreamPayload, PluginDatasourceManager

_CRAWL_FRAME: JsonValue = {"result": {"status": "ready", "web_info_list": [], "total": 0, "completed": 0}}

_FILE_SCHEMA_REF: JsonValue = {
    "type": "object",
    "properties": {"doc": {"$ref": "https://dify.ai/schemas/v1/file.json"}},
}


def _envelope(data: JsonValue) -> dict[str, JsonValue]:
    """Serve one daemon envelope, as the inner-API bridge emits it."""

    return {"code": 0, "message": "", "data": data}


def _stream_body(*frames: JsonValue) -> bytes:
    """Serve daemon stream frames: one JSON envelope per line."""

    return b"".join(json.dumps(_envelope(frame)).encode() + b"\n" for frame in frames)


def _daemon(handler: Callable[[httpx.Request], httpx.Response]) -> PluginDatasourceManager:
    """Wire a manager to a transport, so tests observe real request and response handling."""

    return PluginDatasourceManager(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _provider_payload(
    name: str = "remote", *, icon: str = "icon.svg", output_schema: JsonValue = None
) -> dict[str, JsonValue]:
    """Build one daemon provider declaration, with a stale datasource provider name to be rewritten."""

    return {
        "provider": name,
        "plugin_unique_identifier": "org/plugin:0.0.1",
        "plugin_id": "org/plugin",
        "declaration": {
            "identity": {
                "author": "org",
                "name": name,
                "label": {"en_US": name, "zh_Hans": name},
                "icon": icon,
                "description": {"en_US": name, "zh_Hans": name},
            },
            "credentials_schema": [],
            "provider_type": "online_document",
            "datasources": [
                {
                    "identity": {
                        "author": "org",
                        "name": "docs",
                        "provider": "stale",
                        "label": {"en_US": "docs", "zh_Hans": "docs"},
                    },
                    "parameters": [],
                    "description": {"en_US": "docs", "zh_Hans": "docs"},
                    "output_schema": output_schema,
                }
            ],
        },
    }


def _provider(
    name: str = "remote", *, icon: str = "icon.svg", output_schema: JsonValue = None
) -> PluginDatasourceProviderEntity:
    return PluginDatasourceProviderEntity.model_validate(
        _provider_payload(name, icon=icon, output_schema=output_schema)
    )


class _SchemaResolver:
    """Stand in for the Dify schema resolver and record the schemas handed to it."""

    def __init__(self, resolved: JsonValue) -> None:
        self.resolved = resolved
        self.seen: list[JsonValue] = []

    def __call__(self, schema: JsonValue) -> JsonValue:
        self.seen.append(schema)
        return self.resolved


class _DatasourceStreamRequesterFake:
    """Serve canned messages and count the dispatches routed through the injected seam."""

    def __init__(self, messages: list[BaseModel]) -> None:
        self.messages = messages
        self.dispatches: list[tuple[str, str, str]] = []

    def request_stream[MessageT: BaseModel](
        self,
        method: str,
        path: str,
        response_model: type[MessageT],
        *,
        headers: dict[str, str],
        data: DatasourceStreamPayload,
    ) -> Iterable[MessageT]:
        del headers, data
        self.dispatches.append((method, path, response_model.__name__))
        return (message for message in self.messages if isinstance(message, response_model))


class TestPluginDatasourceManager:
    def test_fetch_datasource_providers(self) -> None:
        """Inputs: A daemon provider listing whose datasource carries a stale provider name.
        Preconditions: The real client reads the listing from an injected transport.
        Result/effects: Returns the local file provider first, then the daemon provider with its
        identity and datasource names qualified by the plugin id.
        Failure: A wrong page, a missing local provider, or an unqualified name fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_envelope([_provider_payload()]))

        result = _daemon(handler).fetch_datasource_providers("tenant-1")

        assert [provider.plugin_id for provider in result] == ["langgenius/file", "org/plugin"]
        assert result[1].declaration.identity.name == "org/plugin/remote"
        assert result[1].declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert seen[0].url.path == "/plugin/tenant-1/management/datasources"
        assert seen[0].url.params["page"] == "1"
        assert seen[0].url.params["page_size"] == "256"

    def test_fetch_installed_datasource_providers(self) -> None:
        """Inputs: A daemon provider listing without the built-in local file provider.
        Preconditions: The real client reads the listing from an injected transport.
        Result/effects: Returns only the installed daemon providers, with qualified names.
        Failure: Returning the local provider, or an unqualified name, fails the assertions.
        """
        result = _daemon(
            lambda _request: httpx.Response(200, json=_envelope([_provider_payload()]))
        ).fetch_installed_datasource_providers("tenant-1")

        assert len(result) == 1
        assert result[0].declaration.identity.name == "org/plugin/remote"
        assert result[0].declaration.datasources[0].identity.provider == "org/plugin/remote"

    def test_fetch_datasource_provider_local_and_remote(self) -> None:
        """Inputs: The built-in local file provider and a remote provider fetched from the daemon.
        Preconditions: The local provider is served without any daemon request.
        Result/effects: Returns the local provider unchanged and the remote provider with qualified names.
        Failure: A daemon request for the local provider, or an unqualified remote name, fails the test.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_envelope(_provider_payload()))

        manager = _daemon(handler)

        local = manager.fetch_datasource_provider("tenant-1", "langgenius/file/file")

        assert local.plugin_id == "langgenius/file"
        assert seen == []

        remote = manager.fetch_datasource_provider("tenant-1", "org/plugin/remote")

        assert remote.declaration.identity.name == "org/plugin/remote"
        assert remote.declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert seen[0].url.path == "/plugin/tenant-1/management/datasource"
        assert seen[0].url.params["provider"] == "remote"
        assert seen[0].url.params["plugin_id"] == "org/plugin"

    def test_fetch_datasource_providers_resolves_schema_refs(self) -> None:
        """Inputs: A provider listing whose datasource schema still holds a Dify schema reference.
        Preconditions: The manager receives the schema resolver as a dependency.
        Result/effects: Stores the resolver's expansion as the datasource output schema.
        Failure: Leaving the reference unresolved, or ignoring the injected resolver, fails the test.
        """
        resolved: JsonValue = {"type": "object", "properties": {"doc": {"type": "string"}}}
        resolver = _SchemaResolver(resolved)

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=_envelope([_provider_payload(output_schema=_FILE_SCHEMA_REF)]))

        result = PluginDatasourceManager(
            httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
            schema_resolver=resolver,
        ).fetch_datasource_providers("tenant-1")

        assert result[1].declaration.datasources[0].output_schema == resolved
        assert resolver.seen == [_FILE_SCHEMA_REF]

    def test_fetch_datasource_providers_resolves_schema_refs_by_default(self) -> None:
        """Inputs: A provider listing whose datasource schema references the builtin file schema.
        Preconditions: No resolver is injected, so the production resolver reads the builtin registry.
        Result/effects: The stored output schema is the expanded file schema, not the reference.
        Failure: Leaving the reference unexpanded fails the test.
        """
        result = _daemon(
            lambda _request: httpx.Response(
                200, json=_envelope([_provider_payload(output_schema=_FILE_SCHEMA_REF)])
            )
        ).fetch_datasource_providers("tenant-1")

        output_schema = result[1].declaration.datasources[0].output_schema

        assert output_schema is not None
        assert output_schema["properties"]["doc"]["title"] == "File"

    def test_fetch_datasource_providers_repacks_provider_icons(self) -> None:
        """Inputs: A daemon provider listing whose provider icon is a bare plugin asset file name.
        Preconditions: The icon is served from the plugin asset endpoint for the current tenant.
        Result/effects: Rewrites the icon into the console plugin-icon URL for that tenant.
        Failure: Leaving the bare file name fails the assertion.
        """
        result = _daemon(
            lambda _request: httpx.Response(200, json=_envelope([_provider_payload(icon="icon.svg")]))
        ).fetch_datasource_providers("tenant-1")

        assert result[1].declaration.identity.icon == (
            "/console/api/workspaces/current/plugin/icon?tenant_id=tenant-1&filename=icon.svg"
        )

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
        """Inputs: The built-in local file provider template.
        Preconditions: None; the template is static.
        Result/effects: Describes the langgenius/file provider as a local_file datasource provider.
        Failure: A missing or renamed field fails the assertions.
        """
        payload = PluginDatasourceManager()._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
