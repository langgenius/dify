"""Builder's fresh admission remains available in generation worker threads."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import get_ident

import pytest
from flask import Flask, current_app, has_app_context
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.dify_builder.models import Actor
from core.model_manager import ModelInstance
from extensions.application_services import dify_builder_cognition_policy as composition
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from models.account import Tenant, TenantAccountJoin, TenantAccountRole
from models.dify_builder_cognition_policy import DifyBuilderCognitionPolicy
from services.dify_builder.application.cognition_policy import (
    CognitionModel,
    CognitionPolicy,
    CognitionPolicyDeniedError,
    CognitionPolicySource,
)
from services.dify_builder.cognition_model_gateway import PolicyModelInstance
from services.dify_builder.repository import SqlDifyBuilderRepository
from services.workflow_generation.runner import WorkflowGenerator
from tests.helpers.unit.core.model_fixtures import make_model_instance
from tests.unit_tests.services.dify_builder.test_cognition_policy import MODEL, Models, Policies


@pytest.mark.parametrize("provider_fails", [False, True])
def test_threaded_generation_rechecks_current_policy_without_losing_application_context(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    provider_fails: bool,
) -> None:
    app = Flask(__name__)
    policies = Policies()
    policies.policy = CognitionPolicy(True, (MODEL,), MODEL.id, (), 1, CognitionPolicySource.EXPLICIT)
    native = make_model_instance(provider=MODEL.provider, model=MODEL.name)
    calls: list[tuple[int, dict[str, object], bool]] = []

    class Native(Models):
        def resolve(self, _actor: Actor, _model: CognitionModel) -> ModelInstance:
            return native

    def feature(_actor: Actor | None) -> None:
        assert current_app.name == app.name

    def invoke(**kwargs: object) -> LLMResult:
        calls.append((get_ident(), kwargs, has_app_context()))
        if provider_fails:
            raise RuntimeError("unknown request outcome")
        return LLMResult(model=MODEL.name, message=AssistantPromptMessage(content="ok"), usage=LLMUsage.empty_usage())

    monkeypatch.setattr(composition, "_require_feature", feature)
    monkeypatch.setattr(composition, "SqlDifyBuilderRepository", lambda _sessions: policies)
    monkeypatch.setattr(composition, "NativeCognitionModels", lambda _credentials: Native())
    monkeypatch.setattr(native.model_type_instance, "invoke", invoke)
    from services.dify_builder import wiring

    monkeypatch.setattr(wiring, "_authorize_app", lambda *_args: feature(None))

    def complete(model: PolicyModelInstance) -> LLMResult:
        return WorkflowGenerator._invoke_with_retry(
            model_instance=model, prompt_messages=[], model_parameters={}, stage="Builder"
        )

    with app.app_context():
        parent_thread = get_ident()
        model = composition.guarded_cognition_model(
            "tenant", None, account_id="member", app_id="app", session_maker=sqlite_session_factory
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            if provider_fails:
                with pytest.raises(CognitionPolicyDeniedError, match="model_invocation_failed"):
                    pool.submit(complete, model).result()
                assert len(calls) == 1
            else:
                assert complete(model).message.content == "ok"
                assert pool.submit(complete, model).result().message.content == "ok"
                assert len(calls) == 2
                assert calls[0][0] == parent_thread
                assert calls[1][0] != parent_thread
                assert calls[1][1]["model_parameters"] == {"temperature": 0.2}
                # Native ModelInstance's provider dispatch itself works without
                # Flask; fresh policy admission is the thread-context consumer.
                assert calls[1][2] is False
                policies.policy = replace(policies.policy, enabled=False, revision=2)
                with pytest.raises(CognitionPolicyDeniedError, match="builder_disabled"):
                    pool.submit(complete, model).result()
                assert len(calls) == 2


def _seed_disabled_policy(sessions: sessionmaker[Session], actor: Actor) -> None:
    with sessions() as session, session.begin():
        tenant = Tenant(name="builder-tenant")
        tenant.id = actor.tenant_id
        session.add(tenant)
        session.add(
            TenantAccountJoin(
                tenant_id=actor.tenant_id,
                account_id=actor.account_id,
                role=TenantAccountRole.ADMIN,
            )
        )
    disabled_policy = CognitionPolicy(
        enabled=False,
        models=(),
        default_model_id=None,
        fallback_model_ids=(),
        revision=0,
        source=CognitionPolicySource.EXPLICIT,
    )
    SqlDifyBuilderRepository(sessions).put_policy(actor, disabled_policy, expected_revision=0)


def test_build_cognition_policy_service_uses_configured_session_factory(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    actor = Actor(
        tenant_id="11111111-1111-1111-1111-111111111111",
        account_id="22222222-2222-2222-2222-222222222222",
    )
    _seed_disabled_policy(sqlite_session_factory, actor)

    service = composition.build_cognition_policy_service()

    with pytest.raises(CognitionPolicyDeniedError, match="builder_disabled"):
        service.select(actor, None)


def test_build_cognition_policy_service_uses_injected_session_maker() -> None:
    actor = Actor(
        tenant_id="33333333-3333-3333-3333-333333333333",
        account_id="44444444-4444-4444-4444-444444444444",
    )
    engine = create_engine("sqlite://")
    try:
        for table in (Tenant.__table__, TenantAccountJoin.__table__, DifyBuilderCognitionPolicy.__table__):
            assert isinstance(table, Table)
            table.create(engine)
        injected_sessions = sessionmaker(bind=engine, expire_on_commit=False)
        _seed_disabled_policy(injected_sessions, actor)

        service = composition.build_cognition_policy_service(session_maker=injected_sessions)

        with pytest.raises(CognitionPolicyDeniedError, match="builder_disabled"):
            service.select(actor, None)
    finally:
        engine.dispose()
