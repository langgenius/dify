"""Documents use cases: which operation and resource each asks access for, and how a file is downloaded."""

from collections.abc import Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

import pytest
from pydantic import JsonValue

from machinery.context import RequestContext
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.documents.contracts import (
    DocumentAvailabilityChange,
    DocumentDeletionRequest,
    DocumentReindexTarget,
    DownloadableFile,
    KnowledgeFSBackgroundTaskKind,
    KnowledgeFSMetadataFieldType,
)
from services.knowledge_fs.documents.errors import LogicalDocumentNotDownloadableError
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess
from tests.unit_tests.controllers.console.knowledge_fs.documents_cases import (
    ASSET,
    AVAILABILITY_REPLY,
    BULK_DELETION,
    BULK_JOB_REPLY,
    COMPILATION_JOB,
    DELETION_ACCEPTED,
    DELETION_JOB,
    FAILED_REVISION,
    LOGICAL,
    LOGICAL_FAILED,
    LOGICAL_PAGE,
    METADATA_FIELD_REPLY,
    REINDEX_REPLY,
    REVISION,
    TASK,
)

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "control-1"


@dataclass
class _Files:
    """A file store that opens and archives nothing; records which files were asked for."""

    opened: list[DownloadableFile] = field(default_factory=list)
    archived: list[tuple[DownloadableFile, ...]] = field(default_factory=list)

    def open(self, file: DownloadableFile) -> Iterator[bytes]:
        self.opened.append(file)
        return iter([b"body"])

    def archive(self, files: tuple[DownloadableFile, ...]) -> AbstractContextManager[str]:
        self.archived.append(files)
        return self._archive()

    @contextmanager
    def _archive(self) -> Generator[str]:
        yield "/tmp/archive.zip"


@dataclass
class _World:
    service: DocumentsService
    access: RecordingSpaceAccess
    remote: RecordingRemote
    files: _Files


def _world(*replies: JsonValue) -> _World:
    access = RecordingSpaceAccess()
    remote = RecordingRemote(replies=list(replies))
    files = _Files()
    gateway = RemoteDocumentsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote))
    return _World(DocumentsService(space_access=access, gateway=gateway, files=files), access, remote, files)


Use = Callable[[DocumentsService], object]
_DELETIONS = (DocumentDeletionRequest(document_id="doc-1", expected_revision=0),)

