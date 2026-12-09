from inspect import unwrap
from unittest.mock import patch

from flask import Flask

from controllers.console.workspace.knowledge_model_usage import (
    KnowledgeModelUsageListApi,
    KnowledgeModelUsageListQuery,
    KnowledgeModelUsageReferenceListApi,
    KnowledgeModelUsageReferenceListQuery,
)
from domain.model_usage.dataset_model_reference import DatasetModelType
from machinery.context import RequestContext
from services.dataset_model_usage_query_service import (
    DatasetModelUsage,
    DatasetModelUsageReferencePage,
    DatasetModelUsageSummary,
)

REQUEST_CONTEXT = RequestContext(
    request_id="request-1",
    trace_id=None,
    account_id="account-1",
    active_workspace_id="workspace-1",
)


def _summary(model_type: DatasetModelType = DatasetModelType.TEXT_EMBEDDING) -> DatasetModelUsageSummary:
    return DatasetModelUsageSummary(
        provider="langgenius/openai/openai",
        model="text-embedding-3-small",
        model_type=model_type,
        dataset_count=1,
    )


def _usage() -> DatasetModelUsage:
    return DatasetModelUsage(
        provider="langgenius/openai/openai",
        model="text-embedding-3-small",
        model_type=DatasetModelType.TEXT_EMBEDDING,
        dataset_id="dataset-1",
        dataset_name="Support docs",
        icon_type="emoji",
        icon="📚",
        icon_background="#FFEAD5",
        icon_url=None,
    )


def test_list_knowledge_model_usages_returns_summaries(app: Flask) -> None:
    api = KnowledgeModelUsageListApi()
    method = unwrap(api.get)

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.knowledge_model_usage.application_services") as services,
    ):
        services.return_value.knowledge_model_usage.list_models.return_value = (_summary(),)
        result = method(api, KnowledgeModelUsageListQuery(), REQUEST_CONTEXT)

    assert result == {
        "data": [
            {
                "provider": "langgenius/openai/openai",
                "model": "text-embedding-3-small",
                "model_type": "text-embedding",
                "dataset_count": 1,
            }
        ]
    }
    filters = services.return_value.knowledge_model_usage.list_models.call_args.args[1]
    assert (filters.provider, filters.model, filters.model_type) == (None, None, None)


def test_list_knowledge_model_usages_forwards_filters(app: Flask) -> None:
    api = KnowledgeModelUsageListApi()
    method = unwrap(api.get)
    query = KnowledgeModelUsageListQuery(
        provider="openai",
        model="rerank",
        model_type=DatasetModelType.RERANK,
    )

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.knowledge_model_usage.application_services") as services,
    ):
        services.return_value.knowledge_model_usage.list_models.return_value = ()
        method(api, query, REQUEST_CONTEXT)

    filters = services.return_value.knowledge_model_usage.list_models.call_args.args[1]
    assert (filters.provider, filters.model, filters.model_type) == (
        "openai",
        "rerank",
        DatasetModelType.RERANK,
    )


def test_list_knowledge_model_usage_references_returns_page(app: Flask) -> None:
    api = KnowledgeModelUsageReferenceListApi()
    method = unwrap(api.get)

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.knowledge_model_usage.application_services") as services,
    ):
        services.return_value.knowledge_model_usage.list_references.return_value = DatasetModelUsageReferencePage(
            items=(_usage(),),
            total=1,
            page=1,
            limit=20,
            has_more=False,
        )
        result = method(api, KnowledgeModelUsageReferenceListQuery(), REQUEST_CONTEXT)

    assert result == {
        "data": [
            {
                "dataset_id": "dataset-1",
                "dataset_name": "Support docs",
                "icon_type": "emoji",
                "icon": "📚",
                "icon_background": "#FFEAD5",
                "icon_url": None,
                "provider": "langgenius/openai/openai",
                "model": "text-embedding-3-small",
                "model_type": "text-embedding",
            }
        ],
        "page": 1,
        "limit": 20,
        "total": 1,
        "has_more": False,
    }


def test_list_knowledge_model_usage_references_forwards_pagination(app: Flask) -> None:
    api = KnowledgeModelUsageReferenceListApi()
    method = unwrap(api.get)
    query = KnowledgeModelUsageReferenceListQuery(
        provider="langgenius/openai/openai",
        model="text-embedding-3-small",
        page=3,
        limit=50,
    )

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.knowledge_model_usage.application_services") as services,
    ):
        services.return_value.knowledge_model_usage.list_references.return_value = DatasetModelUsageReferencePage(
            items=(),
            total=0,
            page=3,
            limit=50,
            has_more=False,
        )
        method(api, query, REQUEST_CONTEXT)

    call = services.return_value.knowledge_model_usage.list_references.call_args
    assert call.kwargs == {"page": 3, "limit": 50}
