"""Durable single-URL webhook fan-out; target membership never changes after receipt.

Requests are independent events (caller Idempotency-Key headers have no special
meaning). A committed plan is the acknowledgement boundary. Wakeups are hints;
periodic recovery discovers pending and abandoned deliveries from the database.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from models.enums import AppTriggerStatus
from services.trigger.webhook_service import WebhookContext, WebhookNotFoundError

logger = logging.getLogger(__name__)


class WebhookTarget(BaseModel):
    trigger_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    admission_epoch: str = Field(pattern=r"^[0-9]+$")
    trigger_admission_epoch: str = Field(pattern=r"^[0-9]+$")


class WebhookTargets(BaseModel):
    data: list[WebhookTarget] = Field(default_factory=list)


class WebhookEnvelope(BaseModel):
    """Only primitives cross persistence and task boundaries; body is base64 raw bytes."""

    method: str
    headers: dict[str, str]
    query_string: str
    body: str


@dataclass(frozen=True)
class WebhookDeliveryRecord:
    id: str
    tenant_id: str
    app_id: str
    event_id: str
    payload: dict[str, Any]
    target: dict[str, Any]
    lease_token: str
    attempts: int


class WebhookBroadcastStore(Protocol):
    def create_receipt(
        self, *, context: WebhookContext, event_id: str, envelope: WebhookEnvelope, targets: Sequence[WebhookTarget]
    ) -> Sequence[str]:
        """Atomically persist receipt and the Built-in/enabled AppRunner target snapshot."""
        ...

    def claim(self, *, delivery_id: str, now: datetime) -> WebhookDeliveryRecord | None:
        """CAS claim due work with a renewable-by-recovery lease, fencing completion writes."""
        ...

    def finish(self, *, delivery: WebhookDeliveryRecord, error: str | None, retry: bool, now: datetime) -> None: ...

    def due(self, *, now: datetime) -> Sequence[str]: ...

    def purge_terminal(self, *, before: datetime) -> None:
        """Delete a bounded batch of expired plans only when no delivery is pending/running."""
        ...


class TerminalWebhookDeliveryError(Exception):
    """A target was removed, disabled, suspended or rejected this immutable request."""


class WebhookBroadcastService:
    def __init__(
        self,
        *,
        store: WebhookBroadcastStore,
        query: Callable[[str], WebhookContext],
        admit_builtin: Callable[[WebhookContext], bool],
        targets: Callable[[WebhookContext], Sequence[WebhookTarget]],
        deliver: Callable[[WebhookDeliveryRecord], None],
        wake: Callable[[str], None],
        now: Callable[[], datetime],
        retention_days: int,
    ) -> None:
        self._store = store
        self._query = query
        self._admit_builtin = admit_builtin
        self._targets = targets
        self._deliver = deliver
        self._wake = wake
        self._now = now
        self._retention_days = retention_days

    def prepare(self, *, webhook_id: str) -> WebhookContext:
        """Resolve a logical binding without admitting or gating any execution target."""
        return self._query(webhook_id)

    def receive(self, *, context: WebhookContext, envelope: WebhookEnvelope) -> None:
        """Given a bounded raw envelope, commit the complete plan before waking workers.

        Discovery/storage errors propagate before acknowledgement. Broker errors
        after commit cannot reject the receipt: recovery will wake every target.
        With no admitted targets, raise WebhookNotFoundError without storing a receipt.
        """
        targets = self._targets(context)
        if context.status == AppTriggerStatus.ENABLED and not self._admit_builtin(context):
            context = replace(context, status=AppTriggerStatus.DISABLED)
        if not targets and context.status != AppTriggerStatus.ENABLED:
            raise WebhookNotFoundError("No enabled webhook execution targets")
        delivery_ids = self._store.create_receipt(
            context=context, event_id=str(uuid4()), envelope=envelope, targets=targets
        )
        self._wake_all(delivery_ids)

    def deliver(self, *, delivery_id: str) -> None:
        """Claim one due target, then persist success, terminal rejection or bounded backoff.

        No retry rediscovers targets or replays successful siblings. Unexpected
        infrastructure failures remain retryable; target validation is terminal.
        """
        delivery = self._store.claim(delivery_id=delivery_id, now=self._now())
        if delivery is not None:
            try:
                self._deliver(delivery)
            except TerminalWebhookDeliveryError as exc:
                self._store.finish(delivery=delivery, error=str(exc), retry=False, now=self._now())
            except Exception as exc:
                logger.exception("Webhook target delivery failed: delivery=%s event=%s", delivery.id, delivery.event_id)
                self._store.finish(delivery=delivery, error=str(exc), retry=True, now=self._now())
            else:
                self._store.finish(delivery=delivery, error=None, retry=False, now=self._now())

    def recover(self) -> None:
        """Wake due targets and purge expired terminal plans using workflow log retention.

        Purging never removes a pending or leased target, including an old receipt
        whose sibling delivery succeeded. Each operation uses a bounded batch.
        """
        now = self._now()
        self._wake_all(self._store.due(now=now))
        self._store.purge_terminal(before=now - timedelta(days=self._retention_days))

    def _wake_all(self, delivery_ids: Sequence[str]) -> None:
        for delivery_id in delivery_ids:
            try:
                self._wake(delivery_id)
            except Exception:
                logger.exception("Webhook delivery wakeup failed: delivery=%s", delivery_id)
