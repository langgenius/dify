from dataclasses import dataclass, field

import pytest

from graphon.model_runtime.entities.model_entities import ModelType
from machinery.context import RequestContext
from services.model_provider.custom_model_order_service import (
    CustomModelOrder,
    CustomModelOrderDuplicateModelError,
    CustomModelOrderMismatchError,
    CustomModelOrderService,
)

WORKSPACE_ID = "workspace-1"


@dataclass
class _InMemoryOrderStore:
    models: set[str]
    ranks: dict[str, int] = field(default_factory=dict)
    calls: list[tuple[str, CustomModelOrder]] = field(default_factory=list)

    def replace_order(self, *, workspace_id: str, order: CustomModelOrder) -> None:
        self.calls.append((workspace_id, order))
        if not set(order.model_names) <= self.models:
            raise CustomModelOrderMismatchError("stale order")
        self.ranks = {name: rank for rank, name in enumerate(order.model_names)}


@dataclass
class _InvalidationLog:
    workspaces: list[str] = field(default_factory=list)

    def __call__(self, *, workspace_id: str) -> None:
        self.workspaces.append(workspace_id)


def _context() -> RequestContext:
    return RequestContext(
        request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id=WORKSPACE_ID
    )


def _order(*names: str) -> CustomModelOrder:
    return CustomModelOrder(provider="openai_api_compatible", model_type=ModelType.LLM, model_names=names)


def test_reorder_ranks_models_in_the_caller_workspace_and_invalidates_its_cache() -> None:
    store = _InMemoryOrderStore(models={"a", "b", "c"})
    invalidations = _InvalidationLog()
    service = CustomModelOrderService(orders=store, invalidate_cache=invalidations)

    service.reorder(_context(), _order("c", "a", "b"))

    assert store.ranks == {"c": 0, "a": 1, "b": 2}
    assert [workspace_id for workspace_id, _ in store.calls] == [WORKSPACE_ID]
    assert invalidations.workspaces == [WORKSPACE_ID]


def test_reorder_rejects_duplicates_before_touching_persistence() -> None:
    store = _InMemoryOrderStore(models={"a", "b"})
    invalidations = _InvalidationLog()
    service = CustomModelOrderService(orders=store, invalidate_cache=invalidations)

    with pytest.raises(CustomModelOrderDuplicateModelError) as exc_info:
        service.reorder(_context(), _order("a", "b", "a", "b", "a"))

    assert exc_info.value.model_names == ("a", "b")
    assert store.calls == []
    assert invalidations.workspaces == []


def test_reorder_rejects_an_empty_order_before_touching_persistence() -> None:
    store = _InMemoryOrderStore(models=set())
    invalidations = _InvalidationLog()
    service = CustomModelOrderService(orders=store, invalidate_cache=invalidations)

    with pytest.raises(CustomModelOrderMismatchError):
        service.reorder(_context(), _order())

    assert store.calls == []
    assert invalidations.workspaces == []


def test_stale_order_keeps_ranks_and_cache() -> None:
    store = _InMemoryOrderStore(models={"a", "b"}, ranks={"a": 0, "b": 1})
    invalidations = _InvalidationLog()
    service = CustomModelOrderService(orders=store, invalidate_cache=invalidations)

    with pytest.raises(CustomModelOrderMismatchError):
        service.reorder(_context(), _order("b", "removed-meanwhile", "a"))

    assert store.ranks == {"a": 0, "b": 1}
    assert invalidations.workspaces == []
