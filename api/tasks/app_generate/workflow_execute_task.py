import contextlib
import errno
import logging
import sys
import uuid
from collections.abc import Generator, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import Annotated, Any

from celery import Task, shared_task
from flask import current_app, json
from pydantic import BaseModel, Discriminator, Field, Tag
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from context.connection_execution import ConnectionExecutionContext
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
from core.app.apps.execution_coordinator import clear_app_task_cancellation_signals
from core.app.apps.message_based_app_generator import MessageBasedAppGenerator
from core.app.apps.streaming_utils import STREAM_COMPLETE_SIGNAL
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    WorkflowAppGenerateEntity,
)
from core.app.entities.task_entities import WorkflowFinishStreamResponse, WorkflowStartStreamResponse
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig, WorkflowResumptionContext
from core.app.layers.trigger_post_layer import TriggerPostLayer
from enums.creator import CreatorUserRole
from extensions.ext_database import db
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
from graphon.entities import WorkflowStartReason
from graphon.enums import WorkflowExecutionStatus
from graphon.runtime import RuntimeState
from libs.datetime_utils import naive_utc_now
from libs.flask_utils import set_login_user
from libs.helper import to_timestamp
from models.account import Account
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, AppMode, Conversation, EndUser, Message
from models.workflow import Workflow, WorkflowNodeExecutionTriggeredFrom, WorkflowRun
from repositories.end_user_connection_repository import EndUserConnectionRepository
from repositories.sqlalchemy_api_workflow_run_repository import WorkflowRunNotPausedError
from repositories.sqlalchemy_workflow_trigger_log_repository import SQLAlchemyWorkflowTriggerLogRepository
from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
from repositories.workflow.definition_repository import workflow_from_snapshot
from repositories.workflow.execution_write_repository import WorkflowExecutionWriteRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app_definition_query_service import (
    ServiceApiEndUserAuthError,
    require_service_api_end_user_workflow_access,
)
from services.app_task_service import AppTaskService
from services.end_user_connection_execution_adapters import validate_connection_execution
from services.end_user_connections.errors import ConnectionError, ConnectionIdentityError, ConnectionRequiredError
from services.errors.workflow_service import WorkflowDebugReservationExpiredError
from services.file_adapters import build_file_service
from services.human_input_v2.submission_service import HumanInputSubmissionService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.debug_cancellation import DebugExecutionCancellation
from services.workflow.debug_worker_lease import keep_debug_worker_alive
from services.workflow.tool_credentials import requires_end_user_connections
from services.workflow_execution_identity import build_workflow_execution_identity
from services.workflow_run_agg import WorkflowRunAgg
from services.workflow_test_execution import require_workflow_test_credentials
from tasks.workflow_execution_contract import RESUME_APP_EXECUTION_TASK, WORKFLOW_BASED_APP_EXECUTION_QUEUE

logger = logging.getLogger(__name__)


class _UserType(StrEnum):
    ACCOUNT = "account"
    END_USER = "end_user"


class _Account(BaseModel):
    TYPE: _UserType = _UserType.ACCOUNT

    user_id: str


class _EndUser(BaseModel):
    TYPE: _UserType = _UserType.END_USER
    end_user_id: str


def _get_user_type_descriminator(value: Any):
    match value:
        case _Account() | _EndUser():
            return value.TYPE
        case dict():
            user_type_str = value.get("TYPE")
            if user_type_str is None:
                return None
            try:
                user_type = _UserType(user_type_str)
            except ValueError:
                return None
            return user_type
        case _:
            # return None if the discriminator value isn't found
            return None


type User = Annotated[
    (Annotated[_Account, Tag(_UserType.ACCOUNT)] | Annotated[_EndUser, Tag(_UserType.END_USER)]),
    Discriminator(_get_user_type_descriminator),
]


class AppExecutionParams(BaseModel):
    app_id: str
    workflow_id: str
    tenant_id: str
    app_mode: AppMode = AppMode.ADVANCED_CHAT
    user: User
    args: Mapping[str, Any]
    connection_context: ConnectionExecutionContext | None = None

    invoke_from: InvokeFrom
    streaming: bool = True
    call_depth: int = 0
    root_node_id: str | None = None
    workflow_snapshot: WorkflowSnapshot | None = Field(default=None, repr=False)
    workflow_run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))

    @classmethod
    def new(
        cls,
        app_model: App,
        workflow: Workflow | WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
        call_depth: int = 0,
        root_node_id: str | None = None,
        workflow_run_id: str | None = None,
        connection_context: ConnectionExecutionContext | None = None,
        workflow_snapshot: WorkflowSnapshot | None = None,
    ):
        user_params: _Account | _EndUser
        match user:
            case Account():
                user_params = _Account(user_id=user.id)
            case EndUser():
                user_params = _EndUser(end_user_id=user.id)
            case _:
                raise AssertionError("this statement should be unreachable.")
        return cls(
            app_id=app_model.id,
            workflow_id=workflow.id,
            workflow_snapshot=workflow_snapshot,
            tenant_id=app_model.tenant_id,
            app_mode=AppMode.value_of(app_model.mode),
            user=user_params,
            args=args,
            connection_context=connection_context,
            invoke_from=invoke_from,
            streaming=streaming,
            call_depth=call_depth,
            root_node_id=root_node_id,
            workflow_run_id=workflow_run_id or str(uuid.uuid4()),
        )


