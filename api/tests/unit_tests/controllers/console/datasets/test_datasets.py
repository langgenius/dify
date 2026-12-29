import datetime
from collections.abc import Callable
from dataclasses import dataclass
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec, patch
from uuid import UUID

import pytest
from flask import Flask
from pydantic import BaseModel, ValidationError
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, NotFound

import services
from configs import dify_config
from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.rbac import DatasetId, RBACPermission, Workspace
from controllers.console.app.error import ProviderNotInitializeError
from controllers.console.datasets import datasets as controller
from controllers.console.datasets.datasets import (
    DatasetApi,
    DatasetApiBaseUrlApi,
    DatasetApiKeyApi,
    DatasetAutoDisableLogApi,
    DatasetCreatePayload,
    DatasetEnableApiApi,
    DatasetErrorDocs,
    DatasetGraphApi,
    DatasetGraphQuery,
    DatasetGraphRetryApi,
    DatasetGraphStatsApi,
    DatasetIndexingEstimateApi,
    DatasetIndexingStatusApi,
    DatasetKnowledgeFSUpgradeApi,
    DatasetKnowledgeFSUpgradeJobApi,
    DatasetKnowledgeFSUpgradeJobsApi,
    DatasetListApi,
    DatasetPermissionUserListApi,
    DatasetQueryApi,
    DatasetRelatedAppListApi,
    DatasetRetrievalSettingApi,
    DatasetRetrievalSettingMockApi,
    DatasetUpdatePayload,
    DatasetUseCheckApi,
    IndexingEstimatePayload,
    _new_estimate_sources,
)
from controllers.console.datasets.error import (
    DatasetAccessDeniedRequestError,
    DatasetConcurrentUpdateError,
    DatasetNameDuplicateError,
    IndexingEstimateError,
    KnowledgeFSUpgradeModelsUnavailableHTTPError,
)
from machinery.context import RequestContext
from models.knowledge_fs import KnowledgeFSUpgradeJob, KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
from services.data_source.entities.notion_import import NotionPageType
from services.dataset_knowledge_fs_upgrade_service import (
    KnowledgeFSUpgradeConflictError,
    KnowledgeFSUpgradeModelsUnavailableError,
    KnowledgeFSUpgradeNotFoundError,
)
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.datasets.application import DatasetApplicationService
from services.knowledge.datasets.contracts import (
    DatasetConcurrentUpdateError as DatasetConcurrentUpdateFailure,
)
from services.knowledge.datasets.contracts import DatasetListFilter
from services.knowledge.datasets.upgrades import (
    KnowledgeFSUpgradeUnavailableError,
    KnowledgeUpgradeApplicationService,
)
from services.knowledge.entities.indexing_estimate import (
    NotionEstimateSource,
    UploadFileEstimateSource,
    WebsiteEstimateSource,
    WebsiteJobSelection,
)
from services.knowledge.indexing.estimate import (
    EstimateSourceNotFoundError,
    IndexingEstimateCredentialUnavailableError,
    IndexingEstimateExecutionError,
    IndexingEstimateProviderUnavailableError,
    UnsupportedEstimateSourceError,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSUpgradeModelIssueResponse,
    KnowledgeFSUpgradeModelsPayload,
    KnowledgeFSUpgradePreparationResponse,
)
from tests.helpers.unit.controllers.rbac_introspection import all_rbac_checks, rbac_checks

CONTEXT = RequestContext("request-1", None, "account-1", "tenant-1")
DATASET_ID = UUID(int=1)


@pytest.mark.parametrize("payload_model", [DatasetCreatePayload, DatasetUpdatePayload])
def test_dataset_description_respects_configured_limit(payload_model: type[BaseModel]) -> None:
    limit = dify_config.DATASET_DESCRIPTION_MAX_LENGTH
    description = "知" * limit
    assert payload_model(name="Dataset", description=description).model_dump()["description"] == description

    with pytest.raises(ValidationError) as exc_info:
        payload_model(name="Dataset", description=description + "识")

    error = exc_info.value.errors()[0]
    assert error["loc"] == ("description",)
    assert error["type"] == "string_too_long"
    assert error["ctx"]["max_length"] == limit
    schema = payload_model.model_json_schema()["properties"]["description"]
    alternatives = schema.get("anyOf", [schema])
    assert next(item for item in alternatives if item.get("type") == "string")["maxLength"] == limit


