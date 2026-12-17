from collections.abc import Callable, Generator, Iterable, Mapping
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field, JsonValue, RootModel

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
from core.plugin.entities.plugin_daemon import (
    PluginBasicBooleanResponse,
    PluginDaemonRawResponse,
    PluginDatasourceProviderEntity,
    as_plugin_daemon_json_array,
    as_plugin_daemon_json_object,
    validate_plugin_daemon_json_value,
)
from core.plugin.impl.base import BasePluginClient
from core.plugin.plugin_service import PluginService
from core.schemas.resolver import SchemaType, resolve_dify_schema_refs
from models.provider_ids import DatasourceProviderID, GenericProviderID
from services.plugin.dispatch_identity import plugin_dispatch_headers
from services.tools.tools_transform_service import ToolTransformService


class DatasourceProviderListRequester(Protocol):
    """Request and transform a tenant's raw datasource-provider list response."""

    def request(
        self,
        *,
        tenant_id: str,
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse],
    ) -> list[PluginDatasourceProviderEntity]:
        """Request and transform one tenant's provider list. Inputs: Tenant ID and the daemon-response transformer.
        Preconditions: Tenant ID is non-empty; transformer accepts a validated ``PluginDaemonRawResponse``.
        Result/effects: Returns provider entities; requester applies transformer to the raw envelope.
        Failure: Request and transformation exceptions propagate.
        """
        ...


class DatasourceProviderRequester(Protocol):
    """Request one datasource provider from the plugin daemon."""

    def request(
        self,
        *,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse],
    ) -> PluginDatasourceProviderEntity:
        """Inputs: Tenant ID, parsed provider ID, and a daemon-response transformer.
        Preconditions: Tenant ID is non-empty; the transformer accepts a validated envelope.
        Result/effects: Returns the provider entity after applying the transformer.
        Failure: Request, parsing, and transformation errors propagate.
        """
        ...


class DatasourceSchemaRefResolver(Protocol):
    """Resolve schema references found in datasource provider payloads."""

    def __call__(self, schema: SchemaType) -> SchemaType:
        """Resolve Dify schema references. Inputs: A schema value accepted by the Dify resolver.
        Preconditions: The value satisfies ``SchemaType``.
        Result/effects: Returns expanded schema; a registry may be consulted.
        Failure: Schema-resolution errors propagate.
        """
        ...


class DatasourceCredentials(RootModel[dict[str, JsonValue]]):
    """JSON-compatible plugin credentials parsed once at the dispatch boundary."""


class DatasourceDispatchTarget(BaseModel):
    """Typed target and credentials shared by datasource dispatch payloads."""

    provider: str
    datasource: str
    credentials: DatasourceCredentials = Field(repr=False)


class DatasourceParametersPayload(DatasourceDispatchTarget):
    """Typed inner data payload for parameter-driven datasource dispatches."""

    datasource_parameters: Mapping[str, JsonValue]


class OnlineDocumentPageContentPayload(DatasourceDispatchTarget):
    """Typed inner data payload for online-document page content requests."""

    page: GetOnlineDocumentPageContentRequest


class OnlineDriveBrowseFilesPayload(DatasourceDispatchTarget):
    """Typed inner data payload for online-drive browse requests."""

    request: OnlineDriveBrowseFilesRequest


class OnlineDriveDownloadFilePayload(DatasourceDispatchTarget):
    """Typed inner data payload for online-drive file download requests."""

    request: OnlineDriveDownloadFileRequest


class ValidateProviderCredentialsPayload(BaseModel):
    """Typed inner data payload for datasource credential validation."""

    provider: str
    credentials: DatasourceCredentials = Field(repr=False)


class DatasourceStreamEnvelope[DataT: BaseModel](BaseModel):
    """Typed daemon request body shared by datasource streaming dispatches."""

    user_id: str
    data: DataT


class DatasourceParametersStreamPayload(DatasourceStreamEnvelope[DatasourceParametersPayload]):
    """Typed daemon body for parameter-driven datasource dispatches."""


class OnlineDocumentPageContentStreamPayload(DatasourceStreamEnvelope[OnlineDocumentPageContentPayload]):
    """Typed daemon body for online-document page content requests."""


class OnlineDriveBrowseFilesStreamPayload(DatasourceStreamEnvelope[OnlineDriveBrowseFilesPayload]):
    """Typed daemon body for online-drive browse requests."""


class OnlineDriveDownloadStreamPayload(DatasourceStreamEnvelope[OnlineDriveDownloadFilePayload]):
    """Typed daemon body for online-drive download requests."""


