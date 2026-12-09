from collections.abc import Sequence

from domain.model_usage.model_reference import (
    APP_MODEL_NODE_ID,
    ModelReferenceKind,
    ModelReferenceType,
)
from machinery.context import RequestContext
from services.model_usage_query_service import (
    ModelUsageFilters,
    ModelUsageQueryService,
    ModelUsageScope,
    ModelUsageSummary,
    WorkflowScope,
    WorkflowSource,
)

CONTEXT = RequestContext(
    request_id="request-1",
    trace_id=None,
    account_id="account-1",
    active_workspace_id="workspace-1",
)


def _llm_node(
    *,
    node_id: str,
    title: str = "LLM",
    provider: str = "langgenius/openai/openai",
    model: str = "gpt-4o",
    node_type: str = "llm",
    model_selector: object = None,
) -> dict[str, object]:
    data: dict[str, object] = {
        "type": node_type,
        "title": title,
        "model": {"provider": provider, "name": model, "mode": "chat"},
    }
    if model_selector is not None:
        data["model_selector"] = model_selector
    return {"id": node_id, "data": data}


def _source(
    *,
    app_id: str,
    scope: WorkflowScope,
    app_name: str | None = None,
    maintainer: str | None = None,
    nodes: Sequence[dict[str, object]] | None = None,
    environment_variables: dict[str, object] | None = None,
) -> WorkflowSource:
    return WorkflowSource(
        app_id=app_id,
        app_name=app_name or app_id,
        app_mode="workflow",
        icon_type="emoji",
        icon="robot",
        icon_background="#ffffff",
        maintainer=maintainer,
        scope=scope,
        graph={"nodes": list(nodes or [_llm_node(node_id=f"{app_id}-node")]), "edges": []},
        environment_variables=environment_variables or {},
    )


def _app_source(
    *,
    app_id: str,
    app_mode: str = "chat",
    app_name: str | None = None,
    app_model: dict[str, object] | None = None,
) -> WorkflowSource:
    """Build an app-level source for an app type that has no workflow."""

    return WorkflowSource(
        app_id=app_id,
        app_name=app_name or app_id,
        app_mode=app_mode,
        icon_type="emoji",
        icon="robot",
        icon_background="#ffffff",
        maintainer=None,
        scope=None,
        graph={},
        environment_variables={},
        app_model=app_model
        if app_model is not None
        else {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
    )


class _FakeSources:
    def __init__(self, sources: Sequence[WorkflowSource]) -> None:
        self._sources = tuple(sources)
        self.requested_tenants: list[str] = []

    def list_workflow_sources(self, *, tenant_id: str) -> Sequence[WorkflowSource]:
        self.requested_tenants.append(tenant_id)
        return self._sources


class _FakeVisibility:
    def __init__(self, accessible: set[str] | None) -> None:
        self._accessible = accessible

    def accessible_app_ids(self, _context: RequestContext) -> set[str] | None:
        return self._accessible


def _service(
    sources: Sequence[WorkflowSource],
    *,
    accessible: set[str] | None = None,
) -> tuple[ModelUsageQueryService, _FakeSources]:
    source_port = _FakeSources(sources)
    return (
        ModelUsageQueryService(
            sources=source_port,
            visibility=_FakeVisibility(accessible),  # pyrefly: ignore[bad-argument-type]
        ),
        source_port,
    )


def _summaries(
    service: ModelUsageQueryService,
    filters: ModelUsageFilters | None = None,
) -> tuple[ModelUsageSummary, ...]:
    return service.list_models(CONTEXT, filters or ModelUsageFilters())


def test_summary_counts_apps_that_use_each_model() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-2", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="b")]),
            _source(
                app_id="app-3",
                scope=WorkflowScope.PUBLISHED,
                nodes=[_llm_node(node_id="c", model="gpt-4o-mini")],
            ),
        ]
    )

    summaries = _summaries(service)

    assert [(summary.model, summary.app_count) for summary in summaries] == [
        ("gpt-4o", 2),
        ("gpt-4o-mini", 1),
    ]


def test_summary_counts_published_and_unpublished_apps_disjointly() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-1", scope=WorkflowScope.DRAFT, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-2", scope=WorkflowScope.DRAFT, nodes=[_llm_node(node_id="b")]),
        ]
    )

    [summary] = _summaries(service)

    assert (summary.app_count, summary.published_app_count, summary.unpublished_app_count) == (2, 1, 1)


def test_summary_orders_by_app_count_then_provider_and_model() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-2", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="b")]),
            _source(
                app_id="app-3",
                scope=WorkflowScope.PUBLISHED,
                nodes=[
                    _llm_node(
                        node_id="c",
                        provider="langgenius/azure/azure",
                        model="gpt-4o",
                    )
                ],
            ),
        ]
    )

    summaries = _summaries(service)

    assert [(summary.provider, summary.model, summary.app_count) for summary in summaries] == [
        ("langgenius/openai/openai", "gpt-4o", 2),
        ("langgenius/azure/azure", "gpt-4o", 1),
    ]