class _AppRunner:
    def __init__(
        self,
        session_factory: sessionmaker | Engine,
        exec_params: AppExecutionParams,
        *,
        knowledge_retrieval: KnowledgeRetriever,
    ):
        if isinstance(session_factory, Engine):
            session_factory = sessionmaker(bind=session_factory)
        self._session_factory = session_factory
        self._exec_params = exec_params
        self._cancellation: DebugExecutionCancellation | None = None
        self._knowledge_retrieval = knowledge_retrieval

    @contextlib.contextmanager
    def _session(self):
        with self._session_factory(expire_on_commit=False) as session, session.begin():
            yield session

    @contextlib.contextmanager
    def _setup_flask_context(self, user: Account | EndUser):
        flask_app = current_app._get_current_object()  # type: ignore
        with flask_app.app_context():
            set_login_user(user)
            yield

    def run(self):
        self._validated_snapshot = False
        self._execution_finalized = False
        try:
            return self._run()
        except WorkflowDebugReservationExpiredError as error:
            if self._exec_params.streaming and not self._validated_snapshot:
                _publish_failed_workflow_terminal_events(exc=error, exec_params=self._exec_params)
            raise
        finally:
            if self._validated_snapshot:
                self._finalize_debug_run(None)

    def _finalize_debug_run(self, status: WorkflowExecutionStatus | None) -> None:
        """Commit the outcome before a subscriber can resume or retry the run."""
        if self._execution_finalized:
            return
        if self._cancellation is not None:
            self._cancellation.finish()
        params = self._exec_params
        owner = params.user
        assert isinstance(owner, _Account)
        result = WorkflowExecutionWriteRepository(self._session_factory).finish(
            tenant_id=params.tenant_id,
            app_id=params.app_id,
            workflow_id=params.workflow_id,
            execution_id=params.workflow_run_id,
            status=status,
        )
        self._execution_finalized = True
        if result is not None and result.is_ended():
            from extensions.application_services.agent_retirement import WorkflowExecutionRetirement

            try:
                WorkflowExecutionRetirement.retire_finished_execution(
                    sessions=self._session_factory,
                    tenant_id=params.tenant_id,
                    app_id=params.app_id,
                    workflow_id=params.workflow_id,
                    execution_id=params.workflow_run_id,
                    account_id=owner.user_id,
                    delete_unstarted=False,
                )
            except Exception:
                logger.exception("Retaining debug reservation for cleanup retry: %s", params.workflow_run_id)

    def _debug_events(self, events: Generator) -> Generator:
        with contextlib.closing(events):
            for event in events:
                name = _get_event_name(event)
                if name == "workflow_paused":
                    self._finalize_debug_run(WorkflowExecutionStatus.PAUSED)
                elif name == "workflow_finished":
                    data = _get_event_data(event) or {}
                    self._finalize_debug_run(WorkflowExecutionStatus(data.get("data", {}).get("status", "failed")))
                yield event

    def _run(self):
        exec_params = self._exec_params
        completed_run: WorkflowRun | None = None
        completed_creator: Account | EndUser | None = None
        with self._session() as session:
            snapshot = exec_params.workflow_snapshot
            reserved_run = None
            if snapshot is not None and snapshot.execution_id is not None:
                reserved_run = session.scalar(
                    select(WorkflowRun)
                    .where(
                        WorkflowRun.id == exec_params.workflow_run_id,
                        WorkflowRun.tenant_id == exec_params.tenant_id,
                        WorkflowRun.app_id == exec_params.app_id,
                        WorkflowRun.workflow_id == exec_params.workflow_id,
                    )
                    .with_for_update()
                )
                if (
                    reserved_run is None
                    or not isinstance(exec_params.user, _Account)
                    or reserved_run.created_by != exec_params.user.user_id
                    or reserved_run.triggered_from != WorkflowRunTriggeredFrom.DEBUGGING
                    or (
                        snapshot.execution_id,
                        snapshot.tenant_id,
                        snapshot.app_id,
                        snapshot.id,
                    )
                    != (reserved_run.id, reserved_run.tenant_id, reserved_run.app_id, reserved_run.workflow_id)
                ):
                    raise ValueError("Workflow snapshot does not belong to this debugger invocation")
            persisted_workflow = session.get(Workflow, exec_params.workflow_id)
            if persisted_workflow is None:
                logger.warning("Workflow %s not found for execution", exec_params.workflow_id)
                return None
            app = session.get(App, persisted_workflow.app_id)
            if app is None:
                logger.warning("App %s not found for workflow %s", persisted_workflow.app_id, exec_params.workflow_id)
                return None

            snapshot = exec_params.workflow_snapshot
            if snapshot is not None:
                if (
                    (snapshot.execution_id is not None and snapshot.execution_id != exec_params.workflow_run_id)
                    or not isinstance(exec_params.user, _Account)
                    or not exec_params.streaming
                    or exec_params.invoke_from != InvokeFrom.DEBUGGER
                    or exec_params.app_mode != AppMode.WORKFLOW
                    or app.mode != AppMode.WORKFLOW
                    or (persisted_workflow.id, persisted_workflow.tenant_id, persisted_workflow.app_id)
                    != (exec_params.workflow_id, exec_params.tenant_id, exec_params.app_id)
                    or (snapshot.id, snapshot.tenant_id, snapshot.app_id)
                    != (persisted_workflow.id, app.tenant_id, app.id)
                ):
                    raise ValueError("Workflow snapshot does not belong to this debugger invocation")
                workflow = workflow_from_snapshot(snapshot)
                if reserved_run is not None:
                    workflow = workflow_from_snapshot(replace(snapshot, graph=reserved_run.graph or snapshot.graph))
                    if WorkflowDebugReservationRepository.claim(session, reserved_run, naive_utc_now()):
                        self._validated_snapshot = True
                    else:
                        completed_run = reserved_run
                        self._execution_finalized = True
                        if exec_params.streaming:
                            completed_creator = _resolve_user_for_run(session, reserved_run)
            else:
                workflow = persisted_workflow

        if completed_run is not None:
            # Redelivery never claims a lease, runs the engine, or repeats cleanup.
            # Replay the stored outcome after releasing the read transaction,
            # including failures recorded by expiry recovery before worker startup.
            if completed_creator is not None and completed_run.finished_at is not None:
                response = WorkflowResponseConverter.workflow_run_result_to_finish_response(
                    task_id=exec_params.workflow_run_id,
                    workflow_run=completed_run,
                    creator_user=completed_creator,
                )
                topic = MessageBasedAppGenerator.get_response_topic(exec_params.app_mode, exec_params.workflow_run_id)
                topic.publish(json.dumps(response.model_dump(mode="json"), ensure_ascii=False).encode())
            return None

        with (
            keep_debug_worker_alive(
                WorkflowDebugReservationRepository(self._session_factory),
                tenant_id=exec_params.tenant_id,
                app_id=exec_params.app_id,
                workflow_id=exec_params.workflow_id,
                execution_id=exec_params.workflow_run_id,
            )
            if self._validated_snapshot
            else contextlib.nullcontext()
        ) as self._cancellation:
            pause_config = PauseStateLayerConfig(
                session_factory=self._session_factory,
                state_owner_user_id=workflow.created_by,
            )

            user = self._resolve_user()

            with (
                self._setup_flask_context(user),
                self._session_factory(expire_on_commit=False) as session,
            ):
                try:
                    response = self._run_app(
                        app=app,
                        workflow=workflow,
                        user=user,
                        pause_state_config=pause_config,
                        session=session,
                    )
                except Exception as exc:
                    if exec_params.streaming:
                        _publish_failed_workflow_terminal_events(
                            exc=exc,
                            exec_params=exec_params,
                        )
                    raise

                if not exec_params.streaming:
                    return response

                assert isinstance(response, Generator)
                _publish_streaming_response(
                    self._debug_events(response) if self._validated_snapshot else response,
                    exec_params.workflow_run_id,
                    exec_params.app_mode,
                    exec_params.workflow_id,
                    exec_params.args.get("inputs", {}),
                    WorkflowStartReason.INITIAL,
                )

    def _run_app(
        self,
        *,
        app: App,
        workflow: Workflow,
        user: Account | EndUser,
        pause_state_config: PauseStateLayerConfig,
        session: Session,
    ):
        """Execute the reconstructed workflow only after validating its invocation policy.

        Service API personal-auth graphs fail before generator dispatch. Existing
        WebApp, Explore and Debugger credential checks remain authoritative for
        their surfaces; no credentials or workflow state change on policy denial.
        """
        exec_params = self._exec_params
        if exec_params.invoke_from == InvokeFrom.SERVICE_API:
            require_service_api_end_user_workflow_access(workflow.graph_dict)
        if (
            exec_params.invoke_from == InvokeFrom.EXPLORE
            and requires_end_user_connections(workflow.graph_dict)
            and exec_params.connection_context is None
        ):
            raise ConnectionRequiredError()
        if (
            exec_params.connection_context is not None
            and exec_params.connection_context.workspace is not None
            and exec_params.invoke_from != InvokeFrom.EXPLORE
        ):
            raise ConnectionIdentityError()
        if exec_params.invoke_from == InvokeFrom.DEBUGGER:
            if not isinstance(user, Account):
                raise ValueError("Builder tests require an Account.")
            require_workflow_test_credentials(
                app=app,
                user=user,
                workflow=workflow,
                node_id=None,
            )
        if exec_params.connection_context is not None:
            validate_connection_execution(
                exec_params.connection_context,
                app=app,
                user=user,
                workflow=workflow,
                conversation_id=exec_params.args.get("conversation_id"),
                repository=EndUserConnectionRepository(session_factory=self._session_factory),
            )
        if exec_params.app_mode == AppMode.ADVANCED_CHAT:
            return AdvancedChatAppGenerator(
                execution_driver=WorkflowRunAgg.run, knowledge_retrieval=self._knowledge_retrieval
            ).generate(
                app_model=app,
                workflow=workflow,
                user=user,
                args=exec_params.args,
                connection_context=exec_params.connection_context,
                invoke_from=exec_params.invoke_from,
                streaming=exec_params.streaming,
                workflow_run_id=exec_params.workflow_run_id,
                pause_state_config=pause_state_config,
                session=session,
            )
        if exec_params.app_mode == AppMode.WORKFLOW:
            return WorkflowAppGenerator(
                debug_workflow=workflow if exec_params.workflow_snapshot is not None else None,
                cancellation=self._cancellation,
                execution_driver=WorkflowRunAgg.run,
                knowledge_retrieval=self._knowledge_retrieval,
            ).generate(
                app_model=app,
                workflow=workflow,
                user=user,
                execution_identity=build_workflow_execution_identity(user),
                args=exec_params.args,
                connection_context=exec_params.connection_context,
                invoke_from=exec_params.invoke_from,
                streaming=exec_params.streaming,
                call_depth=exec_params.call_depth,
                root_node_id=exec_params.root_node_id,
                workflow_run_id=exec_params.workflow_run_id,
                pause_state_config=pause_state_config,
            )

        logger.error("Unsupported app mode for execution: %s", exec_params.app_mode)
        return None

    def _resolve_user(self) -> Account | EndUser:
        user_params = self._exec_params.user

        match user_params:
            case _EndUser():
                with self._session() as session:
                    return session.get(EndUser, user_params.end_user_id)
            case _Account():
                with self._session() as session:
                    user: Account = session.get(Account, user_params.user_id)
                return user
            case _:
                raise AssertionError(f"user should only be _Account or _EndUser, got {type(user_params)}")


