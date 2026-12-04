import contextvars
import json
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Generator, Mapping
from typing import TYPE_CHECKING, Any, Literal, Protocol, overload

from flask import Flask, current_app
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import contexts
from configs import dify_config
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.draft_variable_saver import DraftVariableSaverFactory
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfigManager
from core.app.apps.pipeline.pipeline_queue_manager import PipelineQueueManager
from core.app.apps.pipeline.pipeline_runner import PipelineDocumentStore, PipelineRunner
from core.app.apps.workflow.generate_response_converter import WorkflowAppGenerateResponseConverter
from core.app.apps.workflow.generate_task_pipeline import WorkflowAppGenerateTaskPipeline
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from core.app.entities.task_entities import (
    WorkflowAppBlockingResponse,
    WorkflowAppPausedBlockingResponse,
    WorkflowAppStreamResponse,
)
from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
)
from core.datasource.online_drive.online_drive_plugin import OnlineDriveDatasourcePlugin
from core.entities.knowledge_entities import PipelineDataset, PipelineDocument
from core.rag.index_processor.constant.index_type import IndexStructureType
from core.workflow.file_reference import resolve_local_file_record_id
from core.workflow.nodes.knowledge_index.protocols import SummaryIndexServiceProtocol
from extensions.ext_database import db
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from graphon.variable_loader import DUMMY_VARIABLE_LOADER, VariableLoader
from libs.datetime_utils import naive_utc_now
from libs.flask_utils import preserve_flask_contexts
from models import Account, EndUser, Workflow, WorkflowNodeExecutionTriggeredFrom
from models.dataset import Document, DocumentPipelineExecutionLog, Pipeline, build_built_in_field_values
from models.enums import DataSourceType, DocumentCreatedFrom, WorkflowRunTriggeredFrom
from models.model import AppMode
from services.data_source.credential_gateway import ActorAwareDatasourceCredentialGateway
from services.file_service import FileService
from services.knowledge.documents.creation import check_document_creation_limits
from services.knowledge.documents.creation_adapters import load_document_creation_environment
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import PENDING_UPLOAD_CLEANUP_IDS_KEY
from services.knowledge.indexing.locks import current_pipeline_lease
from services.rag_pipeline.drive import get_files_in_folder
from services.rag_pipeline.rag_pipeline_task_proxy import dispatch_pipeline_jobs
from services.workflow.persistence import WorkflowExecutionRepository, WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVarLoader, WorkflowDraftVariableService

if TYPE_CHECKING:
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)

# Mirrors the ``documents.name`` column length (``String(255)``).
DOCUMENT_NAME_MAX_LENGTH = 255
DEFAULT_DOCUMENT_NAME = "untitled"


class PipelineFileAdmission(Protocol):
    """Decides whether an uploaded file may enter a pipeline run (for example, a malware scan).

    Returns ``None`` to admit the file, otherwise the reason to record on the document.
    """

    def __call__(self, *, tenant_id: str, dataset_id: str, upload_file_id: str) -> str | None: ...


class PipelineFileRejectedError(ValueError):
    """The uploaded file of this pipeline run was not admitted; the message is the stored document error."""


