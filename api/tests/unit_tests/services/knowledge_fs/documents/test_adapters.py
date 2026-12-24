"""Documents adapters: the requests sent to KnowledgeFS, the replies read, and the stored files."""

import json
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from typing import override

import pytest
from pydantic import JsonValue, ValidationError

from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.contracts import (
    DocumentAvailabilityChange,
    DocumentDeletionRequest,
    DocumentReindexTarget,
    DownloadableFile,
    KnowledgeFSBackgroundTaskKind,
    KnowledgeFSBackgroundTaskOperation,
    KnowledgeFSDeletionRunState,
    KnowledgeFSDeletionTargetType,
    KnowledgeFSDocumentDisplayStatus,
    KnowledgeFSMetadataFieldType,
)
from services.knowledge_fs.documents.errors import (
    DocumentArchiveTooLargeError,
    DocumentFileNotFoundError,
    DocumentFileStorageUnavailableError,
)
from services.knowledge_fs.download_service import (
    KnowledgeFSDocumentDownloadDescriptor,
    KnowledgeFSDownloadObjectNotFoundError,
    KnowledgeFSDownloadService,
    KnowledgeFSDownloadTooLargeError,
    KnowledgeFSDownloadUnavailableError,
)
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import space_grant
from tests.unit_tests.controllers.console.knowledge_fs.documents_cases import (
    ASSET,
    AVAILABILITY_REPLY,
    BULK_DELETION,
    BULK_JOB_REPLY,
    COMPILATION_JOB,
    DELETION_ACCEPTED,
    DELETION_JOB,
    LOGICAL,
    LOGICAL_PAGE,
    METADATA_FIELD_REPLY,
    REINDEX_REPLY,
    REVISION,
    TASK,
)

SPACE = "/knowledge-spaces/ks-1"
Call = Callable[[RemoteDocumentsGateway], object]


def _gateway(reply: JsonValue) -> tuple[RemoteDocumentsGateway, RecordingRemote]:
    remote = RecordingRemote(reply=reply)
    return RemoteDocumentsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)), remote


def _grant(operation: KnowledgeFSOperation) -> SpaceGrant:
    return space_grant(operation)


_DELETIONS = (
    DocumentDeletionRequest(document_id="doc-1", expected_revision=0),
    DocumentDeletionRequest(document_id="doc-2", expected_revision=3),
)

