from collections.abc import Callable
from datetime import datetime
from unittest.mock import Mock, create_autospec

import pytest

from machinery.context import RequestContext
from services.knowledge.dataset_access import AccessibleDataset, DatasetAccess, DatasetAccessDeniedError
from services.knowledge.datasets.application import (
    DatasetApplicationService,
    DatasetModelConfigurationGateway,
    DatasetMutationStore,
    DatasetOperations,
)
from services.knowledge.datasets.contracts import (
    DatasetListFilter,
    DatasetPermissionChangeSnapshot,
    DatasetUpdateSnapshot,
    DatasetVisibility,
)
from services.knowledge.datasets.retrieval import retrieval_methods
from services.knowledge.entities.datasets import DatasetCleanupRecord, DatasetPage
from services.knowledge.entities.resource_scope import DatasetRef

CONTEXT = RequestContext("request", None, "actor", "tenant")


def cleanup_record(dataset_id: str = "created") -> DatasetCleanupRecord:
    return DatasetCleanupRecord(dataset_id, "tenant", "economy", None, None, "text_model", None)


def update_snapshot() -> DatasetUpdateSnapshot:
    return DatasetUpdateSnapshot(
        provider="vendor",
        indexing_technique="economy",
        embedding_model_provider=None,
        embedding_model=None,
        updated_at=datetime(2026, 1, 1),
        name="Dataset",
        permission="partial_members",
        collection_binding_id=None,
        runtime_mode="general",
        pipeline_id=None,
        chunk_structure=None,
        keyword_number=10,
        retrieval_model=None,
        summary_index_setting=None,
        is_multimodal=False,
    )


@pytest.fixture
def operations() -> Mock:
    result = create_autospec(DatasetOperations, instance=True, spec_set=True)
    result.get_dataset.return_value = {"id": "created"}
    return result


@pytest.fixture
def mutations() -> Mock:
    result = create_autospec(DatasetMutationStore, instance=True, spec_set=True)
    result.create_dataset.return_value = "created"
    result.delete_with_relations.return_value = cleanup_record()
    return result


@pytest.fixture
def models() -> Mock:
    return create_autospec(DatasetModelConfigurationGateway, instance=True, spec_set=True)


@pytest.fixture
def access() -> Mock:
    result = create_autospec(DatasetAccess, instance=True, spec_set=True)
    result.require_accessible.return_value = AccessibleDataset("dataset", "tenant")
    return result


@pytest.fixture
def cleanup_records() -> list[DatasetCleanupRecord]:
    return []


@pytest.fixture
def service(
    operations: Mock,
    mutations: Mock,
    models: Mock,
    access: Mock,
    cleanup_records: list[DatasetCleanupRecord],
) -> DatasetApplicationService:
    return DatasetApplicationService(
        dataset_access=access,
        operations=operations,
        mutations=mutations,
        models=models,
        cleanup_dataset=cleanup_records.append,
        rbac_enabled=True,
        service_api_url="",
        vector_store="milvus",
        tidb_fulltext=False,
    )


@pytest.mark.parametrize(
    ("defaults", "workspace", "overrides"),
    [
        (["dataset.preview"], [], {}),
        ([], ["dataset.full_access", "dataset.create_and_management"], {}),
        ([], [], {"hidden": ["dataset.preview"]}),
    ],
)
def test_restricted_whitelist_takes_precedence_over_grants(
    defaults: list[str], workspace: list[str], overrides: dict[str, list[str]]
) -> None:
    visibility = DatasetVisibility(defaults, workspace, overrides, False, ["allowed"])
    assert visibility.list_scope(rbac_enabled=True) == (["allowed"], False)


@pytest.mark.parametrize(
    ("visibility", "expected"),
    [
        (DatasetVisibility(default_permissions=["dataset.preview"]), (None, False)),
        (DatasetVisibility(workspace_permissions=["dataset.acl.preview"]), (None, False)),
        (DatasetVisibility(overrides={"a": ["dataset.preview"], "b": ["dataset.edit"]}), (["a"], False)),
        (DatasetVisibility(workspace_permissions=["dataset.create_and_management"]), ([], True)),
        (DatasetVisibility(unrestricted=False), ([], False)),
    ],
)
def test_visibility_scope(visibility: DatasetVisibility, expected: tuple[list[str] | None, bool]) -> None:
    assert visibility.list_scope(rbac_enabled=True) == expected
    assert visibility.list_scope(rbac_enabled=False) == (None, False)


