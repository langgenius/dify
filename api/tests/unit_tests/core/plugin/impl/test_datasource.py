from collections.abc import Callable, Iterable

import httpx
from pydantic import BaseModel, JsonValue

from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    DatasourceProviderType,
    GetOnlineDocumentPageContentRequest,
    OnlineDocumentPagesMessage,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveBrowseFilesResponse,
    OnlineDriveDownloadFileRequest,
    OnlineDriveDownloadMessage,
    WebsiteCrawlMessage,
)
from core.plugin.entities.plugin_daemon import (
    PluginBasicBooleanResponse,
    PluginDaemonRawResponse,
    PluginDatasourceProviderEntity,
    as_plugin_daemon_json_array,
    as_plugin_daemon_json_object,
)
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
from core.schemas.resolver import SchemaType
from tests.helpers.unit.core.datasource.factories import (
    datasource_entity,
)
from tests.helpers.unit.core.datasource.factories import (
    provider_entity as datasource_provider_entity,
)

_Transformer = Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse]


class _DatasourceProviderListRequesterFake:
    """Apply the production response transformer to a canned daemon envelope."""

    def __init__(self, response: PluginDaemonRawResponse) -> None:
        self.response = response
        self.tenant_ids: list[str] = []
        self.transformed_payloads: list[PluginDaemonRawResponse] = []

    def request(
        self,
        *,
        tenant_id: str,
        transformer: _Transformer,
    ) -> list[PluginDatasourceProviderEntity]:
        self.tenant_ids.append(tenant_id)
        transformed = transformer(self.response.model_copy(deep=True))
        self.transformed_payloads.append(transformed)
        return [
            PluginDatasourceProviderEntity.model_validate(provider)
            for provider in as_plugin_daemon_json_array(transformed.data)
        ]


def _plugin_datasource_provider(name: str = "provider") -> PluginDatasourceProviderEntity:
    declaration = datasource_provider_entity(DatasourceProviderType.ONLINE_DOCUMENT)
    declaration.identity.name = name
    declaration.datasources = [datasource_entity("documents")]
    return PluginDatasourceProviderEntity(
        provider=name,
        plugin_unique_identifier="org/plugin@1.0.0",
        plugin_id="org/plugin",
        declaration=declaration,
    )


def _plugin_icon_url(tenant_id: str, filename: str) -> str:
    return f"https://icons.example/{tenant_id}/{filename}"


def _make_list_harness(
    schema_ref: str = "#/doc",
    *,
    get_plugin_icon_url: Callable[[str, str], str] = _plugin_icon_url,
) -> tuple[PluginDatasourceManager, _DatasourceProviderListRequesterFake, list[SchemaType]]:
    provider = _plugin_datasource_provider("remote")
    provider.declaration.datasources[0].output_schema = {"$ref": schema_ref}
    requester = _DatasourceProviderListRequesterFake(_raw_response([provider.model_dump(mode="json")]))
    resolved_schemas: list[SchemaType] = []

    def fake_schema_ref_resolver(schema: SchemaType) -> SchemaType:
        resolved_schemas.append(schema)
        return {"resolved": True}

    manager = PluginDatasourceManager(
        get_plugin_icon_url=get_plugin_icon_url,
        datasource_provider_list_requester=requester,
        schema_ref_resolver=fake_schema_ref_resolver,
    )
    return manager, requester, resolved_schemas


def _raw_response(data: JsonValue) -> PluginDaemonRawResponse:
    return PluginDaemonRawResponse(code=0, message="", data=data)


