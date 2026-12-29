from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Any, Never
from uuid import UUID

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator, model_validator
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, NotFound

from configs import dify_config
from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.fields import ApiBaseUrlResponse, SimpleResultResponse, UsageCheckResponse
from controllers.common.rbac import DatasetId, RBACCheck, Workspace, enforce_rbac_checks
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.apikey import API_KEY_DELETE_ROLES, api_key_create_errors, api_key_errors
from controllers.console.app.error import ProviderNotInitializeError
from controllers.console.datasets.error import (
    DatasetAccessDeniedRequestError,
    DatasetConcurrentUpdateError,
    DatasetNameDuplicateError,
    IndexingEstimateError,
    KnowledgeFSUpgradeModelsUnavailableHTTPError,
)
from controllers.console.datasets.permission_keys import get_dataset_permission_keys
from controllers.console.error import ApiKeyLimitExceededHTTPError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import (
    RBACPermission,
    cloud_edition_billing_rate_limit_check,
    model_validate,
)
from core.entities.knowledge_entities import IndexingEstimate
from core.rag.index_processor.constant.index_type import IndexStructureType
from core.rag.index_processor.constant.query_type import QueryType
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from fields.api_key_fields import ApiKeyItem, ApiKeyList, build_masked_api_key_list
from fields.base import ResponseModel
from fields.dataset_fields import (
    DatasetDetailResponse,
    NotionEstimateWorkspacePayload,
)
from fields.document_fields import DocumentStatusListResponse
from fields.knowledge_fs.idempotency import KnowledgeFSIdempotencyHeader
from libs.external_api import error_responses
from libs.helper import build_icon_url, dump_response, to_timestamp
from machinery.context import RequestContext
from models.account import TenantAccountRole
from models.enums import DatasetQuerySource
from models.enums import PermissionEnum as DatasetPermissionEnum
from models.model import AppMode, IconType
from services.dataset_knowledge_fs_upgrade_service import (
    KnowledgeFSUpgradeConflictError,
    KnowledgeFSUpgradeModelsUnavailableError,
    KnowledgeFSUpgradeNotFoundError,
    upgrade_job_response,
)
from services.errors.dataset import DatasetNameDuplicateError as DatasetNameDuplicateFailure
from services.knowledge.dataset_access import DatasetAccessDeniedError, DatasetNotFoundError
from services.knowledge.datasets.contracts import (
    DatasetConcurrentUpdateError as DatasetConcurrentUpdateFailure,
)
from services.knowledge.datasets.contracts import DatasetListFilter
from services.knowledge.datasets.upgrades import KnowledgeFSUpgradeUnavailableError
from services.knowledge.entities.indexing_estimate import (
    NewEstimateSource,
    NewSourcesEstimateCommand,
    NotionEstimateSource,
    UploadFileEstimateSource,
    WebsiteEstimateSource,
    WebsiteJobSelection,
)
from services.knowledge.entities.knowledge_entities import FileInfo, WebsiteInfo
from services.knowledge.indexing.estimate import (
    EstimateSourceNotFoundError,
    IndexingEstimateCredentialUnavailableError,
    IndexingEstimateExecutionError,
    IndexingEstimateProviderUnavailableError,
    UnsupportedEstimateSourceError,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSUpgradeDiscoveryResponse,
    KnowledgeFSUpgradeJobListResponse,
    KnowledgeFSUpgradeJobResponse,
    KnowledgeFSUpgradePreparationResponse,
    KnowledgeFSUpgradeRetryResponse,
    KnowledgeFSUpgradeStartPayload,
)

_DATASET_EDIT_ROLES = frozenset(
    {TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR, TenantAccountRole.DATASET_OPERATOR}
)
_KNOWLEDGE_FS_UPGRADE_IDEMPOTENCY_HEADER_PARAMS = {
    "Idempotency-Key": {
        "description": "Stable key used to make the Dataset upgrade safe to retry",
        "in": "header",
        "maxLength": 255,
        "minLength": 8,
        "required": True,
        "type": "string",
    }
}


def _raise_dataset_error(error: Exception) -> Never:
    """Translate the scope errors every dataset operation can raise."""
    if isinstance(error, DatasetNotFoundError):
        raise NotFound("Dataset not found.") from error
    if isinstance(error, DatasetAccessDeniedError):
        raise Forbidden(str(error)) from error
    if isinstance(error, DatasetConcurrentUpdateFailure):
        raise DatasetConcurrentUpdateError() from error
    raise error


def _raise_dataset_create_error(error: Exception) -> Never:
    if isinstance(error, DatasetNameDuplicateFailure):
        raise DatasetNameDuplicateError() from error
    _raise_dataset_error(error)


