"""Use cases over a member's draft variables, for one kind of draft owner.

One ``DraftVariableService`` is built per owner kind (app, snippet, knowledge pipeline) and is
the only entry point of that owner's transport layer. What differs between owners arrives at
construction: the port that resolves the owner and the owner kind's facts.
"""

from domain.workflow.draft_variables import DraftOwnerKind, DraftVariableGroup
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import (
    DraftOwnerReader,
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariablePatch,
    DraftVariableScope,
    DraftVariableStore,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.errors import DraftWorkflowMissingError, ReservedNodeIdError


class DraftVariableService:
    """Lists, edits, resets and deletes the admitted member's draft variables of one owner.

    The node operations only serve canvas nodes: system and conversation variables have their
    own listings, so that callers do not depend on how those groups are stored.
    """

    def __init__(self, *, owner_kind: DraftOwnerKind, owners: DraftOwnerReader, variables: DraftVariableStore) -> None:
        self._owner_kind = owner_kind
        self._owners = owners
        self._variables = variables

    def page(self, context: RequestContext, owner_id: str, *, page: int, limit: int) -> DraftVariablePage:
        """List variables without values; the owner must have a draft workflow."""
        self._require_draft_workflow(context, owner_id)
        return self._variables.page(self._scope(context, owner_id), page=page, limit=limit)

    def delete_all(self, context: RequestContext, owner_id: str) -> None:
        self._variables.delete_all(self._owned_scope(context, owner_id))

    def list_node(self, context: RequestContext, owner_id: str, node_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._variables.list_node(self._owned_scope(context, owner_id), _canvas_node_id(node_id))

    def delete_node(self, context: RequestContext, owner_id: str, node_id: str) -> None:
        self._variables.delete_node(self._owned_scope(context, owner_id), _canvas_node_id(node_id))

    def list_conversation(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        """List conversation variables; an owner kind that lists defined variables needs a draft workflow."""
        if not self._owner_kind.lists_defined_conversation_variables:
            return self._list_group(self._owned_scope(context, owner_id), DraftVariableGroup.CONVERSATION)
        workflow_id = self._require_draft_workflow(context, owner_id)
        scope = self._scope(context, owner_id)
        self._variables.fill_conversation_defaults(scope, workflow_id=workflow_id)
        return self._list_group(scope, DraftVariableGroup.CONVERSATION)

    def list_system(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        return self._list_group(self._owned_scope(context, owner_id), DraftVariableGroup.SYSTEM)

    def environment_variables(self, context: RequestContext, owner_id: str) -> tuple[EnvironmentVariableView, ...]:
        return self._variables.environment_variables(
            workspace_id=context.active_workspace_id, workflow_id=self._require_draft_workflow(context, owner_id)
        )

    def get(self, context: RequestContext, owner_id: str, variable_id: str) -> DraftVariableDetail:
        return self._variables.get(self._owned_scope(context, owner_id), variable_id)

    def update(
        self, context: RequestContext, owner_id: str, variable_id: str, patch: DraftVariablePatch
    ) -> DraftVariableDetail:
        """Apply an edit; a patch without a name and a value returns the variable unchanged."""
        scope = self._owned_scope(context, owner_id)
        current = self._variables.get(scope, variable_id)
        if patch.name is None and patch.value is None:
            return current
        return self._variables.update(scope, variable_id, patch, expected_value_type=current.stored_value_type)

    def delete(self, context: RequestContext, owner_id: str, variable_id: str) -> None:
        self._variables.delete(self._owned_scope(context, owner_id), variable_id)

    def reset(self, context: RequestContext, owner_id: str, variable_id: str) -> DraftVariableDetail | None:
        """Restore a variable from its source; None means the variable was removed instead."""
        workflow_id = self._require_draft_workflow(context, owner_id)
        return self._variables.reset(self._scope(context, owner_id), variable_id, workflow_id=workflow_id)

    def _list_group(self, scope: DraftVariableScope, group: DraftVariableGroup) -> tuple[DraftVariableDetail, ...]:
        node_id = group.reserved_node_id
        if node_id is None or group in scope.hidden_groups:
            return ()
        return self._variables.list_node(scope, node_id)

    def _require_draft_workflow(self, context: RequestContext, owner_id: str) -> str:
        """Resolve the owner and its draft workflow in one lookup; fail when the owner has no draft."""
        workflow_id = self._owners.find_draft_workflow_id(workspace_id=context.active_workspace_id, owner_id=owner_id)
        if workflow_id is None:
            raise DraftWorkflowMissingError
        return workflow_id

    def _owned_scope(self, context: RequestContext, owner_id: str) -> DraftVariableScope:
        """Resolve the owner, then scope to the admitted member."""
        self._owners.require_draft_owner(workspace_id=context.active_workspace_id, owner_id=owner_id)
        return self._scope(context, owner_id)

    def _scope(self, context: RequestContext, owner_id: str) -> DraftVariableScope:
        return DraftVariableScope(
            workspace_id=context.active_workspace_id,
            owner_id=owner_id,
            user_id=context.account_id,
            hidden_groups=self._owner_kind.hidden_groups,
        )


def _canvas_node_id(node_id: str) -> str:
    if DraftVariableGroup.of_node_id(node_id) is not DraftVariableGroup.NODE:
        raise ReservedNodeIdError(node_id)
    return node_id
