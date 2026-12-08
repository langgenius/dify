"""Detached read contracts for Agent Knowledge authoring and execution."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig

from models.knowledge_fs import KnowledgeFSControlSpacePermissionRole


class AgentKnowledgeContextError(Exception):
    """A complete Agent execution context does not identify an available owner chain."""


@dataclass(frozen=True, slots=True)
class AgentKnowledgeAuthoringFacts:
    """Immutable missing IDs and roles for active tenant-owned KnowledgeFS spaces.

    Roles are empty when any dataset is missing. Otherwise, an absent space
    key means it was unavailable; a None role means it granted no local role
    to the account.
    """

    missing_dataset_ids: tuple[str, ...]
    roles: Mapping[str, KnowledgeFSControlSpacePermissionRole | None]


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
