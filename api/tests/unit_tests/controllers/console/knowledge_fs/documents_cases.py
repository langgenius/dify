"""The console requests of Documents recorded in ``fixtures/documents_console_baseline.json``.

The table imports nothing of the Documents slice, so the same cases can be replayed against the
commit the slice started from to record the baseline.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from dataclasses import replace

from pydantic import JsonValue

from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from tests.helpers.unit.knowledge_fs_console import (
    FAILURE,
    ISSUER_ERRORS,
    KNOWLEDGE_SPACE_ID,
    REMOTE_ERRORS,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingStorage,
)

SPACE = "11111111-1111-1111-1111-111111111111"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}"
LOGICAL_DOCUMENTS = f"{BASE}/logical-documents"
LOGICAL_DOCUMENT = f"{LOGICAL_DOCUMENTS}/ldoc-1"
LOGICAL_BULK = f"{LOGICAL_DOCUMENTS}/bulk"
DOWNLOAD = f"{LOGICAL_DOCUMENT}/download"
DOWNLOAD_ZIP = f"{LOGICAL_DOCUMENTS}/download-zip"
RESOLVE = f"{BASE}/document-references/resolve"
DOCUMENTS = f"{BASE}/documents"
DOCUMENT = f"{DOCUMENTS}/asset-1"
DOCUMENTS_BULK = f"{DOCUMENTS}/bulk"
REINDEX = f"{DOCUMENTS}/reindex"
METADATA = f"{BASE}/metadata"
METADATA_FIELD = f"{METADATA}/field-1"
JOB = f"{BASE}/jobs/job-1"
JOB_RETRY = f"{JOB}/retry"
BULK_JOB = f"{BASE}/bulk-jobs/bulk-1"
TASKS = f"{BASE}/background-tasks"
TASK_CANCEL = f"{TASKS}/document/task-1/cancel"
TASK_RETRY = f"{TASKS}/document_bulk/task-1/retry"

IDEMPOTENCY = (("Idempotency-Key", "delete-key-1"),)
TASK_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
OTHER_TASK_ID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


def _without(reply: dict[str, JsonValue], *names: str) -> dict[str, JsonValue]:
    return {key: value for key, value in reply.items() if key not in names}


def _key(name: str) -> str:
    return f"{WORKSPACE_ID}/spaces/{KNOWLEDGE_SPACE_ID}/documents/asset-1/assets/{name}"


FILE_KEY = _key("refunds.pdf")
OTHER_FILE_KEY = _key("other.pdf")
MISSING_FILE_KEY = _key("missing.pdf")
FILE_BYTES = b"%PDF refunds policy"
OTHER_FILE_BYTES = b"%PDF other policy"

PUBLIC_FAILURE: dict[str, JsonValue] = {
    **FAILURE,
    "parameters": {"documentCount": 3},
    "stage": "parse.pdf",
    "traceId": "trace:1",
}
REVISION: dict[str, JsonValue] = {
    "activatedAt": "2026-01-02T00:00:00Z",
    "contentHash": "hash-3",
    "createdAt": "2026-01-01T00:00:00Z",
    "documentAssetId": "asset-1",
    "documentAssetVersion": 2,
    "documentId": "ldoc-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "mimeType": "application/pdf",
    "revision": 3,
    "sizeBytes": 19,
    "state": "active",
    "unknown": "dropped",
}
FAILED_REVISION: dict[str, JsonValue] = {**REVISION, "activatedAt": None, "state": "failed"}
SEMANTIC_ENRICHMENT: dict[str, JsonValue] = {
    "errorCode": "E1",
    "errorMessage": "Enrichment stopped",
    "failure": PUBLIC_FAILURE,
    "nodesCompleted": 3,
    "nodesTotal": 9,
    "providerCalls": 4,
    "providerCallsMaximum": 10,
    "state": "running",
    "updatedAt": "2026-01-02T00:00:00Z",
}
TASK_FAILURE: dict[str, JsonValue] = {
    "documentId": "ldoc-2",
    "documentTitle": "Broken.pdf",
    "errorCode": "DOCUMENT_COMPILATION_FAILED",
    "errorMessage": "Parser failed",
    "failure": {**FAILURE, "code": "DOCUMENT_COMPILATION_FAILED", "category": "internal"},
    "jobId": "job-2",
}
TASK: dict[str, JsonValue] = {
    "canCancel": True,
    "canRetry": False,
    "completedAt": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "documentId": "ldoc-1",
    "documentTitle": "Refunds.pdf",
    "documentRevision": 3,
    "errorCode": None,
    "errorMessage": None,
    "failure": PUBLIC_FAILURE,
    "failures": [TASK_FAILURE],
    "id": "task-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "operation": "document_upload",
    "progressCompleted": 1,
    "progressFailed": 0,
    "progressPercent": 50,
    "progressTotal": 2,
    "semanticEnrichment": SEMANTIC_ENRICHMENT,
    "sourceId": None,
    "sourceTitle": None,
    "state": "running",
    "taskKind": "document",
    "updatedAt": "2026-01-01T00:05:00Z",
    "unknown": "dropped",
}
TASK_MINIMAL: dict[str, JsonValue] = {
    "canCancel": False,
    "canRetry": True,
    "createdAt": "2026-01-01T00:00:00Z",
    "id": "task-2",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "operation": "source_sync",
    "progressCompleted": 0,
    "progressFailed": 1,
    "progressPercent": 100,
    "progressTotal": 1,
    "state": "failed",
    "taskKind": "source",
    "updatedAt": "2026-01-01T00:05:00Z",
}
TASK_SNAKE: dict[str, JsonValue] = {
    "can_cancel": False,
    "can_retry": False,
    "completed_at": "2026-01-01T08:00:00+08:00",
    "created_at": "2026-01-01T00:00:00Z",
    "document_id": "ldoc-3",
    "document_revision": 1,
    "failure": {**_without(FAILURE, "retryPolicy"), "retry_policy": "never", "trace_id": "snake"},
    "failures": [],
    "id": "task-3",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "operation": "document_reindex",
    "progress_completed": 2,
    "progress_failed": 0,
    "progress_percent": 0,
    "progress_total": 2,
    "semantic_enrichment": {"nodes_completed": 0, "state": "not_scheduled"},
    "source_id": "source-1",
    "source_title": "Wiki",
    "state": "completed",
    "task_kind": "document_bulk",
    "updated_at": "2026-01-01T00:05:00Z",
}
LOGICAL: dict[str, JsonValue] = {
    "active": REVISION,
    "activeRevision": 3,
    "createdAt": "2026-01-01T00:00:00Z",
    "disabledAt": None,
    "disabledBySubjectId": None,
    "enabled": True,
    "id": "ldoc-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "latestTask": TASK,
    "providerItemId": None,
    "rowVersion": 4,
    "sourceId": None,
    "status": "ready",
    "title": "Refunds.pdf",
    "updatedAt": "2026-01-02T00:00:00.5Z",
    "userMetadata": {"team": "ops", "nested": {"a": [1, None]}},
    "unknown": "dropped",
}
LOGICAL_MINIMAL: dict[str, JsonValue] = {
    "active": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "id": "ldoc-2",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "rowVersion": 0,
    "status": "pending",
    "title": "Draft",
    "updatedAt": "2026-01-02T00:00:00Z",
    "userMetadata": {},
}
LOGICAL_SNAKE: dict[str, JsonValue] = {
    "active": {
        "activated_at": None,
        "content_hash": "h",
        "created_at": "2026-01-01T00:00:00Z",
        "document_asset_id": "asset-9",
        "document_asset_version": 1,
        "document_id": "ldoc-9",
        "knowledge_space_id": KNOWLEDGE_SPACE_ID,
        "mime_type": "text/plain",
        "revision": 1,
        "size_bytes": 0,
        "state": "candidate",
    },
    "active_revision": 1,
    "created_at": "2026-01-01T00:00:00Z",
    "disabled_at": "2026-01-03T00:00:00Z",
    "disabled_by_subject_id": "account-9",
    "enabled": False,
    "id": "ldoc-9",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "latest_task": TASK_SNAKE,
    "provider_item_id": "item-9",
    "row_version": 2,
    "source_id": "source-9",
    "status": "deleting",
    "title": "Snake",
    "updated_at": "2026-01-02T00:00:00Z",
    "user_metadata": {"k": "v"},
}
# Both spellings of one field: the snake_case one counts.
LOGICAL_BOTH_SPELLINGS: dict[str, JsonValue] = {
    **LOGICAL_MINIMAL,
    "row_version": 7,
    "rowVersion": 8,
    "user_metadata": {"snake": True},
    "userMetadata": {"camel": True},
}
LOGICAL_FAILED: dict[str, JsonValue] = {**LOGICAL, "active": None, "activeRevision": None, "status": "failed"}
LOGICAL_PAGE: dict[str, JsonValue] = {"items": [LOGICAL, LOGICAL_MINIMAL, LOGICAL_SNAKE], "nextCursor": "next-1"}
ASSET: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "filename": "Refunds policy (v2).pdf",
    "id": "asset-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "metadata": {"pages": 3},
    "mimeType": "application/pdf",
    "objectKey": FILE_KEY,
    "parserStatus": "parsed",
    "sha256": "a" * 64,
    "sizeBytes": len(FILE_BYTES),
    "sourceId": None,
    "updatedAt": None,
    "version": 2,
    "unknown": "dropped",
}
ASSET_SNAKE: dict[str, JsonValue] = {
    "created_at": "2026-01-01T00:00:00Z",
    "filename": "snake.txt",
    "id": "asset-2",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "metadata": {},
    "mime_type": "text/plain",
    "object_key": OTHER_FILE_KEY,
    "parser_status": "pending",
    "sha256": "b" * 64,
    "size_bytes": len(OTHER_FILE_BYTES),
    "source_id": "source-1",
    "updated_at": "2026-01-02T00:00:00Z",
    "version": 1,
}
DELETION_JOB: dict[str, JsonValue] = {
    "checkpoint": "requested",
    "completedAt": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "error": {"code": "E", "message": "Retrying", "retryable": True},
    "id": "deletion-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "mode": "cascade",
    "progress": {"completedItems": 1, "currentItemKind": "chunk", "totalItems": 4},
    "retryAt": "2026-01-01T00:01:00Z",
    "runState": "queued",
    "targetId": "ldoc-1",
    "targetType": "logical_document",
    "updatedAt": "2026-01-01T00:00:00Z",
    "unknown": "dropped",
}
DELETION_JOB_MINIMAL: dict[str, JsonValue] = {
    "checkpoint": "completed",
    "createdAt": "2026-01-01T00:00:00Z",
    "id": "deletion-2",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "runState": "completed",
    "targetId": "asset-1",
    "targetType": "document",
    "updatedAt": "2026-01-01T00:00:00Z",
}
DELETION_ACCEPTED: dict[str, JsonValue] = {
    "documentTitle": "Refunds.pdf",
    "job": DELETION_JOB,
    "statusUrl": "/deletion-jobs/deletion-1",
}
BULK_DELETION: dict[str, JsonValue] = {
    "batchId": "batch-1",
    "items": [
        {"documentId": "ldoc-1", "documentTitle": "Refunds.pdf", "job": DELETION_JOB, "statusUrl": "/d/1"},
        {"document_id": "ldoc-2", "job": DELETION_JOB_MINIMAL, "status_url": "/d/2"},
    ],
    "results": [
        {"documentId": "ldoc-1", "status": "accepted", "job": DELETION_JOB, "statusUrl": "/d/1"},
        {"documentId": "ldoc-3", "status": "rejected", "error": {"code": "E", "message": "No", "retryable": False}},
        {"documentId": "ldoc-4", "status": "pending"},
    ],
    "statusUrl": "/bulk/1",
    "total": 2,
}
BULK_DELETION_MINIMAL: dict[str, JsonValue] = {
    "items": [{"documentId": "ldoc-1", "job": DELETION_JOB_MINIMAL, "statusUrl": "/d/1"}],
    "total": 1,
}
COMPILATION_JOB: dict[str, JsonValue] = {
    "baseHeadRevision": 2,
    "candidateFingerprint": "fp",
    "candidatePublicationId": "pub-1",
    "completedAt": 1767225600.5,
    "createdAt": 1767225600,
    "documentAssetId": "asset-1",
    "error": None,
    "executionAttempts": 1,
    "failure": PUBLIC_FAILURE,
    "id": "job-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "maxExecutionAttempts": 3,
    "runState": "anything",
    "stage": "parsed",
    "updatedAt": 1767225601.25,
    "version": 1,
    "unknown": "dropped",
}
COMPILATION_JOB_MINIMAL: dict[str, JsonValue] = {
    "created_at": 0,
    "document_asset_id": "asset-1",
    "id": "job-2",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "stage": "canceled",
    "updated_at": 1,
    "version": 2,
}
BULK_JOB_FAILURE_PLAIN: dict[str, JsonValue] = {"document_id": "ldoc-3", "error_code": "E", "error_message": "M"}
BULK_JOB_REPLY: dict[str, JsonValue] = {
    "canceledItems": 0,
    "completedItems": 1,
    "createdAt": "2026-01-01T00:00:00Z",
    "failedItemIds": ["ldoc-2"],
    "failedItems": 1,
    "failures": [
        {
            "documentId": "ldoc-2",
            "documentTitle": None,
            "errorCode": "DOCUMENT_COMPILATION_FAILED",
            "errorMessage": "Parser failed",
            "failure": PUBLIC_FAILURE,
            "jobId": "job-2",
        },
        BULK_JOB_FAILURE_PLAIN,
    ],
    "id": "bulk-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "status": "running",
    "totalItems": 2,
    "type": "document_reindex",
    "updatedAt": "2026-01-01T00:01:00Z",
}
METADATA_FIELD_REPLY: dict[str, JsonValue] = {
    "count": 3,
    "createdAt": "2026-01-01T00:00:00Z",
    "id": "field-1",
    "name": "team",
    "rowVersion": 2,
    "type": "string",
    "updatedAt": "2026-01-02T00:00:00Z",
    "unknown": "dropped",
}
METADATA_FIELD_SNAKE: dict[str, JsonValue] = {
    "count": 0,
    "created_at": "2026-01-01T00:00:00Z",
    "id": "field-2",
    "name": "due",
    "row_version": 0,
    "type": "time",
    "updated_at": "2026-01-02T00:00:00Z",
}
REINDEX_REPLY: dict[str, JsonValue] = {
    "bulkJobId": "bulk-1",
    "items": [
        {
            "asset": ASSET,
            "compilationJob": {"id": "job-1", "stage": "queued", "nested": [1, {"a": None}]},
            "documentId": "ldoc-1",
            "status": "queued",
            "statusUrl": "/jobs/job-1",
        },
        {"document_id": "ldoc-2", "status": "not_found", "code": "NOT_FOUND", "error": "Missing"},
        {"status": "disabled"},
    ],
    "total": 3,
}
AVAILABILITY_REPLY: dict[str, JsonValue] = {
    "items": [
        LOGICAL,
        {"documentId": "ldoc-2", "status": "not_found"},
        {"document_id": "ldoc-3", "status": "conflict"},
    ],
    "total": 3,
}

AVAILABILITY_BODY: dict[str, JsonValue] = {"enabled": False, "expectedRowVersion": 4}
BULK_AVAILABILITY_BODY: dict[str, JsonValue] = {
    "documents": [
        {"documentId": "ldoc-1", "expectedRowVersion": 4},
        {"document_id": "ldoc-2", "expected_row_version": 0},
    ],
    "enabled": True,
}
LOGICAL_DELETE_BODY: dict[str, JsonValue] = {"expectedRevision": 0}
LOGICAL_BULK_BODY: dict[str, JsonValue] = {
    "documents": [{"documentId": "ldoc-1", "expectedRevision": 3}, {"document_id": "ldoc-2", "expected_revision": 0}]
}
DOCUMENT_DELETE_BODY: dict[str, JsonValue] = {"expectedRevision": 2}
DOCUMENT_BULK_BODY: dict[str, JsonValue] = {"documents": [{"documentId": "asset-1", "expectedRevision": 1}]}
METADATA_PATCH_BODY: dict[str, JsonValue] = {"expectedRowVersion": 4, "patch": {"team": "ops", "due": None}}


def _stored() -> tuple[tuple[str, bytes], ...]:
    """What Dify's file storage holds for the download cases, written the way KnowledgeFS writes objects."""
    storage = RecordingStorage()
    objects = KnowledgeFSObjectStorageService(backend=storage)
    objects.put_object(key=FILE_KEY, body=FILE_BYTES, metadata={}, content_type="application/pdf")
    objects.put_object(key=OTHER_FILE_KEY, body=OTHER_FILE_BYTES, metadata={}, content_type="text/plain")
    return tuple(sorted(storage.files.items()))


