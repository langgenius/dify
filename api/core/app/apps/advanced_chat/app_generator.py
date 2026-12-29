from __future__ import annotations

import contextvars
import logging
import threading
import uuid
from collections.abc import Callable, Generator, Mapping
from typing import TYPE_CHECKING, Any, Literal, Protocol, overload

from flask import Flask, current_app
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import contexts
from configs import dify_config
from constants import UUID_NIL
from context.connection_execution import ConnectionExecutionContext
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.advanced_chat.app_runner import AdvancedChatAppRunner
from core.app.apps.advanced_chat.generate_response_converter import AdvancedChatAppGenerateResponseConverter
from core.app.apps.advanced_chat.generate_task_pipeline import (
    AdvancedChatAppGenerateTaskPipeline,
    ConversationSnapshot,
    MessageSnapshot,
    WorkflowSnapshot,
)
from core.app.apps.base_app_generator import noop_restore_file_access
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.message_based_app_generator import MessageBasedAppGenerator
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.apps.workflow.active_workflow_tasks import active_workflow_task
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from core.app.entities.task_entities import (
    AdvancedChatPausedBlockingResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.helper.trace_id_helper import extract_external_trace_id_from_args, extract_trace_session_id_from_args
from core.prompt.utils.get_thread_messages_length import get_thread_messages_length
from extensions.ext_database import db
from extensions.tracing import create_trace_scope
from factories import file_factory
from graphon.engine.filter import ResponseStreamFilter
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.runtime import RuntimeState
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from libs.flask_utils import preserve_flask_contexts
from machinery.message_history import MessageHistory
from models import Account, App, Conversation, EndUser, Message, Workflow, WorkflowNodeExecutionTriggeredFrom
from models.enums import WorkflowRunTriggeredFrom
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app.file_input_defaults import grant_file_default_access
from services.conversation_service import ConversationService
from services.errors.conversation import ConversationNotExistsError
from services.file_adapters import build_file_service
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import (
    DraftVarLoader,
    WorkflowDraftVariableService,
)

if TYPE_CHECKING:
    from controllers.console.app.workflow import LoopNodeRunPayload
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)


def _extract_trace_session_id_from_debug_args(args: Mapping[str, Any] | Any) -> dict[str, str]:
    if isinstance(args, Mapping):
        return extract_trace_session_id_from_args(args)
    return extract_trace_session_id_from_args({"trace_session_id": getattr(args, "trace_session_id", None)})


class MessageHistoryResolver(Protocol):
    def __call__(
        self,
        *,
        app: App,
        workflow: Workflow,
        end_user_id: str,
        conversation_id: str | None,
        parent_message_id: str | None,
        message_history: object = None,
    ) -> MessageHistory:
        """Resolve persisted ownership and history without modifying workflow state."""
        ...


