"""Plugin datasource manager tests drive the real daemon client over an injected transport."""

import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import JsonValue

from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
    GetOnlineDocumentPageContentRequest,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveDownloadFileRequest,
    OnlineDriveDownloadMessage,
    WebsiteCrawlMessage,
)
from core.plugin.entities.plugin_daemon import (
    PluginDaemonRawResponse,
    PluginDatasourceProviderEntity,
    as_plugin_daemon_json_array,
)
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.plugin_service import PluginService
from core.schemas.resolver import SchemaType
from core.tools.entities.tool_entities import ToolInvokeMessage
from models.provider_ids import DatasourceProviderID
from tests.helpers.unit.core.datasource.factories import datasource_entity
from tests.helpers.unit.core.datasource.factories import provider_entity as datasource_provider_entity

_Transformer = Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse]

_CONSOLE_API_URL = "https://console.example"
_ICON_URL = "https://console.example/console/api/workspaces/current/plugin/icon?tenant_id=tenant-1&filename=icon.svg"
_CRAWL_FRAME: JsonValue = {"result": {"status": "ready", "web_info_list": [], "total": 0, "completed": 0}}


def _raw_response(data: JsonValue) -> PluginDaemonRawResponse:
    return PluginDaemonRawResponse(code=0, message="", data=data)


def _envelope(data: JsonValue) -> dict[str, JsonValue]:
    """Serve the daemon envelope the client parses for one-shot responses."""

    return {"code": 0, "message": "", "data": data}


def _stream_body(*frames: JsonValue) -> bytes:
    """Serve daemon stream frames: one JSON envelope per line, as the inner-API bridge emits them."""

    return b"".join(json.dumps(_envelope(frame)).encode() + b"\n" for frame in frames)