STORED = _stored()


def _get(path: str, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", path, None, replies)


def _send(method: str, path: str, body: JsonValue, *replies: JsonValue, idempotent: bool = False) -> ConsoleCase:
    return ConsoleCase(method, path, body, replies, headers=IDEMPOTENCY if idempotent else ())


def _download(*replies: JsonValue, path: str = DOWNLOAD) -> ConsoleCase:
    return ConsoleCase("GET", path, None, replies, stored_files=STORED)


def _zip(body: JsonValue, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("POST", DOWNLOAD_ZIP, body, replies, stored_files=STORED)


def _storage_error() -> Exception:
    return OSError("storage is down")


SUCCESS: dict[str, ConsoleCase] = {
    "logical_list": _get(LOGICAL_DOCUMENTS, LOGICAL_PAGE),
    "logical_list_query": _get(
        f"{LOGICAL_DOCUMENTS}?cursor=c-1&limit=100&query=%20refund%20&status=failed", {"items": []}
    ),
    "logical_list_blank_query": _get(f"{LOGICAL_DOCUMENTS}?query=%20%20&limit=1", {"data": [], "next_cursor": None}),
    "logical_list_both_spellings": _get(LOGICAL_DOCUMENTS, {"items": [LOGICAL_BOTH_SPELLINGS]}),
    "logical_list_every_status": _get(f"{LOGICAL_DOCUMENTS}?status=disabled", {"items": []}),
    "logical_bulk_availability": _send("PATCH", LOGICAL_DOCUMENTS, BULK_AVAILABILITY_BODY, AVAILABILITY_REPLY),
    "logical_bulk_availability_empty": _send(
        "PATCH", LOGICAL_DOCUMENTS, BULK_AVAILABILITY_BODY, {"items": [], "total": 0}
    ),
    "resolve": _get(
        f"{RESOLVE}?document_asset_id=asset-1&document_asset_version=2", {"documentId": "ldoc-1", "revision": 3}
    ),
    "resolve_snake_reply": _get(
        f"{RESOLVE}?document_asset_id=asset-1&document_asset_version=1", {"document_id": "l", "revision": 1}
    ),
    "logical_bulk_delete": _send("DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY, BULK_DELETION, idempotent=True),
    "logical_bulk_delete_minimal": _send(
        "DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY, BULK_DELETION_MINIMAL, idempotent=True
    ),
    "logical_get": _get(LOGICAL_DOCUMENT, LOGICAL),
    "logical_get_minimal": _get(LOGICAL_DOCUMENT, LOGICAL_MINIMAL),
    "logical_get_snake": _get(LOGICAL_DOCUMENT, LOGICAL_SNAKE),
    "logical_get_task_minimal": _get(LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": TASK_MINIMAL}),
    "logical_availability": _send("PATCH", LOGICAL_DOCUMENT, AVAILABILITY_BODY, LOGICAL),
    "logical_availability_by_name": _send(
        "PATCH", LOGICAL_DOCUMENT, {"enabled": True, "expected_row_version": 0}, LOGICAL_MINIMAL
    ),
    "logical_delete": _send("DELETE", LOGICAL_DOCUMENT, LOGICAL_DELETE_BODY, DELETION_ACCEPTED, idempotent=True),
    "logical_delete_minimal": _send(
        "DELETE",
        LOGICAL_DOCUMENT,
        {"expected_revision": 5},
        {"job": DELETION_JOB_MINIMAL, "status_url": "/d"},
        idempotent=True,
    ),
    "documents_list": _get(DOCUMENTS, {"items": [ASSET, ASSET_SNAKE], "nextCursor": "n"}),
    "documents_list_cursor": _get(f"{DOCUMENTS}?cursor=c-1&limit=7", {"data": []}),
    "metadata_list": _get(METADATA, {"items": [METADATA_FIELD_REPLY, METADATA_FIELD_SNAKE], "nextCursor": "n"}),
    "metadata_list_query": _get(f"{METADATA}?cursor=c&limit=5", {"data": []}),
    "metadata_create": _send("POST", METADATA, {"name": "team", "type": "number"}, METADATA_FIELD_REPLY),
    "metadata_update": _send("PATCH", METADATA_FIELD, {"expectedRowVersion": 2, "name": "squad"}, METADATA_FIELD_REPLY),
    "metadata_update_by_name": _send(
        "PATCH", METADATA_FIELD, {"expected_row_version": 0, "name": "x"}, METADATA_FIELD_SNAKE
    ),
    "metadata_delete": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=2", None, {"deleted": True}),
    "metadata_delete_by_name": _send("DELETE", f"{METADATA_FIELD}?expected_row_version=0", None, {"deleted": True}),
    "documents_bulk_delete": _send("DELETE", DOCUMENTS_BULK, DOCUMENT_BULK_BODY, BULK_DELETION, idempotent=True),
    "reindex_all": _send("POST", REINDEX, {"all": True}, REINDEX_REPLY),
    "reindex_ids": _send(
        "POST", REINDEX, {"documentIds": ["asset-1", "asset-2"]}, {"bulk_job_id": "b", "items": [], "total": 0}
    ),
    "reindex_ids_by_name": _send("POST", REINDEX, {"document_ids": ["asset-1"], "all": False}, REINDEX_REPLY),
    "document_get": _get(DOCUMENT, ASSET),
    "document_get_snake": _get(DOCUMENT, ASSET_SNAKE),
    "document_metadata": _send("PATCH", DOCUMENT, METADATA_PATCH_BODY, LOGICAL),
    "document_metadata_empty_patch": _send("PATCH", DOCUMENT, {"expected_row_version": 0, "patch": {}}, LOGICAL_SNAKE),
    "document_delete": _send("DELETE", DOCUMENT, DOCUMENT_DELETE_BODY, DELETION_ACCEPTED, idempotent=True),
    "job_get": _get(JOB, COMPILATION_JOB),
    "job_get_minimal": _get(JOB, COMPILATION_JOB_MINIMAL),
    "job_cancel": _send("DELETE", JOB, None, COMPILATION_JOB),
    "job_retry": _send("POST", JOB_RETRY, None, COMPILATION_JOB_MINIMAL),
    "bulk_job": _get(BULK_JOB, BULK_JOB_REPLY),
    "bulk_job_minimal": _get(
        BULK_JOB, {**_without(BULK_JOB_REPLY, "failures"), "status": "canceled", "type": "document_upload"}
    ),
    "tasks": _get(TASKS, {"items": [TASK, TASK_MINIMAL, TASK_SNAKE], "nextCursor": "n"}),
    "tasks_query": _get(f"{TASKS}?cursor=c-1&limit=9&task_ids={TASK_ID},{OTHER_TASK_ID}", {"data": []}),
    "tasks_empty_ids": _get(f"{TASKS}?task_ids=&cursor=", {"data": []}),
    "task_cancel": _send("POST", TASK_CANCEL, None, TASK),
    "task_retry": _send("POST", TASK_RETRY, None, TASK_SNAKE),
    "task_cancel_source": _send("POST", f"{TASKS}/source/task-9/cancel", None, TASK_MINIMAL),
    "download_active": _download(LOGICAL, ASSET),
    "download_snake_asset": _download(LOGICAL, {**ASSET_SNAKE, "version": 2}),
    "download_empty_mime": _download(LOGICAL, {**ASSET, "mimeType": ""}),
    "download_unicode_name": _download(LOGICAL, {**ASSET, "filename": "Rückerstattung é/x?.pdf"}),
    "download_failed_revision": _download(LOGICAL_FAILED, {"items": [FAILED_REVISION]}, ASSET),
    "zip_one": _zip({"document_ids": ["ldoc-1"]}, LOGICAL, ASSET),
    "zip_two_same_name": _zip(
        {"document_ids": [" ldoc-1 ", "ldoc-2"]},
        LOGICAL,
        ASSET,
        {**LOGICAL, "id": "ldoc-2", "active": {**REVISION, "documentAssetId": "asset-2", "documentAssetVersion": 1}},
        {**ASSET_SNAKE, "filename": ASSET["filename"]},
    ),
    "zip_failed_revision": _zip({"document_ids": ["ldoc-1"]}, LOGICAL_FAILED, {"items": [FAILED_REVISION]}, ASSET),
    "zip_unsafe_name": _zip({"document_ids": ["ldoc-1"]}, LOGICAL, {**ASSET, "filename": "../../etc/passwd"}),
}

# Downloads whose document, revision or stored file cannot be served.
NOT_DOWNLOADABLE: dict[str, ConsoleCase] = {
    "download_no_active_ready": _download({**LOGICAL, "active": None}),
    "download_failed_no_revisions": _download(LOGICAL_FAILED, {"items": []}),
    "download_failed_revision_not_failed": _download(LOGICAL_FAILED, {"items": [REVISION]}),
    "download_version_mismatch": _download(LOGICAL, {**ASSET, "version": 3}),
    "download_object_missing": _download(LOGICAL, {**ASSET, "objectKey": MISSING_FILE_KEY}),
    "download_size_mismatch": _download(LOGICAL, {**ASSET, "sizeBytes": 5}),
    "download_storage_down": replace(_download(LOGICAL, ASSET), storage_error=_storage_error),
    "download_logical_reply_invalid": _download({**LOGICAL, "status": "archived"}),
    "download_revisions_reply_invalid": _download(LOGICAL_FAILED, {"items": [{**FAILED_REVISION, "revision": 0}]}),
    "download_asset_reply_invalid": _download(LOGICAL, {**ASSET, "sizeBytes": -1}),
    "download_asset_missing_key": _download(LOGICAL, _without(ASSET, "objectKey")),
    "download_bad_object_key": _download(LOGICAL, {**ASSET, "objectKey": "../escape"}),
    "download_logical_not_found": replace(_download(), remote_error=REMOTE_ERRORS["resource_not_found_failure"]),
    "download_asset_not_found": replace(
        _download(LOGICAL), remote_error=REMOTE_ERRORS["resource_not_found"], remote_error_at=1
    ),
    "download_revisions_denied": replace(
        _download(LOGICAL_FAILED), issuer_error=ISSUER_ERRORS["permission"], issuer_error_at=1
    ),
    "zip_too_large": _zip({"document_ids": ["ldoc-1"]}, LOGICAL, {**ASSET, "sizeBytes": 500 * 1024 * 1024 + 1}),
    "zip_object_missing": _zip({"document_ids": ["ldoc-1"]}, LOGICAL, {**ASSET, "objectKey": MISSING_FILE_KEY}),
    "zip_storage_down": replace(_zip({"document_ids": ["ldoc-1"]}, LOGICAL, ASSET), storage_error=_storage_error),
    "zip_second_not_downloadable": _zip({"document_ids": ["ldoc-1", "ldoc-2"]}, LOGICAL, ASSET, LOGICAL_MINIMAL),
    "zip_second_denied": replace(
        _zip({"document_ids": ["ldoc-1", "ldoc-2"]}, LOGICAL, ASSET),
        issuer_error=ISSUER_ERRORS["space_not_found"],
        issuer_error_at=2,
    ),
}

INVALID_INPUT: dict[str, ConsoleCase] = {
    "logical_list_limit_zero": _get(f"{LOGICAL_DOCUMENTS}?limit=0"),
    "logical_list_limit_high": _get(f"{LOGICAL_DOCUMENTS}?limit=101"),
    "logical_list_limit_text": _get(f"{LOGICAL_DOCUMENTS}?limit=ten"),
    "logical_list_status": _get(f"{LOGICAL_DOCUMENTS}?status=archived"),
    "logical_list_long_query": _get(f"{LOGICAL_DOCUMENTS}?query={'q' * 201}"),
    "logical_list_empty_cursor": _get(f"{LOGICAL_DOCUMENTS}?cursor="),
    "logical_list_extra": _get(f"{LOGICAL_DOCUMENTS}?sort=title"),
    "bulk_availability_missing_enabled": _send(
        "PATCH", LOGICAL_DOCUMENTS, {"documents": [{"documentId": "d", "expectedRowVersion": 0}]}
    ),
    "bulk_availability_empty": _send("PATCH", LOGICAL_DOCUMENTS, {"documents": [], "enabled": True}),
    "bulk_availability_too_many": _send(
        "PATCH",
        LOGICAL_DOCUMENTS,
        {"documents": [{"documentId": f"d{i}", "expectedRowVersion": 0} for i in range(101)], "enabled": True},
    ),
    "bulk_availability_negative_version": _send(
        "PATCH", LOGICAL_DOCUMENTS, {"documents": [{"documentId": "d", "expectedRowVersion": -1}], "enabled": True}
    ),
    "bulk_availability_extra_item_field": _send(
        "PATCH",
        LOGICAL_DOCUMENTS,
        {"documents": [{"documentId": "d", "expectedRowVersion": 0, "x": 1}], "enabled": True},
    ),
    "bulk_availability_null_body": _send("PATCH", LOGICAL_DOCUMENTS, None),
    "bulk_availability_enabled_text": _send(
        "PATCH", LOGICAL_DOCUMENTS, {"documents": [{"documentId": "d", "expectedRowVersion": 0}], "enabled": "yes"}
    ),
    "resolve_missing_version": _get(f"{RESOLVE}?document_asset_id=a"),
    "resolve_version_zero": _get(f"{RESOLVE}?document_asset_id=a&document_asset_version=0"),
    "resolve_camel_names": _get(f"{RESOLVE}?documentAssetId=a&documentAssetVersion=1"),
    "resolve_long_id": _get(f"{RESOLVE}?document_asset_id={'a' * 256}&document_asset_version=1"),
    "logical_bulk_delete_no_key": _send("DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY),
    "logical_bulk_delete_short_key": replace(
        _send("DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY), headers=(("Idempotency-Key", "short"),)
    ),
    "logical_bulk_delete_spaced_key": replace(
        _send("DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY), headers=(("Idempotency-Key", " delete-key-1"),)
    ),
    "logical_bulk_delete_empty_id": _send(
        "DELETE", LOGICAL_BULK, {"documents": [{"documentId": "", "expectedRevision": 0}]}, idempotent=True
    ),
    "logical_bulk_delete_bad_body_and_key": _send("DELETE", LOGICAL_BULK, {"documents": []}),
    "logical_availability_missing_version": _send("PATCH", LOGICAL_DOCUMENT, {"enabled": True}),
    "logical_availability_extra": _send("PATCH", LOGICAL_DOCUMENT, {**AVAILABILITY_BODY, "title": "x"}),
    "logical_delete_negative": _send("DELETE", LOGICAL_DOCUMENT, {"expectedRevision": -1}, idempotent=True),
    "logical_delete_no_body": _send("DELETE", LOGICAL_DOCUMENT, None, idempotent=True),
    "logical_delete_no_key": _send("DELETE", LOGICAL_DOCUMENT, LOGICAL_DELETE_BODY),
    "documents_list_extra": _get(f"{DOCUMENTS}?query=x"),
    "documents_list_limit": _get(f"{DOCUMENTS}?limit=0"),
    "metadata_list_limit": _get(f"{METADATA}?limit=101"),
    "metadata_list_extra": _get(f"{METADATA}?name=x"),
    "metadata_create_type": _send("POST", METADATA, {"name": "team", "type": "bool"}),
    "metadata_create_empty_name": _send("POST", METADATA, {"name": "", "type": "string"}),
    "metadata_create_long_name": _send("POST", METADATA, {"name": "n" * 256, "type": "string"}),
    "metadata_create_extra": _send("POST", METADATA, {"name": "n", "type": "string", "count": 1}),
    "metadata_update_missing_version": _send("PATCH", METADATA_FIELD, {"name": "x"}),
    "metadata_delete_missing_version": _send("DELETE", METADATA_FIELD, None),
    "metadata_delete_bad_version": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=x", None),
    "metadata_delete_extra": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=1&force=1", None),
    "documents_bulk_delete_revision_zero": _send(
        "DELETE", DOCUMENTS_BULK, {"documents": [{"documentId": "a", "expectedRevision": 0}]}, idempotent=True
    ),
    "documents_bulk_delete_no_key": _send("DELETE", DOCUMENTS_BULK, DOCUMENT_BULK_BODY),
    "reindex_neither": _send("POST", REINDEX, {}),
    "reindex_both": _send("POST", REINDEX, {"all": True, "documentIds": ["a"]}),
    "reindex_all_false": _send("POST", REINDEX, {"all": False}),
    "reindex_empty_ids": _send("POST", REINDEX, {"documentIds": []}),
    "reindex_extra": _send("POST", REINDEX, {"all": True, "force": True}),
    "document_metadata_missing_patch": _send("PATCH", DOCUMENT, {"expectedRowVersion": 0}),
    "document_metadata_patch_list": _send("PATCH", DOCUMENT, {"expectedRowVersion": 0, "patch": []}),
    "document_delete_revision_zero": _send("DELETE", DOCUMENT, {"expectedRevision": 0}, idempotent=True),
    "document_delete_no_key": _send("DELETE", DOCUMENT, DOCUMENT_DELETE_BODY),
    "tasks_bad_ids": _get(f"{TASKS}?task_ids=not-a-uuid"),
    "tasks_limit": _get(f"{TASKS}?limit=101"),
    "tasks_extra": _get(f"{TASKS}?state=running"),
    "tasks_long_cursor": _get(f"{TASKS}?cursor={'c' * 8193}"),
    "task_cancel_bad_kind": _send("POST", f"{TASKS}/workflow/task-1/cancel", None),
    "task_retry_bad_kind": _send("POST", f"{TASKS}/Document/task-1/retry", None),
    "zip_empty": _zip({"document_ids": []}),
    "zip_blank_id": _zip({"document_ids": ["ldoc-1", "  "]}),
    "zip_duplicate": _zip({"document_ids": ["ldoc-1", " ldoc-1"]}),
    "zip_too_many": _zip({"document_ids": [f"d{i}" for i in range(101)]}),
    "zip_extra": _zip({"document_ids": ["ldoc-1"], "name": "x"}),
    "zip_no_body": _zip(None),
    "bad_path_id": _get(f"{LOGICAL_DOCUMENTS}/%20ldoc", LOGICAL),
    "bad_job_id": _get(f"{BASE}/jobs/a%25b", COMPILATION_JOB),
}

BAD_REPLY: dict[str, ConsoleCase] = {
    "logical_list_null": _get(LOGICAL_DOCUMENTS, None),
    "logical_list_list": _get(LOGICAL_DOCUMENTS, [LOGICAL]),
    "logical_list_without_items": _get(LOGICAL_DOCUMENTS, {"nextCursor": "n"}),
    "logical_status_unknown": _get(LOGICAL_DOCUMENT, {**LOGICAL, "status": "archived"}),
    "logical_row_version_negative": _get(LOGICAL_DOCUMENT, {**LOGICAL, "rowVersion": -1}),
    "logical_active_revision_zero": _get(LOGICAL_DOCUMENT, {**LOGICAL, "activeRevision": 0}),
    "logical_without_active": _get(LOGICAL_DOCUMENT, _without(LOGICAL, "active")),
    "logical_without_title": _get(LOGICAL_DOCUMENT, _without(LOGICAL, "title")),
    "logical_enabled_null": _get(LOGICAL_DOCUMENT, {**LOGICAL, "enabled": None}),
    "logical_without_enabled": _get(LOGICAL_DOCUMENT, _without(LOGICAL, "enabled")),
    "logical_metadata_list": _get(LOGICAL_DOCUMENT, {**LOGICAL, "userMetadata": []}),
    "logical_revision_state_unknown": _get(LOGICAL_DOCUMENT, {**LOGICAL, "active": {**REVISION, "state": "draft"}}),
    "logical_task_operation_unknown": _get(
        LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "operation": "document_move"}}
    ),
    "logical_task_percent_high": _get(LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "progressPercent": 101}}),
    "logical_task_failure_unknown_code": _get(
        LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "failure": {**FAILURE, "code": "NOPE"}}}
    ),
    "logical_task_failure_extra": _get(
        LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "failure": {**FAILURE, "extra": 1}}}
    ),
    "logical_task_failure_bad_parameter": _get(
        LOGICAL_DOCUMENT,
        {**LOGICAL, "latestTask": {**TASK, "failure": {**FAILURE, "parameters": {"secretToken": "x"}}}},
    ),
    "logical_task_failures_without_failure": _get(
        LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "failures": [_without(TASK_FAILURE, "failure")]}}
    ),
    "logical_task_enrichment_state": _get(
        LOGICAL_DOCUMENT,
        {**LOGICAL, "latestTask": {**TASK, "semanticEnrichment": {**SEMANTIC_ENRICHMENT, "state": "done"}}},
    ),
    "logical_task_kind": _get(LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "taskKind": "workflow"}}),
    "logical_task_failure_both_spellings": _get(
        LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": {**TASK, "failure": {**FAILURE, "retry_policy": "never"}}}
    ),
    "logical_task_null": _get(LOGICAL_DOCUMENT, {**LOGICAL, "latestTask": None}),
    "availability_item_neither": _send(
        "PATCH",
        LOGICAL_DOCUMENTS,
        BULK_AVAILABILITY_BODY,
        {"items": [{"documentId": "d", "status": "ready"}], "total": 1},
    ),
    "availability_total_negative": _send(
        "PATCH", LOGICAL_DOCUMENTS, BULK_AVAILABILITY_BODY, {"items": [], "total": -1}
    ),
    "availability_failure_and_document": _send(
        "PATCH",
        LOGICAL_DOCUMENTS,
        BULK_AVAILABILITY_BODY,
        {"items": [{**LOGICAL, "documentId": "ldoc-1", "status": "not_found"}], "total": 1},
    ),
    "resolve_revision_zero": _get(
        f"{RESOLVE}?document_asset_id=a&document_asset_version=1", {"documentId": "l", "revision": 0}
    ),
    "resolve_null": _get(f"{RESOLVE}?document_asset_id=a&document_asset_version=1", None),
    "deletion_job_checkpoint": _send(
        "DELETE",
        LOGICAL_DOCUMENT,
        LOGICAL_DELETE_BODY,
        {**DELETION_ACCEPTED, "job": {**DELETION_JOB, "checkpoint": "x"}},
        idempotent=True,
    ),
    "deletion_job_mode": _send(
        "DELETE",
        LOGICAL_DOCUMENT,
        LOGICAL_DELETE_BODY,
        {**DELETION_ACCEPTED, "job": {**DELETION_JOB, "mode": "purge"}},
        idempotent=True,
    ),
    "deletion_without_status_url": _send(
        "DELETE", DOCUMENT, DOCUMENT_DELETE_BODY, _without(DELETION_ACCEPTED, "statusUrl"), idempotent=True
    ),
    "deletion_error_without_retryable": _send(
        "DELETE",
        DOCUMENT,
        DOCUMENT_DELETE_BODY,
        {**DELETION_ACCEPTED, "job": {**DELETION_JOB, "error": {"code": "E", "message": "M"}}},
        idempotent=True,
    ),
    "deletion_progress_negative": _send(
        "DELETE",
        DOCUMENT,
        DOCUMENT_DELETE_BODY,
        {**DELETION_ACCEPTED, "job": {**DELETION_JOB, "progress": {"completedItems": -1}}},
        idempotent=True,
    ),
    "bulk_deletion_total_zero": _send(
        "DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY, {**BULK_DELETION, "total": 0}, idempotent=True
    ),
    "bulk_deletion_result_status": _send(
        "DELETE",
        DOCUMENTS_BULK,
        DOCUMENT_BULK_BODY,
        {**BULK_DELETION, "results": [{"documentId": "d", "status": "done"}]},
        idempotent=True,
    ),
    "bulk_deletion_without_items": _send(
        "DELETE", DOCUMENTS_BULK, DOCUMENT_BULK_BODY, _without(BULK_DELETION, "items"), idempotent=True
    ),
    "documents_parser_status": _get(DOCUMENTS, {"items": [{**ASSET, "parserStatus": "parsing"}]}),
    "document_size_negative": _get(DOCUMENT, {**ASSET, "sizeBytes": -1}),
    "document_version_zero": _get(DOCUMENT, {**ASSET, "version": 0}),
    "document_without_sha": _get(DOCUMENT, _without(ASSET, "sha256")),
    "metadata_type_unknown": _get(METADATA, {"items": [{**METADATA_FIELD_REPLY, "type": "bool"}]}),
    "metadata_count_negative": _send(
        "POST", METADATA, {"name": "n", "type": "string"}, {**METADATA_FIELD_REPLY, "count": -1}
    ),
    "metadata_delete_false": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=2", None, {"deleted": False}),
    "metadata_delete_text": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=2", None, {"deleted": "true"}),
    "metadata_delete_one": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=2", None, {"deleted": 1}),
    "reindex_status": _send("POST", REINDEX, {"all": True}, {**REINDEX_REPLY, "items": [{"status": "done"}]}),
    "reindex_without_bulk_job": _send("POST", REINDEX, {"all": True}, _without(REINDEX_REPLY, "bulkJobId")),
    "reindex_job_list": _send(
        "POST", REINDEX, {"all": True}, {**REINDEX_REPLY, "items": [{"status": "queued", "compilationJob": []}]}
    ),
    "job_stage_unknown": _get(JOB, {**COMPILATION_JOB, "stage": "indexed"}),
    "job_created_text": _get(JOB, {**COMPILATION_JOB, "createdAt": "2026-01-01T00:00:00Z"}),
    "job_attempts_zero_max": _get(JOB, {**COMPILATION_JOB, "maxExecutionAttempts": 0}),
    "job_failure_null": _get(JOB, {**COMPILATION_JOB, "failure": None}),
    "job_failure_category_unknown": _get(JOB, {**COMPILATION_JOB, "failure": {**FAILURE, "category": "other"}}),
    "job_failure_long_trace": _get(JOB, {**COMPILATION_JOB, "failure": {**FAILURE, "traceId": "t" * 129}}),
    "job_failure_stage_pattern": _get(JOB, {**COMPILATION_JOB, "failure": {**FAILURE, "stage": "Parse"}}),
    "job_failure_nine_parameters": _get(
        JOB, {**COMPILATION_JOB, "failure": {**FAILURE, "parameters": {f"documentCount{i}": i for i in range(9)}}}
    ),
    "bulk_job_status": _get(BULK_JOB, {**BULK_JOB_REPLY, "status": "queued"}),
    "bulk_job_type": _get(BULK_JOB, {**BULK_JOB_REPLY, "type": "source_sync"}),
    "bulk_job_failure_without_code": _get(
        BULK_JOB, {**BULK_JOB_REPLY, "failures": [_without(BULK_JOB_FAILURE_PLAIN, "error_code")]}
    ),
    "tasks_null": _get(TASKS, None),
    "tasks_state_unknown": _get(TASKS, {"items": [{**TASK, "state": "paused"}]}),
    "task_cancel_without_can_cancel": _send("POST", TASK_CANCEL, None, _without(TASK, "canCancel")),
}


