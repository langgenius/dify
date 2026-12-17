"""Verify deletion ordering against the PostgreSQL workspace lock used by Billing."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.account import Tenant
from models.agent import Agent, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus
from models.model import App
from repositories.app_quota_repository import lock_tenant_app_quota
from services.app.console_gateway import AppLifecycleGateway
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from tests.helpers.unit.model_factories import make_app


@pytest.mark.parametrize("upgrade", [True, False])
def test_deletion_reads_the_target_after_a_concurrent_plan_change(
    db_session_with_containers: Session, monkeypatch: pytest.MonkeyPatch, upgrade: bool
) -> None:
    engine = db_session_with_containers.get_bind()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    gateway = AppLifecycleGateway(
        session_factory=sessions,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
    )
    tenant = Tenant(name="Workspace")
    context = RequestContext("delete", None, str(uuid4()), tenant.id)
    target = make_app(
        app_id=str(uuid4()), tenant_id=tenant.id, status=AppStatus.DISABLED if upgrade else AppStatus.NORMAL
    )
    candidate = Agent(
        tenant_id=tenant.id,
        name="Next",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.DISABLED,
    )
    with sessions.begin() as session:
        session.add_all([tenant, target, candidate, make_app(app_id=str(uuid4()), tenant_id=tenant.id)])

    monkeypatch.setattr(FeatureService, "has_app_subscription_limits", lambda: True)
    waiting = Event()

    def observe_lock(_conn: object, _cursor: object, sql: str, *_args: object) -> None:
        if "FROM tenants" in sql and "FOR UPDATE" in sql:
            waiting.set()

    event.listen(engine, "before_cursor_execute", observe_lock)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with sessions.begin() as billing:
                lock_tenant_app_quota(billing, tenant_id=tenant.id)
                billing.get_one(App, target.id).status = AppStatus.NORMAL if upgrade else AppStatus.DISABLED
                billing.flush()
                waiting.clear()
                pending = pool.submit(gateway.delete, context, target.id)
                assert waiting.wait(timeout=10)
            assert pending.result(timeout=10).app.id == target.id
    finally:
        event.remove(engine, "before_cursor_execute", observe_lock)
    with sessions() as session:
        assert session.get(App, target.id) is None
        assert session.get_one(Agent, candidate.id).status == (AgentStatus.ACTIVE if upgrade else AgentStatus.DISABLED)