class AdvancedChatAppGenerator(MessageBasedAppGenerator):
    def __init__(
        self,
        *,
        execution_driver: WorkflowRunDriver,
        knowledge_retrieval: KnowledgeRetriever,
        message_history_resolver: MessageHistoryResolver | None = None,
    ) -> None:
        """Inject execution, retrieval, and scoped selection adapters.

        An explicit Service API branch requires the selection adapter. Missing
        composition fails before creating generation records, never falls back.
        """
        self._execution_driver = execution_driver
        self._knowledge_retrieval = knowledge_retrieval
        self._message_history_resolver = message_history_resolver

    _dialogue_count: int

    @overload
    def generate(
        self,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: Literal[False],
        pause_state_config: PauseStateLayerConfig | None = None,
        *,
        session: Session,
        connection_context: ConnectionExecutionContext | None = None,
    ) -> Mapping[str, Any]: ...

    @overload
    def generate(
        self,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: Literal[True],
        pause_state_config: PauseStateLayerConfig | None = None,
        *,
        session: Session,
        connection_context: ConnectionExecutionContext | None = None,
    ) -> Generator[Mapping | str]: ...

    @overload
    def generate(
        self,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: bool,
        pause_state_config: PauseStateLayerConfig | None = None,
        *,
        session: Session,
        connection_context: ConnectionExecutionContext | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping]: ...

    def generate(
        self,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
        *,
        session: Session,
        connection_context: ConnectionExecutionContext | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param user: account or end user
        :param args: request args
        :param invoke_from: invoke from source
        :param streaming: is stream
        :param session: database session supplied by the caller
        """
        if not args.get("query"):
            raise ValueError("query is required")

        query = args["query"]
        if not isinstance(query, str):
            raise ValueError("query must be a string")

        query = query.replace("\x00", "")
        inputs = args["inputs"]
        message_history = None
        if invoke_from == InvokeFrom.SERVICE_API and "parent_message_id" in args:
            if self._message_history_resolver is None:
                raise ValueError("Message branch selection is not configured.")
            message_history = self._message_history_resolver(
                app=app_model,
                workflow=workflow,
                end_user_id=user.id,
                conversation_id=args.get("conversation_id"),
                parent_message_id=args["parent_message_id"],
                message_history=args.get("message_history"),
            )

        extras = {
            "auto_generate_conversation_name": args.get("auto_generate_name", False),
            **extract_external_trace_id_from_args(args),
            **extract_trace_session_id_from_args(args),
        }

        # get conversation
        conversation = None
        conversation_id = args.get("conversation_id")
        if conversation_id:
            try:
                conversation = ConversationService.get_conversation(
                    app_model=app_model, conversation_id=conversation_id, user=user, session=session
                )
            except ConversationNotExistsError:
                if invoke_from == InvokeFrom.SERVICE_API:
                    conversation = None
                else:
                    raise

        # parse files
        # TODO(QuantumGhost): Move file parsing logic to the API controller layer
        # for better separation of concerns.
        #
        # For implementation reference, see the `_parse_file` function and
        # `DraftWorkflowNodeRunApi` class which handle this properly.
        with self._bind_file_access_scope(tenant_id=app_model.tenant_id, user=user, invoke_from=invoke_from):
            files = args["files"] if args.get("files") else []
            file_extra_config = FileUploadConfigManager.convert(workflow.features_dict, is_vision=False)
            if file_extra_config:
                file_objs = file_factory.build_from_mappings(
                    mappings=files,
                    tenant_id=app_model.tenant_id,
                    config=file_extra_config,
                    access_controller=self._file_access_controller,
                )
            else:
                file_objs = []

            # convert to app config
            app_config = AdvancedChatAppConfigManager.get_app_config(app_model=app_model, workflow=workflow)

            trace_scope = create_trace_scope(
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                app_tracing=app_model.tracing,
                user_id=user.id if isinstance(user, Account) else user.session_id,
                extras=extras,
            )

            if invoke_from == InvokeFrom.DEBUGGER:
                # always enable retriever resource in debugger mode
                app_config.additional_features.show_retrieve_source = True  # type: ignore

            # init application generate entity
            application_generate_entity = AdvancedChatAppGenerateEntity(
                connection_context=connection_context,
                task_id=str(uuid.uuid4()),
                app_config=app_config,
                file_upload_config=file_extra_config,
                conversation_id=conversation.id if conversation else None,
                inputs=self._prepare_user_inputs(
                    user_inputs=inputs, variables=app_config.variables, tenant_id=app_model.tenant_id
                ),
                query=query,
                files=list(file_objs),
                message_history=message_history,
                parent_message_id=(
                    args.get("parent_message_id")
                    if message_history is not None or invoke_from not in {InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI}
                    else UUID_NIL
                ),
                user_id=user.id,
                stream=streaming,
                invoke_from=invoke_from,
                extras=extras,
                trace_scope=trace_scope,
                workflow_run_id=str(workflow_run_id),
            )
            contexts.plugin_tool_providers.set({})
            contexts.plugin_tool_providers_lock.set(threading.Lock())

            # Create repositories
            #
            # Create session factory
            session_factory = sessionmaker(bind=db.engine, expire_on_commit=False)
            # Create workflow execution(aka workflow run) repository
            if invoke_from == InvokeFrom.DEBUGGER:
                workflow_triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
            else:
                workflow_triggered_from = WorkflowRunTriggeredFrom.APP_RUN
            workflow_execution_repository = WorkflowRepositoryFactory.create_workflow_execution_repository(
                session_factory=session_factory,
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=workflow_triggered_from,
            )
            # Create workflow node execution repository
            workflow_node_execution_repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
                session_factory=session_factory,
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                files=build_file_service(session_factory=session_factory),
            )

            return self._generate(
                workflow=workflow,
                user=user,
                invoke_from=invoke_from,
                application_generate_entity=application_generate_entity,
                workflow_execution_repository=workflow_execution_repository,
                workflow_node_execution_repository=workflow_node_execution_repository,
                conversation=conversation,
                stream=streaming,
                pause_state_config=pause_state_config,
                session=session,
            )

    def resume(
        self,
        *,
        app_model: App,
        workflow: Workflow,
        user: Account | EndUser,
        conversation: Conversation,
        message: Message,
        session: Session,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        graph_runtime_state: RuntimeState,
        pause_state_config: PauseStateLayerConfig | None = None,
        response_stream_filter: ResponseStreamFilter | None = None,
        restore_file_access: Callable[[], None] = noop_restore_file_access,
    ):
        """
        Resume a paused advanced chat execution.

        ``restore_file_access`` restores host-owned grants inside the new
        execution scope before worker contexts are copied. The default callback
        leaves existing access rules unchanged.

        ``trace_scope`` is transient and excluded from generate-entity serialization,
        so resumed executions create it again before persistence layers receive the entity.
        """
        if application_generate_entity.trace_scope is None:
            application_generate_entity = application_generate_entity.model_copy(
                update={
                    "trace_scope": create_trace_scope(
                        tenant_id=app_model.tenant_id,
                        app_id=app_model.id,
                        app_tracing=app_model.tracing,
                        user_id=user.id if isinstance(user, Account) else user.session_id,
                        extras=application_generate_entity.extras,
                    )
                }
            )

        return self._generate(
            workflow=workflow,
            user=user,
            invoke_from=application_generate_entity.invoke_from,
            application_generate_entity=application_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            conversation=conversation,
            message=message,
            stream=application_generate_entity.stream,
            pause_state_config=pause_state_config,
            graph_runtime_state=graph_runtime_state,
            response_stream_filter=response_stream_filter,
            restore_file_access=restore_file_access,
            session=session,
        )

    def single_iteration_generate(
        self,
        app_model: App,
        workflow: Workflow,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
        *,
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
        app_config = AdvancedChatAppConfigManager.get_app_config(app_model=app_model, workflow=workflow)

        # init application generate entity
        application_generate_entity = AdvancedChatAppGenerateEntity(
            task_id=str(uuid.uuid4()),
            app_config=app_config,
            conversation_id=None,
            inputs={},
            query="",
            files=[],
            user_id=user.id,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            extras={
                "auto_generate_conversation_name": False,
                **_extract_trace_session_id_from_debug_args(args),
            },
            single_iteration_run=AdvancedChatAppGenerateEntity.SingleIterationRunEntity(
                node_id=node_id, inputs=args["inputs"]
            ),
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        # Create repositories
        #
        # Create session factory
        session_factory = sessionmaker(bind=db.engine, expire_on_commit=False)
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
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)

        return self._generate(
            workflow=workflow,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            conversation=None,
            stream=streaming,
            variable_loader=var_loader,
            session=session,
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
        session: Session,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param node_id: the node id
        :param user: account or end user
        :param args: request args
        :param streaming: is stream
        :param session: database session supplied by the caller
        """
        if not node_id:
            raise ValueError("node_id is required")

        if args.inputs is None:
            raise ValueError("inputs is required")

        # convert to app config
        app_config = AdvancedChatAppConfigManager.get_app_config(app_model=app_model, workflow=workflow)

        # init application generate entity
        application_generate_entity = AdvancedChatAppGenerateEntity(
            task_id=str(uuid.uuid4()),
            app_config=app_config,
            conversation_id=None,
            inputs={},
            query="",
            files=[],
            user_id=user.id,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            extras={
                "auto_generate_conversation_name": False,
                **_extract_trace_session_id_from_debug_args(args),
            },
            single_loop_run=AdvancedChatAppGenerateEntity.SingleLoopRunEntity(node_id=node_id, inputs=args.inputs),
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        # Create repositories
        #
        # Create session factory
        session_factory = sessionmaker(bind=db.engine, expire_on_commit=False)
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
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)

        return self._generate(
            workflow=workflow,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            workflow_execution_repository=workflow_execution_repository,
            workflow_node_execution_repository=workflow_node_execution_repository,
            conversation=None,
            stream=streaming,
            variable_loader=var_loader,
            session=session,
        )

    def _generate(
        self,
        *,
        workflow: Workflow,
        user: Account | EndUser,
        invoke_from: InvokeFrom,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        session: Session,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        conversation: Conversation | None = None,
        message: Message | None = None,
        stream: bool = True,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        pause_state_config: PauseStateLayerConfig | None = None,
        graph_runtime_state: RuntimeState | None = None,
        response_stream_filter: ResponseStreamFilter | None = None,
        restore_file_access: Callable[[], None] = noop_restore_file_access,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        On resume, HITL submissions must already be committed. Restore their
        EndUser file grants before capturing worker and response contexts.

        :param workflow: Workflow
        :param user: account or end user
        :param invoke_from: invoke from source
        :param application_generate_entity: application generate entity
        :param session: database session supplied by the caller
        :param workflow_execution_repository: repository for workflow execution
        :param workflow_node_execution_repository: repository for workflow node execution
        :param conversation: conversation
        :param stream: is stream
        """
        with self._bind_file_access_scope(
            tenant_id=application_generate_entity.app_config.tenant_id,
            user=user,
            invoke_from=invoke_from,
        ):
            grant_file_default_access(application_generate_entity.app_config.variables)
            # Restore grants before copying contexts for both workers and responses.
            restore_file_access()
            is_first_conversation = conversation is None

            if conversation is not None and message is not None:
                pass
            else:
                conversation, message = self._init_generate_records(
                    application_generate_entity,
                    conversation,
                    session=session,
                )

            if is_first_conversation:
                # update conversation features
                conversation.override_model_configs = workflow.features
                session.commit()
                session.refresh(conversation)

            # Single-node debug runs also create throwaway Conversations; only a
            # Chatflow debug chat supersedes the editor's previous participant.
            is_debug_chat_run = (
                invoke_from == InvokeFrom.DEBUGGER
                and application_generate_entity.single_iteration_run is None
                and application_generate_entity.single_loop_run is None
            )
            if is_first_conversation and is_debug_chat_run:
                # Debug Conversations are hidden from the Console list and have no
                # delete affordance, so a new one abandons the previous participant.
                ConversationService.retire_superseded_debug_conversations(
                    session=session,
                    tenant_id=application_generate_entity.app_config.tenant_id,
                    app_id=application_generate_entity.app_config.app_id,
                    account_id=application_generate_entity.user_id,
                    current_conversation_id=conversation.id,
                )

            # get conversation dialogue count
            # NOTE: dialogue_count should not start from 0,
            # because during the first conversation, dialogue_count should be 1.
            self._dialogue_count = (
                len(application_generate_entity.message_history.message_ids) + 1
                if application_generate_entity.message_history is not None
                else get_thread_messages_length(conversation.id, session=session) + 1
            )

            # init queue manager
            queue_manager = MessageBasedAppQueueManager(
                task_id=application_generate_entity.task_id,
                user_id=application_generate_entity.user_id,
                invoke_from=application_generate_entity.invoke_from,
                conversation_id=conversation.id,
                app_mode=conversation.mode,
                message_id=message.id,
            )

            # new thread with request context and contextvars
            context = contextvars.copy_context()

            worker_thread = threading.Thread(
                target=self._generate_worker,
                kwargs={
                    "flask_app": current_app._get_current_object(),  # type: ignore
                    "application_generate_entity": application_generate_entity,
                    "queue_manager": queue_manager,
                    "conversation_id": conversation.id,
                    "message_id": message.id,
                    "context": context,
                    "variable_loader": variable_loader,
                    "workflow_execution_repository": workflow_execution_repository,
                    "workflow_node_execution_repository": workflow_node_execution_repository,
                    "pause_state_config": pause_state_config,
                    "graph_runtime_state": graph_runtime_state,
                    "response_stream_filter": response_stream_filter,
                },
            )

            with self._web_workflow_launch(
                application_generate_entity,
                workflow=workflow,
                user=user,
                conversation_id=conversation.id,
                resume=graph_runtime_state is not None,
            ):
                worker_thread.start()

            # Capture the scalar fields needed by the response pipeline before
            # releasing the request-scoped SQLAlchemy session.
            workflow_snapshot = WorkflowSnapshot.from_workflow(workflow)
            conversation_snapshot = ConversationSnapshot.from_conversation(conversation)
            message_snapshot = MessageSnapshot.from_message(message)
            session.close()

            try:
                response = self._handle_advanced_chat_response(
                    application_generate_entity=application_generate_entity,
                    workflow=workflow_snapshot,
                    queue_manager=queue_manager,
                    conversation=conversation_snapshot,
                    message=message_snapshot,
                    user=user,
                    stream=stream,
                    draft_var_saver_factory=self._get_draft_var_saver_factory(
                        invoke_from,
                        account=user,
                        tenant_id=application_generate_entity.app_config.tenant_id,
                    ),
                )
                converted_response = AdvancedChatAppGenerateResponseConverter.convert(
                    response=response,
                    invoke_from=invoke_from,
                )
            except BaseException:
                self._join_worker_thread(worker_thread)
                raise

            if isinstance(converted_response, Generator):
                return self._wrap_stream_with_worker_thread_join(converted_response, worker_thread)

            self._join_worker_thread(worker_thread)
            return converted_response

    def _generate_worker(
        self,
        flask_app: Flask,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        queue_manager: AppQueueManager,
        conversation_id: str,
        message_id: str,
        context: contextvars.Context,
        variable_loader: VariableLoader,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        graph_runtime_state: RuntimeState | None = None,
        response_stream_filter: ResponseStreamFilter | None = None,
        pause_state_config: PauseStateLayerConfig | None = None,
    ):
        """
        Generate worker in a new thread.
        :param flask_app: Flask app
        :param application_generate_entity: application generate entity
        :param queue_manager: queue manager
        :param conversation_id: conversation ID
        :param message_id: message ID
        :return:
        """

        with (
            preserve_flask_contexts(flask_app, context_vars=context),
            self._web_workflow_worker(application_generate_entity),
        ):
            # The caller blocks on the queue until this worker publishes an event, so a
            # failure while preparing the run must be published like a failure during it.
            try:
                # get conversation and message
                conversation = self._get_conversation(conversation_id)
                message = self._get_message(message_id)

                with Session(db.engine, expire_on_commit=False) as session:
                    workflow = session.scalar(
                        select(Workflow).where(
                            Workflow.tenant_id == application_generate_entity.app_config.tenant_id,
                            Workflow.app_id == application_generate_entity.app_config.app_id,
                            Workflow.id == application_generate_entity.app_config.workflow_id,
                        )
                    )
                    if workflow is None:
                        raise ValueError("Workflow not found")
                    if graph_runtime_state is not None:
                        self._restore_workflow_run_graph(
                            session=session,
                            workflow=workflow,
                            workflow_run_id=application_generate_entity.workflow_run_id,
                        )

                    # Determine system_user_id based on invocation source
                    is_external_api_call = application_generate_entity.invoke_from in {
                        InvokeFrom.WEB_APP,
                        InvokeFrom.SERVICE_API,
                    }

                    if is_external_api_call:
                        # For external API calls, use end user's session ID
                        end_user = session.scalar(
                            select(EndUser).where(EndUser.id == application_generate_entity.user_id)
                        )
                        system_user_id = end_user.session_id if end_user else ""
                    else:
                        # For internal calls, use the original user ID
                        system_user_id = application_generate_entity.user_id

                    app = session.scalar(select(App).where(App.id == application_generate_entity.app_config.app_id))
                    if app is None:
                        raise ValueError("App not found")

                runner = AdvancedChatAppRunner(
                    application_generate_entity=application_generate_entity,
                    execution_driver=self._execution_driver,
                    knowledge_retrieval=self._knowledge_retrieval,
                    queue_manager=queue_manager,
                    conversation=conversation,
                    message=message,
                    dialogue_count=self._dialogue_count,
                    variable_loader=variable_loader,
                    workflow=workflow,
                    system_user_id=system_user_id,
                    app=app,
                    graph_runtime_state=graph_runtime_state,
                    response_stream_filter=response_stream_filter,
                )
            except Exception as e:
                logger.exception("Failed to prepare the chatflow run")
                queue_manager.publish_error(e, PublishFrom.APPLICATION_MANAGER)
                db.session.close()
                return

            try:
                if application_generate_entity.message_history is not None:
                    if self._message_history_resolver is None:
                        raise ValueError("Message branch selection is not configured.")
                    history = self._message_history_resolver(
                        app=app,
                        workflow=workflow,
                        end_user_id=application_generate_entity.user_id,
                        conversation_id=conversation_id,
                        parent_message_id=application_generate_entity.parent_message_id,
                        message_history=application_generate_entity.message_history,
                    )
                    if history != application_generate_entity.message_history:
                        raise ValueError("Selected message history changed before execution.")
                with active_workflow_task(application_generate_entity.task_id):
                    self._execution_driver(
                        runner, pause_state_config, workflow_execution_repository, workflow_node_execution_repository
                    )
            except GenerateTaskStoppedError:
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
            finally:
                db.session.close()

    def _handle_advanced_chat_response(
        self,
        *,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        workflow: WorkflowSnapshot,
        queue_manager: AppQueueManager,
        conversation: ConversationSnapshot,
        message: MessageSnapshot,
        user: Account | EndUser,
        draft_var_saver_factory: DraftVariableSaverFactory,
        stream: bool = False,
    ) -> ChatbotAppBlockingResponse | AdvancedChatPausedBlockingResponse | Generator[ChatbotAppStreamResponse]:
        """
        Handle response.
        :param application_generate_entity: application generate entity
        :param workflow: workflow
        :param queue_manager: queue manager
        :param conversation: conversation
        :param message: message
        :param user: account or end user
        :param stream: is stream
        :return:
        """
        # init generate task pipeline
        generate_task_pipeline = AdvancedChatAppGenerateTaskPipeline(
            application_generate_entity=application_generate_entity,
            workflow=workflow,
            queue_manager=queue_manager,
            conversation=conversation,
            message=message,
            user=user,
            dialogue_count=self._dialogue_count,
            stream=stream,
            draft_var_saver_factory=draft_var_saver_factory,
        )

        try:
            return generate_task_pipeline.process()
        except ValueError as e:
            if len(e.args) > 0 and e.args[0] == "I/O operation on closed file.":  # ignore this error
                raise GenerateTaskStoppedError() from e
            else:
                logger.exception("Failed to process generate task pipeline, conversation_id: %s", conversation.id)
                raise e
