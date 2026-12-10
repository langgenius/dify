"""Atomic webhook plans and fenced per-target leases; no external I/O in transactions."""

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.enums import AppTriggerStatus, AppTriggerType
from models.model import App
from models.trigger import AppTrigger, WebhookDelivery, WebhookReceipt
from services.trigger.webhook_broadcast_service import WebhookDeliveryRecord, WebhookEnvelope, WebhookTarget
from services.trigger.webhook_service import WebhookContext, WebhookNotFoundError


class SQLAlchemyWebhookBroadcastRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_receipt(
        self, *, context: WebhookContext, event_id: str, envelope: WebhookEnvelope, targets: Sequence[WebhookTarget]
    ) -> Sequence[str]:
        """Persist the immutable request and every target in one all-or-nothing transaction.

        Target uniqueness rejects duplicate discovery identities. Built-in uses
        its own namespace, never a remote environment's configuration.
        """
        payload = {
            "context": TypeAdapter(WebhookContext).dump_python(context, mode="json"),
            "request": envelope.model_dump(mode="json"),
        }
        plan = {f"remote:{target.trigger_id}": target.model_dump(mode="json") for target in targets}
        if len(plan) != len(targets):
            raise ValueError("Duplicate webhook target identities")
        delivery_ids: list[str] = []
        with self._session_factory.begin() as session:
            # Admission, switches and publication lock the owner before trigger rows.
            app_id = session.scalar(
                select(App.id)
                .where(App.id == context.app_id, App.tenant_id == context.tenant_id)
                .with_for_update()
                .execution_options(autoflush=False)
            )
            if app_id is None:
                raise WebhookNotFoundError("Webhook app removed")
            if context.status == AppTriggerStatus.ENABLED:
                status = session.scalar(
                    select(AppTrigger.status)
                    .where(
                        AppTrigger.tenant_id == context.tenant_id,
                        AppTrigger.app_id == context.app_id,
                        AppTrigger.node_id == context.node_id,
                        AppTrigger.trigger_type == AppTriggerType.TRIGGER_WEBHOOK,
                    )
                    .with_for_update()
                )
                if status == AppTriggerStatus.ENABLED:
                    plan["builtin"] = {}
            if not plan:
                raise WebhookNotFoundError("No enabled webhook execution targets")
            session.add(
                WebhookReceipt(
                    id=event_id,
                    tenant_id=context.tenant_id,
                    app_id=context.app_id,
                    node_id=context.node_id,
                    payload=json.dumps(payload),
                )
            )
            for target_key, target in plan.items():
                delivery_id = str(uuid4())
                delivery_ids.append(delivery_id)
                session.add(
                    WebhookDelivery(
                        id=delivery_id,
                        tenant_id=context.tenant_id,
                        app_id=context.app_id,
                        receipt_id=event_id,
                        target_key=target_key,
                        target=json.dumps(target),
                        status="pending",
                        available_at=naive_utc_now(),
                    )
                )
        return delivery_ids

    def claim(self, *, delivery_id: str, now: datetime) -> WebhookDeliveryRecord | None:
        """CAS claim a due delivery for five minutes; duplicate/stale wakeups do nothing.

        Global worker IDs are unguessable stored identities. After resolving one,
        receipt access is scoped to its full tenant/app ownership chain.
        """
        token = str(uuid4())
        with self._session_factory.begin() as session:
            result = session.execute(
                update(WebhookDelivery)
                .where(
                    WebhookDelivery.id == delivery_id,
                    WebhookDelivery.status.in_(("pending", "running")),
                    WebhookDelivery.available_at <= now,
                )
                .values(
                    status="running",
                    lease_token=token,
                    attempts=WebhookDelivery.attempts + 1,
                    available_at=now + timedelta(minutes=5),
                )
            )
            assert isinstance(result, CursorResult)
            if result.rowcount == 0:
                return None
            delivery = session.get(WebhookDelivery, delivery_id)
            assert delivery is not None
            receipt = session.scalar(
                select(WebhookReceipt).where(
                    WebhookReceipt.id == delivery.receipt_id,
                    WebhookReceipt.tenant_id == delivery.tenant_id,
                    WebhookReceipt.app_id == delivery.app_id,
                )
            )
            assert receipt is not None
            return WebhookDeliveryRecord(
                id=delivery.id,
                tenant_id=delivery.tenant_id,
                app_id=delivery.app_id,
                event_id=receipt.id,
                payload=json.loads(receipt.payload),
                target=json.loads(delivery.target),
                lease_token=token,
                attempts=delivery.attempts,
            )

    def finish(self, *, delivery: WebhookDeliveryRecord, error: str | None, retry: bool, now: datetime) -> None:
        """Only the current lease may finish or back off; transient failures retry indefinitely."""
        with self._session_factory.begin() as session:
            session.execute(
                update(WebhookDelivery)
                .where(
                    WebhookDelivery.id == delivery.id,
                    WebhookDelivery.tenant_id == delivery.tenant_id,
                    WebhookDelivery.app_id == delivery.app_id,
                    WebhookDelivery.lease_token == delivery.lease_token,
                    WebhookDelivery.status == "running",
                )
                .values(
                    status="pending" if retry else ("failed" if error else "succeeded"),
                    error=error[:2048] if error else None,
                    lease_token=None,
                    available_at=now + timedelta(seconds=min(30 * 2 ** min(delivery.attempts, 6), 1800)),
                )
            )

    def due(self, *, now: datetime) -> Sequence[str]:
        """Return a bounded global recovery batch; claims arbitrate concurrent sweepers."""
        with self._session_factory() as session:
            return session.scalars(
                select(WebhookDelivery.id)
                .where(WebhookDelivery.status.in_(("pending", "running")), WebhookDelivery.available_at <= now)
                .order_by(WebhookDelivery.available_at, WebhookDelivery.id)
                .limit(100)
            ).all()

    def purge_terminal(self, *, before: datetime) -> None:
        """Delete at most 100 expired completed plans atomically, retaining all active work.

        Target membership is immutable and terminal states never become pending,
        so the NOT EXISTS predicate remains true throughout deletion. Receipt row
        locks arbitrate concurrent sweepers; every child delete includes its owner.
        """
        with self._session_factory.begin() as session:
            active = (
                select(WebhookDelivery.id)
                .where(
                    WebhookDelivery.receipt_id == WebhookReceipt.id,
                    WebhookDelivery.tenant_id == WebhookReceipt.tenant_id,
                    WebhookDelivery.app_id == WebhookReceipt.app_id,
                    WebhookDelivery.status.in_(("pending", "running")),
                )
                .exists()
            )
            receipts = session.scalars(
                select(WebhookReceipt)
                .where(WebhookReceipt.created_at < before, ~active)
                .order_by(WebhookReceipt.created_at, WebhookReceipt.id)
                .limit(100)
                .with_for_update(skip_locked=True)
            ).all()
            for receipt in receipts:
                session.execute(
                    delete(WebhookDelivery).where(
                        WebhookDelivery.receipt_id == receipt.id,
                        WebhookDelivery.tenant_id == receipt.tenant_id,
                        WebhookDelivery.app_id == receipt.app_id,
                    )
                )
                session.delete(receipt)
