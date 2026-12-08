"""Console routes of source imports: crawl previews and imports, provider imports, and their runs."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus
from typing import Annotated, Literal

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, RootModel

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
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS,
    knowledge_fs_enabled,
    knowledge_fs_idempotency_key,
    knowledge_fs_validate,
)
from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSyncPolicyMode
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the source routes and the Service API, which take or answer with them too.
from services.knowledge_fs.product_dto import (
    KnowledgeFSCrawlImportPayload,
    KnowledgeFSCrawlPreviewPageListQuery,
    KnowledgeFSCrawlPreviewPageListResponse,
    KnowledgeFSCrawlPreviewSelectionPayload,
    KnowledgeFSDeferredSyncPolicyPayload,
    KnowledgeFSOnlineDocumentWorkflowImportItemPayload,
    KnowledgeFSOnlineDocumentWorkflowImportPayload,
    KnowledgeFSOnlineDriveWorkflowImportItemPayload,
    KnowledgeFSSourceCrawlResponse,
    KnowledgeFSSourceEditSyncPolicyPayload,
    KnowledgeFSSourceFilesQuery,
    KnowledgeFSSourceFilesResponse,
    KnowledgeFSSourceImportConfigurationPayload,
    KnowledgeFSSourceImportFilesPayload,
    KnowledgeFSSourceImportPagesPayload,
    KnowledgeFSSourceImportResponse,
    KnowledgeFSSourcePagesQuery,
    KnowledgeFSSourcePagesResponse,
    KnowledgeFSSourceWorkflowCancelPayload,
    KnowledgeFSSourceWorkflowImportPayload,
    KnowledgeFSSourceWorkflowResponse,
    KnowledgeFSSyncPolicyFields,
)
from services.knowledge_fs.source_imports.contracts import (
    AtomicSourceUpdate,
    CrawledPage,
    ImportCommit,
    OnlineDocumentCommit,
    OnlineDocumentImport,
    OnlineDriveCommit,
    OnlineDriveImport,
    PreviewSelectionCommit,
    ProviderItemsImport,
    SourceFileSelection,
    SourcePageSelection,
    WebsiteCommit,
    WebsiteCrawlImport,
)
from services.knowledge_fs.source_imports.errors import PreviewWorkflowSourceMismatchError
from services.knowledge_fs.sources.contracts import (
    ImportedSourceUpdate,
    OnlineDocumentItem,
    OnlineDriveItem,
    SyncPolicySetting,
)


class KnowledgeFSAsyncCrawlPreviewImportPayload(BaseModel):
    kind: Literal["crawl-preview-selection"]
    page_ids: list[str] = Field(min_length=1, max_length=200, alias="pageIds")
    preview_workflow_id: str = Field(min_length=1, max_length=255, alias="previewWorkflowId")
    sync_policy: KnowledgeFSDeferredSyncPolicyPayload = Field(alias="syncPolicy")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSAsyncWebsiteCrawlImportPayload(BaseModel):
    kind: Literal["website-crawl-import"]
    source_urls: list[str] = Field(min_length=1, max_length=200, alias="sourceUrls")
    sync_policy: KnowledgeFSDeferredSyncPolicyPayload = Field(alias="syncPolicy")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSAsyncOnlineDocumentImportPayload(BaseModel):
    items: list[KnowledgeFSOnlineDocumentWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online-document-import"]
    sync_policy: KnowledgeFSDeferredSyncPolicyPayload = Field(alias="syncPolicy")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSAsyncOnlineDriveImportPayload(BaseModel):
    items: list[KnowledgeFSOnlineDriveWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online-drive-import"]
    sync_policy: KnowledgeFSDeferredSyncPolicyPayload = Field(alias="syncPolicy")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


KnowledgeFSAsyncSourceImport = Annotated[
    KnowledgeFSAsyncCrawlPreviewImportPayload
    | KnowledgeFSAsyncWebsiteCrawlImportPayload
    | KnowledgeFSAsyncOnlineDocumentImportPayload
    | KnowledgeFSAsyncOnlineDriveImportPayload,
    Field(discriminator="kind"),
]


class KnowledgeFSAsyncSourceImportPayload(RootModel[KnowledgeFSAsyncSourceImport]):
    pass


register_schema_models(
    console_ns,
    KnowledgeFSAsyncSourceImportPayload,
    KnowledgeFSCrawlImportPayload,
    KnowledgeFSCrawlPreviewPageListQuery,
    KnowledgeFSCrawlPreviewSelectionPayload,
    KnowledgeFSSourceFilesQuery,
    KnowledgeFSSourceImportFilesPayload,
    KnowledgeFSSourceImportPagesPayload,
    KnowledgeFSSourcePagesQuery,
    KnowledgeFSSourceWorkflowCancelPayload,
    KnowledgeFSSourceWorkflowImportPayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSCrawlPreviewPageListResponse,
    KnowledgeFSSourceCrawlResponse,
    KnowledgeFSSourceFilesResponse,
    KnowledgeFSSourceImportResponse,
    KnowledgeFSSourcePagesResponse,
    KnowledgeFSSourceWorkflowResponse,
)


@contextmanager
def _source_imports_errors() -> Generator[None]:
    """Translate what the source import routes can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except PreviewWorkflowSourceMismatchError as error:
        # Clients already handle this as the generic invalid-parameter error.
        raise InvalidArgumentError(description=str(error)) from error


