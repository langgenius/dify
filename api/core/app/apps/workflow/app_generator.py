from __future__ import annotations

import contextvars
import logging
import threading
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, NotRequired, Protocol, Unpack, overload

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_trace_sdk.emitter import TraceScope
from flask import Flask, current_app
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

import contexts
from configs import dify_config
from constants.trigger import is_trigger_node_type
from context.connection_execution import ConnectionExecutionContext
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.base_app_generator import BaseAppGenerator, noop_restore_file_access
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.workflow.active_workflow_tasks import active_workflow_task
from core.app.apps.workflow.app_config_manager import WorkflowAppConfig, WorkflowAppConfigManager
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.apps.workflow.generate_response_converter import WorkflowAppGenerateResponseConverter
from core.app.apps.workflow.generate_task_pipeline import WorkflowAppGenerateTaskPipeline
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity
from core.app.entities.task_entities import (
    WorkflowAppBlockingResponse,
    WorkflowAppPausedBlockingResponse,
    WorkflowAppStreamResponse,
)
from core.app.file_access import (
    FileAccessScope,
    bind_file_access_scope,
    get_current_file_access_scope,
    grant_upload_file_access,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.app.runner.application import invoke_response
from core.app.runner.runtime import bind_runtime
from core.app.runner.workflow import WorkflowAppRunner
from core.db.session_factory import session_factory, sessionmaker_for
from core.helper.trace_id_helper import (
    extract_external_trace_id_from_args,
    extract_parent_trace_context_from_args,
    extract_trace_session_id_from_args,
)
from core.workflow.file_reference import is_canonical_file_reference, resolve_file_record_id
from core.workflow.node_factory import get_default_root_node_id
from extensions.ext_database import db
from extensions.tracing import create_trace_scope
from factories import file_factory
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
from graphon.file import File, FileTransferMethod
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.runtime import RuntimeState
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from libs.flask_utils import preserve_flask_contexts
from models.account import Account
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import Workflow, WorkflowNodeExecutionTriggeredFrom
from repositories.entities.workflow_execution import WorkflowExecutionIdentity
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app.file_input_defaults import grant_file_default_access
from services.file_adapters import build_file_service
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVarLoader, WorkflowDraftVariableService

if TYPE_CHECKING:
    from controllers.console.app.workflow import LoopNodeRunPayload
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)


def _extract_trace_session_id_from_debug_args(args: Mapping[str, Any] | Any) -> dict[str, str]:
    if isinstance(args, Mapping):
        return extract_trace_session_id_from_args(args)
    return extract_trace_session_id_from_args({"trace_session_id": getattr(args, "trace_session_id", None)})


def _stream_with_file_access_scope[ResponseT](
    response: Generator[ResponseT], scope: FileAccessScope
) -> Generator[ResponseT]:
    """Resume and close lazy response serialization under the Workflow's original file grants."""
    try:
        while True:
            with bind_file_access_scope(scope):
                try:
                    chunk = next(response)
                except StopIteration:
                    return
            yield chunk
    finally:
        with bind_file_access_scope(scope):
            response.close()


class _WorkflowTraceScopeFactory(Protocol):
    """Create a trace scope from workflow execution metadata."""

    def __call__(
        self,
        *,
        tenant_id: str,
        app_id: str | None,
        app_tracing: str | None,
        user_id: str | None,
        extras: Mapping[str, Any],
    ) -> TraceScope | None: ...


class _WorkflowAppConfigFactory(Protocol):
    """Create configuration from validated application and workflow rows."""

    def __call__(self, app_model: App, workflow: Workflow) -> WorkflowAppConfig: ...


class _WorkflowFileAccessScopeFactory(Protocol):
    """Bind file access for one workflow request."""

    def __call__(
        self,
        *,
        tenant_id: str,
        user: Account | EndUser,
        invoke_from: InvokeFrom,
    ) -> AbstractContextManager[None]: ...


type _LegacyResponse = Mapping[str, Any] | Generator[str | Mapping[str, Any]]
type _ApplicationResponse = pb.InvokeResponse | Generator[pb.ApplicationEvent]


