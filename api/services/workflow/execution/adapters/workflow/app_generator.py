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
from constants.trigger import is_trigger_node_type
from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.entities.app_invoke_entities import InvokeFrom, WorkflowAppGenerateEntity
from core.app.entities.task_entities import (
    WorkflowAppBlockingResponse,
    WorkflowAppPausedBlockingResponse,
    WorkflowAppStreamResponse,
)
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.helper.trace_id_helper import (
    extract_external_trace_id_from_args,
    extract_parent_trace_context_from_args,
    extract_trace_session_id_from_args,
)
from extensions.tracing import create_trace_scope
from factories import file_factory
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.runtime import RuntimeState
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from libs.flask_utils import preserve_flask_contexts
from models.account import Account
from models.enums import WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from services.app.file_input_defaults import grant_file_default_access
from services.app.generation.input_adapter import AppInputAdapter, noop_restore_file_access
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.execution.adapters.node_factory import get_default_root_node_id
from services.workflow.execution.adapters.workflow.active_workflow_tasks import active_workflow_task
from services.workflow.execution.adapters.workflow.app_config_manager import WorkflowAppConfigManager
from services.workflow.execution.adapters.workflow.app_queue_manager import WorkflowAppQueueManager
from services.workflow.execution.adapters.workflow.app_runner import WorkflowAppRunner, WorkflowExecutionCancellation
from services.workflow.execution.adapters.workflow.generate_response_converter import (
    WorkflowAppGenerateResponseConverter,
)
from services.workflow.execution.adapters.workflow.generate_task_pipeline import WorkflowAppGenerateTaskPipeline
from services.workflow.execution.generation_service import generate_response
from services.workflow.execution.ports import WorkflowRuntime
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository

if TYPE_CHECKING:
    from services.workflow.execution.contracts import WorkflowRunDriver
    from services.workflow_execution_identity import WorkflowExecutionIdentity

logger = logging.getLogger(__name__)