def test_list_applies_visibility_and_reports_model_availability(
    service: DatasetApplicationService, operations: Mock
) -> None:
    operations.visibility.return_value = DatasetVisibility(
        default_permissions=["dataset.preview"],
        overrides={"a": ["dataset.edit"]},
        unrestricted=False,
        whitelist_ids=["a"],
    )
    operations.list_datasets.return_value = {
        "data": [
            {
                "id": "a",
                "provider": "vendor",
                "indexing_technique": "high_quality",
                "embedding_model": "missing",
                "embedding_model_provider": "provider",
                "retrieval_model_dict": {"search_method": "semantic_search", "reranking_enable": False},
            },
            {
                "id": "b",
                "provider": "vendor",
                "indexing_technique": "economy",
                "embedding_model": None,
                "embedding_model_provider": None,
                "retrieval_model_dict": {"search_method": "semantic_search", "reranking_enable": False},
            },
        ]
    }
    operations.embedding_models.return_value = set()
    result = service.list_accessible_datasets(CONTEXT, DatasetListFilter(ids=["a"]))
    operations.list_datasets.assert_called_once_with(CONTEXT, DatasetListFilter(ids=["a"]), ["a"], False)
    assert result["data"][0]["embedding_available"] is False
    assert result["data"][0]["permission_keys"] == ["dataset.edit"]
    assert result["data"][1]["embedding_available"] is True


def test_list_workspace_datasets_skips_account_visibility(service: DatasetApplicationService, operations: Mock) -> None:
    operations.list_workspace_datasets.return_value = {
        "data": [
            {
                "id": "a",
                "provider": "vendor",
                "retrieval_model_dict": {"reranking_enable": False},
                "indexing_technique": "high_quality",
                "embedding_model": "model",
                "embedding_model_provider": "provider",
            }
        ]
    }
    operations.embedding_models.return_value = {"model:provider"}

    result = service.list_workspace_datasets(CONTEXT, DatasetListFilter(keyword="query"))

    operations.visibility.assert_not_called()
    operations.list_datasets.assert_not_called()
    operations.list_workspace_datasets.assert_called_once_with(CONTEXT, DatasetListFilter(keyword="query"), None)
    assert result["data"] == [
        {
            "id": "a",
            "provider": "vendor",
            "retrieval_model_dict": {"reranking_enable": False},
            "indexing_technique": "high_quality",
            "embedding_model": "model",
            "embedding_model_provider": "provider",
            "embedding_available": True,
            "reranking_available": True,
        }
    ]


@pytest.mark.parametrize("bound_ids", [frozenset(), frozenset({"dataset"})])
def test_resource_token_list_preserves_binding_scope(
    service: DatasetApplicationService, operations: Mock, bound_ids: frozenset[str]
) -> None:
    context = CONTEXT._replace(resource_dataset_ids=bound_ids)
    page: DatasetPage = {"data": [], "has_more": False, "page": 1, "limit": 20, "total": 0}
    operations.list_workspace_datasets.return_value = page
    operations.embedding_models.return_value = set()
    query = DatasetListFilter(include_all=True)

    service.list_workspace_datasets(context, query)

    operations.list_datasets.assert_not_called()
    operations.list_workspace_datasets.assert_called_once_with(context, query, sorted(bound_ids))


def test_resource_token_list_intersects_account_scope_and_disables_owner_bypass(
    service: DatasetApplicationService, operations: Mock
) -> None:
    context = CONTEXT._replace(resource_dataset_ids=frozenset({"bound", "hidden"}))
    operations.visibility.return_value = DatasetVisibility(
        workspace_permissions=["dataset.create_and_management"],
        overrides={"bound": ["dataset.preview"], "unbound": ["dataset.preview"]},
    )
    page: DatasetPage = {"data": [], "has_more": False, "page": 1, "limit": 20, "total": 0}
    operations.list_datasets.return_value = page
    operations.embedding_models.return_value = set()
    query = DatasetListFilter()

    service.list_accessible_datasets(context, query)

    operations.list_datasets.assert_called_once_with(context, query, ["bound"], False)