def _sync_policy(payload: KnowledgeFSSyncPolicyFields) -> SyncPolicySetting:
    return SyncPolicySetting(
        mode=KnowledgeFSSyncPolicyMode(payload.mode),
        enabled=payload.enabled,
        custom_interval_seconds=payload.custom_interval_seconds,
    )


def _online_document_items(
    items: list[KnowledgeFSOnlineDocumentWorkflowImportItemPayload],
) -> tuple[OnlineDocumentItem, ...]:
    return tuple(
        OnlineDocumentItem(
            provider_item_id=item.provider_item_id,
            page_id=item.page_id,
            workspace_id=item.workspace_id,
            type=item.type,
            name=item.name,
            etag=item.etag,
            last_edited_time=item.last_edited_time,
        )
        for item in items
    )


def _online_drive_items(items: list[KnowledgeFSOnlineDriveWorkflowImportItemPayload]) -> tuple[OnlineDriveItem, ...]:
    return tuple(
        OnlineDriveItem(
            provider_item_id=item.provider_item_id,
            id=item.id,
            name=item.name,
            bucket=item.bucket,
            etag=item.etag,
            mime_type=item.mime_type,
        )
        for item in items
    )


def _atomic_update(
    source_update: KnowledgeFSSourceImportConfigurationPayload | None,
    sync_policy: KnowledgeFSSourceEditSyncPolicyPayload | None,
) -> AtomicSourceUpdate | None:
    # The request models accept the two together or neither.
    if source_update is None or sync_policy is None:
        return None
    return AtomicSourceUpdate(
        source=ImportedSourceUpdate(
            expected_version=source_update.expected_version,
            metadata=source_update.metadata,
            name=source_update.name,
            provider_parameters=source_update.provider_parameters,
            status=None if source_update.status is None else KnowledgeFSSourceStatus(source_update.status),
            uri=source_update.uri,
        ),
        sync_policy=_sync_policy(sync_policy),
    )


def _website_crawl(payload: KnowledgeFSCrawlImportPayload) -> WebsiteCrawlImport:
    return WebsiteCrawlImport(
        source_urls=tuple(payload.source_urls),
        pages=None
        if payload.pages is None
        else tuple(
            CrawledPage(
                source_url=page.source_url, content=page.content, title=page.title, description=page.description
            )
            for page in payload.pages
        ),
        replace_existing_selection=payload.replace_existing_selection,
        atomic_update=_atomic_update(payload.source_update, payload.desired_sync_policy),
    )


