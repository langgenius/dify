"""Console routes of Sources: providers, connections, sources, their sync and sync policy."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Literal

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator

from controllers.common.errors import InvalidArgumentError
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSRateLimitHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS,
    knowledge_fs_body,
    knowledge_fs_enabled,
    knowledge_fs_idempotency_key,
    knowledge_fs_query,
    knowledge_fs_validate,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType, KnowledgeFSSyncPolicyMode
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.documents.contracts import KnowledgeFSDeletionMode

# Shared with the source import routes that still take and answer with them, until that slice moves them.
from services.knowledge_fs.product_dto import (
    KnowledgeFSDurableDeletionAcceptedResponse,
    KnowledgeFSOnlineDocumentWorkflowImportItemPayload,
    KnowledgeFSOnlineDriveWorkflowImportItemPayload,
    KnowledgeFSSourceEditSyncPolicyPayload,
    KnowledgeFSSourceWorkflowResponse,
    KnowledgeFSSyncPolicyFields,
)
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicErrorCode, KnowledgeFSPublicFailureResponse
from services.knowledge_fs.sources.contracts import (
    ContentReselection,
    KnowledgeFSSourceAuthKind,
    KnowledgeFSSourceCapability,
    KnowledgeFSSourceConnectionStatus,
    KnowledgeFSSourceFieldFormat,
    KnowledgeFSSourceFieldType,
    NewSource,
    NewSourceConnection,
    OnlineDocumentItem,
    OnlineDocumentSelection,
    OnlineDriveItem,
    OnlineDriveSelection,
    SourceEdit,
    SourceSelection,
    SyncPolicyChange,
    SyncPolicySetting,
    WebsiteSelection,
)
from services.knowledge_fs.sources.errors import SourceReimportInvalidError, SourceSelectionKindChangedError


class KnowledgeFSSourceConnectionAuthKind(StrEnum):
    """The ways a connection created from the console may prove itself; OAuth connections are made elsewhere."""

    API_KEY = "api-key"
    ENDPOINT = "endpoint"


class KnowledgeFSSourceListQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceConnectionListQuery(BaseModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=4_096)
    limit: int = Field(default=50, ge=1, le=200)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceDeleteQuery(BaseModel):
    documents: KnowledgeFSDeletionMode = KnowledgeFSDeletionMode.CASCADE

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceConnectionCreatePayload(BaseModel):
    auth_kind: KnowledgeFSSourceConnectionAuthKind = Field(alias="authKind")
    configuration: dict[str, bool | int | str] = Field(default_factory=dict)
    credentials: dict[str, object]
    name: str = Field(min_length=1, max_length=160)
    provider_id: str = Field(min_length=1, max_length=128, alias="providerId")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceConnectionRefreshPayload(BaseModel):
    expected_version: int = Field(ge=1, alias="expectedVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceCreatePayload(BaseModel):
    connection_id: str | None = Field(default=None, alias="connectionId")
    credentials: dict[str, object] | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
    name: str = Field(min_length=1, max_length=200)
    permission_scope: list[str] = Field(default_factory=list, max_length=1_000, alias="permissionScope")
    status: KnowledgeFSSourceStatus | None = None
    type: KnowledgeFSSourceType
    uri: str = Field(min_length=1, max_length=4_096)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_credential_binding(self) -> "KnowledgeFSSourceCreatePayload":
        if self.connection_id is not None and self.credentials is not None:
            raise ValueError("connection_id and credentials are mutually exclusive")
        return self


class KnowledgeFSSourceEditWebsiteSelectionPayload(BaseModel):
    kind: Literal["website_crawl"]
    source_urls: list[str] = Field(min_length=1, max_length=200, alias="sourceUrls")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceEditOnlineDocumentSelectionPayload(BaseModel):
    items: list[KnowledgeFSOnlineDocumentWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online_document"]

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceEditOnlineDriveSelectionPayload(BaseModel):
    items: list[KnowledgeFSOnlineDriveWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online_drive"]

    model_config = ConfigDict(extra="forbid")


KnowledgeFSSourceEditSelectionPayload = Annotated[
    KnowledgeFSSourceEditWebsiteSelectionPayload
    | KnowledgeFSSourceEditOnlineDocumentSelectionPayload
    | KnowledgeFSSourceEditOnlineDriveSelectionPayload,
    Field(discriminator="kind"),
]


class KnowledgeFSSourceUpdatePayload(BaseModel):
    expected_version: int | None = Field(default=None, ge=1, alias="expectedVersion")
    metadata: dict[str, object] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    provider_parameters: dict[str, bool | FiniteFloat | str] | None = Field(
        default=None, max_length=50, alias="providerParameters"
    )
    selection: KnowledgeFSSourceEditSelectionPayload | None = None
    sync_after_update: bool | None = Field(default=None, alias="syncAfterUpdate")
    sync_policy: KnowledgeFSSourceEditSyncPolicyPayload | None = Field(default=None, alias="syncPolicy")
    status: KnowledgeFSSourceStatus | None = None
    uri: str | None = Field(default=None, min_length=1, max_length=4_096)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @field_validator("provider_parameters")
    @classmethod
    def validate_provider_parameter_keys(
        cls, value: dict[str, bool | float | str] | None
    ) -> dict[str, bool | float | str] | None:
        if value is not None and any(not key or len(key) > 255 for key in value):
            raise ValueError("Provider parameter keys must contain between 1 and 255 characters")
        return value

    @model_validator(mode="after")
    def validate_update_present(self) -> "KnowledgeFSSourceUpdatePayload":
        if self.metadata is not None and "parameters" in self.metadata:
            raise ValueError("Use providerParameters to update provider parameters")
        if self.selection is not None and self.sync_policy is None:
            raise ValueError("syncPolicy is required when selection is provided")
        if all(
            value is None
            for value in (
                self.metadata,
                self.name,
                self.provider_parameters,
                self.selection,
                self.status,
                self.sync_policy,
                self.uri,
            )
        ):
            raise ValueError("At least one source update is required")
        return self


class KnowledgeFSSourceDeletePayload(BaseModel):
    expected_revision: int = Field(ge=1, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceSyncPolicyPayload(KnowledgeFSSyncPolicyFields):
    expected_revision: int = Field(ge=0, alias="expectedRevision")
    expected_source_version: int = Field(ge=1, alias="expectedSourceVersion")


class KnowledgeFSSourceSyncPolicyResponse(ResponseModel):
    created_at: datetime
    custom_interval_seconds: int | None = None
    enabled: bool
    expected_source_version: int = Field(ge=1)
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSSyncPolicyMode
    next_run_at: datetime | None = None
    revision: int = Field(ge=1)
    source_id: str
    updated_at: datetime


class KnowledgeFSSourceResponse(ResponseModel):
    sync_workflow: KnowledgeFSSourceWorkflowResponse | None = None
    id: str
    connection_id: str | None = None
    credential_configured: bool | None = None
    created_at: datetime
    knowledge_space_id: str
    last_synced_at: datetime | None = None
    metadata: dict[str, object]
    name: str
    permission_scope: list[str]
    status: KnowledgeFSSourceStatus
    sync_policy: KnowledgeFSSourceSyncPolicyResponse | None = None
    type: KnowledgeFSSourceType
    updated_at: datetime
    uri: str
    version: int = Field(ge=1)


class KnowledgeFSSourceListResponse(ResponseModel):
    data: list[KnowledgeFSSourceResponse]
    next_cursor: str | None = None


class KnowledgeFSSourceCredentialTestResponse(ResponseModel):
    code: KnowledgeFSPublicErrorCode | None = None
    error: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    valid: bool


class KnowledgeFSSourceProviderFieldResponse(ResponseModel):
    description: str | None = None
    format: KnowledgeFSSourceFieldFormat | None = None
    name: str
    required: bool
    secret: bool
    type: KnowledgeFSSourceFieldType


class KnowledgeFSSourceProviderResponse(ResponseModel):
    auth_kinds: list[KnowledgeFSSourceAuthKind]
    available: bool
    capabilities: list[KnowledgeFSSourceCapability]
    configuration: list[KnowledgeFSSourceProviderFieldResponse]
    display_name: str
    id: str
    unavailable_reason: str | None = None


class KnowledgeFSSourceProviderListResponse(ResponseModel):
    data: list[KnowledgeFSSourceProviderResponse]


class KnowledgeFSSourceConnectionResponse(ResponseModel):
    auth_kind: KnowledgeFSSourceAuthKind
    configuration: dict[str, bool | int | str]
    created_at: datetime
    error_code: str | None = None
    expires_at: datetime | None = None
    id: str
    knowledge_space_id: str
    name: str
    provider_id: str
    scopes: list[str]
    status: KnowledgeFSSourceConnectionStatus
    updated_at: datetime
    version: int = Field(ge=1)


class KnowledgeFSSourceConnectionListResponse(ResponseModel):
    data: list[KnowledgeFSSourceConnectionResponse]
    next_cursor: str | None = None


register_schema_models(
    console_ns,
    KnowledgeFSSourceConnectionCreatePayload,
    KnowledgeFSSourceConnectionListQuery,
    KnowledgeFSSourceConnectionRefreshPayload,
    KnowledgeFSSourceCreatePayload,
    KnowledgeFSSourceDeletePayload,
    KnowledgeFSSourceDeleteQuery,
    KnowledgeFSSourceUpdatePayload,
    KnowledgeFSSourceSyncPolicyPayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSDurableDeletionAcceptedResponse,
    KnowledgeFSSourceConnectionListResponse,
    KnowledgeFSSourceConnectionResponse,
    KnowledgeFSSourceCredentialTestResponse,
    KnowledgeFSSourceListResponse,
    KnowledgeFSSourceProviderListResponse,
    KnowledgeFSSourceResponse,
    KnowledgeFSSourceSyncPolicyResponse,
    KnowledgeFSSourceWorkflowResponse,
)


@contextmanager
def _sources_errors() -> Generator[None]:
    """Translate what the source routes can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except SourceSelectionKindChangedError as error:
        # Clients already handle this as the generic invalid-parameter error.
        raise InvalidArgumentError(description=str(error)) from error
    except SourceReimportInvalidError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def _sync_policy(payload: KnowledgeFSSyncPolicyFields) -> SyncPolicySetting:
    return SyncPolicySetting(
        mode=KnowledgeFSSyncPolicyMode(payload.mode),
        enabled=payload.enabled,
        custom_interval_seconds=payload.custom_interval_seconds,
    )