def _resolve_user_for_run(session: Session, workflow_run: WorkflowRun) -> Account | EndUser | None:
    role = CreatorUserRole(workflow_run.created_by_role)
    if role == CreatorUserRole.ACCOUNT:
        return session.get(Account, workflow_run.created_by)

    return session.get(EndUser, workflow_run.created_by)


def _publish_failed_workflow_terminal_events(exc: Exception, exec_params: AppExecutionParams) -> None:
    """Publish synthetic workflow lifecycle events for pre-runtime failures.

    Early failures can happen before the app generator creates a task entity or
    emits any workflow queue events. In that window SSE consumers still need a
    normal terminal event to close their state machines, so we synthesize a
    minimal `workflow_started -> workflow_finished(failed)` sequence here.

    `workflow_run_id` is reused as a synthetic `task_id` because no application
    task id exists yet on this failure path.
    """
    timestamp = to_timestamp(naive_utc_now())
    assert timestamp is not None

    topic = MessageBasedAppGenerator.get_response_topic(exec_params.app_mode, exec_params.workflow_run_id)
    started_payload = WorkflowStartStreamResponse(
        task_id=exec_params.workflow_run_id,
        workflow_run_id=exec_params.workflow_run_id,
        data=WorkflowStartStreamResponse.Data(
            id=exec_params.workflow_run_id,
            workflow_id=exec_params.workflow_id,
            inputs=exec_params.args.get("inputs", {}),
            created_at=timestamp,
            reason=WorkflowStartReason.INITIAL,
        ),
    )
    topic.publish(json.dumps(started_payload.model_dump(mode="json"), ensure_ascii=False).encode())

    finished_payload = WorkflowFinishStreamResponse(
        task_id=exec_params.workflow_run_id,
        workflow_run_id=exec_params.workflow_run_id,
        data=WorkflowFinishStreamResponse.Data(
            id=exec_params.workflow_run_id,
            workflow_id=exec_params.workflow_id,
            status=WorkflowExecutionStatus.FAILED,
            outputs=None,
            error=str(exc),
            elapsed_time=0.0,
            total_tokens=0,
            total_steps=0,
            created_by={},
            created_at=timestamp,
            finished_at=timestamp,
            exceptions_count=1,
            files=[],
        ),
    )
    topic.publish(json.dumps(finished_payload.model_dump(mode="json"), ensure_ascii=False).encode())