# Each operation: the call, the reply KnowledgeFS sends, then method, path, query, payload and headers.
_REQUESTS: dict[str, tuple[Call, JsonValue, str, str, list[list[str]], JsonValue, list[list[str]]]] = {
    "list_logical_documents": (
        lambda gateway: gateway.list_logical_documents(
            grant=_grant(KnowledgeFSOperation.LIST_LOGICAL_DOCUMENTS),
            cursor="c-1",
            limit=25,
            query="late report",
            status=KnowledgeFSDocumentDisplayStatus.PROCESSING,
        ),
        LOGICAL_PAGE,
        "GET",
        f"{SPACE}/logical-documents",
        [["cursor", "c-1"], ["limit", "25"], ["query", "late report"], ["status", "processing"]],
        None,
        [],
    ),
    "list_documents": (
        lambda gateway: gateway.list_documents(grant=_grant(KnowledgeFSOperation.LIST_DOCUMENTS), cursor="c-1"),
        {"data": [ASSET], "nextCursor": "c-2"},
        "GET",
        f"{SPACE}/documents",
        [["cursor", "c-1"]],
        None,
        [],
    ),
    "get_logical_document": (
        lambda gateway: gateway.get_logical_document(
            grant=_grant(KnowledgeFSOperation.GET_LOGICAL_DOCUMENT), document_id="doc-1"
        ),
        LOGICAL,
        "GET",
        f"{SPACE}/logical-documents/doc-1",
        [],
        None,
        [],
    ),
    "update_logical_document_availability": (
        lambda gateway: gateway.update_logical_document_availability(
            grant=_grant(KnowledgeFSOperation.UPDATE_LOGICAL_DOCUMENT_AVAILABILITY),
            document_id="doc-1",
            enabled=False,
            expected_row_version=4,
        ),
        LOGICAL,
        "PATCH",
        f"{SPACE}/logical-documents/doc-1/availability",
        [],
        {"enabled": False, "expectedRowVersion": 4},
        [],
    ),
    "bulk_update_logical_document_availability": (
        lambda gateway: gateway.bulk_update_logical_document_availability(
            grant=_grant(KnowledgeFSOperation.BULK_UPDATE_LOGICAL_DOCUMENT_AVAILABILITY),
            documents=(DocumentAvailabilityChange(document_id="doc-1", expected_row_version=4),),
            enabled=True,
        ),
        AVAILABILITY_REPLY,
        "PATCH",
        f"{SPACE}/logical-documents/bulk/availability",
        [],
        {"documents": [{"documentId": "doc-1", "expectedRowVersion": 4}], "enabled": True},
        [],
    ),
    "delete_logical_document": (
        lambda gateway: gateway.delete_logical_document(
            grant=_grant(KnowledgeFSOperation.DELETE_LOGICAL_DOCUMENT),
            document_id="doc-1",
            expected_revision=0,
            idempotency_key="delete-once",
        ),
        DELETION_ACCEPTED,
        "DELETE",
        f"{SPACE}/logical-documents/doc-1",
        [],
        {"expectedRevision": 0},
        [["Idempotency-Key", "delete-once"]],
    ),
    "bulk_delete_logical_documents": (
        lambda gateway: gateway.bulk_delete_logical_documents(
            grant=_grant(KnowledgeFSOperation.BULK_DELETE_LOGICAL_DOCUMENTS),
            documents=_DELETIONS,
            idempotency_key="bulk-once",
        ),
        BULK_DELETION,
        "DELETE",
        f"{SPACE}/logical-documents/bulk",
        [],
        {
            "documents": [
                {"expectedRevision": 0, "documentId": "doc-1"},
                {"expectedRevision": 3, "documentId": "doc-2"},
            ]
        },
        [["Idempotency-Key", "bulk-once"]],
    ),
    "get_deletion_job": (
        lambda gateway: gateway.get_deletion_job(
            grant=_grant(KnowledgeFSOperation.GET_DELETION_JOB), job_id="deletion-1"
        ),
        DELETION_JOB,
        "GET",
        "/deletion-jobs/deletion-1",
        [["knowledgeSpaceId", "ks-1"]],
        None,
        [],
    ),
    "get_document": (
        lambda gateway: gateway.get_document(grant=_grant(KnowledgeFSOperation.GET_DOCUMENT), document_id="asset-1"),
        ASSET,
        "GET",
        f"{SPACE}/documents/asset-1",
        [],
        None,
        [],
    ),
    "list_document_revisions": (
        lambda gateway: gateway.list_document_revisions(
            grant=_grant(KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS), document_id="doc-1", limit=1
        ),
        {"data": [REVISION]},
        "GET",
        f"{SPACE}/documents/doc-1/revisions",
        [["limit", "1"]],
        None,
        [],
    ),
    "resolve_document_reference": (
        lambda gateway: gateway.resolve_document_reference(
            grant=_grant(KnowledgeFSOperation.RESOLVE_DOCUMENT_REFERENCE),
            document_asset_id="asset-1",
            document_asset_version=7,
        ),
        {"documentId": "doc-1", "revision": 2},
        "GET",
        f"{SPACE}/document-references/resolve",
        [["documentAssetId", "asset-1"], ["documentAssetVersion", "7"]],
        None,
        [],
    ),
    "update_document_metadata": (
        lambda gateway: gateway.update_document_metadata(
            grant=_grant(KnowledgeFSOperation.UPDATE_DOCUMENT_METADATA),
            document_id="doc-1",
            expected_row_version=4,
            patch={"team": "ops", "due": None},
        ),
        LOGICAL,
        "PATCH",
        f"{SPACE}/documents/doc-1/metadata",
        [],
        {"expectedRowVersion": 4, "patch": {"team": "ops", "due": None}},
        [],
    ),
    "delete_document": (
        lambda gateway: gateway.delete_document(
            grant=_grant(KnowledgeFSOperation.DELETE_DOCUMENT),
            document_id="asset-1",
            expected_revision=2,
            idempotency_key="delete-document-once",
        ),
        DELETION_ACCEPTED,
        "DELETE",
        f"{SPACE}/documents/asset-1",
        [],
        {"expectedRevision": 2},
        [["Idempotency-Key", "delete-document-once"]],
    ),
    "bulk_delete_documents": (
        lambda gateway: gateway.bulk_delete_documents(
            grant=_grant(KnowledgeFSOperation.BULK_DELETE_DOCUMENTS),
            documents=_DELETIONS,
            idempotency_key="bulk-delete-once",
        ),
        BULK_DELETION,
        "DELETE",
        f"{SPACE}/documents/bulk",
        [],
        {
            "documents": [
                {"expectedRevision": 0, "documentId": "doc-1"},
                {"expectedRevision": 3, "documentId": "doc-2"},
            ]
        },
        [["Idempotency-Key", "bulk-delete-once"]],
    ),
    "reindex_documents": (
        lambda gateway: gateway.reindex_documents(
            grant=_grant(KnowledgeFSOperation.REINDEX_DOCUMENTS),
            target=DocumentReindexTarget(all=False, document_ids=("doc-1", "doc-2")),
        ),
        REINDEX_REPLY,
        "POST",
        f"{SPACE}/documents/bulk/reindex",
        [],
        {"all": False, "documentIds": ["doc-1", "doc-2"]},
        [],
    ),
    "list_metadata_fields": (
        lambda gateway: gateway.list_metadata_fields(
            grant=_grant(KnowledgeFSOperation.LIST_METADATA_FIELDS), cursor="field-cursor", limit=25
        ),
        {"data": [METADATA_FIELD_REPLY]},
        "GET",
        f"{SPACE}/metadata-fields",
        [["cursor", "field-cursor"], ["limit", "25"]],
        None,
        [],
    ),
    "create_metadata_field": (
        lambda gateway: gateway.create_metadata_field(
            grant=_grant(KnowledgeFSOperation.CREATE_METADATA_FIELD),
            name="category",
            field_type=KnowledgeFSMetadataFieldType.STRING,
        ),
        METADATA_FIELD_REPLY,
        "POST",
        f"{SPACE}/metadata-fields",
        [],
        {"name": "category", "type": "string"},
        [],
    ),
    "update_metadata_field": (
        lambda gateway: gateway.update_metadata_field(
            grant=_grant(KnowledgeFSOperation.UPDATE_METADATA_FIELD),
            field_id="field-1",
            expected_row_version=3,
            name="topic",
        ),
        METADATA_FIELD_REPLY,
        "PATCH",
        f"{SPACE}/metadata-fields/field-1",
        [],
        {"expectedRowVersion": 3, "name": "topic"},
        [],
    ),
    "delete_metadata_field": (
        lambda gateway: gateway.delete_metadata_field(
            grant=_grant(KnowledgeFSOperation.DELETE_METADATA_FIELD), field_id="field-1", expected_row_version=4
        ),
        {"deleted": True},
        "DELETE",
        f"{SPACE}/metadata-fields/field-1",
        [["expectedRowVersion", "4"]],
        None,
        [],
    ),
    "get_compilation_job": (
        lambda gateway: gateway.get_compilation_job(
            grant=_grant(KnowledgeFSOperation.GET_COMPILATION_JOB), job_id="job-1"
        ),
        COMPILATION_JOB,
        "GET",
        "/jobs/job-1",
        [["knowledgeSpaceId", "ks-1"]],
        None,
        [],
    ),
    "cancel_compilation_job": (
        lambda gateway: gateway.cancel_compilation_job(
            grant=_grant(KnowledgeFSOperation.CANCEL_COMPILATION_JOB), job_id="job-1"
        ),
        COMPILATION_JOB,
        "DELETE",
        "/jobs/job-1",
        [["knowledgeSpaceId", "ks-1"]],
        None,
        [],
    ),
    "retry_compilation_job": (
        lambda gateway: gateway.retry_compilation_job(
            grant=_grant(KnowledgeFSOperation.RETRY_COMPILATION_JOB), job_id="job-1"
        ),
        COMPILATION_JOB,
        "POST",
        "/jobs/job-1/retry",
        [["knowledgeSpaceId", "ks-1"]],
        None,
        [],
    ),
    "get_bulk_job": (
        lambda gateway: gateway.get_bulk_job(grant=_grant(KnowledgeFSOperation.GET_BULK_JOB), job_id="bulk-1"),
        BULK_JOB_REPLY,
        "GET",
        "/bulk-jobs/bulk-1",
        [["knowledgeSpaceId", "ks-1"]],
        None,
        [],
    ),
    "list_background_tasks": (
        lambda gateway: gateway.list_background_tasks(
            grant=_grant(KnowledgeFSOperation.LIST_BACKGROUND_TASKS), cursor="c-1", limit=25, task_ids="t-1,t-2"
        ),
        {"data": [TASK]},
        "GET",
        f"{SPACE}/background-tasks",
        [["limit", "25"], ["cursor", "c-1"], ["taskIds", "t-1,t-2"]],
        None,
        [],
    ),
    "cancel_background_task": (
        lambda gateway: gateway.cancel_background_task(
            grant=_grant(KnowledgeFSOperation.CANCEL_BACKGROUND_TASK),
            task_kind=KnowledgeFSBackgroundTaskKind.SOURCE,
            task_id="task-1",
        ),
        TASK,
        "POST",
        f"{SPACE}/background-tasks/source/task-1/cancel",
        [],
        None,
        [],
    ),
    "retry_background_task": (
        lambda gateway: gateway.retry_background_task(
            grant=_grant(KnowledgeFSOperation.RETRY_BACKGROUND_TASK),
            task_kind=KnowledgeFSBackgroundTaskKind.DOCUMENT_BULK,
            task_id="task-1",
        ),
        TASK,
        "POST",
        f"{SPACE}/background-tasks/document_bulk/task-1/retry",
        [],
        None,
        [],
    ),
}