def test_dataset_delete_requires_dataset_delete_permission() -> None:
    [check] = rbac_checks(DatasetApi.delete)

    assert check.scene is RBACPermission.DATASET_DELETE
    assert isinstance(check.locator, DatasetId)


@pytest.fixture
def datasets(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = create_autospec(DatasetApplicationService, instance=True, spec_set=True)
    monkeypatch.setattr(
        controller, "application_services", lambda: SimpleNamespace(knowledge=SimpleNamespace(datasets=service))
    )
    monkeypatch.setattr(controller, "get_dataset_permission_keys", lambda _context, _dataset_id: [])
    return service


@pytest.mark.parametrize(
    ("resource", "operation"),
    [
        (DatasetApi, lambda service: service.get_dataset),
        (DatasetUseCheckApi, lambda service: service.is_in_use),
        (DatasetQueryApi, lambda service: service.queries),
        (DatasetRelatedAppListApi, lambda service: service.related_apps),
        (DatasetIndexingStatusApi, lambda service: service.indexing_status),
        (DatasetErrorDocs, lambda service: service.error_documents),
        (DatasetPermissionUserListApi, lambda service: service.partial_members),
        (DatasetAutoDisableLogApi, lambda service: service.auto_disable_logs),
        (DatasetGraphStatsApi, lambda service: service.graph_stats),
    ],
)
@pytest.mark.parametrize(
    ("error", "http_error"), [(DatasetNotFoundError(), NotFound), (DatasetAccessDeniedError(), Forbidden)]
)
def test_scoped_reads_pass_context_and_map_access_errors(
    app: Flask,
    datasets: MagicMock,
    resource: type[
        DatasetApi
        | DatasetUseCheckApi
        | DatasetQueryApi
        | DatasetRelatedAppListApi
        | DatasetIndexingStatusApi
        | DatasetErrorDocs
        | DatasetPermissionUserListApi
        | DatasetAutoDisableLogApi
    ],
    operation: Callable[[MagicMock], MagicMock],
    error: Exception,
    http_error: type[Exception],
) -> None:
    method = operation(datasets)
    method.side_effect = error
    with app.test_request_context("/"), pytest.raises(http_error):
        unwrap(resource.get)(resource(), CONTEXT, DATASET_ID)
    assert method.call_args.args == (CONTEXT,)
    assert method.call_args.kwargs["dataset_id"] == str(DATASET_ID)


def test_list_parses_repeated_filters_and_serializes_page(app: Flask, datasets: MagicMock) -> None:
    datasets.list_accessible_datasets.return_value = {
        "data": list[object](),
        "page": 2,
        "limit": 3,
        "total": 4,
        "has_more": False,
    }
    with app.test_request_context(
        "/?page=2&limit=3&ids=a&ids=b&tag_ids=x&tag_ids=y&creator_ids=c&include_all=true&keyword=term"
    ):
        result, status = unwrap(DatasetListApi.get)(DatasetListApi(), CONTEXT)
    datasets.list_accessible_datasets.assert_called_once_with(
        CONTEXT,
        DatasetListFilter(
            page=2,
            limit=3,
            ids=["a", "b"],
            tag_ids=["x", "y"],
            creator_ids=["c"],
            include_all=True,
            keyword="term",
        ),
    )
    assert status == 200
    assert result == datasets.list_accessible_datasets.return_value


def test_patch_does_not_turn_omitted_fields_into_updates(datasets: MagicMock) -> None:
    datasets.update_dataset.side_effect = DatasetNotFoundError()
    with pytest.raises(NotFound):
        unwrap(DatasetApi.patch)(DatasetApi(), DatasetUpdatePayload(name="Changed"), CONTEXT, DATASET_ID)
    datasets.update_dataset.assert_called_once_with(
        CONTEXT,
        dataset_id=str(DATASET_ID),
        values={"name": "Changed"},
    )


def test_patch_maps_concurrent_change_to_conflict(datasets: MagicMock) -> None:
    datasets.update_dataset.side_effect = DatasetConcurrentUpdateFailure("changed")

    with pytest.raises(DatasetConcurrentUpdateError) as error:
        unwrap(DatasetApi.patch)(DatasetApi(), DatasetUpdatePayload(name="Changed"), CONTEXT, DATASET_ID)

    assert error.value.code == 409
    assert error.value.error_code == "dataset_concurrent_update"


def test_duplicate_name_is_mapped_at_transport_on_create(datasets: MagicMock) -> None:
    datasets.create_dataset.side_effect = services.errors.dataset.DatasetNameDuplicateError()
    with pytest.raises(DatasetNameDuplicateError):
        unwrap(DatasetListApi.post)(DatasetListApi(), DatasetCreatePayload(name="Duplicate"), CONTEXT)
    datasets.create_dataset.assert_called_once()


def test_delete_success_returns_empty_204(datasets: MagicMock) -> None:
    assert unwrap(DatasetApi.delete)(DatasetApi(), CONTEXT, DATASET_ID) == ("", 204)
    datasets.delete_dataset.assert_called_once_with(CONTEXT, dataset_id=str(DATASET_ID))


def test_request_base_url_and_explicit_status_are_forwarded(app: Flask, datasets: MagicMock) -> None:
    datasets.api_base_url.return_value = "https://api.example/v1"
    with app.test_request_context("/", base_url="https://console.example/"):
        assert unwrap(DatasetApiBaseUrlApi.get)(DatasetApiBaseUrlApi(), CONTEXT) == {
            "api_base_url": "https://api.example/v1"
        }
    datasets.api_base_url.assert_called_once_with(CONTEXT, request_base_url="https://console.example")
    assert unwrap(DatasetEnableApiApi.post)(DatasetEnableApiApi(), CONTEXT, DATASET_ID, "disable") == (
        {"result": "success"},
        200,
    )
    datasets.set_api_enabled.assert_called_once_with(CONTEXT, dataset_id=str(DATASET_ID), status="disable")


def test_retrieval_settings_forward_mock_flag(datasets: MagicMock) -> None:
    datasets.retrieval_settings.return_value = {"retrieval_method": ["semantic_search"]}
    assert (
        unwrap(DatasetRetrievalSettingApi.get)(DatasetRetrievalSettingApi(), CONTEXT)
        == datasets.retrieval_settings.return_value
    )
    unwrap(DatasetRetrievalSettingMockApi.get)(DatasetRetrievalSettingMockApi(), CONTEXT, "milvus")
    datasets.retrieval_settings.assert_called_with(CONTEXT, vector_type="milvus", is_mock=True)


def test_new_estimate_sources_maps_each_supported_transport_shape() -> None:
    upload_sources = _new_estimate_sources(
        {"data_source_type": "upload_file", "file_info_list": {"file_ids": ["file-1", "file-2"]}}
    )
    notion_sources = _new_estimate_sources(
        {
            "data_source_type": "notion_import",
            "notion_info_list": [
                {
                    "workspace_id": "notion-workspace",
                    "credential_id": "credential-1",
                    "pages": [{"page_id": "page-1", "type": "page"}],
                }
            ],
        }
    )
    website_sources = _new_estimate_sources(
        {
            "data_source_type": "website_crawl",
            "website_info_list": {
                "provider": "firecrawl",
                "job_id": "job-1",
                "urls": ["https://example.com/a", "https://example.com/b"],
                "only_main_content": True,
            },
        }
    )

    assert upload_sources == (UploadFileEstimateSource("file-1"), UploadFileEstimateSource("file-2"))
    assert notion_sources == (NotionEstimateSource("notion-workspace", "page-1", NotionPageType.PAGE, "credential-1"),)
    assert website_sources == (
        WebsiteEstimateSource(
            job=WebsiteJobSelection(provider="firecrawl", job_id="job-1"),
            url="https://example.com/a",
            only_main_content=True,
        ),
        WebsiteEstimateSource(
            job=WebsiteJobSelection(provider="firecrawl", job_id="job-1"),
            url="https://example.com/b",
            only_main_content=True,
        ),
    )


def test_new_estimate_sources_deduplicates_upload_ids_without_reordering() -> None:
    sources = _new_estimate_sources(
        {"data_source_type": "upload_file", "file_info_list": {"file_ids": ["file-2", "file-1", "file-2"]}}
    )

    assert sources == (UploadFileEstimateSource("file-2"), UploadFileEstimateSource("file-1"))


@pytest.mark.parametrize(
    "info_list",
    [
        {"data_source_type": "upload_file", "file_info_list": {}},
        {"data_source_type": "notion_import", "notion_info_list": [{"workspace_id": "workspace"}]},
        {
            "data_source_type": "notion_import",
            "notion_info_list": [
                {
                    "workspace_id": "workspace",
                    "credential_id": "credential",
                    "pages": [{"page_id": "page", "type": "unknown"}],
                }
            ],
        },
        {"data_source_type": "unsupported"},
    ],
)
def test_new_estimate_sources_rejects_malformed_transport_shapes(info_list: dict[str, object]) -> None:
    with pytest.raises(
        ValueError,
        match=(
            "(?:1 validation error for FileInfo\\\nfile_ids|1 validation error for "
            "list\\[NotionEstimateWorkspacePayload\\]\\\n0\\.pages\\.0\\.type|2 "
            "validation errors for list\\[NotionEstimateWorkspacePayload\\]\\\n0\\."
            "credential_id|Data source type not support)"
        ),
    ):
        _new_estimate_sources(info_list)


@pytest.mark.parametrize(
    ("error", "expected_http_error"),
    [
        (IndexingEstimateCredentialUnavailableError(), NotFoundError),
        (EstimateSourceNotFoundError("source-1"), NotFoundError),
        (DatasetNotFoundError(), NotFoundError),
        (DatasetAccessDeniedError(), DatasetAccessDeniedRequestError),
        (UnsupportedEstimateSourceError("unsupported"), InvalidArgumentError),
        (IndexingEstimateProviderUnavailableError(), ProviderNotInitializeError),
        (IndexingEstimateExecutionError(), IndexingEstimateError),
    ],
)
def test_new_source_estimate_maps_application_errors(
    error: Exception,
    expected_http_error: type[Exception],
) -> None:
    estimates = MagicMock()
    estimates.estimate_new_sources.side_effect = error
    registry = SimpleNamespace(knowledge=SimpleNamespace(indexing_estimates=estimates))
    api = DatasetIndexingEstimateApi()
    method = unwrap(api.post)
    payload = IndexingEstimatePayload(
        info_list={"data_source_type": "upload_file", "file_info_list": {"file_ids": ["file-1"]}},
        process_rule={"mode": "automatic"},
        indexing_technique="economy",
    )
    context = RequestContext("request-1", None, "account-1", "workspace-1")

    with patch("controllers.console.datasets.datasets.application_services", return_value=registry):
        with pytest.raises(expected_http_error):
            method(api, payload, context)


@pytest.mark.parametrize(
    ("dataset_id", "scene", "locator_type"),
    [
        ("dataset-1", RBACPermission.DATASET_USE, DatasetId),
        (None, RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace),
    ],
)
def test_new_source_estimate_authorizes_before_execution(
    dataset_id: str | None,
    scene: RBACPermission,
    locator_type: type[object],
) -> None:
    estimates = MagicMock()
    registry = SimpleNamespace(knowledge=SimpleNamespace(indexing_estimates=estimates))
    payload = IndexingEstimatePayload(
        info_list={"data_source_type": "upload_file", "file_info_list": {"file_ids": ["file-1"]}},
        process_rule={"mode": "automatic"},
        indexing_technique="economy",
        dataset_id=dataset_id,
    )
    with (
        patch.object(controller, "application_services", return_value=registry),
        patch.object(controller, "enforce_rbac_checks", side_effect=Forbidden) as enforce_checks,
        pytest.raises(Forbidden),
    ):
        unwrap(DatasetIndexingEstimateApi.post)(DatasetIndexingEstimateApi(), payload, CONTEXT)

    enforce_checks.assert_called_once()
    kwargs = enforce_checks.call_args.kwargs
    assert kwargs["tenant_id"] == CONTEXT.active_workspace_id
    assert kwargs["account_id"] == CONTEXT.account_id
    assert kwargs["path_args"] == ({"dataset_id": dataset_id} if dataset_id else None)
    [check] = kwargs["checks"]
    assert check.scene is scene
    assert isinstance(check.locator, locator_type)
    estimates.estimate_new_sources.assert_not_called()


def test_graph_stats_report_the_failure_summary_and_build_state(datasets):
    failed_at = datetime.datetime(2026, 10, 2, 12, 0, tzinfo=datetime.UTC)
    datasets.graph_stats.return_value = {
        "entity_count": 3,
        "relation_count": 2,
        "entity_types": {"ORGANIZATION": 3},
        "failed_chunk_count": 1,
        "last_error": "503 UNAVAILABLE",
        "last_failed_at": failed_at,
        "building": True,
    }

    result, status = unwrap(DatasetGraphStatsApi.get)(DatasetGraphStatsApi(), CONTEXT, DATASET_ID)

    assert status == 200
    assert result["failed_chunk_count"] == 1
    assert result["last_error"] == "503 UNAVAILABLE"
    # The console renders timestamps, not datetimes.
    assert result["last_failed_at"] == int(failed_at.timestamp())
    assert result["building"] is True


def test_graph_forwards_the_query_and_serializes_the_subgraph(datasets):
    datasets.graph.return_value = {
        "entities": [
            {
                "id": "e1",
                "name": "acme",
                "display_name": "Acme",
                "entity_type": "ORGANIZATION",
                "description": "",
                "frequency": 1,
            }
        ],
        "relations": [],
    }

    result, status = unwrap(DatasetGraphApi.get)(
        DatasetGraphApi(), DatasetGraphQuery(query="acme", limit=10), CONTEXT, DATASET_ID
    )

    datasets.graph.assert_called_once_with(CONTEXT, dataset_id=str(DATASET_ID), query="acme", limit=10)
    assert status == 200
    assert [entity["display_name"] for entity in result["entities"]] == ["Acme"]


def test_graph_maps_access_errors(datasets):
    datasets.graph.side_effect = DatasetNotFoundError()

    with pytest.raises(NotFound):
        unwrap(DatasetGraphApi.get)(DatasetGraphApi(), DatasetGraphQuery(), CONTEXT, DATASET_ID)


def test_graph_retry_queues_the_failed_chunks(datasets):
    assert unwrap(DatasetGraphRetryApi.post)(DatasetGraphRetryApi(), CONTEXT, DATASET_ID) == (
        {"result": "success"},
        200,
    )
    datasets.retry_graph.assert_called_once_with(CONTEXT, dataset_id=str(DATASET_ID))


def test_graph_retry_maps_access_errors(datasets):
    datasets.retry_graph.side_effect = DatasetAccessDeniedError()

    with pytest.raises(Forbidden):
        unwrap(DatasetGraphRetryApi.post)(DatasetGraphRetryApi(), CONTEXT, DATASET_ID)


def _upgrade_job(job_id: str = "upgrade-job-1") -> KnowledgeFSUpgradeJob:
    job = KnowledgeFSUpgradeJob(
        tenant_id="tenant-1",
        old_dataset_id=str(DATASET_ID),
        requested_by_account_id="account-1",
        owner_account_id="account-1",
        idempotency_key="upgrade-request-1",
        snapshot_at=datetime.datetime(2026, 8, 17, tzinfo=datetime.UTC),
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
        status=KnowledgeFSUpgradeJobStatus.QUEUED,
        stage=KnowledgeFSUpgradeStage.VALIDATING,
        total_documents=1,
    )
    job.id = job_id
    return job


@dataclass(frozen=True)
class _UpgradeKnowledgeServices:
    upgrades: KnowledgeUpgradeApplicationService


@dataclass(frozen=True)
class _UpgradeApplicationServices:
    knowledge: _UpgradeKnowledgeServices


@pytest.fixture
def upgrades(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    service = create_autospec(KnowledgeUpgradeApplicationService, instance=True, spec_set=True)
    services = _UpgradeApplicationServices(knowledge=_UpgradeKnowledgeServices(upgrades=service))
    monkeypatch.setattr(controller, "application_services", lambda: services)
    return service


def test_upgrade_writes_require_dataset_edit_permission() -> None:
    for method in (DatasetKnowledgeFSUpgradeApi.post, DatasetKnowledgeFSUpgradeJobApi.post):
        [check] = rbac_checks(method)
        assert check.scene is RBACPermission.DATASET_EDIT
        assert isinstance(check.locator, DatasetId)
    assert all_rbac_checks(DatasetKnowledgeFSUpgradeJobsApi.get) == []


def test_upgrade_jobs_serializes_recoverable_jobs(app: Flask, upgrades: MagicMock) -> None:
    upgrades.list_recoverable_jobs.return_value = [_upgrade_job(job_id="job-1")]
    with app.test_request_context("/datasets/knowledge-fs-upgrade-jobs"):
        response = unwrap(DatasetKnowledgeFSUpgradeJobsApi.get)(DatasetKnowledgeFSUpgradeJobsApi(), CONTEXT)
    upgrades.list_recoverable_jobs.assert_called_once_with(CONTEXT)
    assert [job["id"] for job in response["data"]] == ["job-1"]


def test_upgrade_start_forwards_all_model_choices(app: Flask, upgrades: MagicMock) -> None:
    upgrades.start.return_value = _upgrade_job()
    choices = {
        "embedding": {"provider": "langgenius/openai/openai", "model": "embedding"},
        "rerank": {"provider": "langgenius/cohere/cohere", "model": "rerank"},
        "reasoning": {"provider": "langgenius/anthropic/anthropic", "model": "reasoning"},
    }
    with app.test_request_context(
        f"/datasets/{DATASET_ID}/knowledge-fs-upgrades",
        method="POST",
        headers={"Idempotency-Key": "upgrade-request-1"},
        json={"models": choices},
    ):
        response, status = unwrap(DatasetKnowledgeFSUpgradeApi.post)(
            DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID
        )
    assert status == 202
    assert response["id"] == "upgrade-job-1"
    upgrades.start.assert_called_once_with(
        CONTEXT,
        dataset_id=str(DATASET_ID),
        idempotency_key="upgrade-request-1",
        models=KnowledgeFSUpgradeModelsPayload.model_validate(choices),
    )


def test_upgrade_start_rejects_incomplete_model_selection(app: Flask, upgrades: MagicMock) -> None:
    with (
        app.test_request_context(
            f"/datasets/{DATASET_ID}/knowledge-fs-upgrades",
            method="POST",
            headers={"Idempotency-Key": "upgrade-request-1"},
            json={"models": {"embedding": {"provider": "openai", "model": "embedding"}}},
        ),
        pytest.raises(BadRequest, match="Invalid upgrade model selection"),
    ):
        unwrap(DatasetKnowledgeFSUpgradeApi.post)(DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID)

    upgrades.start.assert_not_called()


def test_upgrade_start_returns_field_specific_model_errors(app: Flask, upgrades: MagicMock) -> None:
    upgrades.start.side_effect = KnowledgeFSUpgradeModelsUnavailableError(
        [
            KnowledgeFSUpgradeModelIssueResponse(
                field="embedding", reason="credential-removed", provider="openai", model="embedding"
            )
        ]
    )
    with (
        app.test_request_context(
            f"/datasets/{DATASET_ID}/knowledge-fs-upgrades",
            method="POST",
            headers={"Idempotency-Key": "upgrade-request-1"},
        ),
        pytest.raises(KnowledgeFSUpgradeModelsUnavailableHTTPError) as error,
    ):
        unwrap(DatasetKnowledgeFSUpgradeApi.post)(DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID)
    assert error.value.data is not None
    assert error.value.data["details"]["issues"] == [
        {"field": "embedding", "reason": "credential-removed", "provider": "openai", "model": "embedding"}
    ]


def test_upgrade_start_requires_idempotency_key(app: Flask, upgrades: MagicMock) -> None:
    with (
        app.test_request_context(f"/datasets/{DATASET_ID}/knowledge-fs-upgrades"),
        pytest.raises(BadRequest, match="Idempotency-Key"),
    ):
        unwrap(DatasetKnowledgeFSUpgradeApi.post)(DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID)
    upgrades.start.assert_not_called()


@pytest.mark.parametrize(
    ("error", "http_error"),
    [
        (KnowledgeFSUpgradeUnavailableError(), NotFound),
        (DatasetNotFoundError(), NotFound),
        (DatasetAccessDeniedError(), Forbidden),
        (KnowledgeFSUpgradeConflictError("already running"), Conflict),
    ],
)
def test_upgrade_start_maps_domain_errors(
    app: Flask,
    upgrades: MagicMock,
    error: Exception,
    http_error: type[Exception],
) -> None:
    upgrades.start.side_effect = error
    with (
        app.test_request_context(
            f"/datasets/{DATASET_ID}/knowledge-fs-upgrades", headers={"Idempotency-Key": "upgrade-request-1"}
        ),
        pytest.raises(http_error),
    ):
        unwrap(DatasetKnowledgeFSUpgradeApi.post)(DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID)


def test_upgrade_discovery_serializes_service_result(app: Flask, upgrades: MagicMock) -> None:
    upgrades.discovery.return_value = KnowledgeFSUpgradePreparationResponse.model_validate(
        {
            "job": None,
            "can_upgrade": True,
            "can_retry": False,
            "models": {
                "embedding": {
                    "value": {"provider": "openai", "model": "embedding"},
                    "source": "legacy",
                    "available": True,
                },
                "rerank": {
                    "value": {"provider": "cohere", "model": "rerank"},
                    "source": "workspace_default",
                    "available": True,
                },
                "reasoning": {
                    "value": {"provider": "anthropic", "model": "reasoning"},
                    "source": "workspace_default",
                    "available": False,
                    "unavailable_reason": "credential-removed",
                },
            },
        }
    )
    with app.test_request_context(f"/datasets/{DATASET_ID}/knowledge-fs-upgrades"):
        response = unwrap(DatasetKnowledgeFSUpgradeApi.get)(DatasetKnowledgeFSUpgradeApi(), CONTEXT, DATASET_ID)
    upgrades.discovery.assert_called_once_with(CONTEXT, dataset_id=str(DATASET_ID))
    assert response["can_upgrade"] is True
    assert response["models"]["embedding"]["value"] == {"provider": "openai", "model": "embedding"}
    assert response["models"]["reasoning"]["unavailable_reason"] == "credential-removed"


def test_upgrade_job_status_maps_missing_job_to_not_found(app: Flask, upgrades: MagicMock) -> None:
    upgrades.get_job.side_effect = KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
    with (
        app.test_request_context(f"/datasets/{DATASET_ID}/knowledge-fs-upgrades/job-1"),
        pytest.raises(NotFound, match="Upgrade job was not found"),
    ):
        unwrap(DatasetKnowledgeFSUpgradeJobApi.get)(DatasetKnowledgeFSUpgradeJobApi(), CONTEXT, DATASET_ID, "job-1")


def test_upgrade_retry_returns_queued(app: Flask, upgrades: MagicMock) -> None:
    upgrades.retry.return_value = _upgrade_job(job_id="job-1")
    with app.test_request_context(f"/datasets/{DATASET_ID}/knowledge-fs-upgrades/job-1"):
        response, status = unwrap(DatasetKnowledgeFSUpgradeJobApi.post)(
            DatasetKnowledgeFSUpgradeJobApi(), CONTEXT, DATASET_ID, "job-1"
        )
    assert status == 202
    assert response == {"id": "job-1", "status": "queued"}


def test_upgrade_retry_maps_disabled_feature_to_not_found(app: Flask, upgrades: MagicMock) -> None:
    upgrades.retry.side_effect = KnowledgeFSUpgradeUnavailableError()
    with (
        app.test_request_context(f"/datasets/{DATASET_ID}/knowledge-fs-upgrades/job-1"),
        pytest.raises(NotFound),
    ):
        unwrap(DatasetKnowledgeFSUpgradeJobApi.post)(DatasetKnowledgeFSUpgradeJobApi(), CONTEXT, DATASET_ID, "job-1")


def test_api_key_create_rejects_non_string_dataset_ids_with_the_standard_error(app: Flask) -> None:
    # A raised BadRequest gets the standard error body; ``Namespace.abort(message=...)`` replaced it.
    with app.test_request_context("/", method="POST", json={"dataset_ids": [123]}), pytest.raises(BadRequest) as error:
        unwrap(DatasetApiKeyApi.post)(DatasetApiKeyApi(), CONTEXT)
    assert error.value.description == "dataset_ids and knowledge_space_ids must be lists of strings."