def test_model_filter_matches_a_case_insensitive_substring() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(
                app_id="app-2",
                scope=WorkflowScope.PUBLISHED,
                nodes=[_llm_node(node_id="b", model="claude-sonnet-4-5")],
            ),
        ]
    )

    summaries = _summaries(service, ModelUsageFilters(model="SONNET"))

    assert [summary.model for summary in summaries] == ["claude-sonnet-4-5"]


def test_provider_filter_accepts_a_legacy_bare_provider_name() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(
                app_id="app-2",
                scope=WorkflowScope.PUBLISHED,
                nodes=[_llm_node(node_id="b", provider="langgenius/azure/azure")],
            ),
        ]
    )

    references = service.list_references(
        CONTEXT,
        ModelUsageFilters(provider="openai"),
        page=1,
        limit=10,
    )

    assert references.total == 1
    assert references.items[0].app_id == "app-1"


def test_model_type_filter_excludes_other_runtimes() -> None:
    nodes: list[dict[str, object]] = [
        {
            "id": "retrieval",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "single",
                "single_retrieval_config": {
                    "model": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}
                },
                "multiple_retrieval_config": {
                    "reranking_enable": True,
                    "reranking_mode": "reranking_model",
                    "reranking_model": {
                        "provider": "langgenius/cohere/cohere",
                        "model": "rerank-v3",
                    },
                },
            },
        }
    ]
    service, _ = _service([_source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=nodes)])

    rerank_only = _summaries(service, ModelUsageFilters(model_type=ModelReferenceType.RERANK))
    llm_only = _summaries(service, ModelUsageFilters(model_type=ModelReferenceType.LLM))

    assert [(summary.model, summary.model_type) for summary in rerank_only] == [
        ("rerank-v3", ModelReferenceType.RERANK)
    ]
    assert [(summary.model, summary.model_type) for summary in llm_only] == [("gpt-4o", ModelReferenceType.LLM)]


def test_same_model_in_two_fields_of_one_node_stays_two_references() -> None:
    nodes: list[dict[str, object]] = [
        {
            "id": "retrieval",
            "data": {
                "type": "knowledge-retrieval",
                "title": "Retrieval",
                "dataset_ids": ["dataset-1"],
                "retrieval_mode": "single",
                "metadata_filtering_mode": "automatic",
                "single_retrieval_config": {
                    "model": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"}
                },
                "metadata_model_config": {
                    "provider": "langgenius/openai/openai",
                    "name": "gpt-4o",
                    "mode": "chat",
                },
            },
        }
    ]
    service, _ = _service([_source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=nodes)])

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert sorted(item.kind for item in references.items) == [
        ModelReferenceKind.LLM,
        ModelReferenceKind.METADATA,
    ]


def test_draft_and_published_forms_of_one_node_merge_into_one_published_reference() -> None:
    draft_node = _llm_node(node_id="shared", title="Summarise")
    published_node = _llm_node(node_id="shared", title="Summarise")
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.DRAFT, nodes=[draft_node]),
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[published_node]),
        ]
    )

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert references.total == 1
    assert references.items[0].published is True


def test_publication_state_filter_limits_references_and_summary_consistently() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.DRAFT, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-2", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="b")]),
        ]
    )

    unpublished_references = service.list_references(
        CONTEXT, ModelUsageFilters(scope=ModelUsageScope.UNPUBLISHED), page=1, limit=10
    )
    unpublished_summaries = _summaries(service, ModelUsageFilters(scope=ModelUsageScope.UNPUBLISHED))
    published_references = service.list_references(
        CONTEXT, ModelUsageFilters(scope=ModelUsageScope.PUBLISHED), page=1, limit=10
    )

    assert [item.app_id for item in unpublished_references.items] == ["app-1"]
    assert [summary.app_count for summary in unpublished_summaries] == [1]
    assert [item.app_id for item in published_references.items] == ["app-2"]


def test_app_level_model_config_reports_one_published_reference() -> None:
    service, _ = _service([_app_source(app_id="chat-app", app_mode="chat")])

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)
    [summary] = _summaries(service)

    assert references.total == 1
    reference = references.items[0]
    assert (reference.app_mode, reference.published) == ("chat", True)
    assert reference.node_id == APP_MODEL_NODE_ID
    assert (summary.app_count, summary.published_app_count, summary.unpublished_app_count) == (1, 1, 0)


def test_app_level_model_config_without_a_model_contributes_nothing() -> None:
    service, _ = _service([_app_source(app_id="empty-chat-app", app_model={})])

    assert _summaries(service) == ()
    assert service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10).total == 0


