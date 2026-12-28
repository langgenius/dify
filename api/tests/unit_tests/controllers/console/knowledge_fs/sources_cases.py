"""The console requests of Sources recorded in ``fixtures/sources_console_baseline.json``.

The table imports nothing of the Sources slice, so the same cases can be replayed against the
commit the slice started from to record the baseline. An edit that changes what a source imports
hands the import to a background task; ``record_finalize`` stands in for queueing it.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from hashlib import sha256

from flask.testing import FlaskClient
from pydantic import JsonValue

from tests.helpers.unit.knowledge_fs_console import (
    FAILURE,
    ISSUER_ERRORS,
    KNOWLEDGE_SPACE_ID,
    REMOTE_ERRORS,
    ConsoleCase,
    RecordingCapabilityIssuer,
    RecordingRemote,
    run_console_case,
)

SPACE = "11111111-1111-1111-1111-111111111111"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}"
PROVIDERS = f"{BASE}/source-providers"
CONNECTIONS = f"{BASE}/source-connections"
REFRESH = f"{CONNECTIONS}/conn-1/refresh"
SOURCES = f"{BASE}/sources"
SOURCE = f"{SOURCES}/src-1"
TEST = f"{SOURCE}/test"
SYNC = f"{SOURCE}/sync"
SYNC_POLICY = f"{SOURCE}/sync-policy"
IDEMPOTENCY = (("Idempotency-Key", "source-key-1"),)

# What the background task that finishes an import was queued with, per request.
FINALIZED: list[dict[str, str]] = []


def record_finalize(**kwargs: str) -> None:
    FINALIZED.append(dict(kwargs))


def run_sources_case(
    client: FlaskClient, issuer: RecordingCapabilityIssuer, remote: RecordingRemote, case: ConsoleCase
) -> dict[str, object]:
    FINALIZED.clear()
    result = run_console_case(client, issuer, remote, case)
    result["finalized"] = list(FINALIZED)
    return result


def _without(reply: dict[str, JsonValue], *names: str) -> dict[str, JsonValue]:
    return {key: value for key, value in reply.items() if key not in names}


def _selection_hash(provider_kind: str, provider_item_id: str) -> str:
    return sha256(f"{provider_kind}\0{provider_item_id}".encode()).hexdigest()


POLICY: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "customIntervalSeconds": None,
    "enabled": True,
    "expectedSourceVersion": 3,
    "id": "policy-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "mode": "interval",
    "nextRunAt": "2026-01-02T00:00:00Z",
    "revision": 2,
    "sourceId": "src-1",
    "updatedAt": "2026-01-01T00:00:00.5Z",
    "unknown": "dropped",
}
POLICY_SNAKE: dict[str, JsonValue] = {
    "created_at": "2026-01-01T08:00:00+08:00",
    "custom_interval_seconds": 7200,
    "enabled": False,
    "expected_source_version": 1,
    "id": "policy-2",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "mode": "custom",
    "next_run_at": None,
    "revision": 1,
    "source_id": "src-1",
    "updated_at": "2026-01-01T08:00:00+08:00",
}
POLICY_BOTH_SPELLINGS: dict[str, JsonValue] = {**POLICY, "source_id": "snake", "next_run_at": None}

WORKFLOW: dict[str, JsonValue] = {
    "canceledAt": None,
    "checkpoint": "queued",
    "completedAt": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "cursor": None,
    "executionAttempts": 0,
    "failure": None,
    "id": "workflow-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "kind": "website-crawl-import",
    "lastErrorCode": None,
    "maxExecutionAttempts": 3,
    "progressCompleted": 0,
    "progressFailed": 0,
    "progressSkipped": 0,
    "progressTotal": None,
    "sourceId": "src-1",
    "state": "queued",
    "updatedAt": "2026-01-01T00:00:00Z",
    "unknown": "dropped",
}
WORKFLOW_FAILED: dict[str, JsonValue] = {
    **WORKFLOW,
    "completedAt": "2026-01-01T00:05:00Z",
    "failure": FAILURE,
    "lastErrorCode": "KNOWLEDGE_FS_CONFLICT",
    "progressTotal": 4,
    "state": "failed",
}
WORKFLOW_SNAKE: dict[str, JsonValue] = {
    "canceled_at": "2026-01-01T00:01:00Z",
    "checkpoint": "canceled",
    "completed_at": None,
    "created_at": "2026-01-01T08:00:00+08:00",
    "cursor": "c-1",
    "execution_attempts": 2,
    "id": "workflow-2",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "kind": "sync",
    "last_error_code": "KNOWLEDGE_FS_CONFLICT",
    "max_execution_attempts": 1,
    "progress_completed": 3,
    "progress_failed": 1,
    "progress_skipped": 2,
    "progress_total": 6,
    "source_id": None,
    "state": "canceled",
    "updated_at": "2026-01-01T08:00:00+08:00",
}

WEBSITE_SELECTION: dict[str, JsonValue] = {
    "version": 1,
    "sourceUrls": ["https://Example.com/docs/", "https://example.com:443/blog?page=2"],
}
SOURCE_REPLY: dict[str, JsonValue] = {
    "connectionId": "conn-1",
    "createdAt": "2026-01-01T00:00:00Z",
    "credentialConfigured": True,
    "id": "src-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "lastSyncedAt": "2026-01-01T12:00:00Z",
    "metadata": {
        "__knowledgeFsWebsiteSelection": WEBSITE_SELECTION,
        "parameters": {"depth": 2, "subdomains": False},
        "nested": {"a": [1, None]},
    },
    "name": "Docs",
    "permissionScope": ["team"],
    "status": "active",
    "syncPolicy": POLICY,
    "type": "web",
    "updatedAt": "2026-01-01T00:00:00Z",
    "uri": "https://example.com/docs",
    "version": 3,
    "unknown": "dropped",
}
SOURCE_SNAKE: dict[str, JsonValue] = {
    "connection_id": None,
    "created_at": "2026-01-01T08:00:00+08:00",
    "credential_configured": None,
    "id": "src-1",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "last_synced_at": None,
    "metadata": {},
    "name": "Snake",
    "permission_scope": [],
    "status": "disabled",
    "sync_policy": POLICY_SNAKE,
    "sync_workflow": WORKFLOW_SNAKE,
    "type": "upload",
    "updated_at": "2026-01-01T08:00:00+08:00",
    "uri": "upload://files",
    "version": 1,
}
SOURCE_MINIMAL: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "id": "src-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "metadata": {},
    "name": "Minimal",
    "permissionScope": [],
    "status": "syncing",
    "type": "object-storage",
    "updatedAt": "2026-01-01T00:00:00Z",
    "uri": "s3://bucket",
    "version": 1,
}
SOURCE_WITH_WORKFLOW: dict[str, JsonValue] = {**SOURCE_REPLY, "syncWorkflow": WORKFLOW_FAILED}
SOURCE_BOTH_SPELLINGS: dict[str, JsonValue] = {**SOURCE_REPLY, "permission_scope": ["snake"], "sync_policy": None}
# A website source with no frozen selection: the URLs come from the first preview, then from the crawl.
SOURCE_INITIAL_PREVIEW: dict[str, JsonValue] = {
    **SOURCE_REPLY,
    "metadata": {"initialPreview": {"canonicalSourceUrls": None, "requestedSourceUrls": ["https://example.com/a"]}},
}
SOURCE_CRAWLED: dict[str, JsonValue] = {
    **SOURCE_REPLY,
    "metadata": {"crawled": {"https://example.com/a": {"title": "A"}, "https://example.com/b": {}}},
}
SOURCE_ERROR: dict[str, JsonValue] = {**SOURCE_REPLY, "status": "error"}
SOURCE_ONLINE_DOCUMENT: dict[str, JsonValue] = {
    **SOURCE_REPLY,
    "metadata": {
        "providerKind": "online-document",
        "__knowledgeFsProviderSelection": {"identityHashes": [_selection_hash("online-document", "item-1")]},
    },
    "type": "connector",
    "uri": "notion://workspace",
}
SOURCE_ONLINE_DRIVE: dict[str, JsonValue] = {
    **SOURCE_REPLY,
    "metadata": {
        "providerKind": "online-drive",
        "__knowledgeFsProviderSelection": {"identityHashes": [_selection_hash("online-drive", "file-1")]},
    },
    "type": "connector",
    "uri": "drive://root",
}
SOURCE_UNKNOWN_PROVIDER: dict[str, JsonValue] = {
    **SOURCE_REPLY,
    "metadata": {"providerKind": "website"},
    "type": "connector",
}
SOURCE_PAGE: dict[str, JsonValue] = {"items": [SOURCE_REPLY, SOURCE_MINIMAL], "nextCursor": "next-1"}

PROVIDER: dict[str, JsonValue] = {
    "authKinds": ["api-key", "oauth2"],
    "available": True,
    "capabilities": ["website-crawl", "online-document"],
    "configuration": [
        {
            "description": "API key",
            "format": "password",
            "name": "apiKey",
            "required": True,
            "secret": True,
            "type": "string",
            "unknown": "dropped",
        },
        {"name": "depth", "required": False, "secret": False, "type": "integer"},
    ],
    "displayName": "Crawler",
    "id": "crawler",
    "unavailableReason": None,
    "unknown": "dropped",
}
PROVIDER_SNAKE: dict[str, JsonValue] = {
    "auth_kinds": ["endpoint"],
    "available": False,
    "capabilities": ["online-drive"],
    "configuration": [{"format": "uri", "name": "url", "required": True, "secret": False, "type": "string"}],
    "display_name": "Drive",
    "id": "drive",
    "unavailable_reason": "Not configured",
}
PROVIDERS_REPLY: dict[str, JsonValue] = {"items": [PROVIDER, PROVIDER_SNAKE]}

CONNECTION: dict[str, JsonValue] = {
    "authKind": "api-key",
    "configuration": {"region": "us", "retries": 3, "verbose": True},
    "createdAt": "2026-01-01T00:00:00Z",
    "errorCode": None,
    "expiresAt": "2027-01-01T00:00:00Z",
    "id": "conn-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "name": "Main",
    "providerId": "crawler",
    "scopes": ["read"],
    "status": "active",
    "updatedAt": "2026-01-01T00:00:00Z",
    "version": 2,
    "unknown": "dropped",
}
CONNECTION_SNAKE: dict[str, JsonValue] = {
    "auth_kind": "oauth2",
    "configuration": {},
    "created_at": "2026-01-01T08:00:00+08:00",
    "error_code": "TOKEN_EXPIRED",
    "expires_at": None,
    "id": "conn-2",
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "name": "Drive",
    "provider_id": "drive",
    "scopes": [],
    "status": "expired",
    "updated_at": "2026-01-01T08:00:00+08:00",
    "version": 1,
}
CONNECTION_PAGE: dict[str, JsonValue] = {"items": [CONNECTION, CONNECTION_SNAKE], "nextCursor": "next-1"}

DELETION_JOB: dict[str, JsonValue] = {
    "checkpoint": "requested",
    "completedAt": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "error": {"code": "E", "message": "Retrying", "retryable": True},
    "id": "deletion-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "mode": "keep",
    "progress": {"completedItems": 1, "currentItemKind": "document", "totalItems": 4},
    "retryAt": "2026-01-01T00:01:00Z",
    "runState": "queued",
    "targetId": "src-1",
    "targetType": "source",
    "updatedAt": "2026-01-01T00:00:00Z",
    "unknown": "dropped",
}
DELETION_ACCEPTED: dict[str, JsonValue] = {"job": DELETION_JOB, "statusUrl": "/deletion-jobs/deletion-1"}
DELETION_SNAKE: dict[str, JsonValue] = {
    "document_title": "Docs",
    "job": {
        "checkpoint": "completed",
        "created_at": "2026-01-01T00:00:00Z",
        "id": "deletion-2",
        "knowledge_space_id": KNOWLEDGE_SPACE_ID,
        "run_state": "completed",
        "target_id": "src-1",
        "target_type": "source",
        "updated_at": "2026-01-01T00:00:00Z",
    },
    "status_url": "/d/2",
}

CREATE_BODY: dict[str, JsonValue] = {
    "connectionId": "conn-1",
    "metadata": {"team": "docs"},
    "name": "Docs",
    "permissionScope": ["team"],
    "status": "active",
    "type": "web",
    "uri": "https://example.com/docs",
}
CONNECTION_BODY: dict[str, JsonValue] = {
    "authKind": "api-key",
    "configuration": {"region": "us", "retries": 3, "verbose": True},
    "credentials": {"apiKey": "secret-key", "nested": {"a": [1]}},
    "name": "Main",
    "providerId": "crawler",
}
POLICY_BODY: dict[str, JsonValue] = {
    "enabled": True,
    "expectedRevision": 2,
    "expectedSourceVersion": 3,
    "mode": "interval",
}
EDIT_POLICY: dict[str, JsonValue] = {"enabled": True, "mode": "interval"}
EDIT_CUSTOM_POLICY: dict[str, JsonValue] = {"customIntervalSeconds": 3600, "enabled": True, "mode": "custom"}
SAME_URLS: list[JsonValue] = ["https://example.com/blog?page=2", "https://example.com/docs"]
NEW_URLS: list[JsonValue] = ["https://example.com/docs", "https://example.com/new"]
ONLINE_DOCUMENT_ITEM: dict[str, JsonValue] = {
    "etag": "e-1",
    "lastEditedTime": "2026-01-01",
    "name": "Page",
    "pageId": "page-1",
    "providerItemId": "item-1",
    "type": "page",
    "workspaceId": "notion-ws",
}
ONLINE_DRIVE_ITEM: dict[str, JsonValue] = {
    "bucket": "b",
    "etag": "e-1",
    "id": "file-1",
    "mimeType": "application/pdf",
    "name": "File.pdf",
    "providerItemId": "file-1",
}


def _website(urls: list[JsonValue]) -> dict[str, JsonValue]:
    return {"kind": "website_crawl", "sourceUrls": urls}


def _online_document(*provider_item_ids: str) -> dict[str, JsonValue]:
    return {
        "kind": "online_document",
        "items": [{**ONLINE_DOCUMENT_ITEM, "providerItemId": item_id} for item_id in provider_item_ids],
    }


def _online_drive(*provider_item_ids: str) -> dict[str, JsonValue]:
    return {
        "kind": "online_drive",
        "items": [{**ONLINE_DRIVE_ITEM, "providerItemId": item_id} for item_id in provider_item_ids],
    }


def _get(path: str, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", path, None, replies)


def _send(method: str, path: str, body: JsonValue, *replies: JsonValue, idempotent: bool = False) -> ConsoleCase:
    return ConsoleCase(method, path, body, replies, headers=IDEMPOTENCY if idempotent else ())


def _edit(body: JsonValue, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("PATCH", SOURCE, body, replies)


def _delete(body: JsonValue = None, *, query: str = "", reply: JsonValue = DELETION_ACCEPTED) -> ConsoleCase:
    return ConsoleCase(
        "DELETE",
        f"{SOURCE}{query}",
        {"expectedRevision": 3} if body is None else body,
        (reply,),
        headers=IDEMPOTENCY,
    )


SUCCESS: dict[str, ConsoleCase] = {
    "providers": _get(PROVIDERS, PROVIDERS_REPLY),
    "providers_data_key": _get(PROVIDERS, {"data": [PROVIDER_SNAKE]}),
    "providers_data_wins_over_items": _get(PROVIDERS, {"data": [], "items": [PROVIDER]}),
    "providers_empty": _get(PROVIDERS, {"items": []}),
    "providers_ignores_query": _get(f"{PROVIDERS}?limit=0", PROVIDERS_REPLY),
    "connections": _get(CONNECTIONS, CONNECTION_PAGE),
    "connections_paged": _get(f"{CONNECTIONS}?cursor=c-1&limit=200", CONNECTION_PAGE),
    "connections_limit_only": _get(f"{CONNECTIONS}?limit=1", {"data": [CONNECTION_SNAKE], "next_cursor": None}),
    "connections_empty": _get(CONNECTIONS, {"items": []}),
    "connection_create": _send("POST", CONNECTIONS, CONNECTION_BODY, CONNECTION),
    "connection_create_snake_case_body": _send(
        "POST",
        CONNECTIONS,
        {"auth_kind": "endpoint", "credentials": {}, "name": "E", "provider_id": "p"},
        CONNECTION_SNAKE,
    ),
    "connection_create_minimal": _send(
        "POST", CONNECTIONS, {"authKind": "endpoint", "credentials": {}, "name": "E", "providerId": "p"}, CONNECTION
    ),
    "connection_refresh": _send("POST", REFRESH, {"expectedVersion": 2}, CONNECTION),
    "connection_refresh_snake_case_body": _send("POST", REFRESH, {"expected_version": 1}, CONNECTION_SNAKE),
    "connection_refresh_encoded_id": _send(
        "POST", f"{CONNECTIONS}/conn%201/refresh", {"expectedVersion": 2}, CONNECTION
    ),
    "sources": _get(SOURCES, SOURCE_PAGE),
    "sources_paged": _get(f"{SOURCES}?cursor=c-1&limit=100", SOURCE_PAGE),
    "sources_snake_case_reply": _get(SOURCES, {"data": [SOURCE_SNAKE], "next_cursor": None}),
    "sources_empty": _get(SOURCES, {"items": []}),
    "source_create": _send("POST", SOURCES, CREATE_BODY, SOURCE_REPLY),
    "source_create_minimal": _send(
        "POST", SOURCES, {"name": "U", "type": "upload", "uri": "upload://files"}, SOURCE_MINIMAL
    ),
    "source_create_with_credentials": _send(
        "POST",
        SOURCES,
        {**_without(CREATE_BODY, "connectionId"), "credentials": {"apiKey": "k"}, "type": "connector"},
        SOURCE_REPLY,
    ),
    "source_create_snake_case_body": _send(
        "POST",
        SOURCES,
        {"connection_id": "conn-1", "name": "S", "permission_scope": ["a"], "type": "web", "uri": "https://e.com"},
        SOURCE_SNAKE,
    ),
    "source_create_reply_with_workflow": _send("POST", SOURCES, CREATE_BODY, SOURCE_WITH_WORKFLOW),
    "source": _get(SOURCE, SOURCE_REPLY),
    "source_snake_case_reply": _get(SOURCE, SOURCE_SNAKE),
    "source_minimal": _get(SOURCE, SOURCE_MINIMAL),
    "source_both_spellings": _get(SOURCE, SOURCE_BOTH_SPELLINGS),
    "source_reply_with_workflow": _get(SOURCE, SOURCE_WITH_WORKFLOW),
    "source_ignores_query": _get(f"{SOURCE}?documents=keep", SOURCE_REPLY),
    "source_encoded_id": _get(f"{SOURCES}/src%201", SOURCE_REPLY),
    "delete": _delete(),
    "delete_cascade": _delete(query="?documents=cascade"),
    "delete_keep": _delete(query="?documents=keep", reply=DELETION_SNAKE),
    "delete_snake_case_body": _delete({"expected_revision": 9}),
    "test_valid": _send("POST", TEST, None, {"valid": True}),
    "test_invalid_with_failure": _send("POST", TEST, None, {"valid": False, "failure": FAILURE}),
    "test_invalid_without_failure": _send(
        "POST", TEST, None, {"valid": False, "code": "KNOWLEDGE_FS_CONFLICT", "error": "raw"}
    ),
    "test_valid_drops_failure": _send(
        "POST", TEST, None, {"valid": True, "failure": FAILURE, "code": "KNOWLEDGE_FS_CONFLICT", "error": "raw"}
    ),
    "test_ignores_body": _send("POST", TEST, {"anything": 1}, {"valid": True}),
    "sync": _send("POST", SYNC, None, WORKFLOW, idempotent=True),
    "sync_failed_workflow": _send("POST", SYNC, None, WORKFLOW_FAILED, idempotent=True),
    "sync_failure_without_failed_state": _send(
        "POST", SYNC, None, {**WORKFLOW, "failure": FAILURE, "lastErrorCode": "KNOWLEDGE_FS_CONFLICT"}, idempotent=True
    ),
    "sync_snake_case_reply": _send("POST", SYNC, None, WORKFLOW_SNAKE, idempotent=True),
    "sync_policy": _get(SYNC_POLICY, POLICY),
    "sync_policy_snake_case_reply": _get(SYNC_POLICY, POLICY_SNAKE),
    "sync_policy_both_spellings": _get(SYNC_POLICY, POLICY_BOTH_SPELLINGS),
    "sync_policy_update": _send("PUT", SYNC_POLICY, POLICY_BODY, POLICY),
    "sync_policy_update_custom": _send(
        "PUT",
        SYNC_POLICY,
        {**POLICY_BODY, "customIntervalSeconds": 2_592_000, "mode": "custom", "expectedRevision": 0},
        POLICY_SNAKE,
    ),
    "sync_policy_update_manual": _send("PUT", SYNC_POLICY, {**POLICY_BODY, "enabled": False, "mode": "manual"}, POLICY),
    "sync_policy_update_snake_case_body": _send(
        "PUT",
        SYNC_POLICY,
        {
            "custom_interval_seconds": 3600,
            "enabled": True,
            "expected_revision": 1,
            "expected_source_version": 2,
            "mode": "custom",
        },
        POLICY,
    ),
}

EDIT: dict[str, ConsoleCase] = {
    "name_only": _edit({"name": "Renamed"}, SOURCE_REPLY),
    "every_plain_field": _edit(
        {
            "expectedVersion": 3,
            "metadata": {"team": "docs", "syncPolicy": {"x": 1}},
            "name": "Renamed",
            "providerParameters": {"depth": 3, "ratio": 0.5, "mode": "fast", "deep": True},
            "status": "disabled",
            "syncAfterUpdate": True,
            "uri": "https://example.com/new",
        },
        SOURCE_REPLY,
    ),
    "snake_case_body": _edit(
        {"expected_version": 2, "provider_parameters": {"a": 1}, "sync_after_update": False}, SOURCE_SNAKE
    ),
    "metadata_empty": _edit({"metadata": {}}, SOURCE_REPLY),
    "sync_policy": _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY, POLICY, SOURCE_REPLY),
    "sync_policy_with_expected_version": _edit(
        {"expectedVersion": 9, "syncPolicy": EDIT_CUSTOM_POLICY}, SOURCE_REPLY, POLICY, SOURCE_REPLY
    ),
    "sync_policy_snake_case_replies": _edit({"sync_policy": EDIT_POLICY}, SOURCE_SNAKE, POLICY_SNAKE, SOURCE_SNAKE),
    "sync_policy_not_found": replace(
        _edit({"syncPolicy": EDIT_POLICY, "name": "N"}, SOURCE_REPLY, None, SOURCE_REPLY),
        remote_error=REMOTE_ERRORS["resource_not_found"],
        remote_error_at=1,
    ),
    "website_same_urls": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, POLICY, SOURCE_REPLY
    ),
    "website_same_urls_in_another_order": _edit(
        {"selection": _website(list(reversed(SAME_URLS))), "syncPolicy": EDIT_POLICY},
        SOURCE_REPLY,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_same_uri": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY, "uri": "https://example.com/docs"},
        SOURCE_REPLY,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_same_parameters": _edit(
        {
            "selection": _website(SAME_URLS),
            "syncPolicy": EDIT_POLICY,
            "providerParameters": {"depth": 2, "subdomains": False},
        },
        SOURCE_REPLY,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_same_metadata": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY, "metadata": {"syncPolicy": {"anything": 1}}},
        SOURCE_REPLY,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_new_urls": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, WORKFLOW, SOURCE_REPLY
    ),
    "website_new_urls_full_edit": _edit(
        {
            "expectedVersion": 3,
            "metadata": {"team": "docs"},
            "name": "Renamed",
            "providerParameters": {"depth": 5},
            "selection": _website(NEW_URLS),
            "status": "active",
            "syncAfterUpdate": True,
            "syncPolicy": EDIT_CUSTOM_POLICY,
            "uri": "https://example.com/new",
        },
        SOURCE_REPLY,
        WORKFLOW,
        SOURCE_SNAKE,
    ),
    "website_new_uri": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY, "uri": "https://example.com/other"},
        SOURCE_REPLY,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_new_parameters": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY, "providerParameters": {"depth": 9}},
        SOURCE_REPLY,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_new_metadata": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY, "metadata": {"team": "other"}},
        SOURCE_REPLY,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_source_in_error": _edit(
        {"selection": _website(SAME_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_ERROR, WORKFLOW, SOURCE_ERROR
    ),
    "website_initial_preview_same": _edit(
        {"selection": _website(["https://example.com/a/"]), "syncPolicy": EDIT_POLICY},
        SOURCE_INITIAL_PREVIEW,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_initial_preview_changed": _edit(
        {"selection": _website(["https://example.com/b"]), "syncPolicy": EDIT_POLICY},
        SOURCE_INITIAL_PREVIEW,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_crawled_same": _edit(
        {"selection": _website(["https://example.com/b", "https://example.com/a"]), "syncPolicy": EDIT_POLICY},
        SOURCE_CRAWLED,
        POLICY,
        SOURCE_REPLY,
    ),
    "website_crawled_changed": _edit(
        {"selection": _website(["https://example.com/a"]), "syncPolicy": EDIT_POLICY},
        SOURCE_CRAWLED,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_without_selection_record": _edit(
        {"selection": _website(["https://example.com/a"]), "syncPolicy": EDIT_POLICY},
        {**SOURCE_REPLY, "metadata": {}},
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "website_unknown_provider_kind": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_UNKNOWN_PROVIDER, WORKFLOW, SOURCE_REPLY
    ),
    "website_workflow_snake_case": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY},
        SOURCE_REPLY,
        {**WORKFLOW_SNAKE, "source_id": "src-1"},
        SOURCE_REPLY,
    ),
    "online_document_same": _edit(
        {"selection": _online_document("item-1"), "syncPolicy": EDIT_POLICY},
        SOURCE_ONLINE_DOCUMENT,
        POLICY,
        SOURCE_ONLINE_DOCUMENT,
    ),
    "online_document_changed": _edit(
        {"selection": _online_document("item-1", "item-2"), "syncPolicy": EDIT_POLICY, "metadata": {"a": 1}},
        SOURCE_ONLINE_DOCUMENT,
        {**WORKFLOW, "kind": "online-document-import"},
        SOURCE_ONLINE_DOCUMENT,
    ),
    "online_document_without_metadata": _edit(
        {"selection": _online_document("item-2"), "syncPolicy": EDIT_CUSTOM_POLICY},
        SOURCE_ONLINE_DOCUMENT,
        WORKFLOW,
        SOURCE_ONLINE_DOCUMENT,
    ),
    "online_drive_same": _edit(
        {"selection": _online_drive("file-1"), "syncPolicy": EDIT_POLICY},
        SOURCE_ONLINE_DRIVE,
        POLICY,
        SOURCE_ONLINE_DRIVE,
    ),
    "online_drive_changed": _edit(
        {"selection": _online_drive("file-2"), "syncPolicy": EDIT_POLICY, "name": "Drive"},
        SOURCE_ONLINE_DRIVE,
        WORKFLOW,
        SOURCE_ONLINE_DRIVE,
    ),
    "online_drive_on_unknown_provider_kind": _edit(
        {"selection": _online_drive("file-2"), "syncPolicy": EDIT_POLICY},
        SOURCE_UNKNOWN_PROVIDER,
        WORKFLOW,
        SOURCE_REPLY,
    ),
    "online_drive_marker_not_a_list": _edit(
        {"selection": _online_drive("file-1"), "syncPolicy": EDIT_POLICY},
        {**SOURCE_ONLINE_DRIVE, "metadata": {"providerKind": "online-drive", "__knowledgeFsProviderSelection": {}}},
        WORKFLOW,
        SOURCE_ONLINE_DRIVE,
    ),
}

EDIT_REFUSED: dict[str, ConsoleCase] = {
    "website_selection_on_online_document": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_ONLINE_DOCUMENT
    ),
    "online_document_selection_on_website": _edit(
        {"selection": _online_document("item-1"), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY
    ),
    "online_drive_selection_on_online_document": _edit(
        {"selection": _online_drive("file-1"), "syncPolicy": EDIT_POLICY}, SOURCE_ONLINE_DOCUMENT
    ),
    "import_for_another_source": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY},
        SOURCE_REPLY,
        {**WORKFLOW, "sourceId": "src-2"},
        SOURCE_REPLY,
    ),
    "import_without_source": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY},
        SOURCE_REPLY,
        {**WORKFLOW, "sourceId": None},
        SOURCE_REPLY,
    ),
    "import_rejected": replace(
        _edit({"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY),
        remote_error=REMOTE_ERRORS["rejected_409_failure"],
        remote_error_at=1,
    ),
    "reread_after_import_fails": replace(
        _edit({"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, WORKFLOW),
        remote_error=REMOTE_ERRORS["resource_not_found"],
        remote_error_at=2,
    ),
    "policy_read_rejected": replace(
        _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY),
        remote_error=REMOTE_ERRORS["rejected_403"],
        remote_error_at=1,
    ),
    "update_rejected": replace(
        _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY, POLICY),
        remote_error=REMOTE_ERRORS["rejected_409_failure"],
        remote_error_at=2,
    ),
    "policy_reply_invalid": _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY, {"revision": 0}),
    "import_reply_invalid": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, {"id": "w"}
    ),
    "current_source_invalid": _edit({"syncPolicy": EDIT_POLICY}, {**SOURCE_REPLY, "status": "deleted"}),
    "second_grant_refused": replace(
        _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY, POLICY),
        issuer_error=ISSUER_ERRORS["permission"],
        issuer_error_at=1,
    ),
    "import_grant_refused": replace(
        _edit({"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY),
        issuer_error=ISSUER_ERRORS["space_not_found"],
        issuer_error_at=1,
    ),
}

INVALID_INPUT: dict[str, ConsoleCase] = {
    "connections_limit_zero": _get(f"{CONNECTIONS}?limit=0", CONNECTION_PAGE),
    "connections_limit_too_large": _get(f"{CONNECTIONS}?limit=201", CONNECTION_PAGE),
    "connections_limit_text": _get(f"{CONNECTIONS}?limit=ten", CONNECTION_PAGE),
    "connections_empty_cursor": _get(f"{CONNECTIONS}?cursor=", CONNECTION_PAGE),
    "connections_cursor_too_long": _get(f"{CONNECTIONS}?cursor={'c' * 4097}", CONNECTION_PAGE),
    "connections_cursor_longest": _get(f"{CONNECTIONS}?cursor={'c' * 4096}", CONNECTION_PAGE),
    "connections_unknown_key": _get(f"{CONNECTIONS}?status=active", CONNECTION_PAGE),
    "connection_create_empty": _send("POST", CONNECTIONS, {}, CONNECTION),
    "connection_create_no_body": _send("POST", CONNECTIONS, None, CONNECTION),
    "connection_create_oauth": _send("POST", CONNECTIONS, {**CONNECTION_BODY, "authKind": "oauth2"}, CONNECTION),
    "connection_create_float_configuration": _send(
        "POST", CONNECTIONS, {**CONNECTION_BODY, "configuration": {"ratio": 0.5}}, CONNECTION
    ),
    "connection_create_long_name": _send("POST", CONNECTIONS, {**CONNECTION_BODY, "name": "n" * 161}, CONNECTION),
    "connection_create_longest_name": _send("POST", CONNECTIONS, {**CONNECTION_BODY, "name": "n" * 160}, CONNECTION),
    "connection_create_long_provider": _send(
        "POST", CONNECTIONS, {**CONNECTION_BODY, "providerId": "p" * 129}, CONNECTION
    ),
    "connection_create_extra": _send("POST", CONNECTIONS, {**CONNECTION_BODY, "scopes": []}, CONNECTION),
    "connection_create_credentials_list": _send(
        "POST", CONNECTIONS, {**CONNECTION_BODY, "credentials": []}, CONNECTION
    ),
    "connection_create_body_list": _send("POST", CONNECTIONS, [CONNECTION_BODY], CONNECTION),
    "connection_refresh_empty": _send("POST", REFRESH, {}, CONNECTION),
    "connection_refresh_zero": _send("POST", REFRESH, {"expectedVersion": 0}, CONNECTION),
    "connection_refresh_text": _send("POST", REFRESH, {"expectedVersion": "two"}, CONNECTION),
    "connection_refresh_extra": _send("POST", REFRESH, {"expectedVersion": 2, "force": True}, CONNECTION),
    "sources_limit_zero": _get(f"{SOURCES}?limit=0", SOURCE_PAGE),
    "sources_limit_too_large": _get(f"{SOURCES}?limit=101", SOURCE_PAGE),
    "sources_cursor_too_long": _get(f"{SOURCES}?cursor={'c' * 1001}", SOURCE_PAGE),
    "sources_empty_cursor": _get(f"{SOURCES}?cursor=", SOURCE_PAGE),
    "sources_unknown_key": _get(f"{SOURCES}?type=web", SOURCE_PAGE),
    "source_create_empty": _send("POST", SOURCES, {}, SOURCE_REPLY),
    "source_create_both_credentials": _send(
        "POST", SOURCES, {**CREATE_BODY, "credentials": {"apiKey": "k"}}, SOURCE_REPLY
    ),
    "source_create_unknown_type": _send("POST", SOURCES, {**CREATE_BODY, "type": "ftp"}, SOURCE_REPLY),
    "source_create_unknown_status": _send("POST", SOURCES, {**CREATE_BODY, "status": "deleted"}, SOURCE_REPLY),
    "source_create_empty_name": _send("POST", SOURCES, {**CREATE_BODY, "name": ""}, SOURCE_REPLY),
    "source_create_long_name": _send("POST", SOURCES, {**CREATE_BODY, "name": "n" * 201}, SOURCE_REPLY),
    "source_create_long_uri": _send("POST", SOURCES, {**CREATE_BODY, "uri": "u" * 4097}, SOURCE_REPLY),
    "source_create_scope_too_long": _send(
        "POST", SOURCES, {**CREATE_BODY, "permissionScope": ["s"] * 1001}, SOURCE_REPLY
    ),
    "source_create_extra": _send("POST", SOURCES, {**CREATE_BODY, "version": 1}, SOURCE_REPLY),
    "source_create_metadata_null": _send("POST", SOURCES, {**CREATE_BODY, "metadata": None}, SOURCE_REPLY),
    "edit_empty": _edit({}, SOURCE_REPLY),
    "edit_only_expected_version": _edit({"expectedVersion": 3}, SOURCE_REPLY),
    "edit_only_sync_after_update": _edit({"syncAfterUpdate": True}, SOURCE_REPLY),
    "edit_expected_version_zero": _edit({"expectedVersion": 0, "name": "N"}, SOURCE_REPLY),
    "edit_metadata_parameters": _edit({"metadata": {"parameters": {}}}, SOURCE_REPLY),
    "edit_selection_without_policy": _edit({"selection": _website(NEW_URLS)}, SOURCE_REPLY),
    "edit_selection_unknown_kind": _edit(
        {"selection": {"kind": "upload", "sourceUrls": NEW_URLS}, "syncPolicy": EDIT_POLICY}, SOURCE_REPLY
    ),
    "edit_selection_no_urls": _edit({"selection": _website([]), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY),
    "edit_selection_too_many_urls": _edit(
        {"selection": _website([f"https://e.com/{index}" for index in range(201)]), "syncPolicy": EDIT_POLICY},
        SOURCE_REPLY,
    ),
    "edit_selection_no_items": _edit(
        {"selection": {"kind": "online_drive", "items": []}, "syncPolicy": EDIT_POLICY}, SOURCE_REPLY
    ),
    "edit_selection_extra": _edit(
        {"selection": {**_website(NEW_URLS), "pages": []}, "syncPolicy": EDIT_POLICY}, SOURCE_REPLY
    ),
    "edit_policy_custom_without_interval": _edit({"syncPolicy": {"enabled": True, "mode": "custom"}}, SOURCE_REPLY),
    "edit_policy_interval_with_seconds": _edit(
        {"syncPolicy": {"customIntervalSeconds": 3600, "enabled": True, "mode": "interval"}}, SOURCE_REPLY
    ),
    "edit_policy_interval_too_short": _edit(
        {"syncPolicy": {"customIntervalSeconds": 3599, "enabled": True, "mode": "custom"}}, SOURCE_REPLY
    ),
    "edit_policy_unknown_mode": _edit({"syncPolicy": {"enabled": True, "mode": "daily"}}, SOURCE_REPLY),
    "edit_policy_extra": _edit({"syncPolicy": {**EDIT_POLICY, "expectedRevision": 1}}, SOURCE_REPLY),
    "edit_parameters_empty_key": _edit({"providerParameters": {"": 1}}, SOURCE_REPLY),
    "edit_parameters_long_key": _edit({"providerParameters": {"k" * 256: 1}}, SOURCE_REPLY),
    "edit_parameters_longest_key": _edit({"providerParameters": {"k" * 255: 1}}, SOURCE_REPLY),
    "edit_parameters_nested": _edit({"providerParameters": {"a": {"b": 1}}}, SOURCE_REPLY),
    "edit_parameters_null_value": _edit({"providerParameters": {"a": None}}, SOURCE_REPLY),
    "edit_parameters_too_many": _edit(
        {"providerParameters": {f"k{index}": index for index in range(51)}}, SOURCE_REPLY
    ),
    "edit_unknown_status": _edit({"status": "deleted"}, SOURCE_REPLY),
    "edit_extra": _edit({"name": "N", "type": "web"}, SOURCE_REPLY),
    "edit_null_name_only": _edit({"name": None}, SOURCE_REPLY),
    "delete_without_body": replace(_delete(), body=None),
    "delete_empty_body": _delete({}),
    "delete_revision_zero": _delete({"expectedRevision": 0}),
    "delete_extra": _delete({"expectedRevision": 3, "force": True}),
    "delete_unknown_documents": _delete(query="?documents=archive"),
    "delete_unknown_query_key": _delete(query="?mode=keep"),
    "delete_without_key": replace(_delete(), headers=()),
    "delete_short_key": replace(_delete(), headers=(("Idempotency-Key", "short"),)),
    "delete_spaced_key": replace(_delete(), headers=(("Idempotency-Key", " source-key-1"),)),
    "delete_bad_query_and_key": replace(_delete(query="?documents=archive"), headers=()),
    "delete_bad_body_and_key": replace(_delete({}), headers=()),
    "sync_without_key": _send("POST", SYNC, None, WORKFLOW),
    "sync_long_key": replace(_send("POST", SYNC, None, WORKFLOW), headers=(("Idempotency-Key", "k" * 256),)),
    "sync_longest_key": replace(_send("POST", SYNC, None, WORKFLOW), headers=(("Idempotency-Key", "k" * 255),)),
    "sync_policy_update_empty": _send("PUT", SYNC_POLICY, {}, POLICY),
    "sync_policy_update_without_revision": _send("PUT", SYNC_POLICY, _without(POLICY_BODY, "expectedRevision"), POLICY),
    "sync_policy_update_negative_revision": _send("PUT", SYNC_POLICY, {**POLICY_BODY, "expectedRevision": -1}, POLICY),
    "sync_policy_update_source_version_zero": _send(
        "PUT", SYNC_POLICY, {**POLICY_BODY, "expectedSourceVersion": 0}, POLICY
    ),
    "sync_policy_update_custom_without_interval": _send("PUT", SYNC_POLICY, {**POLICY_BODY, "mode": "custom"}, POLICY),
    "sync_policy_update_interval_too_long": _send(
        "PUT", SYNC_POLICY, {**POLICY_BODY, "mode": "custom", "customIntervalSeconds": 2_592_001}, POLICY
    ),
    "sync_policy_update_extra": _send("PUT", SYNC_POLICY, {**POLICY_BODY, "id": "p"}, POLICY),
}

BAD_REPLY: dict[str, ConsoleCase] = {
    "providers_null": _get(PROVIDERS, None),
    "providers_without_items": _get(PROVIDERS, {}),
    "providers_unknown_auth_kind": _get(PROVIDERS, {"items": [{**PROVIDER, "authKinds": ["basic"]}]}),
    "providers_unknown_capability": _get(PROVIDERS, {"items": [{**PROVIDER, "capabilities": ["sql"]}]}),
    "providers_field_unknown_type": _get(
        PROVIDERS,
        {"items": [{**PROVIDER, "configuration": [{"name": "n", "required": True, "secret": False, "type": "list"}]}]},
    ),
    "providers_field_unknown_format": _get(
        PROVIDERS,
        {
            "items": [
                {
                    **PROVIDER,
                    "configuration": [
                        {"format": "email", "name": "n", "required": True, "secret": False, "type": "string"}
                    ],
                }
            ]
        },
    ),
    "providers_without_display_name": _get(PROVIDERS, {"items": [_without(PROVIDER, "displayName")]}),
    "connections_null": _get(CONNECTIONS, None),
    "connections_unknown_status": _get(CONNECTIONS, {"items": [{**CONNECTION, "status": "paused"}]}),
    "connections_float_configuration": _get(CONNECTIONS, {"items": [{**CONNECTION, "configuration": {"ratio": 0.5}}]}),
    "connections_version_zero": _get(CONNECTIONS, {"items": [{**CONNECTION, "version": 0}]}),
    "connections_cursor_number": _get(CONNECTIONS, {"items": [], "nextCursor": 7}),
    "connection_create_list": _send("POST", CONNECTIONS, CONNECTION_BODY, [CONNECTION]),
    "connection_create_without_scopes": _send("POST", CONNECTIONS, CONNECTION_BODY, _without(CONNECTION, "scopes")),
    "connection_refresh_null": _send("POST", REFRESH, {"expectedVersion": 2}, None),
    "sources_null": _get(SOURCES, None),
    "sources_unknown_type": _get(SOURCES, {"items": [{**SOURCE_REPLY, "type": "ftp"}]}),
    "sources_without_items": _get(SOURCES, {"nextCursor": None}),
    "source_null": _get(SOURCE, None),
    "source_text": _get(SOURCE, "source"),
    "source_version_zero": _get(SOURCE, {**SOURCE_REPLY, "version": 0}),
    "source_metadata_null": _get(SOURCE, {**SOURCE_REPLY, "metadata": None}),
    "source_without_scope": _get(SOURCE, _without(SOURCE_REPLY, "permissionScope")),
    "source_unknown_status": _get(SOURCE, {**SOURCE_REPLY, "status": "deleted"}),
    "source_created_at_invalid": _get(SOURCE, {**SOURCE_REPLY, "createdAt": "yesterday"}),
    "source_policy_unknown_mode": _get(SOURCE, {**SOURCE_REPLY, "syncPolicy": {**POLICY, "mode": "daily"}}),
    "source_policy_revision_zero": _get(SOURCE, {**SOURCE_REPLY, "syncPolicy": {**POLICY, "revision": 0}}),
    "source_workflow_invalid": _get(SOURCE, {**SOURCE_REPLY, "syncWorkflow": {"id": "w"}}),
    "source_credential_configured_text": _get(SOURCE, {**SOURCE_REPLY, "credentialConfigured": "maybe"}),
    "source_create_null": _send("POST", SOURCES, CREATE_BODY, None),
    "edit_reply_null": _edit({"name": "N"}, None),
    "edit_reply_invalid": _edit({"name": "N"}, {**SOURCE_REPLY, "type": "ftp"}),
    "edit_reread_invalid": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, WORKFLOW, None
    ),
    "delete_null": _delete(reply=None),
    "delete_unknown_target": _delete(reply={**DELETION_ACCEPTED, "job": {**DELETION_JOB, "targetType": "chunk"}}),
    "delete_unknown_mode": _delete(reply={**DELETION_ACCEPTED, "job": {**DELETION_JOB, "mode": "archive"}}),
    "delete_without_status_url": _delete(reply={"job": DELETION_JOB}),
    "test_null": _send("POST", TEST, None, None),
    "test_without_valid": _send("POST", TEST, None, {}),
    "test_valid_text": _send("POST", TEST, None, {"valid": "maybe"}),
    "test_unknown_code": _send("POST", TEST, None, {"valid": False, "code": "NOT_A_CODE"}),
    "test_unknown_code_beside_failure": _send(
        "POST", TEST, None, {"valid": False, "failure": FAILURE, "code": "X", "error": "raw"}
    ),
    "test_failure_invalid": _send("POST", TEST, None, {"valid": False, "failure": {"code": "NOT_A_CODE"}}),
    "sync_null": _send("POST", SYNC, None, None, idempotent=True),
    "sync_without_checkpoint": _send("POST", SYNC, None, _without(WORKFLOW, "checkpoint"), idempotent=True),
    "sync_attempts_zero": _send("POST", SYNC, None, {**WORKFLOW, "maxExecutionAttempts": 0}, idempotent=True),
    "sync_negative_progress": _send("POST", SYNC, None, {**WORKFLOW, "progressFailed": -1}, idempotent=True),
    "sync_unknown_error_code": _send("POST", SYNC, None, {**WORKFLOW, "lastErrorCode": "NOT_A_CODE"}, idempotent=True),
    "sync_state_number": _send("POST", SYNC, None, {**WORKFLOW, "state": 1}, idempotent=True),
    "sync_policy_null": _get(SYNC_POLICY, None),
    "sync_policy_unknown_mode": _get(SYNC_POLICY, {**POLICY, "mode": "daily"}),
    "sync_policy_source_version_zero": _get(SYNC_POLICY, {**POLICY, "expectedSourceVersion": 0}),
    "sync_policy_without_updated_at": _get(SYNC_POLICY, _without(POLICY, "updatedAt")),
    "sync_policy_update_list": _send("PUT", SYNC_POLICY, POLICY_BODY, [POLICY]),
}

# One request per route, for the failures every route shares.
ROUTES: dict[str, ConsoleCase] = {
    "providers": _get(PROVIDERS, PROVIDERS_REPLY),
    "connections": _get(CONNECTIONS, CONNECTION_PAGE),
    "connection_create": _send("POST", CONNECTIONS, CONNECTION_BODY, CONNECTION),
    "connection_refresh": _send("POST", REFRESH, {"expectedVersion": 2}, CONNECTION),
    "sources": _get(SOURCES, SOURCE_PAGE),
    "source_create": _send("POST", SOURCES, CREATE_BODY, SOURCE_REPLY),
    "source": _get(SOURCE, SOURCE_REPLY),
    "source_edit": _edit({"name": "N"}, SOURCE_REPLY),
    "source_edit_with_policy": _edit({"syncPolicy": EDIT_POLICY}, SOURCE_REPLY, POLICY, SOURCE_REPLY),
    "source_edit_with_import": _edit(
        {"selection": _website(NEW_URLS), "syncPolicy": EDIT_POLICY}, SOURCE_REPLY, WORKFLOW, SOURCE_REPLY
    ),
    "source_delete": _delete(),
    "source_test": _send("POST", TEST, None, {"valid": True}),
    "source_sync": _send("POST", SYNC, None, WORKFLOW, idempotent=True),
    "sync_policy": _get(SYNC_POLICY, POLICY),
    "sync_policy_update": _send("PUT", SYNC_POLICY, POLICY_BODY, POLICY),
}


def _cases() -> Iterator[tuple[str, ConsoleCase]]:
    for group, table in (
        ("success", SUCCESS),
        ("edit", EDIT),
        ("edit_refused", EDIT_REFUSED),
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
    # An edit that imports again asks three times: the source, the import, the source again.
    reimport = ROUTES["source_edit_with_import"]
    for step in (1, 2):
        for name, issuer_error in ISSUER_ERRORS.items():
            yield (
                f"reimport_step_{step}/issuer_error/{name}",
                replace(reimport, issuer_error=issuer_error, issuer_error_at=step),
            )
        for name, remote_error in REMOTE_ERRORS.items():
            yield (
                f"reimport_step_{step}/remote_error/{name}",
                replace(reimport, remote_error=remote_error, remote_error_at=step),
            )


CASES: dict[str, ConsoleCase] = dict(_cases())
