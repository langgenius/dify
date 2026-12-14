from __future__ import annotations

import contextvars
import logging
import threading
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, overload

from flask import Flask, current_app
from pydantic import ValidationError

import contexts
from configs import dify_config
from constants import UUID_NIL
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from core.app.entities.task_entities import (
    AdvancedChatPausedBlockingResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.helper.trace_id_helper import extract_external_trace_id_from_args, extract_trace_session_id_from_args
from extensions.tracing import create_trace_scope
from factories import file_factory
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.runtime import RuntimeState
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from libs.flask_utils import preserve_flask_contexts
from models import Account, App, Conversation, EndUser, Message, WorkflowNodeExecutionTriggeredFrom
from models.enums import WorkflowRunTriggeredFrom
from services.app.file_input_defaults import grant_file_default_access
from services.app.generation.input_adapter import AppInputAdapter, noop_restore_file_access
from services.app.generation.ports import (
    ConversationSnapshot,
    MessageSnapshot,
)
from services.app.generation.ports import (
    WorkflowSnapshot as GenerationWorkflowSnapshot,
)
from services.errors.conversation import ConversationNotExistsError
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.execution.adapters.chatflow.app_config_manager import AdvancedChatAppConfigManager
from services.workflow.execution.adapters.chatflow.app_runner import AdvancedChatAppRunner
from services.workflow.execution.adapters.chatflow.generate_response_converter import (
    AdvancedChatAppGenerateResponseConverter,
)
from services.workflow.execution.adapters.chatflow.generate_task_pipeline import AdvancedChatAppGenerateTaskPipeline
from services.workflow.execution.adapters.chatflow.record_preparation import prepare_chat_records
from services.workflow.execution.adapters.workflow.active_workflow_tasks import active_workflow_task
from services.workflow.execution.chatflow_ports import ChatflowRuntime
from services.workflow.execution.generation_service import generate_response
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository

if TYPE_CHECKING:
    from services.workflow.execution.contracts import WorkflowRunDriver

logger = logging.getLogger(__name__)


class AdvancedChatAppGenerator(AppInputAdapter):
    _dialogue_count: int

    def __init__(
        self,
        *,
        runtime: ChatflowRuntime,
        execution_driver: WorkflowRunDriver,
        draft_variable_loader: Callable[[WorkflowSnapshot, str], VariableLoader] | None = None,
        draft_variable_saver: Callable[[str, Account], DraftVariableSaverFactory] | None = None,
    ) -> None:
        super().__init__(
            draft_variable_loader=draft_variable_loader,
            draft_variable_saver=draft_variable_saver,
        )
        self._runtime = runtime
        self._execution_driver = execution_driver

    @overload
    def generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: Literal[False],
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any]: ...

    @overload
    def generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: Literal[True],
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Generator[Mapping | str]: ...

    @overload
    def generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: bool,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping]: ...

    def generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_run_id: str,
        streaming: bool = True,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param user: account or end user
        :param args: request args
        :param invoke_from: invoke from source
        :param streaming: is stream
        """
        if not args.get("query"):
            raise ValueError("query is required")

        query = args["query"]
        if not isinstance(query, str):
            raise ValueError("query must be a string")

        query = query.replace("\x00", "")
        inputs = args["inputs"]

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
                conversation = self._runtime.chat_records.conversation(
                    app_id=app_model.id,
                    conversation_id=conversation_id,
                    account_id=user.id if isinstance(user, Account) else None,
                    end_user_id=user.id if isinstance(user, EndUser) else None,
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
                task_id=str(uuid.uuid4()),
                app_config=app_config,
                file_upload_config=file_extra_config,
                conversation_id=conversation.id if conversation else None,
                inputs=self._prepare_user_inputs(
                    user_inputs=inputs, variables=app_config.variables, tenant_id=app_model.tenant_id
                ),
                query=query,
                files=list(file_objs),
                parent_message_id=(
                    args.get("parent_message_id")
                    if invoke_from not in {InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI}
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
            # Create workflow execution(aka workflow run) repository
            if invoke_from == InvokeFrom.DEBUGGER:
                workflow_triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
            else:
                workflow_triggered_from = WorkflowRunTriggeredFrom.APP_RUN
            workflow_execution_repository = self._runtime.execution_writer(
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=workflow_triggered_from,
            )
            # Create workflow node execution repository
            workflow_node_execution_repository = self._runtime.node_writer(
                tenant_id=app_model.tenant_id,
                user=user,
                app_id=application_generate_entity.app_config.app_id,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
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
            )

    def resume(
        self,
        *,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        conversation: Conversation,
        message: Message,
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

        Restore committed HITL file grants in the new execution scope before
        copying worker contexts; the default callback leaves grants unchanged.

        ``trace_scope`` is excluded from generate-entity serialization. Recreate
        it from the admitted app and saved correlation before resuming persistence.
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
        )

    def single_iteration_generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param node_id: the node id
        :param user: account or end user
        :param args: request args
        :param streaming: is streamed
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
                **extract_trace_session_id_from_args(args),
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
        # Create workflow execution(aka workflow run) repository
        workflow_execution_repository = self._runtime.execution_writer(
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )
        # Create workflow node execution repository
        workflow_node_execution_repository = self._runtime.node_writer(
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
        )
        if self.draft_variable_loader is None:
            raise ValueError("Draft variable loader is required for debugging")
        var_loader = self.draft_variable_loader(workflow, user.id)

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
        )

    def single_loop_generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param app_model: App
        :param workflow: Workflow
        :param node_id: the node id
        :param user: account or end user
        :param args: request args
        :param streaming: is stream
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
                **extract_trace_session_id_from_args(args),
            },
            single_loop_run=AdvancedChatAppGenerateEntity.SingleLoopRunEntity(node_id=node_id, inputs=args["inputs"]),
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        # Create repositories
        #
        # Create session factory
        # Create workflow execution(aka workflow run) repository
        workflow_execution_repository = self._runtime.execution_writer(
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )
        # Create workflow node execution repository
        workflow_node_execution_repository = self._runtime.node_writer(
            tenant_id=app_model.tenant_id,
            user=user,
            app_id=application_generate_entity.app_config.app_id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
        )
        if self.draft_variable_loader is None:
            raise ValueError("Draft variable loader is required for debugging")
        var_loader = self.draft_variable_loader(workflow, user.id)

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
        )

    def _generate(
        self,
        *,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        invoke_from: InvokeFrom,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        conversation: Conversation | None = None,
        message: Message | None = None,
        stream: bool = True,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        pause_state_config: PauseStateLayerConfig | None = None,
        graph_runtime_state: RuntimeState | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        response_stream_filter: ResponseStreamFilter | None = None,
        restore_file_access: Callable[[], None] = noop_restore_file_access,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        HITL submissions must be committed before restoring their EndUser file
        grants, which occurs before worker and response contexts are captured.

        :param workflow: Workflow
        :param user: account or end user
        :param invoke_from: invoke from source
        :param application_generate_entity: application generate entity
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
            restore_file_access()
            is_first_conversation = conversation is None

            if conversation is None or message is None:
                conversation, message = self._runtime.chat_records.initialize(
                    tenant_id=application_generate_entity.app_config.tenant_id,
                    app_id=application_generate_entity.app_config.app_id,
                    conversation_id=conversation.id if conversation is not None else None,
                    seed=prepare_chat_records(application_generate_entity, workflow.features),
                )
                application_generate_entity.conversation_id = conversation.id
                application_generate_entity.is_new_conversation = is_first_conversation

            if (
                is_first_conversation
                and invoke_from == InvokeFrom.DEBUGGER
                and application_generate_entity.single_iteration_run is None
                and application_generate_entity.single_loop_run is None
            ):
                self._runtime.chat_records.retire_superseded_debug_conversations(
                    tenant_id=application_generate_entity.app_config.tenant_id,
                    app_id=application_generate_entity.app_config.app_id,
                    account_id=application_generate_entity.user_id,
                    current_conversation_id=conversation.id,
                )
            self._dialogue_count = self._runtime.chat_records.dialogue_count(conversation.id)

            # The repositories return detached records; capture the scalar fields
            # needed by the response pipeline.
            workflow_snapshot = GenerationWorkflowSnapshot.from_workflow(workflow)
            conversation_snapshot = ConversationSnapshot.from_conversation(conversation)
            message_snapshot = MessageSnapshot.from_message(message)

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
                    "system_user_id": user.id if isinstance(user, Account) else user.session_id or "",
                    "variable_loader": variable_loader,
                    "workflow_execution_repository": workflow_execution_repository,
                    "workflow_node_execution_repository": workflow_node_execution_repository,
                    "pause_state_config": pause_state_config,
                    "graph_runtime_state": graph_runtime_state,
                    "graph_engine_layers": graph_engine_layers,
                    "response_stream_filter": response_stream_filter,
                },
            )

            def respond():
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
                return converted_response

            return generate_response(worker=worker_thread, respond=respond)

    def _generate_worker(
        self,
        flask_app: Flask,
        system_user_id: str,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        queue_manager: AppQueueManager,
        conversation_id: str,
        message_id: str,
        context: contextvars.Context,
        variable_loader: VariableLoader,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        graph_runtime_state: RuntimeState | None = None,
        graph_engine_layers: Sequence[Layer] = (),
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

        with preserve_flask_contexts(flask_app, context_vars=context):
            try:
                config = application_generate_entity.app_config
                app, conversation, message = self._runtime.chat_records.load(
                    tenant_id=config.tenant_id,
                    app_id=config.app_id,
                    conversation_id=conversation_id,
                    message_id=message_id,
                )
                workflow = self._runtime.contexts.workflow(
                    tenant_id=config.tenant_id,
                    app_id=config.app_id,
                    workflow_id=config.workflow_id,
                )
                if graph_runtime_state is not None:
                    workflow = self._runtime.contexts.restore_graph(
                        workflow, application_generate_entity.workflow_run_id
                    )
                runner = AdvancedChatAppRunner(
                    runtime=self._runtime,
                    draft_variable_saver=self.draft_variable_saver,
                    application_generate_entity=application_generate_entity,
                    queue_manager=queue_manager,
                    conversation=conversation,
                    message=message,
                    dialogue_count=self._dialogue_count,
                    variable_loader=variable_loader,
                    workflow=workflow,
                    system_user_id=system_user_id,
                    app=app,
                    graph_engine_layers=graph_engine_layers,
                    graph_runtime_state=graph_runtime_state,
                    response_stream_filter=response_stream_filter,
                )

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

    def _handle_advanced_chat_response(
        self,
        *,
        application_generate_entity: AdvancedChatAppGenerateEntity,
        workflow: GenerationWorkflowSnapshot,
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
            contexts=self._runtime.contexts,
            chat_records=self._runtime.chat_records,
            application_generate_entity=application_generate_entity,
            workflow=workflow,
            queue_manager=queue_manager,
            conversation=conversation,
            message=message,
            user=user,
            dialogue_count=self._dialogue_count,
            stream=stream,
            draft_var_saver_factory=draft_var_saver_factory,
            tool_providers=self._runtime.tool_providers,
        )

        try:
            return generate_task_pipeline.process()
        except ValueError as e:
            if len(e.args) > 0 and e.args[0] == "I/O operation on closed file.":  # ignore this error
                raise GenerateTaskStoppedError() from e
            else:
                logger.exception("Failed to process generate task pipeline, conversation_id: %s", conversation.id)
                raise e
