import json
import logging
import threading
import uuid
from collections import defaultdict, deque
from collections.abc import Callable, Generator, Mapping, Sequence
from datetime import timedelta
from typing import Any, override
from unittest.mock import MagicMock, create_autospec

import pytest
from flask import Flask
from pytest_mock import MockerFixture
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import services.app_generate_service as ags_module
from core.app.apps.message_based_app_generator import MessageBasedAppGenerator
from core.app.apps.message_generator import MessageGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.features.rate_limiting import rate_limit as rate_limit_module
from core.app.features.rate_limiting.rate_limit import RateLimit, RateLimitGenerator
from core.errors.error import AppInvokeQuotaExceededError
from core.logging.context import LoggingContext, get_logging_context, set_identity_context, task_logging_context
from core.logging.filters import TraceContextFilter
from enums import CloudPlan, DeploymentEdition, QuotaType
from extensions.ext_database import db
from libs.broadcast_channel.redis.pubsub_channel import BroadcastChannel
from libs.broadcast_channel.redis.streams_channel import StreamsBroadcastChannel
from models.account import Account
from models.enums import AppStatus
from models.model import App, AppMode
from models.workflow import Workflow, WorkflowType
from services.app_definition_query_service import ServiceApiEndUserAuthError
from services.app_generate_service import AppGenerateService
from services.errors.app import (
    PinnedWorkflowVersionNotAllowedError,
    TriggerWorkflowServiceModeUnavailableError,
    WorkflowIdFormatError,
    WorkflowNotFoundError,
    WorkflowNotPublishedError,
)
from services.feature_service import FeatureService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.quota_service import QuotaService
from tasks.app_generate.workflow_execute_task import AppExecutionParams
from tests.helpers.unit.config_override import apply_config_overrides

"""
Comprehensive unit tests for services.app_generate_service.AppGenerateService.

Covers:
  - _build_streaming_task_on_subscribe  (streams / pubsub / exception / idempotency)
  - generate                           (COMPLETION / AGENT_CHAT / CHAT / ADVANCED_CHAT / WORKFLOW / invalid mode,
                                         streaming & blocking, billing, quota-refund-on-error, rate_limit.exit)
  - _get_max_active_requests            (all limit combos)
  - generate_single_iteration           (ADVANCED_CHAT / WORKFLOW / invalid mode)
  - generate_single_loop                (ADVANCED_CHAT / WORKFLOW / invalid mode)
  - generate_more_like_this
  - _get_workflow                       (debugger / non-debugger / specific id / invalid format / not found)
"""


# ---------------------------------------------------------------------------
# Helpers / Fakes
# ---------------------------------------------------------------------------
# What a run job passes for a streamed graph run: the run id it chose and its wait as the stream's idle timeout.
CHOSEN_RUN: dict[str, Any] = {"streamed_run_id": "chosen-run", "stream_idle_timeout": 7}


def _assert_run_id_and_idle_timeout(
    new_spy: MagicMock, retrieve_spy: MagicMock, mode: AppMode, run_id: str, given: Mapping[str, Any]
) -> None:
    """Without the run job's arguments the calls are the ones made before them: a fresh uuid4 for the run and core's
    own idle timeout. With them, the run takes the chosen id and the stream the given idle timeout."""
    chosen = new_spy.call_args.kwargs["workflow_run_id"]
    retrieved = retrieve_spy.call_args
    if not given:
        assert uuid.UUID(chosen).version == 4
        assert retrieved.args == (mode, run_id)
        assert set(retrieved.kwargs) == {"on_subscribe"}
        return
    assert chosen == given["streamed_run_id"]
    assert retrieved.kwargs["idle_timeout"] == given["stream_idle_timeout"]


class _DummyRateLimit:
    """Minimal stand-in for RateLimit that never touches Redis.

    Unlike the real RateLimit, it has no per-client singleton logic, so each
    call constructs a fresh instance.
    """

    def __init__(self, client_id: str, max_active_requests: int) -> None:
        self.client_id = client_id
        self.max_active_requests = max_active_requests
        self._exited: list[str] = []

    @staticmethod
    def gen_request_key() -> str:
        return "dummy-request-id"

    def enter(self, request_id: str | None = None) -> str:
        return request_id or "dummy-request-id"

    def exit(self, request_id: str) -> None:
        self._exited.append(request_id)

    def generate[G](self, generator: G, request_id: str) -> G:
        return generator


def _make_app(mode: AppMode | str, *, max_active_requests: int = 0) -> App:
    app = App(
        id="app-id",
        tenant_id="tenant-id",
        name="App",
        description="",
        # "invalid-mode" is deliberately passed through to exercise the error path.
        mode=AppMode.CHAT if isinstance(mode, str) and mode == "invalid-mode" else mode,  # pyrefly: ignore[bad-argument-type]
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
        api_rpm=0,
        api_rph=0,
        max_active_requests=max_active_requests,
    )
    if mode == "invalid-mode":
        app.mode = mode  # type: ignore[assignment]
    return app


def _make_user() -> Account:
    user = Account(name="User", email="user@example.com")
    user.id = "user-id"
    return user


class _RealSessionTest:
    @pytest.fixture(autouse=True)
    def _bind_unbound_session(self, unbound_session: Session) -> None:
        self.session = unbound_session
        self.knowledge_retrieval = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)


def _make_workflow(
    *,
    workflow_id: str = "workflow-id",
    created_by: str = "owner-id",
    node_types: tuple[str, ...] = (),
) -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id="tenant-id",
        app_id="app-id",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(
            {
                "nodes": [
                    {"id": f"node-{index}", "data": {"type": node_type}} for index, node_type in enumerate(node_types)
                ],
                "edges": [],
            }
        ),
        _features={},
        created_by=created_by,
        _environment_variables=[],
        _conversation_variables=[],
    )


@pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
@pytest.mark.parametrize("selection", ["historical", "republished"])
def test_selected_workflow_rechecks_service_api_personal_auth(
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    mode: AppMode,
    selection: str,
) -> None:
    monkeypatch.setitem(db._app_engines, app, {None: sqlite_engine})
    app_model = _make_app(mode)
    safe_workflow = _make_workflow(workflow_id=str(uuid.uuid4()))
    safe_workflow.version = "safe"
    safe_workflow.features = "{}"
    protected_workflow = _make_workflow(workflow_id=str(uuid.uuid4()))
    protected_workflow.version = "protected"
    protected_workflow.features = "{}"
    protected_workflow.graph = json.dumps(
        {"nodes": [{"id": "personal-tool", "data": {"type": "tool", "credential_source": "end_user"}}]}
    )
    app_model.workflow_id = safe_workflow.id
    sqlite_session.add_all([app_model, safe_workflow, protected_workflow])
    sqlite_session.commit()

    admitted_workflow = AppGenerateService._get_workflow(app_model, InvokeFrom.SERVICE_API, session=sqlite_session)
    assert admitted_workflow.id == safe_workflow.id
    if selection == "republished":
        app_model.workflow_id = protected_workflow.id
        sqlite_session.commit()

    with pytest.raises(ServiceApiEndUserAuthError, match="Service API end-user access is unavailable"):
        AppGenerateService._get_workflow(
            app_model,
            InvokeFrom.SERVICE_API,
            protected_workflow.id if selection == "historical" else None,
            session=sqlite_session,
        )

    for invoke_from in (InvokeFrom.WEB_APP, InvokeFrom.EXPLORE, InvokeFrom.DEBUGGER):
        selected = AppGenerateService._get_workflow(
            app_model, invoke_from, protected_workflow.id, session=sqlite_session
        )
        assert selected.id == protected_workflow.id


class _RateLimitRedis:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.hashes: dict[str, dict[str, bytes]] = {}

    def exists(self, key: str) -> bool:
        return key in self.values or key in self.hashes

    def setex(self, key: str, ttl: timedelta, value: int) -> None:
        self.values[key] = str(value).encode()

    def get(self, key: str) -> bytes:
        return self.values[key]

    def expire(self, key: str, ttl: timedelta) -> None:
        pass

    def hgetall(self, key: str) -> dict[str, bytes]:
        return self.hashes.get(key, {})

    def hlen(self, key: str) -> int:
        return len(self.hashes.get(key, {}))

    def hset(self, key: str, field: str, value: str) -> None:
        self.hashes.setdefault(key, {})[field] = value.encode()

    def hdel(self, key: str, *fields: str) -> None:
        for field in fields:
            self.hashes.get(key, {}).pop(field, None)


# ---------------------------------------------------------------------------
# _build_streaming_task_on_subscribe
# ---------------------------------------------------------------------------
class _FakeTimer:
    def __init__(self, interval: float, function: Callable[[], bool]) -> None:
        self.interval = interval
        self.function = function
        self.daemon = False
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True


def _unexpected_timer(interval: float, function: Callable[[], bool]) -> _FakeTimer:
    raise AssertionError("streams must not create a fallback timer")


