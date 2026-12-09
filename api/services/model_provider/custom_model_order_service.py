"""Application service for the workspace-defined display order of custom models.

Ranks apply within one (workspace, provider, model type) group and only change how models are listed. A reorder
replaces the group's order: the named models get ranks 0..n-1 and the group's other custom models become unranked,
listed after the ranked ones. Predefined models are never ranked; they keep the plugin's order.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from graphon.model_runtime.entities.model_entities import ModelType
from machinery.context import RequestContext


class CustomModelOrderError(Exception):
    pass


class CustomModelOrderDuplicateModelError(CustomModelOrderError):
    def __init__(self, model_names: Sequence[str]) -> None:
        self.model_names = tuple(model_names)
        super().__init__(f"duplicate models in order: {', '.join(self.model_names)}")


class CustomModelOrderMismatchError(CustomModelOrderError):
    """The order names a model the group does not have, usually because the caller's list is stale."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomModelOrder:
    provider: str
    model_type: ModelType
    model_names: tuple[str, ...]


class CustomModelOrderStore(Protocol):
    def replace_order(self, *, workspace_id: str, order: CustomModelOrder) -> None:
        """Rank the group's custom models in one transaction.

        Requires non-empty, unique `order.model_names`. Raises `CustomModelOrderMismatchError` and writes nothing when
        a name is not a valid custom model of the group. On success, named models hold their index as rank and the
        group's other models have none.
        """
        ...


class ProviderModelCacheInvalidator(Protocol):
    def __call__(self, *, workspace_id: str) -> None: ...


class CustomModelOrderService:
    def __init__(self, *, orders: CustomModelOrderStore, invalidate_cache: ProviderModelCacheInvalidator) -> None:
        self._orders = orders
        self._invalidate_cache = invalidate_cache

    def reorder(self, request_context: RequestContext, order: CustomModelOrder) -> None:
        """Replace the display order of one provider's custom models of one type in the active workspace.

        The caller must already be admitted to configure models. On success the workspace's provider model cache is
        invalidated; on failure no rank changes and the cache is left alone.

        Raises:
            CustomModelOrderDuplicateModelError: a model is named more than once.
            CustomModelOrderMismatchError: the order is empty or names a model the group does not have.
        """
        duplicates = tuple(name for name, count in Counter(order.model_names).items() if count > 1)
        if duplicates:
            raise CustomModelOrderDuplicateModelError(duplicates)
        if not order.model_names:
            raise CustomModelOrderMismatchError("the order must name at least one model")

        workspace_id = request_context.active_workspace_id
        self._orders.replace_order(workspace_id=workspace_id, order=order)
        self._invalidate_cache(workspace_id=workspace_id)