def _get_event_data(event: str | Mapping[str, Any] | BaseModel) -> Mapping[str, Any] | None:
    if isinstance(event, BaseModel):
        # Temporary compatibility for legacy BaseModel stream events; remove after confirming generators always emit
        # str / Mapping responses.
        return event.model_dump()
    if isinstance(event, Mapping):
        return event
    return None


def _get_event_name(event: str | Mapping[str, Any] | BaseModel) -> str | None:
    event_data = _get_event_data(event)
    if event_data is None:
        return None

    event_name = event_data.get("event")
    if event_name is None:
        return None
    return str(event_name)


def _get_task_id(event: str | Mapping[str, Any] | BaseModel) -> str | None:
    event_data = _get_event_data(event)
    if event_data is None:
        return None

    task_id = event_data.get("task_id")
    return task_id if isinstance(task_id, str) and task_id else None


def _get_error_message(event: str | Mapping[str, Any] | BaseModel) -> str | None:
    event_data = _get_event_data(event)
    if event_data is None:
        return None

    message = event_data.get("message")
    return message if isinstance(message, str) and message else None


def _discard_publish_broken_pipe(exc: OSError | RedisConnectionError, previous: BaseException | None) -> bool:
    """Release tracebacks for a direct EPIPE or one wrapped by plain Redis connection errors.

    Redis can reconnect while handling an old pipe error. A more specific Redis error or
    a different socket error explains that new failure and must propagate unchanged.
    A fallback publish runs inside the original failure's handler. Its implicit context
    must not turn that original failure into evidence of a broken Redis connection.
    """
    current: BaseException | None = exc
    seen: set[int] = set()
    chain: list[BaseException] = []
    while current is not None and current is not previous and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        if isinstance(current, BrokenPipeError) or (isinstance(current, OSError) and current.errno == errno.EPIPE):
            for error in chain:
                error.__traceback__ = None
            return True
        if type(current) is not RedisConnectionError:
            return False
        current = (
            current.__cause__
            if current.__cause__ is not None
            else (None if current.__suppress_context__ else current.__context__)
        )
    return False


