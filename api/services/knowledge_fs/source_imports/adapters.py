"""Source imports over the remote KnowledgeFS service, and the background task that finishes them."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus
from typing import Self

from pydantic import (
    AliasChoices,
    Field,
    JsonValue,
    TypeAdapter,
    model_validator,
)

from enums.knowledge_fs import KnowledgeFSSourceStatus
from services.knowledge_fs.errors import (
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.remote_replies import KnowledgeFSReply, read_reply
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicErrorCode, KnowledgeFSPublicFailureResponse
from services.knowledge_fs.source_imports.contracts import (
    AtomicSourceUpdate,
    ImportOutcome,
    ImportStateChange,
    OnlineDocumentImport,
    OnlineDriveImport,
    PreviewPagePage,
    ProviderItemsImport,
    SourceFileFilter,
    SourceFiles,
    SourceFileSelection,
    SourceImportState,
    SourcePages,
    SourcePageSelection,
    WebsiteCrawlImport,
)
from services.knowledge_fs.source_imports.errors import (
    SourceImportRefusalError,
    SourceRunConflictError,
    SourceStateConflictError,
    SyncPolicyConflictError,
    SyncPolicyRefusedError,
)
from services.knowledge_fs.source_imports.markers import initial_import, last_import, metadata_change, pending_import
from services.knowledge_fs.sources.contracts import (
    OnlineDocumentItem,
    OnlineDriveItem,
    Source,
    SourceWorkflow,
    SyncPolicySetting,
)
from services.knowledge_fs.sources.replies import read_source, read_source_workflow, read_sync_policy
from services.knowledge_fs.space_access.contracts import SpaceGrant

_IDEMPOTENCY_HEADER = "Idempotency-Key"
_TREE_VIEW = "tree"
_UNKNOWN_IMPORT_FAILURE = "Agent Knowledge Base could not import this source document."
_JSON_OBJECT = TypeAdapter(dict[str, object])


class _PreviewPageReply(KnowledgeFSReply):
    description: str | None = None
    etag: str | None = None
    page_id: str
    source_url: str
    title: str | None = None


class _PreviewPagePageReply(KnowledgeFSReply):
    data: list[_PreviewPageReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


class _SourcePageEntryReply(KnowledgeFSReply):
    has_children: bool | None = None
    last_edited_time: str | None = None
    page_id: str
    page_name: str
    parent_id: str | None = None
    type: str


class _SourceWorkspacePagesReply(KnowledgeFSReply):
    pages: list[_SourcePageEntryReply]
    total: int | None = Field(default=None, ge=0)
    workspace_id: str | None = None
    workspace_name: str | None = None


class _SourcePagesReply(KnowledgeFSReply):
    next_cursor: str | None = None
    workspaces: list[_SourceWorkspacePagesReply]


class _SourceFileReply(KnowledgeFSReply):
    id: str
    name: str
    size: float | None = Field(default=None, ge=0)
    type: str


class _SourceFileBucketReply(KnowledgeFSReply):
    bucket: str | None = None
    continuation_token: str | None = None
    files: list[_SourceFileReply]
    is_truncated: bool | None = None


class _SourceFilesReply(KnowledgeFSReply):
    buckets: list[_SourceFileBucketReply]


class _ImportedDocumentReply(KnowledgeFSReply):
    document_asset_id: str
    filename: str


class _ImportFailureReply(KnowledgeFSReply):
    code: KnowledgeFSPublicErrorCode
    error: str
    failure: KnowledgeFSPublicFailureResponse | None = None
    filename: str

    @model_validator(mode="after")
    def show_public_failure(self) -> Self:
        # The message users see is the failure's, or a generic one; the failure's code wins.
        self.error = self.failure.message if self.failure is not None else _UNKNOWN_IMPORT_FAILURE
        if self.failure is not None:
            self.code = self.failure.code
        return self


class _ImportOutcomeReply(KnowledgeFSReply):
    documents: list[_ImportedDocumentReply]
    failed: list[_ImportFailureReply]
    skipped: list[str]


_PREVIEW_PAGE_PAGE = TypeAdapter(PreviewPagePage)
_SOURCE_PAGES = TypeAdapter(SourcePages)
_SOURCE_FILES = TypeAdapter(SourceFiles)
_IMPORT_OUTCOME = TypeAdapter(ImportOutcome)


def _read[RecordT](reply: type[KnowledgeFSReply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    return read_reply(reply, record, body, subject="source import")


def _present(*items: tuple[str, JsonValue | None]) -> dict[str, JsonValue]:
    """A request body of the given fields in order, without the ones left unset."""
    return {name: value for name, value in items if value is not None}


def _json_object(value: Mapping[str, object | None] | None) -> JsonValue | None:
    return None if value is None else _JSON_OBJECT.dump_python(dict(value), mode="json")


def _import_state(source: Source) -> SourceImportState:
    return SourceImportState(
        id=source.id,
        version=source.version,
        status=source.status,
        pending_import=pending_import(source.metadata),
        last_import=last_import(source.metadata),
        initial_import=initial_import(source.metadata),
    )


def _idempotency(key: str) -> tuple[tuple[str, str], ...]:
    return ((_IDEMPOTENCY_HEADER, key),)


def _source_path(source_id: str) -> tuple[tuple[str, str], ...]:
    return (("sourceId", source_id),)


def _run_path(run_id: str) -> tuple[tuple[str, str], ...]:
    return (("runId", run_id),)


def _sync_policy_body(setting: SyncPolicySetting) -> dict[str, JsonValue]:
    return _present(
        ("customIntervalSeconds", setting.custom_interval_seconds),
        ("enabled", setting.enabled),
        ("mode", setting.mode.value),
    )


def _atomic_fields(update: AtomicSourceUpdate | None) -> dict[str, JsonValue]:
    """``sourceUpdate`` and ``desiredSyncPolicy``, which KnowledgeFS applies together with the import."""
    if update is None:
        return {}
    source = update.source
    return {
        "sourceUpdate": _present(
            ("expectedVersion", source.expected_version),
            ("metadata", _json_object(source.metadata)),
            ("name", source.name),
            ("providerParameters", _json_object(source.provider_parameters)),
            ("status", None if source.status is None else source.status.value),
            ("uri", source.uri),
        ),
        "desiredSyncPolicy": _sync_policy_body(update.sync_policy),
    }


def _online_document_item(item: OnlineDocumentItem) -> dict[str, JsonValue]:
    return _present(
        ("etag", item.etag),
        ("lastEditedTime", item.last_edited_time),
        ("name", item.name),
        ("pageId", item.page_id),
        ("providerItemId", item.provider_item_id),
        ("type", item.type),
        ("workspaceId", item.workspace_id),
    )


def _online_drive_item(item: OnlineDriveItem) -> dict[str, JsonValue]:
    return _present(
        ("bucket", item.bucket),
        ("etag", item.etag),
        ("id", item.id),
        ("mimeType", item.mime_type),
        ("name", item.name),
        ("providerItemId", item.provider_item_id),
    )


def _provider_items_body(items: ProviderItemsImport) -> dict[str, JsonValue]:
    match items:
        case OnlineDocumentImport():
            return {
                **_atomic_fields(items.atomic_update),
                "items": [_online_document_item(item) for item in items.items],
                "kind": "online-document-import",
            }
        case OnlineDriveImport():
            return {
                **_atomic_fields(items.atomic_update),
                "items": [_online_drive_item(item) for item in items.items],
                "kind": "online-drive-import",
            }


class RemoteSourceImportsGateway:
    """Request bodies keep the field order clients and KnowledgeFS have always seen, without unset fields."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def preview_crawl(self, *, grant: SpaceGrant, source_id: str, idempotency_key: str) -> SourceWorkflow:
        reply = self._remote.json(
            grant=grant, path_parameters=_source_path(source_id), headers=_idempotency(idempotency_key)
        )
        return read_source_workflow(reply)

    def import_website_crawl(
        self, *, grant: SpaceGrant, source_id: str, crawl: WebsiteCrawlImport, idempotency_key: str
    ) -> SourceWorkflow:
        pages: list[JsonValue] | None = (
            None
            if crawl.pages is None
            else [
                _present(
                    ("content", page.content),
                    ("description", page.description),
                    ("sourceUrl", page.source_url),
                    ("title", page.title),
                )
                for page in crawl.pages
            ]
        )
        body = {
            **_atomic_fields(crawl.atomic_update),
            **_present(
                ("sourceUrls", list(crawl.source_urls)),
                ("pages", pages),
                ("replaceExistingSelection", crawl.replace_existing_selection),
            ),
        }
        reply = self._remote.json(
            grant=grant, path_parameters=_source_path(source_id), payload=body, headers=_idempotency(idempotency_key)
        )
        return read_source_workflow(reply)

    def import_provider_items(
        self, *, grant: SpaceGrant, source_id: str, items: ProviderItemsImport, idempotency_key: str
    ) -> SourceWorkflow:
        reply = self._remote.json(
            grant=grant,
            path_parameters=_source_path(source_id),
            payload=_provider_items_body(items),
            headers=_idempotency(idempotency_key),
        )
        return read_source_workflow(reply)

    def get_workflow(self, *, grant: SpaceGrant, run_id: str) -> SourceWorkflow:
        return read_source_workflow(self._remote.json(grant=grant, path_parameters=_run_path(run_id)))

    def cancel_workflow(self, *, grant: SpaceGrant, run_id: str, reason: str | None) -> SourceWorkflow:
        reply = self._remote.json(grant=grant, path_parameters=_run_path(run_id), payload=_present(("reason", reason)))
        return read_source_workflow(reply)

    def retry_workflow(self, *, grant: SpaceGrant, run_id: str) -> SourceWorkflow:
        with _refusals({HTTPStatus.CONFLICT: SourceRunConflictError}):
            reply = self._remote.json(grant=grant, path_parameters=_run_path(run_id))
        return read_source_workflow(reply)

    def list_preview_pages(self, *, grant: SpaceGrant, run_id: str, cursor: str | None, limit: int) -> PreviewPagePage:
        query = (("limit", str(limit)),) + ((("cursor", cursor),) if cursor else ())
        reply = self._remote.json(grant=grant, path_parameters=_run_path(run_id), query=query)
        return _read(_PreviewPagePageReply, _PREVIEW_PAGE_PAGE, reply)

    def select_preview_pages(
        self, *, grant: SpaceGrant, run_id: str, page_ids: tuple[str, ...], idempotency_key: str
    ) -> SourceWorkflow:
        reply = self._remote.json(
            grant=grant,
            path_parameters=_run_path(run_id),
            payload={"pageIds": list(page_ids)},
            headers=_idempotency(idempotency_key),
        )
        return read_source_workflow(reply)

    def list_pages(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        cursor: str | None,
        limit: int,
        parent_id: str | None,
        tree_view: bool,
    ) -> SourcePages:
        query = (
            (("limit", str(limit)),)
            + ((("cursor", cursor),) if cursor else ())
            + ((("parentId", parent_id),) if parent_id else ())
            + ((("view", _TREE_VIEW),) if tree_view else ())
        )
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), query=query)
        return _read(_SourcePagesReply, _SOURCE_PAGES, reply)

    def import_pages(
        self, *, grant: SpaceGrant, source_id: str, pages: tuple[SourcePageSelection, ...]
    ) -> ImportOutcome:
        body: dict[str, JsonValue] = {
            "pages": [
                _present(
                    ("lastEditedTime", page.last_edited_time),
                    ("name", page.name),
                    ("pageId", page.page_id),
                    ("type", page.type),
                    ("workspaceId", page.workspace_id),
                )
                for page in pages
            ]
        }
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
        return _read(_ImportOutcomeReply, _IMPORT_OUTCOME, reply)

    def list_files(self, *, grant: SpaceGrant, source_id: str, file_filter: SourceFileFilter) -> SourceFiles:
        max_keys = None if file_filter.max_keys is None else str(file_filter.max_keys)
        given = (
            ("bucket", file_filter.bucket),
            ("continuationToken", file_filter.continuation_token),
            ("maxKeys", max_keys),
            ("prefix", file_filter.prefix),
        )
        query = tuple((name, value) for name, value in given if value is not None)
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), query=query)
        return _read(_SourceFilesReply, _SOURCE_FILES, reply)

    def import_files(
        self, *, grant: SpaceGrant, source_id: str, files: tuple[SourceFileSelection, ...]
    ) -> ImportOutcome:
        body: dict[str, JsonValue] = {
            "files": [
                _present(("bucket", file.bucket), ("id", file.id), ("mimeType", file.mime_type), ("name", file.name))
                for file in files
            ]
        }
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
        return _read(_ImportOutcomeReply, _IMPORT_OUTCOME, reply)

    def read_import_state(self, *, grant: SpaceGrant, source_id: str) -> SourceImportState:
        return _import_state(read_source(self._remote.json(grant=grant, path_parameters=_source_path(source_id))))

    def write_import_state(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        expected_version: int,
        change: ImportStateChange,
        status: KnowledgeFSSourceStatus,
    ) -> SourceImportState:
        body = _present(
            ("expectedVersion", expected_version),
            ("metadata", _json_object(metadata_change(change))),
            ("status", status.value),
        )
        with _refusals({HTTPStatus.CONFLICT: SourceStateConflictError}):
            reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
        return _import_state(read_source(reply))

    def find_sync_policy_revision(self, *, grant: SpaceGrant, source_id: str) -> int | None:
        try:
            reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        except KnowledgeFSProductResourceNotFoundError:
            return None
        return read_sync_policy(reply).revision

    def replace_sync_policy(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        setting: SyncPolicySetting,
        expected_revision: int,
        expected_source_version: int,
    ) -> None:
        body = {
            **_sync_policy_body(setting),
            "expectedRevision": expected_revision,
            "expectedSourceVersion": expected_source_version,
        }
        with _refusals({HTTPStatus.CONFLICT: SyncPolicyConflictError, HTTPStatus.BAD_REQUEST: SyncPolicyRefusedError}):
            reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
        read_sync_policy(reply)


class CeleryImportFinisher:
    """Schedules ``finalize_source_import``, which retries until the run ends."""

    def finish_later(
        self, *, workspace_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
    ) -> None:
        # Imported on use: the task module builds the import use cases through the composition root.
        from tasks.knowledge_fs_source_import_tasks import finalize_source_import

        finalize_source_import.delay(
            tenant_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            workflow_id=workflow_id,
        )


@contextmanager
def _refusals(named: Mapping[int, type[SourceImportRefusalError]]) -> Generator[None]:
    """Name the KnowledgeFS refusals the import use cases recover from; any other refusal passes unchanged."""
    try:
        yield
    except KnowledgeFSProductRequestRejectedError as error:
        refusal = named.get(error.status_code)
        if refusal is None:
            raise
        raise refusal(error) from error