class WorkflowAppGenerator(AppInputAdapter):
    def __init__(
        self,
        *,
        runtime: WorkflowRuntime,
        execution_driver: WorkflowRunDriver,
        draft_variable_loader: Callable[[WorkflowSnapshot, str], VariableLoader] | None = None,
        draft_variable_saver: Callable[[str, Account], DraftVariableSaverFactory] | None = None,
        cancellation: WorkflowExecutionCancellation | None = None,
    ) -> None:
        self._runtime = runtime
        self._execution_driver = execution_driver
        super().__init__(
            draft_variable_loader=draft_variable_loader,
            draft_variable_saver=draft_variable_saver,
        )
        self._cancellation = cancellation

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[True],
        call_depth: int,
        workflow_run_id: str | uuid.UUID | None = None,
        task_id: str | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        capture_agent_evaluation_trace: bool = False,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Generator[Mapping[str, Any] | str]: ...

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[False],
        call_depth: int,
        workflow_run_id: str | uuid.UUID | None = None,
        task_id: str | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        capture_agent_evaluation_trace: bool = False,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any]: ...

    @overload
    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool,
        call_depth: int,
        workflow_run_id: str | uuid.UUID | None = None,
        task_id: str | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        capture_agent_evaluation_trace: bool = False,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any] | Generator[Mapping[str, Any] | str]: ...

    def generate(
        self,
        *,
        execution_identity: WorkflowExecutionIdentity,
        app_model: App,
        workflow: WorkflowSnapshot,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
        call_depth: int = 0,
        workflow_run_id: str | uuid.UUID | None = None,
        task_id: str | None = None,
        triggered_from: WorkflowRunTriggeredFrom | None = None,
        root_node_id: str | None = None,
        graph_engine_layers: Sequence[Layer] = (),
        allow_human_input: bool = True,
        capture_agent_evaluation_trace: bool = False,
        pause_state_config: PauseStateLayerConfig | None = None,
    ) -> Mapping[str, Any] | Generator[Mapping[str, Any] | str]:
        with self._bind_file_access_scope(tenant_id=app_model.tenant_id, user=user, invoke_from=invoke_from):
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

            # convert to app config
            app_config = WorkflowAppConfigManager.get_app_config(
                app_model=app_model,
                workflow=workflow,
            )

            inputs: Mapping[str, Any] = args["inputs"]

            extras = {
                "capture_agent_evaluation_trace": capture_agent_evaluation_trace,
                **extract_external_trace_id_from_args(args),
                **extract_parent_trace_context_from_args(args),
                **extract_trace_session_id_from_args(args),
            }
            trace_scope = create_trace_scope(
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
                )
            # init application generate entity
            application_generate_entity = WorkflowAppGenerateEntity(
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
            # Create session factory
            # Create workflow execution(aka workflow run) repository
            if triggered_from is not None:
                # Use explicitly provided triggered_from (for async triggers)
                workflow_triggered_from = triggered_from
            elif invoke_from == InvokeFrom.DEBUGGER:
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
            )

    def resume(
        self,
        *,
        app_model: App,
        workflow: WorkflowSnapshot,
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
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Resume a paused workflow execution using the persisted runtime state.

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

    def _generate(
        self,
        *,
        app_model: App,
        workflow: WorkflowSnapshot,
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
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        HITL submissions must be committed before restoring their EndUser file
        grants, which occurs before worker and response contexts are captured.

        :param app_model: App
        :param workflow: Workflow
        :param user: account or end user
        :param application_generate_entity: application generate entity
        :param invoke_from: invoke from source
        :param workflow_execution_repository: repository for workflow execution
        :param workflow_node_execution_repository: repository for workflow node execution
        :param streaming: is stream
        """
        with self._bind_file_access_scope(
            tenant_id=application_generate_entity.app_config.tenant_id,
            user=user,
            invoke_from=invoke_from,
        ):
            grant_file_default_access(application_generate_entity.app_config.variables)
            restore_file_access()
            if self._cancellation is not None:
                self._cancellation.raise_if_cancelled()
            # init queue manager
            queue_manager = WorkflowAppQueueManager(
                task_id=application_generate_entity.task_id,
                user_id=application_generate_entity.user_id,
                invoke_from=application_generate_entity.invoke_from,
                app_mode=app_model.mode,
            )

            # new thread with request context and contextvars
            context = contextvars.copy_context()

            worker_thread = threading.Thread(
                target=self._generate_worker,
                kwargs={
                    "flask_app": current_app._get_current_object(),  # type: ignore
                    "workflow": workflow,
                    "application_generate_entity": application_generate_entity,
                    "queue_manager": queue_manager,
                    "context": context,
                    "system_user_id": user.id if isinstance(user, Account) else user.session_id or "",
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

            draft_var_saver_factory = self._get_draft_var_saver_factory(
                invoke_from,
                user,
                tenant_id=app_model.tenant_id,
            )

            def respond():
                response = self._handle_response(
                    application_generate_entity=application_generate_entity,
                    workflow=workflow,
                    queue_manager=queue_manager,
                    user=user,
                    draft_var_saver_factory=draft_var_saver_factory,
                    stream=streaming,
                )
                converted_response = WorkflowAppGenerateResponseConverter.convert(
                    response=response,
                    invoke_from=invoke_from,
                )
                return converted_response

            return generate_response(worker=worker_thread, respond=respond)

    def single_iteration_generate(
        self,
        app_model: App,
        workflow: WorkflowSnapshot,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
        *,
        execution_identity: WorkflowExecutionIdentity,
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
        app_config = WorkflowAppConfigManager.get_app_config(app_model=app_model, workflow=workflow)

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
                **extract_trace_session_id_from_args(args),
            },
            single_iteration_run=WorkflowAppGenerateEntity.SingleIterationRunEntity(
                node_id=node_id, inputs=args["inputs"]
            ),
            workflow_execution_id=str(uuid.uuid4()),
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
        workflow: WorkflowSnapshot,
        node_id: str,
        user: Account | EndUser,
        args: Mapping[str, Any],
        streaming: bool = True,
        *,
        execution_identity: WorkflowExecutionIdentity,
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
        app_config = WorkflowAppConfigManager.get_app_config(app_model=app_model, workflow=workflow)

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
                **extract_trace_session_id_from_args(args),
            },
            single_loop_run=WorkflowAppGenerateEntity.SingleLoopRunEntity(
                node_id=node_id, inputs=args.get("inputs") or {}
            ),
            workflow_execution_id=str(uuid.uuid4()),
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
        system_user_id: str,
        workflow: WorkflowSnapshot,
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
        :param workflow: selected revision, preserved across worker startup
        :param application_generate_entity: application generate entity
        :param queue_manager: queue manager
        :return:
        """
        with preserve_flask_contexts(flask_app, context_vars=context):
            try:
                if graph_runtime_state is not None:
                    workflow = self._runtime.contexts.restore_graph(
                        workflow, application_generate_entity.workflow_execution_id
                    )
                runner = WorkflowAppRunner(
                    runtime=self._runtime,
                    draft_variable_saver=self.draft_variable_saver,
                    cancellation=self._cancellation,
                    application_generate_entity=application_generate_entity,
                    queue_manager=queue_manager,
                    variable_loader=variable_loader,
                    workflow=workflow,
                    system_user_id=system_user_id,
                    root_node_id=root_node_id,
                    graph_engine_layers=graph_engine_layers,
                    graph_runtime_state=graph_runtime_state,
                    response_stream_filter=response_stream_filter,
                )

                with active_workflow_task(application_generate_entity.task_id):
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
        workflow: WorkflowSnapshot,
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
            logs=self._runtime.logs,
            contexts=self._runtime.contexts,
            application_generate_entity=application_generate_entity,
            workflow=workflow,
            queue_manager=queue_manager,
            user=user,
            draft_var_saver_factory=draft_var_saver_factory,
            stream=stream,
            tool_providers=self._runtime.tool_providers,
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
