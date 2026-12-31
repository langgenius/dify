"""Sandbox state persistence bridging persistent SQL contexts and ephemeral run state.

Invariants:
- Persistent Chatflow scopes persist ``(sandbox_state_key, sandbox_status)`` via
  ``ConversationAgentContext`` so sandbox identity and hibernation archives survive
  across turns and replicas.
- Ephemeral Workflow scopes persist run-scoped state (such as an Enterprise
  ``sandboxId``) in Redis (TTL 24h) with a thread-safe in-memory fallback, so
  multi-step HITL pause/resume cycles hit the exact same sandbox across replicas.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from services.app_runtime import Run
from services.app_runtime.sandbox.protocols import PersistedSandboxState, SandboxScope, SandboxStatus

logger = logging.getLogger(__name__)

_EPHEMERAL_TTL_SECONDS = 24 * 60 * 60


@dataclass
class InMemorySandboxStateStore:
    """Thread-safe in-memory ``SandboxStateStore`` for unit tests and local fallback."""

    _states: dict[tuple[str, str, str, str], PersistedSandboxState] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @staticmethod
    def _key(scope: SandboxScope) -> tuple[str, str, str, str]:
        owner = scope.conversation_id if scope.is_persistent and scope.conversation_id else scope.run_id
        return (scope.tenant_id, scope.app_id, owner, scope.context_id)

    def load_state(self, scope: SandboxScope) -> PersistedSandboxState | None:
        with self._lock:
            return self._states.get(self._key(scope))

    def save_state(self, scope: SandboxScope, *, state_key: str | None, status: str) -> None:
        key = self._key(scope)
        with self._lock:
            if status == SandboxStatus.DESTROYED and state_key is None:
                self._states.pop(key, None)
            else:
                self._states[key] = PersistedSandboxState(state_key=state_key, status=status)


@dataclass
class HybridSandboxStateStore:
    """Routes persistent scopes to SQL callbacks and ephemeral scopes to Redis/memory.

    Preconditions:
    - ``run`` is the active ``Run`` owning the invocation.
    - When ``load_persistent_state`` / ``save_persistent_state`` are omitted, persistent
      scopes fall back to the Redis/memory ephemeral store.
    """

    run: Run
    load_persistent_state: Callable[..., Any] | None = None
    save_persistent_state: Callable[..., Any] | None = None
    redis_client: Any = None
    ephemeral_ttl_seconds: int = _EPHEMERAL_TTL_SECONDS
    _fallback: InMemorySandboxStateStore = field(default_factory=InMemorySandboxStateStore)

    @staticmethod
    def _ephemeral_redis_key(scope: SandboxScope) -> str:
        return f"agent_loop:sandbox_state:{scope.tenant_id}:{scope.run_id}:{scope.context_id}"

    def load_state(self, scope: SandboxScope) -> PersistedSandboxState | None:
        """Load state for ``scope`` from SQL (persistent) or Redis/memory (ephemeral)."""
        if scope.is_persistent and scope.conversation_id and self.load_persistent_state is not None:
            record = self.load_persistent_state(
                run=self.run,
                conversation_id=scope.conversation_id,
                context_id=scope.context_id,
            )
            if record is None:
                return None
            return PersistedSandboxState(
                state_key=getattr(record, "sandbox_state_key", None),
                status=str(getattr(record, "sandbox_status", SandboxStatus.NONE)),
            )

        if self.redis_client is not None:
            raw = self._redis_get(self._ephemeral_redis_key(scope))
            if raw is not None:
                return raw

        return self._fallback.load_state(scope)

    def save_state(self, scope: SandboxScope, *, state_key: str | None, status: str) -> None:
        """Persist state for ``scope`` to SQL (persistent) or Redis/memory (ephemeral)."""
        if scope.is_persistent and scope.conversation_id and self.save_persistent_state is not None:
            self.save_persistent_state(
                run=self.run,
                conversation_id=scope.conversation_id,
                context_id=scope.context_id,
                sandbox_state_key=state_key,
                sandbox_status=status,
            )
            return

        self._fallback.save_state(scope, state_key=state_key, status=status)
        if self.redis_client is not None:
            self._redis_set(self._ephemeral_redis_key(scope), state_key=state_key, status=status)

    def _redis_get(self, key: str) -> PersistedSandboxState | None:
        try:
            raw = self.redis_client.get(key)
            if not raw:
                return None
            text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                raw_key = parsed.get("state_key")
                return PersistedSandboxState(
                    state_key=str(raw_key) if isinstance(raw_key, str) and raw_key else None,
                    status=str(parsed.get("status") or SandboxStatus.NONE),
                )
        except Exception:
            logger.warning("Failed to load ephemeral sandbox state from Redis key=%s", key, exc_info=True)
        return None

    def _redis_set(self, key: str, *, state_key: str | None, status: str) -> None:
        try:
            if status == SandboxStatus.DESTROYED and state_key is None:
                self.redis_client.delete(key)
                return
            payload = json.dumps({"state_key": state_key, "status": status})
            self.redis_client.setex(key, self.ephemeral_ttl_seconds, payload)
        except Exception:
            logger.warning("Failed to save ephemeral sandbox state to Redis key=%s", key, exc_info=True)


__all__ = [
    "HybridSandboxStateStore",
    "InMemorySandboxStateStore",
]