class TestAppGenerateServiceCases:
    class TestBuildStreamingTaskOnSubscribe:
        def test_streams_starts_only_when_hook_is_invoked_without_creating_timer(
            self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")

            monkeypatch.setattr(ags_module.threading, "Timer", _unexpected_timer)
            called: list[int] = []

            on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(lambda: called.append(1))

            assert called == []
            on_subscribe()
            on_subscribe()
            assert called == [1]

        @pytest.mark.parametrize("channel_type", ["pubsub", "sharded"])
        def test_pubsub_transports_keep_subscribe_hook_and_fallback_timer(
            self,
            monkeypatch: pytest.MonkeyPatch,
            channel_type: str,
            config_overrides: Callable[..., None],
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE=channel_type)
            timers: list[_FakeTimer] = []

            def build_timer(interval: float, function: Callable[[], bool]) -> _FakeTimer:
                timer = _FakeTimer(interval, function)
                timers.append(timer)
                return timer

            monkeypatch.setattr(ags_module.threading, "Timer", build_timer)
            called: list[int] = []

            on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(lambda: called.append(1))

            assert called == []
            assert len(timers) == 1
            assert timers[0].interval == ags_module.SSE_TASK_START_FALLBACK_MS / 1000.0
            assert timers[0].started is True

            on_subscribe()

            assert called == [1]
            assert timers[0].cancelled is True

        def test_pubsub_fallback_starts_task_if_hook_is_never_invoked(
            self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="pubsub")
            timers: list[_FakeTimer] = []

            def build_timer(interval: float, function: Callable[[], bool]) -> _FakeTimer:
                timer = _FakeTimer(interval, function)
                timers.append(timer)
                return timer

            monkeypatch.setattr(ags_module.threading, "Timer", build_timer)
            called: list[int] = []
            on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(lambda: called.append(1))

            assert timers[0].function() is True
            on_subscribe()
            assert called == [1]

        def test_streams_retries_after_enqueue_failure(
            self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")
            monkeypatch.setattr(ags_module.threading, "Timer", _unexpected_timer)
            call_count = 0

            def _bad() -> None:
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    raise RuntimeError("boom")

            on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(_bad)
            on_subscribe()
            assert call_count == 1
            on_subscribe()
            assert call_count == 2

        @pytest.mark.parametrize("fallback_timer", [False, True])
        def test_delayed_enqueue_error_uses_originating_request_id(
            self,
            monkeypatch: pytest.MonkeyPatch,
            config_overrides: Callable[..., None],
            caplog: pytest.LogCaptureFixture,
            fallback_timer: bool,
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="pubsub" if fallback_timer else "streams")
            timers: list[_FakeTimer] = []

            def build_timer(interval: float, function: Callable[[], bool]) -> _FakeTimer:
                timer = _FakeTimer(interval, function)
                timers.append(timer)
                return timer

            def fail_enqueue() -> None:
                raise RuntimeError("enqueue failed")

            monkeypatch.setattr(ags_module.threading, "Timer", build_timer if fallback_timer else _unexpected_timer)
            with task_logging_context("originating-request", suppress_trace_correlation=True):
                subscribe = AppGenerateService._build_streaming_task_on_subscribe(fail_enqueue)

            record_filter = TraceContextFilter()
            caplog.handler.addFilter(record_filter)
            try:
                with caplog.at_level(logging.ERROR, logger=ags_module.__name__):
                    if fallback_timer:
                        assert timers[0].function() is False
                    else:
                        with task_logging_context("unrelated-request"):
                            set_identity_context(tenant_id="unrelated-tenant")
                            previous = get_logging_context()
                            subscribe()
                            assert get_logging_context() == previous
            finally:
                caplog.handler.removeFilter(record_filter)

            (record,) = caplog.records
            assert record.getMessage() == "Failed to enqueue streaming task"
            assert record.exc_info
            assert isinstance(record.exc_info[1], RuntimeError)
            assert vars(record)["_dify_logging_context"] == LoggingContext(request_id="originating-request")
            assert get_logging_context() == LoggingContext()

        def test_concurrent_subscribe_only_starts_once(
            self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")
            monkeypatch.setattr(ags_module.threading, "Timer", _unexpected_timer)
            call_count = 0

            def _inc() -> None:
                nonlocal call_count
                call_count += 1

            cb = AppGenerateService._build_streaming_task_on_subscribe(_inc)
            threads = [threading.Thread(target=cb) for _ in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            assert call_count == 1

    # ---------------------------------------------------------------------------
    # _get_max_active_requests
    # ---------------------------------------------------------------------------
    class TestGetMaxActiveRequests:
        def test_both_zero_returns_zero(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(APP_MAX_ACTIVE_REQUESTS=0, APP_DEFAULT_ACTIVE_REQUESTS=0)
            app = _make_app(AppMode.CHAT, max_active_requests=0)
            assert AppGenerateService._get_max_active_requests(app) == 0

        def test_app_limit_only(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(APP_MAX_ACTIVE_REQUESTS=0, APP_DEFAULT_ACTIVE_REQUESTS=0)
            app = _make_app(AppMode.CHAT, max_active_requests=5)
            assert AppGenerateService._get_max_active_requests(app) == 5

        def test_config_limit_only(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(APP_MAX_ACTIVE_REQUESTS=10, APP_DEFAULT_ACTIVE_REQUESTS=0)
            app = _make_app(AppMode.CHAT, max_active_requests=0)
            assert AppGenerateService._get_max_active_requests(app) == 10

        def test_both_non_zero_returns_min(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(APP_MAX_ACTIVE_REQUESTS=20, APP_DEFAULT_ACTIVE_REQUESTS=0)
            app = _make_app(AppMode.CHAT, max_active_requests=5)
            assert AppGenerateService._get_max_active_requests(app) == 5

        def test_default_active_requests_used_when_app_has_none(self, config_overrides: Callable[..., None]) -> None:
            config_overrides(APP_MAX_ACTIVE_REQUESTS=0, APP_DEFAULT_ACTIVE_REQUESTS=15)
            app = _make_app(AppMode.CHAT, max_active_requests=0)
            assert AppGenerateService._get_max_active_requests(app) == 15

    # ---------------------------------------------------------------------------
    # generate – every AppMode branch
    # ---------------------------------------------------------------------------
    class TestGenerate(_RealSessionTest):
        """Tests for AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate covering each mode."""

        @pytest.fixture(autouse=True)
        def _common(self, mocker: MockerFixture, config_overrides: Callable[..., None]) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
            mocker.patch("services.app_generate_service.RateLimit", _DummyRateLimit)

        # -- COMPLETION ---------------------------------------------------------
        def test_completion_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.__init__",
                return_value=None,
            )
            gen_spy = mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                return_value={"result": "ok"},
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.COMPLETION),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=self.session,
            )
            assert result == {"result": "ok"}
            gen_spy.assert_called_once()
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        # -- AGENT_CHAT via mode ------------------------------------------------
        def test_agent_chat_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.AgentChatAppGenerator.__init__",
                return_value=None,
            )
            gen_spy = mocker.patch(
                "services.app_generate_service.AgentChatAppGenerator.generate",
                return_value={"result": "agent"},
            )
            mocker.patch(
                "services.app_generate_service.AgentChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.AGENT_CHAT),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=self.session,
            )
            assert result == {"result": "agent"}
            gen_spy.assert_called_once()
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        # -- AGENT_CHAT via is_agent flag (non-AGENT_CHAT mode) -----------------
        def test_agent_via_is_agent_flag(self, mocker: MockerFixture) -> None:
            gen_spy = mocker.patch(
                "services.app_generate_service.AgentChatAppGenerator.generate",
                return_value={"result": "agent-via-flag"},
            )
            mocker.patch(
                "services.app_generate_service.AgentChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            app = _make_app(AppMode.CHAT)
            is_agent = mocker.patch.object(App, "is_agent_with_session", return_value=True)
            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=app,
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=session,
            )
            assert result == {"result": "agent-via-flag"}
            gen_spy.assert_called_once()
            is_agent.assert_called_once_with(session=session)

        # -- AGENT --------------------------------------------------------------
        def test_agent_mode_passes_session(self, mocker: MockerFixture) -> None:
            gen_spy = mocker.patch(
                "services.app_generate_service.AgentAppGenerator.generate",
                return_value={"result": "agent"},
            )
            mocker.patch(
                "services.app_generate_service.AgentAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            session = self.session

            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.AGENT),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=True,
                session=session,
            )

            assert result == {"result": "agent"}
            assert gen_spy.call_args.kwargs["session"] is session

        # -- CHAT ---------------------------------------------------------------
        def test_chat_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.ChatAppGenerator.__init__",
                return_value=None,
            )
            gen_spy = mocker.patch(
                "services.app_generate_service.ChatAppGenerator.generate",
                return_value={"result": "chat"},
            )
            mocker.patch(
                "services.app_generate_service.ChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            app = _make_app(AppMode.CHAT)
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=app,
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=self.session,
            )
            assert result == {"result": "chat"}
            gen_spy.assert_called_once()
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        # -- ADVANCED_CHAT blocking ---------------------------------------------
        def test_advanced_chat_blocking(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)

            retrieve_spy = mocker.patch("services.app_generate_service.AdvancedChatAppGenerator.retrieve_events")
            gen_spy = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.generate",
                return_value={"result": "advanced-blocking"},
            )
            mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.ADVANCED_CHAT),
                user=_make_user(),
                args={"workflow_id": None, "query": "hi", "inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=session,
            )
            assert result == {"result": "advanced-blocking"}
            call_kwargs = gen_spy.call_args.kwargs
            assert call_kwargs.get("streaming") is False
            assert call_kwargs["session"] is session
            retrieve_spy.assert_not_called()
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        # -- ADVANCED_CHAT streaming --------------------------------------------
        @pytest.mark.parametrize("given", [{}, CHOSEN_RUN], ids=["as before", "run id and idle timeout given"])
        def test_advanced_chat_streaming(
            self, mocker: MockerFixture, config_overrides: Callable[..., None], given: dict[str, Any]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            new_spy = mocker.patch(
                "services.app_generate_service.AppExecutionParams.new",
                return_value=MagicMock(workflow_run_id="wfr-1", model_dump_json=MagicMock(return_value="{}")),
            )
            delay_spy = mocker.patch("services.app_generate_service.workflow_based_app_execution_task.delay")
            retrieve_spy = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.retrieve_events",
                return_value=iter([]),
            )

            AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.ADVANCED_CHAT),
                user=_make_user(),
                args={"workflow_id": None, "query": "hi", "inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=True,
                session=self.session,
                **given,
            )
            # In streaming mode it should go through retrieve_events, not generate
            retrieve_spy.assert_called_once()
            _assert_run_id_and_idle_timeout(new_spy, retrieve_spy, AppMode.ADVANCED_CHAT, "wfr-1", given)
            # Dispatch is gated on subscribe; simulate the SSE layer entering the
            # subscription, which is what actually invokes on_subscribe.
            on_subscribe = retrieve_spy.call_args.kwargs["on_subscribe"]
            on_subscribe()
            delay_spy.assert_called_once()

        # -- WORKFLOW blocking --------------------------------------------------
        def test_workflow_blocking(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            gen_spy = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.generate",
                return_value={"result": "workflow-blocking"},
            )
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.WORKFLOW),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=session,
            )
            assert result == {"result": "workflow-blocking"}
            call_kwargs = gen_spy.call_args.kwargs
            assert call_kwargs.get("pause_state_config") is not None
            assert call_kwargs["pause_state_config"].state_owner_user_id == "owner-id"
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        def test_workflow_blocking_releases_caller_session_before_the_run(
            self, mocker: MockerFixture, sqlite_session: Session
        ) -> None:
            """A blocking run lasts as long as the workflow; the caller session must not pin a connection for it."""
            workflow = _make_workflow()
            workflow._features = "{}"
            sqlite_session.add(workflow)
            sqlite_session.commit()
            # The workflow must come from the database, as it does on a fresh request.
            sqlite_session.expunge_all()
            in_transaction_during_run: list[bool] = []
            workflows_seen: list[Workflow] = []

            def load_workflow(*_args: object, session: Session, **_kwargs: object) -> Workflow:
                workflow = session.get(Workflow, "workflow-id")
                assert workflow is not None
                return workflow

            def run_workflow(*_args: object, workflow: Workflow, **_kwargs: object) -> dict[str, str]:
                in_transaction_during_run.append(sqlite_session.in_transaction())
                workflows_seen.append(workflow)
                return {"result": workflow.created_by}

            mocker.patch.object(AppGenerateService, "_get_workflow", side_effect=load_workflow)
            mocker.patch("services.app_generate_service.WorkflowAppGenerator.generate", side_effect=run_workflow)
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            expire_on_commit = sqlite_session.expire_on_commit

            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.WORKFLOW),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=sqlite_session,
            )

            assert result == {"result": "owner-id"}
            assert in_transaction_during_run == [False]
            # The workflow handed to the run stays attached and loaded: reading it sends no query.
            assert workflows_seen[0] in sqlite_session
            assert workflows_seen[0].id == "workflow-id"
            assert not sqlite_session.in_transaction()
            assert sqlite_session.expire_on_commit is expire_on_commit

        @pytest.mark.parametrize(
            "invoke_from",
            [InvokeFrom.OPENAPI, InvokeFrom.SERVICE_API, InvokeFrom.WEB_APP],
        )
        @pytest.mark.parametrize("node_type", ["trigger-plugin", "trigger-schedule", "trigger-webhook"])
        def test_trigger_workflow_rejects_manual_service_surfaces(
            self,
            invoke_from: InvokeFrom,
            node_type: str,
            mocker: MockerFixture,
        ) -> None:
            workflow = _make_workflow(node_types=(node_type,))
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            generate = mocker.patch("services.app_generate_service.WorkflowAppGenerator.generate")

            with pytest.raises(TriggerWorkflowServiceModeUnavailableError):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(AppMode.WORKFLOW),
                    user=_make_user(),
                    args={"inputs": {}},
                    invoke_from=invoke_from,
                    streaming=False,
                    session=self.session,
                )

            generate.assert_not_called()

        @pytest.mark.parametrize("invoke_from", [InvokeFrom.TRIGGER, InvokeFrom.DEBUGGER])
        @pytest.mark.parametrize("node_type", ["trigger-plugin", "trigger-schedule", "trigger-webhook"])
        def test_trigger_workflow_allows_trigger_execution_and_draft_tests(
            self,
            invoke_from: InvokeFrom,
            node_type: str,
            mocker: MockerFixture,
        ) -> None:
            workflow = _make_workflow(node_types=(node_type,))
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            generate = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.generate",
                return_value={"result": "trigger"},
            )
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.convert_to_event_stream",
                side_effect=lambda value: value,
            )

            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.WORKFLOW),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=invoke_from,
                streaming=False,
                session=self.session,
            )

            assert result == {"result": "trigger"}
            generate.assert_called_once()

        def test_specific_start_workflow_version_remains_runnable(self, mocker: MockerFixture) -> None:
            workflow_id = str(uuid.uuid4())
            workflow = _make_workflow(workflow_id=workflow_id, node_types=("start",))
            get_workflow = mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.generate",
                return_value={"result": "version"},
            )
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.convert_to_event_stream",
                side_effect=lambda value: value,
            )
            app = _make_app(AppMode.WORKFLOW)
            session = self.session

            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=app,
                user=_make_user(),
                args={"inputs": {}, "workflow_id": workflow_id},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=session,
            )

            assert result == {"result": "version"}
            get_workflow.assert_called_once_with(app, InvokeFrom.SERVICE_API, workflow_id, session=session)

        # -- WORKFLOW streaming -------------------------------------------------
        @pytest.mark.parametrize("given", [{}, CHOSEN_RUN], ids=["as before", "run id and idle timeout given"])
        def test_workflow_streaming(
            self, mocker: MockerFixture, config_overrides: Callable[..., None], given: dict[str, Any]
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            new_spy = mocker.patch(
                "services.app_generate_service.AppExecutionParams.new",
                return_value=MagicMock(workflow_run_id="wfr-2", model_dump_json=MagicMock(return_value="{}")),
            )
            delay_spy = mocker.patch("services.app_generate_service.workflow_based_app_execution_task.delay")
            retrieve_spy = mocker.patch(
                "services.app_generate_service.MessageBasedAppGenerator.retrieve_events",
                return_value=iter([]),
            )
            mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.WORKFLOW),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=True,
                session=self.session,
                **given,
            )
            retrieve_spy.assert_called_once()
            _assert_run_id_and_idle_timeout(new_spy, retrieve_spy, AppMode.WORKFLOW, "wfr-2", given)
            # Dispatch is gated on subscribe; simulate the SSE layer entering the
            # subscription, which is what actually invokes on_subscribe.
            on_subscribe = retrieve_spy.call_args.kwargs["on_subscribe"]
            on_subscribe()
            delay_spy.assert_called_once()

        # -- Invalid mode -------------------------------------------------------
        def test_invalid_mode_raises(self, mocker: MockerFixture) -> None:
            app = _make_app("invalid-mode")
            with pytest.raises(ValueError, match="Invalid app mode"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=app,
                    user=_make_user(),
                    args={},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                    session=self.session,
                )

        @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
        @pytest.mark.parametrize("streaming", [False, True])
        def test_web_protocol_id_is_not_a_version_selector(
            self, mocker: MockerFixture, config_overrides: Callable[..., None], mode: AppMode, streaming: bool
        ) -> None:
            config_overrides(PUBSUB_REDIS_CHANNEL_TYPE="streams")
            workflow = _make_workflow()
            get_workflow = mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            prepare = mocker.patch("services.app_generate_service.prepare_web_connection_execution", return_value=None)
            generator_name = "WorkflowAppGenerator" if mode == AppMode.WORKFLOW else "AdvancedChatAppGenerator"
            generate = mocker.patch(f"services.app_generate_service.{generator_name}.generate", return_value={})
            mocker.patch(
                "services.app_generate_service.MessageBasedAppGenerator.retrieve_events", return_value=iter(())
            )
            mocker.patch(
                f"services.app_generate_service.{generator_name}.convert_to_event_stream",
                side_effect=lambda value: value,
            )
            params = mocker.spy(AppExecutionParams, "new")
            app = _make_app(mode)
            requested_id = str(uuid.uuid4())
            AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=app,
                user=_make_user(),
                args={"inputs": {}, "connection_revision": requested_id, "connections": {}},
                invoke_from=InvokeFrom.WEB_APP,
                streaming=streaming,
                session=self.session,
            )
            get_workflow.assert_called_once_with(app, InvokeFrom.WEB_APP, None, session=self.session)
            assert prepare.call_args.kwargs["workflow"] is workflow
            assert prepare.call_args.kwargs["args"]["connection_revision"] == requested_id
            forwarded = params.call_args.kwargs if streaming else generate.call_args.kwargs
            assert forwarded["workflow"] is workflow
            assert "workflow_id" not in forwarded["args"]
            assert "connection_revision" not in forwarded["args"]
            assert "connections" not in forwarded["args"]
            assert "connection_context" in forwarded

    class TestStreamingRateLimit(_RealSessionTest):
        @pytest.mark.parametrize("app_mode", [AppMode.ADVANCED_CHAT, AppMode.WORKFLOW])
        @pytest.mark.parametrize("termination", ["finish", "error", "close"])
        def test_single_slot_is_held_until_stream_ends(
            self,
            monkeypatch: pytest.MonkeyPatch,
            config_overrides: Callable[..., None],
            app_mode: AppMode,
            termination: str,
        ) -> None:
            config_overrides(
                DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
                APP_MAX_ACTIVE_REQUESTS=0,
                APP_DEFAULT_ACTIVE_REQUESTS=0,
                PUBSUB_REDIS_CHANNEL_TYPE="streams",
            )
            redis = _RateLimitRedis()
            monkeypatch.setattr(rate_limit_module, "redis_client", redis)
            monkeypatch.setattr(RateLimit, "_instance_dict", {})
            workflow = _make_workflow()
            monkeypatch.setattr(AppGenerateService, "_get_workflow", lambda *_args, **_kwargs: workflow)

            def retrieve_events(*_args: object, **_kwargs: object) -> Generator[str]:
                yield "ping"
                if termination == "error":
                    raise RuntimeError("stream failed")

            monkeypatch.setattr(MessageBasedAppGenerator, "retrieve_events", retrieve_events)
            app = _make_app(app_mode, max_active_requests=1)

            def generate() -> RateLimitGenerator:
                response = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=app,
                    user=_make_user(),
                    args={"inputs": {}, "query": "hi"},
                    invoke_from=InvokeFrom.DEBUGGER,
                    streaming=True,
                    session=self.session,
                )
                assert isinstance(response, RateLimitGenerator)
                return response

            first = generate()
            active_key = first.rate_limit.active_requests_key
            assert set(redis.hgetall(active_key)) == {first.request_id}

            with pytest.raises(AppInvokeQuotaExceededError, match="maximum concurrent requests allowed"):
                generate()
            assert set(redis.hgetall(active_key)) == {first.request_id}

            assert next(first) == "event: ping\n\n"
            if termination == "finish":
                assert list(first) == []
            elif termination == "error":
                with pytest.raises(RuntimeError, match="stream failed"):
                    next(first)
            else:
                first.close()
                first.close()
            assert redis.hlen(active_key) == 0

            following = generate()
            assert following.request_id != first.request_id
            assert set(redis.hgetall(active_key)) == {following.request_id}
            following.close()
            assert redis.hlen(active_key) == 0

    # ---------------------------------------------------------------------------
    # generate – billing / quota
    # ---------------------------------------------------------------------------
    class TestGenerateBilling(_RealSessionTest):
        @pytest.fixture(autouse=True)
        def _common(self, mocker: MockerFixture) -> None:
            mocker.patch("services.app_generate_service.RateLimit", _DummyRateLimit)

        def test_cloud_edition_consumes_quota(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            quota_charge = MagicMock()
            reserve_mock = mocker.patch(
                "services.app_generate_service.QuotaService.reserve",
                return_value=quota_charge,
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                return_value={"ok": True},
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.COMPLETION),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=self.session,
            )
            reserve_mock.assert_called_once_with(QuotaType.WORKFLOW, "tenant-id")
            quota_charge.commit.assert_called_once()

        @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
        @pytest.mark.parametrize("invoke_from", [InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI])
        @pytest.mark.parametrize(
            ("plan", "refusal"),
            [(CloudPlan.SANDBOX, PinnedWorkflowVersionNotAllowedError), (None, RuntimeError)],
            ids=["sandbox", "unreadable plan"],
        )
        def test_a_refused_version_uses_no_quota(
            self,
            monkeypatch: pytest.MonkeyPatch,
            config_overrides: Callable[..., None],
            mode: AppMode,
            invoke_from: InvokeFrom,
            plan: CloudPlan | None,
            refusal: type[Exception],
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

            def read_plan(tenant_id: str) -> CloudPlan:
                assert tenant_id == "tenant-id"
                if plan is None:
                    raise RuntimeError("billing is down")
                return plan

            def reserve(*_args: object) -> None:
                pytest.fail("A refused run must not reserve quota")

            monkeypatch.setattr(FeatureService, "get_workspace_plan", read_plan)
            monkeypatch.setattr(QuotaService, "reserve", reserve)

            with pytest.raises(refusal):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(mode),
                    user=_make_user(),
                    args={"inputs": {}, "workflow_id": str(uuid.uuid4())},
                    invoke_from=invoke_from,
                    streaming=True,
                    session=self.session,
                )

        @pytest.mark.parametrize("plan", [None, CloudPlan.PROFESSIONAL, CloudPlan.TEAM])
        def test_other_plans_and_self_hosted_run_a_chosen_version(
            self, monkeypatch: pytest.MonkeyPatch, plan: CloudPlan | None
        ) -> None:
            monkeypatch.setattr(FeatureService, "get_workspace_plan", {"tenant-id": plan}.__getitem__)
            AppGenerateService._require_pinned_version_allowed("tenant-id")

        @pytest.mark.parametrize(
            ("mode", "invoke_from", "pinned"),
            [
                (AppMode.WORKFLOW, InvokeFrom.OPENAPI, "version"),
                (AppMode.ADVANCED_CHAT, InvokeFrom.SERVICE_API, "version"),
                (AppMode.WORKFLOW, InvokeFrom.WEB_APP, None),
                (AppMode.ADVANCED_CHAT, InvokeFrom.EXPLORE, None),
                (AppMode.CHAT, InvokeFrom.SERVICE_API, None),
            ],
        )
        def test_only_graph_apps_called_outside_the_web_app_take_a_version(
            self, mode: AppMode, invoke_from: InvokeFrom, pinned: str | None
        ) -> None:
            assert AppGenerateService._pinned_workflow_id(_make_app(mode), {"workflow_id": "version"}, invoke_from) == (
                pinned
            )

        def test_billing_quota_exceeded_raises_rate_limit_error(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            from services.errors.app import QuotaExceededError
            from services.errors.llm import InvokeRateLimitError

            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            mocker.patch(
                "services.app_generate_service.QuotaService.reserve",
                side_effect=QuotaExceededError(feature="workflow", tenant_id="t", required=1),
            )

            with pytest.raises(InvokeRateLimitError):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(AppMode.COMPLETION),
                    user=_make_user(),
                    args={"inputs": {}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                    session=self.session,
                )

        def test_exception_refunds_quota_and_exits_rate_limit(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            quota_charge = MagicMock()
            mocker.patch(
                "services.app_generate_service.QuotaService.reserve",
                return_value=quota_charge,
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                side_effect=RuntimeError("boom"),
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            with pytest.raises(RuntimeError, match="boom"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(AppMode.COMPLETION),
                    user=_make_user(),
                    args={"inputs": {}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                    session=self.session,
                )
            quota_charge.refund.assert_called_once()

        def test_rate_limit_exit_called_in_finally_for_blocking(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            """For non-streaming (blocking) calls, rate_limit.exit should be called in finally."""
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

            exit_calls: list[str] = []

            class _TrackingRateLimit(_DummyRateLimit):
                @override
                def exit(self, request_id: str) -> None:
                    exit_calls.append(request_id)

            mocker.patch("services.app_generate_service.RateLimit", _TrackingRateLimit)
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                return_value={"ok": True},
            )
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )

            AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                app_model=_make_app(AppMode.COMPLETION),
                user=_make_user(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
                session=self.session,
            )
            # exit is called in finally block for non-streaming
            assert exit_calls == ["dummy-request-id"]

        def test_blocking_failure_exits_rate_limit_once(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            quota_charge = MagicMock()
            mocker.patch(
                "services.app_generate_service.QuotaService.reserve",
                return_value=quota_charge,
            )
            exit_calls: list[str] = []

            class _TrackingRateLimit(_DummyRateLimit):
                @override
                def exit(self, request_id: str) -> None:
                    exit_calls.append(request_id)

            mocker.patch("services.app_generate_service.RateLimit", _TrackingRateLimit)
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                side_effect=RuntimeError("boom"),
            )

            with pytest.raises(RuntimeError, match="boom"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(AppMode.COMPLETION),
                    user=_make_user(),
                    args={"inputs": {}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                    session=self.session,
                )

            quota_charge.refund.assert_called_once()
            assert exit_calls == ["dummy-request-id"]

        def test_streaming_failure_exits_rate_limit_once(
            self, mocker: MockerFixture, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            quota_charge = MagicMock()
            mocker.patch(
                "services.app_generate_service.QuotaService.reserve",
                return_value=quota_charge,
            )
            exit_calls: list[str] = []

            class _TrackingRateLimit(_DummyRateLimit):
                @override
                def exit(self, request_id: str) -> None:
                    exit_calls.append(request_id)

            mocker.patch("services.app_generate_service.RateLimit", _TrackingRateLimit)
            mocker.patch(
                "services.app_generate_service.CompletionAppGenerator.generate",
                side_effect=RuntimeError("boom"),
            )

            with pytest.raises(RuntimeError, match="boom"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate(
                    app_model=_make_app(AppMode.COMPLETION),
                    user=_make_user(),
                    args={"inputs": {}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=True,
                    session=self.session,
                )

            quota_charge.refund.assert_called_once()
            assert exit_calls == ["dummy-request-id"]

    # ---------------------------------------------------------------------------
    # _get_workflow
    # ---------------------------------------------------------------------------
    class TestGetWorkflow(_RealSessionTest):
        def test_debugger_fetches_draft(self, mocker: MockerFixture) -> None:
            draft_wf = _make_workflow()
            ws = MagicMock()
            ws.get_draft_workflow.return_value = draft_wf
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            result = AppGenerateService._get_workflow(
                _make_app(AppMode.WORKFLOW), InvokeFrom.DEBUGGER, session=self.session
            )
            assert result is draft_wf
            ws.get_draft_workflow.assert_called_once()

        def test_debugger_raises_when_no_draft(self, mocker: MockerFixture) -> None:
            ws = MagicMock()
            ws.get_draft_workflow.return_value = None
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            with pytest.raises(ValueError, match="Workflow not initialized"):
                AppGenerateService._get_workflow(_make_app(AppMode.WORKFLOW), InvokeFrom.DEBUGGER, session=self.session)

        def test_non_debugger_fetches_published(self, mocker: MockerFixture) -> None:
            pub_wf = _make_workflow()
            ws = MagicMock()
            ws.get_published_workflow.return_value = pub_wf
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            result = AppGenerateService._get_workflow(
                _make_app(AppMode.WORKFLOW), InvokeFrom.SERVICE_API, session=self.session
            )
            assert result is pub_wf
            ws.get_published_workflow.assert_called_once()

        def test_non_debugger_raises_when_no_published(self, mocker: MockerFixture) -> None:
            ws = MagicMock()
            ws.get_published_workflow.return_value = None
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            with pytest.raises(WorkflowNotPublishedError, match="Workflow not published"):
                AppGenerateService._get_workflow(
                    _make_app(AppMode.WORKFLOW), InvokeFrom.SERVICE_API, session=self.session
                )

        def test_specific_workflow_id_valid_uuid(self, mocker: MockerFixture) -> None:
            valid_uuid = str(uuid.uuid4())
            specific_wf = _make_workflow(workflow_id=valid_uuid)
            ws = MagicMock()
            ws.get_published_workflow_by_id.return_value = specific_wf
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            result = AppGenerateService._get_workflow(
                _make_app(AppMode.WORKFLOW),
                InvokeFrom.SERVICE_API,
                workflow_id=valid_uuid,
                session=self.session,
            )
            assert result is specific_wf
            ws.get_published_workflow_by_id.assert_called_once()

        def test_specific_workflow_id_invalid_uuid(self, mocker: MockerFixture) -> None:
            ws = MagicMock()
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            with pytest.raises(WorkflowIdFormatError):
                AppGenerateService._get_workflow(
                    _make_app(AppMode.WORKFLOW),
                    InvokeFrom.SERVICE_API,
                    workflow_id="not-a-uuid",
                    session=self.session,
                )

        def test_specific_workflow_id_not_found(self, mocker: MockerFixture) -> None:
            valid_uuid = str(uuid.uuid4())
            ws = MagicMock()
            ws.get_published_workflow_by_id.return_value = None
            mocker.patch("services.app_generate_service.WorkflowService", return_value=ws)

            with pytest.raises(WorkflowNotFoundError):
                AppGenerateService._get_workflow(
                    _make_app(AppMode.WORKFLOW),
                    InvokeFrom.SERVICE_API,
                    workflow_id=valid_uuid,
                    session=self.session,
                )

    # ---------------------------------------------------------------------------
    # generate_single_iteration
    # ---------------------------------------------------------------------------
    class TestGenerateSingleIteration(_RealSessionTest):
        def test_advanced_chat_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            iter_spy = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.single_iteration_generate",
                return_value={"event": "iteration"},
            )
            app = _make_app(AppMode.ADVANCED_CHAT)
            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_iteration(
                app_model=app,
                user=_make_user(),
                node_id="n1",
                args={"k": "v"},
                session=session,
            )
            iter_spy.assert_called_once()
            assert iter_spy.call_args.kwargs["session"] is session
            assert result == {"event": "iteration"}
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        def test_workflow_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            iter_spy = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.single_iteration_generate",
                return_value={"event": "wf-iteration"},
            )
            app = _make_app(AppMode.WORKFLOW)
            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_iteration(
                app_model=app,
                user=_make_user(),
                node_id="n1",
                args={"k": "v"},
                session=session,
            )
            iter_spy.assert_called_once()
            assert iter_spy.call_args.kwargs["session"] is session
            assert result == {"event": "wf-iteration"}
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        def test_invalid_mode_raises(self, mocker: MockerFixture) -> None:
            app = _make_app(AppMode.CHAT)
            with pytest.raises(ValueError, match="Invalid app mode"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_iteration(
                    app_model=app, user=_make_user(), node_id="n1", args={}, session=self.session
                )

    # ---------------------------------------------------------------------------
    # generate_single_loop
    # ---------------------------------------------------------------------------
    class TestGenerateSingleLoop(_RealSessionTest):
        def test_advanced_chat_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            loop_spy = mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.single_loop_generate",
                return_value={"event": "loop"},
            )
            app = _make_app(AppMode.ADVANCED_CHAT)
            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_loop(
                app_model=app,
                user=_make_user(),
                node_id="n1",
                args=MagicMock(),
                session=session,
            )
            loop_spy.assert_called_once()
            assert loop_spy.call_args.kwargs["session"] is session
            assert result == {"event": "loop"}
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        def test_workflow_mode(self, mocker: MockerFixture) -> None:
            constructor = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.__init__",
                return_value=None,
            )
            workflow = _make_workflow()
            mocker.patch.object(AppGenerateService, "_get_workflow", return_value=workflow)
            mocker.patch(
                "services.app_generate_service.AdvancedChatAppGenerator.convert_to_event_stream",
                side_effect=lambda x: x,
            )
            loop_spy = mocker.patch(
                "services.app_generate_service.WorkflowAppGenerator.single_loop_generate",
                return_value={"event": "wf-loop"},
            )
            app = _make_app(AppMode.WORKFLOW)
            session = self.session
            result = AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_loop(
                app_model=app,
                user=_make_user(),
                node_id="n1",
                args=MagicMock(),
                session=session,
            )
            loop_spy.assert_called_once()
            assert loop_spy.call_args.kwargs["session"] is session
            assert result == {"event": "wf-loop"}
            assert constructor.call_args.kwargs["knowledge_retrieval"] is self.knowledge_retrieval

        def test_invalid_mode_raises(self, mocker: MockerFixture) -> None:
            app = _make_app(AppMode.COMPLETION)
            with pytest.raises(ValueError, match="Invalid app mode"):
                AppGenerateService(knowledge_retrieval=self.knowledge_retrieval).generate_single_loop(
                    app_model=app, user=_make_user(), node_id="n1", args=MagicMock(), session=self.session
                )

    # ---------------------------------------------------------------------------
    # generate_more_like_this
    # ---------------------------------------------------------------------------


# -----------------------------
# Fakes for Redis Pub/Sub flow
# -----------------------------
class _FakePubSub:
    def __init__(self, store: dict[str, deque[bytes]]) -> None:
        self._store = store
        self._subs: set[str] = set()
        self._acks: deque[dict[str, object]] = deque()
        self._closed = False

    def subscribe(self, topic: str) -> None:
        self._subs.add(topic)
        self._acks.append({"type": "subscribe", "channel": topic, "data": len(self._subs)})

    def unsubscribe(self, topic: str) -> None:
        self._subs.discard(topic)

    def close(self) -> None:
        self._closed = True

    def get_message(
        self, ignore_subscribe_messages: bool = True, timeout: int | float | None = 1
    ) -> dict[str, object] | None:
        # simulate a non-blocking poll; return first available
        if self._closed:
            return None
        while self._acks:
            acknowledgement = self._acks.popleft()
            if not ignore_subscribe_messages:
                return acknowledgement
        for t in list(self._subs):
            q = self._store.get(t)
            if q and len(q) > 0:
                payload = q.popleft()
                return {"type": "message", "channel": t, "data": payload}
        # no message
        return None


class _FakeRedisClient:
    def __init__(self, store: dict[str, deque[bytes]]) -> None:
        self._store = store

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self._store)

    def publish(self, topic: str, payload: bytes) -> None:
        self._store.setdefault(topic, deque()).append(payload)


# ------------------------------------
# Fakes for Redis Streams (XADD/XREAD)
# ------------------------------------
class _FakeStreams:
    def __init__(self) -> None:
        # key -> list[(id, {field: value})]
        self._data: dict[str, list[tuple[str, dict[object, object]]]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)
        # Mirrors real Redis: "$" resolves once, to the tail of the stream at the moment
        # the first xread naming it is issued -- entries added earlier are never seen.
        self._dollar_snapshots: dict[str, int] = {}

    def xadd(self, key: str, fields: dict[object, object], *, maxlen: int | None = None) -> str:
        # maxlen is accepted for API compatibility with redis-py; ignored in this test double
        self._seq[key] += 1
        eid = f"{self._seq[key]}-0"
        self._data[key].append((eid, fields))
        return eid

    def expire(self, key: str, seconds: int) -> None:
        # no-op for tests
        return None

    def xrevrange(self, key: str, count: int | None = None) -> list[tuple[str, dict[object, object]]]:
        entries = list(reversed(self._data.get(key, [])))
        if count is not None:
            entries = entries[:count]
        return entries

    def xread(
        self, streams: dict[str, bytes | str], block: int | None = None, count: int | None = None
    ) -> list[tuple[str, list[tuple[str, dict[object, object]]]]]:
        assert len(streams) == 1
        key, last_id = next(iter(streams.items()))
        entries = self._data.get(key, [])
        start = 0
        if last_id == "$":
            start = self._dollar_snapshots.setdefault(key, len(entries))
        elif last_id != "0-0":
            for i, (eid, _f) in enumerate(entries):
                if eid == last_id:
                    start = i + 1
                    break
        if start >= len(entries):
            return []
        end = len(entries) if count is None else min(len(entries), start + count)
        return [(key, entries[start:end])]


type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]


def _publish_events(app_mode: AppMode, run_id: str, events: Sequence[Mapping[str, JsonValue]]) -> None:
    # Publish events to the same topic used by MessageGenerator
    topic = MessageGenerator.get_response_topic(app_mode, run_id)
    for ev in events:
        topic.publish(json.dumps(ev).encode())


class TestAppGenerateServiceStreamingIntegrationCases:
    @staticmethod
    @pytest.fixture
    def _patch_get_channel_streams(monkeypatch: pytest.MonkeyPatch) -> None:

        fake = _FakeStreams()
        # _FakeStreams implements only the Redis commands the channel uses.
        chan = StreamsBroadcastChannel(fake, retention_seconds=60)  # pyrefly: ignore[bad-argument-type]

        def _get_channel() -> StreamsBroadcastChannel:
            return chan

        # Patch the source and the imported aliases used by MessageGenerator / MessageBasedAppGenerator
        monkeypatch.setattr("extensions.ext_redis.get_pubsub_broadcast_channel", lambda: chan)
        monkeypatch.setattr("core.app.apps.message_generator.get_pubsub_broadcast_channel", lambda: chan)
        monkeypatch.setattr("core.app.apps.message_based_app_generator.get_pubsub_broadcast_channel", lambda: chan)
        apply_config_overrides(monkeypatch, PUBSUB_REDIS_CHANNEL_TYPE="streams")

    @staticmethod
    @pytest.fixture
    def _patch_get_channel_pubsub(monkeypatch: pytest.MonkeyPatch) -> None:
        from libs.broadcast_channel.redis.pubsub_channel import BroadcastChannel as RedisBroadcastChannel

        store: dict[str, deque[bytes]] = defaultdict(deque)
        client = _FakeRedisClient(store)
        # _FakeRedisClient implements only the Redis commands the channel uses.
        chan = RedisBroadcastChannel(client)  # pyrefly: ignore[bad-argument-type]

        def _get_channel() -> BroadcastChannel:
            return chan

        # Patch both the source and the imported alias used by MessageGenerator
        monkeypatch.setattr("extensions.ext_redis.get_pubsub_broadcast_channel", lambda: chan)
        monkeypatch.setattr("core.app.apps.message_generator.get_pubsub_broadcast_channel", lambda: chan)
        apply_config_overrides(monkeypatch, PUBSUB_REDIS_CHANNEL_TYPE="pubsub")

    @staticmethod
    @pytest.mark.usefixtures("_patch_get_channel_streams")
    def test_streams_full_flow_prepublish_and_replay() -> None:
        """Regression test for dify#40948: `workflow_started` dropped for concurrent streaming
        runs on the streams transport.

        `start_task` is invoked via `on_subscribe` after entering the subscription and publishes
        both events synchronously, before the listener thread necessarily gets a chance to run its
        first `xread`. `_StreamsSubscription` fixes its read boundary synchronously before spawning
        that thread, so neither event is dropped.
        """
        app_mode = AppMode.WORKFLOW
        run_id = str(uuid.uuid4())

        events = [{"event": "workflow_started"}, {"event": "workflow_finished"}]

        def start_task() -> None:
            _publish_events(app_mode, run_id, events)

        # MessageBasedAppGenerator is what AppGenerateService actually dispatches WORKFLOW /
        # ADVANCED_CHAT streaming runs through in production.
        on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(start_task)

        gen = MessageBasedAppGenerator.retrieve_events(app_mode, run_id, idle_timeout=2.0, on_subscribe=on_subscribe)

        received = []
        for msg in gen:
            if isinstance(msg, str):
                # skip ping events
                continue
            received.append(msg)
            if msg.get("event") == "workflow_finished":
                break

        assert [m.get("event") for m in received] == ["workflow_started", "workflow_finished"]

    @staticmethod
    @pytest.mark.usefixtures("_patch_get_channel_pubsub")
    def test_pubsub_full_flow_start_on_subscribe_gated(monkeypatch: pytest.MonkeyPatch) -> None:
        # Speed up any potential timer if it accidentally triggers
        monkeypatch.setattr("services.app_generate_service.SSE_TASK_START_FALLBACK_MS", 50)

        app_mode = AppMode.WORKFLOW
        run_id = str(uuid.uuid4())

        published_order: list[str] = []

        def start_task() -> None:
            # When called (on subscribe), publish both events
            events = [{"event": "workflow_started"}, {"event": "workflow_finished"}]
            _publish_events(app_mode, run_id, events)
            published_order.extend([e["event"] for e in events])

        on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(start_task)

        # Producer not started yet; only when subscribe happens
        assert published_order == []

        gen = MessageGenerator.retrieve_events(app_mode, run_id, idle_timeout=2.0, on_subscribe=on_subscribe)

        received = []
        for msg in gen:
            if isinstance(msg, str):
                continue
            received.append(msg)
            if msg.get("event") == "workflow_finished":
                break

        # Verify publish happened and consumer received in order
        assert published_order == ["workflow_started", "workflow_finished"]
        assert [m.get("event") for m in received] == ["workflow_started", "workflow_finished"]
