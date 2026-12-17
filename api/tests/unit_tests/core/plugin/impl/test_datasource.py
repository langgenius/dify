from collections.abc import Callable
from types import SimpleNamespace

from pydantic import JsonValue
from pytest_mock import MockerFixture

from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
    GetOnlineDocumentPageContentRequest,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveDownloadFileRequest,
    OnlineDriveDownloadMessage,
)
from core.plugin.entities.plugin_daemon import (
    PluginDaemonRawResponse,
    PluginDatasourceProviderEntity,
    as_plugin_daemon_json_array,
)
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.plugin_service import PluginService
from core.schemas.resolver import SchemaType
from models.provider_ids import DatasourceProviderID
from tests.helpers.unit.core.datasource.factories import datasource_entity
from tests.helpers.unit.core.datasource.factories import provider_entity as datasource_provider_entity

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


class TestPluginDatasourceManager:
    def test_fetch_datasource_providers(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        provider = _datasource_provider("remote")
        repack = mocker.patch("core.plugin.impl.datasource.ToolTransformService.repack_provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        calls: list[dict[str, object]] = []

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> list[SimpleNamespace]:
            calls.append({"method": method, "path": path, "type": type_, "params": kwargs.get("params")})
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
        assert calls == [
            {
                "method": "GET",
                "path": "plugin/tenant-1/management/datasources",
                "type": list[PluginDatasourceProviderEntity],
                "params": {"page": 1, "page_size": 256},
            }
        ]
        assert len(result) == 2
        assert result[0].plugin_id == "langgenius/file"
        assert result[1].declaration.identity.name == "org/plugin/remote"
        assert result[1].declaration.datasources[0].identity.provider == "org/plugin/remote"
        repack.assert_called_once()
        repack_call = repack.call_args.kwargs
        assert repack_call["tenant_id"] == "tenant-1"
        assert repack_call["provider"] is provider
        # ``PluginService.get_plugin_icon_url`` is a classmethod: each attribute access builds a new bound
        # method object, so identity is asserted on the underlying function and the bound class.
        icon_resolver = repack_call["get_plugin_icon_url"]
        assert icon_resolver.__func__ is PluginService.get_plugin_icon_url.__func__
        assert icon_resolver.__self__ is PluginService

    def test_fetch_installed_datasource_providers(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        provider = _datasource_provider("remote")
        repack = mocker.patch("core.plugin.impl.datasource.ToolTransformService.repack_provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        calls: list[dict[str, object]] = []

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> list[SimpleNamespace]:
            calls.append({"method": method, "path": path, "type": type_, "params": kwargs.get("params")})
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
        assert calls == [
            {
                "method": "GET",
                "path": "plugin/tenant-1/management/datasources",
                "type": list[PluginDatasourceProviderEntity],
                "params": {"page": 1, "page_size": 256},
            }
        ]
        assert len(result) == 1
        assert result[0].declaration.identity.name == "org/plugin/remote"
        assert result[0].declaration.datasources[0].identity.provider == "org/plugin/remote"
        repack.assert_called_once()
        repack_call = repack.call_args.kwargs
        assert repack_call["tenant_id"] == "tenant-1"
        assert repack_call["provider"] is provider
        # ``PluginService.get_plugin_icon_url`` is a classmethod: each attribute access builds a new bound
        # method object, so identity is asserted on the underlying function and the bound class.
        icon_resolver = repack_call["get_plugin_icon_url"]
        assert icon_resolver.__func__ is PluginService.get_plugin_icon_url.__func__
        assert icon_resolver.__self__ is PluginService

    def test_fetch_datasource_provider_local_and_remote(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()

        local = manager.fetch_datasource_provider("tenant-1", "langgenius/file/file")
        assert local.plugin_id == "langgenius/file"

        remote = _datasource_provider("provider")
        mocker.patch("core.plugin.impl.datasource.resolve_dify_schema_refs", return_value={"resolved": True})

        calls: list[dict[str, object]] = []

        def fake_request(
            method: str, path: str, type_: object, *, transformer: _Transformer, **kwargs: object
        ) -> SimpleNamespace:
            calls.append({"method": method, "path": path, "type": type_, "params": kwargs.get("params")})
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
        assert calls == [
            {
                "method": "GET",
                "path": "plugin/tenant-1/management/datasource",
                "type": PluginDatasourceProviderEntity,
                "params": {"provider": "provider", "plugin_id": "org/plugin"},
            }
        ]
        assert result.declaration.identity.name == "org/plugin/provider"
        assert result.declaration.datasources[0].identity.provider == "org/plugin/provider"

    def test_fetch_datasource_provider_uses_injected_requester(self) -> None:
        """Inputs: A provider ID whose datasource output schema carries a reference.
        Preconditions: An injected single-provider requester applies the production transformer and an
        injected resolver replaces the reference with a sentinel schema.
        Result/effects: The single-provider path requests through the injected requester, rewrites the
        provider identity, and resolves the schema through the injected resolver.
        Failure: A bypass to the daemon request, a skipped requester call, or a resolver bypass fails
        the assertions.
        """
        provider = _plugin_datasource_provider("remote")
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
        provider = _plugin_datasource_provider("remote")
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
        provider = _plugin_datasource_provider("remote")
        provider.declaration.identity.icon = "icon.svg"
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

    def test_absent_icon_resolver_binds_the_production_resolver_at_call_time(self, mocker: MockerFixture) -> None:
        """Inputs: A daemon provider carrying a plugin-owned icon filename.
        Preconditions: No icon resolver is injected and the production resolver is patched after construction.
        Result/effects: Both list paths resolve the icon through the patched production resolver.
        Failure: Resolving at construction time leaves the patch unobserved and fails the assertions.
        """
        provider = _plugin_datasource_provider("remote")
        provider.declaration.identity.icon = "icon.svg"
        requester = _DatasourceProviderListRequesterFake(_raw_response([provider.model_dump(mode="json")]))
        manager = PluginDatasourceManager(datasource_provider_list_requester=requester)
        production_resolver = mocker.patch.object(PluginService, "get_plugin_icon_url", side_effect=_plugin_icon_url)

        listed_providers = manager.fetch_datasource_providers("tenant-1")
        installed_providers = manager.fetch_installed_datasource_providers("tenant-1")

        expected_icon_url = "https://icons.example/tenant-1/icon.svg"
        assert production_resolver.call_count == 2
        assert listed_providers[1].declaration.identity.icon == expected_icon_url
        assert installed_providers[0].declaration.identity.icon == expected_icon_url

    def test_get_website_crawl_streaming(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter(["crawl"])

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
        ) == ["crawl"]

        assert stream_mock.call_count == 1

    def test_get_online_document_pages_streaming(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter(["pages"])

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
        ) == ["pages"]

        assert stream_mock.call_count == 1

    def test_get_online_document_page_content_streaming(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter(["content"])

        assert list(
            manager.get_online_document_page_content(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "docs",
                {"k": "v"},
                GetOnlineDocumentPageContentRequest(workspace_id="w", page_id="p", type="doc"),
                "online_document",
            )
        ) == ["content"]

        assert stream_mock.call_count == 1

    def test_online_drive_browse_files_streaming(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter(["browse"])

        assert list(
            manager.online_drive_browse_files(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                OnlineDriveBrowseFilesRequest(prefix="/"),
                "online_drive",
            )
        ) == ["browse"]

        assert stream_mock.call_count == 1

    def test_online_drive_download_file_streaming(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter(["download"])

        assert list(
            manager.online_drive_download_file(
                "tenant-1",
                "user-1",
                "org/plugin/provider",
                "drive",
                {"k": "v"},
                OnlineDriveDownloadFileRequest(id="file-1"),
                "online_drive",
            )
        ) == ["download"]

        stream_mock.assert_called_once()
        assert stream_mock.call_args.args[2] is OnlineDriveDownloadMessage

    def test_validate_provider_credentials_returns_true_when_stream_yields_result(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter([SimpleNamespace(result=True)])

        assert manager.validate_provider_credentials("tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}) is True

    def test_validate_provider_credentials_returns_false_when_stream_empty(self, mocker: MockerFixture) -> None:
        manager = PluginDatasourceManager()
        stream_mock = mocker.patch.object(manager, "_request_with_plugin_daemon_response_stream")
        stream_mock.return_value = iter([])

        assert (
            manager.validate_provider_credentials("tenant-1", "user-1", "provider", "org/plugin", {"k": "v"}) is False
        )

    def test_local_file_provider_template(self) -> None:
        manager = PluginDatasourceManager()

        payload = manager._get_local_file_datasource_provider()

        assert payload["plugin_id"] == "langgenius/file"
        assert payload["provider"] == "file"
        assert payload["declaration"]["provider_type"] == "local_file"