def _provider_items(payload: KnowledgeFSSourceWorkflowImportPayload) -> ProviderItemsImport:
    request = payload.root
    atomic = _atomic_update(request.source_update, request.desired_sync_policy)
    if isinstance(request, KnowledgeFSOnlineDocumentWorkflowImportPayload):
        return OnlineDocumentImport(items=_online_document_items(request.items), atomic_update=atomic)
    return OnlineDriveImport(items=_online_drive_items(request.items), atomic_update=atomic)


def _commit(payload: KnowledgeFSAsyncSourceImportPayload) -> ImportCommit:
    request = payload.root
    sync_policy = _sync_policy(request.sync_policy)
    match request:
        case KnowledgeFSAsyncCrawlPreviewImportPayload():
            return PreviewSelectionCommit(
                preview_workflow_id=request.preview_workflow_id,
                page_ids=tuple(request.page_ids),
                sync_policy=sync_policy,
            )
        case KnowledgeFSAsyncWebsiteCrawlImportPayload():
            return WebsiteCommit(source_urls=tuple(request.source_urls), sync_policy=sync_policy)
        case KnowledgeFSAsyncOnlineDocumentImportPayload():
            return OnlineDocumentCommit(items=_online_document_items(request.items), sync_policy=sync_policy)
        case KnowledgeFSAsyncOnlineDriveImportPayload():
            return OnlineDriveCommit(items=_online_drive_items(request.items), sync_policy=sync_policy)