register_response_schema_models(console_ns, ApiBaseUrlResponse, SimpleResultResponse, UsageCheckResponse)


@contextmanager
def _upgrade_errors() -> Generator[None]:
    try:
        yield
    except (DatasetNotFoundError, DatasetAccessDeniedError) as error:
        _raise_dataset_error(error)
    except (KnowledgeFSUpgradeNotFoundError, KnowledgeFSUpgradeUnavailableError) as error:
        raise NotFound(str(error) or None) from error
    except KnowledgeFSUpgradeConflictError as error:
        raise Conflict(str(error)) from error
    except KnowledgeFSUpgradeModelsUnavailableError as error:
        raise KnowledgeFSUpgradeModelsUnavailableHTTPError(error.issues) from error


def _knowledge_fs_upgrade_idempotency_key() -> str:
    try:
        header = KnowledgeFSIdempotencyHeader.model_validate(
            {"idempotency-key": request.headers.get("Idempotency-Key")}
        )
    except ValidationError as error:
        raise BadRequest("A valid Idempotency-Key header is required") from error
    return header.idempotency_key


def _validate_indexing_technique(value: str | None) -> str | None:
    if value is None:
        return value
    if value not in {"high_quality", "economy"}:
        raise ValueError("Invalid indexing technique.")
    return value


def _validate_doc_form(value: str | None) -> str | None:
    if value is None:
        return value
    if value not in {member.value for member in IndexStructureType}:
        raise ValueError("Invalid doc_form.")
    return value


class DatasetCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    description: str = Field("", max_length=dify_config.DATASET_DESCRIPTION_MAX_LENGTH)
    indexing_technique: str | None = None
    permission: DatasetPermissionEnum | None = DatasetPermissionEnum.ONLY_ME
    provider: str = "vendor"
    external_knowledge_api_id: str | None = None
    external_knowledge_id: str | None = None

    @field_validator("indexing_technique")
    @classmethod
    def validate_indexing(cls, value: str | None) -> str | None:
        return _validate_indexing_technique(value)

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, value: str) -> str:
        if value not in {"vendor", "external"}:
            raise ValueError("Invalid provider.")
        return value


class DatasetUpdatePayload(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    description: str | None = Field(None, max_length=dify_config.DATASET_DESCRIPTION_MAX_LENGTH)
    permission: DatasetPermissionEnum | None = None
    indexing_technique: str | None = None
    embedding_model: str | None = None
    embedding_model_provider: str | None = None
    retrieval_model: dict[str, Any] | None = Field(default=None)
    summary_index_setting: dict[str, Any] | None = Field(default=None)
    # Validated and merged over the stored setting by
    # DatasetApplicationService.update_dataset; kept loose here so the
    # console can send a partial object.
    graph_index_setting: dict[str, Any] | None = Field(default=None)
    partial_member_list: list[dict[str, str]] | None = None
    external_retrieval_model: dict[str, Any] | None = Field(default=None)
    external_knowledge_id: str | None = None
    external_knowledge_api_id: str | None = None
    icon_info: dict[str, Any] | None = Field(default=None)
    is_multimodal: bool | None = False

    @field_validator("indexing_technique")
    @classmethod
    def validate_indexing(cls, value: str | None) -> str | None:
        return _validate_indexing_technique(value)


class IndexingEstimatePayload(BaseModel):
    info_list: dict[str, Any]
    process_rule: dict[str, Any]
    indexing_technique: str
    doc_form: str = "text_model"
    dataset_id: str | None = None
    doc_language: str = "English"

    @field_validator("indexing_technique")
    @classmethod
    def validate_indexing(cls, value: str) -> str:
        result = _validate_indexing_technique(value)
        if result is None:
            raise ValueError("indexing_technique is required.")
        return result

    @field_validator("doc_form")
    @classmethod
    def validate_doc_form(cls, value: str) -> str:
        result = _validate_doc_form(value)
        if result is None:
            return "text_model"
        return result


class DatasetGraphQuery(BaseModel):
    query: str | None = Field(default=None, description="Entity mention to centre the returned subgraph on")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum number of seed entities to return")


_NOTION_SELECTIONS = TypeAdapter(list[NotionEstimateWorkspacePayload])


def _new_estimate_sources(info_list: dict[str, Any]) -> tuple[NewEstimateSource, ...]:
    match info_list.get("data_source_type"):
        case "upload_file":
            files = FileInfo.model_validate(info_list.get("file_info_list"))
            return tuple(UploadFileEstimateSource(file_id=file_id) for file_id in dict.fromkeys(files.file_ids))
        case "notion_import":
            workspaces = _NOTION_SELECTIONS.validate_python(info_list.get("notion_info_list"))
            return tuple(
                NotionEstimateSource(
                    workspace_id=workspace.workspace_id,
                    credential_id=workspace.credential_id,
                    page_id=page.page_id,
                    page_type=page.page_type,
                )
                for workspace in workspaces
                for page in workspace.pages
            )
        case "website_crawl":
            values = info_list.get("website_info_list")
            if not isinstance(values, dict):
                raise ValueError("Website info list is required")
            website = WebsiteInfo.model_validate({"only_main_content": False, **values})
            job = WebsiteJobSelection(
                provider=website.provider,
                job_id=website.job_id,
            )
            return tuple(
                WebsiteEstimateSource(
                    job=job,
                    url=url,
                    only_main_content=website.only_main_content,
                )
                for url in website.urls
            )
        case _:
            raise ValueError("Data source type not support")


class DatasetApiKeyCreatePayload(BaseModel):
    # Knowledge bases to scope the key to. Both lists absent/empty => the key can access
    # every knowledge base in the tenant (default). Legacy datasets and KnowledgeFS spaces
    # live in different tables, so they are listed separately. Declared so the generated
    # client can send them.
    dataset_ids: list[str] = Field(default_factory=list)
    knowledge_space_ids: list[str] = Field(default_factory=list)


class ConsoleDatasetListQuery(BaseModel):
    page: int = Field(default=1, description="Page number")
    limit: int = Field(default=20, description="Number of items per page")
    keyword: str | None = Field(default=None, description="Search keyword")
    include_all: bool = Field(default=False, description="Include all datasets")
    ids: list[str] = Field(default_factory=list, description="Filter by dataset IDs")
    tag_ids: list[str] = Field(default_factory=list, description="Filter by tag IDs")
    creator_ids: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        default_factory=list,
        max_length=100,
        description="Filter by creator account IDs",
    )