@pytest.mark.parametrize(
    "method",
    [DatasetApplicationService.create_dataset, DatasetApplicationService.create_dataset_with_requested_permission],
)
def test_resource_token_cannot_create_unbound_datasets(
    service: DatasetApplicationService, mutations: Mock, method: Callable[..., object]
) -> None:
    context = CONTEXT._replace(resource_dataset_ids=frozenset({"bound"}))

    with pytest.raises(DatasetAccessDeniedError):
        method(service, context, values={"name": "new"})

    mutations.create_dataset.assert_not_called()


def test_list_reports_unavailable_reranking_dependency(service: DatasetApplicationService, operations: Mock) -> None:
    operations.visibility.return_value = DatasetVisibility()
    operations.embedding_models.return_value = {"embedding:langgenius/jina/jina"}
    operations.reranking_models.return_value = set()
    operations.list_datasets.return_value = {
        "data": [
            {
                "id": "dataset",
                "provider": "vendor",
                "indexing_technique": "high_quality",
                "embedding_model": "embedding",
                "embedding_model_provider": "langgenius/jina/jina",
                "retrieval_model_dict": {
                    "search_method": "hybrid_search",
                    "reranking_enable": True,
                    "reranking_mode": "reranking_model",
                    "reranking_model": {
                        "reranking_provider_name": "langgenius/jina/jina",
                        "reranking_model_name": "jina-reranker-v1-base-en",
                    },
                },
            }
        ]
    }

    result = service.list_accessible_datasets(CONTEXT, DatasetListFilter())

    assert result["data"][0]["embedding_available"] is True
    assert result["data"][0]["reranking_available"] is False

    operations.reranking_models.return_value = {"jina-reranker-v1-base-en:langgenius/jina/jina"}
    result = service.list_accessible_datasets(CONTEXT, DatasetListFilter())
    assert result["data"][0]["reranking_available"] is True


@pytest.mark.parametrize("listing", [True, False], ids=["list", "detail"])
@pytest.mark.parametrize(
    ("overrides", "retrieval_overrides", "active_models", "available", "requires_reranking"),
    [
        ({}, {}, set(), False, True),
        ({}, {}, {"reranker:langgenius/jina/jina"}, True, True),
        ({}, {}, {"reranker:other/jina/jina"}, False, True),
        ({}, {"reranking_mode": "weighted_score"}, set(), True, False),
        ({}, {"reranking_enable": False}, set(), True, False),
        ({"indexing_technique": "economy"}, {}, set(), True, False),
        ({"provider": "external"}, {}, set(), True, False),
        ({}, {"reranking_model": {}}, set(), False, True),
        ({}, {"reranking_model": None}, set(), False, True),
        (
            {},
            {"reranking_model": {"reranking_provider_name": "bad/provider", "reranking_model_name": "reranker"}},
            set(),
            False,
            True,
        ),
        ({}, {"search_method": "semantic_search", "reranking_mode": "weighted_score"}, set(), False, True),
        ({}, {"search_method": "full_text_search", "reranking_mode": "weighted_score"}, set(), False, True),
        ({}, {"reranking_mode": None}, set(), False, True),
    ],
    ids=[
        "missing-model",
        "active-model",
        "different-provider",
        "weighted-score",
        "disabled-reranking",
        "economy",
        "external",
        "unconfigured-model",
        "null-model",
        "invalid-provider-id",
        "semantic-reranking",
        "full-text-reranking",
        "legacy-mode",
    ],
)
def test_dataset_reranking_availability(
    service: DatasetApplicationService,
    operations: Mock,
    listing: bool,
    overrides: dict[str, object],
    retrieval_overrides: dict[str, object],
    active_models: set[str],
    available: bool,
    requires_reranking: bool,
) -> None:
    item = {
        "id": "dataset",
        "provider": "vendor",
        "indexing_technique": "high_quality",
        "embedding_model": "embedding",
        "embedding_model_provider": "langgenius/jina/jina",
        "retrieval_model_dict": {
            "search_method": "hybrid_search",
            "reranking_enable": True,
            "reranking_mode": "reranking_model",
            "reranking_model": {
                "reranking_provider_name": "langgenius/jina/jina",
                "reranking_model_name": "reranker",
            },
            **retrieval_overrides,
        },
        **overrides,
    }
    operations.visibility.return_value = DatasetVisibility()
    operations.list_datasets.return_value = {"data": [item]}
    operations.get_dataset.return_value = item
    operations.embedding_models.return_value = {"embedding:langgenius/jina/jina"}
    operations.reranking_models.return_value = active_models

    if listing:
        result = service.list_accessible_datasets(CONTEXT, DatasetListFilter())["data"][0]
    else:
        result = service.get_dataset(CONTEXT, dataset_id="dataset")

    assert result["embedding_available"] is True
    assert result["reranking_available"] is available
    if requires_reranking:
        operations.reranking_models.assert_called_once_with(CONTEXT.active_workspace_id)
    else:
        operations.reranking_models.assert_not_called()


