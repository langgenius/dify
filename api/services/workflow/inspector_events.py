"""Inspector pub/sub fanout for live workflow run updates (Stage 4 §8.5).

The Node Output Inspector exposes a Server-Sent Events stream alongside its
three REST endpoints so the frontend can render per-output progress without
DB polling. This module owns the redis pub/sub channel that connects the two
sides:

* :func:`publish_node_changed` / :func:`publish_workflow_completed` —
  invoked by the Runtime Host after committing node batches and terminal
  results. Publish failures cannot roll back a committed result.
* :func:`subscribe` — async iterator the SSE endpoint consumes.

Channel layout
--------------
``dify:inspector:workflow_run:{workflow_run_id}``

One channel per workflow run; the SSE endpoint subscribes for the lifetime of
the run and unsubscribes on the terminal event. Multiple clients can attach
to the same run safely — redis pub/sub fans every message out to every
listener.

The message envelope intentionally carries only the *delta* needed to invalidate
a slice of the inspector view; the SSE handler re-reads the canonical
``WorkflowNodeExecutionModel`` row from the DB so we never serialize stale
state across the wire. This means messages stay tiny (~150 bytes) and the
inspector view stays consistent even if a publisher races persistence.

Decision D-5: the on-wire SSE envelope ``{event, data, id}`` is shared with
the babysit chat stream; this module only emits the *internal* pub/sub
message — the SSE controller turns it into the public envelope.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from extensions.ext_redis import redis_client

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Channel naming
# ──────────────────────────────────────────────────────────────────────────────


_CHANNEL_PREFIX: Final = "dify:inspector:workflow_run"


def channel_for(workflow_run_id: str) -> str:
    """Return the pub/sub channel name for ``workflow_run_id``.

    Kept as a module-level helper so tests can pin the channel without
    reaching into the publish/subscribe code paths.
    """
    return f"{_CHANNEL_PREFIX}:{workflow_run_id}"


# ──────────────────────────────────────────────────────────────────────────────
# Message envelope
# ──────────────────────────────────────────────────────────────────────────────

#: Tags discriminating the wire-level message kinds. Kept narrow so the SSE
#: controller can pattern-match exhaustively.
InspectorMessageKind = Literal["node_changed", "workflow_completed"]


class _InspectorMessagePayload(BaseModel):
    """Pydantic schema for the on-wire pub/sub payload (strict, no type coercion)."""

    model_config = ConfigDict(extra="ignore", strict=True)

    kind: InspectorMessageKind
    workflow_run_id: str = Field(min_length=1)
    node_id: str | None = None
    status: str | None = None


@dataclass(frozen=True, slots=True)
class InspectorMessage:
    """Minimal delta carried across the pub/sub channel.

    ``node_id`` is set only for ``node_changed`` messages; ``status`` is the
    coarse string status straight from the persistence layer (``"running"`` /
    ``"succeeded"`` / ``"failed"`` for nodes, plus ``"succeeded"`` /
    ``"failed"`` / ``"partial_succeeded"`` / ``"stopped"`` for workflow runs).
    """

    kind: InspectorMessageKind
    workflow_run_id: str
    node_id: str | None = None
    status: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, blob: str) -> InspectorMessage | None:
        """Decode a payload, returning ``None`` for any shape we can't trust."""
        try:
            payload = _InspectorMessagePayload.model_validate_json(blob)
        except ValidationError:
            return None
        return cls(
            kind=payload.kind,
            workflow_run_id=payload.workflow_run_id,
            node_id=payload.node_id,
            status=payload.status,
        )


# ──────────────────────────────────────────────────────────────────────────────
# Publisher (called from the persistence layer)
# ──────────────────────────────────────────────────────────────────────────────


def _publish(message: InspectorMessage) -> None:
    """Best-effort fire-and-forget publish.

    Persistence runs inside the workflow engine thread; we never want a redis
    glitch to break the workflow. Any exception is logged at debug level so
    operators still see them when they grep, but the engine keeps running.
    """
    try:
        redis_client.publish(channel_for(message.workflow_run_id), message.to_json())
    except Exception:
        logger.debug("InspectorEventPublisher: publish failed for %s", message.workflow_run_id, exc_info=True)


def publish_node_changed(*, workflow_run_id: str, node_id: str, status: str) -> None:
    """Announce that one node's execution row just changed.

    The SSE handler will recompute the node slice from the DB on receipt.
    """
    _publish(InspectorMessage(kind="node_changed", workflow_run_id=workflow_run_id, node_id=node_id, status=status))


def publish_nodes_changed(*, workflow_run_id: str, changes: list[tuple[str, str]]) -> None:
    """Send committed node deltas in order, with one Redis round trip per batch."""
    if not changes:
        return
    try:
        with redis_client.pipeline(transaction=False) as pipeline:
            channel = channel_for(workflow_run_id)
            for node_id, status in changes:
                pipeline.publish(channel, InspectorMessage("node_changed", workflow_run_id, node_id, status).to_json())
            pipeline.execute()
    except Exception:
        logger.debug("Inspector batch publish failed for %s", workflow_run_id, exc_info=True)


def publish_workflow_completed(*, workflow_run_id: str, status: str) -> None:
    """Announce that the workflow run reached a terminal state.

    The SSE handler emits one last envelope and disconnects.
    """
    _publish(InspectorMessage(kind="workflow_completed", workflow_run_id=workflow_run_id, status=status))


# ──────────────────────────────────────────────────────────────────────────────
# Subscriber (consumed by the SSE controller)
# ──────────────────────────────────────────────────────────────────────────────


def subscribe(workflow_run_id: str, *, timeout_seconds: float = 1.0) -> Iterator[InspectorMessage]:
    """Yield ``InspectorMessage`` instances until the consumer abandons us.

    The loop polls redis with ``timeout_seconds`` so the SSE handler can
    interleave keepalive heartbeats. Yields ``None`` on timeout so the caller
    can decide whether to keep blocking; malformed payloads are silently
    skipped.

    The pub/sub connection is closed when the iterator is garbage-collected
    (the wrapping ``finally`` releases it as soon as the SSE handler exits).
    """
    pubsub = redis_client.pubsub()
    pubsub.subscribe(channel_for(workflow_run_id))
    try:
        while True:
            raw = pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout_seconds)
            if raw is None:
                # Surface a heartbeat tick — caller can keep-alive or check
                # disconnection without blocking redis any longer.
                yield InspectorMessage(kind="node_changed", workflow_run_id=workflow_run_id, node_id=None, status=None)
                continue
            data = raw.get("data") if isinstance(raw, dict) else None
            if isinstance(data, bytes):
                data = data.decode("utf-8", errors="replace")
            if not isinstance(data, str):
                continue
            message = InspectorMessage.from_json(data)
            if message is None:
                continue
            yield message
    finally:
        try:
            pubsub.unsubscribe(channel_for(workflow_run_id))
            pubsub.close()
        except Exception:
            logger.debug(
                "InspectorEventPublisher: pubsub teardown failed for %s",
                workflow_run_id,
                exc_info=True,
            )
