"""Hand-written ports and infrastructure doubles for draft-variable tests."""

from collections.abc import Callable, Generator
from dataclasses import dataclass, field, replace
from typing import override

from domain.workflow.draft_variables import DraftVariableGroup
from extensions.ext_storage import Storage
from extensions.storage.base_storage import BaseStorage
from services.workflow.draft_variables.contracts import (
    DraftOwnerReader,
    DraftVariableDetail,
    DraftVariablePage,
    DraftVariablePatch,
    DraftVariableScope,
    DraftVariableStore,
    EnvironmentVariableView,
)
from services.workflow.draft_variables.errors import DraftVariableNotFoundError


class OwnerNotFoundError(Exception):
    """Stands for an owner area's not-found error."""


class InMemoryDraftOwners(DraftOwnerReader):
    """Draft workflow identifiers of the owners, keyed by workspace and owner; records each lookup."""

    def __init__(self, draft_workflow_ids: dict[tuple[str, str], str | None]) -> None:
        self._draft_workflow_ids = draft_workflow_ids
        self.lookups: list[str] = []

    @override
    def require_draft_owner(self, *, workspace_id: str, owner_id: str) -> None:
        self.lookups.append("owner")
        self._find(workspace_id, owner_id)

    @override
    def find_draft_workflow_id(self, *, workspace_id: str, owner_id: str) -> str | None:
        self.lookups.append("owner and draft workflow")
        return self._find(workspace_id, owner_id)

    def _find(self, workspace_id: str, owner_id: str) -> str | None:
        if (workspace_id, owner_id) not in self._draft_workflow_ids:
            raise OwnerNotFoundError(owner_id)
        return self._draft_workflow_ids[(workspace_id, owner_id)]


@dataclass
class InMemoryDraftVariables(DraftVariableStore):
    """Variables keyed by scope and identifier; records the calls whose arguments carry a rule."""

    variables: dict[tuple[DraftVariableScope, str], DraftVariableDetail] = field(default_factory=dict)
    environment: dict[tuple[str, str], tuple[EnvironmentVariableView, ...]] = field(default_factory=dict)
    paged: list[tuple[DraftVariableScope, int, int]] = field(default_factory=list)
    updates: list[tuple[str, DraftVariablePatch]] = field(default_factory=list)
    environment_reads: list[tuple[str, str, bool]] = field(default_factory=list)
    resets: list[tuple[DraftVariableScope, str, str]] = field(default_factory=list)
    filled: list[tuple[DraftVariableScope, str]] = field(default_factory=list)
    deleted_nodes: list[tuple[DraftVariableScope, str]] = field(default_factory=list)
    deleted_scopes: list[DraftVariableScope] = field(default_factory=list)

    def add(self, scope: DraftVariableScope, variable: DraftVariableDetail, *, node_id: str) -> None:
        self.variables[(scope, variable.id)] = variable
        self._nodes[(scope, variable.id)] = node_id

    def __post_init__(self) -> None:
        self._nodes: dict[tuple[DraftVariableScope, str], str] = {}

    @override
    def page(self, scope: DraftVariableScope, *, page: int, limit: int) -> DraftVariablePage:
        self.paged.append((scope, page, limit))
        items = tuple(variable for (owner, _), variable in self.variables.items() if owner == scope)
        return DraftVariablePage(items=items, total=len(items))

    @override
    def list_node(self, scope: DraftVariableScope, node_id: str) -> tuple[DraftVariableDetail, ...]:
        return tuple(
            variable for key, variable in self.variables.items() if key[0] == scope and self._nodes[key] == node_id
        )

    @override
    def get(self, scope: DraftVariableScope, variable_id: str) -> DraftVariableDetail:
        variable = self.variables.get((scope, variable_id))
        if variable is None:
            raise DraftVariableNotFoundError(variable_id)
        return variable

    @override
    def update(self, scope: DraftVariableScope, variable_id: str, patch: DraftVariablePatch) -> DraftVariableDetail:
        current = self.get(scope, variable_id)
        self.updates.append((variable_id, patch))
        updated = replace(current, name=patch.name or current.name, edited=True)
        self.variables[(scope, variable_id)] = updated
        return updated

    @override
    def reset(self, scope: DraftVariableScope, variable_id: str, *, workflow_id: str) -> DraftVariableDetail | None:
        self.resets.append((scope, variable_id, workflow_id))
        return self.variables.get((scope, variable_id))

    @override
    def delete(self, scope: DraftVariableScope, variable_id: str) -> None:
        self.get(scope, variable_id)
        del self.variables[(scope, variable_id)]

    @override
    def delete_node(self, scope: DraftVariableScope, node_id: str) -> None:
        self.deleted_nodes.append((scope, node_id))

    @override
    def delete_all(self, scope: DraftVariableScope) -> None:
        self.deleted_scopes.append(scope)

    @override
    def environment_variables(
        self, *, workspace_id: str, workflow_id: str, stored_number_types: bool
    ) -> tuple[EnvironmentVariableView, ...]:
        self.environment_reads.append((workspace_id, workflow_id, stored_number_types))
        return self.environment.get((workspace_id, workflow_id), ())

    @override
    def list_conversation_with_defaults(
        self, scope: DraftVariableScope, *, workflow_id: str
    ) -> tuple[DraftVariableDetail, ...]:
        self.filled.append((scope, workflow_id))
        return self.list_node(scope, DraftVariableGroup.CONVERSATION.value)


class RecordingObjectStorage(BaseStorage):
    """Object storage that records deletions, can observe each one, and can be made unavailable."""

    def __init__(self, *, available: bool = True, on_delete: Callable[[str], None] | None = None) -> None:
        self._available = available
        self._on_delete = on_delete
        self.deleted: list[str] = []

    @override
    def save(self, filename: str, data: bytes) -> None:
        raise NotImplementedError

    @override
    def load_once(self, filename: str) -> bytes:
        raise NotImplementedError

    @override
    def load_stream(self, filename: str) -> Generator[bytes]:
        raise NotImplementedError

    @override
    def download(self, filename: str, target_filepath: str) -> None:
        raise NotImplementedError

    @override
    def exists(self, filename: str) -> bool:
        raise NotImplementedError

    @override
    def delete(self, filename: str) -> None:
        if not self._available:
            raise ConnectionError("object storage is unreachable")
        if self._on_delete is not None:
            self._on_delete(filename)
        self.deleted.append(filename)


def storage_over(runner: BaseStorage) -> Storage:
    storage = Storage()
    storage.storage_runner = runner
    return storage