@pytest.mark.parametrize(
    ("method", "extra"),
    [
        (DatasetApplicationService.get_dataset, {}),
        (DatasetApplicationService.update_dataset, {"values": {}}),
        (DatasetApplicationService.delete_dataset, {}),
        (DatasetApplicationService.is_in_use, {}),
        (DatasetApplicationService.queries, {"page": 1, "limit": 20}),
        (DatasetApplicationService.related_apps, {}),
        (DatasetApplicationService.indexing_status, {}),
        (DatasetApplicationService.error_documents, {}),
        (DatasetApplicationService.partial_members, {}),
        (DatasetApplicationService.auto_disable_logs, {}),
        (DatasetApplicationService.set_api_enabled, {"status": "enable"}),
    ],
)
def test_access_denial_precedes_all_owned_operations(
    service: DatasetApplicationService,
    access: Mock,
    operations: Mock,
    method: Callable[..., object],
    extra: dict[str, object],
) -> None:
    access.require_accessible.side_effect = DatasetAccessDeniedError()
    with pytest.raises(DatasetAccessDeniedError):
        method(service, CONTEXT, dataset_id="dataset", **extra)
    assert operations.mock_calls == []


def test_rbac_create_normalizes_permission_without_mutating_input(
    service: DatasetApplicationService, mutations: Mock
) -> None:
    values = {"name": "name", "permission": "only_me"}
    service.create_dataset(CONTEXT, values=values)
    assert mutations.create_dataset.call_args.args[0].permission == "all_team_members"
    assert values["permission"] == "only_me"


def test_create_with_requested_permission_initializes_creator_access_and_returns_detail(
    service: DatasetApplicationService, operations: Mock
) -> None:
    result = service.create_dataset_with_requested_permission(
        CONTEXT,
        values={"name": "name"},
    )

    assert result == {"id": "created"}
    operations.initialize_creator_access.assert_called_once_with(CONTEXT, "created")


def test_create_initializes_creator_access_and_returns_detail(
    service: DatasetApplicationService, operations: Mock
) -> None:
    result = service.create_dataset(
        CONTEXT,
        values={"name": "name"},
    )

    operations.initialize_creator_access.assert_called_once_with(CONTEXT, "created")
    assert result == {"id": "created"}


def test_create_compensates_when_creator_access_initialization_fails(
    service: DatasetApplicationService,
    operations: Mock,
    mutations: Mock,
    cleanup_records: list[DatasetCleanupRecord],
) -> None:
    operations.initialize_creator_access.side_effect = RuntimeError("RBAC unavailable")

    with pytest.raises(RuntimeError, match="RBAC unavailable"):
        service.create_dataset(
            CONTEXT,
            values={"name": "name"},
        )

    mutations.delete_with_relations.assert_called_once_with(DatasetRef("tenant", "created"))
    assert cleanup_records == [cleanup_record()]


@pytest.mark.parametrize("requested_permission", ["only_me", "partial_members", None])
def test_create_with_requested_permission_preserves_request_and_input(
    service: DatasetApplicationService,
    mutations: Mock,
    requested_permission: str | None,
) -> None:
    values = {"name": "name", "permission": requested_permission}

    service.create_dataset_with_requested_permission(CONTEXT, values=values)

    assert mutations.create_dataset.call_args.args[0].permission == (requested_permission or "only_me")
    assert values == {"name": "name", "permission": requested_permission}


