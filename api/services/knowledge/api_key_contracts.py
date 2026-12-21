"""Workspace and dataset API key persistence contracts."""

from dataclasses import dataclass
from typing import Protocol

from services.auth.api_key_contracts import ApiKeyRecord


@dataclass(frozen=True)
class DatasetApiKeyScope:
    """The knowledge bases a dataset API key may reach (empty = unrestricted)."""

    dataset_ids: frozenset[str] = frozenset()
    knowledge_space_ids: frozenset[str] = frozenset()

    @property
    def restricted(self) -> bool:
        return bool(self.dataset_ids or self.knowledge_space_ids)

    def allows_dataset(self, dataset_id: str | None) -> bool:
        """Legacy dataset endpoints: unrestricted keys pass; bound keys need a bound dataset id."""
        if not self.restricted:
            return True
        return dataset_id is not None and str(dataset_id) in self.dataset_ids

    def allows_knowledge_space(self, control_space_id: str | None) -> bool:
        """KnowledgeFS endpoints: unrestricted keys pass; bound keys need a bound space id."""
        if not self.restricted:
            return True
        return control_space_id is not None and str(control_space_id) in self.knowledge_space_ids


class DatasetApiKeyStore(Protocol):
    def list_keys(self, workspace_id: str, dataset_id: str) -> tuple[ApiKeyRecord, ...]: ...

    def create_key(self, workspace_id: str, dataset_id: str, *, max_keys: int, prefix: str) -> ApiKeyRecord: ...

    def delete_key(self, workspace_id: str, dataset_id: str, key_id: str) -> ApiKeyRecord: ...

    def list_workspace_keys(self, workspace_id: str) -> tuple[ApiKeyRecord, ...]: ...

    def create_workspace_key(
        self,
        workspace_id: str,
        dataset_ids: tuple[str, ...],
        *,
        knowledge_space_ids: tuple[str, ...] = (),
        max_keys: int,
        prefix: str,
    ) -> ApiKeyRecord: ...

    def delete_workspace_key(self, workspace_id: str, key_id: str) -> ApiKeyRecord: ...


class UnknownDatasetIdsError(Exception):
    def __init__(self, dataset_ids: list[str]) -> None:
        super().__init__(f"Unknown knowledge base id(s): {', '.join(dataset_ids)}")


class UnknownKnowledgeSpaceIdsError(Exception):
    def __init__(self, space_ids: list[str]) -> None:
        super().__init__(f"Unknown knowledge space id(s): {', '.join(space_ids)}")