def _publish_streaming_response(
    response_stream: Iterable[str | Mapping[str, Any] | BaseModel],
    workflow_run_id: str | uuid.UUID,
    app_mode: AppMode,
    workflow_id: str,
    inputs: Mapping[str, Any],
    started_reason: WorkflowStartReason,
) -> None:
    """Publish app stream events in order and terminate successful or broken streams.

    Accept runtime events for the given app mode and run. A normally exhausted Advanced Chat
    stream with a published message end, no workflow start, and no errors completes through an
    internal transport signal after all output is published. It must not invent a workflow run.
    Other streams require a workflow terminal event; missing terminals produce a failed fallback.
    A broken pipe drops only that publication so the generator can still save the message.
    Iteration and other publish errors produce a fallback when possible, then propagate.
    """
    normalized_workflow_run_id = str(workflow_run_id)

    def _publish(payload: bytes) -> bool:
        """Publish once, returning False only for a broken pipe. Propagate all other errors."""
        previous = sys.exception()
        try:
            topic.publish(payload)
        except (OSError, RedisConnectionError) as exc:
            if not _discard_publish_broken_pipe(exc, previous):
                raise
            logger.warning("Broken pipe publishing stream event for workflow run %s", normalized_workflow_run_id)
            return False
        return True

    def _publish_failed_terminal_event(error_message: str, task_id: str, publish_started: bool) -> None:
        """Attempt each missing lifecycle event once, even if the fallback start hits a broken pipe."""
        timestamp = to_timestamp(naive_utc_now())
        assert timestamp is not None

        if publish_started:
            started_payload = WorkflowStartStreamResponse(
                task_id=task_id,
                workflow_run_id=normalized_workflow_run_id,
                data=WorkflowStartStreamResponse.Data(
                    id=normalized_workflow_run_id,
                    workflow_id=workflow_id,
                    inputs=inputs,
                    created_at=timestamp,
                    reason=started_reason,
                ),
            )
            _publish(
                json.dumps(
                    started_payload.model_dump(mode="json", fallback=str),
                    ensure_ascii=False,
                ).encode()
            )

        finished_payload = WorkflowFinishStreamResponse(
            task_id=task_id,
            workflow_run_id=normalized_workflow_run_id,
            data=WorkflowFinishStreamResponse.Data(
                id=normalized_workflow_run_id,
                workflow_id=workflow_id,
                status=WorkflowExecutionStatus.FAILED,
                outputs=None,
                error=error_message,
                elapsed_time=0.0,
                total_tokens=0,
                total_steps=0,
                created_by={},
                created_at=timestamp,
                finished_at=timestamp,
                exceptions_count=1,
                files=[],
            ),
        )
        _publish(json.dumps(finished_payload.model_dump(mode="json"), ensure_ascii=False).encode())

    terminal_events = {"workflow_finished", "workflow_paused"}
    unexpected_stream_end_message = "Workflow stream ended without a terminal event"
    topic = MessageBasedAppGenerator.get_response_topic(app_mode, normalized_workflow_run_id)
    started_published = False
    terminal_published = False
    message_end_published = False
    can_complete_direct_reply = app_mode == AppMode.ADVANCED_CHAT
    last_task_id = normalized_workflow_run_id
    stream_error_message: str | None = None

    try:
        for event in response_stream:
            event_name = _get_event_name(event)
            task_id = _get_task_id(event)
            if task_id is not None:
                last_task_id = task_id

            try:
                if isinstance(event, BaseModel):
                    payload = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
                else:
                    payload = json.dumps(event, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                can_complete_direct_reply = False
                logger.exception("error while encoding event")
                continue

            published = _publish(payload.encode())

            # Even an undelivered workflow event rules out a direct reply.
            if event_name == "workflow_started":
                can_complete_direct_reply = False
                started_published = started_published or published
            elif event_name in terminal_events:
                can_complete_direct_reply = False
                terminal_published = terminal_published or published
            elif event_name == "message_end":
                message_end_published = message_end_published or published
            elif event_name == "error":
                can_complete_direct_reply = False
                stream_error_message = _get_error_message(event) or stream_error_message

        if can_complete_direct_reply and message_end_published and _publish(STREAM_COMPLETE_SIGNAL):
            return
    except Exception as exc:
        if not terminal_published:
            logger.exception(
                "Workflow stream for run %s failed before terminal event; publishing fallback terminal event",
                normalized_workflow_run_id,
            )
            _publish_failed_terminal_event(
                error_message=str(exc) or exc.__class__.__name__,
                task_id=last_task_id,
                publish_started=not started_published,
            )
        raise

    if not terminal_published:
        logger.warning(
            "Workflow stream for run %s ended without a terminal event; publishing fallback terminal event",
            normalized_workflow_run_id,
        )
        _publish_failed_terminal_event(
            error_message=stream_error_message or unexpected_stream_end_message,
            task_id=last_task_id,
            publish_started=not started_published,
        )


@shared_task(queue=WORKFLOW_BASED_APP_EXECUTION_QUEUE)
def workflow_based_app_execution_task(
    payload: str,
) -> Mapping[str, Any] | None:
    from extensions.ext_application_services import application_services

    exec_params = AppExecutionParams.model_validate_json(payload)

    logger.info("workflow_based_app_execution_task run with params: %s", exec_params)

    runner = _AppRunner(
        db.engine,
        exec_params=exec_params,
        knowledge_retrieval=application_services().knowledge.retrieval,
    )
    return runner.run()


class WorkflowTriggerPublicationError(RuntimeError):
    """Retry only the persisted result projection, never workflow execution."""


def _reconcile_trigger_result(
    sessions: sessionmaker[Session],
    workflow_run_id: str,
    *,
    include_paused: bool = False,
    retry_on_error: bool = True,
) -> bool:
    try:
        with sessions.begin() as session:
            return SQLAlchemyWorkflowTriggerLogRepository(session).reconcile_published_run_result(
                workflow_run_id,
                include_paused=include_paused,
            )
    except Exception as error:
        if not retry_on_error:
            # A pre-resume read failure has not executed the accepted command.
            # Do not turn its next delivery into projection-only work.
            raise
        raise WorkflowTriggerPublicationError(f"Cannot publish workflow result: {workflow_run_id}") from error


def _resume_app_execution(
    payload: dict[str, Any],
    *,
    knowledge_retrieval: KnowledgeRetriever,
    reconcile_only: bool = False,
) -> None:
    """Restore the saved run and its original workflow entry before claiming the pause."""
    workflow_run_id = payload["workflow_run_id"]

    session_factory = sessionmaker(bind=db.engine, expire_on_commit=False)
    if _reconcile_trigger_result(
        session_factory, workflow_run_id, include_paused=reconcile_only, retry_on_error=reconcile_only
    ):
        return
    if reconcile_only:
        raise WorkflowTriggerPublicationError(f"Workflow result is not yet ready: {workflow_run_id}")
    workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker=session_factory)

    pause_entity = workflow_run_repo.get_workflow_pause(workflow_run_id)
    if pause_entity is None:
        logger.warning("No pause entity found for workflow run %s", workflow_run_id)
        return

    try:
        resumption_context = WorkflowResumptionContext.loads(pause_entity.get_state().decode())
        graph_runtime_state = RuntimeState.from_snapshot(resumption_context.serialized_graph_runtime_state)
        response_stream_filter = resumption_context.get_response_stream_filter()
    except Exception:
        logger.exception("Failed to load resumption context for workflow run %s", workflow_run_id)
        raise

    generate_entity = resumption_context.get_generate_entity()

    conversation = None
    message = None
    with Session(db.engine, expire_on_commit=False) as session:
        workflow_run = session.get(WorkflowRun, workflow_run_id)
        if workflow_run is None:
            logger.warning("Workflow run %s not found during resume", workflow_run_id)
            return

        workflow = session.get(Workflow, workflow_run.workflow_id)
        if workflow is None:
            logger.warning("Workflow %s not found during resume", workflow_run.workflow_id)
            return

        app_model = session.get(App, workflow_run.app_id)
        if app_model is None:
            logger.warning("App %s not found during resume", workflow_run.app_id)
            return

        user = _resolve_user_for_run(session, workflow_run)
        if user is None:
            logger.warning("User %s not found for workflow run %s", workflow_run.created_by, workflow_run_id)
            return

        if isinstance(generate_entity, AdvancedChatAppGenerateEntity):
            if generate_entity.conversation_id is None:
                logger.warning("Conversation id missing in resumption context for workflow run %s", workflow_run_id)
                return

            conversation = session.get(Conversation, generate_entity.conversation_id)
            if conversation is None:
                logger.warning(
                    "Conversation %s not found for workflow run %s", generate_entity.conversation_id, workflow_run_id
                )
                return

            message = session.scalar(
                select(Message)
                .where(
                    Message.conversation_id == conversation.id,
                    Message.workflow_run_id == workflow_run_id,
                )
                .order_by(Message.created_at.desc())
                .limit(1)
            )
            if message is None:
                logger.warning("Message not found for workflow run %s", workflow_run_id)
                return

    if not isinstance(generate_entity, (AdvancedChatAppGenerateEntity, WorkflowAppGenerateEntity)):
        logger.error(
            "Unsupported resumption entity for workflow run %s (found %s)",
            workflow_run_id,
            type(generate_entity),
        )
        return

    if (
        generate_entity.connection_context is not None
        or workflow_run.connection_context is not None
        or (generate_entity.invoke_from == InvokeFrom.EXPLORE and requires_end_user_connections(workflow.graph_dict))
        or (
            generate_entity.invoke_from == InvokeFrom.SERVICE_API and requires_end_user_connections(workflow.graph_dict)
        )
    ):
        try:
            if generate_entity.invoke_from == InvokeFrom.SERVICE_API:
                require_service_api_end_user_workflow_access(workflow.graph_dict)
            if workflow_run.connection_context is not None:
                try:
                    generate_entity.connection_context = ConnectionExecutionContext.model_validate_json(
                        workflow_run.connection_context
                    )
                except ValueError:
                    raise ConnectionIdentityError() from None
            if generate_entity.connection_context is None:
                raise ConnectionRequiredError()
            if (
                generate_entity.connection_context.workspace is not None
                and generate_entity.invoke_from != InvokeFrom.EXPLORE
            ):
                raise ConnectionIdentityError()
            validate_connection_execution(
                generate_entity.connection_context,
                app=app_model,
                user=user,
                workflow=workflow,
                conversation_id=(
                    generate_entity.conversation_id
                    if isinstance(generate_entity, AdvancedChatAppGenerateEntity)
                    else None
                ),
                repository=EndUserConnectionRepository(session_factory=session_factory),
            )
        except (ConnectionError, ServiceApiEndUserAuthError) as exc:
            failed_run = workflow_run_repo.fail_workflow_pause(
                tenant_id=workflow_run.tenant_id,
                app_id=workflow_run.app_id,
                workflow_run_id=workflow_run_id,
                pause_id=pause_entity.id,
                error=str(exc),
            )
            if failed_run is not None:
                response = WorkflowResponseConverter.workflow_run_result_to_finish_response(
                    task_id=generate_entity.task_id, workflow_run=failed_run, creator_user=user
                )
                app_mode = (
                    AppMode.ADVANCED_CHAT
                    if isinstance(generate_entity, AdvancedChatAppGenerateEntity)
                    else AppMode.WORKFLOW
                )
                topic = MessageBasedAppGenerator.get_response_topic(app_mode, workflow_run_id)
                topic.publish(response.model_dump_json().encode())
                try:
                    workflow_run_repo.delete_workflow_pause(pause_entity)
                except Exception:
                    logger.exception("Failed to clean rejected workflow pause %s", pause_entity.id)
            return
    # TODO: Remove legacy task recovery 30 days after the last legacy writer is retired.
    task_id = workflow_run.task_id
    if task_id is None:
        try:
            task_id = str(uuid.UUID(generate_entity.task_id))
        except ValueError:
            logger.warning("Invalid saved task ID for workflow run %s", workflow_run_id)
            return
        AppTaskService.index_workflow_pause_task(
            workflow_run=workflow_run,
            pause_entity=pause_entity,
            resumption_context=resumption_context,
            workflow_run_repo=workflow_run_repo,
        )
        indexed_run = workflow_run_repo.get_workflow_run_by_id(
            workflow_run.tenant_id, workflow_run.app_id, workflow_run.id
        )
        if indexed_run is None or indexed_run.task_id != task_id:
            logger.warning("Cannot recover saved task ownership for workflow run %s", workflow_run_id)
            return
        workflow_run.task_id = task_id
    generate_entity.task_id = task_id

    if isinstance(generate_entity, WorkflowAppGenerateEntity) and generate_entity.root_node_id is None:
        generate_entity.root_node_id = resumption_context.legacy_workflow_root_node_id(workflow_run.graph_dict)

    # The resumed attempt reuses the paused run's task ID, so cancellation
    # signals armed against that ID before or during the pause would abort it
    # immediately and report it as stopped by the user. This attempt is starting
    # deliberately, so drop them before any engine can observe them.
    try:
        workflow_run_repo.resume_workflow_pause(
            workflow_run_id,
            pause_entity,
            before_resume=partial(clear_app_task_cancellation_signals, generate_entity.task_id),
        )
    except WorkflowRunNotPausedError:
        logger.info("Workflow run %s was stopped or resumed by another request", workflow_run_id)
        _reconcile_trigger_result(session_factory, workflow_run_id)
        return

    pause_config = PauseStateLayerConfig(
        session_factory=session_factory,
        state_owner_user_id=workflow.created_by,
    )

    match generate_entity:
        case AdvancedChatAppGenerateEntity():
            assert conversation is not None
            assert message is not None
            with session_factory() as session:
                _resume_advanced_chat(
                    knowledge_retrieval=knowledge_retrieval,
                    app_model=app_model,
                    workflow=workflow,
                    user=user,
                    conversation=conversation,
                    message=message,
                    generate_entity=generate_entity,
                    graph_runtime_state=graph_runtime_state,
                    response_stream_filter=response_stream_filter,
                    session_factory=session_factory,
                    pause_state_config=pause_config,
                    workflow_run_id=workflow_run_id,
                    workflow_run=workflow_run,
                    session=session,
                )
        case WorkflowAppGenerateEntity():
            graph_engine_layers = _get_trigger_resume_layers(session_factory, workflow_run_id)
            _resume_workflow(
                knowledge_retrieval=knowledge_retrieval,
                app_model=app_model,
                workflow=workflow,
                user=user,
                generate_entity=generate_entity,
                graph_runtime_state=graph_runtime_state,
                response_stream_filter=response_stream_filter,
                session_factory=session_factory,
                pause_state_config=pause_config,
                workflow_run_id=workflow_run_id,
                workflow_run=workflow_run,
                workflow_run_repo=workflow_run_repo,
                pause_entity=pause_entity,
                graph_engine_layers=graph_engine_layers,
            )


