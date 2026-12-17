"""Records and ports of the draft-variable capability.

Nothing here knows which kind of owner (app, snippet, knowledge pipeline) a draft belongs to.
The service resolves the owner first and passes its identifiers in a ``DraftVariableScope``.
"""

from dataclasses import dataclass
from typing import Protocol

from domain.workflow.draft_variables import DraftVariableGroup

type DraftVariableJson = str | int | float | bool | dict[str, "DraftVariableJson"] | list["DraftVariableJson"] | None


@dataclass(frozen=True, slots=True)
class DraftVariablePatch:
    """A member's edit. A None field keeps the stored name or value."""

    name: str | None
    value: object | None


@dataclass(frozen=True, slots=True)
class DraftVariableScope:
    """Complete owner chain of a member's draft variables.

    ``hidden_groups`` are groups the owner never exposes: their variables are left out of
    lists and are reported as not found when addressed by identifier.
    """

    workspace_id: str
    owner_id: str
    user_id: str
    hidden_groups: frozenset[DraftVariableGroup] = frozenset()


@dataclass(frozen=True, slots=True)
class DraftVariableSummary:
    id: str
    type: DraftVariableGroup
    name: str
    description: str
    selector: tuple[str, ...]
    value_type: str
    edited: bool
    visible: bool
    is_truncated: bool


@dataclass(frozen=True, slots=True)
class OffloadedContent:
    """Where the complete value lives when only a truncated value is kept inline.

    ``size_bytes`` and ``length`` are None when the stored file does not record them.
    """

    upload_file_id: str
    size_bytes: int | None
    value_type: str
    length: int | None


@dataclass(frozen=True, slots=True)
class DraftVariableDetail(DraftVariableSummary):
    """A variable with its decoded value. ``full_content`` is None unless the value is truncated."""

    value: DraftVariableJson
    full_content: OffloadedContent | None


@dataclass(frozen=True, slots=True)
class DraftVariablePage:
    """One page of variables without values. ``total`` is only counted for the first page."""

    items: tuple[DraftVariableSummary, ...]
    total: int | None


@dataclass(frozen=True, slots=True)
class EnvironmentVariableView:
    """An environment variable defined on the draft, shaped like a draft variable for the inspector.

    Secret environment variables carry a fixed mask string in ``value`` and never expose plaintext.
    """

    id: str
    type: str
    name: str
    description: str
    selector: tuple[str, ...]
    value_type: str
    value: object
    edited: bool
    visible: bool
    editable: bool


class DraftVariableStore(Protocol):
    """Persistence of draft variables.

    Every operation runs in its own session and filters by the whole scope: owner, member and
    the scope's hidden groups. Writes lock the variable row for the duration of the change, so
    the rules below hold against concurrent edits and reruns.
    """

    def page(self, scope: DraftVariableScope, *, page: int, limit: int) -> DraftVariablePage: ...

    def list_node(self, scope: DraftVariableScope, node_id: str) -> tuple[DraftVariableDetail, ...]: ...

    def get(self, scope: DraftVariableScope, variable_id: str) -> DraftVariableDetail:
        """Raise ``DraftVariableNotFoundError`` outside the scope."""
        ...

    def update(self, scope: DraftVariableScope, variable_id: str, patch: DraftVariablePatch) -> DraftVariableDetail:
        """Apply an edit without reading the value it replaces.

        The submitted value is built for the stored type before the row is locked. Raises
        ``DraftVariableNotFoundError`` when the row is gone, ``DraftVariableNotEditableError`` for a
        read-only variable, ``InvalidDraftVariableValueError`` when the value does not fit the
        stored type or names files the scope's workspace does not own, and
        ``DraftVariableTypeChangedError`` when the stored type changed while the value was built.
        Newly referenced files are share-locked and validated in the writing transaction.
        """
        ...

    def reset(self, scope: DraftVariableScope, variable_id: str, *, workflow_id: str) -> DraftVariableDetail | None:
        """Restore the variable from its source under the row lock; None means it was removed.

        Conversation variables take the default defined on the draft; node and system variables
        take the output of the execution that produced them. Without a source the variable is
        removed. Raises ``DraftVariableResetError`` for a read-only system variable,
        ``SecretDraftVariableResetError`` for a secret output, and ``DraftWorkflowMissingError``
        when the draft no longer exists.
        """
        ...

    def delete(self, scope: DraftVariableScope, variable_id: str) -> None:
        """Delete one variable; an offloaded value's stored file is removed after the commit."""
        ...

    def delete_node(self, scope: DraftVariableScope, node_id: str) -> None: ...

    def delete_all(self, scope: DraftVariableScope) -> None:
        """Delete every variable of the member and owner, hidden groups included."""
        ...

    def environment_variables(
        self, *, workspace_id: str, workflow_id: str, stored_number_types: bool
    ) -> tuple[EnvironmentVariableView, ...]:
        """List the draft's environment variables with secret values masked.

        Preconditions: ``workspace_id`` and ``workflow_id`` identify a draft workflow owned by the
        workspace.
        Postconditions: returns every defined environment variable in definition order with secret
        values replaced by a fixed mask and without mutating stored state; with
        ``stored_number_types`` numeric variables report ``integer`` or ``float`` instead of
        ``number``. Raises ``DraftWorkflowMissingError`` when the draft no longer exists in
        ``workspace_id``.
        """
        ...

    def list_conversation_with_defaults(
        self, scope: DraftVariableScope, *, workflow_id: str
    ) -> tuple[DraftVariableDetail, ...]:
        """Give every conversation variable defined on the owner's draft a draft value, then list them.

        One transaction: a failed listing leaves no new draft values. Existing draft values are
        kept. Raise ``DraftWorkflowMissingError`` when the draft no longer exists for the owner.
        """
        ...


class DraftOwnerReader(Protocol):
    """Resolves an owner inside a workspace.

    Both methods raise their owner area's not-found error when the owner does not exist in
    that workspace or does not support draft variables. Only operations that need the draft
    workflow look it up, so the others cost one owner lookup.
    """

    def require_draft_owner(self, *, workspace_id: str, owner_id: str) -> None: ...

    def find_draft_workflow_id(self, *, workspace_id: str, owner_id: str) -> str | None:
        """Identifier of the owner's draft workflow, or None when the owner has no draft yet."""
        ...