# Each use case: the call, the reply KnowledgeFS sends, the operation asked for and the resource it names.
_USE_CASES: dict[str, tuple[Use, JsonValue, KnowledgeFSOperation, str | None]] = {
    "list_logical_documents": (
        lambda service: service.list_logical_documents(
            context=CONTEXT, control_space_id=SPACE, cursor=None, limit=50, query=None, status=None
        ),
        LOGICAL_PAGE,
        KnowledgeFSOperation.LIST_LOGICAL_DOCUMENTS,
        None,
    ),
    "get_logical_document": (
        lambda service: service.get_logical_document(context=CONTEXT, control_space_id=SPACE, document_id="doc-1"),
        LOGICAL,
        KnowledgeFSOperation.GET_LOGICAL_DOCUMENT,
        "doc-1",
    ),
    "update_logical_document_availability": (
        lambda service: service.update_logical_document_availability(
            context=CONTEXT, control_space_id=SPACE, document_id="doc-1", enabled=True, expected_row_version=1
        ),
        LOGICAL,
        KnowledgeFSOperation.UPDATE_LOGICAL_DOCUMENT_AVAILABILITY,
        "doc-1",
    ),
    "bulk_update_logical_document_availability": (
        lambda service: service.bulk_update_logical_document_availability(
            context=CONTEXT,
            control_space_id=SPACE,
            documents=(DocumentAvailabilityChange(document_id="doc-1", expected_row_version=1),),
            enabled=False,
        ),
        AVAILABILITY_REPLY,
        KnowledgeFSOperation.BULK_UPDATE_LOGICAL_DOCUMENT_AVAILABILITY,
        None,
    ),
    "delete_logical_document": (
        lambda service: service.delete_logical_document(
            context=CONTEXT, control_space_id=SPACE, document_id="doc-1", expected_revision=0, idempotency_key="k"
        ),
        DELETION_ACCEPTED,
        KnowledgeFSOperation.DELETE_LOGICAL_DOCUMENT,
        "doc-1",
    ),
    "bulk_delete_logical_documents": (
        lambda service: service.bulk_delete_logical_documents(
            context=CONTEXT, control_space_id=SPACE, documents=_DELETIONS, idempotency_key="k"
        ),
        BULK_DELETION,
        KnowledgeFSOperation.BULK_DELETE_LOGICAL_DOCUMENTS,
        None,
    ),
    "get_deletion_job": (
        lambda service: service.get_deletion_job(context=CONTEXT, control_space_id=SPACE, job_id="deletion-1"),
        DELETION_JOB,
        KnowledgeFSOperation.GET_DELETION_JOB,
        "deletion-1",
    ),
    "list_documents": (
        lambda service: service.list_documents(context=CONTEXT, control_space_id=SPACE, cursor=None),
        {"data": [ASSET]},
        KnowledgeFSOperation.LIST_DOCUMENTS,
        None,
    ),
    "get_document": (
        lambda service: service.get_document(context=CONTEXT, control_space_id=SPACE, document_id="asset-1"),
        ASSET,
        KnowledgeFSOperation.GET_DOCUMENT,
        "asset-1",
    ),
    "resolve_document_reference": (
        lambda service: service.resolve_document_reference(
            context=CONTEXT, control_space_id=SPACE, document_asset_id="asset-1", document_asset_version=1
        ),
        {"documentId": "doc-1", "revision": 2},
        KnowledgeFSOperation.RESOLVE_DOCUMENT_REFERENCE,
        None,
    ),
    "update_document_metadata": (
        lambda service: service.update_document_metadata(
            context=CONTEXT, control_space_id=SPACE, document_id="doc-1", expected_row_version=1, patch={}
        ),
        LOGICAL,
        KnowledgeFSOperation.UPDATE_DOCUMENT_METADATA,
        "doc-1",
    ),
    "delete_document": (
        lambda service: service.delete_document(
            context=CONTEXT, control_space_id=SPACE, document_id="asset-1", expected_revision=1, idempotency_key="k"
        ),
        DELETION_ACCEPTED,
        KnowledgeFSOperation.DELETE_DOCUMENT,
        "asset-1",
    ),
    "bulk_delete_documents": (
        lambda service: service.bulk_delete_documents(
            context=CONTEXT, control_space_id=SPACE, documents=_DELETIONS, idempotency_key="k"
        ),
        BULK_DELETION,
        KnowledgeFSOperation.BULK_DELETE_DOCUMENTS,
        None,
    ),
    "reindex_documents": (
        lambda service: service.reindex_documents(
            context=CONTEXT, control_space_id=SPACE, target=DocumentReindexTarget(all=True, document_ids=None)
        ),
        REINDEX_REPLY,
        KnowledgeFSOperation.REINDEX_DOCUMENTS,
        None,
    ),
    "list_metadata_fields": (
        lambda service: service.list_metadata_fields(context=CONTEXT, control_space_id=SPACE, cursor=None, limit=100),
        {"data": [METADATA_FIELD_REPLY]},
        KnowledgeFSOperation.LIST_METADATA_FIELDS,
        None,
    ),
    "create_metadata_field": (
        lambda service: service.create_metadata_field(
            context=CONTEXT, control_space_id=SPACE, name="team", field_type=KnowledgeFSMetadataFieldType.STRING
        ),
        METADATA_FIELD_REPLY,
        KnowledgeFSOperation.CREATE_METADATA_FIELD,
        None,
    ),
    "update_metadata_field": (
        lambda service: service.update_metadata_field(
            context=CONTEXT, control_space_id=SPACE, field_id="field-1", expected_row_version=1, name="topic"
        ),
        METADATA_FIELD_REPLY,
        KnowledgeFSOperation.UPDATE_METADATA_FIELD,
        None,
    ),
    "delete_metadata_field": (
        lambda service: service.delete_metadata_field(
            context=CONTEXT, control_space_id=SPACE, field_id="field-1", expected_row_version=1
        ),
        {"deleted": True},
        KnowledgeFSOperation.DELETE_METADATA_FIELD,
        None,
    ),
    "get_compilation_job": (
        lambda service: service.get_compilation_job(context=CONTEXT, control_space_id=SPACE, job_id="job-1"),
        COMPILATION_JOB,
        KnowledgeFSOperation.GET_COMPILATION_JOB,
        "job-1",
    ),
    "cancel_compilation_job": (
        lambda service: service.cancel_compilation_job(context=CONTEXT, control_space_id=SPACE, job_id="job-1"),
        COMPILATION_JOB,
        KnowledgeFSOperation.CANCEL_COMPILATION_JOB,
        "job-1",
    ),
    "retry_compilation_job": (
        lambda service: service.retry_compilation_job(context=CONTEXT, control_space_id=SPACE, job_id="job-1"),
        COMPILATION_JOB,
        KnowledgeFSOperation.RETRY_COMPILATION_JOB,
        "job-1",
    ),
    "get_bulk_job": (
        lambda service: service.get_bulk_job(context=CONTEXT, control_space_id=SPACE, job_id="bulk-1"),
        BULK_JOB_REPLY,
        KnowledgeFSOperation.GET_BULK_JOB,
        "bulk-1",
    ),
    "list_background_tasks": (
        lambda service: service.list_background_tasks(
            context=CONTEXT, control_space_id=SPACE, cursor=None, limit=50, task_ids=None
        ),
        {"data": [TASK]},
        KnowledgeFSOperation.LIST_BACKGROUND_TASKS,
        None,
    ),
    "cancel_background_task": (
        lambda service: service.cancel_background_task(
            context=CONTEXT, control_space_id=SPACE, task_kind=KnowledgeFSBackgroundTaskKind.DOCUMENT, task_id="t-1"
        ),
        TASK,
        KnowledgeFSOperation.CANCEL_BACKGROUND_TASK,
        "t-1",
    ),
    "retry_background_task": (
        lambda service: service.retry_background_task(
            context=CONTEXT, control_space_id=SPACE, task_kind=KnowledgeFSBackgroundTaskKind.SOURCE, task_id="t-1"
        ),
        TASK,
        KnowledgeFSOperation.RETRY_BACKGROUND_TASK,
        "t-1",
    ),
}


