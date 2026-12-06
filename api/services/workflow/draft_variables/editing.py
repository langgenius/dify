"""Use cases over a member's draft variables, for any kind of owner."""

from domain.workflow.draft_variables import DraftVariableGroup
from services.workflow.draft_variables.contracts import (
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariablePatch,
    DraftVariableScope,
    DraftVariableStore,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.errors import ReservedNodeIdError


class DraftVariableEditing:
    """Lists, edits, resets and deletes draft variables inside a caller-supplied scope.

    The node operations only serve canvas nodes: system and conversation variables have their
    own listings, so that callers do not depend on how those groups are stored.
    """

    def __init__(self, *, store: DraftVariableStore) -> None:
        self._store = store

    def page(self, scope: DraftVariableScope, *, page: int, limit: int) -> DraftVariablePage:
        return self._store.page(scope, page=page, limit=limit)

    def list_node(self, scope: DraftVariableScope, node_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._store.list_node(scope, _canvas_node_id(node_id))

    def list_group(self, scope: DraftVariableScope, group: DraftVariableGroup) -> tuple[DraftVariableDetail, ...]:
        """List a reserved group; the node group has no single listing and yields nothing."""
        node_id = group.reserved_node_id
        if node_id is None or group in scope.hidden_groups:
            return ()
        return self._store.list_node(scope, node_id)

    def get(self, scope: DraftVariableScope, variable_id: str) -> DraftVariableDetail:
        return self._store.get(scope, variable_id)

    def update(self, scope: DraftVariableScope, variable_id: str, patch: DraftVariablePatch) -> DraftVariableDetail:
        current = self._store.get(scope, variable_id)
        if patch.is_empty:
            return current
        return self._store.update(scope, variable_id, patch, expected_value_type=current.stored_value_type)

    def reset(self, scope: DraftVariableScope, variable_id: str, *, workflow_id: str) -> DraftVariableDetail | None:
        return self._store.reset(scope, variable_id, workflow_id=workflow_id)

    def delete(self, scope: DraftVariableScope, variable_id: str) -> None:
        self._store.delete(scope, variable_id)

    def delete_node(self, scope: DraftVariableScope, node_id: str) -> None:
        self._store.delete_node(scope, _canvas_node_id(node_id))

    def delete_all(self, scope: DraftVariableScope) -> None:
        self._store.delete_all(scope)

    def environment_variables(self, *, tenant_id: str, workflow_id: str) -> tuple[EnvironmentVariableView, ...]:
        return self._store.environment_variables(tenant_id=tenant_id, workflow_id=workflow_id)

    def fill_conversation_defaults(self, scope: DraftVariableScope, *, workflow_id: str) -> None:
        self._store.fill_conversation_defaults(scope, workflow_id=workflow_id)


def _canvas_node_id(node_id: str) -> str:
    if DraftVariableGroup.of_node_id(node_id) is not DraftVariableGroup.NODE:
        raise ReservedNodeIdError(node_id)
    return node_id