@pytest.mark.parametrize("name", list(_REQUESTS))
def test_each_operation_sends_one_request_bound_to_the_granted_knowledge_base(name: str) -> None:
    call, reply, method, path, query, payload, headers = _REQUESTS[name]
    gateway, remote = _gateway(reply)

    call(gateway)

    assert remote.requests == [
        {
            "operation_id": str(KnowledgeFSOperation[name.upper()]),
            "method": method,
            "path": path,
            "namespace_id": "ws-1",
            "knowledge_space_id": "ks-1",
            "capability_token": "capability-token",
            "trace_id": "trace-1",
            "payload": payload,
            "query": query,
            "headers": headers,
        }
    ]


@pytest.mark.parametrize(
    "name", ["bulk_update_logical_document_availability", "bulk_delete_documents", "reindex_documents"]
)
def test_request_bodies_keep_the_key_order_knowledge_fs_receives(name: str) -> None:
    call, reply, *_ = _REQUESTS[name]
    gateway, remote = _gateway(reply)
    call(gateway)

    # The serialized text shows the key order as well as the values.
    assert json.dumps(remote.requests[0]["payload"]) == json.dumps(_REQUESTS[name][5])


def test_unset_filters_and_empty_task_values_are_left_out_of_the_query() -> None:
    gateway, remote = _gateway({"data": []})

    gateway.list_logical_documents(
        grant=_grant(KnowledgeFSOperation.LIST_LOGICAL_DOCUMENTS), cursor=None, limit=50, query=None, status=None
    )
    gateway.list_background_tasks(
        grant=_grant(KnowledgeFSOperation.LIST_BACKGROUND_TASKS), cursor="", limit=100, task_ids=""
    )
    gateway.list_documents(grant=_grant(KnowledgeFSOperation.LIST_DOCUMENTS), cursor="")

    assert [request["query"] for request in remote.requests] == [[["limit", "50"]], [["limit", "100"]], []]