def _files_query(query: KnowledgeFSSourceFilesQuery) -> tuple[tuple[str, str], ...]:
    """The query string forwarded to KnowledgeFS: the given parameters by their wire names."""
    values = query.model_dump(mode="json", by_alias=True, exclude_none=True)
    return tuple((name, str(value)) for name, value in values.items())


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-preview")
class KnowledgeFSSpaceSourceCrawlPreviewApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base source crawl preview accepted",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, source_id: str):
        idempotency_key = knowledge_fs_idempotency_key()
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.preview_crawl(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/crawl-import")
class KnowledgeFSSpaceSourceCrawlImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSCrawlImportPayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base selected website crawl import accepted",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSCrawlImportPayload)
    def post(
        self,
        payload: KnowledgeFSCrawlImportPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.import_website_crawl(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                crawl=_website_crawl(payload),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/workflow-imports")
class KnowledgeFSSpaceSourceWorkflowImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceWorkflowImportPayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base durable provider import accepted",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceWorkflowImportPayload)
    def post(
        self,
        payload: KnowledgeFSSourceWorkflowImportPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.import_provider_items(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                items=_provider_items(payload),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>")
class KnowledgeFSSourceWorkflowApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source workflow",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, run_id: str):
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.get_workflow(
                context=request_context, control_space_id=control_space_id, run_id=run_id
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/cancel")
class KnowledgeFSSourceWorkflowCancelApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceWorkflowCancelPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source workflow canceled",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceWorkflowCancelPayload)
    def post(
        self,
        payload: KnowledgeFSSourceWorkflowCancelPayload,
        request_context: RequestContext,
        control_space_id: str,
        run_id: str,
    ):
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.cancel_workflow(
                context=request_context, control_space_id=control_space_id, run_id=run_id, reason=payload.reason
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/retry")
class KnowledgeFSSourceWorkflowRetryApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source workflow retried",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str, run_id: str):
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.retry_workflow(
                context=request_context, control_space_id=control_space_id, run_id=run_id
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/pages")
class KnowledgeFSSourceWorkflowPagesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSCrawlPreviewPageListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base crawl preview pages",
        console_ns.models[KnowledgeFSCrawlPreviewPageListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSCrawlPreviewPageListQuery)
    def get(
        self,
        query: KnowledgeFSCrawlPreviewPageListQuery,
        request_context: RequestContext,
        control_space_id: str,
        run_id: str,
    ):
        with _source_imports_errors():
            pages = application_services().knowledge_fs.source_imports.list_preview_pages(
                context=request_context,
                control_space_id=control_space_id,
                run_id=run_id,
                cursor=query.cursor,
                limit=query.limit,
            )
        return dump_response(KnowledgeFSCrawlPreviewPageListResponse, pages)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/source-workflows/<string:run_id>/selection")
class KnowledgeFSSourceWorkflowSelectionApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSCrawlPreviewSelectionPayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base crawl preview selection accepted",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSCrawlPreviewSelectionPayload)
    def post(
        self,
        payload: KnowledgeFSCrawlPreviewSelectionPayload,
        request_context: RequestContext,
        control_space_id: str,
        run_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.select_preview_pages(
                context=request_context,
                control_space_id=control_space_id,
                run_id=run_id,
                page_ids=tuple(payload.page_ids),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/async-import")
class KnowledgeFSSourceAsyncImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSAsyncSourceImportPayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base Source import accepted for asynchronous reconciliation",
        console_ns.models[KnowledgeFSSourceWorkflowResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSAsyncSourceImportPayload)
    def post(
        self,
        payload: KnowledgeFSAsyncSourceImportPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        idempotency_key = knowledge_fs_idempotency_key()
        with _source_imports_errors():
            workflow = application_services().knowledge_fs.source_imports.commit_import(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                commit=_commit(payload),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSSourceWorkflowResponse, workflow), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/pages")
class KnowledgeFSSpaceSourcePagesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSSourcePagesQuery))
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base source pages", console_ns.models[KnowledgeFSSourcePagesResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourcePagesQuery)
    def get(
        self,
        query: KnowledgeFSSourcePagesQuery,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _source_imports_errors():
            pages = application_services().knowledge_fs.source_imports.list_pages(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                cursor=query.cursor,
                limit=query.limit,
                parent_id=query.parent_id,
                tree_view=query.view is not None,
            )
        return dump_response(KnowledgeFSSourcePagesResponse, pages)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import")
class KnowledgeFSSpaceSourcePageImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceImportPagesPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source pages imported",
        console_ns.models[KnowledgeFSSourceImportResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceImportPagesPayload)
    def post(
        self,
        payload: KnowledgeFSSourceImportPagesPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _source_imports_errors():
            outcome = application_services().knowledge_fs.source_imports.import_pages(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                pages=tuple(
                    SourcePageSelection(
                        page_id=page.page_id,
                        type=page.type,
                        workspace_id=page.workspace_id,
                        name=page.name,
                        last_edited_time=page.last_edited_time,
                    )
                    for page in payload.pages
                ),
            )
        return dump_response(KnowledgeFSSourceImportResponse, outcome)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/files")
class KnowledgeFSSpaceSourceFilesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSSourceFilesQuery))
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base source files", console_ns.models[KnowledgeFSSourceFilesResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceFilesQuery)
    def get(
        self,
        query: KnowledgeFSSourceFilesQuery,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _source_imports_errors():
            files = application_services().knowledge_fs.source_imports.list_files(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                query=_files_query(query),
            )
        return dump_response(KnowledgeFSSourceFilesResponse, files)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/sources/<string:source_id>/import-files")
class KnowledgeFSSpaceSourceFileImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSourceImportFilesPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base source files imported",
        console_ns.models[KnowledgeFSSourceImportResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSourceImportFilesPayload)
    def post(
        self,
        payload: KnowledgeFSSourceImportFilesPayload,
        request_context: RequestContext,
        control_space_id: str,
        source_id: str,
    ):
        with _source_imports_errors():
            outcome = application_services().knowledge_fs.source_imports.import_files(
                context=request_context,
                control_space_id=control_space_id,
                source_id=source_id,
                files=tuple(
                    SourceFileSelection(id=file.id, name=file.name, bucket=file.bucket, mime_type=file.mime_type)
                    for file in payload.files
                ),
            )
        return dump_response(KnowledgeFSSourceImportResponse, outcome)
