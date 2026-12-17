from collections.abc import Generator, Iterable, Mapping
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, RootModel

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
from core.schemas.resolver import SchemaType, resolve_dify_schema_refs
from models.provider_ids import DatasourceProviderID, GenericProviderID
from services.plugin.dispatch_identity import plugin_dispatch_headers
from services.tools.tools_transform_service import ToolTransformService


class DatasourceCredentials(RootModel[dict[str, JsonValue]]):
    """JSON-compatible plugin credentials parsed once at the dispatch boundary.

    ``hide_input_in_errors`` keeps the rejected value out of validation errors, which are
    surfaced to workflow output as a datasource error event.
    """

    model_config = ConfigDict(hide_input_in_errors=True)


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
        Preconditions: The route accepts the supplied dispatch payload, and an implementation
        that bypasses the daemon transport performs the dispatch-identity binding itself
        (an X-Plugin-ID header matching the client identifier), which the shared request
        preparation would otherwise enforce.
        Result/effects: Returns a lazy stream of typed messages without buffering.
        Failure: Transport, parsing, and iteration errors propagate unchanged.
        """
        ...


class DatasourceSchemaResolver(Protocol):
    """Expand the Dify schema references of a datasource output schema."""

    def __call__(self, schema: SchemaType) -> SchemaType:
        """Inputs: A datasource output schema that may still hold Dify schema references.
        Preconditions: The schema is JSON data taken from the daemon response.
        Result/effects: Returns the schema with every resolvable reference expanded.
        Failure: Unresolvable or circular references propagate unchanged.
        """
        ...


class PluginDatasourceManager(BasePluginClient):
    def __init__(
        self,
        *,
        plugin_unique_identifier: str | None = None,
        httpx_client: httpx.Client | None = None,
        stream_requester: DatasourceStreamRequester | None = None,
        schema_resolver: DatasourceSchemaResolver | None = None,
    ) -> None:
        """Inputs: Identifier is None or non-empty; optional httpx client overrides the pooled client;
        an injected stream requester implements the DatasourceStreamRequester protocol; an injected
        schema resolver implements the DatasourceSchemaResolver protocol.
        Preconditions: An injected requester accepts the dispatch payload and yields typed messages.
        Result/effects: Initializes the base client and stores the dependencies without invoking them.
        Failure: Empty ID preserves BasePluginClient validation; dependency errors propagate.
        """
        super().__init__(plugin_unique_identifier=plugin_unique_identifier, httpx_client=httpx_client)
        self._stream_requester = stream_requester
        self._schema_resolver: DatasourceSchemaResolver = schema_resolver or resolve_dify_schema_refs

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

    def fetch_datasource_providers(self, tenant_id: str) -> list[PluginDatasourceProviderEntity]:
        """
        Fetch datasource providers for the given tenant.
        """

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich identities/schemas; resolver errors propagate."""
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
                            self._schema_resolver(output_schema)
                        )

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/datasources",
            list[PluginDatasourceProviderEntity],
            params={"page": 1, "page_size": 256},
            transformer=transformer,
        )
        local_file_datasource_provider = PluginDatasourceProviderEntity.model_validate(
            self._get_local_file_datasource_provider()
        )

        for provider in response:
            ToolTransformService.repack_provider(tenant_id=tenant_id, provider=provider)
        all_response = [local_file_datasource_provider] + response

        for provider in all_response:
            provider.declaration.identity.name = f"{provider.plugin_id}/{provider.declaration.identity.name}"

            # override the provider name for each tool to plugin_id/provider_name
            for tool in provider.declaration.datasources:
                tool.identity.provider = provider.declaration.identity.name

        return all_response

    def fetch_installed_datasource_providers(self, tenant_id: str) -> list[PluginDatasourceProviderEntity]:
        """
        Fetch datasource providers for the given tenant.
        """

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            """Precondition: validated envelope. Postcondition: enrich identities/schemas; resolver errors propagate."""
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
                            self._schema_resolver(output_schema)
                        )

            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/datasources",
            list[PluginDatasourceProviderEntity],
            params={"page": 1, "page_size": 256},
            transformer=transformer,
        )

        for provider in response:
            ToolTransformService.repack_provider(tenant_id=tenant_id, provider=provider)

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
                        self._schema_resolver(output_schema)
                    )
            return json_response

        response = self._request_with_plugin_daemon_response(
            "GET",
            f"plugin/{tenant_id}/management/datasource",
            PluginDatasourceProviderEntity,
            params={"provider": tool_provider_id.provider_name, "plugin_id": tool_provider_id.plugin_id},
            transformer=transformer,
        )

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
        """Invoke the datasource and return a lazy stream of its website-crawl messages.

        Inputs: Tenant/user/provider identifiers, credentials, and crawl parameters.
        Preconditions: The datasource provider identifier is valid for plugin dispatch.
        Result/effects: Uses the injected requester when present; otherwise retains the BasePluginClient transport.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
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
        return (message for message in response)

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
        """Invoke the datasource and return a lazy stream of its online-document page messages.

        Inputs: Tenant/user/provider identifiers, credentials, and document parameters.
        Preconditions: The datasource provider identifier is valid for plugin dispatch.
        Result/effects: Uses the injected requester when present; otherwise retains the BasePluginClient transport.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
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
        return (message for message in response)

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
        """Invoke the datasource and return a lazy stream of the requested page content.

        Inputs: Tenant/user/provider identifiers, credentials, and a validated page request.
        Preconditions: The datasource provider identifier is valid for plugin dispatch.
        Result/effects: Uses the injected requester when present; otherwise retains the BasePluginClient transport.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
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
        return (message for message in response)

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
        """Invoke the datasource and lazily yield its online-drive browse results.

        Inputs: Tenant/user/provider identifiers, credentials, and a validated browse request.
        Preconditions: The datasource provider identifier is valid for plugin dispatch.
        Result/effects: Uses the injected requester when present; otherwise retains the BasePluginClient transport.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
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
        """Validate provider credentials through one dispatch and report the daemon verdict.

        Inputs: Tenant/user identifiers, the provider and plugin identifiers, and raw credentials.
        Preconditions: The provider accepts the supplied credential shape.
        Result/effects: Returns the daemon result for the first message; False for an empty stream.
        Failure: Request, response-validation, and iteration errors propagate unchanged.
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