def _get_trigger_resume_layers(session_factory: sessionmaker[Session], workflow_run_id: str) -> tuple[Layer, ...]:
    with session_factory() as session:
        trigger_log = SQLAlchemyWorkflowTriggerLogRepository(session).get_by_workflow_run_id(workflow_run_id)
    if trigger_log is None:
        return ()

    return (TriggerPostLayer(datetime.now(UTC), trigger_log.id),)


def _resume_advanced_chat(
    *,
    knowledge_retrieval: KnowledgeRetriever,
    app_model: App,
    workflow: Workflow,
    user: Account | EndUser,
    conversation: Conversation,
    message: Message,
    generate_entity: AdvancedChatAppGenerateEntity,
    graph_runtime_state: RuntimeState,
    response_stream_filter: ResponseStreamFilter,
    session_factory: sessionmaker,
    pause_state_config: PauseStateLayerConfig,
    workflow_run_id: str,
    workflow_run: WorkflowRun,
    session: Session,
) -> None:
    resumed_generate_entity = generate_entity.model_copy(update={"stream": True})

    try:
        triggered_from = WorkflowRunTriggeredFrom(workflow_run.triggered_from)
    except ValueError:
        triggered_from = WorkflowRunTriggeredFrom.APP_RUN

    workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
        session_factory=session_factory,
        tenant_id=app_model.tenant_id,
        user=user,
        app_id=app_model.id,
        triggered_from=triggered_from,
    )
    workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
        session_factory=session_factory,
        tenant_id=app_model.tenant_id,
        user=user,
        app_id=app_model.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        files=build_file_service(session_factory=session_factory),
    )

    generator = AdvancedChatAppGenerator(execution_driver=WorkflowRunAgg.run, knowledge_retrieval=knowledge_retrieval)

    try:
        response = generator.resume(
            app_model=app_model,
            workflow=workflow,
            user=user,
            conversation=conversation,
            message=message,
            application_generate_entity=resumed_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            graph_runtime_state=graph_runtime_state,
            pause_state_config=pause_state_config,
            response_stream_filter=response_stream_filter,
            restore_file_access=partial(
                HumanInputSubmissionService(session_factory=session_factory).grant_submitted_file_access,
                app_id=app_model.id,
                workflow_run_id=workflow_run_id,
            ),
            session=session,
        )
    except Exception:
        logger.exception("Failed to resume chatflow execution for workflow run %s", workflow_run_id)
        raise

    assert isinstance(response, Generator)
    _publish_streaming_response(
        response,
        workflow_run_id,
        AppMode.ADVANCED_CHAT,
        workflow.id,
        generate_entity.inputs,
        WorkflowStartReason.RESUMPTION,
    )


