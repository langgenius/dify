from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import override
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from enums.creator import CreatorUserRole
from extensions.ext_mail import Mail
from graphon.enums import WorkflowExecutionStatus
from graphon.runtime import VariablePool
from models.enums import WorkflowRunTriggeredFrom
from models.human_input import HumanInputDelivery, HumanInputForm, HumanInputFormRecipient
from models.workflow import WorkflowPause, WorkflowRun, WorkflowType
from services.entities.feature_entities import FeatureModel
from services.human_input_form_delivery_provider import (
    HumanInputFormDeliveryContext,
    HumanInputFormDeliveryDispatcher,
    HumanInputFormDeliveryProviderRegistry,
)
from tasks import mail_human_input_delivery_task as task_module


@dataclass
class _PoolEventCounts:
    checkouts: int = 0
    checkins: int = 0


class _RecordingMailTransport:
    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    def send(self, message: dict[str, str], /) -> None:
        self.messages.append(message)


class _RecordingProvider:
    def __init__(
        self,
        delivery_method_type: task_module.DeliveryMethodType,
        *,
        sent: list[HumanInputFormDeliveryContext],
        loading_sessions: list[Session],
        expected_pool: VariablePool,
        pool_counts: _PoolEventCounts,
    ) -> None:
        self.delivery_method_type = delivery_method_type
        self._sent = sent
        self._loading_sessions = loading_sessions
        self._expected_pool = expected_pool
        self._pool_counts = pool_counts

    def send(self, *, context: HumanInputFormDeliveryContext) -> None:
        assert len(self._loading_sessions) == 1
        assert not self._loading_sessions[0].in_transaction()
        assert not self._loading_sessions[0].identity_map
        assert self._pool_counts.checkouts >= 1
        assert self._pool_counts.checkouts == self._pool_counts.checkins
        assert context.variable_pool is self._expected_pool
        self._sent.append(context)


class _RecordingDispatcher(HumanInputFormDeliveryDispatcher):
    def __init__(
        self,
        *,
        registry: HumanInputFormDeliveryProviderRegistry,
        sqlite_engine: Engine,
        expected_pool: VariablePool,
        expected_delivery_methods: tuple[task_module.DeliveryMethodType, ...],
        loading_sessions: list[Session],
    ) -> None:
        super().__init__(registry=registry)
        self._sqlite_engine = sqlite_engine
        self._expected_pool = expected_pool
        self._expected_delivery_methods = expected_delivery_methods
        self._loading_sessions = loading_sessions

    @override
    def load_form_contexts(
        self,
        *,
        session: Session,
        form: HumanInputForm,
        variable_pool: VariablePool | None = None,
        delivery_method_types: Sequence[task_module.DeliveryMethodType] | None = None,
    ) -> tuple[HumanInputFormDeliveryContext, ...]:
        self._loading_sessions.append(session)
        assert session.bind is self._sqlite_engine
        assert variable_pool is self._expected_pool
        assert delivery_method_types == self._expected_delivery_methods
        return super().load_form_contexts(
            session=session,
            form=form,
            variable_pool=variable_pool,
            delivery_method_types=delivery_method_types,
        )