def test_a_document_page_reads_its_files_and_next_cursor() -> None:
    gateway, _ = _gateway({"data": [ASSET], "next_cursor": "c-2", "nextCursor": "c-3"})

    page = gateway.list_documents(grant=_grant(KnowledgeFSOperation.LIST_DOCUMENTS), cursor=None)

    assert ([document.id for document in page.data], page.next_cursor) == (["asset-1"], "c-2")


@pytest.mark.parametrize(
    ("target", "body"),
    [
        (DocumentReindexTarget(all=True, document_ids=None), {"all": True}),
        (DocumentReindexTarget(all=None, document_ids=("doc-1",)), {"documentIds": ["doc-1"]}),
        (DocumentReindexTarget(all=None, document_ids=None), {}),
    ],
)
def test_reindex_sends_only_the_parts_of_the_target_that_were_given(
    target: DocumentReindexTarget, body: JsonValue
) -> None:
    gateway, remote = _gateway(REINDEX_REPLY)

    gateway.reindex_documents(grant=_grant(KnowledgeFSOperation.REINDEX_DOCUMENTS), target=target)

    assert remote.requests[0]["payload"] == body


def test_a_deletion_receipt_is_read_with_its_target_and_state() -> None:
    gateway, _ = _gateway(DELETION_JOB)

    receipt = gateway.get_deletion_job(grant=_grant(KnowledgeFSOperation.GET_DELETION_JOB), job_id="deletion-1")

    assert (receipt.id, receipt.target_id) == ("deletion-1", "ldoc-1")
    assert receipt.target_type is KnowledgeFSDeletionTargetType.LOGICAL_DOCUMENT
    assert receipt.run_state is KnowledgeFSDeletionRunState.QUEUED


