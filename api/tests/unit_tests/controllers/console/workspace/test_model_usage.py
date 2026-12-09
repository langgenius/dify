from inspect import unwrap
from unittest.mock import patch

from flask import Flask

from controllers.console.workspace.model_usage import (
    ModelUsageListApi,
    ModelUsageListQuery,
    ModelUsageReferenceListApi,
    ModelUsageReferenceListQuery,
)
from domain.model_usage.model_reference import ModelReferenceKind, ModelReferenceType
from machinery.context import RequestContext
from models.model import AppMode
from services.model_usage_query_service import (
    ModelUsage,
    ModelUsageReferencePage,
    ModelUsageScope,
    ModelUsageSummary,
)

REQUEST_CONTEXT = RequestContext(
    request_id="request-1",
    trace_id=None,
    account_id="account-1",
    active_workspace_id="workspace-1",
)


def _summary(model: str = "gpt-4o") -> ModelUsageSummary:
    return ModelUsageSummary(
        provider="langgenius/openai/openai",
        model=model,
        mode="chat",
        model_type=ModelReferenceType.LLM,
        app_count=1,
        unpublished_app_count=0,
        published_app_count=1,
    )


def _usage() -> ModelUsage:
    return ModelUsage(
        provider="langgenius/openai/openai",
        model="gpt-4o",
        mode="chat",
        model_type=ModelReferenceType.LLM,
        kind=ModelReferenceKind.LLM,
        app_id="app-1",
        app_name="Support bot",
        app_mode="workflow",
        icon_type="emoji",
        icon="robot",
        icon_background="#ffffff",
        node_id="node-1",
        node_title="Summarise",
        node_type="llm",
        dynamic=False,
        published=True,
    )


def test_list_model_usages_returns_summaries(app: Flask) -> None:
    api = ModelUsageListApi()
    method = unwrap(api.get)

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.model_usage.application_services") as services,
    ):
        services.return_value.model_usage.list_models.return_value = (_summary(),)
        result = method(api, ModelUsageListQuery(), REQUEST_CONTEXT)

    assert result == {
        "data": [
            {
                "provider": "langgenius/openai/openai",
                "model": "gpt-4o",
                "model_type": "llm",
                "mode": "chat",
                "app_count": 1,
                "unpublished_app_count": 0,
                "published_app_count": 1,
            }
        ]
    }
    filters = services.return_value.model_usage.list_models.call_args.args[1]
    assert filters.scope is ModelUsageScope.ALL


def test_list_model_usages_forwards_filters(app: Flask) -> None:
    api = ModelUsageListApi()
    method = unwrap(api.get)
    query = ModelUsageListQuery(
        provider="openai",
        model="gpt-4o",
        model_type=ModelReferenceType.LLM,
        app_mode=AppMode.CHAT,
        scope=ModelUsageScope.PUBLISHED,
    )

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.model_usage.application_services") as services,
    ):
        services.return_value.model_usage.list_models.return_value = ()
        method(api, query, REQUEST_CONTEXT)

    filters = services.return_value.model_usage.list_models.call_args.args[1]
    assert (filters.provider, filters.model, filters.model_type, filters.scope) == (
        "openai",
        "gpt-4o",
        ModelReferenceType.LLM,
        ModelUsageScope.PUBLISHED,
    )
    assert filters.app_mode is AppMode.CHAT


def test_list_model_usage_references_returns_page(app: Flask) -> None:
    api = ModelUsageReferenceListApi()
    method = unwrap(api.get)

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.model_usage.application_services") as services,
    ):
        services.return_value.model_usage.list_references.return_value = ModelUsageReferencePage(
            items=(_usage(),),
            total=1,
            page=1,
            limit=20,
            has_more=False,
        )
        result = method(api, ModelUsageReferenceListQuery(), REQUEST_CONTEXT)

    assert result == {
        "data": [
            {
                "app_id": "app-1",
                "app_name": "Support bot",
                "app_mode": "workflow",
                "icon_type": "emoji",
                "icon": "robot",
                "icon_background": "#ffffff",
                "published": True,
                "node_id": "node-1",
                "node_title": "Summarise",
                "node_type": "llm",
                "kind": "llm",
                "dynamic": False,
            }
        ],
        "page": 1,
        "limit": 20,
        "total": 1,
        "has_more": False,
    }


def test_list_model_usage_references_forwards_pagination(app: Flask) -> None:
    api = ModelUsageReferenceListApi()
    method = unwrap(api.get)
    query = ModelUsageReferenceListQuery(provider="langgenius/openai/openai", model="gpt-4o", page=3, limit=50)

    with (
        app.test_request_context("/"),
        patch("controllers.console.workspace.model_usage.application_services") as services,
    ):
        services.return_value.model_usage.list_references.return_value = ModelUsageReferencePage(
            items=(),
            total=0,
            page=3,
            limit=50,
            has_more=False,
        )
        method(api, query, REQUEST_CONTEXT)

    call = services.return_value.model_usage.list_references.call_args
    assert call.kwargs == {"page": 3, "limit": 50}