@contextmanager
def _track_pool_events(engine: Engine) -> Generator[_PoolEventCounts]:
    counts = _PoolEventCounts()

    def on_checkout(
        _dbapi_conn: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        counts.checkouts += 1

    def on_checkin(
        _dbapi_conn: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        counts.checkins += 1

    event.listen(engine, "checkout", on_checkout)
    event.listen(engine, "checkin", on_checkin)
    try:
        yield counts
    finally:
        event.remove(engine, "checkout", on_checkout)
        event.remove(engine, "checkin", on_checkin)


@pytest.mark.parametrize(
    "sqlite_session", [(HumanInputForm, HumanInputDelivery, HumanInputFormRecipient)], indirect=True
)
@pytest.mark.parametrize(
    ("email_only", "mail_inited", "feature_enabled", "feature_error", "expected_methods"),
    [
        (True, True, True, False, (task_module.DeliveryMethodType.EMAIL,)),
        (True, True, False, False, ()),
        (True, False, True, False, ()),
        (False, True, True, False, task_module.FORM_DELIVERY_METHOD_TYPES),
        (False, False, True, False, (task_module.DeliveryMethodType.IM,)),
        (False, True, False, False, (task_module.DeliveryMethodType.IM,)),
        (False, True, True, True, (task_module.DeliveryMethodType.IM,)),
    ],
    ids=[
        "legacy-email",
        "legacy-disabled",
        "legacy-unconfigured",
        "all-channels",
        "im-without-mail",
        "im-without-feature",
        "im-after-feature-error",
    ],
)
def test_delivery_task_dispatches_available_persisted_channels(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
    email_only: bool,
    mail_inited: bool,
    feature_enabled: bool,
    feature_error: bool,
    expected_methods: tuple[task_module.DeliveryMethodType, ...],
) -> None:
    form = HumanInputForm(
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        workflow_run_id=None,
        conversation_id=None,
        node_id="human-input",
        form_definition="{}",
        rendered_content="content",
        expiration_time=datetime.now(UTC) + timedelta(hours=1),
    )
    sqlite_session.add(form)
    sqlite_session.flush()
    deliveries = [
        HumanInputDelivery(form_id=form.id, delivery_method_type=method, channel_payload="{}")
        for method in task_module.FORM_DELIVERY_METHOD_TYPES
    ]
    sqlite_session.add_all(deliveries)
    sqlite_session.commit()

    pool = VariablePool()
    sent: list[HumanInputFormDeliveryContext] = []
    loading_sessions: list[Session] = []
    feature_tenants: list[str] = []
    mail_client = (
        Mail(client=_RecordingMailTransport(), default_send_from="noreply@example.com") if mail_inited else Mail()
    )

    def features(tenant_id: str) -> FeatureModel:
        feature_tenants.append(tenant_id)
        if feature_error:
            raise RuntimeError("feature service unavailable")
        return FeatureModel(human_input_email_delivery_enabled=feature_enabled)

    def load_variable_pool(
        workflow_run_id: str | None,
        *,
        session_maker: sessionmaker[Session],
    ) -> VariablePool:
        assert workflow_run_id is None
        assert session_maker is sqlite_session_factory
        return pool

    expected_delivery_methods = (
        (task_module.DeliveryMethodType.EMAIL,) if email_only else task_module.FORM_DELIVERY_METHOD_TYPES
    )

    with _track_pool_events(sqlite_engine) as pool_counts:
        registry = HumanInputFormDeliveryProviderRegistry(
            providers=[
                _RecordingProvider(
                    method,
                    sent=sent,
                    loading_sessions=loading_sessions,
                    expected_pool=pool,
                    pool_counts=pool_counts,
                )
                for method in task_module.FORM_DELIVERY_METHOD_TYPES
            ]
        )
        dispatcher = _RecordingDispatcher(
            registry=registry,
            sqlite_engine=sqlite_engine,
            expected_pool=pool,
            expected_delivery_methods=expected_delivery_methods,
            loading_sessions=loading_sessions,
        )
        task = (
            task_module.dispatch_human_input_email_task
            if email_only
            else task_module.dispatch_human_input_form_delivery_task
        )
        task(
            form_id=form.id,
            node_title="Approve",
            session_factory=sqlite_session_factory,
            mail_client=mail_client,
            get_features=features,
            dispatcher=dispatcher,
            variable_pool_loader=load_variable_pool,
        )

    assert tuple(context.delivery_method_type for context in sent) == expected_methods
    assert len(loading_sessions) == (0 if email_only and (not mail_inited or not feature_enabled) else 1)
    assert feature_tenants == ([form.tenant_id] if mail_inited else [])
    for context in sent:
        assert context.form_id == form.id
        assert context.tenant_id == form.tenant_id
        assert context.app_id == form.app_id
        assert context.rendered_content == "content"
        assert context.delivery_id in {delivery.id for delivery in deliveries}


def test_open_session_and_resolve_session_maker_handle_factory_and_session(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
) -> None:
    assert task_module._resolve_session_maker(sqlite_session_factory) is sqlite_session_factory

    derived_maker = task_module._resolve_session_maker(sqlite_session)
    with derived_maker() as derived_session:
        assert derived_session.get_bind() is sqlite_engine

    with task_module._open_session(sqlite_session_factory) as opened_session:
        assert opened_session.get_bind() is sqlite_engine

    assert task_module._open_session(sqlite_session) is sqlite_session


@pytest.mark.parametrize("sqlite_session", [(WorkflowRun, WorkflowPause)], indirect=True)
def test_load_variable_pool_queries_injected_session_maker(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
) -> None:
    workflow_run = WorkflowRun(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        app_id=str(uuid4()),
        workflow_id=str(uuid4()),
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.PAUSED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid4()),
    )
    sqlite_session.add(workflow_run)
    sqlite_session.commit()

    with _track_pool_events(sqlite_engine) as counts:
        assert task_module._load_variable_pool(None, session_maker=sqlite_session_factory) is None
        assert counts.checkouts == 0

        assert task_module._load_variable_pool(workflow_run.id, session_maker=sqlite_session_factory) is None
        assert counts.checkouts >= 1
        assert counts.checkouts == counts.checkins


@pytest.mark.parametrize("sqlite_session", [(HumanInputForm,)], indirect=True)
def test_dispatch_form_delivery_uses_configured_session_factory_by_default(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
) -> None:
    assert sqlite_session.get_bind() is sqlite_engine
    assert task_module.db_session_factory.get_session_maker() is sqlite_session_factory
    with _track_pool_events(sqlite_engine) as counts:
        task_module.dispatch_human_input_form_delivery_task(form_id="missing-form-id")
        assert counts.checkouts >= 1
        assert counts.checkouts == counts.checkins