class _DatasourceProviderRequesterFake:
    """Apply the production transformer to canned envelopes and return one provider."""

    def __init__(self, responses: list[JsonValue], provider: PluginDatasourceProviderEntity) -> None:
        self.responses = responses
        self.provider = provider
        self.tenant_ids: list[str] = []
        self.provider_ids: list[str] = []
        self.transformed_payloads: list[PluginDaemonRawResponse] = []

    def request(
        self,
        *,
        tenant_id: str,
        provider_id: object,
        transformer: _Transformer,
    ) -> PluginDatasourceProviderEntity:
        self.tenant_ids.append(tenant_id)
        self.provider_ids.append(str(provider_id))
        self.transformed_payloads = [transformer(_raw_response(data)) for data in self.responses]
        return self.provider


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
    def test_fetch_datasource_providers(self) -> None:
        manager, requester, resolved_schemas = _make_list_harness()

        result = manager.fetch_datasource_providers("tenant-1")

        assert requester.tenant_ids == ["tenant-1"]
        assert resolved_schemas == [{"$ref": "#/doc"}]
        assert len(result) == 2
        assert result[0].plugin_id == "langgenius/file"
        assert result[1].declaration.identity.name == "org/plugin/remote"
        assert result[1].declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert result[1].declaration.datasources[0].output_schema == {"resolved": True}
        assert result[1].declaration.identity.icon == "https://icons.example/tenant-1/icon.svg"

    def test_fetch_installed_datasource_providers(self) -> None:
        manager, requester, resolved_schemas = _make_list_harness()

        result = manager.fetch_installed_datasource_providers("tenant-1")

        assert requester.tenant_ids == ["tenant-1"]
        assert resolved_schemas == [{"$ref": "#/doc"}]
        assert len(result) == 1
        assert result[0].declaration.identity.name == "org/plugin/remote"
        assert result[0].declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert result[0].declaration.datasources[0].output_schema == {"resolved": True}
        assert result[0].declaration.identity.icon == "https://icons.example/tenant-1/icon.svg"

    def test_fetch_datasource_provider_local_and_remote(self) -> None:
        """Inputs: Local provider ID and remote daemon payload with one schema reference.
        Preconditions: MockTransport and injected resolver accept the request and schema.
        Result/effects: Returns a normalized entity and records one GET and resolver input.
        Failure: Request, validation, and resolver errors fail the test.
        """
        resolved_schemas: list[SchemaType] = []

        def fake_schema_ref_resolver(schema: SchemaType) -> SchemaType:
            """Record and resolve one schema value. Inputs: A ``SchemaType`` passed by the manager.
            Preconditions: The value is representable by the schema type.
            Result/effects: Records the input and returns a deterministic schema.
            Failure: This fake does not raise for supported values.
            """
            resolved_schemas.append(schema)
            return {"resolved": True}

        requests: list[httpx.Request] = []
        remote = _plugin_datasource_provider("provider")
        remote.declaration.datasources[0].output_schema = {"$ref": "#/x"}
        daemon_response = {"code": 0, "message": "", "data": remote.model_dump(mode="json")}

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=daemon_response)

        with httpx.Client(transport=httpx.MockTransport(handle)) as http_client:
            manager = PluginDatasourceManager(
                httpx_client=http_client,
                schema_ref_resolver=fake_schema_ref_resolver,
            )
            local = manager.fetch_datasource_provider("tenant-1", "langgenius/file/file")
            assert local.plugin_id == "langgenius/file"
            result = manager.fetch_datasource_provider("tenant-1", "org/plugin/provider")

        assert len(requests) == 1
        assert requests[0].method == "GET"
        assert requests[0].url.path == "/plugin/tenant-1/management/datasource"
        assert dict(requests[0].url.params) == {"provider": "provider", "plugin_id": "org/plugin"}
        assert result.declaration.identity.name == "org/plugin/provider"
        assert result.declaration.datasources[0].identity.provider == "org/plugin/provider"
        assert result.declaration.datasources[0].output_schema == {"resolved": True}
        assert resolved_schemas == [{"$ref": "#/x"}]

    def test_list_paths_use_injected_schema_ref_resolver(self) -> None:
        manager, requester, resolved_schemas = _make_list_harness(
            "#/x",
            get_plugin_icon_url=lambda tid, fn: f"https://custom-icon-resolver.example/{tid}/{fn}",
        )

        listed_providers = manager.fetch_datasource_providers("tenant-1")
        installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        assert requester.tenant_ids == ["tenant-1", "tenant-1"]
        assert len(requester.transformed_payloads) == 2
        assert resolved_schemas == [{"$ref": "#/x"}, {"$ref": "#/x"}]
        assert len(listed_providers) == 2
        listed_remote = listed_providers[1]
        assert listed_remote.declaration.identity.name == "org/plugin/remote"
        assert listed_remote.declaration.datasources[0].output_schema == {"resolved": True}
        assert len(installed_providers) == 1
        installed_remote = installed_providers[0]
        assert installed_remote.declaration.identity.name == "org/plugin/remote"
        assert installed_remote.declaration.datasources[0].output_schema == {"resolved": True}

    def test_list_payload_transformer_normalizes_sparse_optional_fields(self) -> None:
        """Inputs: Daemon list entries omit declarations, identities, and output schemas.
        Preconditions: The response matches ``PluginDaemonRawResponse``.
        Result/effects: Asserts normalized ``.data`` directly; no entity or network call occurs.
        Failure: Validation and schema-resolution errors fail the test.
        """
        response = _raw_response(
            [
                {},
                {"declaration": {}},
                {"declaration": {"identity": {}, "datasources": [{"identity": {"provider": "old"}}]}},
                {
                    "declaration": {
                        "identity": {"name": "remote"},
                        "datasources": [{"identity": {"provider": "old"}}],
                    }
                },
            ]
        )
        manager = PluginDatasourceManager()

        normalized = manager._transform_datasource_provider_list_response(response)

        assert normalized.data == [
            {},
            {"declaration": {}},
            {"declaration": {"identity": {}, "datasources": [{"identity": {"provider": None}}]}},
            {
                "declaration": {
                    "identity": {"name": "remote"},
                    "datasources": [{"identity": {"provider": "remote"}}],
                }
            },
        ]

    def test_default_schema_ref_resolver_resolves_builtin_schema(self) -> None:
        """Inputs: Daemon payload with a truthy Q&A ``$ref``.
        Preconditions: The default registry contains the Q&A schema.
        Result/effects: Production transformer returns expanded schema without root ref.
        Failure: Validation and resolver errors fail the test.
        """
        manager = PluginDatasourceManager()
        response = _raw_response(
            [
                {
                    "declaration": {
                        "identity": {"name": "remote"},
                        "datasources": [
                            {
                                "identity": {"provider": "remote"},
                                "output_schema": {"$ref": "https://dify.ai/schemas/v1/qa_structure.json"},
                            }
                        ],
                    }
                }
            ]
        )

        normalized = manager._transform_datasource_provider_list_response(response)

        providers = as_plugin_daemon_json_array(normalized.data)
        declaration = as_plugin_daemon_json_object(as_plugin_daemon_json_object(providers[0]).get("declaration"))
        datasources = as_plugin_daemon_json_array(declaration.get("datasources"))
        output_schema = as_plugin_daemon_json_object(as_plugin_daemon_json_object(datasources[0]).get("output_schema"))
        assert "$ref" not in output_schema
        assert output_schema["type"] == "object"
        assert output_schema["title"] == "Q&A Structure"
        properties = as_plugin_daemon_json_object(output_schema.get("properties"))
        assert "qa_chunks" in properties

    def test_list_and_installed_provider_paths_use_custom_icon_resolver(self) -> None:
        icon_url_calls: list[tuple[str, str]] = []
        requests: list[httpx.Request] = []

        def get_plugin_icon_url(tenant_id: str, filename: str) -> str:
            icon_url_calls.append((tenant_id, filename))
            return f"https://custom-icon-resolver.example/{tenant_id}/{filename}"

        provider = _plugin_datasource_provider("remote")
        daemon_response = {"code": 0, "message": "", "data": [provider.model_dump(mode="json")]}

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=daemon_response)

        with httpx.Client(transport=httpx.MockTransport(handle)) as http_client:
            manager = PluginDatasourceManager(
                httpx_client=http_client,
                get_plugin_icon_url=get_plugin_icon_url,
            )
            listed_providers = manager.fetch_datasource_providers("tenant-1")
            installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        expected_icon_url = "https://custom-icon-resolver.example/tenant-1/icon.svg"
        assert len(requests) == 2
        assert [request.url.path for request in requests] == ["/plugin/tenant-1/management/datasources"] * 2
        assert [dict(request.url.params) for request in requests] == [{"page": "1", "page_size": "256"}] * 2
        assert len(listed_providers) == 2
        assert listed_providers[0].plugin_id == "langgenius/file"
        assert listed_providers[1].declaration.identity.name == "org/plugin/remote"
        assert listed_providers[1].declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert len(installed_providers) == 1
        assert installed_providers[0].declaration.identity.name == "org/plugin/remote"
        assert installed_providers[0].declaration.datasources[0].identity.provider == "org/plugin/remote"
        assert icon_url_calls == [("tenant-1", "icon.svg"), ("tenant-1", "icon.svg")]
        assert listed_providers[1].declaration.identity.icon == expected_icon_url
        assert installed_providers[0].declaration.identity.icon == expected_icon_url

    def test_single_transformer_tolerates_missing_data_and_declaration(self) -> None:
        remote = _plugin_datasource_provider("provider")
        requester = _DatasourceProviderRequesterFake(
            [
                None,
                {},
                {"declaration": {"datasources": [{"identity": {"provider": "old"}}]}},
            ],
            remote,
        )
        resolved_schemas: list[SchemaType] = []

        def fake_schema_ref_resolver(schema: SchemaType) -> SchemaType:
            resolved_schemas.append(schema)
            return schema

        manager = PluginDatasourceManager(
            datasource_provider_requester=requester,
            schema_ref_resolver=fake_schema_ref_resolver,
        )

        result = manager.fetch_datasource_provider("tenant-1", "org/plugin/provider")

        assert requester.tenant_ids == ["tenant-1"]
        assert requester.provider_ids == ["org/plugin/provider"]
        assert requester.transformed_payloads[0].data is None
        assert requester.transformed_payloads[1].data == {}
        assert requester.transformed_payloads[2].data == {
            "declaration": {"datasources": [{"identity": {"provider": "provider"}}]}
        }
        assert resolved_schemas == []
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

    def test_local_file_provider_template(self) -> None:
        manager = PluginDatasourceManager()

        payload = manager._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
