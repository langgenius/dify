from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol

import pytest
from flask import Flask
from flask_restx import Resource
from pydantic import BaseModel, ValidationError

from controllers.service_api.knowledge_fs import resources
from controllers.service_api.knowledge_fs.error import (
    KnowledgeFSServiceInvalidRequestHTTPError,
    KnowledgeFSServiceUpstreamUnavailableHTTPError,
)
from enums import DeploymentEdition
from fields.knowledge_fs.documents import KnowledgeFSBulkDocumentDeletePayload, KnowledgeFSLogicalDocumentDeletePayload
from fields.knowledge_fs.idempotency import KnowledgeFSIdempotencyHeader
from libs.exception import BaseHTTPException
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.product_dto import (
    KnowledgeFSAdmittedQueryRequest,
    KnowledgeFSBulkJobResponse,
    KnowledgeFSCrawlPreviewSelectionPayload,
    KnowledgeFSDocumentCompilationJobResponse,
    KnowledgeFSDocumentReindexPayload,
    KnowledgeFSQueryCreatePayload,
    KnowledgeFSServiceSourceConnectionCreatePayload,
    KnowledgeFSServiceSourceCreatePayload,
    KnowledgeFSServiceSourceUpdatePayload,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import (
    FakeComponent,
    FakeRuntime,
    Recorder,
    invocation,
    narrowed,
)
from tests.unit_tests.conftest import app as app  # noqa: PLC0414

_NOW = "2026-09-17T00:00:00Z"
_FAILURE = {
    "code": "KNOWLEDGE_FS_RATE_LIMITED",
    "category": "rate_limit",
    "message": "untrusted provider message",
    "retryPolicy": "manual",
}


@pytest.fixture(autouse=True)
def _enabled_knowledge_fs(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        KNOWLEDGE_FS_ENABLED=True,
        KNOWLEDGE_FS_COMMUNITY_DEV_ENABLED=True,
    )


class _ReadResource(Protocol):
    def get(self, *args: str) -> object: ...


def _job() -> dict[str, object]:
    return {
        "id": "job-1",
        "knowledgeSpaceId": "space-1",
        "checkpoint": "requested",
        "runState": "queued",
        "targetId": "document-1",
        "targetType": "logical_document",
        "createdAt": _NOW,
        "updatedAt": _NOW,
    }


def _workflow() -> dict[str, object]:
    return {
        "id": "run-1",
        "knowledgeSpaceId": "space-1",
        "sourceId": "source-1",
        "kind": "source-sync",
        "state": "queued",
        "checkpoint": "queued",
        "executionAttempts": 0,
        "maxExecutionAttempts": 3,
        "progressCompleted": 0,
        "progressFailed": 0,
        "progressSkipped": 0,
        "createdAt": _NOW,
        "updatedAt": _NOW,
    }


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> FakeRuntime:
    value = FakeRuntime(facade=FakeComponent(execute_service=Recorder()))
    profile = KnowledgeFSServiceApiProfile(
        tenant_id="tenant-1",
        control_space_id="control-1",
        api_token_id="token-1",
        principal_id="principal-1",
        knowledge_space_id="space-1",
        knowledge_space_revision=1,
        membership_epoch=1,
        space_acl_epoch=1,
        external_access_epoch=1,
        content_policy_revision=1,
    )
    monkeypatch.setattr(resources, "_runtime", lambda: value)
    monkeypatch.setattr(resources, "_profile", lambda *_args, **_kwargs: profile)
    return value


@pytest.mark.parametrize("bad", [" leading-key", "trailing-key ", "newline\nkey", "tab\tkey", "unicode-键", "nul\0key"])
def test_idempotency_header_rejects_invalid_wire_values(bad: str) -> None:
    with pytest.raises(ValidationError):
        KnowledgeFSIdempotencyHeader.model_validate({"Idempotency-Key": bad})


def test_utf8_budget_is_identical_for_admission_and_stream() -> None:
    within = "汉" * 5461 + "a"
    assert len(within.encode()) == 16384
    assert KnowledgeFSQueryCreatePayload(query=within).query == within
    assert KnowledgeFSAdmittedQueryRequest(query=within, knowledgeSpaceId="space-1").query == within
    for model, extra in [
        (KnowledgeFSQueryCreatePayload, dict[str, str]()),
        (KnowledgeFSAdmittedQueryRequest, {"knowledgeSpaceId": "space-1"}),
    ]:
        with pytest.raises(ValidationError):
            model.model_validate({"query": within + "a", **extra})


def test_public_batches_bound_manifest_before_remote_calls() -> None:
    documents = [{"documentId": str(index), "expectedRevision": 1} for index in range(101)]
    KnowledgeFSBulkDocumentDeletePayload.model_validate({"documents": documents[:100]})
    with pytest.raises(ValidationError):
        KnowledgeFSBulkDocumentDeletePayload.model_validate({"documents": documents})
    with pytest.raises(ValidationError):
        KnowledgeFSDocumentReindexPayload.model_validate({"documentIds": [str(index) for index in range(101)]})


@pytest.mark.parametrize(
    "payload", [{"selection": {}}, {"syncPolicy": {}}, {"metadata": {"syncPolicy": {"everyHours": 24}}}]
)
def test_service_source_update_does_not_advertise_console_only_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        KnowledgeFSServiceSourceUpdatePayload.model_validate({"name": "edited", **payload})


def test_service_sources_retain_managed_credentials_and_scope_boundaries() -> None:
    source = {"name": "source", "type": "web", "uri": "https://example.com"}
    for extra in [{"credentials": {"secret": "not-allowed"}}, {"permissionScope": ["scope-a"]}]:
        with pytest.raises(ValidationError):
            KnowledgeFSServiceSourceCreatePayload.model_validate({**source, **extra})
    assert KnowledgeFSServiceSourceCreatePayload.model_validate(source).permission_scope == []
    with pytest.raises(ValidationError):
        KnowledgeFSServiceSourceConnectionCreatePayload.model_validate(
            {"name": "binding", "providerId": "plugin-daemon-website", "credentials": {"apiKey": "secret"}}
        )


def test_compilation_and_bulk_failures_survive_safe_serialization() -> None:
    compilation = KnowledgeFSDocumentCompilationJobResponse.model_validate(
        {
            "id": "job-1",
            "knowledgeSpaceId": "space-1",
            "documentAssetId": "asset-1",
            "stage": "failed",
            "createdAt": 1,
            "updatedAt": 2,
            "version": 1,
            "failure": _FAILURE,
        }
    ).model_dump(mode="json")
    assert compilation["failure"]["code"] == "KNOWLEDGE_FS_RATE_LIMITED"
    assert "untrusted" not in compilation["failure"]["message"]
    bulk = KnowledgeFSBulkJobResponse.model_validate(
        {
            "id": "bulk-1",
            "knowledgeSpaceId": "space-1",
            "createdAt": _NOW,
            "updatedAt": _NOW,
            "type": "document_reindex",
            "status": "failed",
            "totalItems": 1,
            "completedItems": 0,
            "canceledItems": 0,
            "failedItems": 1,
            "failedItemIds": ["document-1"],
            "failures": [
                {
                    "documentId": "document-1",
                    "jobId": "job-1",
                    "errorCode": "KNOWLEDGE_FS_RATE_LIMITED",
                    "errorMessage": "Safe error",
                    "failure": _FAILURE,
                }
            ],
        }
    ).model_dump(mode="json")
    assert bulk["failures"][0]["job_id"] == "job-1"
    assert bulk["failures"][0]["failure"]["code"] == "KNOWLEDGE_FS_RATE_LIMITED"


def test_logical_read_exposes_current_cas_and_pagination(runtime: FakeRuntime) -> None:
    raw = {
        "id": "doc-1",
        "knowledgeSpaceId": "space-1",
        "active": None,
        "rowVersion": 7,
        "title": "Document",
        "status": "pending",
        "userMetadata": {"team": "docs"},
        "createdAt": _NOW,
        "updatedAt": _NOW,
    }
    runtime.facade.execute_service.return_value = {"items": [raw], "nextCursor": "next"}
    with Flask(__name__).test_request_context("/?limit=17&cursor=prev"):
        result = resources.KnowledgeFSServiceLogicalDocumentsApi().get("control-1")
    assert isinstance(result, dict)
    documents = result["data"]
    assert isinstance(documents, list)
    document = documents[0]
    assert isinstance(document, dict)
    assert document["row_version"] == 7
    assert document["id"] == "doc-1"
    assert runtime.facade.execute_service.last_call.kwargs["query"] == (("limit", "17"), ("cursor", "prev"))


def test_logical_delete_uses_row_version_and_public_deletion_status(
    runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_config_overrides(monkeypatch, SERVICE_API_URL="https://api.example/v1")
    runtime.facade.execute_service.return_value = {
        "job": _job(),
        "statusUrl": "http://internal/deletion-jobs/job-1",
    }

    with Flask(__name__).test_request_context(
        "/",
        method="DELETE",
        json={"expectedRevision": 0},
        headers={"Idempotency-Key": "logical-delete-1"},
    ):
        result, status, headers = resources.KnowledgeFSServiceLogicalDocumentApi().delete("control-1", "document-1")

    assert status == 202
    assert isinstance(result, dict)
    job = result["job"]
    assert isinstance(job, dict)
    assert job["target_type"] == "logical_document"
    assert headers["Location"] == "https://api.example/v1/knowledge-fs/spaces/control-1/deletion-jobs/job-1"
    assert result["status_url"] == headers["Location"]
    kwargs = runtime.facade.execute_service.last_call.kwargs
    assert kwargs["operation_id"] == "deleteLogicalDocument"
    assert kwargs["resource_id"] == "document-1"
    assert kwargs["path_parameters"] == (("documentId", "document-1"),)
    assert kwargs["headers"] == (("Idempotency-Key", "logical-delete-1"),)
    assert isinstance(kwargs["payload"], KnowledgeFSLogicalDocumentDeletePayload)
    assert kwargs["payload"].expected_revision == 0


def test_deletion_links_and_partial_batch_results_stay_on_public_origin(
    runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_config_overrides(monkeypatch, SERVICE_API_URL="https://api.example/v1")
    accepted = {"documentId": "document-1", "job": _job(), "statusUrl": "http://internal/deletion-jobs/job-1"}
    runtime.facade.execute_service.return_value = {
        "items": [accepted],
        "total": 2,
        "batchId": "batch-1",
        "statusUrl": "http://internal/batches/batch-1",
        "results": [
            {**accepted, "status": "accepted"},
            {
                "documentId": "document-2",
                "status": "rejected",
                "error": {"code": "CONFLICT", "message": "Safe", "retryable": False},
            },
        ],
    }
    with Flask(__name__).test_request_context(
        "/",
        method="DELETE",
        json={"documents": [{"documentId": "document-1", "expectedRevision": 1}]},
        headers={"Idempotency-Key": "delete-once"},
    ):
        result, status, headers = resources.KnowledgeFSServiceBulkDocumentsApi().delete("control-1")
    assert status == 202
    assert headers["Location"] == "https://api.example/v1/knowledge-fs/spaces/control-1/deletion-batches/batch-1"
    assert isinstance(result, dict)
    results = result["results"]
    assert isinstance(results, list)
    rejected_result = results[1]
    assert isinstance(rejected_result, dict)
    assert rejected_result["status"] == "rejected"
    accepted_result = results[0]
    assert isinstance(accepted_result, dict)
    assert accepted_result["status_url"] == "https://api.example/v1/knowledge-fs/spaces/control-1/deletion-jobs/job-1"
    assert "internal" not in str(result)


@pytest.mark.parametrize("kind", ["pages", "files"])
def test_legacy_source_import_adapts_coordinates_and_admits_durable_workflow(runtime: FakeRuntime, kind: str) -> None:
    runtime.facade.execute_service.return_value = _workflow()
    if kind == "pages":
        payload = {"pages": [{"workspaceId": "ws-1", "pageId": "page-1", "type": "page"}]}
        resource = resources.KnowledgeFSServiceSourcePageImportApi()
        coordinate = '["ws-1","page-1"]'
    else:
        payload = {"files": [{"bucket": "bucket-1", "id": "file-1", "name": "file.txt"}]}
        resource = resources.KnowledgeFSServiceSourceFileImportApi()
        coordinate = '["bucket-1","file-1"]'
    with Flask(__name__).test_request_context(
        "/", method="POST", json=payload, headers={"Idempotency-Key": "import-once"}
    ):
        result, status = resource.post("control-1", "source-1")
    assert status == 202
    assert isinstance(result, dict)
    assert result["id"] == "run-1"
    kwargs = runtime.facade.execute_service.last_call.kwargs
    assert kwargs["operation_id"] == "importSourceWorkflow"
    assert kwargs["headers"] == (("Idempotency-Key", "import-once"),)
    forwarded = narrowed(kwargs["payload"], BaseModel).model_dump(mode="json", by_alias=True)
    assert forwarded["items"][0]["providerItemId"] == coordinate


def test_malformed_upstream_is_502_and_invalid_input_is_400_without_input_echo(runtime: FakeRuntime) -> None:
    runtime.facade.execute_service.return_value = dict[str, object]()
    with Flask(__name__).test_request_context("/"):
        with pytest.raises(KnowledgeFSServiceUpstreamUnavailableHTTPError):
            resources.KnowledgeFSServiceLogicalDocumentApi().get("control-1", "doc-1")
    runtime.facade.execute_service.calls.clear()
    with Flask(__name__).test_request_context("/?limit=private-invalid-value"):
        with pytest.raises(KnowledgeFSServiceInvalidRequestHTTPError) as caught:
            resources.KnowledgeFSServiceLogicalDocumentsApi().get("control-1")
    assert "private-invalid-value" not in str(caught.value.data)
    assert runtime.facade.execute_service.calls == []


def test_resume_binds_original_task_and_processing_history_preserves_superseded(runtime: FakeRuntime) -> None:
    runtime.facade.execute_service.return_value = {
        "items": [
            {
                "id": "attempt-1",
                "documentId": "doc-1",
                "documentRevision": 1,
                "knowledgeSpaceId": "space-1",
                "state": "superseded",
                "stage": "queued",
                "progressPercent": 0,
                "createdAt": _NOW,
                "updatedAt": _NOW,
            }
        ]
    }
    with Flask(__name__).test_request_context("/"):
        response = resources.KnowledgeFSServiceDocumentProcessingTasksApi().get("control-1", "doc-1")
    assert isinstance(response, dict)
    tasks = response["data"]
    assert isinstance(tasks, list)
    task = tasks[0]
    assert isinstance(task, dict)
    assert task["state"] == "superseded"
    assert runtime.facade.execute_service.last_call.kwargs["resource_id"] == "doc-1"
    runtime.facade.execute_service.return_value = {
        "id": "task-1",
        "knowledgeSpaceId": "space-1",
        "query": "q",
        "cost": dict[str, object](),
        "metadata": dict[str, object](),
        "stage": "retrieving",
        "createdAt": 1,
        "updatedAt": 2,
    }
    with Flask(__name__).test_request_context("/", method="POST"):
        response = resources.KnowledgeFSServiceResearchTaskResumeApi().post("control-1", "task-1")
    assert isinstance(response, dict)
    assert response["id"] == "task-1"
    assert runtime.facade.execute_service.last_call.kwargs["operation_id"] == "resumeResearchTask"
    assert runtime.facade.execute_service.last_call.kwargs["resource_id"] == "task-1"


@pytest.mark.parametrize("status", [503, 504])
def test_service_preserves_temporary_failure_status_and_safe_violations(status: Literal[503, 504]) -> None:
    from services.knowledge_fs.errors import KnowledgeFSProductRequestRejectedError

    @resources._service_api_errors
    def rejected() -> None:
        raise KnowledgeFSProductRequestRejectedError(
            status_code=status,
            violations=[{"field": ["query"], "type": "too_long"}],
        )

    with pytest.raises(BaseHTTPException) as error:
        rejected()
    assert error.value.code == status
    assert error.value.data is not None
    assert error.value.data["violations"] == [{"field": ["query"], "type": "too_long"}]


def test_service_image_upload_uses_authenticated_profile_and_typed_response(runtime: FakeRuntime) -> None:
    import io

    upload = Recorder({"upload_file_id": "image-1", "byte_size": 8, "mime_type": "image/png"})
    runtime.query_images = FakeComponent(upload=upload)
    with Flask(__name__).test_request_context("/", method="POST", data={"file": (io.BytesIO(b"fakepng"), "image.png")}):
        response, status = resources.KnowledgeFSServiceQueryImagesApi().post("control-1")
    assert status == 201
    assert response == {"upload_file_id": "image-1", "byte_size": 8, "mime_type": "image/png"}
    assert narrowed(upload.last_call.kwargs["profile"], KnowledgeFSServiceApiProfile).tenant_id == "tenant-1"
    assert upload.last_call.kwargs["filename"] == "image.png"
    assert upload.last_call.kwargs["mime_type"] == "image/png"


def test_image_admission_checks_ownership_before_issuing_a_capability(runtime: FakeRuntime) -> None:
    from services.knowledge_fs.errors import KnowledgeFSQueryImageError

    runtime.broker = FakeComponent(issue_service=Recorder())
    validator = Recorder(raises=KnowledgeFSQueryImageError("QUERY_IMAGE_NOT_FOUND", "Query image was not found"))
    runtime.query_images = FakeComponent(validate_references=validator)
    with Flask(__name__).test_request_context(
        "/",
        method="POST",
        json={"queryImages": [{"uploadFileId": "b3d672a0-f379-4c3a-ad89-6eac80aa3efd"}]},
    ):
        with pytest.raises(BaseHTTPException) as error:
            resources.KnowledgeFSServiceQueryAdmissionApi().post("control-1")
    assert error.value.code == 422
    assert error.value.data is not None
    assert error.value.data["violations"] == [{"field": ["queryImages"], "type": "QUERY_IMAGE_NOT_FOUND"}]
    assert runtime.broker.issue_service.calls == []
    assert len(validator.calls) == 1


def test_atomic_crawl_edit_rejects_inline_document_content() -> None:
    from services.knowledge_fs.product_dto import KnowledgeFSCrawlImportPayload

    payload = {
        "sourceUrls": ["https://example.com/a"],
        "pages": [{"sourceUrl": "https://example.com/a", "content": "document"}],
    }
    assert KnowledgeFSCrawlImportPayload.model_validate(payload).pages is not None
    with pytest.raises(ValidationError):
        KnowledgeFSCrawlImportPayload.model_validate(
            {
                **payload,
                "sourceUpdate": {"expectedVersion": 3},
                "desiredSyncPolicy": {"enabled": False, "mode": "manual"},
            }
        )


@pytest.mark.parametrize(
    ("controller", "arguments", "operation", "resource_id", "path_parameters"),
    [
        (
            resources.KnowledgeFSServiceDeletionJobApi,
            ("control-1", "job-1"),
            "getDeletionJob",
            "job-1",
            (("jobId", "job-1"),),
        ),
        (
            resources.KnowledgeFSServiceSettingsMigrationApi,
            ("control-1", "migration-1"),
            "getProfileMigration",
            None,
            (("migrationId", "migration-1"),),
        ),
        (
            resources.KnowledgeFSServiceSourceSyncPolicyApi,
            ("control-1", "source-1"),
            "getSourceSyncPolicy",
            "source-1",
            (("sourceId", "source-1"),),
        ),
        (
            resources.KnowledgeFSServiceSourceWorkflowApi,
            ("control-1", "run-1"),
            "getSourceWorkflow",
            "run-1",
            (("runId", "run-1"),),
        ),
        (
            resources.KnowledgeFSServiceDocumentProcessingTaskApi,
            ("control-1", "document-1", "task-1"),
            "getDocumentProcessingTask",
            "task-1",
            (("documentId", "document-1"), ("taskId", "task-1")),
        ),
    ],
)
def test_recovery_reads_keep_the_authorized_space_and_child_resource_binding(
    runtime: FakeRuntime,
    monkeypatch: pytest.MonkeyPatch,
    controller: Callable[[], _ReadResource],
    arguments: tuple[str, ...],
    operation: str,
    resource_id: str | None,
    path_parameters: tuple[tuple[str, str], ...],
) -> None:
    profile = object()
    authorize = Recorder(profile)
    monkeypatch.setattr(resources, "_profile", authorize)
    monkeypatch.setattr(resources, "_dump_response", lambda _schema, raw: raw)
    upstream = {"id": resource_id}
    runtime.facade.execute_service.return_value = upstream
    with Flask(__name__).test_request_context("/", method="GET"):
        assert controller().get(*arguments) is upstream
    assert authorize.calls == [invocation(runtime, operation_id=operation, control_space_id="control-1")]
    call = runtime.facade.execute_service.last_call.kwargs
    assert call["profile"] is profile
    assert call["operation_id"] == operation
    assert call["resource_id"] == resource_id
    assert call["path_parameters"] == path_parameters


def test_source_workflow_history_keeps_source_filter_and_bounded_pagination(
    runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resources, "_dump_response", lambda _schema, raw: raw)
    with Flask(__name__).test_request_context("/?source_id=source-1&cursor=next-page&limit=25"):
        resources.KnowledgeFSServiceSourceWorkflowsApi().get("control-1")
    call = runtime.facade.execute_service.last_call.kwargs
    assert call["operation_id"] == "listSourceWorkflows"
    query = call["query"]
    assert isinstance(query, tuple)
    assert dict(query) == {"sourceId": "source-1", "cursor": "next-page", "limit": "25"}


def test_preview_selection_is_a_durable_idempotent_import_admission(runtime: FakeRuntime) -> None:
    runtime.facade.execute_service.return_value = _workflow()
    with Flask(__name__).test_request_context(
        "/",
        method="POST",
        json={"pageIds": ["page-1"]},
        headers={"Idempotency-Key": "selection-request-1"},
    ):
        result, status = resources.KnowledgeFSServiceCrawlPreviewSelectionApi().post("control-1", "run-1")
    assert status == 202
    assert isinstance(result, dict)
    assert result["id"] == "run-1"
    call = runtime.facade.execute_service.last_call.kwargs
    assert call["operation_id"] == "selectCrawlPreviewPages"
    assert call["resource_id"] == "run-1"
    assert call["headers"] == (("Idempotency-Key", "selection-request-1"),)
    assert narrowed(call["payload"], KnowledgeFSCrawlPreviewSelectionPayload).page_ids == ["page-1"]


@pytest.mark.parametrize(
    ("controller", "method", "arguments", "operation", "body", "resource_id", "path_parameters", "requires_key"),
    [
        (
            resources.KnowledgeFSServiceSourceSyncApi,
            resources.KnowledgeFSServiceSourceSyncApi.post,
            ("control-1", "source-1"),
            "syncSource",
            None,
            "source-1",
            (("sourceId", "source-1"),),
            True,
        ),
        (
            resources.KnowledgeFSServiceSourceCrawlPreviewApi,
            resources.KnowledgeFSServiceSourceCrawlPreviewApi.post,
            ("control-1", "source-1"),
            "previewSourceCrawl",
            None,
            "source-1",
            (("sourceId", "source-1"),),
            True,
        ),
        (
            resources.KnowledgeFSServiceSourceCrawlImportApi,
            resources.KnowledgeFSServiceSourceCrawlImportApi.post,
            ("control-1", "source-1"),
            "importSelectedSourceCrawl",
            {"sourceUrls": ["https://example.com/a"]},
            "source-1",
            (("sourceId", "source-1"),),
            True,
        ),
        (
            resources.KnowledgeFSServiceSourceWorkflowImportApi,
            resources.KnowledgeFSServiceSourceWorkflowImportApi.post,
            ("control-1", "source-1"),
            "importSourceWorkflow",
            {
                "kind": "online-drive-import",
                "items": [{"id": "file-1", "name": "file.pdf", "providerItemId": "provider-1"}],
            },
            "source-1",
            (("sourceId", "source-1"),),
            True,
        ),
        (
            resources.KnowledgeFSServiceSourceSyncPolicyApi,
            resources.KnowledgeFSServiceSourceSyncPolicyApi.put,
            ("control-1", "source-1"),
            "updateSourceSyncPolicy",
            {"expectedRevision": 3, "expectedSourceVersion": 4, "enabled": False, "mode": "manual"},
            "source-1",
            (("sourceId", "source-1"),),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceConnectionsApi,
            resources.KnowledgeFSServiceSourceConnectionsApi.get,
            ("control-1",),
            "listSourceConnections",
            None,
            None,
            (),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceConnectionsApi,
            resources.KnowledgeFSServiceSourceConnectionsApi.post,
            ("control-1",),
            "createSourceConnection",
            {
                "name": "managed binding",
                "providerId": "plugin-daemon-website",
                "configuration": {"credentialId": "credential-1"},
            },
            None,
            (),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceConnectionRefreshApi,
            resources.KnowledgeFSServiceSourceConnectionRefreshApi.post,
            ("control-1", "connection-1"),
            "refreshSourceConnection",
            {"expectedVersion": 3},
            None,
            (("connectionId", "connection-1"),),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceWorkflowCancelApi,
            resources.KnowledgeFSServiceSourceWorkflowCancelApi.post,
            ("control-1", "run-1"),
            "cancelSourceWorkflow",
            {"reason": "source selection changed"},
            "run-1",
            (("runId", "run-1"),),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceWorkflowRetryApi,
            resources.KnowledgeFSServiceSourceWorkflowRetryApi.post,
            ("control-1", "run-1"),
            "retrySourceWorkflow",
            None,
            "run-1",
            (("runId", "run-1"),),
            False,
        ),
        (
            resources.KnowledgeFSServiceCrawlPreviewPagesApi,
            resources.KnowledgeFSServiceCrawlPreviewPagesApi.get,
            ("control-1", "run-1"),
            "listCrawlPreviewPages",
            None,
            "run-1",
            (("runId", "run-1"),),
            False,
        ),
        (
            resources.KnowledgeFSServiceSourceProvidersApi,
            resources.KnowledgeFSServiceSourceProvidersApi.get,
            ("control-1",),
            "listSourceProviders",
            None,
            None,
            (),
            False,
        ),
    ],
)
def test_durable_source_contracts_bind_the_original_profile_and_resource(
    runtime: FakeRuntime,
    monkeypatch: pytest.MonkeyPatch,
    controller: type[Resource],
    method: Callable[..., object],
    arguments: tuple[str, ...],
    operation: str,
    body: dict[str, object] | None,
    resource_id: str | None,
    path_parameters: tuple[tuple[str, str], ...],
    requires_key: bool,
) -> None:
    profile = object()
    authorize = Recorder(profile)
    monkeypatch.setattr(resources, "_profile", authorize)
    monkeypatch.setattr(resources, "_dump_response", lambda _schema, raw: raw)
    with Flask(__name__).test_request_context(
        "/",
        method=method.__name__.upper(),
        json=body,
        headers={"Idempotency-Key": "source-command-1"},
    ):
        method(controller(), *arguments)
    assert authorize.calls == [invocation(runtime, operation_id=operation, control_space_id="control-1")]
    call = runtime.facade.execute_service.last_call.kwargs
    assert call["profile"] is profile
    assert call["resource_id"] == resource_id
    assert call["path_parameters"] == path_parameters
    if requires_key:
        assert call["headers"] == (("Idempotency-Key", "source-command-1"),)
    if body is not None:
        forwarded = narrowed(call["payload"], BaseModel).model_dump(by_alias=True, exclude_none=True)
        for field, value in body.items():
            assert forwarded[field] == value


@pytest.mark.parametrize(
    ("code", "status", "field"),
    [
        ("missing", 400, "file"),
        ("invalid_filename", 422, "file"),
        ("QUERY_IMAGE_TOO_LARGE", 413, "queryImages"),
    ],
)
def test_query_image_upload_http_errors(runtime: FakeRuntime, code: str, status: int, field: str) -> None:
    from io import BytesIO

    from services.knowledge_fs.errors import KnowledgeFSQueryImageError

    upload = Recorder(raises=KnowledgeFSQueryImageError(code, "Invalid image"))
    runtime.query_images = FakeComponent(upload=upload)
    data = {} if code == "missing" else {"file": (BytesIO(b"image"), "image.png")}
    with Flask(__name__).test_request_context("/", method="POST", data=data):
        with pytest.raises(BaseHTTPException) as error:
            resources.KnowledgeFSServiceQueryImagesApi().post("control-1")
    assert error.value.code == status
    assert error.value.data is not None
    assert error.value.data["violations"] == [{"field": [field], "type": code}]
    assert len(upload.calls) == int(code != "missing")
