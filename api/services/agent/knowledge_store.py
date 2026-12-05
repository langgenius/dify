"""Detached read contracts for Agent Knowledge authoring and execution."""

from dataclasses import dataclass
from typing import Protocol

from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig

from models.knowledge_fs import KnowledgeFSControlSpacePermissionRole


class AgentKnowledgeContextError(Exception):
    """A complete Agent execution context does not identify an available owner chain."""


@dataclass(frozen=True, slots=True)
class AgentKnowledgeAuthoringFacts:
    """Missing dataset IDs and local roles for active tenant-owned KnowledgeFS spaces."""

    missing_dataset_ids: list[str]
    roles: dict[str, KnowledgeFSControlSpacePermissionRole | None]


class AgentKnowledgeExecutionStore(Protocol):
    def require_execution_context(self, context: DifyExecutionContextLayerConfig) -> None:
        """Require the complete execution owner chain, raising AgentKnowledgeContextError on mismatch.

        The caller supplies a complete context. The read finishes before the
        caller loads the exact Agent configuration version or requests capabilities.
        """
        ...


class AgentKnowledgeAuthoringStore(Protocol):
    def read_authoring_facts(
        self,
        *,
        tenant_id: str,
        account_id: str,
        space_ids: list[str],
        dataset_ids: list[str],
    ) -> AgentKnowledgeAuthoringFacts:
        """Read tenant-owned datasets and roles in one short transaction.

        Empty dataset IDs request no dataset check. Missing IDs are returned in
        request order, with no role lookup in that case. Return plain values
        before the caller evaluates enterprise permissions.
        """
        ...
