"""Shared Agent draft use cases; commits precede successful synchronization.

Only configuration is durable. Acknowledging a client update means all of its
dependencies are integrated into the persisted draft, never merely queued.
"""

from typing import Any, Protocol, TypedDict


class AgentCollaborationDeniedError(Exception):
    """The current editor no longer has access to this Agent."""


class AgentCollaborationInvalidUpdateError(Exception):
    """A CRDT payload is malformed, incomplete, oversized or invalid configuration."""


class AgentCollaborationCheckpoint(TypedDict):
    """The CRDT snapshot and its Composer projection from the same write transaction."""

    snapshot: str
    state: dict[str, Any]


class AgentCollaborationStore(Protocol):
    """Owner-scoped draft writes serialize with publish and Build on the Agent row.

    Both methods recheck admission, hold the parent row lock while loading and
    modifying CRDT/configuration, and return only after commit. Failure leaves
    the previously committed draft intact.
    """

    def synchronize(
        self, tenant_id: str, account_id: str, agent_id: str, update: str | None
    ) -> AgentCollaborationCheckpoint: ...

    def authorize(self, tenant_id: str, account_id: str, agent_id: str) -> None: ...


class AgentCollaborationPresence(Protocol):
    """Temporary editor locations expire independently of durable draft state."""

    def update(self, agent_id: str, sid: str, presence: dict[str, Any]) -> list[dict[str, Any]]: ...

    def remove(self, agent_id: str, sid: str) -> list[dict[str, Any]]: ...

    def users(self, agent_id: str) -> list[dict[str, Any]]: ...


class AgentCollaborationService:
    def __init__(self, store: AgentCollaborationStore, presence: AgentCollaborationPresence):
        """Receive the durable owner; construction performs no I/O."""
        self._store = store
        self._presence = presence

    def synchronize(
        self, tenant_id: str, account_id: str, agent_id: str, update: str | None = None
    ) -> AgentCollaborationCheckpoint:
        """Join or integrate an admitted editor's update and return committed state.

        None requests a checkpoint without editing. Nonempty base64 payloads
        contain CRDT operations; missing dependencies fail without acknowledging
        the edit. The store rechecks access and transactionally serializes writes.
        """
        if update is not None and (not update or len(update) > 2_000_000):
            raise AgentCollaborationInvalidUpdateError("Invalid collaboration payload size")
        return self._store.synchronize(tenant_id, account_id, agent_id, update)

    def present(
        self, tenant_id: str, account_id: str, agent_id: str, sid: str, presence: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Recheck editor admission before refreshing a temporary session location."""
        self._store.authorize(tenant_id, account_id, agent_id)
        return self._presence.update(agent_id, sid, presence)

    def leave(self, agent_id: str, sid: str) -> list[dict[str, Any]]:
        """Remove one disconnected tab; other tabs for that account stay present."""
        return self._presence.remove(agent_id, sid)

    def users(self, agent_id: str) -> list[dict[str, Any]]:
        """Return current sessions after pruning expired heartbeats."""
        return self._presence.users(agent_id)