class _PreparedGeneration(TypedDict, closed=True):
    app_model: App
    workflow: Workflow
    user: Account | EndUser
    application_generate_entity: WorkflowAppGenerateEntity
    invoke_from: InvokeFrom
    workflow_execution_repository: WorkflowExecutionRepository
    workflow_node_execution_repository: WorkflowNodeExecutionRepository
    streaming: NotRequired[bool]
    variable_loader: NotRequired[VariableLoader]
    root_node_id: NotRequired[str | None]
    graph_engine_layers: NotRequired[Sequence[Layer]]
    graph_runtime_state: NotRequired[RuntimeState | None]
    pause_state_config: NotRequired[PauseStateLayerConfig | None]
    response_stream_filter: NotRequired[ResponseStreamFilter | None]
    restore_file_access: NotRequired[Callable[[], None]]


class WorkflowAppGenerator(BaseAppGenerator):
    def __init__(
        self,
        *,
        execution_driver: WorkflowRunDriver,
        knowledge_retrieval: KnowledgeRetriever,
        repository_session_factory: sessionmaker[Session] | None = None,
        app_config_factory: _WorkflowAppConfigFactory = WorkflowAppConfigManager.get_app_config,
        file_access_scope_factory: _WorkflowFileAccessScopeFactory = BaseAppGenerator._bind_file_access_scope,
        trace_scope_factory: _WorkflowTraceScopeFactory = create_trace_scope,
    ) -> None:
        """Store workflow repositories and execution-boundary dependencies.

        Preconditions: repository sessions are bound to the database containing the
        App and Workflow rows; custom factories satisfy their declared contracts.
        Postconditions: all factories are retained without opening sessions or
        creating scopes; omitted factories preserve production defaults.
        """
        self._execution_driver = execution_driver
        self._knowledge_retrieval = knowledge_retrieval
        self._repository_session_factory = repository_session_factory
        self._app_config_factory = app_config_factory
        self._file_access_scope_factory = file_access_scope_factory
        self._trace_scope_factory = trace_scope_factory

    def prepare_runner_inputs(self, app_model: App, workflow: Workflow, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        """Validate a file-free Service API Start form before remote dispatch, using local defaults and limits."""
        config = self._app_config_factory(app_model=app_model, workflow=workflow)
        if config.sensitive_word_avoidance is not None:
            raise ValueError("Remote workflows do not support moderation")
        return self._prepare_user_inputs(
            user_inputs=inputs, variables=config.variables, tenant_id=app_model.tenant_id, strict_type_validation=True
        )

    @staticmethod
    def _ensure_snippet_start_node_in_worker(*, session: Session, workflow: Workflow) -> Workflow:
        """Re-apply snippet virtual Start injection after worker reloads workflow from DB."""
        if workflow.kind_or_standard != "snippet":
            return workflow

        from models.snippet import CustomizedSnippet
        from services.snippet_generate_service import SnippetGenerateService

        snippet = session.scalar(
            select(CustomizedSnippet).where(
                CustomizedSnippet.id == workflow.app_id,
                CustomizedSnippet.tenant_id == workflow.tenant_id,
            )
        )
        if snippet is None:
            return workflow
        return SnippetGenerateService.ensure_start_node_for_worker(workflow, snippet)

    @overload
    def generate(
        self,
        *,
        typed: Literal[True],
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool,
        call_depth: int,
        workflow_run_id: str,
        root_node_id: str | None,
        pause_state_config: PauseStateLayerConfig,
        allow_human_input: bool,
    ) -> _ApplicationResponse: ...

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[True],
        call_depth: int,
        task_id: str | None = None,
        workflow_run_id: str | uuid.UUID | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
        connection_context: ConnectionExecutionContext | None = None,
        capture_agent_evaluation_trace: bool = False,
    ) -> Generator[Mapping[str, Any] | str]: ...

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[False],
        call_depth: int,
        task_id: str | None = None,
        workflow_run_id: str | uuid.UUID | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
        connection_context: ConnectionExecutionContext | None = None,
        capture_agent_evaluation_trace: bool = False,
    ) -> Mapping[str, Any]: ...

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool,
        call_depth: int,
        task_id: str | None = None,
        workflow_run_id: str | uuid.UUID | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
        connection_context: ConnectionExecutionContext | None = None,
        capture_agent_evaluation_trace: bool = False,
    ) -> Mapping[str, Any] | Generator[Mapping[str, Any] | str]: ...

    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
        call_depth: int = 0,
        task_id: str | None = None,
        workflow_run_id: str | uuid.UUID | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
        connection_context: ConnectionExecutionContext | None = None,
        capture_agent_evaluation_trace: bool = False,
        typed: bool = False,
    ) -> _LegacyResponse | _ApplicationResponse:
        with self._file_access_scope_factory(tenant_id=app_model.tenant_id, user=user, invoke_from=invoke_from):
            files: Sequence[Mapping[str, Any]] = args.get("files") or []

            # parse files
            # TODO(QuantumGhost): Move file parsing logic to the API controller layer
            # for better separation of concerns.
            #
            # For implementation reference, see the `_parse_file` function and
            # `DraftWorkflowNodeRunApi` class which handle this properly.
            file_extra_config = FileUploadConfigManager.convert(workflow.features_dict, is_vision=False)
            system_files = file_factory.build_from_mappings(
                mappings=files,
                tenant_id=app_model.tenant_id,
                config=file_extra_config,
                strict_type_validation=invoke_from == InvokeFrom.SERVICE_API,
                access_controller=self._file_access_controller,
            )

            admitted_upload_ids: set[str] = set()

            def collect_admitted_uploads(files: Sequence[File]) -> None:
                admitted_upload_ids.update(
                    file_id
                    for file in files
                    if file.transfer_method == FileTransferMethod.LOCAL_FILE
                    and is_canonical_file_reference(file.reference)
                    and (file_id := resolve_file_record_id(file.reference)) is not None
                )

            collect_admitted_uploads(system_files)
            # convert to app config
            app_config = self._app_config_factory(
                app_model=app_model,
                workflow=workflow,
            )

            inputs: Mapping[str, Any] = args["inputs"]

            extras = {
                **extract_external_trace_id_from_args(args),
                **extract_parent_trace_context_from_args(args),
                **extract_trace_session_id_from_args(args),
                "capture_agent_evaluation_trace": capture_agent_evaluation_trace,
            }
            trace_scope = self._trace_scope_factory(
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                app_tracing=app_model.tracing,
                user_id=user.id if isinstance(user, Account) else user.session_id,
                extras=extras,
            )
            workflow_run_id = str(workflow_run_id or uuid.uuid4())
            root_node_id = root_node_id or get_default_root_node_id(workflow.graph_dict)
            root_node_config = workflow.get_node_config_by_id(root_node_id)
            root_node_type = workflow.get_node_type_from_node_config(root_node_config)
            # Trigger inputs are already adapted event data, not Start form fields.
            if not is_trigger_node_type(root_node_type):
                inputs = self._prepare_user_inputs(
                    user_inputs=inputs,
                    variables=app_config.variables,
                    tenant_id=app_model.tenant_id,
                    strict_type_validation=invoke_from == InvokeFrom.SERVICE_API,
                    on_admitted_files=collect_admitted_uploads,
                )
            # init application generate entity
            application_generate_entity = WorkflowAppGenerateEntity(
                connection_context=connection_context,
                task_id=task_id or str(uuid.uuid4()),
                app_config=app_config,
                file_upload_config=file_extra_config,
                inputs=inputs,
                files=list(system_files),
                user_id=execution_identity.user_id,
                user_from=execution_identity.user_from,
                stream=streaming,
                invoke_from=invoke_from,
                allow_human_input=allow_human_input,
                call_depth=call_depth,
                trace_scope=trace_scope,
                workflow_execution_id=workflow_run_id,
                extras=extras,
            )

            contexts.plugin_tool_providers.set({})
            contexts.plugin_tool_providers_lock.set(threading.Lock())

            # Create repositories
            #
            # Create the repository session factory bound to the request's database.
            repository_session_factory = self._repository_session_factory
            if repository_session_factory is None:
                repository_session_factory = sessionmaker(bind=db.engine, expire_on_commit=False)
            # Create workflow execution(aka workflow run) repository
            if triggered_from is not None:
                # Use explicitly provided triggered_from (for async triggers)
                workflow_triggered_from = triggered_from
            elif invoke_from == InvokeFrom.DEBUGGER:
                workflow_triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
            else:
                workflow_triggered_from = WorkflowRunTriggeredFrom.APP_RUN
            workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
                session_factory=repository_session_factory,
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=workflow_triggered_from,
            )
            # Create workflow node execution repository
            workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
                session_factory=repository_session_factory,
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                files=build_file_service(session_factory=repository_session_factory),
            )

            prepared = _PreparedGeneration(
                app_model=app_model,
                workflow=workflow,
                user=user,
                application_generate_entity=application_generate_entity,
                invoke_from=invoke_from,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                streaming=streaming,
                root_node_id=root_node_id,
                graph_engine_layers=graph_engine_layers,
                pause_state_config=pause_state_config,
                restore_file_access=partial(grant_upload_file_access, frozenset(admitted_upload_ids)),
            )
            if typed:
                return self._generate(typed=True, **prepared)
            return self._generate(**prepared)

    def resume(
        self,
        *,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        application_generate_entity: WorkflowAppGenerateEntity,
        graph_runtime_state: RuntimeState,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        graph_engine_layers: Sequence[Layer] = (),
        pause_state_config: PauseStateLayerConfig | None = None,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        response_stream_filter: ResponseStreamFilter | None = None,
        restore_file_access: Callable[[], None] = noop_restore_file_access,
        typed: bool = False,
    ) -> _LegacyResponse | Generator[pb.ApplicationEvent]:
        """
        Resume a paused workflow execution using the persisted runtime state.
        Typed callers require a streaming segment and receive filtered events before HTTP rendering.

        ``restore_file_access`` restores host-owned grants inside the new
        execution scope before worker contexts are copied. The default callback
        leaves existing access rules unchanged.

        ``trace_scope`` is transient and excluded from generate-entity serialization,
        so resumed executions create it again before persistence layers receive the entity.
        """
        if application_generate_entity.trace_scope is None:
            application_generate_entity = application_generate_entity.model_copy(
                update={
                    "trace_scope": self._trace_scope_factory(
                        tenant_id=app_model.tenant_id,
                        app_id=app_model.id,
                        app_tracing=app_model.tracing,
                        user_id=user.id if isinstance(user, Account) else user.session_id,
                        extras=application_generate_entity.extras,
                    )
                }
            )

        prepared = _PreparedGeneration(
            app_model=app_model,
            workflow=workflow,
            user=user,
            application_generate_entity=application_generate_entity,
            invoke_from=application_generate_entity.invoke_from,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            streaming=application_generate_entity.stream,
            variable_loader=variable_loader,
            graph_engine_layers=graph_engine_layers,
            graph_runtime_state=graph_runtime_state,
            pause_state_config=pause_state_config,
            response_stream_filter=response_stream_filter,
            restore_file_access=restore_file_access,
        )
        if typed:
            if not application_generate_entity.stream:
                raise ValueError("Typed resume requires streaming")
            events = self._generate(typed=True, **prepared)
            if not isinstance(events, Generator):
                raise ValueError("Expected resumed event stream")
            return events
        return self._generate(**prepared)

    @overload
    def _generate(self, *, typed: Literal[True], **kwargs: Unpack[_PreparedGeneration]) -> _ApplicationResponse: ...

    @overload
    def _generate(self, *, typed: Literal[False] = False, **kwargs: Unpack[_PreparedGeneration]) -> _LegacyResponse: ...

    def _generate(
        self,
        *,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        application_generate_entity: WorkflowAppGenerateEntity,
        invoke_from: InvokeFrom,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        streaming: bool = True,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        graph_runtime_state: RuntimeState | None = None,
        pause_state_config: PauseStateLayerConfig | None = None,
        response_stream_filter: ResponseStreamFilter | None = None,
        restore_file_access: Callable[[], None] = noop_restore_file_access,
        typed: bool = False,
    ) -> _LegacyResponse | _ApplicationResponse:
        """
        Generate App response.

        Apply admitted Start uploads and committed HITL file grants before
        capturing worker and response contexts.

        :param app_model: App
        :param workflow: Workflow
        :param user: account or end user
        :param application_generate_entity: application generate entity
        :param invoke_from: invoke from source
        :param workflow_execution_repository: repository for workflow execution
        :param workflow_node_execution_repository: repository for workflow node execution
        :param streaming: is stream
        """
        with self._file_access_scope_factory(
            tenant_id=application_generate_entity.app_config.tenant_id,
            user=user,
            invoke_from=invoke_from,
        ):
            grant_file_default_access(application_generate_entity.app_config.variables)
            # Restore grants before copying contexts for both workers and responses.
            restore_file_access()
            response_file_scope = get_current_file_access_scope()
            # init queue manager
            queue_manager = WorkflowAppQueueManager(
                task_id=application_generate_entity.task_id,
                user_id=application_generate_entity.user_id,
                invoke_from=application_generate_entity.invoke_from,
                app_mode=app_model.mode,
            )

            # new thread with request context and contextvars
            context = contextvars.copy_context()

            # release database connection, because the following new thread operations may take a long time
            db.session.close()

            worker_thread = threading.Thread(
                target=self._generate_worker,
                kwargs={
                    "flask_app": current_app._get_current_object(),  # type: ignore
                    "application_generate_entity": application_generate_entity,
                    "queue_manager": queue_manager,
                    "context": context,
                    "variable_loader": variable_loader,
                    "root_node_id": root_node_id,
                    "workflow_execution_repository": workflow_execution_repository,
                    "workflow_node_execution_repository": workflow_node_execution_repository,
                    "graph_engine_layers": graph_engine_layers,
                    "pause_state_config": pause_state_config,
                    "graph_runtime_state": graph_runtime_state,
                    "response_stream_filter": response_stream_filter,
                },
            )

            with self._web_workflow_launch(
                application_generate_entity,
                workflow=workflow,
                user=user,
                conversation_id=None,
                resume=graph_runtime_state is not None,
            ):
                worker_thread.start()

            draft_var_saver_factory = self._get_draft_var_saver_factory(
                invoke_from,
                user,
                tenant_id=app_model.tenant_id,
            )

            try:
                response = self._handle_response(
                    application_generate_entity=application_generate_entity,
                    workflow=workflow,
                    queue_manager=queue_manager,
                    user=user,
                    draft_var_saver_factory=draft_var_saver_factory,
                    stream=streaming,
                )
                if typed:
                    if isinstance(response, Generator):
                        events = WorkflowAppGenerateResponseConverter.convert_application_events(
                            response, detail=invoke_from in (InvokeFrom.DEBUGGER, InvokeFrom.SERVICE_API)
                        )
                        if response_file_scope is not None:
                            events = _stream_with_file_access_scope(events, response_file_scope)
                        return self._wrap_stream_with_worker_thread_join(events, worker_thread)
                    converted_response = invoke_response(response)
                else:
                    converted_response = WorkflowAppGenerateResponseConverter.convert(
                        response=response,
                        invoke_from=invoke_from,
                    )
            except BaseException:
                self._join_worker_thread(worker_thread)
                raise

            if isinstance(converted_response, Generator):
                if response_file_scope is not None:
                    converted_response = _stream_with_file_access_scope(converted_response, response_file_scope)
                return self._wrap_stream_with_worker_thread_join(converted_response, worker_thread)

            self._join_worker_thread(worker_thread)
            return converted_response

    def single_iteration_generate(
        self,
        app_model: App,
        workflow: Workflow,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
        *,
        execution_identity: WorkflowExecutionIdentity,
        session: Session,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param node_id: the node id
        :param user: account or end user
        :param args: request args
        :param streaming: is streamed
        :param session: database session supplied by the caller
        """
        if not node_id:
            raise ValueError("node_id is required")

        if args.get("inputs") is None:
            raise ValueError("inputs is required")

        # convert to app config
        app_config = self._app_config_factory(app_model=app_model, workflow=workflow)

        # init application generate entity
        application_generate_entity = WorkflowAppGenerateEntity(
            task_id=str(uuid.uuid4()),
            app_config=app_config,
            inputs={},
            files=[],
            user_id=execution_identity.user_id,
            user_from=execution_identity.user_from,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            extras={
                "auto_generate_conversation_name": False,
                **_extract_trace_session_id_from_debug_args(args),
            },
            single_iteration_run=WorkflowAppGenerateEntity.SingleIterationRunEntity(
                node_id=node_id, inputs=args["inputs"]
            ),
            workflow_execution_id=str(uuid.uuid4()),
            allow_human_input=False,
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        # Create repositories
        #
        # Create session factory
        session_factory = sessionmaker_for(session)
        # Create workflow execution(aka workflow run) repository
        workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
            session_factory=session_factory,
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )
        # Create workflow node execution repository
        workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
            session_factory=session_factory,
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            files=build_file_service(session_factory=session_factory),
        )
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )

        return self._generate(
            app_model=app_model,
            workflow=workflow,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            streaming=streaming,
            variable_loader=var_loader,
            pause_state_config=None,
        )

    def single_loop_generate(
        self,
        app_model: App,
        workflow: Workflow,
        node_id: str,
        user: Account | EndUser,
        args: LoopNodeRunPayload,
        streaming: bool = True,
        *,
        execution_identity: WorkflowExecutionIdentity,
        session: Session,
        trace_session_id: str | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param node_id: the node id
        :param user: account or end user
        :param args: request args
        :param streaming: is streamed
        :param session: database session supplied by the caller
        :param trace_session_id: explicit trace id, or None to derive it from args

        Preconditions: args is a validated LoopNodeRunPayload and session is bound
        to the workflow database. Postconditions: successful calls return the loop
        result or stream; missing node_id and inputs retain their ValueErrors.
        """
        if not node_id:
            raise ValueError("node_id is required")

        if args.inputs is None:
            raise ValueError("inputs is required")

        # convert to app config
        app_config = self._app_config_factory(app_model=app_model, workflow=workflow)

        # init application generate entity
        application_generate_entity = WorkflowAppGenerateEntity(
            task_id=str(uuid.uuid4()),
            app_config=app_config,
            inputs={},
            files=[],
            user_id=execution_identity.user_id,
            user_from=execution_identity.user_from,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            extras={
                "auto_generate_conversation_name": False,
                **(
                    _extract_trace_session_id_from_debug_args(args)
                    if trace_session_id is None
                    else extract_trace_session_id_from_args({"trace_session_id": trace_session_id})
                ),
            },
            single_loop_run=WorkflowAppGenerateEntity.SingleLoopRunEntity(node_id=node_id, inputs=args.inputs or {}),
            workflow_execution_id=str(uuid.uuid4()),
            allow_human_input=False,
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        # Create repositories
        #
        # Create session factory
        session_factory = sessionmaker_for(session)
        # Create workflow execution(aka workflow run) repository
        workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
            session_factory=session_factory,
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )
        # Create workflow node execution repository
        workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
            session_factory=session_factory,
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            files=build_file_service(session_factory=session_factory),
        )
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )
        return self._generate(
            app_model=app_model,
            workflow=workflow,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            streaming=streaming,
            variable_loader=var_loader,
            pause_state_config=None,
        )

    def _generate_worker(
        self,
        flask_app: Flask,
        application_generate_entity: WorkflowAppGenerateEntity,
        queue_manager: AppQueueManager,
        context: contextvars.Context,
        variable_loader: VariableLoader,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        graph_runtime_state: RuntimeState | None = None,
        response_stream_filter: ResponseStreamFilter | None = None,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> None:
        """
        Generate worker in a new thread.
        :param flask_app: Flask app
        :param application_generate_entity: application generate entity
        :param queue_manager: queue manager
        :return:
        """
        with (
            preserve_flask_contexts(flask_app, context_vars=context),
            self._web_workflow_worker(application_generate_entity),
        ):
            # The caller blocks on the queue until this worker publishes an event, so a
            # failure while preparing the run must be published like a failure during it.
            try:
                with session_factory.create_session() as session:
                    workflow = session.scalar(
                        select(Workflow).where(
                            Workflow.tenant_id == application_generate_entity.app_config.tenant_id,
                            Workflow.app_id == application_generate_entity.app_config.app_id,
                            Workflow.id == application_generate_entity.app_config.workflow_id,
                        )
                    )
                    if workflow is None:
                        raise ValueError("Workflow not found")

                    workflow = self._ensure_snippet_start_node_in_worker(session=session, workflow=workflow)
                    if graph_runtime_state is not None:
                        self._restore_workflow_run_graph(
                            session=session,
                            workflow=workflow,
                            workflow_run_id=application_generate_entity.workflow_execution_id,
                        )

                    user_from = application_generate_entity.user_from
                    if user_from == UserFrom.END_USER:
                        end_user = session.scalar(
                            select(EndUser).where(
                                EndUser.tenant_id == application_generate_entity.app_config.tenant_id,
                                EndUser.id == application_generate_entity.user_id,
                            )
                        )
                        system_user_id = end_user.session_id if end_user else ""
                    else:
                        system_user_id = application_generate_entity.user_id

                runner = WorkflowAppRunner(
                    application_generate_entity=application_generate_entity,
                    execution_driver=self._execution_driver,
                    knowledge_retrieval=self._knowledge_retrieval,
                    queue_manager=queue_manager,
                    variable_loader=variable_loader,
                    workflow=workflow,
                    system_user_id=system_user_id,
                    root_node_id=root_node_id,
                    graph_engine_layers=graph_engine_layers,
                    graph_runtime_state=graph_runtime_state,
                    response_stream_filter=response_stream_filter,
                )
            except Exception as e:
                logger.exception("Failed to prepare the workflow run")
                queue_manager.publish_error(e, PublishFrom.APPLICATION_MANAGER)
                return

            try:
                with (
                    active_workflow_task(application_generate_entity.task_id),
                    bind_runtime(application_generate_entity, published=workflow.version != Workflow.VERSION_DRAFT),
                ):
                    self._execution_driver(
                        runner, pause_state_config, workflow_execution_repository, workflow_node_execution_repository
                    )
            except GenerateTaskStoppedError:
                logger.warning("Task stopped", exc_info=True)
                pass
            except InvokeAuthorizationError:
                queue_manager.publish_error(
                    InvokeAuthorizationError("Incorrect API key provided"), PublishFrom.APPLICATION_MANAGER
                )
            except ValidationError as e:
                logger.exception("Validation Error when generating")
                queue_manager.publish_error(e, PublishFrom.APPLICATION_MANAGER)
            except ValueError as e:
                if dify_config.DEBUG:
                    logger.exception("Error when generating")
                queue_manager.publish_error(e, PublishFrom.APPLICATION_MANAGER)
            except Exception as e:
                logger.exception("Unknown Error when generating")
                queue_manager.publish_error(e, PublishFrom.APPLICATION_MANAGER)

    def _handle_response(
        self,
        application_generate_entity: WorkflowAppGenerateEntity,
        workflow: Workflow,
        queue_manager: AppQueueManager,
        user: Account | EndUser,
        draft_var_saver_factory: DraftVariableSaverFactory,
        stream: bool = False,
    ) -> WorkflowAppBlockingResponse | WorkflowAppPausedBlockingResponse | Generator[WorkflowAppStreamResponse]:
        """
        Handle response.
        :param application_generate_entity: application generate entity
        :param workflow: workflow
        :param queue_manager: queue manager
        :param user: account or end user
        :param stream: is stream
        :param workflow_node_execution_repository: optional repository for workflow node execution
        :return:
        """
        # init generate task pipeline
        generate_task_pipeline = WorkflowAppGenerateTaskPipeline(
            application_generate_entity=application_generate_entity,
            workflow=workflow,
            queue_manager=queue_manager,
            user=user,
            draft_var_saver_factory=draft_var_saver_factory,
            stream=stream,
        )

        try:
            return generate_task_pipeline.process()
        except ValueError as e:
            if len(e.args) > 0 and e.args[0] == "I/O operation on closed file.":  # ignore this error
                raise GenerateTaskStoppedError() from e
            else:
                logger.exception(
                    "Fails to process generate task pipeline, task_id: %s", application_generate_entity.task_id
                )
                raise e
