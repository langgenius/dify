from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from dify_runner_core.constants import RuntimeExecutionMode
from sqlalchemy.orm import Session

from adapters.app_runner.embedded_application import CeleryStarter, workflow_request
from adapters.app_runner.local_router import LocalRouter
from adapters.app_runner.local_scheduler import LocalScheduler
from adapters.app_runner.remote_application import dispatch_remote, generate_workflow
from adapters.app_runner.selector import (
    selected_chatflow_request,
    selected_draft_request,
    selected_request,
    selected_single_container_request,
)
from configs import dify_config
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.agent_app.app_generator import AgentAppGenerator
from core.app.apps.agent_chat.app_generator import AgentChatAppGenerator
from core.app.apps.chat.app_generator import ChatAppGenerator
from core.app.apps.completion.app_generator import CompletionAppGenerator
from core.app.apps.message_based_app_generator import MessageBasedAppGenerator
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.features.rate_limiting import RateLimit
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.db import session_factory
from enums import CloudPlan, DeploymentEdition, QuotaType
from extensions.otel import AppGenerateHandler, trace_span
from libs.datetime_utils import naive_utc_now
from models.enums import EndUserType
from models.model import Account, App, AppMode, EndUser
from models.workflow import Workflow
from services.app_definition_query_service import require_service_api_end_user_workflow_access
from services.app_runtime.ports import Router, Scheduler
from services.consumer_service import CONSUMER_APP_MODES
from services.end_user_connection_execution_adapters import (
    prepare_installed_connection_execution,
    prepare_web_connection_execution,
)
from services.errors.app import (
    PinnedWorkflowVersionNotAllowedError,
    QuotaExceededError,
    TriggerWorkflowServiceModeUnavailableError,
    WorkflowIdFormatError,
    WorkflowNotFoundError,
    WorkflowNotPublishedError,
)
from services.errors.llm import InvokeRateLimitError
from services.feature_service import FeatureService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.quota_service import QuotaService, unlimited
from services.workflow_execution_identity import build_workflow_execution_identity
from services.workflow_run_agg import WorkflowRunAgg
from services.workflow_service import WorkflowService
from services.workflow_test_execution import require_workflow_test_credentials
from tasks.app_generate.workflow_execute_task import AppExecutionParams, workflow_based_app_execution_task

logger = logging.getLogger(__name__)

SSE_TASK_START_FALLBACK_MS = 200
_MANUAL_WORKFLOW_INVOKE_SOURCES = frozenset(
    {
        InvokeFrom.OPENAPI,
        InvokeFrom.SERVICE_API,
        InvokeFrom.WEB_APP,
    }
)

if TYPE_CHECKING:
    from controllers.console.app.workflow import LoopNodeRunPayload


def _release_session_connection(session: Session) -> None:
    """Return the caller session's pooled connection while keeping its loaded rows usable.

    Invariant: the caller's session must not hold a pooled connection while a blocking run
    executes. The run lasts as long as the workflow and opens its own sessions, so a held
    connection is pinned for the whole run and each in-flight request needs a second one.
    Once in-flight requests reach the pool capacity none of them can proceed.

    Precondition: ``session`` holds only the reads done to resolve the workflow.
    Postcondition: ``session`` is outside a transaction and its connection is back in the
    pool; rows it loaded stay attached and unexpired; its ``expire_on_commit`` setting is
    restored on success and on failure.
    """
    expire_on_commit = session.expire_on_commit
    session.expire_on_commit = False
    try:
        session.commit()
    finally:
        session.expire_on_commit = expire_on_commit


