"""Draft-variable use cases of chatflow and workflow apps.

The owner reader raises ``ConsoleAppNotFoundError`` for an app outside the workspace or of a
mode without a workflow draft.
"""

from typing import override

from domain.workflow.draft_variables import DraftVariableGroup
from machinery.context import RequestContext
from services.workflow.draft_variables.contracts import DraftVariableDetail
from services.workflow.draft_variables.owner_use_cases import OwnerDraftVariables, require_draft_workflow


class AppDraftVariables(OwnerDraftVariables):
    """Entry point of the app transport layer."""

    @override
    def list_conversation(self, context: RequestContext, owner_id: str) -> tuple[DraftVariableDetail, ...]:
        """List conversation variables, first giving every defined variable a draft value.

        The inspector addresses variables by draft identifier, so a defined variable the member
        has not run yet still needs a draft row.
        """
        owner = self._owners.find_draft_owner(context, owner_id)
        scope = self._scope(context, owner)
        self._variables.fill_conversation_defaults(scope, workflow_id=require_draft_workflow(owner))
        return self._variables.list_group(scope, DraftVariableGroup.CONVERSATION)
