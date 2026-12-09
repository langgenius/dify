"""Console endpoints that report where a workspace's workflows use models.

The endpoints are read-only and tenant-scoped. They exist so an operator can
answer two questions without opening every app: which models do our workflows
use, and which workflows use this particular model. Both questions matter when
a provider discontinues a model and its replacement must be applied everywhere.

The list endpoint returns aggregates; the references endpoint returns the
individual node fields behind one aggregate and is what a UI drills into. Both
share the same filters and the same visibility rule, so a caller can never see
an app in one response that the other would hide.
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
from domain.model_usage.model_reference import ModelReferenceKind, ModelReferenceType
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.helper import dump_response
from machinery.context import RequestContext
from models.model import AppMode
from services.model_usage_query_service import (
    ModelUsage,
    ModelUsageFilters,
    ModelUsageScope,
)


class ModelUsageListQuery(BaseModel):
    """Filters shared by the summary and the reference list."""

    provider: str | None = Field(
        default=None,
        description="Canonical provider identifier, for example langgenius/openai/openai",
    )
    model: str | None = Field(default=None, description="Case-insensitive substring of the model name")
    model_type: ModelReferenceType | None = Field(
        default=None, description="Restrict results to one model runtime, for example llm"
    )
    app_mode: AppMode | None = Field(
        default=None,
        description="Restrict results to one app type, for example workflow or chat",
    )
    scope: ModelUsageScope = Field(
        default=ModelUsageScope.ALL,
        description="Publication state to inspect: all, published, or unpublished",
    )


class ModelUsageReferenceListQuery(ModelUsageListQuery):
    """Filters plus pagination for the reference list."""

    page: int = Field(default=1, ge=1, description="Page number, starting at 1")
    limit: int = Field(default=20, ge=1, le=100, description="Items per page (1-100)")


class ModelUsageSummaryResponse(ResponseModel):
    provider: str
    model: str
    model_type: ModelReferenceType
    mode: str | None = None
    app_count: int
    unpublished_app_count: int
    published_app_count: int


class ModelUsageListResponse(ResponseModel):
    data: list[ModelUsageSummaryResponse]


class ModelUsageReferenceResponse(ResponseModel):
    app_id: str
    app_name: str
    app_mode: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    published: bool
    node_id: str
    node_title: str
    node_type: str
    kind: ModelReferenceKind
    dynamic: bool


class ModelUsageReferenceListResponse(ResponseModel):
    data: list[ModelUsageReferenceResponse]
    page: int
    limit: int
    total: int
    has_more: bool


register_enum_models(console_ns, ModelReferenceType, ModelUsageScope, ModelReferenceKind)
register_schema_models(console_ns, ModelUsageListQuery, ModelUsageReferenceListQuery)
register_response_schema_models(
    console_ns,
    ModelUsageSummaryResponse,
    ModelUsageListResponse,
    ModelUsageReferenceResponse,
    ModelUsageReferenceListResponse,
)


def _filters(query: ModelUsageListQuery) -> ModelUsageFilters:
    """Translate transport query values into the application filter value."""

    return ModelUsageFilters(
        provider=query.provider,
        model=query.model,
        model_type=query.model_type,
        app_mode=query.app_mode,
        scope=query.scope,
    )


@console_ns.route("/workspaces/current/model-usages")
class ModelUsageListApi(Resource):
    @console_ns.doc("list_model_usages")
    @console_ns.doc(description="List every model the workspace's workflow nodes select")
    @console_ns.doc(params=query_params_from_model(ModelUsageListQuery))
    @console_ns.response(
        200,
        "Model usages retrieved successfully",
        console_ns.models[ModelUsageListResponse.__name__],
    )
    @console_account_admission()
    @model_validate(ModelUsageListQuery)
    def get(self, query: ModelUsageListQuery, request_context: RequestContext) -> dict[str, Any]:
        summaries = application_services().model_usage.list_models(request_context, _filters(query))
        return dump_response(ModelUsageListResponse, {"data": summaries})


@console_ns.route("/workspaces/current/model-usages/references")
class ModelUsageReferenceListApi(Resource):
    @console_ns.doc("list_model_usage_references")
    @console_ns.doc(description="List the workflow nodes that select one model")
    @console_ns.doc(params=query_params_from_model(ModelUsageReferenceListQuery))
    @console_ns.response(
        200,
        "Model usage references retrieved successfully",
        console_ns.models[ModelUsageReferenceListResponse.__name__],
    )
    @console_account_admission()
    @model_validate(ModelUsageReferenceListQuery)
    def get(self, query: ModelUsageReferenceListQuery, request_context: RequestContext) -> dict[str, Any]:
        page = application_services().model_usage.list_references(
            request_context,
            _filters(query),
            page=query.page,
            limit=query.limit,
        )
        return dump_response(
            ModelUsageReferenceListResponse,
            {
                "data": _reference_items(page.items),
                "page": page.page,
                "limit": page.limit,
                "total": page.total,
                "has_more": page.has_more,
            },
        )


def _reference_items(items: tuple[ModelUsage, ...]) -> list[dict[str, object]]:
    """Project usage records onto the public response fields.

    The response model is validated from plain dictionaries so the enums are
    emitted as their string values and no internal-only attribute leaks into the
    contract.
    """

    return [
        {
            "app_id": item.app_id,
            "app_name": item.app_name,
            "app_mode": item.app_mode,
            "icon_type": item.icon_type,
            "icon": item.icon,
            "icon_background": item.icon_background,
            "published": item.published,
            "node_id": item.node_id,
            "node_title": item.node_title,
            "node_type": item.node_type,
            "kind": item.kind,
            "dynamic": item.dynamic,
        }
        for item in items
    ]
