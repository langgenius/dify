"""Real model-resolution failures and deterministic suggested-question transformations.

Successful model invocation requires a configured plugin/model backend. These
unit tests do not replace that backend or claim to cover successful LLM calls.
"""

from collections.abc import Callable, Iterator
from unittest.mock import create_autospec
from uuid import uuid4

import httpx
import pytest
from dify_trace_sdk.events import SuggestedQuestionsGenerated, TraceEvent
from flask import Flask, current_app
from sqlalchemy import Connection, Engine, event, select
from sqlalchemy.exc import IntegrityError, PendingRollbackError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker
from yarl import URL

import core.plugin.impl.base as plugin_base
import core.plugin.impl.model_runtime as model_runtime_module
from core.llm_generator.llm_generator import _normalize_completion_params
from core.memory.token_buffer_memory import HistoryPrompt, PreparedHistory
from core.model_context import get_credit_usage_metadata
from core.model_manager import ModelInstance, ModelManager
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError
from core.plugin.impl.base import _get_plugin_daemon_request_timeout
from extensions.ext_database import db
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, ImagePromptMessageContent
from graphon.model_runtime.entities.model_entities import ModelType, ParameterRule, ParameterType
from models.provider import Provider, TenantDefaultModel
from repositories.app.tracing_config_repository import SQLAlchemyAppTracingConfigRepository
from services.entities.message_entities import MessageEndUser
from services.message_suggested_questions_generator import (
    PreparedSuggestedQuestionsModel,
    SuggestedQuestionsGenerator,
    _default_suggested_questions_model_parameters,
)
from services.message_suggested_questions_service import SuggestedQuestionsContext
from services.tracing.scopes import TraceScopes
from tests.helpers.unit.core.model_fixtures import make_model_config, make_model_instance
from tests.helpers.unit.model_factories import make_app
from tests.helpers.unit.services.tracing_ports import untraced_scopes


@pytest.fixture
def invalid_provider_tenant(
    _empty_model_provider_daemon: None,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[str]:
    tenant_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(Provider(tenant_id=tenant_id, provider_name="invalid/provider", is_valid=True))
        session.add(
            TenantDefaultModel(
                tenant_id=tenant_id,
                provider_name="invalid/provider",
                model_name="invalid-model",
                model_type=ModelType.LLM,
            )
        )
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = str(sqlite_engine.url)
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}
    db.init_app(app)
    with app.app_context():
        yield tenant_id
        db.session.remove()
        db.engine.dispose()


def _context(tenant_id: str, *, app_id: str | None = None) -> SuggestedQuestionsContext:
    return SuggestedQuestionsContext(
        app_id=app_id or str(uuid4()),
        tenant_id=tenant_id,
        app_mode="chat",
        message_id=str(uuid4()),
        conversation_id=str(uuid4()),
        actor=MessageEndUser(end_user_id=str(uuid4())),
        invoke_from="service-api",
        config={"enabled": True},
    )


def test_prepare_preserves_caller_transaction_when_stored_provider_is_invalid(
    invalid_provider_tenant: str, caplog: pytest.LogCaptureFixture
) -> None:
    context = _context(invalid_provider_tenant)
    caller = db.session()
    provider = caller.scalars(select(Provider).where(Provider.tenant_id == invalid_provider_tenant)).one()
    provider.quota_limit = 27
    with SuggestedQuestionsGenerator(trace_scopes=untraced_scopes()).prepare(
        context=context, instruction_prompt=None, model_config=None
    ) as generate:
        assert generate is None
        assert db.session() is not caller
    assert db.session() is caller
    assert caller.in_transaction()
    assert provider in caller.dirty
    assert provider.quota_limit == 27
    assert "invalid/provider" in caplog.text