def test_a_background_task_page_reads_the_operation_as_its_enum() -> None:
    gateway, _ = _gateway({"data": [TASK], "nextCursor": "next"})

    page = gateway.list_background_tasks(
        grant=_grant(KnowledgeFSOperation.LIST_BACKGROUND_TASKS), cursor=None, limit=100, task_ids=None
    )

    (task,) = page.data
    assert isinstance(task.operation, KnowledgeFSBackgroundTaskOperation)
    assert page.next_cursor == "next"


def test_metadata_patch_values_must_be_json() -> None:
    gateway, remote = _gateway(LOGICAL)

    with pytest.raises(ValidationError):
        gateway.update_document_metadata(
            grant=_grant(KnowledgeFSOperation.UPDATE_DOCUMENT_METADATA),
            document_id="doc-1",
            expected_row_version=1,
            patch={"due": object()},
        )

    assert remote.requests == []


def test_an_unreadable_reply_is_a_named_error() -> None:
    gateway, _ = _gateway({"id": 1})

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.get_logical_document(grant=_grant(KnowledgeFSOperation.GET_LOGICAL_DOCUMENT), document_id="doc-1")


_FILE = DownloadableFile(
    document_id="doc-1",
    filename="refunds.pdf",
    mime_type="application/pdf",
    object_key="ws-1/spaces/ks-1/documents/refunds.pdf",
    sha256="a" * 64,
    size_bytes=4,
)


class _Downloads(KnowledgeFSDownloadService):
    """Download service whose reads fail with ``error`` when it is set, and serve ``body`` otherwise."""

    def __init__(self, *, error: Exception | None = None, body: bytes = b"body") -> None:
        self._error = error
        self._body = body
        self.opened: list[str] = []

    @override
    def load_stream(self, descriptor: KnowledgeFSDocumentDownloadDescriptor) -> Generator[bytes]:
        self.opened.append(descriptor.object_key)
        if self._error is not None:
            raise self._error
        return self._chunks()

    def _chunks(self) -> Generator[bytes]:
        yield self._body

    @override
    @contextmanager
    def build_zip_tempfile(self, descriptors: Sequence[KnowledgeFSDocumentDownloadDescriptor]) -> Generator[str]:
        self.opened.extend(descriptor.object_key for descriptor in descriptors)
        if self._error is not None:
            raise self._error
        yield "/tmp/archive.zip"


def test_a_file_is_opened_by_its_stored_key() -> None:
    downloads = _Downloads()

    body = b"".join(StorageDocumentFileStore(downloads=downloads).open(_FILE))

    assert body == b"body"
    assert downloads.opened == [_FILE.object_key]


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (KnowledgeFSDownloadObjectNotFoundError("doc-1"), DocumentFileNotFoundError),
        (KnowledgeFSDownloadUnavailableError("down"), DocumentFileStorageUnavailableError),
    ],
)
def test_storage_failures_on_open_are_named_errors(failure: Exception, error: type[Exception]) -> None:
    with pytest.raises(error):
        StorageDocumentFileStore(downloads=_Downloads(error=failure)).open(_FILE)


def test_an_archive_is_built_from_every_file() -> None:
    downloads = _Downloads()

    with StorageDocumentFileStore(downloads=downloads).archive((_FILE, _FILE)) as path:
        assert path == "/tmp/archive.zip"

    assert downloads.opened == [_FILE.object_key, _FILE.object_key]


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (KnowledgeFSDownloadTooLargeError("too large"), DocumentArchiveTooLargeError),
        (KnowledgeFSDownloadObjectNotFoundError("doc-1"), DocumentFileNotFoundError),
        (KnowledgeFSDownloadUnavailableError("down"), DocumentFileStorageUnavailableError),
    ],
)
def test_storage_failures_on_archive_are_named_errors(failure: Exception, error: type[Exception]) -> None:
    with pytest.raises(error), StorageDocumentFileStore(downloads=_Downloads(error=failure)).archive((_FILE,)):
        pass