def _daemon(handler: Callable[[httpx.Request], httpx.Response]) -> PluginDatasourceManager:
    """Wire a manager to a transport, so tests observe real request and response handling."""

    return PluginDatasourceManager(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _datasource_provider(name: str = "provider") -> PluginDatasourceProviderEntity:
    declaration = datasource_provider_entity(DatasourceProviderType.ONLINE_DOCUMENT)
    declaration.identity.name = name
    declaration.datasources = [datasource_entity("documents")]
    return PluginDatasourceProviderEntity(
        provider=name,
        plugin_unique_identifier="org/plugin@1.0.0",
        plugin_id="org/plugin",
        declaration=declaration,
    )


class _DatasourceProviderListRequesterFake:
    """Apply the production response transformer to a canned daemon envelope."""

    def __init__(self, response: PluginDaemonRawResponse) -> None:
        self.response = response
        self.tenant_ids: list[str] = []

    def request(
        self,
        *,
        tenant_id: str,
        transformer: _Transformer,
    ) -> list[PluginDatasourceProviderEntity]:
        self.tenant_ids.append(tenant_id)
        transformed = transformer(self.response.model_copy(deep=True))
        return [
            PluginDatasourceProviderEntity.model_validate(provider)
            for provider in as_plugin_daemon_json_array(transformed.data)
        ]


class _DatasourceProviderRequesterFake:
    """Apply the production response transformer to a canned single-provider envelope."""

    def __init__(self, response: PluginDaemonRawResponse) -> None:
        self.response = response
        self.tenant_ids: list[str] = []
        self.provider_ids: list[DatasourceProviderID] = []

    def request(
        self,
        *,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        transformer: _Transformer,
    ) -> PluginDatasourceProviderEntity:
        self.tenant_ids.append(tenant_id)
        self.provider_ids.append(provider_id)
        transformed = transformer(self.response.model_copy(deep=True))
        return PluginDatasourceProviderEntity.model_validate(transformed.data)


def _plugin_icon_url(tenant_id: str, filename: str) -> str:
    return f"https://icons.example/{tenant_id}/{filename}"


class TestPluginDatasourceManager:
    def test_fetch_datasource_providers(self, config_overrides: Callable[..., None]) -> None:
        """Inputs: A daemon list carrying one plugin provider with an icon filename.
        Preconditions: The console API URL is configured, so the production icon resolver builds a real URL.
        Result/effects: Returns the local-file provider plus the repacked daemon provider; provider and
        datasource identities normalize to the plugin-scoped names and the icon becomes a console URL.
        Failure: A wrong route, page parameters, or response type fails the assertions.
        """
        config_overrides(CONSOLE_API_URL=_CONSOLE_API_URL)
        payload: list[JsonValue] = [_datasource_provider("remote").model_dump(mode="json")]
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_envelope(payload))

        providers = _daemon(handler).fetch_datasource_providers("tenant-1")

        assert [request.method for request in seen] == ["GET"]
        assert seen[0].url.path == "/plugin/tenant-1/management/datasources"
        assert dict(seen[0].url.params) == {"page": "1", "page_size": "256"}
        assert len(providers) == 2
        assert providers[0].plugin_id == "langgenius/file"
        assert providers[1].declaration.identity.name == "org/plugin/remote"
        assert providers[1].declaration.identity.icon == _ICON_URL
        assert providers[1].declaration.datasources[0].identity.provider == "org/plugin/remote"

    def test_fetch_installed_datasource_providers(self, config_overrides: Callable[..., None]) -> None:
        """Inputs: A daemon list carrying one plugin provider with an icon filename.
        Preconditions: The console API URL is configured, so the production icon resolver builds a real URL.
        Result/effects: Returns only the repacked daemon provider, with normalized identities and a console
        icon URL; the local-file provider is not added on the installed path.
        Failure: A wrong route, page parameters, or response type fails the assertions.
        """
        config_overrides(CONSOLE_API_URL=_CONSOLE_API_URL)
        payload: list[JsonValue] = [_datasource_provider("remote").model_dump(mode="json")]
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_envelope(payload))

        providers = _daemon(handler).fetch_installed_datasource_providers("tenant-1")

        assert [request.method for request in seen] == ["GET"]
        assert seen[0].url.path == "/plugin/tenant-1/management/datasources"
        assert dict(seen[0].url.params) == {"page": "1", "page_size": "256"}
        assert len(providers) == 1
        assert providers[0].declaration.identity.name == "org/plugin/remote"
        assert providers[0].declaration.identity.icon == _ICON_URL
        assert providers[0].declaration.datasources[0].identity.provider == "org/plugin/remote"

    def test_fetch_datasource_provider_local_and_remote(self) -> None:
        """Inputs: The built-in local-file provider ID and one daemon-backed provider ID.
        Preconditions: Only the daemon-backed ID reaches the transport.
        Result/effects: Returns the local-file template without a request, then the daemon provider with
        identities rewritten to the plugin-scoped names.
        Failure: A daemon request for the local provider, or a wrong route or query, fails the assertions.
        """
        payload = _datasource_provider("provider").model_dump(mode="json")
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_envelope(payload))

        manager = _daemon(handler)

        local = manager.fetch_datasource_provider("tenant-1", "langgenius/file/file")

        assert local.plugin_id == "langgenius/file"
        assert seen == []

        provider = manager.fetch_datasource_provider("tenant-1", "org/plugin/provider")

        assert len(seen) == 1
        assert seen[0].method == "GET"
        assert seen[0].url.path == "/plugin/tenant-1/management/datasource"
        assert dict(seen[0].url.params) == {"provider": "provider", "plugin_id": "org/plugin"}
        assert provider.declaration.identity.name == "org/plugin/provider"
        assert provider.declaration.datasources[0].identity.provider == "org/plugin/provider"

    def test_fetch_datasource_provider_uses_injected_requester(self) -> None:
        """Inputs: A provider ID whose datasource output schema carries a reference.
        Preconditions: An injected single-provider requester applies the production transformer and an
        injected resolver replaces the reference with a sentinel schema.
        Result/effects: The single-provider path requests through the injected requester, rewrites the
        provider identity, and resolves the schema through the injected resolver.
        Failure: A bypass to the daemon request, a skipped requester call, or a resolver bypass fails
        the assertions.
        """
        provider = _datasource_provider("remote")
        provider.declaration.datasources[0].output_schema = {"$ref": "#/doc"}
        requester = _DatasourceProviderRequesterFake(_raw_response(provider.model_dump(mode="json")))
        resolved_schemas: list[SchemaType] = []

        def fake_schema_ref_resolver(schema: SchemaType) -> SchemaType:
            resolved_schemas.append(schema)
            return {"resolved": True}

        manager = PluginDatasourceManager(
            datasource_provider_requester=requester,
            schema_ref_resolver=fake_schema_ref_resolver,
        )

        result = manager.fetch_datasource_provider("tenant-1", "org/plugin/remote")

        assert requester.tenant_ids == ["tenant-1"]
        assert [str(provider_id) for provider_id in requester.provider_ids] == ["org/plugin/remote"]
        assert resolved_schemas == [{"$ref": "#/doc"}]
        assert result.declaration.identity.name == "org/plugin/remote"
        assert result.declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert result.declaration.datasources[0].output_schema == {"resolved": True}

    def test_list_paths_use_injected_schema_ref_resolver(self) -> None:
        """Inputs: Daemon providers whose datasource output schema carries a reference.
        Preconditions: An injected list requester applies the production transformer and an injected
        resolver replaces the reference with a sentinel schema.
        Result/effects: Both list paths resolve every output schema through the injected resolver.
        Failure: A resolver bypass or a missing requester call fails the assertions.
        """
        provider = _datasource_provider("remote")
        provider.declaration.datasources[0].output_schema = {"$ref": "#/doc"}
        requester = _DatasourceProviderListRequesterFake(_raw_response([provider.model_dump(mode="json")]))
        resolved_schemas: list[SchemaType] = []

        def fake_schema_ref_resolver(schema: SchemaType) -> SchemaType:
            resolved_schemas.append(schema)
            return {"resolved": True}

        manager = PluginDatasourceManager(
            datasource_provider_list_requester=requester,
            schema_ref_resolver=fake_schema_ref_resolver,
        )

        listed_providers = manager.fetch_datasource_providers("tenant-1")
        installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        assert requester.tenant_ids == ["tenant-1", "tenant-1"]
        assert resolved_schemas == [{"$ref": "#/doc"}, {"$ref": "#/doc"}]
        assert len(listed_providers) == 2
        assert listed_providers[1].declaration.datasources[0].output_schema == {"resolved": True}
        assert len(installed_providers) == 1
        assert installed_providers[0].declaration.datasources[0].output_schema == {"resolved": True}

    def test_list_paths_use_injected_icon_resolver(self) -> None:
        """Inputs: A daemon provider carrying a plugin-owned icon filename.
        Preconditions: An injected list requester and an injected icon resolver are supplied.
        Result/effects: Both list paths repack the provider icon through the injected resolver.
        Failure: A repack bypass or a default-resolver fallback fails the assertions.
        """
        provider = _datasource_provider("remote")
        requester = _DatasourceProviderListRequesterFake(_raw_response([provider.model_dump(mode="json")]))
        icon_url_calls: list[tuple[str, str]] = []

        def get_plugin_icon_url(tenant_id: str, filename: str) -> str:
            icon_url_calls.append((tenant_id, filename))
            return _plugin_icon_url(tenant_id, filename)

        manager = PluginDatasourceManager(
            get_plugin_icon_url=get_plugin_icon_url,
            datasource_provider_list_requester=requester,
        )

        listed_providers = manager.fetch_datasource_providers("tenant-1")
        installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        expected_icon_url = "https://icons.example/tenant-1/icon.svg"
        assert icon_url_calls == [("tenant-1", "icon.svg"), ("tenant-1", "icon.svg")]
        assert listed_providers[1].declaration.identity.icon == expected_icon_url
        assert installed_providers[0].declaration.identity.icon == expected_icon_url

    def test_absent_icon_resolver_resolves_the_production_resolver_per_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Inputs: A daemon provider carrying a plugin-owned icon filename.
        Preconditions: No icon resolver is injected; PluginService.get_plugin_icon_url is replaced after
        constructing the manager and replaced again between the two list calls.
        Result/effects: Each list path looks up PluginService.get_plugin_icon_url at call time and uses
        the replacement active when that call runs.
        Failure: Capturing the resolver at construction time or caching it across calls fails the assertions.
        """
        provider = _datasource_provider("remote")
        requester = _DatasourceProviderListRequesterFake(_raw_response([provider.model_dump(mode="json")]))
        manager = PluginDatasourceManager(datasource_provider_list_requester=requester)
        icon_url_calls: list[tuple[str, str]] = []

        def first_icon_url(tenant_id: str, filename: str) -> str:
            icon_url_calls.append((tenant_id, filename))
            return f"https://first.example/{tenant_id}/{filename}"

        def second_icon_url(tenant_id: str, filename: str) -> str:
            icon_url_calls.append((tenant_id, filename))
            return f"https://second.example/{tenant_id}/{filename}"

        monkeypatch.setattr(PluginService, "get_plugin_icon_url", first_icon_url)
        listed_providers = manager.fetch_datasource_providers("tenant-1")

        monkeypatch.setattr(PluginService, "get_plugin_icon_url", second_icon_url)
        installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        assert icon_url_calls == [("tenant-1", "icon.svg"), ("tenant-1", "icon.svg")]
        assert listed_providers[1].declaration.identity.icon == "https://first.example/tenant-1/icon.svg"
        assert installed_providers[0].declaration.identity.icon == "https://second.example/tenant-1/icon.svg"

    def test_get_website_crawl_streaming(self) -> None:
        """Inputs: A crawl dispatch whose daemon stream yields one crawl frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed crawl message and posts the expected dispatch payload.
        Failure: A wrong route, header, payload, or frame type fails the assertions.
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
        Result/effects: Returns the parsed pages message and posts the expected dispatch payload.
        Failure: A wrong route, payload, or frame type fails the assertions.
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
        assert messages[0].result == []
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/get_online_document_pages"
        assert json.loads(seen[0].content)["data"]["datasource_parameters"] == {"workspace": "w1"}

    def test_get_online_document_page_content_streaming(self) -> None:
        """Inputs: A page-content dispatch whose daemon stream yields one text frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed invoke message and posts the page request under the page key.
        Failure: A wrong route, request payload, or message body fails the assertions.
        """
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, content=_stream_body({"type": "text", "message": {"text": "page body"}}))

        messages = list(
            _daemon(handler).get_online_document_page_content(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "docs",
                {"k": "v"},
                GetOnlineDocumentPageContentRequest(workspace_id="w", page_id="p", type="doc"),
                "online_document",
            )
        )

        assert len(messages) == 1
        assert isinstance(messages[0].message, ToolInvokeMessage.TextMessage)
        assert messages[0].message.text == "page body"
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/get_online_document_page_content"
        assert json.loads(seen[0].content)["data"]["page"] == {"workspace_id": "w", "page_id": "p", "type": "doc"}

    def test_online_drive_browse_files_streaming(self) -> None:
        """Inputs: A browse dispatch whose daemon stream yields one empty bucket list.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the parsed browse response and posts the request under the request key.
        Failure: A wrong route, request payload, or frame type fails the assertions.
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
        assert messages[0].result == []
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/online_drive_browse_files"
        assert json.loads(seen[0].content)["data"]["request"]["prefix"] == "/"

    def test_online_drive_download_file_streaming(self) -> None:
        """Inputs: A download dispatch whose daemon stream yields one text frame.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns download messages, proving the route parses into the bounded download
        message type, and posts the file request under the request key.
        Failure: A wrong route, request payload, or message type fails the assertions.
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
        assert isinstance(messages[0].message, ToolInvokeMessage.TextMessage)
        assert messages[0].message.text == "chunk"
        assert seen[0].url.path == "/plugin/tenant-1/dispatch/datasource/online_drive_download_file"
        assert json.loads(seen[0].content)["data"]["request"] == {"id": "file-1", "bucket": ""}

    def test_validate_provider_credentials_returns_true_when_stream_yields_result(self) -> None:
        """Inputs: A credentials dispatch whose daemon stream yields one boolean result.
        Preconditions: The real stream client reads that frame from an injected transport.
        Result/effects: Returns the daemon result and posts credentials to the validate route.
        Failure: A wrong route, header, or payload fails the assertions.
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

    def test_local_file_provider_template(self) -> None:
        manager = PluginDatasourceManager()

        payload = manager._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