def _routes() -> dict[str, ConsoleCase]:
    """One request per route, for the failures every route shares."""
    return {
        "logical_list": _get(LOGICAL_DOCUMENTS, LOGICAL_PAGE),
        "logical_bulk_availability": _send("PATCH", LOGICAL_DOCUMENTS, BULK_AVAILABILITY_BODY, AVAILABILITY_REPLY),
        "resolve": _get(f"{RESOLVE}?document_asset_id=a&document_asset_version=1", {"documentId": "l", "revision": 1}),
        "logical_bulk_delete": _send("DELETE", LOGICAL_BULK, LOGICAL_BULK_BODY, BULK_DELETION, idempotent=True),
        "zip": _zip({"document_ids": ["ldoc-1"]}, LOGICAL, ASSET),
        "download": _download(LOGICAL, ASSET),
        "logical_get": _get(LOGICAL_DOCUMENT, LOGICAL),
        "logical_availability": _send("PATCH", LOGICAL_DOCUMENT, AVAILABILITY_BODY, LOGICAL),
        "logical_delete": _send("DELETE", LOGICAL_DOCUMENT, LOGICAL_DELETE_BODY, DELETION_ACCEPTED, idempotent=True),
        "documents_list": _get(DOCUMENTS, {"items": [ASSET]}),
        "metadata_list": _get(METADATA, {"items": [METADATA_FIELD_REPLY]}),
        "metadata_create": _send("POST", METADATA, {"name": "team", "type": "string"}, METADATA_FIELD_REPLY),
        "metadata_update": _send("PATCH", METADATA_FIELD, {"expectedRowVersion": 2, "name": "x"}, METADATA_FIELD_REPLY),
        "metadata_delete": _send("DELETE", f"{METADATA_FIELD}?expectedRowVersion=2", None, {"deleted": True}),
        "documents_bulk_delete": _send("DELETE", DOCUMENTS_BULK, DOCUMENT_BULK_BODY, BULK_DELETION, idempotent=True),
        "reindex": _send("POST", REINDEX, {"all": True}, REINDEX_REPLY),
        "document_get": _get(DOCUMENT, ASSET),
        "document_metadata": _send("PATCH", DOCUMENT, METADATA_PATCH_BODY, LOGICAL),
        "document_delete": _send("DELETE", DOCUMENT, DOCUMENT_DELETE_BODY, DELETION_ACCEPTED, idempotent=True),
        "job_get": _get(JOB, COMPILATION_JOB),
        "job_cancel": _send("DELETE", JOB, None, COMPILATION_JOB),
        "job_retry": _send("POST", JOB_RETRY, None, COMPILATION_JOB),
        "bulk_job": _get(BULK_JOB, BULK_JOB_REPLY),
        "tasks": _get(TASKS, {"items": [TASK]}),
        "task_cancel": _send("POST", TASK_CANCEL, None, TASK),
        "task_retry": _send("POST", TASK_RETRY, None, TASK),
    }