def _resume_workflow(
    *,
    knowledge_retrieval: KnowledgeRetriever,
    app_model: App,
    workflow: Workflow,
    user: Account | EndUser,
    generate_entity: WorkflowAppGenerateEntity,
    graph_runtime_state: RuntimeState,
    response_stream_filter: ResponseStreamFilter,
    session_factory: sessionmaker,
    pause_state_config: PauseStateLayerConfig,
    workflow_run_id: str,
    workflow_run: WorkflowRun,
    workflow_run_repo,
    pause_entity,
    graph_engine_layers: Sequence[Layer] = (),
) -> None:
    resumed_generate_entity = generate_entity.model_copy(update={"stream": True})

    try:
        triggered_from = WorkflowRunTriggeredFrom(workflow_run.triggered_from)
    except ValueError:
        triggered_from = WorkflowRunTriggeredFrom.APP_RUN

    workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
        session_factory=session_factory,
        tenant_id=app_model.tenant_id,
        user=user,
        app_id=app_model.id,
        triggered_from=triggered_from,
    )
    workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
        session_factory=session_factory,
        tenant_id=app_model.tenant_id,
        user=user,
        app_id=app_model.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        files=build_file_service(session_factory=session_factory),
    )

    pins = workflow_run.graph_dict.get("_agent_bindings")
    reserved = (
        triggered_from == WorkflowRunTriggeredFrom.DEBUGGING
        and isinstance(pins, dict)
        and pins.get("execution_id") == workflow_run_id
    )
    with (
        keep_debug_worker_alive(
            WorkflowDebugReservationRepository(session_factory),
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
            workflow_id=workflow.id,
            execution_id=workflow_run_id,
        )
        if reserved
        else contextlib.nullcontext()
    ) as cancellation:
        generator = WorkflowAppGenerator(
            cancellation=cancellation, execution_driver=WorkflowRunAgg.run, knowledge_retrieval=knowledge_retrieval
        )

        try:
            response = generator.resume(
                app_model=app_model,
                workflow=workflow,
                user=user,
                application_generate_entity=resumed_generate_entity,
                graph_runtime_state=graph_runtime_state,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                graph_engine_layers=graph_engine_layers,
                pause_state_config=pause_state_config,
                response_stream_filter=response_stream_filter,
                restore_file_access=partial(
                    HumanInputSubmissionService(session_factory=session_factory).grant_submitted_file_access,
                    app_id=app_model.id,
                    workflow_run_id=workflow_run_id,
                ),
            )
        except Exception:
            logger.exception("Failed to resume workflow execution for workflow run %s", workflow_run_id)
            raise

        assert isinstance(response, Generator)
        _publish_streaming_response(
            response,
            workflow_run_id,
            AppMode.WORKFLOW,
            workflow.id,
            generate_entity.inputs,
            WorkflowStartReason.RESUMPTION,
        )

    # Retry the in-memory receipt first, then reconstruct it from committed SQL.
    for layer in graph_engine_layers:
        if isinstance(layer, TriggerPostLayer):
            for attempt in range(3):
                try:
                    layer.publish_pending_terminal()
                    break
                except Exception as error:
                    if attempt == 2:
                        if not _reconcile_trigger_result(session_factory, workflow_run_id, include_paused=True):
                            raise WorkflowTriggerPublicationError(
                                f"Workflow result is not ready: {workflow_run_id}"
                            ) from error
    if not _reconcile_trigger_result(session_factory, workflow_run_id, include_paused=True):
        raise WorkflowTriggerPublicationError(f"Workflow result is not ready: {workflow_run_id}")

    try:
        workflow_run_repo.delete_workflow_pause(pause_entity)
    except Exception as exc:
        if exc.__class__.__name__ != "_WorkflowRunError" or "WorkflowPause not found" not in str(exc):
            raise
        logger.info(
            "Skipped deleting workflow pause %s after resume because it was already replaced or removed",
            pause_entity.id,
        )


@shared_task(
    bind=True,
    queue=WORKFLOW_BASED_APP_EXECUTION_QUEUE,
    name=RESUME_APP_EXECUTION_TASK,
    autoretry_for=(WorkflowTriggerPublicationError,),
    retry_backoff=True,
    max_retries=None,
)
def resume_app_execution(self: Task, payload: dict[str, Any]) -> None:
    from extensions.ext_application_services import application_services

    _resume_app_execution(
        payload,
        knowledge_retrieval=application_services().knowledge.retrieval,
        reconcile_only=self.request.retries > 0,
    )