@pytest.mark.parametrize(
    "method",
    [DatasetApplicationService.create_dataset, DatasetApplicationService.create_dataset_with_requested_permission],
)
@pytest.mark.parametrize(
    ("requested_permission", "expected_permission"), [("partial_members", "partial_members"), (None, "only_me")]
)
def test_creation_uses_requested_permission_when_rbac_is_disabled(
    operations: Mock,
    mutations: Mock,
    models: Mock,
    access: Mock,
    method: Callable[..., object],
    requested_permission: str | None,
    expected_permission: str,
) -> None:
    service = DatasetApplicationService(
        dataset_access=access,
        operations=operations,
        mutations=mutations,
        models=models,
        cleanup_dataset=lambda _cleanup: None,
        rbac_enabled=False,
        service_api_url="",
        vector_store="milvus",
        tidb_fulltext=False,
    )
    values = {"name": "name", "permission": requested_permission}

    method(service, CONTEXT, values=values)

    assert mutations.create_dataset.call_args.args[0].permission == expected_permission
    assert values == {"name": "name", "permission": requested_permission}


def test_update_normalizes_console_partial_member_objects(
    operations: Mock,
    mutations: Mock,
    models: Mock,
    access: Mock,
) -> None:
    mutations.get_update_snapshot.return_value = update_snapshot()
    mutations.get_permission_change_snapshot.return_value = DatasetPermissionChangeSnapshot(
        actor_role="owner",
        current_permission="partial_members",
        current_member_ids=("old",),
    )
    mutations.update_dataset.return_value = True
    operations.get_dataset.return_value = {"id": "dataset"}
    service = DatasetApplicationService(
        dataset_access=access,
        operations=operations,
        mutations=mutations,
        models=models,
        cleanup_dataset=lambda _cleanup: None,
        rbac_enabled=False,
        service_api_url="",
        vector_store="milvus",
        tidb_fulltext=False,
    )

    service.update_dataset(
        CONTEXT,
        dataset_id="dataset",
        values={
            "permission": "partial_members",
            "partial_member_list": [{"user_id": "member"}, {"user_id": "member"}],
        },
    )

    mutation = mutations.update_dataset.call_args.args[0]
    assert mutation.partial_member_ids == ("member",)
    assert mutation.permission_expected.current_member_ids == ("old",)


def test_update_reloads_permission_fence_after_concurrent_change(
    operations: Mock,
    mutations: Mock,
    models: Mock,
    access: Mock,
) -> None:
    first = DatasetPermissionChangeSnapshot("owner", "partial_members", ("old",))
    second = DatasetPermissionChangeSnapshot("owner", "partial_members", ("member",))
    mutations.get_update_snapshot.side_effect = [update_snapshot(), update_snapshot()]
    mutations.get_permission_change_snapshot.side_effect = [first, second]
    mutations.update_dataset.side_effect = [False, True]
    operations.get_dataset.return_value = {"id": "dataset"}
    service = DatasetApplicationService(
        dataset_access=access,
        operations=operations,
        mutations=mutations,
        models=models,
        cleanup_dataset=lambda _cleanup: None,
        rbac_enabled=False,
        service_api_url="",
        vector_store="milvus",
        tidb_fulltext=False,
    )

    service.update_dataset(
        CONTEXT,
        dataset_id="dataset",
        values={"permission": "partial_members", "partial_member_list": [{"user_id": "member"}]},
    )

    assert [call.args[0].permission_expected for call in mutations.update_dataset.call_args_list] == [first, second]


def test_settings_are_injected_and_url_is_normalized(service: DatasetApplicationService) -> None:
    assert service.api_base_url(CONTEXT, request_base_url="https://api.example/v1/") == "https://api.example/v1"
    assert service.retrieval_settings(CONTEXT)["retrieval_method"] == [
        "semantic_search",
        "full_text_search",
        "hybrid_search",
    ]
    assert service.retrieval_settings(CONTEXT, vector_type="milvus", is_mock=True) == {
        "retrieval_method": ["semantic_search"]
    }


@pytest.mark.parametrize("fulltext", [True, False])
def test_tidb_retrieval_setting(fulltext: bool) -> None:
    result = retrieval_methods("tidb_vector", tidb_fulltext=fulltext)
    assert ("full_text_search" in result["retrieval_method"]) is fulltext


@pytest.mark.parametrize("store", [None, "unsupported"])
def test_invalid_vector_store(store: str | None) -> None:
    with pytest.raises(
        ValueError, match=("(?:Unsupported vector db type unsupported\\.|Vector store type is not configured\\.)")
    ):
        retrieval_methods(store)
