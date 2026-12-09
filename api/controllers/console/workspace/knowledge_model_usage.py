"""Console endpoints that report where a workspace's knowledge bases use models.

The endpoints are read-only and tenant-scoped. They exist so an operator can
answer two questions without opening every knowledge base: which embedding and
reranking models do our knowledge bases use, and which knowledge bases use this
particular model. Both questions matter when a provider discontinues a model and
its replacement must be applied everywhere.

The list endpoint returns aggregates; the references endpoint returns the
individual knowledge bases behind one aggregate and is what a UI drills into.
Both share the same filters and the same visibility rule, so a caller can never
see a knowledge base in one response that the other would hide. The workflow
inventory lives in :mod:`controllers.console.workspace.model_usage`; the two are
separate surfaces because apps and knowledge bases have different editors.
"""

from typing import Any

from flask_restx import Resource
from pydantic import BaseModel, Field

from controllers.common.schema import (
    query_params_from_model,
    register_enum_models,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from domain.model_usage.dataset_model_reference import DatasetModelType
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from machinery.context import RequestContext
from services.dataset_model_usage_query_service import (
    DatasetModelUsageFilters,
    DatasetModelUsageSummary,
)


class KnowledgeModelUsageListQuery(BaseModel):
    """Filters shared by the summary and the reference list."""

    provider: str | None = Field(
        default=None,
        description="Canonical provider identifier, for example langgenius/openai/openai",
    )
    model: str | None = Field(default=None, description="Case-insensitive substring of the model name")
    model_type: DatasetModelType | None = Field(
        default=None, description="Restrict results to one model runtime, for example text-embedding"
    )


class KnowledgeModelUsageReferenceListQuery(KnowledgeModelUsageListQuery):
    """Filters plus pagination for the reference list."""

    page: int = Field(default=1, ge=1, description="Page number, starting at 1")
    limit: int = Field(default=20, ge=1, le=100, description="Items per page (1-100)")


class KnowledgeModelUsageSummaryResponse(ResponseModel):
    provider: str
    model: str
    model_type: DatasetModelType
    dataset_count: int


class KnowledgeModelUsageListResponse(ResponseModel):
    data: list[KnowledgeModelUsageSummaryResponse]


class KnowledgeModelUsageReferenceResponse(ResponseModel):
    dataset_id: str
    dataset_name: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None
    provider: str
    model: str
    model_type: DatasetModelType


class KnowledgeModelUsageReferenceListResponse(ResponseModel):
    data: list[KnowledgeModelUsageReferenceResponse]
    page: int
    limit: int
    total: int
    has_more: bool


register_enum_models(console_ns, DatasetModelType)
register_schema_models(console_ns, KnowledgeModelUsageListQuery, KnowledgeModelUsageReferenceListQuery)
register_response_schema_models(
    console_ns,
    KnowledgeModelUsageSummaryResponse,
    KnowledgeModelUsageListResponse,
    KnowledgeModelUsageReferenceResponse,
    KnowledgeModelUsageReferenceListResponse,
)


def _filters(query: KnowledgeModelUsageListQuery) -> DatasetModelUsageFilters:
    """Translate transport query values into the application filter value."""

    return DatasetModelUsageFilters(
        provider=query.provider,
        model=query.model,
        model_type=query.model_type,
    )


@console_ns.route("/workspaces/current/knowledge-model-usages")
class KnowledgeModelUsageListApi(Resource):
    @console_ns.doc("list_knowledge_model_usages")
    @console_ns.doc(description="List every model the workspace's knowledge bases select")
    @console_ns.doc(params=query_params_from_model(KnowledgeModelUsageListQuery))
    @console_ns.response(
        200,
        "Knowledge-base model usages retrieved successfully",
        console_ns.models[KnowledgeModelUsageListResponse.__name__],
    )
    @console_account_admission()
    @model_validate(KnowledgeModelUsageListQuery)
    def get(self, query: KnowledgeModelUsageListQuery, request_context: RequestContext) -> dict[str, Any]:
        summaries = application_services().knowledge_model_usage.list_models(request_context, _filters(query))
        return dump_response(KnowledgeModelUsageListResponse, {"data": _summary_items(summaries)})


@console_ns.route("/workspaces/current/knowledge-model-usages/references")
class KnowledgeModelUsageReferenceListApi(Resource):
    @console_ns.doc("list_knowledge_model_usage_references")
    @console_ns.doc(description="List the knowledge bases that select one model")
    @console_ns.doc(params=query_params_from_model(KnowledgeModelUsageReferenceListQuery))
    @console_ns.response(
        200,
        "Knowledge-base model usage references retrieved successfully",
        console_ns.models[KnowledgeModelUsageReferenceListResponse.__name__],
    )
    @console_account_admission()
    @model_validate(KnowledgeModelUsageReferenceListQuery)
    def get(self, query: KnowledgeModelUsageReferenceListQuery, request_context: RequestContext) -> dict[str, Any]:
        page = application_services().knowledge_model_usage.list_references(
            request_context,
            _filters(query),
            page=query.page,
            limit=query.limit,
        )
        return dump_response(
            KnowledgeModelUsageReferenceListResponse,
            {
                "data": [
                    {
                        "dataset_id": item.dataset_id,
                        "dataset_name": item.dataset_name,
                        "icon_type": item.icon_type,
                        "icon": item.icon,
                        "icon_background": item.icon_background,
                        "icon_url": item.icon_url,
                        "provider": item.provider,
                        "model": item.model,
                        "model_type": item.model_type,
                    }
                    for item in page.items
                ],
                "page": page.page,
                "limit": page.limit,
                "total": page.total,
                "has_more": page.has_more,
            },
        )


def _summary_items(summaries: tuple[DatasetModelUsageSummary, ...]) -> list[dict[str, object]]:
    """Project summaries onto the public response fields.

    The response model is validated from plain dictionaries so the enums are
    emitted as their string values and no internal-only attribute leaks into the
    contract.
    """

    return [
        {
            "provider": summary.provider,
            "model": summary.model,
            "model_type": summary.model_type,
            "dataset_count": summary.dataset_count,
        }
        for summary in summaries
    ]