@pytest.mark.parametrize(
    "model_config",
    [None, {}, {"provider": "invalid/provider", "name": "model", "completion_params": {"temperature": 0.2}}],
)
def test_model_selection_returns_none_for_invalid_stored_provider(
    invalid_provider_tenant: str, model_config: object, caplog: pytest.LogCaptureFixture
) -> None:
    metadata = get_credit_usage_metadata()
    assert SuggestedQuestionsGenerator._prepare_model(invalid_provider_tenant, model_config=model_config) is None
    assert "invalid/provider" in caplog.text
    assert get_credit_usage_metadata() == metadata


def test_invocation_failure_returns_empty_questions_and_restores_request_context(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Use a real, uninitialized cache client, so no shared Redis mock participates.
    # The real runtime then rejects the malformed provider ID before transport I/O.
    monkeypatch.setattr(model_runtime_module, "redis_client", RedisClientWrapper())
    model = make_model_instance(provider="invalid/provider", model="unavailable")
    prepared = PreparedSuggestedQuestionsModel(model_instance=model, completion_params={"temperature": 0.2})
    metadata = get_credit_usage_metadata()
    timeout = _get_plugin_daemon_request_timeout()

    assert SuggestedQuestionsGenerator._invoke(prepared, "Human: hello\nAssistant: world") == []

    assert "invalid/provider" in caplog.text
    assert get_credit_usage_metadata() == metadata
    assert _get_plugin_daemon_request_timeout() == timeout


def test_default_parameters_survive_real_schema_lookup_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(model_runtime_module, "redis_client", RedisClientWrapper())
    model = make_model_instance(provider="invalid/provider", model="unavailable")

    assert _default_suggested_questions_model_parameters(model) == {"max_tokens": 256, "temperature": 0.0}
    assert "invalid/provider" in caplog.text


def test_token_transport_failure_propagates_before_best_effort_generation(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_overrides(PLUGIN_BASED_TOKEN_COUNTING_ENABLED=True)
    # HTTPX rejects an unsupported configured scheme itself, without a network
    # request or a replaced transport. The real plugin client wraps that error.
    monkeypatch.setattr(plugin_base, "plugin_daemon_inner_api_baseurl", URL("unsupported://plugin-daemon"))
    history = PreparedHistory(
        prompts=(
            HistoryPrompt(
                text="How does this work?",
                is_user_message=True,
                files=(),
                tenant_id=str(uuid4()),
                image_detail=ImagePromptMessageContent.DETAIL.HIGH,
            ),
        )
    )
    context = _context(str(uuid4()))
    metadata = get_credit_usage_metadata()
    timeout = _get_plugin_daemon_request_timeout()
    with pytest.raises(PluginDaemonInnerError) as failure:
        SuggestedQuestionsGenerator(trace_scopes=untraced_scopes()).generate(
            history,
            history_model=make_model_instance(provider="langgenius/openai/openai", model="history-model"),
            context=context,
            instruction_prompt=None,
            model_config=None,
        )
    assert isinstance(failure.value.__context__, httpx.UnsupportedProtocol)
    assert get_credit_usage_metadata() == metadata
    assert _get_plugin_daemon_request_timeout() == timeout


@pytest.mark.parametrize("limit", [0, -1, -0.5])
def test_non_positive_token_limits_are_removed_without_mutating_configuration(limit: int | float) -> None:
    configured: dict[str, object] = {
        "temperature": 0.2,
        "max_tokens": limit,
        "max_output_tokens": limit,
        "stop": ["END"],
    }
    parameters, stop = _normalize_completion_params(configured)
    assert parameters == {"temperature": 0.2}
    assert stop == ["END"]
    assert configured == {"temperature": 0.2, "max_tokens": limit, "max_output_tokens": limit, "stop": ["END"]}


def test_configured_parameters_keep_positive_limits() -> None:
    assert _normalize_completion_params({"max_tokens": 512, "max_output_tokens": 1024}) == (
        {"max_tokens": 512, "max_output_tokens": 1024},
        [],
    )


class _SuggestedQuestionsModelManager:
    def __init__(
        self,
        *,
        configured: ModelInstance | None,
        default: ModelInstance,
    ) -> None:
        self.configured = configured
        self.default = default
        self.configured_calls: list[tuple[str, ModelType, str, str]] = []
        self.default_calls: list[tuple[str, ModelType]] = []

    def get_model_instance(
        self,
        *,
        tenant_id: str,
        model_type: ModelType,
        provider: str,
        model: str,
    ) -> ModelInstance:
        self.configured_calls.append((tenant_id, model_type, provider, model))
        if self.configured is None:
            raise ValueError("configured model is unavailable")
        return self.configured

    def get_default_model_instance(self, *, tenant_id: str, model_type: ModelType) -> ModelInstance:
        self.default_calls.append((tenant_id, model_type))
        return self.default


def _suggested_questions_result(content: str) -> LLMResult:
    return LLMResult(
        model="test-model",
        message=AssistantPromptMessage(content=content),
        usage=LLMUsage.empty_usage(),
    )


def test_configured_model_is_resolved_once_before_successful_invocation(monkeypatch: pytest.MonkeyPatch) -> None:
    configured = make_model_instance(provider="openai", model="custom-model")
    default = make_model_instance(provider="openai", model="default-model")
    manager = _SuggestedQuestionsModelManager(configured=configured, default=default)

    def resolve_manager(_cls: type[ModelManager], tenant_id: str) -> _SuggestedQuestionsModelManager:
        assert tenant_id == "tenant-id"
        return manager

    monkeypatch.setattr(ModelManager, "for_tenant", classmethod(resolve_manager))
    invocation = create_autospec(
        configured.invoke_llm,
        return_value=_suggested_questions_result('["Next question?"]'),
    )
    monkeypatch.setattr(configured, "invoke_llm", invocation)

    prepared = SuggestedQuestionsGenerator._prepare_model(
        "tenant-id",
        model_config={
            "provider": "openai",
            "name": "custom-model",
            "completion_params": {"temperature": 0.2, "stop": ["END"], "max_tokens": 0},
        },
    )

    assert prepared is not None
    assert prepared.model_instance is configured
    assert prepared.completion_params == {"temperature": 0.2, "stop": ["END"], "max_tokens": 0}
    assert manager.configured_calls == [("tenant-id", ModelType.LLM, "openai", "custom-model")]
    assert manager.default_calls == []

    def unexpected_model_lookup(_cls: type[ModelManager], tenant_id: str) -> ModelManager:
        raise AssertionError(f"unexpected model lookup for {tenant_id}")

    monkeypatch.setattr(ModelManager, "for_tenant", classmethod(unexpected_model_lookup))

    result = SuggestedQuestionsGenerator._invoke(
        prepared,
        "Human: hello\nAssistant: world",
        instruction_prompt="Ask a follow-up",
    )

    assert result == ["Next question?"]
    invocation_kwargs = invocation.call_args.kwargs
    assert invocation_kwargs["model_parameters"] == {"temperature": 0.2}
    assert invocation_kwargs["stop"] == ["END"]
    assert invocation_kwargs["stream"] is False
    assert "Human: hello\nAssistant: world" in invocation_kwargs["prompt_messages"][0].content
    assert "Ask a follow-up" in invocation_kwargs["prompt_messages"][0].content


def test_unavailable_configured_model_falls_back_to_default_tuning(monkeypatch: pytest.MonkeyPatch) -> None:
    default = make_model_instance(provider="openai", model="default-model")
    manager = _SuggestedQuestionsModelManager(configured=None, default=default)

    def resolve_manager(_cls: type[ModelManager], tenant_id: str) -> _SuggestedQuestionsModelManager:
        assert tenant_id == "tenant-id"
        return manager

    monkeypatch.setattr(ModelManager, "for_tenant", classmethod(resolve_manager))

    prepared = SuggestedQuestionsGenerator._prepare_model(
        "tenant-id",
        model_config={
            "provider": "missing/provider",
            "name": "missing-model",
            "completion_params": {"temperature": 0.9},
        },
    )

    assert prepared == PreparedSuggestedQuestionsModel(model_instance=default, completion_params=None)
    assert manager.configured_calls == [("tenant-id", ModelType.LLM, "missing/provider", "missing-model")]
    assert manager.default_calls == [("tenant-id", ModelType.LLM)]


@pytest.mark.parametrize(
    ("parameter_rules", "expected_extra"),
    [
        (
            [
                ParameterRule(
                    name="thinking",
                    label=I18nObject(en_US="Thinking"),
                    type=ParameterType.BOOLEAN,
                )
            ],
            {"thinking": False},
        ),
        (
            [
                ParameterRule(
                    name="thinking",
                    label=I18nObject(en_US="Thinking"),
                    type=ParameterType.STRING,
                    options=["enabled", "disabled"],
                )
            ],
            {"thinking": "disabled"},
        ),
        (
            [
                ParameterRule(
                    name="reasoning_effort",
                    label=I18nObject(en_US="Reasoning effort"),
                    type=ParameterType.STRING,
                    options=["minimal", "low", "medium", "high"],
                )
            ],
            {"reasoning_effort": "minimal"},
        ),
    ],
)
def test_default_parameters_disable_expensive_reasoning(
    monkeypatch: pytest.MonkeyPatch,
    parameter_rules: list[ParameterRule],
    expected_extra: dict[str, object],
) -> None:
    model = make_model_instance(provider="openai", model="default-model")
    schema = make_model_config(provider="openai", model="default-model", mode="chat").model_schema.model_copy(
        update={"parameter_rules": parameter_rules}
    )
    monkeypatch.setattr(model, "get_model_schema", lambda: schema)

    assert _default_suggested_questions_model_parameters(model) == {
        "max_tokens": 256,
        "temperature": 0.0,
        **expected_extra,
    }


class _TraceRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


@pytest.mark.parametrize(
    ("tracing", "traced"),
    [
        ("invalid trace JSON", False),
        ('{"enabled":{"invalid":"type"}}', False),
        ('{"enabled":true,"tracing_provider":"langfuse"}', True),
    ],
    ids=["unparsable", "invalid-policy", "enabled"],
)
def test_tracing_reads_its_policy_in_its_own_session_and_never_fails_generation(
    invalid_provider_tenant: str,
    sqlite_session_factory: sessionmaker[Session],
    tracing: str,
    traced: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app_record = make_app(app_id=str(uuid4()), tenant_id=invalid_provider_tenant)
    app_record.tracing = tracing
    with sqlite_session_factory.begin() as session:
        session.add(app_record)
    context = _context(invalid_provider_tenant, app_id=app_record.id)
    caller = db.session()
    provider = caller.scalars(select(Provider).where(Provider.tenant_id == invalid_provider_tenant)).one()
    provider.quota_limit = 27
    transaction = caller.get_transaction()
    sessions: list[Session] = []

    def record_session(session: Session, _transaction: SessionTransaction, _connection: Connection) -> None:
        sessions.append(session)

    factory = db.session.session_factory
    recorder = _TraceRecorder()
    generator = SuggestedQuestionsGenerator(
        trace_scopes=TraceScopes(
            emitter=recorder,
            policies=SQLAlchemyAppTracingConfigRepository(session_factory=sqlite_session_factory),
            enterprise_enabled=lambda: False,
        )
    )
    event.listen(factory, "after_begin", record_session)
    event.listen(sqlite_session_factory, "after_begin", record_session)
    try:
        # Empty detached history needs no token-counting call. The real failed
        # model lookup returns [], then the trace scope reads the stored policy.
        with current_app.app_context():
            questions = generator.generate(
                PreparedHistory(prompts=()),
                history_model=make_model_instance(provider="invalid/provider", model="unused"),
                context=context,
                instruction_prompt=None,
                model_config=None,
            )
    finally:
        event.remove(factory, "after_begin", record_session)
        event.remove(sqlite_session_factory, "after_begin", record_session)

    assert questions == []
    if traced:
        (trace_event,) = recorder.events
        assert (trace_event.tenant_id, trace_event.app_id) == (invalid_provider_tenant, app_record.id)
        assert isinstance(trace_event.payload, SuggestedQuestionsGenerated)
        assert (trace_event.payload.message_id, trace_event.payload.questions) == (context.message_id, [])
        assert trace_event.payload.started_at <= trace_event.payload.ended_at
    else:
        assert recorder.events == []
    assert "invalid/provider" in caplog.text
    assert len(sessions) == 2
    assert sessions[0] is not sessions[1]
    assert all(not session.in_transaction() and not session.identity_map for session in sessions)
    assert db.session() is caller
    assert caller.get_transaction() is transaction
    assert provider in caller.dirty
    assert provider.quota_limit == 27
    with sqlite_session_factory() as session:
        persisted = session.get(Provider, provider.id)
        assert persisted is not None
        assert persisted.quota_limit is None


def test_prepare_isolates_a_caller_transaction_failed_by_a_real_constraint(
    invalid_provider_tenant: str, caplog: pytest.LogCaptureFixture
) -> None:
    context = _context(invalid_provider_tenant)
    caller = db.session()
    provider_id = caller.scalars(select(Provider.id).where(Provider.tenant_id == invalid_provider_tenant)).one()
    duplicate = Provider(tenant_id=invalid_provider_tenant, provider_name="duplicate", is_valid=True)
    duplicate.id = provider_id
    caller.add(duplicate)
    with pytest.raises(IntegrityError):
        caller.flush()
    failed_transaction = caller.get_transaction()
    assert failed_transaction is not None
    assert not caller.is_active

    with SuggestedQuestionsGenerator(trace_scopes=untraced_scopes()).prepare(
        context=context, instruction_prompt=None, model_config=None
    ) as generate:
        assert generate is None

    # Model resolution used an independent usable session. It must neither
    # inherit the caller's failed transaction nor roll that transaction back.
    assert "invalid/provider" in caplog.text
    assert db.session() is caller
    assert caller.get_transaction() is failed_transaction
    assert not caller.is_active
    with pytest.raises(PendingRollbackError):
        caller.scalar(select(Provider.id))
    caller.rollback()
    assert caller.scalar(select(Provider.id).where(Provider.id == provider_id)) == provider_id


def test_direct_generate_preserves_caller_flask_session(
    invalid_provider_tenant: str,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app_record = make_app(app_id=str(uuid4()), tenant_id=invalid_provider_tenant)
    with sqlite_session_factory.begin() as session:
        session.add(app_record)

    context = _context(invalid_provider_tenant, app_id=app_record.id)
    caller = db.session()
    provider = caller.scalars(select(Provider).where(Provider.tenant_id == invalid_provider_tenant)).one()
    provider.quota_limit = 42
    transaction = caller.get_transaction()
    flask_sessions: list[Session] = []

    def record_flask_session(session: Session, _transaction: SessionTransaction, _connection: Connection) -> None:
        flask_sessions.append(session)

    factory = db.session.session_factory
    generator = SuggestedQuestionsGenerator(
        trace_scopes=TraceScopes(
            emitter=_TraceRecorder(),
            policies=SQLAlchemyAppTracingConfigRepository(session_factory=sqlite_session_factory),
            enterprise_enabled=lambda: False,
        )
    )
    event.listen(factory, "after_begin", record_flask_session)
    try:
        questions = generator.generate(
            PreparedHistory(prompts=()),
            history_model=make_model_instance(provider="invalid/provider", model="unused"),
            context=context,
            instruction_prompt=None,
            model_config=None,
        )
    finally:
        event.remove(factory, "after_begin", record_flask_session)

    assert questions == []
    assert flask_sessions == []
    assert db.session() is caller
    assert caller.get_transaction() is transaction
    assert caller.in_transaction()
    assert provider in caller.dirty
    assert provider.quota_limit == 42