class DatasetListItemResponse(DatasetDetailResponse):
    partial_member_list: list[str]
    knowledge_fs_upgrade: KnowledgeFSUpgradeDiscoveryResponse


class DatasetListResponse(ResponseModel):
    data: list[DatasetListItemResponse]
    has_more: bool
    limit: int
    total: int
    page: int


class DatasetDetailWithPartialMembersResponse(DatasetDetailResponse):
    partial_member_list: list[str] | None = None


class DatasetQueryFileInfoResponse(ResponseModel):
    id: str
    name: str
    size: int
    extension: str
    mime_type: str
    source_url: str


class DatasetQueryContentResponse(ResponseModel):
    content_type: QueryType
    content: str
    file_info: DatasetQueryFileInfoResponse | None = None


class DatasetQueryDetailResponse(ResponseModel):
    id: str
    queries: list[DatasetQueryContentResponse]
    source: DatasetQuerySource
    source_app_id: str | None
    created_by_role: CreatorUserRole
    created_by: str
    created_at: int

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_created_at(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class DatasetQueryListResponse(ResponseModel):
    data: list[DatasetQueryDetailResponse]
    has_more: bool
    limit: int
    total: int
    page: int


class RelatedAppResponse(ResponseModel):
    id: str
    name: str
    description: str
    mode: AppMode = Field(validation_alias="mode_compatible_with_agent")
    icon_type: IconType | None
    icon: str | None
    icon_background: str | None
    icon_url: str | None = None

    @model_validator(mode="after")
    def _set_icon_url(self) -> "RelatedAppResponse":
        self.icon_url = self.icon_url or build_icon_url(self.icon_type, self.icon)
        return self


class RelatedAppListResponse(ResponseModel):
    data: list[RelatedAppResponse]
    total: int


class ErrorDocsResponse(DocumentStatusListResponse):
    total: int


class IndexingEstimateResponse(IndexingEstimate):
    tokens: int
    total_price: float | int
    currency: str


class RetrievalSettingResponse(ResponseModel):
    retrieval_method: list[str]


class PartialMemberListResponse(ResponseModel):
    data: list[str]


class AutoDisableLogsResponse(ResponseModel):
    document_ids: list[str]
    count: int


class GraphEntityResponse(ResponseModel):
    id: str
    name: str
    display_name: str
    entity_type: str
    description: str
    frequency: int


class GraphRelationResponse(ResponseModel):
    id: str
    source_entity_id: str
    target_entity_id: str
    predicate: str
    description: str
    weight: float


class DatasetGraphStatsResponse(ResponseModel):
    entity_count: int
    relation_count: int
    entity_types: dict[str, int]
    # Lets the console show why a graph is empty or partial instead of
    # presenting extraction failures as "no graph yet".
    failed_chunk_count: int
    last_error: str | None
    last_failed_at: int | None
    # Extraction is still running, so an empty graph is not a final answer.
    building: bool

    @field_validator("last_failed_at", mode="before")
    @classmethod
    def _normalize_last_failed_at(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class DatasetGraphResponse(ResponseModel):
    entities: list[GraphEntityResponse]
    relations: list[GraphRelationResponse]


register_schema_models(
    console_ns,
    DatasetCreatePayload,
    DatasetUpdatePayload,
    IndexingEstimatePayload,
    ConsoleDatasetListQuery,
    DatasetGraphQuery,
    DatasetApiKeyCreatePayload,
    KnowledgeFSUpgradeStartPayload,
)
register_response_schema_models(
    console_ns,
    DatasetDetailResponse,
    DatasetDetailWithPartialMembersResponse,
    DatasetListResponse,
    DatasetQueryListResponse,
    IndexingEstimateResponse,
    RelatedAppListResponse,
    DocumentStatusListResponse,
    ErrorDocsResponse,
    RetrievalSettingResponse,
    PartialMemberListResponse,
    AutoDisableLogsResponse,
    DatasetGraphStatsResponse,
    DatasetGraphResponse,
    KnowledgeFSUpgradeJobResponse,
    KnowledgeFSUpgradeRetryResponse,
    KnowledgeFSUpgradeDiscoveryResponse,
    KnowledgeFSUpgradePreparationResponse,
    KnowledgeFSUpgradeJobListResponse,
)


@console_ns.route("/datasets")
class DatasetListApi(Resource):
    @console_ns.doc("get_datasets")
    @console_ns.doc(description="Get list of datasets")
    @console_ns.doc(params=query_params_from_model(ConsoleDatasetListQuery))
    @console_ns.response(
        HTTPStatus.OK, "Datasets retrieved successfully", console_ns.models[DatasetListResponse.__name__]
    )
    @console_account_admission(require_valid_enterprise_license=True)
    def get(self, request_context: RequestContext):
        query_params: dict[str, str | list[str]] = dict(request.args.to_dict())
        for key in ("ids", "tag_ids", "creator_ids"):
            if key in request.args:
                query_params[key] = request.args.getlist(key)
        query = ConsoleDatasetListQuery.model_validate(query_params)
        result = application_services().knowledge.datasets.list_accessible_datasets(
            request_context,
            DatasetListFilter(**query.model_dump()),
        )
        return dump_response(DatasetListResponse, result), HTTPStatus.OK

    @error_responses(DatasetNameDuplicateError)
    @console_ns.doc("create_dataset")
    @console_ns.doc(description="Create a new dataset")
    @console_ns.expect(console_ns.models[DatasetCreatePayload.__name__])
    @console_ns.response(
        201, "Dataset created successfully", console_ns.models[DatasetDetailWithPartialMembersResponse.__name__]
    )
    @console_ns.response(400, "Invalid request parameters")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    )
    @cloud_edition_billing_rate_limit_check("knowledge")
    @model_validate(DatasetCreatePayload)
    def post(self, req_data: DatasetCreatePayload, request_context: RequestContext):
        try:
            result = application_services().knowledge.datasets.create_dataset(
                request_context,
                values=req_data.model_dump(),
            )
        except Exception as error:
            _raise_dataset_create_error(error)
        return dump_response(
            DatasetDetailWithPartialMembersResponse,
            {**result, "permission_keys": get_dataset_permission_keys(request_context, result["id"])},
        ), 201


@console_ns.route("/datasets/<uuid:dataset_id>")
class DatasetApi(Resource):
    @console_ns.doc("get_dataset")
    @console_ns.doc(description="Get dataset details")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Dataset retrieved successfully",
        console_ns.models[DatasetDetailWithPartialMembersResponse.__name__],
    )
    @console_ns.response(404, "Dataset not found")
    @console_ns.response(403, "Permission denied")
    @console_account_admission()
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.get_dataset(
                request_context,
                dataset_id=str(dataset_id),
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(
            DatasetDetailWithPartialMembersResponse,
            {**result, "permission_keys": get_dataset_permission_keys(request_context, result["id"])},
        ), 200

    @console_ns.doc("update_dataset")
    @console_ns.doc(description="Update dataset details")
    @console_ns.expect(console_ns.models[DatasetUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Dataset updated successfully",
        console_ns.models[DatasetDetailWithPartialMembersResponse.__name__],
    )
    @console_ns.response(404, "Dataset not found")
    @console_ns.response(403, "Permission denied")
    @console_ns.response(409, "Dataset changed during the update")
    @error_responses(DatasetConcurrentUpdateError)
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),)
    )
    @cloud_edition_billing_rate_limit_check("knowledge")
    @model_validate(DatasetUpdatePayload)
    def patch(self, req_data: DatasetUpdatePayload, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.update_dataset(
                request_context,
                dataset_id=str(dataset_id),
                values=req_data.model_dump(exclude_unset=True),
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(
            DatasetDetailWithPartialMembersResponse,
            {**result, "permission_keys": get_dataset_permission_keys(request_context, result["id"])},
        ), 200

    @console_ns.response(204, "Dataset deleted successfully")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.DATASET_DELETE, DatasetId()),)
    )
    @cloud_edition_billing_rate_limit_check("knowledge")
    def delete(self, request_context: RequestContext, dataset_id: UUID):
        try:
            application_services().knowledge.datasets.delete_dataset(request_context, dataset_id=str(dataset_id))
        except Exception as error:
            _raise_dataset_error(error)
        return "", 204