def _selection(
    payload: KnowledgeFSSourceEditWebsiteSelectionPayload
    | KnowledgeFSSourceEditOnlineDocumentSelectionPayload
    | KnowledgeFSSourceEditOnlineDriveSelectionPayload,
) -> SourceSelection:
    match payload:
        case KnowledgeFSSourceEditWebsiteSelectionPayload():
            return WebsiteSelection(source_urls=tuple(payload.source_urls))
        case KnowledgeFSSourceEditOnlineDocumentSelectionPayload():
            return OnlineDocumentSelection(
                items=tuple(
                    OnlineDocumentItem(
                        provider_item_id=item.provider_item_id,
                        page_id=item.page_id,
                        workspace_id=item.workspace_id,
                        type=item.type,
                        name=item.name,
                        etag=item.etag,
                        last_edited_time=item.last_edited_time,
                    )
                    for item in payload.items
                )
            )
        case KnowledgeFSSourceEditOnlineDriveSelectionPayload():
            return OnlineDriveSelection(
                items=tuple(
                    OnlineDriveItem(
                        provider_item_id=item.provider_item_id,
                        id=item.id,
                        name=item.name,
                        bucket=item.bucket,
                        etag=item.etag,
                        mime_type=item.mime_type,
                    )
                    for item in payload.items
                )
            )


