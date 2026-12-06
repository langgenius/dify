"""Use cases shared by every kind of draft owner.

Each owner area (apps, snippets, knowledge pipelines) subclasses ``OwnerDraftVariables`` in its
own package, binds it to its own owner reader, and is the only entry point of that owner's
transport layer. This module holds no owner-specific rule.
"""

from typing import ClassVar, Protocol

from domain.workflow.draft_variables import DraftVariableGroup
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import (
    DraftOwner,
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariablePatch,
    DraftVariableScope,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.editing import DraftVariableEditing
from services.workflow.draft_variables.errors import DraftWorkflowMissingError


class DraftOwnerReader(Protocol):
    """Resolves an owner inside the caller's active workspace.

    Implementations raise their owner area's not-found error when the owner does not exist in
    that workspace or does not support draft variables.
    """

    def find(self, context: RequestContext, owner_id: str) -> DraftOwner: ...


class OwnerDraftVariables:
    """Draft-variable use cases of one owner kind, scoped to the admitted member."""

    hidden_groups: ClassVar[frozenset[DraftVariableGroup]] = frozenset()

    def __init__(self, *, owners: DraftOwnerReader, variables: DraftVariableEditing) -> None:
        self._owners = owners
        self._variables = variables

    def page(self, context: RequestContext, owner_id: str, *, page: int, limit: int) -> DraftVariablePage:
        """List variables without values; the owner must have a draft workflow."""
        owner = self._owners.find(context, owner_id)
        require_draft_workflow(owner)
        return self._variables.page(self._scope(context, owner), page=page, limit=limit)

    def delete_all(self, context: RequestContext, owner_id: str) -> None:
        self._variables.delete_all(self._owned_scope(context, owner_id))

    def list_node(self, context: RequestContext, owner_id: str, node_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._variables.list_node(self._owned_scope(context, owner_id), node_id)

    def delete_node(self, context: RequestContext, owner_id: str, node_id: str) -> None:
        self._variables.delete_node(self._owned_scope(context, owner_id), node_id)

    def list_conversation(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._variables.list_group(self._owned_scope(context, owner_id), DraftVariableGroup.CONVERSATION)

    def list_system(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._variables.list_group(self._owned_scope(context, owner_id), DraftVariableGroup.SYSTEM)

    def environment_variables(self, context: RequestContext, owner_id: str) -> tuple[EnvironmentVariableView, ...]:
        owner = self._owners.find(context, owner_id)
        return self._variables.environment_variables(
            tenant_id=context.active_workspace_id, workflow_id=require_draft_workflow(owner)
        )

    def get(self, context: RequestContext, owner_id: str, variable_id: str) -> DraftVariableDetail:
        return self._variables.get(self._owned_scope(context, owner_id), variable_id)

    def update(
        self, context: RequestContext, owner_id: str, variable_id: str, patch: DraftVariablePatch
    ) -> DraftVariableDetail:
        return self._variables.update(self._owned_scope(context, owner_id), variable_id, patch)

    def delete(self, context: RequestContext, owner_id: str, variable_id: str) -> None:
        self._variables.delete(self._owned_scope(context, owner_id), variable_id)

    def reset(self, context: RequestContext, owner_id: str, variable_id: str) -> DraftVariableDetail | None:
        """Restore a variable from its source; None means the variable was removed instead."""
        owner = self._owners.find(context, owner_id)
        workflow_id = require_draft_workflow(owner)
        return self._variables.reset(self._scope(context, owner), variable_id, workflow_id=workflow_id)

    def _owned_scope(self, context: RequestContext, owner_id: str) -> DraftVariableScope:
        return self._scope(context, self._owners.find(context, owner_id))

    def _scope(self, context: RequestContext, owner: DraftOwner) -> DraftVariableScope:
        return DraftVariableScope(
            tenant_id=context.active_workspace_id,
            owner_id=owner.owner_id,
            user_id=context.account_id,
            hidden_groups=self.hidden_groups,
        )


def require_draft_workflow(owner: DraftOwner) -> str:
    """Return the owner's draft workflow identifier, or fail when the owner has no draft."""
    if owner.workflow_id is None:
        raise DraftWorkflowMissingError
    return owner.workflow_id