class PipelineGenerator(BaseAppGenerator):
    def __init__(
        self,
        *,
        execution_driver: "WorkflowRunDriver",
        run_writer: Callable[[str, Account | EndUser, str, WorkflowRunTriggeredFrom], WorkflowExecutionRepository],
        node_writer: Callable[
            [str, Account | EndUser, str, WorkflowNodeExecutionTriggeredFrom], WorkflowNodeExecutionRepository
        ],
        documents: PipelineDocumentStore,
        credentials: ActorAwareDatasourceCredentialGateway,
        knowledge_retrieval: "KnowledgeRetriever",
        summary_index_service: SummaryIndexServiceProtocol,
        files: FileService,
        file_admission: PipelineFileAdmission,
    ) -> None:
        self._run_writer = run_writer
        self._node_writer = node_writer
        self._execution_driver = execution_driver
        self._documents = documents
        self._credentials = credentials
        self._knowledge_retrieval = knowledge_retrieval
        self._summary_index_service = summary_index_service
        self._files = files
        self._file_admission = file_admission

    @overload
    def generate(
        self,
        *,
        session: Session,
        pipeline: Pipeline,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[True],
        call_depth: int,
        workflow_thread_pool_id: str | None,
        is_retry: bool = False,
        credential_actor_id: str | None = None,
    ) -> Generator[Mapping | str]: ...

    @overload
    def generate(
        self,
        *,
        session: Session,
        pipeline: Pipeline,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: Literal[False],
        call_depth: int,
        workflow_thread_pool_id: str | None,
        is_retry: bool = False,
        credential_actor_id: str | None = None,
    ) -> Mapping[str, Any]: ...

    @overload
    def generate(
        self,
        *,
        session: Session,
        pipeline: Pipeline,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool,
        call_depth: int,
        workflow_thread_pool_id: str | None,
        is_retry: bool = False,
        credential_actor_id: str | None = None,
    ) -> Mapping[str, Any] | Generator[Mapping | str]: ...

    def generate(
        self,
        *,
        session: Session,
        pipeline: Pipeline,
        workflow: Workflow,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
        call_depth: int = 0,
        workflow_thread_pool_id: str | None = None,
        is_retry: bool = False,
        credential_actor_id: str | None = None,
    ) -> Mapping[str, Any] | Generator[Mapping | str] | None:
        """Run a pipeline with a dataset and datasource arguments for its workflow.

        Input validation errors propagate before document or execution-log rows are
        added. Valid inputs are prepared once and shared by every datasource item.
        Published document rows and their delivery instructions commit together before dispatch.
        """
        # Add null check for dataset

        dataset = self._documents.get_pipeline_dataset(pipeline, session=session)
        if not dataset:
            raise ValueError("Pipeline dataset is required")
        inputs: Mapping[str, Any] = args["inputs"]
        start_node_id: str = args["start_node_id"]
        datasource_type = DatasourceProviderType(args["datasource_type"])
        datasource_info_list: list[Mapping[str, Any]] = self._format_datasource_info_list(
            datasource_type,
            args["datasource_info_list"],
            pipeline,
            workflow,
            start_node_id,
            user,
            credential_actor_id=credential_actor_id,
        )
        batch = time.strftime("%Y%m%d%H%M%S") + str(secrets.randbelow(900000) + 100000)
        # convert to app config
        pipeline_config = PipelineConfigManager.get_pipeline_config(
            pipeline=pipeline, workflow=workflow, start_node_id=start_node_id
        )
        # Validate once before staging document rows; every datasource item shares the result.
        prepared_inputs = self._prepare_user_inputs(
            user_inputs=inputs,
            variables=pipeline_config.rag_pipeline_variables,
            tenant_id=pipeline.tenant_id,
            strict_type_validation=invoke_from == InvokeFrom.SERVICE_API,
        )
        original_id = args.get("original_document_id")
        if original_id and len(datasource_info_list) != 1:
            raise ValueError("Reprocessing a document requires exactly one datasource item")
        documents: list[Document] = []
        publishing = invoke_from == InvokeFrom.PUBLISHED_PIPELINE and not is_retry
        if publishing and not original_id:
            creation_environment = load_document_creation_environment(pipeline.tenant_id)
            check_document_creation_limits(len(datasource_info_list), creation_environment.limits)
        if publishing:
            self._documents.pin_pipeline_version(session, dataset, pipeline.id, workflow.id)
            self._documents.lock_new_upload_file_references(
                session, workspace_id=pipeline.tenant_id, datasource_type=datasource_type, payloads=datasource_info_list
            )
        if publishing and not original_id:
            for datasource_info in datasource_info_list:
                position = self._documents.next_document_position(
                    session,
                    workspace_id=pipeline.tenant_id,
                    dataset_id=dataset.id,
                )
                document_created_from = DocumentCreatedFrom.RAG_PIPELINE
                document = self._build_document(
                    tenant_id=pipeline.tenant_id,
                    dataset_id=dataset.id,
                    built_in_field_enabled=dataset.built_in_field_enabled,
                    datasource_type=datasource_type,
                    datasource_info=datasource_info,
                    created_from=document_created_from,
                    position=position,
                    account=user,
                    batch=batch,
                    document_form=dataset.chunk_structure,
                )
                session.add(document)
                documents.append(document)
            session.flush()

        # run in child thread
        rag_pipeline_invoke_entities = []
        for i, datasource_info in enumerate(datasource_info_list):
            workflow_run_id = str(uuid.uuid4())
            execution_log_id = None
            document_id = args.get("original_document_id") or None
            if publishing:
                document_id = document_id or documents[i].id
                document_pipeline_execution_log = DocumentPipelineExecutionLog(
                    document_id=document_id,
                    datasource_type=datasource_type,
                    datasource_info=json.dumps(datasource_info),
                    datasource_node_id=start_node_id,
                    input_data=dict(inputs),
                    pipeline_id=pipeline.id,
                    created_by=user.id,
                )
                self._documents.record_pipeline_execution(
                    session,
                    DatasetRef(pipeline.tenant_id, dataset.id).document(document_id),
                    document_pipeline_execution_log,
                    replacing=bool(original_id),
                )
                execution_log_id = document_pipeline_execution_log.id
            application_generate_entity = RagPipelineGenerateEntity(
                execution_log_id=args.get("execution_log_id") if is_retry else execution_log_id,
                retry_started_at=args.get("retry_started_at") if is_retry else None,
                use_account_credentials=isinstance(user, Account) and credential_actor_id == user.id,
                user_from=UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER,
                task_id=str(uuid.uuid4()),
                app_config=pipeline_config,
                pipeline_config=pipeline_config,
                datasource_type=datasource_type,
                datasource_info=datasource_info,
                dataset_id=dataset.id,
                # Keep the replacement identity on retries so the knowledge-index
                # node can replace segments left by the failed indexing attempt.
                original_document_id=args.get("original_document_id"),
                start_node_id=start_node_id,
                batch=batch,
                document_id=document_id,
                inputs=prepared_inputs,
                files=[],
                user_id=user.id,
                stream=streaming,
                invoke_from=invoke_from,
                call_depth=call_depth,
                workflow_execution_id=workflow_run_id,
            )

            contexts.plugin_tool_providers.set({})
            contexts.plugin_tool_providers_lock.set(threading.Lock())
            if invoke_from == InvokeFrom.DEBUGGER or is_retry:
                return self.execute(
                    session=session,
                    flask_app=current_app._get_current_object(),  # type: ignore
                    context=contextvars.copy_context(),
                    pipeline=pipeline,
                    workflow_id=workflow.id,
                    user=user,
                    application_generate_entity=application_generate_entity,
                    invoke_from=invoke_from,
                    streaming=streaming,
                    workflow_thread_pool_id=workflow_thread_pool_id,
                )
            else:
                job = RagPipelineInvokeEntity(
                    execution_log_id=execution_log_id,
                    pipeline_id=pipeline.id,
                    user_id=user.id,
                    tenant_id=pipeline.tenant_id,
                    workflow_id=workflow.id,
                    streaming=streaming,
                    workflow_execution_id=workflow_run_id,
                    workflow_thread_pool_id=workflow_thread_pool_id,
                    application_generate_entity=application_generate_entity.model_dump(),
                )
                rag_pipeline_invoke_entities.append(job)
                if execution_log_id:
                    self._documents.stage_delivery(session, execution_log_id, job.model_dump(mode="json"))

        if publishing:
            session.commit()
        if rag_pipeline_invoke_entities:
            try:
                dispatch_pipeline_jobs(rag_pipeline_invoke_entities, files=self._files)
            except Exception:
                if invoke_from != InvokeFrom.PUBLISHED_PIPELINE:
                    raise
                if not dify_config.ENABLE_PIPELINE_DELIVERY_RECOVERY:
                    self._documents.fail_unclaimed_pipeline_deliveries(
                        DatasetRef(pipeline.tenant_id, dataset.id),
                        {
                            job.application_generate_entity["document_id"]: job.execution_log_id
                            for job in rag_pipeline_invoke_entities
                            if job.execution_log_id
                        },
                    )
                    raise
                logger.exception("Pipeline dispatch deferred to durable delivery recovery")
        # return batch, dataset, documents
        return {
            "batch": batch,
            "dataset": PipelineDataset(
                id=dataset.id,
                name=dataset.name,
                description=dataset.description,
                chunk_structure=dataset.chunk_structure,
            ).model_dump(),
            "documents": [
                PipelineDocument(
                    id=document.id,
                    position=document.position,
                    data_source_type=document.data_source_type,
                    data_source_info=json.loads(document.data_source_info) if document.data_source_info else None,
                    name=document.name,
                    indexing_status=document.indexing_status,
                    error=document.error,
                    enabled=document.enabled,
                ).model_dump()
                for document in documents
            ],
        }

    def execute(
        self,
        *,
        session: Session,
        flask_app: Flask,
        context: contextvars.Context,
        pipeline: Pipeline,
        workflow_id: str,
        user: Account | EndUser,
        application_generate_entity: RagPipelineGenerateEntity,
        invoke_from: InvokeFrom,
        streaming: bool,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        workflow_thread_pool_id: str | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """Start the captured version. A synchronous failure settles only the document attempt that started it."""
        entity = application_generate_entity
        try:
            runs = self._run_writer(
                pipeline.tenant_id,
                user,
                pipeline.id,
                WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING
                if invoke_from == InvokeFrom.DEBUGGER
                else WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
            )
            nodes = self._node_writer(
                pipeline.tenant_id,
                user,
                pipeline.id,
                WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
                if entity.single_iteration_run or entity.single_loop_run
                else WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN,
            )
            result = self._generate(
                session=session,
                flask_app=flask_app,
                context=context,
                pipeline=pipeline,
                workflow_id=workflow_id,
                user=user,
                application_generate_entity=entity,
                invoke_from=invoke_from,
                workflow_execution_repository=runs,
                workflow_node_execution_repository=nodes,
                streaming=streaming,
                variable_loader=variable_loader,
                workflow_thread_pool_id=workflow_thread_pool_id,
            )
            if (lease := current_pipeline_lease.get()) and entity.document_id:
                lease.assert_owned()
                self._documents.finish_pipeline_execution(
                    DatasetRef(pipeline.tenant_id, entity.dataset_id).document(entity.document_id),
                    entity.execution_log_id,
                    entity.retry_started_at,
                )
            return result
        except Exception as exc:
            if entity.document_id and invoke_from == InvokeFrom.PUBLISHED_PIPELINE:
                self._documents.mark_failed(
                    workspace_id=pipeline.tenant_id,
                    dataset_id=entity.dataset_id,
                    document_id=entity.document_id,
                    error=str(exc),
                    execution_log_id=entity.execution_log_id,
                    retry_started_at=entity.retry_started_at,
                )
            raise

    def _generate(
        self,
        *,
        session: Session,
        flask_app: Flask,
        context: contextvars.Context,
        pipeline: Pipeline,
        workflow_id: str,
        user: Account | EndUser,
        application_generate_entity: RagPipelineGenerateEntity,
        invoke_from: InvokeFrom,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        streaming: bool = True,
        variable_loader: VariableLoader = DUMMY_VARIABLE_LOADER,
        workflow_thread_pool_id: str | None = None,
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any]]:
        """
        Generate App response.

        :param pipeline: Pipeline
        :param workflow: Workflow
        :param user: account or end user
        :param application_generate_entity: application generate entity
        :param invoke_from: invoke from source
        :param workflow_execution_repository: repository for workflow execution
        :param workflow_node_execution_repository: repository for workflow node execution
        :param streaming: is stream
        :param workflow_thread_pool_id: workflow thread pool id
        """
        with preserve_flask_contexts(flask_app, context_vars=context):
            self._scan_local_file(pipeline=pipeline, application_generate_entity=application_generate_entity)
            # init queue manager
            workflow = session.get(Workflow, workflow_id)
            if not workflow:
                raise ValueError(f"Workflow not found: {workflow_id}")
            queue_manager = PipelineQueueManager(
                task_id=application_generate_entity.task_id,
                user_id=application_generate_entity.user_id,
                invoke_from=application_generate_entity.invoke_from,
                app_mode=AppMode.RAG_PIPELINE,
            )
            context = contextvars.copy_context()

            # new thread
            worker_thread = threading.Thread(
                target=self._generate_worker,
                kwargs={
                    "flask_app": current_app._get_current_object(),  # type: ignore
                    "context": context,
                    "queue_manager": queue_manager,
                    "application_generate_entity": application_generate_entity,
                    "workflow_thread_pool_id": workflow_thread_pool_id,
                    "variable_loader": variable_loader,
                    "workflow_execution_repository": workflow_execution_repository,
                    "workflow_node_execution_repository": workflow_node_execution_repository,
                },
            )

            draft_var_saver_factory = self._get_draft_var_saver_factory(
                invoke_from,
                user,
                tenant_id=pipeline.tenant_id,
                write_draft_variables=workflow.version == Workflow.VERSION_DRAFT,
            )
            worker_thread.start()
            # A published document owns mutable index data until its producer has exited.
            join = (
                worker_thread.join
                if not streaming
                and invoke_from == InvokeFrom.PUBLISHED_PIPELINE
                and application_generate_entity.document_id
                else lambda: self._join_worker_thread(worker_thread)
            )
            try:
                response = self._handle_response(
                    application_generate_entity=application_generate_entity,
                    workflow=workflow,
                    queue_manager=queue_manager,
                    user=user,
                    stream=streaming,
                    draft_var_saver_factory=draft_var_saver_factory,
                )
                converted_response = WorkflowAppGenerateResponseConverter.convert(
                    response=response,
                    invoke_from=invoke_from,
                )
            except BaseException:
                join()
                raise

            if isinstance(converted_response, Generator):
                return self._wrap_stream_with_worker_thread_join(converted_response, worker_thread)

            join()
            return converted_response

    def single_iteration_generate(
        self,
        pipeline: Pipeline,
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

        :param pipeline: Pipeline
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
        pipeline_config = PipelineConfigManager.get_pipeline_config(
            pipeline=pipeline, workflow=workflow, start_node_id=args.get("start_node_id", "shared")
        )

        dataset = self._documents.get_pipeline_dataset(pipeline, session=session)
        if not dataset:
            raise ValueError("Pipeline dataset is required")

        # init application generate entity - use RagPipelineGenerateEntity instead
        application_generate_entity = RagPipelineGenerateEntity(
            user_from=UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER,
            task_id=str(uuid.uuid4()),
            app_config=pipeline_config,
            pipeline_config=pipeline_config,
            datasource_type=args.get("datasource_type", ""),
            datasource_info=args.get("datasource_info", {}),
            dataset_id=dataset.id,
            batch=args.get("batch", ""),
            document_id=args.get("document_id"),
            inputs={},
            files=[],
            user_id=user.id,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            call_depth=0,
            workflow_execution_id=str(uuid.uuid4()),
            use_account_credentials=isinstance(user, Account),
            single_iteration_run=RagPipelineGenerateEntity.SingleIterationRunEntity(
                node_id=node_id, inputs=args["inputs"]
            ),
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )

        return self.execute(
            session=session,
            flask_app=current_app._get_current_object(),  # type: ignore
            pipeline=pipeline,
            workflow_id=workflow.id,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            streaming=streaming,
            variable_loader=var_loader,
            context=contextvars.copy_context(),
        )

    def single_loop_generate(
        self,
        pipeline: Pipeline,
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

        :param pipeline: Pipeline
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

        dataset = self._documents.get_pipeline_dataset(pipeline, session=session)
        if not dataset:
            raise ValueError("Pipeline dataset is required")

        # convert to app config
        pipeline_config = PipelineConfigManager.get_pipeline_config(
            pipeline=pipeline, workflow=workflow, start_node_id=args.get("start_node_id", "shared")
        )

        # init application generate entity
        application_generate_entity = RagPipelineGenerateEntity(
            user_from=UserFrom.ACCOUNT if isinstance(user, Account) else UserFrom.END_USER,
            task_id=str(uuid.uuid4()),
            app_config=pipeline_config,
            pipeline_config=pipeline_config,
            datasource_type=args.get("datasource_type", ""),
            datasource_info=args.get("datasource_info", {}),
            batch=args.get("batch", ""),
            document_id=args.get("document_id"),
            dataset_id=dataset.id,
            inputs={},
            files=[],
            user_id=user.id,
            stream=streaming,
            invoke_from=InvokeFrom.DEBUGGER,
            extras={"auto_generate_conversation_name": False},
            use_account_credentials=isinstance(user, Account),
            single_loop_run=RagPipelineGenerateEntity.SingleLoopRunEntity(node_id=node_id, inputs=args["inputs"]),
            workflow_execution_id=str(uuid.uuid4()),
        )
        contexts.plugin_tool_providers.set({})
        contexts.plugin_tool_providers_lock.set(threading.Lock())

        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user.id)
        var_loader = DraftVarLoader(
            engine=db.engine,
            app_id=application_generate_entity.app_config.app_id,
            tenant_id=application_generate_entity.app_config.tenant_id,
            user_id=user.id,
        )

        return self.execute(
            session=session,
            flask_app=current_app._get_current_object(),  # type: ignore
            pipeline=pipeline,
            workflow_id=workflow.id,
            user=user,
            invoke_from=InvokeFrom.DEBUGGER,
            application_generate_entity=application_generate_entity,
            streaming=streaming,
            variable_loader=var_loader,
            context=contextvars.copy_context(),
        )

    def _generate_worker(
        self,
        flask_app: Flask,
        application_generate_entity: RagPipelineGenerateEntity,
        queue_manager: AppQueueManager,
        context: contextvars.Context,
        variable_loader: VariableLoader,
        workflow_execution_repository: WorkflowExecutionRepository,
        workflow_node_execution_repository: WorkflowNodeExecutionRepository,
        workflow_thread_pool_id: str | None = None,
    ) -> None:
        """
        Generate worker in a new thread.
        :param flask_app: Flask app
        :param application_generate_entity: application generate entity
        :param queue_manager: queue manager
        :param workflow_thread_pool_id: workflow thread pool id
        :return:
        """

        with preserve_flask_contexts(flask_app, context_vars=context):
            try:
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

                    # workflow app
                    runner = PipelineRunner(
                        execution_driver=self._execution_driver,
                        application_generate_entity=application_generate_entity,
                        queue_manager=queue_manager,
                        workflow_thread_pool_id=workflow_thread_pool_id,
                        variable_loader=variable_loader,
                        workflow=workflow,
                        system_user_id=system_user_id,
                        documents=self._documents,
                        knowledge_retrieval=self._knowledge_retrieval,
                        summary_index_service=self._summary_index_service,
                        files=self._files,
                    )

                    self._execution_driver(
                        runner, None, workflow_execution_repository, workflow_node_execution_repository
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

    def _handle_response(
        self,
        application_generate_entity: RagPipelineGenerateEntity,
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
        :return:
        """
        # init generate task pipeline
        generate_task_pipeline = WorkflowAppGenerateTaskPipeline(
            application_generate_entity=application_generate_entity,
            workflow=workflow,
            queue_manager=queue_manager,
            user=user,
            stream=stream,
            draft_var_saver_factory=draft_var_saver_factory,
        )

        try:
            return generate_task_pipeline.process()
        except ValueError as e:
            if len(e.args) > 0 and e.args[0] == "I/O operation on closed file.":  # ignore this error
                raise GenerateTaskStoppedError() from e
            else:
                logger.exception(
                    "Fails to process generate task pipeline, task_id: %r",
                    application_generate_entity.task_id,
                )
                raise e

    def _scan_local_file(self, *, pipeline: Pipeline, application_generate_entity: RagPipelineGenerateEntity) -> None:
        """Reject an uploaded file the dataset's malware scan does not allow, before any node reads it.

        Each pipeline run handles one datasource item, so a rejected file fails only its own document.
        """
        if application_generate_entity.datasource_type != DatasourceProviderType.LOCAL_FILE:
            return
        datasource_info = application_generate_entity.datasource_info
        upload_file_id = resolve_local_file_record_id(datasource_info)
        if not upload_file_id:
            return
        rejection = self._file_admission(
            tenant_id=pipeline.tenant_id,
            dataset_id=application_generate_entity.dataset_id,
            upload_file_id=upload_file_id,
        )
        if rejection is None:
            return
        raise PipelineFileRejectedError(rejection)

    def _build_document(
        self,
        tenant_id: str,
        dataset_id: str,
        built_in_field_enabled: bool,
        datasource_type: DatasourceProviderType,
        datasource_info: Mapping[str, Any],
        created_from: DocumentCreatedFrom,
        position: int,
        account: Account | EndUser,
        batch: str,
        document_form: IndexStructureType,
    ):
        """Build an unpersisted document for a supported datasource and account.

        Its name is nonempty, fits the name column, and matches enabled built-in
        metadata. Unsupported datasource types raise ValueError before construction.
        """
        raw_name: Any
        match datasource_type:
            case DatasourceProviderType.LOCAL_FILE:
                raw_name = datasource_info.get("name")
            case DatasourceProviderType.ONLINE_DOCUMENT:
                raw_name = (datasource_info.get("page") or {}).get("page_name")
            case DatasourceProviderType.WEBSITE_CRAWL:
                # Crawlers may return an empty title, fall back to the page URL before "untitled".
                raw_name = datasource_info.get("title") or datasource_info.get("source_url")
            case DatasourceProviderType.ONLINE_DRIVE:
                raw_name = datasource_info.get("name")
            case _:
                raise ValueError(f"Unsupported datasource type: {datasource_type}")
        document_data_source_type: DataSourceType = DataSourceType(datasource_type)
        name = self._normalize_document_name(raw_name)
        document = Document(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            position=position,
            data_source_type=document_data_source_type,
            data_source_info=json.dumps(
                {key: value for key, value in datasource_info.items() if key != PENDING_UPLOAD_CLEANUP_IDS_KEY}
            ),
            batch=batch,
            name=name,
            created_from=created_from,
            created_by=account.id,
            doc_form=document_form,
        )
        if built_in_field_enabled:
            now = naive_utc_now()
            document.doc_metadata = build_built_in_field_values(
                document_name=name,
                uploader=account.name,
                upload_date=now,
                last_update_date=now,
                data_source_type=datasource_type,
            )
        return document

    @staticmethod
    def _normalize_document_name(raw_name: Any) -> str:
        """Return a document name that fits the ``documents.name`` column.

        Datasource plugins control this value and can return anything: a crawler may put the
        whole page body into ``title``. Surrounding whitespace is stripped and the result is
        truncated to ``DOCUMENT_NAME_MAX_LENGTH``; the name is otherwise kept verbatim. A missing,
        non-string or blank value becomes ``"untitled"``.
        """
        if not isinstance(raw_name, str):
            return DEFAULT_DOCUMENT_NAME
        name = raw_name.strip()
        if not name:
            return DEFAULT_DOCUMENT_NAME
        return name[:DOCUMENT_NAME_MAX_LENGTH]

    def _format_datasource_info_list(
        self,
        datasource_type: DatasourceProviderType,
        datasource_info_list: list[Mapping[str, Any]],
        pipeline: Pipeline,
        workflow: Workflow,
        start_node_id: str,
        user: Account | EndUser,
        *,
        credential_actor_id: str | None = None,
    ) -> list[Mapping[str, Any]]:
        """
        Format datasource info list.
        """
        node = next((n.get("data") for n in workflow.graph_dict.get("nodes", []) if n.get("id") == start_node_id), None)
        if not node or node.get("type") != "datasource" or node.get("provider_type") != datasource_type:
            raise ValueError("Datasource node data not found")
        if datasource_type not in (DatasourceProviderType.ONLINE_DOCUMENT, DatasourceProviderType.ONLINE_DRIVE):
            return datasource_info_list
        provider, plugin_id = node["provider_name"], node["plugin_id"]
        results: list[Mapping[str, Any]] = []
        for item in datasource_info_list:
            selected = self._credentials.select_id(
                workspace_id=pipeline.tenant_id,
                actor_id=credential_actor_id,
                provider=provider,
                plugin_id=plugin_id,
                credential_id=item.get("credential_id") or node.get("credential_id"),
            )
            item = {**item, "credential_id": selected}
            if datasource_type == DatasourceProviderType.ONLINE_DRIVE and item.get("type") == "folder":
                from core.datasource.datasource_manager import DatasourceManager

                runtime = DatasourceManager.get_datasource_runtime(
                    provider_id=f"{plugin_id}/{provider}",
                    datasource_name=node["datasource_name"],
                    tenant_id=pipeline.tenant_id,
                    datasource_type=datasource_type,
                )
                if not isinstance(runtime, OnlineDriveDatasourcePlugin):
                    raise ValueError("Expected an online drive datasource")
                runtime.runtime.credentials = (
                    self._credentials.resolve(
                        workspace_id=pipeline.tenant_id,
                        actor_id=credential_actor_id,
                        credential_id=selected,
                        provider=provider,
                        plugin_id=plugin_id,
                    )
                    if selected
                    else {}
                )
                folder_id = item.get("id")
                if not isinstance(folder_id, str) or not folder_id:
                    raise ValueError("Missing drive folder ID")
                get_files_in_folder(runtime, folder_id, item.get("bucket"), user.id, results, item)
            else:
                results.append(item)
        return results