def _edit(payload: KnowledgeFSSourceUpdatePayload) -> SourceEdit:
    """The edit the payload asks for; a selection always comes with its sync policy (the payload checked)."""
    policy = None if payload.sync_policy is None else _sync_policy(payload.sync_policy)
    content = (
        ContentReselection(selection=_selection(payload.selection), sync_policy=policy)
        if payload.selection is not None and policy is not None
        else None
    )
    return SourceEdit(
        expected_version=payload.expected_version,
        name=payload.name,
        uri=payload.uri,
        status=payload.status,
        metadata=payload.metadata,
        provider_parameters=payload.provider_parameters,
        sync_after_update=payload.sync_after_update,
        sync_policy=policy if content is None else None,
        content=content,
    )


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-providers")
class KnowledgeFSSourceProvidersApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source providers",
        console_ns.models[KnowledgeFSSourceProviderListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _sources_errors():
            providers = application_services().knowledge_fs.sources.list_source_providers(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSSourceProviderListResponse, providers)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-connections")
class KnowledgeFSSourceConnectionsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSSourceConnectionListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source connections",
        console_ns.models[KnowledgeFSSourceConnectionListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceConnectionListQuery)
    def get(self, query: KnowledgeFSSourceConnectionListQuery, request_context: RequestContext, control_space_id: str):
        with _sources_errors():
            page = application_services().knowledge_fs.sources.list_source_connections(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor, limit=query.limit
            )
        return dump_response(KnowledgeFSSourceConnectionListResponse, page)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceConnectionCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base source connection created",
        console_ns.models[KnowledgeFSSourceConnectionResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceConnectionCreatePayload)
    def post(
        self, payload: KnowledgeFSSourceConnectionCreatePayload, request_context: RequestContext, control_space_id: str
    ):
        with _sources_errors():
            connection = application_services().knowledge_fs.sources.create_source_connection(
                context=request_context,
                control_space_id=control_space_id,
                connection=NewSourceConnection(
                    provider_id=payload.provider_id,
                    name=payload.name,
                    auth_kind=KnowledgeFSSourceAuthKind(payload.auth_kind),
                    configuration=payload.configuration,
                    credentials=payload.credentials,
                ),
            )
        return dump_response(KnowledgeFSSourceConnectionResponse, connection), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-connections/<string:connection_id>/refresh")
class KnowledgeFSSourceConnectionRefreshApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceConnectionRefreshPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source connection refreshed",
        console_ns.models[KnowledgeFSSourceConnectionResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceConnectionRefreshPayload)
    def post(
        self,
        payload: KnowledgeFSSourceConnectionRefreshPayload,
        request_context: RequestContext,
        control_space_id: str,
        connection_id: str,
    ):
        with _sources_errors():
            connection = application_services().knowledge_fs.sources.refresh_source_connection(
                context=request_context,
                control_space_id=control_space_id,
                connection_id=connection_id,
                expected_version=payload.expected_version,
            )
        return dump_response(KnowledgeFSSourceConnectionResponse, connection)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources")
class KnowledgeFSSpaceSourcesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSSourceListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base sources",
        console_ns.models[KnowledgeFSSourceListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceListQuery)
    def get(self, query: KnowledgeFSSourceListQuery, request_context: RequestContext, control_space_id: str):
        with _sources_errors():
            page = application_services().knowledge_fs.sources.list_sources(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor, limit=query.limit
            )
        return dump_response(KnowledgeFSSourceListResponse, page)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRateLimitHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base source created",
        console_ns.models[KnowledgeFSSourceResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceCreatePayload)
    def post(self, payload: KnowledgeFSSourceCreatePayload, request_context: RequestContext, control_space_id: str):
        with _sources_errors():
            source = application_services().knowledge_fs.sources.create_source(
                context=request_context,
                control_space_id=control_space_id,
                source=NewSource(
                    name=payload.name,
                    type=payload.type,
                    uri=payload.uri,
                    status=payload.status,
                    metadata=payload.metadata,
                    permission_scope=tuple(payload.permission_scope),
                    connection_id=payload.connection_id,
                    credentials=payload.credentials,
                ),
            )
        return dump_response(KnowledgeFSSourceResponse, source), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>")
class KnowledgeFSSpaceSourceApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base source", console_ns.models[KnowledgeFSSourceResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, source_id: str):
        with _sources_errors():
            source = application_services().knowledge_fs.sources.get_source(
                context=request_context, control_space_id=control_space_id, source_id=source_id
            )
        return dump_response(KnowledgeFSSourceResponse, source)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceUpdatePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base source updated", console_ns.models[KnowledgeFSSourceResponse.__name__]
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceUpdatePayload)
    def patch(
        self,
        payload: KnowledgeFSSourceUpdatePayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _sources_errors():
            source = application_services().knowledge_fs.sources.edit_source(
                context=request_context, control_space_id=control_space_id, source_id=source_id, edit=_edit(payload)
            )
        return dump_response(KnowledgeFSSourceResponse, source)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceDeletePayload.__name__])
    @console_ns.doc(
        params=query_params_from_model(KnowledgeFSSourceDeleteQuery) | KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS
    )
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base source deletion accepted",
        console_ns.models[KnowledgeFSDurableDeletionAcceptedResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, source_id: str):
        # The query, the body and the key are checked in that order, as clients have always seen.
        query = knowledge_fs_query(KnowledgeFSSourceDeleteQuery)
        payload = knowledge_fs_body(KnowledgeFSSourceDeletePayload)
        idempotency_key = knowledge_fs_idempotency_key()
        with _sources_errors():
            accepted = application_services().knowledge_fs.sources.delete_source(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                expected_revision=payload.expected_revision,
                documents=query.documents,
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSDurableDeletionAcceptedResponse, accepted), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/test")
class KnowledgeFSSpaceSourceTestApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source credential test",
        console_ns.models[KnowledgeFSSourceCredentialTestResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, source_id: str):
        with _sources_errors():
            result = application_services().knowledge_fs.sources.test_source(
                context=request_context, control_space_id=control_space_id, source_id=source_id
            )
        return dump_response(KnowledgeFSSourceCredentialTestResponse, result)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/sync")
class KnowledgeFSSpaceSourceSyncApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base source sync accepted",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, source_id: str):
        idempotency_key = knowledge_fs_idempotency_key()
        with _sources_errors():
            workflow = application_services().knowledge_fs.sources.sync_source(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/sync-policy")
class KnowledgeFSSpaceSourceSyncPolicyApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source sync policy",
        console_ns.models[KnowledgeFSSourceSyncPolicyResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, source_id: str):
        with _sources_errors():
            policy = application_services().knowledge_fs.sources.get_sync_policy(
                context=request_context, control_space_id=control_space_id, source_id=source_id
            )
        return dump_response(KnowledgeFSSourceSyncPolicyResponse, policy)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceSyncPolicyPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source sync policy updated",
        console_ns.models[KnowledgeFSSourceSyncPolicyResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceSyncPolicyPayload)
    def put(
        self,
        payload: KnowledgeFSSourceSyncPolicyPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _sources_errors():
            policy = application_services().knowledge_fs.sources.update_sync_policy(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                change=SyncPolicyChange(
                    setting=_sync_policy(payload),
                    expected_revision=payload.expected_revision,
                    expected_source_version=payload.expected_source_version,
                ),
            )
        return dump_response(KnowledgeFSSourceSyncPolicyResponse, policy)