class AppGenerateService:
    def __init__(
        self,
        *,
        knowledge_retrieval: KnowledgeRetriever,
        scheduler: Scheduler | None = None,
        router: Router | None = None,
    ) -> None:
        self._knowledge_retrieval = knowledge_retrieval
        self._router: Router = router if router is not None else LocalRouter()
        self._scheduler: Scheduler = scheduler if scheduler is not None else LocalScheduler(router=self._router)

    @staticmethod
    def _build_streaming_task_on_subscribe(
        start_task: Callable[[], None],
    ) -> Callable[[], None]:
        """
        Build a subscription callback that starts the background task on first subscribe.

        Pub/Sub transports also use a short fallback timer so the task still runs if the
        client never connects. Streams rely on their prepared delivery boundary instead.
        """
        started = False
        lock = threading.Lock()

        def _try_start() -> bool:
            nonlocal started
            with lock:
                if started:
                    return True
                try:
                    start_task()
                except Exception:
                    logger.exception("Failed to enqueue streaming task")
                    return False
                started = True
                return True

        if dify_config.PUBSUB_REDIS_CHANNEL_TYPE == "streams":

            def _on_subscribe_streams() -> None:
                _try_start()

            return _on_subscribe_streams

        timer = threading.Timer(SSE_TASK_START_FALLBACK_MS / 1000.0, _try_start)
        timer.daemon = True
        timer.start()

        def _on_subscribe() -> None:
            if _try_start():
                timer.cancel()

        return _on_subscribe

    @trace_span(AppGenerateHandler)
    def generate(
        self,
        app_model: App,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        *,
        session: Session,
        streaming: bool = True,
        root_node_id: str | None = None,
        streamed_run_id: str | None = None,
        stream_idle_timeout: float | None = None,
    ):
        """
        App Content Generate
        Record personal use only after an Account-linked Browser WebApp request
        is accepted. Rejected requests and other invocation sources do not record
        use; preference failures do not change the accepted execution result.
        :param app_model: app model
        :param user: user
        :param args: args
        :param invoke_from: invoke from
        :param streaming: streaming
        :param streamed_run_id: the run id of a streamed workflow or chatflow run; a fresh uuid4 when None
        :param stream_idle_timeout: seconds a streamed workflow or chatflow run's stream may stay silent before it
            ends; core's default when None
        :return:
        :raises PinnedWorkflowVersionNotAllowedError: a version is requested on the Sandbox plan; no quota is used
        """
        if self._pinned_workflow_id(app_model, args, invoke_from):
            self._require_pinned_version_allowed(app_model.tenant_id)
        used_at = naive_utc_now()
        result = self._run_with_guardrails(
            app_model=app_model,
            streaming=streaming,
            action=lambda rate_limit, request_id: self._dispatch_generate(
                app_model=app_model,
                user=user,
                args=args,
                invoke_from=invoke_from,
                streaming=streaming,
                root_node_id=root_node_id,
                session=session,
                rate_limit=rate_limit,
                request_id=request_id,
                streamed_run_id=streamed_run_id,
                stream_idle_timeout=stream_idle_timeout,
            ),
        )
        if (
            invoke_from == InvokeFrom.WEB_APP
            and isinstance(user, EndUser)
            and user.account_id is not None
            and app_model.mode in CONSUMER_APP_MODES
        ):
            from extensions.ext_application_services import application_services
            from services.consumer_service import ConsumerIdentity

            try:
                application_services().consumer.record_usage(
                    ConsumerIdentity(user.account_id),
                    tenant_id=app_model.tenant_id,
                    app_id=app_model.id,
                    end_user_id=user.id,
                    used_at=used_at,
                )
            except Exception:
                # A preference write must not fail an already accepted execution.
                logger.warning("Failed to record personal WebApp usage for App %s", app_model.id)
        return result

    @staticmethod
    def _pinned_workflow_id(app_model: App, args: Mapping[str, Any], invoke_from: InvokeFrom) -> str | None:
        """Return the version a workflow or chatflow run asks for; web app runs always take the current one."""
        if app_model.mode not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}:
            return None
        if invoke_from in {InvokeFrom.WEB_APP, InvokeFrom.EXPLORE}:
            return None
        return args.get("workflow_id")

    @staticmethod
    def _require_pinned_version_allowed(tenant_id: str) -> None:
        if FeatureService.get_workspace_plan(tenant_id) == CloudPlan.SANDBOX:
            raise PinnedWorkflowVersionNotAllowedError

    @classmethod
    def _run_with_guardrails(
        cls,
        *,
        app_model: App,
        streaming: bool,
        action: Callable[[RateLimit, str], Any],
    ):
        quota_charge = unlimited()
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            try:
                quota_charge = QuotaService.reserve(QuotaType.WORKFLOW, app_model.tenant_id)
            except QuotaExceededError as caught_error:
                raise InvokeRateLimitError(
                    f"Workflow execution quota limit reached for tenant {app_model.tenant_id}"
                ) from caught_error

        # app level rate limiter
        max_active_request = cls.get_max_active_requests(app_model)
        rate_limit = RateLimit(app_model.id, max_active_request)
        request_id = RateLimit.gen_request_key()
        try:
            request_id = rate_limit.enter(request_id)
            quota_charge.commit()
            return action(rate_limit, request_id)
        except Exception:
            quota_charge.refund()
            if streaming:
                rate_limit.exit(request_id)
            raise
        finally:
            if not streaming:
                rate_limit.exit(request_id)

    def _dispatch_generate(
        self,
        *,
        app_model: App,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool,
        root_node_id: str | None,
        session: Session,
        rate_limit: RateLimit,
        request_id: str,
        streamed_run_id: str | None = None,
        stream_idle_timeout: float | None = None,
    ):
        # Passed only when given, so every other caller makes the call it made before.
        idle_timeout = {} if stream_idle_timeout is None else {"idle_timeout": stream_idle_timeout}
        effective_mode = (
            AppMode.AGENT_CHAT
            if app_model.is_agent_with_session(session=session) and app_model.mode != AppMode.AGENT_CHAT
            else app_model.mode
        )
        match effective_mode:
            case AppMode.COMPLETION:
                return rate_limit.generate(
                    CompletionAppGenerator.convert_to_event_stream(
                        CompletionAppGenerator(knowledge_retrieval=self._knowledge_retrieval).generate(
                            session=session,
                            app_model=app_model,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            streaming=streaming,
                        ),
                    ),
                    request_id=request_id,
                )
            case AppMode.AGENT_CHAT:
                return rate_limit.generate(
                    AgentChatAppGenerator.convert_to_event_stream(
                        AgentChatAppGenerator(
                            execution_driver=WorkflowRunAgg.run,
                            knowledge_retrieval=self._knowledge_retrieval,
                        ).generate(
                            session=session,
                            app_model=app_model,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            streaming=streaming,
                        ),
                    ),
                    request_id,
                )
            case AppMode.AGENT:
                return rate_limit.generate(
                    AgentAppGenerator.convert_to_event_stream(
                        AgentAppGenerator().generate(
                            app_model=app_model,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            session=session,
                            streaming=streaming,
                        ),
                    ),
                    request_id,
                )
            case AppMode.CHAT:
                return rate_limit.generate(
                    ChatAppGenerator.convert_to_event_stream(
                        ChatAppGenerator(knowledge_retrieval=self._knowledge_retrieval).generate(
                            session=session,
                            app_model=app_model,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            streaming=streaming,
                        ),
                    ),
                    request_id=request_id,
                )
            case AppMode.ADVANCED_CHAT:
                workflow_id = self._pinned_workflow_id(app_model, args, invoke_from)
                workflow = self._get_workflow(app_model, invoke_from, workflow_id, session=session)
                if invoke_from == InvokeFrom.DEBUGGER:
                    if not isinstance(user, Account):
                        raise ValueError("Builder tests require an Account.")
                    require_workflow_test_credentials(
                        app=app_model,
                        user=user,
                        workflow=workflow,
                        node_id=None,
                    )
                workflow_run_id = str(uuid.uuid4())
                connection_context = (
                    prepare_web_connection_execution(app=app_model, user=user, workflow=workflow, args=args)
                    if invoke_from == InvokeFrom.WEB_APP
                    else prepare_installed_connection_execution(app=app_model, user=user, workflow=workflow, args=args)
                    if invoke_from == InvokeFrom.EXPLORE
                    else None
                )
                if invoke_from in {InvokeFrom.WEB_APP, InvokeFrom.EXPLORE}:
                    args = {
                        key: value
                        for key, value in args.items()
                        if key
                        not in {
                            "workflow_id",
                            "connection_revision",
                            "connections",
                            "_installed_app_id",
                            "_installed_workspace_id",
                        }
                    }

                if invoke_from == InvokeFrom.DEBUGGER and isinstance(user, Account):
                    remote = selected_draft_request(
                        app=app_model,
                        workflow=workflow,
                        generator_factory=lambda: AdvancedChatAppGenerator(
                            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=self._knowledge_retrieval
                        ),
                        account=user,
                        args=args,
                        run_id=streamed_run_id if streaming and streamed_run_id else workflow_run_id,
                        root_node_id=root_node_id,
                        connection_context=connection_context,
                    )
                    if remote is not None:
                        _release_session_connection(session)
                        return rate_limit.generate(
                            AdvancedChatAppGenerator.convert_to_event_stream(
                                dispatch_remote(
                                    remote,
                                    streaming=streaming,
                                    chat=True,
                                    features_dict=workflow.features_dict,
                                    scheduler=self._scheduler,
                                    router=self._router,
                                )
                            ),
                            request_id=request_id,
                        )

                if invoke_from in {
                    InvokeFrom.SERVICE_API,
                    InvokeFrom.WEB_APP,
                    InvokeFrom.EXPLORE,
                    InvokeFrom.OPENAPI,
                }:
                    remote = selected_chatflow_request(
                        app=app_model,
                        workflow=workflow,
                        user=user,
                        args=args,
                        run_id=streamed_run_id if streaming and streamed_run_id else workflow_run_id,
                        generator_factory=lambda: AdvancedChatAppGenerator(
                            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=self._knowledge_retrieval
                        ),
                        invoke_from=invoke_from,
                        connection_context=connection_context,
                    )
                    if remote is not None:
                        _release_session_connection(session)
                        return rate_limit.generate(
                            AdvancedChatAppGenerator.convert_to_event_stream(
                                dispatch_remote(
                                    remote,
                                    streaming=streaming,
                                    chat=True,
                                    features_dict=workflow.features_dict,
                                    scheduler=self._scheduler,
                                    router=self._router,
                                )
                            ),
                            request_id=request_id,
                        )

                if streaming:
                    # Streaming mode: subscribe to SSE and enqueue the execution on first subscriber
                    payload = AppExecutionParams.new(
                        app_model=app_model,
                        workflow=workflow,
                        connection_context=connection_context,
                        user=user,
                        args=args,
                        invoke_from=invoke_from,
                        streaming=True,
                        call_depth=0,
                        workflow_run_id=streamed_run_id or workflow_run_id,
                    )
                    payload_json = payload.model_dump_json()

                    def on_subscribe():
                        workflow_based_app_execution_task.delay(payload_json)

                    on_subscribe = self._build_streaming_task_on_subscribe(on_subscribe)
                    return rate_limit.generate(
                        AdvancedChatAppGenerator.convert_to_event_stream(
                            AdvancedChatAppGenerator.retrieve_events(
                                AppMode.ADVANCED_CHAT,
                                payload.workflow_run_id,
                                on_subscribe=on_subscribe,
                                **idle_timeout,
                            ),
                        ),
                        request_id=request_id,
                    )

                # Blocking mode: run synchronously and return JSON instead of SSE
                # Keep behaviour consistent with WORKFLOW blocking branch.
                pause_config = PauseStateLayerConfig(
                    session_factory=session_factory.get_session_maker(),
                    state_owner_user_id=workflow.created_by,
                )
                advanced_generator = AdvancedChatAppGenerator(
                    execution_driver=WorkflowRunAgg.run,
                    knowledge_retrieval=self._knowledge_retrieval,
                )
                return rate_limit.generate(
                    advanced_generator.convert_to_event_stream(
                        advanced_generator.generate(
                            app_model=app_model,
                            workflow=workflow,
                            connection_context=connection_context,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            workflow_run_id=workflow_run_id,
                            streaming=False,
                            pause_state_config=pause_config,
                            session=session,
                        )
                    ),
                    request_id=request_id,
                )
            case AppMode.WORKFLOW:
                workflow_id = self._pinned_workflow_id(app_model, args, invoke_from)
                workflow = self._get_workflow(app_model, invoke_from, workflow_id, session=session)
                if invoke_from == InvokeFrom.DEBUGGER:
                    if not isinstance(user, Account):
                        raise ValueError("Builder tests require an Account.")
                    require_workflow_test_credentials(
                        app=app_model,
                        user=user,
                        workflow=workflow,
                        node_id=None,
                    )
                self._ensure_workflow_service_mode_available(workflow=workflow, invoke_from=invoke_from)
                workflow_run_id = str(uuid.uuid4())
                connection_context = (
                    prepare_web_connection_execution(app=app_model, user=user, workflow=workflow, args=args)
                    if invoke_from == InvokeFrom.WEB_APP
                    else prepare_installed_connection_execution(app=app_model, user=user, workflow=workflow, args=args)
                    if invoke_from == InvokeFrom.EXPLORE
                    else None
                )
                if invoke_from in {InvokeFrom.WEB_APP, InvokeFrom.EXPLORE}:
                    args = {
                        key: value
                        for key, value in args.items()
                        if key
                        not in {
                            "workflow_id",
                            "connection_revision",
                            "connections",
                            "_installed_app_id",
                            "_installed_workspace_id",
                        }
                    }
                if invoke_from == InvokeFrom.DEBUGGER and isinstance(user, Account):
                    remote = selected_draft_request(
                        app=app_model,
                        workflow=workflow,
                        generator_factory=lambda: WorkflowAppGenerator(
                            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=self._knowledge_retrieval
                        ),
                        account=user,
                        args=args,
                        run_id=streamed_run_id if streaming and streamed_run_id else workflow_run_id,
                        root_node_id=root_node_id,
                        connection_context=connection_context,
                    )
                    if remote is not None:
                        _release_session_connection(session)
                        return rate_limit.generate(
                            WorkflowAppGenerator.convert_to_event_stream(
                                dispatch_remote(
                                    remote,
                                    streaming=streaming,
                                    features_dict=workflow.features_dict,
                                    scheduler=self._scheduler,
                                    router=self._router,
                                )
                            ),
                            request_id=request_id,
                        )
                if (
                    invoke_from
                    in {
                        InvokeFrom.SERVICE_API,
                        InvokeFrom.WEB_APP,
                        InvokeFrom.EXPLORE,
                        InvokeFrom.OPENAPI,
                    }
                    and root_node_id is None
                ):
                    remote = selected_request(
                        app=app_model,
                        workflow=workflow,
                        user=user,
                        args=args,
                        run_id=streamed_run_id if streaming and streamed_run_id else workflow_run_id,
                        generator_factory=lambda: WorkflowAppGenerator(
                            execution_driver=WorkflowRunAgg.run, knowledge_retrieval=self._knowledge_retrieval
                        ),
                        invoke_from=invoke_from,
                        connection_context=connection_context,
                    )
                    if remote is not None:
                        _release_session_connection(session)
                        return rate_limit.generate(
                            WorkflowAppGenerator.convert_to_event_stream(
                                dispatch_remote(
                                    remote,
                                    streaming=streaming,
                                    features_dict=workflow.features_dict,
                                    scheduler=self._scheduler,
                                    router=self._router,
                                )
                            ),
                            request_id,
                        )
                if streaming:
                    payload = AppExecutionParams.new(
                        app_model=app_model,
                        workflow=workflow,
                        connection_context=connection_context,
                        user=user,
                        args=args,
                        invoke_from=invoke_from,
                        streaming=True,
                        call_depth=0,
                        root_node_id=root_node_id,
                        workflow_run_id=streamed_run_id or workflow_run_id,
                    )
                    payload_json = payload.model_dump_json()

                    def enqueue() -> None:
                        workflow_based_app_execution_task.delay(payload_json)

                    if (
                        invoke_from == InvokeFrom.SERVICE_API
                        and isinstance(user, EndUser)
                        and user.type == EndUserType.SERVICE_API
                        and workflow.version != Workflow.VERSION_DRAFT
                        and connection_context is None
                        and not args.get("files")
                    ):
                        request = workflow_request(
                            app=app_model,
                            workflow=workflow,
                            user=user,
                            args=args,
                            run_id=payload.workflow_run_id,
                            root_node_id=root_node_id,
                            call_depth=0,
                        )
                        starter = CeleryStarter(request, enqueue)

                        def start() -> None:
                            starter.start(request)

                        on_subscribe = self._build_streaming_task_on_subscribe(start)
                    else:
                        on_subscribe = self._build_streaming_task_on_subscribe(enqueue)
                    return rate_limit.generate(
                        WorkflowAppGenerator.convert_to_event_stream(
                            MessageBasedAppGenerator.retrieve_events(
                                AppMode.WORKFLOW,
                                payload.workflow_run_id,
                                on_subscribe=on_subscribe,
                                **idle_timeout,
                            ),
                        ),
                        request_id,
                    )

                pause_config = PauseStateLayerConfig(
                    session_factory=session_factory.get_session_maker(),
                    state_owner_user_id=workflow.created_by,
                )
                # A blocking run executes inside this call and opens its own sessions.
                _release_session_connection(session)
                return rate_limit.generate(
                    WorkflowAppGenerator.convert_to_event_stream(
                        generate_workflow(
                            WorkflowAppGenerator(
                                execution_driver=WorkflowRunAgg.run,
                                knowledge_retrieval=self._knowledge_retrieval,
                            ),
                            app_model=app_model,
                            workflow=workflow,
                            connection_context=connection_context,
                            user=user,
                            args=args,
                            invoke_from=invoke_from,
                            streaming=False,
                            root_node_id=root_node_id,
                            workflow_run_id=workflow_run_id,
                            call_depth=0,
                            pause_state_config=pause_config,
                        ),
                    ),
                    request_id,
                )
            case _:
                raise ValueError(f"Invalid app mode {app_model.mode}")

    @staticmethod
    def _ensure_workflow_service_mode_available(*, workflow: Workflow, invoke_from: InvokeFrom) -> None:
        if invoke_from in _MANUAL_WORKFLOW_INVOKE_SOURCES and workflow.has_trigger_node():
            raise TriggerWorkflowServiceModeUnavailableError()

    @staticmethod
    def get_max_active_requests(app: App) -> int:
        """Get the maximum number of active requests allowed for an app.

        Returns the smaller value between app's custom limit and global config limit.
        A value of 0 means infinite (no limit).

        Args:
            app: The App model instance

        Returns:
            The maximum number of active requests allowed

        Precondition: ``app`` has its invocation limits loaded.
        Postcondition: returns the strictest positive App/global limit, or zero
        when both limits are unlimited; no state is changed.
        """
        app_limit = app.max_active_requests or dify_config.APP_DEFAULT_ACTIVE_REQUESTS
        config_limit = dify_config.APP_MAX_ACTIVE_REQUESTS

        # Filter out infinite (0) values and return the minimum, or 0 if both are infinite
        limits = [limit for limit in [app_limit, config_limit] if limit > 0]
        return min(limits) if limits else 0

    @staticmethod
    def _get_max_active_requests(app: App) -> int:
        """Preserve the private compatibility entry point for existing callers.

        Precondition: ``app`` satisfies :meth:`get_max_active_requests`.
        Postcondition: returns the same limit as the public helper without side effects.
        """
        return AppGenerateService.get_max_active_requests(app)

    def generate_single_iteration(
        self,
        app_model: App,
        user: Account,
        node_id: str,
        args: Any,
        *,
        session: Session,
        streaming: bool = True,
    ):
        match app_model.mode:
            case AppMode.COMPLETION | AppMode.CHAT | AppMode.AGENT_CHAT:
                raise ValueError(f"Invalid app mode {app_model.mode}")
            case AppMode.ADVANCED_CHAT:
                workflow = self._get_workflow(app_model, InvokeFrom.DEBUGGER, session=session)
                require_workflow_test_credentials(
                    app=app_model,
                    user=user,
                    workflow=workflow,
                    node_id=node_id,
                )
                remote = selected_single_container_request(
                    app=app_model,
                    workflow=workflow,
                    account=user,
                    node_id=node_id,
                    args=args,
                    run_id=str(uuid.uuid4()),
                    execution_mode=RuntimeExecutionMode.SINGLE_ITERATION,
                )
                if remote is not None:
                    _release_session_connection(session)
                    return AdvancedChatAppGenerator.convert_to_event_stream(
                        dispatch_remote(
                            remote,
                            streaming=streaming,
                            scheduler=self._scheduler,
                            router=self._router,
                        )
                    )
                return AdvancedChatAppGenerator.convert_to_event_stream(
                    AdvancedChatAppGenerator(
                        execution_driver=WorkflowRunAgg.run,
                        knowledge_retrieval=self._knowledge_retrieval,
                    ).single_iteration_generate(
                        app_model=app_model,
                        workflow=workflow,
                        node_id=node_id,
                        user=user,
                        args=args,
                        streaming=streaming,
                        session=session,
                    )
                )
            case AppMode.WORKFLOW:
                workflow = self._get_workflow(app_model, InvokeFrom.DEBUGGER, session=session)
                require_workflow_test_credentials(
                    app=app_model,
                    user=user,
                    workflow=workflow,
                    node_id=node_id,
                )
                remote = selected_single_container_request(
                    app=app_model,
                    workflow=workflow,
                    account=user,
                    node_id=node_id,
                    args=args,
                    run_id=str(uuid.uuid4()),
                    execution_mode=RuntimeExecutionMode.SINGLE_ITERATION,
                )
                if remote is not None:
                    _release_session_connection(session)
                    return AdvancedChatAppGenerator.convert_to_event_stream(
                        dispatch_remote(
                            remote,
                            streaming=streaming,
                            scheduler=self._scheduler,
                            router=self._router,
                        )
                    )
                return AdvancedChatAppGenerator.convert_to_event_stream(
                    WorkflowAppGenerator(
                        execution_driver=WorkflowRunAgg.run,
                        knowledge_retrieval=self._knowledge_retrieval,
                    ).single_iteration_generate(
                        app_model=app_model,
                        workflow=workflow,
                        node_id=node_id,
                        user=user,
                        execution_identity=build_workflow_execution_identity(user),
                        args=args,
                        streaming=streaming,
                        session=session,
                    )
                )
            case AppMode.CHANNEL | AppMode.RAG_PIPELINE:
                raise ValueError(f"Invalid app mode {app_model.mode}")
            case _:
                raise ValueError(f"Invalid app mode {app_model.mode}")

    def generate_single_loop(
        self,
        app_model: App,
        user: Account,
        node_id: str,
        args: LoopNodeRunPayload,
        *,
        session: Session,
        streaming: bool = True,
    ):
        match app_model.mode:
            case AppMode.COMPLETION | AppMode.CHAT | AppMode.AGENT_CHAT:
                raise ValueError(f"Invalid app mode {app_model.mode}")
            case AppMode.ADVANCED_CHAT:
                workflow = self._get_workflow(app_model, InvokeFrom.DEBUGGER, session=session)
                require_workflow_test_credentials(
                    app=app_model,
                    user=user,
                    workflow=workflow,
                    node_id=node_id,
                )
                remote = selected_single_container_request(
                    app=app_model,
                    workflow=workflow,
                    account=user,
                    node_id=node_id,
                    args=args,
                    run_id=str(uuid.uuid4()),
                    execution_mode=RuntimeExecutionMode.SINGLE_LOOP,
                )
                if remote is not None:
                    _release_session_connection(session)
                    return AdvancedChatAppGenerator.convert_to_event_stream(
                        dispatch_remote(
                            remote,
                            streaming=streaming,
                            scheduler=self._scheduler,
                            router=self._router,
                        )
                    )
                return AdvancedChatAppGenerator.convert_to_event_stream(
                    AdvancedChatAppGenerator(
                        execution_driver=WorkflowRunAgg.run,
                        knowledge_retrieval=self._knowledge_retrieval,
                    ).single_loop_generate(
                        app_model=app_model,
                        workflow=workflow,
                        node_id=node_id,
                        user=user,
                        args=args,
                        streaming=streaming,
                        session=session,
                    )
                )
            case AppMode.WORKFLOW:
                workflow = self._get_workflow(app_model, InvokeFrom.DEBUGGER, session=session)
                require_workflow_test_credentials(
                    app=app_model,
                    user=user,
                    workflow=workflow,
                    node_id=node_id,
                )
                remote = selected_single_container_request(
                    app=app_model,
                    workflow=workflow,
                    account=user,
                    node_id=node_id,
                    args=args,
                    run_id=str(uuid.uuid4()),
                    execution_mode=RuntimeExecutionMode.SINGLE_LOOP,
                )
                if remote is not None:
                    _release_session_connection(session)
                    return AdvancedChatAppGenerator.convert_to_event_stream(
                        dispatch_remote(
                            remote,
                            streaming=streaming,
                            scheduler=self._scheduler,
                            router=self._router,
                        )
                    )
                return AdvancedChatAppGenerator.convert_to_event_stream(
                    WorkflowAppGenerator(
                        execution_driver=WorkflowRunAgg.run,
                        knowledge_retrieval=self._knowledge_retrieval,
                    ).single_loop_generate(
                        app_model=app_model,
                        workflow=workflow,
                        node_id=node_id,
                        user=user,
                        execution_identity=build_workflow_execution_identity(user),
                        args=args,
                        streaming=streaming,
                        session=session,
                    )
                )
            case AppMode.CHANNEL | AppMode.RAG_PIPELINE:
                raise ValueError(f"Invalid app mode {app_model.mode}")
            case _:
                raise ValueError(f"Invalid app mode {app_model.mode}")

    @classmethod
    def _get_workflow(
        cls,
        app_model: App,
        invoke_from: InvokeFrom,
        workflow_id: str | None = None,
        *,
        session: Session,
    ) -> Workflow:
        """Select an owned workflow and validate its Service API execution policy.

        Use the caller's session and the requested published version, or the
        app's draft for Debugger and current publication otherwise. Return the
        selected workflow unchanged. Invalid/missing versions retain their
        existing errors; Service API personal-auth graphs are rejected before
        any graph execution or streaming task is scheduled.
        """
        workflow_service = WorkflowService()

        # If workflow_id is specified, get the specific workflow version
        if workflow_id:
            try:
                _ = uuid.UUID(workflow_id)
            except ValueError as caught_error:
                raise WorkflowIdFormatError(f"Invalid workflow_id format: '{workflow_id}'. ") from caught_error
            workflow = workflow_service.get_published_workflow_by_id(
                app_model=app_model, workflow_id=workflow_id, session=session
            )
            if not workflow:
                raise WorkflowNotFoundError(f"Workflow not found with id: {workflow_id}")
        elif invoke_from == InvokeFrom.DEBUGGER:
            # fetch draft workflow by app_model
            workflow = workflow_service.get_draft_workflow(app_model=app_model, session=session)

            if not workflow:
                raise ValueError("Workflow not initialized")
        else:
            # fetch published workflow by app_model
            workflow = workflow_service.get_published_workflow(app_model=app_model, session=session)

            if not workflow:
                raise WorkflowNotPublishedError()

        if invoke_from == InvokeFrom.SERVICE_API:
            require_service_api_end_user_workflow_access(workflow.graph_dict)

        return workflow