@console_ns.route("/datasets/knowledge-fs-upgrade-jobs")
class DatasetKnowledgeFSUpgradeJobsApi(Resource):
    @console_ns.response(
        200,
        "Recoverable upgrade jobs from the Classic Knowledge Base to an Agent Knowledge Base",
        console_ns.models[KnowledgeFSUpgradeJobListResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        jobs = application_services().knowledge.upgrades.list_recoverable_jobs(request_context)
        return dump_response(KnowledgeFSUpgradeJobListResponse, {"data": [upgrade_job_response(job) for job in jobs]})


@console_ns.route("/datasets/<uuid:dataset_id>/knowledge-fs-upgrades")
class DatasetKnowledgeFSUpgradeApi(Resource):
    @console_ns.response(
        200,
        "Upgrade availability from the Classic Knowledge Base to an Agent Knowledge Base",
        console_ns.models[KnowledgeFSUpgradePreparationResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        with _upgrade_errors():
            discovery = application_services().knowledge.upgrades.discovery(request_context, dataset_id=str(dataset_id))
        return dump_response(KnowledgeFSUpgradePreparationResponse, discovery)

    @error_responses(KnowledgeFSUpgradeModelsUnavailableHTTPError)
    @console_ns.doc(params=_KNOWLEDGE_FS_UPGRADE_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.expect(console_ns.models[KnowledgeFSUpgradeStartPayload.__name__])
    @console_ns.response(
        202,
        "Upgrade from the Classic Knowledge Base to an Agent Knowledge Base accepted",
        console_ns.models[KnowledgeFSUpgradeJobResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    def post(self, request_context: RequestContext, dataset_id: UUID):
        try:
            payload = KnowledgeFSUpgradeStartPayload.model_validate(request.get_json() if request.is_json else {})
        except ValidationError as error:
            raise BadRequest("Invalid upgrade model selection") from error
        upgrades = application_services().knowledge.upgrades
        with _upgrade_errors():
            job = upgrades.start(
                request_context,
                dataset_id=str(dataset_id),
                idempotency_key=_knowledge_fs_upgrade_idempotency_key(),
                models=payload.models,
            )
        return dump_response(KnowledgeFSUpgradeJobResponse, upgrade_job_response(job)), 202


@console_ns.route("/datasets/<uuid:dataset_id>/knowledge-fs-upgrades/<string:job_id>")
class DatasetKnowledgeFSUpgradeJobApi(Resource):
    @console_ns.response(
        200,
        "Status of the upgrade from the Classic Knowledge Base to an Agent Knowledge Base",
        console_ns.models[KnowledgeFSUpgradeJobResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID, job_id: str):
        with _upgrade_errors():
            job = application_services().knowledge.upgrades.get_job(
                request_context, dataset_id=str(dataset_id), job_id=job_id
            )
        return dump_response(KnowledgeFSUpgradeJobResponse, upgrade_job_response(job))

    @console_ns.response(
        202,
        "Retry of the upgrade from the Classic Knowledge Base to an Agent Knowledge Base accepted",
        console_ns.models[KnowledgeFSUpgradeRetryResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),),
    )
    def post(self, request_context: RequestContext, dataset_id: UUID, job_id: str):
        with _upgrade_errors():
            job = application_services().knowledge.upgrades.retry(
                request_context, dataset_id=str(dataset_id), job_id=job_id
            )
        return dump_response(KnowledgeFSUpgradeRetryResponse, {"id": job.id, "status": "queued"}), 202


@console_ns.route("/datasets/<uuid:dataset_id>/use-check")
class DatasetUseCheckApi(Resource):
    @console_ns.doc("check_dataset_use")
    @console_ns.doc(description="Check if dataset is in use")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Dataset use status retrieved successfully",
        console_ns.models[UsageCheckResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.is_in_use(request_context, dataset_id=str(dataset_id))
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(UsageCheckResponse, {"is_using": result}), 200


class DatasetQueryListQuery(BaseModel):
    page: int = Field(default=1, description="Page number")
    limit: int = Field(default=20, description="Number of items per page")


@console_ns.route("/datasets/<uuid:dataset_id>/queries")
class DatasetQueryApi(Resource):
    @console_ns.doc("get_dataset_queries")
    @console_ns.doc(description="Get dataset query history")
    @console_ns.doc(params={"dataset_id": "Dataset ID", **query_params_from_model(DatasetQueryListQuery)})
    @console_ns.response(
        200,
        "Query history retrieved successfully",
        console_ns.models[DatasetQueryListResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.queries(
                request_context,
                dataset_id=str(dataset_id),
                page=request.args.get("page", default=1, type=int),
                limit=request.args.get("limit", default=20, type=int),
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(DatasetQueryListResponse, result), 200


@console_ns.route("/datasets/indexing-estimate")
class DatasetIndexingEstimateApi(Resource):
    @error_responses(DatasetAccessDeniedRequestError, IndexingEstimateError, ProviderNotInitializeError)
    @console_ns.doc("estimate_dataset_indexing")
    @console_ns.doc(description="Estimate dataset indexing cost")
    @console_ns.response(
        200,
        "Indexing estimate calculated successfully",
        console_ns.models[IndexingEstimateResponse.__name__],
    )
    @console_ns.expect(console_ns.models[IndexingEstimatePayload.__name__])
    @console_account_admission()
    @model_validate(IndexingEstimatePayload)
    def post(self, req_data: IndexingEstimatePayload, request_context: RequestContext):
        if req_data.dataset_id:
            checks = [RBACCheck(RBACPermission.DATASET_USE, DatasetId())]
            path_args = {"dataset_id": req_data.dataset_id}
        else:
            checks = [RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace())]
            path_args = None
        enforce_rbac_checks(
            tenant_id=request_context.active_workspace_id,
            account_id=request_context.account_id,
            checks=checks,
            path_args=path_args,
        )
        command = NewSourcesEstimateCommand(
            sources=_new_estimate_sources(req_data.info_list),
            process_rule=req_data.process_rule,
            doc_form=req_data.doc_form,
            doc_language=req_data.doc_language,
            dataset_id=req_data.dataset_id,
            indexing_technique=req_data.indexing_technique,
        )
        try:
            response = application_services().knowledge.indexing_estimates.estimate_new_sources(
                request_context,
                command,
            )
        except (
            IndexingEstimateCredentialUnavailableError,
            EstimateSourceNotFoundError,
            DatasetNotFoundError,
        ) as error:
            raise NotFoundError(description=str(error)) from error
        except DatasetAccessDeniedError as error:
            raise DatasetAccessDeniedRequestError(description=str(error)) from error
        except UnsupportedEstimateSourceError as error:
            raise InvalidArgumentError(description=str(error)) from error
        except IndexingEstimateProviderUnavailableError as error:
            raise ProviderNotInitializeError(str(error)) from error
        except IndexingEstimateExecutionError as error:
            raise IndexingEstimateError(str(error)) from error

        return (
            IndexingEstimateResponse(
                tokens=0,
                total_price=0,
                currency="USD",
                total_segments=response.total_segments,
                preview=response.preview,
                qa_preview=response.qa_preview,
            ).model_dump(mode="json", exclude_none=True),
            200,
        )


@console_ns.route("/datasets/<uuid:dataset_id>/related-apps")
class DatasetRelatedAppListApi(Resource):
    @console_ns.doc("get_dataset_related_apps")
    @console_ns.doc(description="Get applications related to dataset")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "Related apps retrieved successfully",
        console_ns.models[RelatedAppListResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.related_apps(request_context, dataset_id=str(dataset_id))
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(RelatedAppListResponse, result), HTTPStatus.OK


@console_ns.route("/datasets/<uuid:dataset_id>/indexing-status")
class DatasetIndexingStatusApi(Resource):
    @console_ns.doc("get_dataset_indexing_status")
    @console_ns.doc(description="Get dataset indexing status")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Indexing status retrieved successfully",
        console_ns.models[DocumentStatusListResponse.__name__],
    )
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.indexing_status(
                request_context, dataset_id=str(dataset_id)
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(DocumentStatusListResponse, result), 200


@console_ns.route("/datasets/api-keys")
class DatasetApiKeyApi(Resource):
    @console_ns.doc("get_dataset_api_keys")
    @console_ns.doc(description="Get dataset API keys")
    @console_ns.response(200, "API keys retrieved successfully", console_ns.models[ApiKeyList.__name__])
    @console_account_admission(
        allowed_roles=API_KEY_DELETE_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_API_KEY_MANAGE, Workspace()),),
    )
    def get(self, request_context: RequestContext):
        with api_key_errors():
            keys = application_services().dataset_api_keys.list_workspace_keys(request_context)
        return dump_response(ApiKeyList, build_masked_api_key_list(keys))

    @error_responses(ApiKeyLimitExceededHTTPError)
    @console_ns.expect(console_ns.models[DatasetApiKeyCreatePayload.__name__])
    @console_ns.response(200, "API key created successfully", console_ns.models[ApiKeyItem.__name__])
    @console_ns.response(400, "Maximum keys exceeded")
    @console_account_admission(
        allowed_roles=API_KEY_DELETE_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_API_KEY_MANAGE, Workspace()),),
    )
    def post(self, request_context: RequestContext):
        try:
            payload = DatasetApiKeyCreatePayload.model_validate(request.get_json() if request.get_data() else {})
        except ValidationError as error:
            raise BadRequest("dataset_ids and knowledge_space_ids must be lists of strings.") from error
        with api_key_create_errors():
            key = application_services().dataset_api_keys.create_workspace_key(
                request_context,
                tuple(dict.fromkeys(payload.dataset_ids)),
                knowledge_space_ids=tuple(dict.fromkeys(payload.knowledge_space_ids)),
            )
        return dump_response(ApiKeyItem, key), 200


@console_ns.route("/datasets/api-keys/<uuid:api_key_id>")
class DatasetApiDeleteApi(Resource):
    @console_ns.doc("delete_dataset_api_key")
    @console_ns.doc(description="Delete dataset API key")
    @console_ns.doc(params={"api_key_id": "API key ID"})
    @console_ns.response(204, "API key deleted successfully")
    @console_account_admission(
        allowed_roles=API_KEY_DELETE_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_API_KEY_MANAGE, Workspace()),),
    )
    def delete(self, request_context: RequestContext, api_key_id: UUID):
        with api_key_errors():
            application_services().dataset_api_keys.delete_workspace_key(request_context, str(api_key_id))
        return "", 204


@console_ns.route("/datasets/<uuid:dataset_id>/api-keys/<string:status>")
class DatasetEnableApiApi(Resource):
    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),)
    )
    def post(self, request_context: RequestContext, dataset_id: UUID, status: str):
        try:
            application_services().knowledge.datasets.set_api_enabled(
                request_context, dataset_id=str(dataset_id), status=status
            )
        except Exception as error:
            _raise_dataset_error(error)
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route("/datasets/api-base-info")
class DatasetApiBaseUrlApi(Resource):
    @console_ns.doc("get_dataset_api_base_info")
    @console_ns.doc(description="Get dataset API base information")
    @console_ns.response(200, "API base info retrieved successfully", console_ns.models[ApiBaseUrlResponse.__name__])
    @console_account_admission()
    def get(self, request_context: RequestContext):
        base = application_services().knowledge.datasets.api_base_url(
            request_context, request_base_url=request.host_url.rstrip("/")
        )
        return ApiBaseUrlResponse(api_base_url=base).model_dump(mode="json")


@console_ns.route("/datasets/retrieval-setting")
class DatasetRetrievalSettingApi(Resource):
    @console_ns.doc("get_dataset_retrieval_setting")
    @console_ns.doc(description="Get dataset retrieval settings")
    @console_ns.response(
        200, "Retrieval settings retrieved successfully", console_ns.models[RetrievalSettingResponse.__name__]
    )
    @console_account_admission()
    def get(self, request_context: RequestContext):
        result = application_services().knowledge.datasets.retrieval_settings(request_context)
        return dump_response(RetrievalSettingResponse, result)


@console_ns.route("/datasets/retrieval-setting/<string:vector_type>")
class DatasetRetrievalSettingMockApi(Resource):
    @console_ns.doc("get_dataset_retrieval_setting_mock")
    @console_ns.doc(description="Get mock dataset retrieval settings by vector type")
    @console_ns.doc(params={"vector_type": "Vector store type"})
    @console_ns.response(
        200,
        "Mock retrieval settings retrieved successfully",
        console_ns.models[RetrievalSettingResponse.__name__],
    )
    @console_account_admission()
    def get(self, request_context: RequestContext, vector_type: str):
        result = application_services().knowledge.datasets.retrieval_settings(
            request_context, vector_type=vector_type, is_mock=True
        )
        return dump_response(RetrievalSettingResponse, result)


@console_ns.route("/datasets/<uuid:dataset_id>/error-docs")
class DatasetErrorDocs(Resource):
    @console_ns.doc("get_dataset_error_docs")
    @console_ns.doc(description="Get dataset error documents")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(200, "Error documents retrieved successfully", console_ns.models[ErrorDocsResponse.__name__])
    @console_ns.response(404, "Dataset not found")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.error_documents(
                request_context, dataset_id=str(dataset_id)
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(ErrorDocsResponse, result), 200


@console_ns.route("/datasets/<uuid:dataset_id>/permission-part-users")
class DatasetPermissionUserListApi(Resource):
    @console_ns.doc("get_dataset_permission_users")
    @console_ns.doc(description="Get dataset permission user list")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Permission users retrieved successfully",
        console_ns.models[PartialMemberListResponse.__name__],
    )
    @console_ns.response(404, "Dataset not found")
    @console_ns.response(403, "Permission denied")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.partial_members(
                request_context, dataset_id=str(dataset_id)
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(PartialMemberListResponse, {"data": result}), 200


@console_ns.route("/datasets/<uuid:dataset_id>/auto-disable-logs")
class DatasetAutoDisableLogApi(Resource):
    @console_ns.doc("get_dataset_auto_disable_logs")
    @console_ns.doc(description="Get dataset auto disable logs")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Auto disable logs retrieved successfully",
        console_ns.models[AutoDisableLogsResponse.__name__],
    )
    @console_ns.response(404, "Dataset not found")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.auto_disable_logs(
                request_context, dataset_id=str(dataset_id)
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(AutoDisableLogsResponse, result), 200


@console_ns.route("/datasets/<uuid:dataset_id>/graph/stats")
class DatasetGraphStatsApi(Resource):
    @console_ns.doc("get_dataset_graph_stats")
    @console_ns.doc(description="Get knowledge graph statistics for a dataset")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(
        200,
        "Graph statistics retrieved successfully",
        console_ns.models[DatasetGraphStatsResponse.__name__],
    )
    @console_ns.response(404, "Dataset not found")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    def get(self, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.graph_stats(request_context, dataset_id=str(dataset_id))
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(DatasetGraphStatsResponse, result), 200


@console_ns.route("/datasets/<uuid:dataset_id>/graph")
class DatasetGraphApi(Resource):
    @console_ns.doc("get_dataset_graph")
    @console_ns.doc(description="Inspect the knowledge graph extracted from a dataset's documents")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.doc(params=query_params_from_model(DatasetGraphQuery))
    @console_ns.response(200, "Graph retrieved successfully", console_ns.models[DatasetGraphResponse.__name__])
    @console_ns.response(404, "Dataset not found")
    @console_account_admission(rbac_checks=(RBACCheck(RBACPermission.DATASET_READONLY, DatasetId()),))
    @model_validate(DatasetGraphQuery)
    def get(self, args: DatasetGraphQuery, request_context: RequestContext, dataset_id: UUID):
        try:
            result = application_services().knowledge.datasets.graph(
                request_context, dataset_id=str(dataset_id), query=args.query, limit=args.limit
            )
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(DatasetGraphResponse, result), 200


@console_ns.route("/datasets/<uuid:dataset_id>/graph/retry")
class DatasetGraphRetryApi(Resource):
    @console_ns.doc("retry_dataset_graph")
    @console_ns.doc(description="Retry knowledge graph extraction for the chunks that failed")
    @console_ns.doc(params={"dataset_id": "Dataset ID"})
    @console_ns.response(200, "Retry queued", console_ns.models[SimpleResultResponse.__name__])
    @console_ns.response(404, "Dataset not found")
    @console_account_admission(
        allowed_roles=_DATASET_EDIT_ROLES, rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()),)
    )
    @cloud_edition_billing_rate_limit_check("knowledge")
    def post(self, request_context: RequestContext, dataset_id: UUID):
        try:
            application_services().knowledge.datasets.retry_graph(request_context, dataset_id=str(dataset_id))
        except Exception as error:
            _raise_dataset_error(error)
        return dump_response(SimpleResultResponse, {"result": "success"}), 200