class ValidateProviderCredentialsStreamPayload(DatasourceStreamEnvelope[ValidateProviderCredentialsPayload]):
    """Typed daemon body for datasource credential validation."""


type DatasourceStreamPayload = (
    DatasourceParametersStreamPayload
    | OnlineDocumentPageContentStreamPayload
    | OnlineDriveBrowseFilesStreamPayload
    | OnlineDriveDownloadStreamPayload
    | ValidateProviderCredentialsStreamPayload
)


class DatasourceStreamRequester(Protocol):
    """Request one typed datasource stream from the plugin daemon."""

    def request_stream[MessageT: BaseModel](
        self,
        method: Literal["POST"],
        path: str,
        response_model: type[MessageT],
        *,
        headers: dict[str, str],
        data: DatasourceStreamPayload,
    ) -> Iterable[MessageT]:
        """Inputs: A POST route, response model, headers, and typed dispatch payload.
        Preconditions: The route accepts the supplied dispatch payload.
        Result/effects: Returns a lazy stream of typed messages without buffering.
        Failure: Transport, parsing, and iteration errors propagate unchanged.
        """
        ...


class PluginDatasourceManager(BasePluginClient):
    def __init__(
        self,
        *,
        plugin_unique_identifier: str | None = None,
        httpx_client: httpx.Client | None = None,
        get_plugin_icon_url: Callable[[str, str], str] = PluginService.get_plugin_icon_url,
        datasource_provider_list_requester: DatasourceProviderListRequester | None = None,
        datasource_provider_requester: DatasourceProviderRequester | None = None,
        schema_ref_resolver: DatasourceSchemaRefResolver | None = None,
        stream_requester: DatasourceStreamRequester | None = None,
    ) -> None:
        """Inputs: Identifier is None or non-empty; optional httpx client overrides the pooled client;
        injected callbacks implement their typed protocols; absent optional dependencies select production defaults.
        Preconditions: A provider-list requester applies the transformer; the stream requester yields typed messages.
        Result/effects: Initializes the base client and stores dependencies without invoking them.
        Failure: Empty ID preserves BasePluginClient validation; selected dependency errors propagate.
        """
        super().__init__(plugin_unique_identifier=plugin_unique_identifier, httpx_client=httpx_client)
        self._get_plugin_icon_url = get_plugin_icon_url
        self._datasource_provider_list_requester = datasource_provider_list_requester
        self._datasource_provider_requester = datasource_provider_requester
        self._schema_ref_resolver = schema_ref_resolver
        self._stream_requester = stream_requester

    def _resolve_schema_refs(self, schema: SchemaType) -> SchemaType:
        """Resolve one datasource output schema. Inputs: A schema value accepted by the Dify resolver.
        Preconditions: The value satisfies ``SchemaType``.
        Result/effects: Uses the injected resolver or production resolver at call time.
        Failure: Selected resolver errors propagate unchanged.
        """
        if self._schema_ref_resolver is not None:
            return self._schema_ref_resolver(schema)
        return resolve_dify_schema_refs(schema)

    def _request_datasource_provider_list(
        self,
        tenant_id: str,
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse],
    ) -> list[PluginDatasourceProviderEntity]:
        """Inputs: Non-empty tenant ID and a ``PluginDaemonRawResponse`` transformer.
        Preconditions: Transformer accepts the validated daemon envelope.
        Result/effects: Uses the injected requester or existing GET path, entity type, and pagination.
        Failure: Request, parsing, and transformation errors propagate.
        """
        if self._datasource_provider_list_requester is not None:
            return self._datasource_provider_list_requester.request(tenant_id=tenant_id, transformer=transformer)

        return self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/datasources",
            list[PluginDatasourceProviderEntity],
            params={"page": 1, "page_size": 256},
            transformer=transformer,
        )

    def _request_datasource_provider(
        self,
        tenant_id: str,
        provider_id: DatasourceProviderID,
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse],
    ) -> PluginDatasourceProviderEntity:
        """Inputs: Tenant ID, parsed provider ID, and a daemon-response transformer.
        Preconditions: Tenant ID is non-empty; the transformer accepts a validated envelope.
        Result/effects: Uses the injected requester or the existing GET route and query parameters.
        Failure: Request, parsing, and transformation errors propagate.
        """
        if self._datasource_provider_requester is not None:
            return self._datasource_provider_requester.request(
                tenant_id=tenant_id, provider_id=provider_id, transformer=transformer
            )
        return self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/datasource",
            PluginDatasourceProviderEntity,
            params={"provider": provider_id.provider_name, "plugin_id": provider_id.plugin_id},
            transformer=transformer,
        )

    def _request_datasource_stream[MessageT: BaseModel](
        self,
        method: Literal["POST"],
        path: str,
        response_model: type[MessageT],
        *,
        headers: dict[str, str],
        data: DatasourceStreamPayload,
    ) -> Iterable[MessageT]:
        """Inputs: A POST route, response model, headers, and typed dispatch payload.
        Preconditions: The payload was parsed at the dispatch boundary.
        Result/effects: Uses the injected stream requester or the existing daemon transport;
        serialization happens only at the transport call.
        Failure: Request, parsing, and iteration errors propagate unchanged.
        """
        if self._stream_requester is not None:
            return self._stream_requester.request_stream(method, path, response_model, headers=headers, data=data)
        return self._request_with_plugin_daemon_response_stream(
            method, path, response_model, data=data.model_dump(), headers=headers
        )

    def _transform_datasource_provider_list_response(
        self, json_response: PluginDaemonRawResponse
    ) -> PluginDaemonRawResponse:
        """Inputs: A ``PluginDaemonRawResponse`` envelope from the list endpoint.
        Preconditions: Validated envelope; missing/sparse fields are skipped cleanly.
        Result/effects: Normalizes provider names and resolves truthy output schemas via ``_resolve_schema_refs``.
        Failure: Validation and schema-resolver errors propagate unchanged.
        """
        for provider_value in as_plugin_daemon_json_array(json_response.data):
            provider = as_plugin_daemon_json_object(provider_value)
            declaration = as_plugin_daemon_json_object(provider.get("declaration"))
            provider_name = as_plugin_daemon_json_object(declaration.get("identity")).get("name")
            for datasource_value in as_plugin_daemon_json_array(declaration.get("datasources")):
                datasource = as_plugin_daemon_json_object(datasource_value)
                as_plugin_daemon_json_object(datasource.get("identity"))["provider"] = provider_name
                output_schema = as_plugin_daemon_json_object(datasource.get("output_schema"))
                if output_schema:
                    datasource["output_schema"] = validate_plugin_daemon_json_value(
                        self._resolve_schema_refs(output_schema)
                    )
        return json_response

    def fetch_datasource_providers(self, tenant_id: str) -> list[PluginDatasourceProviderEntity]:
        """Inputs: Tenant ID scopes the list request and icon resolution.
        Preconditions: ``tenant_id`` is non-empty; an injected requester applies the transformer.
        Result/effects: Returns the local-file provider plus resolved, repacked entities. Provider
        identity names normalize to ``plugin_id/provider_name``; each datasource identity's
        ``provider`` value matches that normalized provider name.
        Failure: Request, validation, schema-resolution, and repacking errors propagate.
        """

        response = self._request_datasource_provider_list(tenant_id, self._transform_datasource_provider_list_response)
        local_file_datasource_provider = PluginDatasourceProviderEntity.model_validate(
            self._get_local_file_datasource_provider()
        )

        for provider in response:
            ToolTransformService.repack_provider(
                tenant_id=tenant_id, provider=provider, get_plugin_icon_url=self._get_plugin_icon_url
            )
        all_response = [local_file_datasource_provider] + response

        for provider in all_response:
            provider.declaration.identity.name = f"{provider.plugin_id}/{provider.declaration.identity.name}"

            # override the provider name for each tool to plugin_id/provider_name
            for tool in provider.declaration.datasources:
                tool.identity.provider = provider.declaration.identity.name

        return all_response

    def fetch_installed_datasource_providers(self, tenant_id: str) -> list[PluginDatasourceProviderEntity]:
        """Inputs: Tenant ID scopes the list request and icon resolution.
        Preconditions: ``tenant_id`` is non-empty; an injected requester applies the transformer.
        Result/effects: Returns resolved, repacked daemon entities. Provider identity names
        normalize to ``plugin_id/provider_name``; each datasource identity's ``provider``
        value matches that normalized provider name.
        Failure: Request, validation, schema-resolution, and repacking errors propagate.
        """

        response = self._request_datasource_provider_list(tenant_id, self._transform_datasource_provider_list_response)

        for provider in response:
            ToolTransformService.repack_provider(
                tenant_id=tenant_id, provider=provider, get_plugin_icon_url=self._get_plugin_icon_url
            )

        for provider in response:
            provider.declaration.identity.name = f"{provider.plugin_id}/{provider.declaration.identity.name}"

            # override the provider name for each tool to plugin_id/provider_name
            for tool in provider.declaration.datasources:
                tool.identity.provider = provider.declaration.identity.name

        return response

    def fetch_datasource_provider(self, tenant_id: str, provider_id: str) -> PluginDatasourceProviderEntity:
        """
        Fetch datasource provider for the given tenant and plugin.
        """
        if provider_id == "langgenius/file/file":
            return PluginDatasourceProviderEntity.model_validate(self._get_local_file_datasource_provider())

        tool_provider_id = DatasourceProviderID(provider_id)

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich identities/schemas; resolver errors propagate."""
            declaration = as_plugin_daemon_json_object(
                as_plugin_daemon_json_object(json_response.data).get("declaration")
            )
            for datasource_value in as_plugin_daemon_json_array(declaration.get("datasources")):
                datasource = as_plugin_daemon_json_object(datasource_value)
                as_plugin_daemon_json_object(datasource.get("identity"))["provider"] = tool_provider_id.provider_name
                output_schema = as_plugin_daemon_json_object(datasource.get("output_schema"))
                if output_schema:
                    datasource["output_schema"] = validate_plugin_daemon_json_value(
                        self._resolve_schema_refs(output_schema)
                    )
            return json_response

        response = self._request_datasource_provider(tenant_id, tool_provider_id, transformer)

        response.declaration.identity.name = f"{response.plugin_id}/{response.declaration.identity.name}"

        # override the provider name for each tool to plugin_id/provider_name
        for datasource in response.declaration.datasources:
            datasource.identity.provider = response.declaration.identity.name

        return response

    def get_website_crawl(
        self,
        tenant_id: str,
        user_id: str,
        datasource_provider: str,
        datasource_name: str,
        credentials: dict[str, Any],
        datasource_parameters: Mapping[str, Any],
        provider_type: str,
    ) -> Generator[WebsiteCrawlMessage]:
        """
        Invoke the datasource with the given tenant, user, plugin, provider, name, credentials and parameters.
        """

        datasource_provider_id = GenericProviderID(datasource_provider)

        payload = DatasourceParametersStreamPayload(
            user_id=user_id,
            data=DatasourceParametersPayload(
                provider=datasource_provider_id.provider_name,
                datasource=datasource_name,
                credentials=DatasourceCredentials.model_validate(credentials),
                datasource_parameters=datasource_parameters,
            ),
        )
        response = self._request_datasource_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/get_website_crawl",
            WebsiteCrawlMessage,
            data=payload,
            headers={
                "X-Plugin-ID": datasource_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )
        yield from response

    def get_online_document_pages(
        self,
        tenant_id: str,
        user_id: str,
        datasource_provider: str,
        datasource_name: str,
        credentials: dict[str, Any],
        datasource_parameters: Mapping[str, Any],
        provider_type: str,
    ) -> Generator[OnlineDocumentPagesMessage]:
        """
        Invoke the datasource with the given tenant, user, plugin, provider, name, credentials and parameters.
        """

        datasource_provider_id = GenericProviderID(datasource_provider)

        payload = DatasourceParametersStreamPayload(
            user_id=user_id,
            data=DatasourceParametersPayload(
                provider=datasource_provider_id.provider_name,
                datasource=datasource_name,
                credentials=DatasourceCredentials.model_validate(credentials),
                datasource_parameters=datasource_parameters,
            ),
        )
        response = self._request_datasource_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/get_online_document_pages",
            OnlineDocumentPagesMessage,
            data=payload,
            headers={
                "X-Plugin-ID": datasource_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )
        yield from response

    def get_online_document_page_content(
        self,
        tenant_id: str,
        user_id: str,
        datasource_provider: str,
        datasource_name: str,
        credentials: dict[str, Any],
        datasource_parameters: GetOnlineDocumentPageContentRequest,
        provider_type: str,
    ) -> Generator[DatasourceMessage]:
        """
        Invoke the datasource with the given tenant, user, plugin, provider, name, credentials and parameters.
        """

        datasource_provider_id = GenericProviderID(datasource_provider)

        payload = OnlineDocumentPageContentStreamPayload(
            user_id=user_id,
            data=OnlineDocumentPageContentPayload(
                provider=datasource_provider_id.provider_name,
                datasource=datasource_name,
                credentials=DatasourceCredentials.model_validate(credentials),
                page=datasource_parameters,
            ),
        )
        response = self._request_datasource_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/get_online_document_page_content",
            DatasourceMessage,
            data=payload,
            headers={
                "X-Plugin-ID": datasource_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )
        yield from response

    def online_drive_browse_files(
        self,
        tenant_id: str,
        user_id: str,
        datasource_provider: str,
        datasource_name: str,
        credentials: dict[str, Any],
        request: OnlineDriveBrowseFilesRequest,
        provider_type: str,
    ) -> Generator[OnlineDriveBrowseFilesResponse]:
        """
        Invoke the datasource with the given tenant, user, plugin, provider, name, credentials and parameters.
        """

        datasource_provider_id = GenericProviderID(datasource_provider)

        payload = OnlineDriveBrowseFilesStreamPayload(
            user_id=user_id,
            data=OnlineDriveBrowseFilesPayload(
                provider=datasource_provider_id.provider_name,
                datasource=datasource_name,
                credentials=DatasourceCredentials.model_validate(credentials),
                request=request,
            ),
        )
        response = self._request_datasource_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/online_drive_browse_files",
            OnlineDriveBrowseFilesResponse,
            data=payload,
            headers={
                "X-Plugin-ID": datasource_provider_id.plugin_id,
                "Content-Type": "application/json",
            },
        )
        yield from response

    def online_drive_download_file(
        self,
        tenant_id: str,
        user_id: str,
        datasource_provider: str,
        datasource_name: str,
        credentials: dict[str, Any],
        request: OnlineDriveDownloadFileRequest,
        provider_type: str,
    ) -> Generator[DatasourceMessage]:
        """Invoke the datasource and lazily yield its online-drive download messages.

        Inputs: Tenant/user/provider identifiers, credentials, and a validated download request.
        Preconditions: The datasource provider identifier is valid for plugin dispatch.
        Result/effects: Uses the injected requester when present; otherwise retains the BasePluginClient transport.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
        """

        datasource_provider_id = GenericProviderID(datasource_provider)
        path = f"plugin/{tenant_id}/dispatch/datasource/online_drive_download_file"
        payload = OnlineDriveDownloadStreamPayload(
            user_id=user_id,
            data=OnlineDriveDownloadFilePayload(
                provider=datasource_provider_id.provider_name,
                datasource=datasource_name,
                credentials=DatasourceCredentials.model_validate(credentials),
                request=request,
            ),
        )
        headers = {
            "X-Plugin-ID": datasource_provider_id.plugin_id,
            "Content-Type": "application/json",
        }
        response = self._request_datasource_stream(
            "POST", path, OnlineDriveDownloadMessage, data=payload, headers=headers
        )
        yield from response

    def validate_provider_credentials(
        self,
        tenant_id: str,
        user_id: str,
        provider: str,
        plugin_id: str,
        credentials: dict[str, Any],
        *,
        plugin_unique_identifier: str | None = None,
    ) -> bool:
        """
        validate the credentials of the provider
        """
        # datasource_provider_id = GenericProviderID(provider_id)

        payload = ValidateProviderCredentialsStreamPayload(
            user_id=user_id,
            data=ValidateProviderCredentialsPayload(
                provider=provider,
                credentials=DatasourceCredentials.model_validate(credentials),
            ),
        )
        response = self._request_datasource_stream(
            "POST",
            f"plugin/{tenant_id}/dispatch/datasource/validate_credentials",
            PluginBasicBooleanResponse,
            data=payload,
            headers=plugin_dispatch_headers(plugin_id, plugin_unique_identifier),
        )

        for resp in response:
            return resp.result

        return False

    def _get_local_file_datasource_provider(self) -> dict[str, Any]:
        return {
            "id": "langgenius/file/file",
            "plugin_id": "langgenius/file",
            "provider": "file",
            "plugin_unique_identifier": "langgenius/file:0.0.1@dify",
            "declaration": {
                "identity": {
                    "author": "langgenius",
                    "name": "file",
                    "label": {"zh_Hans": "File", "en_US": "File", "pt_BR": "File", "ja_JP": "File"},
                    "icon": "https://assets.dify.ai/images/File%20Upload.svg",
                    "description": {"zh_Hans": "File", "en_US": "File", "pt_BR": "File", "ja_JP": "File"},
                },
                "credentials_schema": [],
                "provider_type": "local_file",
                "datasources": [
                    {
                        "identity": {
                            "author": "langgenius",
                            "name": "upload-file",
                            "provider": "file",
                            "label": {"zh_Hans": "File", "en_US": "File", "pt_BR": "File", "ja_JP": "File"},
                        },
                        "parameters": [],
                        "description": {"zh_Hans": "File", "en_US": "File", "pt_BR": "File", "ja_JP": "File"},
                    }
                ],
            },
        }