ROUTES = _routes()


def _cases() -> Iterator[tuple[str, ConsoleCase]]:
    for group, table in (
        ("success", SUCCESS),
        ("not_downloadable", NOT_DOWNLOADABLE),
        ("invalid_input", INVALID_INPUT),
        ("bad_reply", BAD_REPLY),
    ):
        for name, case in table.items():
            yield f"{group}/{name}", case
    for route, case in ROUTES.items():
        for name, issuer_error in ISSUER_ERRORS.items():
            yield f"issuer_error/{route}/{name}", replace(case, issuer_error=issuer_error)
        for name, remote_error in REMOTE_ERRORS.items():
            yield f"remote_error/{route}/{name}", replace(case, remote_error=remote_error)
        yield f"feature_off/{route}", replace(case, enabled=False)
        yield f"rate_limited/{route}", replace(case, rate_limited=True)


CASES: dict[str, ConsoleCase] = dict(_cases())


def comparable(result: dict[str, object]) -> dict[str, object]:
    """What a route answered, with the parts of a ZIP download that change from run to run left out.

    A ZIP entry carries the time it was written, and the file a ZIP is served from has a random
    name, so the entries are compared by name and content, and the ETag only by its presence.
    """
    headers = result.get("headers")
    content = result.get("content_hex")
    if (
        not isinstance(headers, dict)
        or headers.get("Content-Type") != "application/zip"
        or not isinstance(content, str)
    ):
        return result
    with zipfile.ZipFile(io.BytesIO(bytes.fromhex(content))) as archive:
        entries = [[info.filename, archive.read(info).hex()] for info in archive.infolist()]
    return {
        **result,
        "content_hex": None,
        "zip_entries": entries,
        "headers": {**headers, "Content-Length": None, "ETag": headers.get("ETag") is not None},
    }