def test_app_level_and_workflow_sources_of_one_model_share_one_summary() -> None:
    service, _ = _service(
        [
            _source(app_id="workflow-app", scope=WorkflowScope.PUBLISHED),
            _app_source(app_id="chat-app"),
        ]
    )

    [summary] = _summaries(service)

    assert (summary.app_count, summary.published_app_count, summary.unpublished_app_count) == (2, 2, 0)


def test_app_mode_filter_limits_references_and_summary_consistently() -> None:
    service, _ = _service(
        [
            _source(app_id="workflow-app", scope=WorkflowScope.PUBLISHED),
            _app_source(app_id="chat-app", app_mode="chat"),
        ]
    )

    chat_references = service.list_references(CONTEXT, ModelUsageFilters(app_mode="chat"), page=1, limit=10)
    chat_summaries = _summaries(service, ModelUsageFilters(app_mode="chat"))

    assert [item.app_id for item in chat_references.items] == ["chat-app"]
    assert [summary.app_count for summary in chat_summaries] == [1]


def test_unknown_app_mode_matches_nothing() -> None:
    service, _ = _service([_source(app_id="workflow-app", scope=WorkflowScope.PUBLISHED)])

    assert _summaries(service, ModelUsageFilters(app_mode="not-a-mode")) == ()


def test_visibility_filters_out_apps_the_caller_cannot_preview() -> None:
    service, _ = _service(
        [
            _source(app_id="visible", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(app_id="hidden", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="b")]),
        ],
        accessible={"visible"},
    )

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert [item.app_id for item in references.items] == ["visible"]


def test_visibility_keeps_an_app_the_caller_maintains() -> None:
    service, _ = _service(
        [
            _source(
                app_id="maintained",
                scope=WorkflowScope.PUBLISHED,
                maintainer="account-1",
                nodes=[_llm_node(node_id="a")],
            ),
        ],
        accessible=set(),
    )

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert [item.app_id for item in references.items] == ["maintained"]


def test_unrestricted_visibility_returns_every_app() -> None:
    service, _ = _service(
        [
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")]),
            _source(app_id="app-2", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="b")]),
        ],
        accessible=None,
    )

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert references.total == 2


def test_pagination_reports_totals_and_has_more() -> None:
    sources = [
        _source(
            app_id=f"app-{index}",
            scope=WorkflowScope.PUBLISHED,
            app_name=f"App {index}",
            nodes=[_llm_node(node_id=f"node-{index}")],
        )
        for index in range(3)
    ]
    service, _ = _service(sources)

    first = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=2)
    second = service.list_references(CONTEXT, ModelUsageFilters(), page=2, limit=2)
    beyond = service.list_references(CONTEXT, ModelUsageFilters(), page=9, limit=2)

    assert (first.total, first.has_more, [item.app_id for item in first.items]) == (3, True, ["app-0", "app-1"])
    assert (second.has_more, [item.app_id for item in second.items]) == (False, ["app-2"])
    assert (beyond.items, beyond.has_more, beyond.total) == ((), False, 3)


def test_reference_order_is_stable_across_calls() -> None:
    sources = [
        _source(app_id="beta", scope=WorkflowScope.PUBLISHED, app_name="Beta", nodes=[_llm_node(node_id="b")]),
        _source(app_id="alpha", scope=WorkflowScope.PUBLISHED, app_name="Alpha", nodes=[_llm_node(node_id="a")]),
    ]
    service, _ = _service(sources)

    first = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)
    second = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert first == second
    assert [item.app_name for item in first.items] == ["Alpha", "Beta"]


def test_dynamic_flag_survives_merging_a_static_published_node() -> None:
    dynamic_node = _llm_node(node_id="shared", model_selector=["env", "shared_model"])
    static_node = _llm_node(node_id="shared")
    service, _ = _service(
        [
            _source(
                app_id="app-1",
                scope=WorkflowScope.DRAFT,
                nodes=[dynamic_node],
                environment_variables={
                    "shared_model": {
                        "name": "shared_model",
                        "value_type": "llm",
                        "value": {"provider": "langgenius/openai/openai", "name": "gpt-4o", "mode": "chat"},
                    }
                },
            ),
            _source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[static_node]),
        ]
    )

    references = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert references.total == 1
    assert references.items[0].dynamic is True
    assert references.items[0].published is True


def test_empty_workspace_returns_no_summaries_or_references() -> None:
    service, source_port = _service([])

    assert _summaries(service) == ()
    page = service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=20)

    assert (page.items, page.total, page.has_more) == ((), 0, False)
    assert source_port.requested_tenants == ["workspace-1", "workspace-1"]


def test_summary_and_reference_queries_use_the_same_workspace() -> None:
    service, source_port = _service(
        [_source(app_id="app-1", scope=WorkflowScope.PUBLISHED, nodes=[_llm_node(node_id="a")])]
    )

    _summaries(service)
    service.list_references(CONTEXT, ModelUsageFilters(), page=1, limit=10)

    assert source_port.requested_tenants == ["workspace-1", "workspace-1"]