@pytest.mark.parametrize("name", list(_USE_CASES))
def test_each_use_case_asks_access_for_its_operation_then_forwards_it(name: str) -> None:
    use, reply, operation, resource_id = _USE_CASES[name]
    world = _world(reply)

    use(world.service)

    assert world.access.asked == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "operation": operation,
            "resource_id": resource_id,
        }
    ]
    assert [request["operation_id"] for request in world.remote.requests] == [str(operation)]


@pytest.mark.parametrize("name", list(_USE_CASES))
def test_a_refused_use_case_forwards_nothing(name: str) -> None:
    use, reply, *_ = _USE_CASES[name]
    world = _world(reply)
    world.access.refusal = KnowledgeFSAccessDeniedError("refused")

    with pytest.raises(KnowledgeFSAccessDeniedError):
        use(world.service)

    assert world.remote.requests == []


def _asked(world: _World) -> list[tuple[object, object]]:
    return [(asked["operation"], asked["resource_id"]) for asked in world.access.asked]


def test_a_document_is_downloaded_as_the_asset_of_its_active_revision() -> None:
    world = _world(LOGICAL, {**ASSET, "version": REVISION["documentAssetVersion"]})

    file = world.service.downloadable_file(context=CONTEXT, control_space_id=SPACE, document_id="ldoc-1")

    assert (file.document_id, file.object_key) == (LOGICAL["id"], ASSET["objectKey"])
    assert _asked(world) == [
        (KnowledgeFSOperation.GET_LOGICAL_DOCUMENT, "ldoc-1"),
        (KnowledgeFSOperation.GET_DOCUMENT, REVISION["documentAssetId"]),
    ]


def test_a_failed_document_without_an_active_revision_is_downloaded_as_its_latest_failed_revision() -> None:
    world = _world(LOGICAL_FAILED, {"data": [FAILED_REVISION]}, {**ASSET, "version": REVISION["documentAssetVersion"]})

    file = world.service.downloadable_file(context=CONTEXT, control_space_id=SPACE, document_id="ldoc-1")

    assert file.object_key == ASSET["objectKey"]
    assert _asked(world) == [
        (KnowledgeFSOperation.GET_LOGICAL_DOCUMENT, "ldoc-1"),
        (KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS, "ldoc-1"),
        (KnowledgeFSOperation.GET_DOCUMENT, REVISION["documentAssetId"]),
    ]
    assert world.remote.requests[1]["query"] == [["limit", "1"]]


@pytest.mark.parametrize(
    ("replies", "reached"),
    [
        # A failed document with no revision at all.
        ((LOGICAL_FAILED, {"data": []}), 2),
        # A failed document whose latest revision is still a candidate.
        ((LOGICAL_FAILED, {"data": [{**FAILED_REVISION, "state": "candidate"}]}), 2),
        # A pending document has no active revision yet and is not looked at further.
        ((dict(LOGICAL_FAILED, status="pending"),), 1),
        # The asset moved on to another version than the revision was made from.
        ((LOGICAL, {**ASSET, "version": 99}), 2),
    ],
)
def test_a_document_without_a_downloadable_revision_is_refused(replies: tuple[JsonValue, ...], reached: int) -> None:
    world = _world(*replies)

    with pytest.raises(LogicalDocumentNotDownloadableError):
        world.service.downloadable_file(context=CONTEXT, control_space_id=SPACE, document_id="ldoc-1")

    assert len(world.remote.requests) == reached


def test_opening_a_document_file_reads_the_resolved_file() -> None:
    world = _world(LOGICAL, {**ASSET, "version": REVISION["documentAssetVersion"]})

    opened = world.service.open_logical_document_file(context=CONTEXT, control_space_id=SPACE, document_id="ldoc-1")

    assert b"".join(opened.body) == b"body"
    assert world.files.opened == [opened.file]


def test_an_archive_resolves_every_document_before_any_file_is_read() -> None:
    asset = {**ASSET, "version": REVISION["documentAssetVersion"]}
    world = _world(LOGICAL, asset, LOGICAL, asset)

    with world.service.archive_logical_document_files(
        context=CONTEXT, control_space_id=SPACE, document_ids=("ldoc-1", "ldoc-2")
    ) as path:
        assert path == "/tmp/archive.zip"

    (archived,) = world.files.archived
    assert len(archived) == 2


def test_an_archive_with_one_undownloadable_document_is_not_started() -> None:
    world = _world(LOGICAL, {**ASSET, "version": 99})

    with pytest.raises(LogicalDocumentNotDownloadableError):
        world.service.archive_logical_document_files(context=CONTEXT, control_space_id=SPACE, document_ids=("ldoc-1",))

    assert world.files.archived == []
