"""Real transactional plans, competing claims, fencing and bounded raw-data retention."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from graphon.entities.graph_config import NodeConfigDict
from libs.datetime_utils import naive_utc_now
from models.enums import AppTriggerStatus
from models.trigger import WebhookDelivery, WebhookReceipt
from repositories.trigger.webhook_broadcast_repository import SQLAlchemyWebhookBroadcastRepository
from services.trigger.webhook_broadcast_service import WebhookEnvelope, WebhookTarget
from services.trigger.webhook_service import WebhookContext
from tests.helpers.unit.model_factories import make_app


@pytest.fixture
def context(sqlite_session_factory: sessionmaker[Session]) -> WebhookContext:
    context = WebhookContext(
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        webhook_id="a" * 24,
        node_id="hook",
        created_by=str(uuid4()),
        workflow_id=str(uuid4()),
        node_config=TypeAdapter(NodeConfigDict).validate_python(
            {"id": "hook", "data": {"type": "trigger-webhook", "title": "Webhook"}}
        ),
        status=AppTriggerStatus.DISABLED,
    )
    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=context.app_id, tenant_id=context.tenant_id))
    return context


@pytest.fixture
def target() -> WebhookTarget:
    return WebhookTarget(
        trigger_id=str(uuid4()),
        revision_id=str(uuid4()),
        admission_epoch="18446744073709551615",
        trigger_admission_epoch="18446744073709551615",
    )


def _receive(
    store: SQLAlchemyWebhookBroadcastRepository, context: WebhookContext, target: WebhookTarget, event_id: str
) -> str:
    return store.create_receipt(
        context=context,
        event_id=event_id,
        envelope=WebhookEnvelope(method="POST", headers={"Host": "example.test"}, query_string="a=%FF", body="AA=="),
        targets=[target],
    )[0]


def test_receipt_and_plan_rollback_together(
    sqlite_session_factory: sessionmaker[Session], context: WebhookContext, target: WebhookTarget
) -> None:
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=sqlite_session_factory)
    event_id = str(uuid4())
    original = _receive(store, context, target, event_id)
    with pytest.raises(IntegrityError):
        _receive(store, context, target, event_id)
    with sqlite_session_factory() as session:
        assert len(session.scalars(select(WebhookReceipt)).all()) == 1
        assert list(session.scalars(select(WebhookDelivery.id))) == [original]


def test_competing_claims_and_expired_lease_fence_old_completions(
    sqlite_session_factory: sessionmaker[Session], context: WebhookContext, target: WebhookTarget
) -> None:
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=sqlite_session_factory)
    delivery_id = _receive(store, context, target, str(uuid4()))
    now = naive_utc_now()
    with ThreadPoolExecutor(max_workers=2) as workers:
        claims = list(workers.map(lambda _: store.claim(delivery_id=delivery_id, now=now), range(2)))
    claimed = [claim for claim in claims if claim is not None]
    assert len(claimed) == 1
    assert store.claim(delivery_id=delivery_id, now=now + timedelta(minutes=1)) is None
    next_claim = store.claim(delivery_id=delivery_id, now=now + timedelta(minutes=6))
    assert next_claim is not None
    assert next_claim.lease_token != claimed[0].lease_token
    store.finish(delivery=claimed[0], error=None, retry=False, now=now)
    with sqlite_session_factory() as session:
        row = session.get_one(WebhookDelivery, delivery_id)
        assert row.status == "running"
        assert row.lease_token == next_claim.lease_token
    store.finish(delivery=next_claim, error=None, retry=False, now=now + timedelta(minutes=6))
    assert store.claim(delivery_id=delivery_id, now=now + timedelta(days=1)) is None


@pytest.mark.parametrize("status", ["pending", "running", "succeeded", "failed"])
def test_retention_deletes_only_expired_fully_terminal_plans(
    sqlite_session_factory: sessionmaker[Session], context: WebhookContext, target: WebhookTarget, status: str
) -> None:
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=sqlite_session_factory)
    event_id = str(uuid4())
    delivery_id = _receive(store, context, target, event_id)
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        session.get_one(WebhookReceipt, event_id).created_at = now - timedelta(days=31)
        session.get_one(WebhookDelivery, delivery_id).status = status
    store.purge_terminal(before=now - timedelta(days=30))
    with sqlite_session_factory() as session:
        if status in ("pending", "running"):
            assert session.get(WebhookReceipt, event_id) is not None
            assert session.get(WebhookDelivery, delivery_id) is not None
        else:
            assert session.get(WebhookReceipt, event_id) is None
            assert session.get(WebhookDelivery, delivery_id) is None


def test_retention_keeps_successful_sibling_while_another_target_is_pending(
    sqlite_session_factory: sessionmaker[Session], context: WebhookContext, target: WebhookTarget
) -> None:
    store = SQLAlchemyWebhookBroadcastRepository(session_factory=sqlite_session_factory)
    event_id = str(uuid4())
    ids = store.create_receipt(
        context=context,
        event_id=event_id,
        envelope=WebhookEnvelope(method="POST", headers={}, query_string="", body=""),
        targets=[target, target.model_copy(update={"trigger_id": str(uuid4())})],
    )
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        session.get_one(WebhookReceipt, event_id).created_at = now - timedelta(days=31)
        session.get_one(WebhookDelivery, ids[0]).status = "succeeded"
    store.purge_terminal(before=now - timedelta(days=30))
    with sqlite_session_factory() as session:
        assert session.get(WebhookReceipt, event_id) is not None
        assert len(session.scalars(select(WebhookDelivery)).all()) == 2
