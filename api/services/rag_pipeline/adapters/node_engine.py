"""Run isolated pipeline nodes and persist debugger outputs through the configured engine adapters."""

import logging
import time
from collections.abc import Callable, Generator, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom
from core.workflow.system_variables import (
    SystemVariableKey,
    build_bootstrap_variables,
    build_system_variables,
    default_system_variables,
    get_system_segment,
)
from core.workflow.variable_pool_initializer import add_variables_to_pool
from core.workflow.workflow_entry import WorkflowEntry
from enterprise.telemetry.draft_trace import enqueue_draft_node_execution_trace
from graphon.engine_events import NodeEvent, NodeRunFailedEvent, NodeRunSucceededEvent
from graphon.entities import WorkflowNodeExecution
from graphon.enums import ErrorStrategy, WorkflowNodeExecutionStatus
from graphon.errors import WorkflowNodeRunFailedError
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.container_effects import ContainerAwaitRequest
from graphon.runtime import VariablePool
from graphon.variables.variables import Variable
from models import Account
from models.dataset import (  # type: ignore
    Dataset,
    Pipeline,
)
from models.enums import IndexingStatus
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
)
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.knowledge.document_query_repository import get_documents_by_ids
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from services.file_service import FileService
from services.knowledge.entities.resource_scope import DatasetRef
from services.workflow.persistence import WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVariableSaver, DraftVarLoader
from services.workflow_run_agg import WorkflowRunAgg

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


def _build_seeded_variable_pool(variables: Sequence[Variable]) -> VariablePool:
    variable_pool = VariablePool()
    add_variables_to_pool(variable_pool, variables)
    return variable_pool


class PipelineNodeEngine:
    def __init__(
        self,
        session: Session,
        *,
        sessions: sessionmaker[Session],
        files: FileService,
        nodes: DifyAPIWorkflowNodeExecutionRepository,
        writer: Callable[[str, Account, str], WorkflowNodeExecutionRepository],
        retrieval: "KnowledgeRetriever",
    ) -> None:
        self._session = session
        self._sessions = sessions
        self._files = files
        self._node_execution_service_repo = nodes
        self._writer = writer
        self._knowledge_retrieval = retrieval

    def get_draft_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=False)

    def run_draft_workflow_node(
        self, pipeline: Pipeline, node_id: str, user_inputs: dict[str, Any], account: Account
    ) -> WorkflowNodeExecutionModel | None:
        """
        Run draft workflow node
        """
        # fetch draft workflow by app_model
        draft_workflow = self.get_draft_workflow(pipeline=pipeline)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        # run draft workflow node
        start_at = time.perf_counter()
        node_config = draft_workflow.get_node_config_by_id(node_id)

        eclosing_node_type_and_id = draft_workflow.get_enclosing_node_type_and_id(node_config)
        if eclosing_node_type_and_id:
            _, enclosing_node_id = eclosing_node_type_and_id
        else:
            enclosing_node_id = None

        workflow_node_execution = self._handle_node_run_result(
            getter=lambda: WorkflowEntry.single_step_run(
                knowledge_retrieval=self._knowledge_retrieval,
                execution_driver=WorkflowRunAgg.run,
                workflow=draft_workflow,
                node_id=node_id,
                user_inputs=user_inputs,
                user_id=account.id,
                variable_pool=_build_seeded_variable_pool(
                    build_bootstrap_variables(
                        system_variables=default_system_variables(),
                        environment_variables=draft_workflow.environment_variables,
                    )
                ),
                variable_loader=DraftVarLoader(
                    engine=self._session.get_bind().engine,
                    app_id=pipeline.id,
                    tenant_id=pipeline.tenant_id,
                    user_id=account.id,
                ),
            ),
            start_at=start_at,
            tenant_id=pipeline.tenant_id,
            node_id=node_id,
        )
        workflow_node_execution.workflow_id = draft_workflow.id

        # Create repository and save the node execution

        repository = self._writer(pipeline.tenant_id, account, pipeline.id)
        repository.save(workflow_node_execution)

        # Convert node_execution to WorkflowNodeExecution after save
        workflow_node_execution_db_model = self._node_execution_service_repo.get_execution_by_id(
            workflow_node_execution.id
        )

        with self._sessions.begin() as session:
            draft_var_saver = DraftVariableSaver(
                session=session,
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                node_id=workflow_node_execution.node_id,
                node_type=workflow_node_execution.node_type,
                enclosing_node_id=enclosing_node_id,
                node_execution_id=workflow_node_execution.id,
                user=account,
                files=self._files,
            )
            draft_var_saver.save(
                process_data=workflow_node_execution.process_data,
                outputs=workflow_node_execution.outputs,
            )
        if isinstance(workflow_node_execution_db_model, WorkflowNodeExecutionModel):
            enqueue_draft_node_execution_trace(
                execution=workflow_node_execution_db_model,
                outputs=workflow_node_execution.outputs,
                workflow_execution_id=None,
                user_id=account.id,
            )
        return workflow_node_execution_db_model

    def _handle_node_run_result(
        self,
        getter: Callable[
            [],
            tuple[Node, Generator[NodeEvent | ContainerAwaitRequest]],
        ],
        start_at: float,
        tenant_id: str,
        node_id: str,
    ) -> WorkflowNodeExecution:
        """
        Handle node run result

        :param getter: Callable[[], tuple[BaseNode, Generator[RunEvent | InNodeEvent, None, None]]]
        :param start_at: float
        :param tenant_id: str
        :param node_id: str
        """
        try:
            node_instance, generator = getter()

            node_run_result: NodeRunResult | None = None
            for event in generator:
                if isinstance(event, (NodeRunSucceededEvent, NodeRunFailedEvent)):
                    node_run_result = event.node_run_result
                    if node_run_result:
                        # sign output files
                        node_run_result.outputs = WorkflowEntry.handle_special_values(node_run_result.outputs) or {}
                    break

            if not node_run_result:
                raise ValueError("Node run failed with no run result")
            # single step debug mode error handling return
            if node_run_result.status == WorkflowNodeExecutionStatus.FAILED and node_instance.error_strategy:
                node_error_args: dict[str, Any] = {
                    "status": WorkflowNodeExecutionStatus.EXCEPTION,
                    "error": node_run_result.error,
                    "inputs": node_run_result.inputs,
                    "metadata": {"error_strategy": node_instance.error_strategy},
                }
                if node_instance.error_strategy is ErrorStrategy.DEFAULT_VALUE:
                    node_run_result = NodeRunResult(
                        **node_error_args,
                        outputs={
                            **node_instance.default_value_dict,
                            "error_message": node_run_result.error,
                            "error_type": node_run_result.error_type,
                        },
                    )
                else:
                    node_run_result = NodeRunResult(
                        **node_error_args,
                        outputs={
                            "error_message": node_run_result.error,
                            "error_type": node_run_result.error_type,
                        },
                    )
            run_succeeded = node_run_result.status in (
                WorkflowNodeExecutionStatus.SUCCEEDED,
                WorkflowNodeExecutionStatus.EXCEPTION,
            )
            error = node_run_result.error if not run_succeeded else None
        except WorkflowNodeRunFailedError as e:
            node_instance = e._node  # type: ignore
            run_succeeded = False
            node_run_result = None
            error = e._error  # type: ignore

        workflow_node_execution = WorkflowNodeExecution(
            id=str(uuid4()),
            workflow_id=node_instance.workflow_id,
            index=1,
            node_id=node_id,
            node_type=node_instance.node_type,
            title=node_instance.title,
            elapsed_time=time.perf_counter() - start_at,
            finished_at=datetime.now(UTC).replace(tzinfo=None),
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
        if run_succeeded and node_run_result:
            # create workflow node execution
            inputs = WorkflowEntry.handle_special_values(node_run_result.inputs) if node_run_result.inputs else None
            process_data = (
                WorkflowEntry.handle_special_values(node_run_result.process_data)
                if node_run_result.process_data
                else None
            )
            outputs = WorkflowEntry.handle_special_values(node_run_result.outputs) if node_run_result.outputs else None

            workflow_node_execution.inputs = inputs
            workflow_node_execution.process_data = process_data
            workflow_node_execution.outputs = outputs
            workflow_node_execution.metadata = node_run_result.metadata
            if node_run_result.status == WorkflowNodeExecutionStatus.SUCCEEDED:
                workflow_node_execution.status = WorkflowNodeExecutionStatus.SUCCEEDED
            elif node_run_result.status == WorkflowNodeExecutionStatus.EXCEPTION:
                workflow_node_execution.status = WorkflowNodeExecutionStatus.EXCEPTION
                workflow_node_execution.error = node_run_result.error
        else:
            # create workflow node execution
            workflow_node_execution.status = WorkflowNodeExecutionStatus.FAILED
            workflow_node_execution.error = error
            # update document status
            variable_pool = node_instance.runtime_state.variable_pool
            invoke_from = get_system_segment(variable_pool, SystemVariableKey.INVOKE_FROM)
            if invoke_from:
                if invoke_from.value == InvokeFrom.PUBLISHED_PIPELINE:
                    document_id = get_system_segment(variable_pool, SystemVariableKey.DOCUMENT_ID)
                    dataset_id = get_system_segment(variable_pool, SystemVariableKey.DATASET_ID)
                    pipeline_id = get_system_segment(variable_pool, SystemVariableKey.APP_ID)
                    if document_id and dataset_id and pipeline_id:
                        dataset = self._session.scalar(
                            select(Dataset)
                            .where(
                                Dataset.id == dataset_id.value,
                                Dataset.tenant_id == tenant_id,
                                Dataset.pipeline_id == pipeline_id.value,
                            )
                            .limit(1)
                        )
                        if dataset:
                            dataset_ref = DatasetRef(tenant_id=dataset.tenant_id, dataset_id=dataset.id)
                            document_ref = dataset_ref.document(document_id.value)
                            document = next(
                                iter(
                                    get_documents_by_ids(
                                        self._session,
                                        tenant_id=document_ref.dataset.tenant_id,
                                        dataset_id=document_ref.dataset.dataset_id,
                                        document_ids=(document_ref.document_id,),
                                    )
                                ),
                                None,
                            )
                            if document:
                                document.indexing_status = IndexingStatus.ERROR
                                document.error = error
                                self._session.add(document)
                                self._session.commit()

        return workflow_node_execution

    def set_datasource_variables(self, pipeline: Pipeline, args: dict[str, Any], current_user: Account):
        """
        Set datasource variables
        """

        # fetch draft workflow by app_model
        draft_workflow = self.get_draft_workflow(pipeline=pipeline)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        # run draft workflow node
        start_at = time.perf_counter()
        node_id = args.get("start_node_id")
        if not node_id:
            raise ValueError("Node id is required")
        node_config = draft_workflow.get_node_config_by_id(node_id)

        eclosing_node_type_and_id = draft_workflow.get_enclosing_node_type_and_id(node_config)
        if eclosing_node_type_and_id:
            _, enclosing_node_id = eclosing_node_type_and_id
        else:
            enclosing_node_id = None

        system_inputs = build_system_variables(
            datasource_type=args.get("datasource_type", "online_document"),
            datasource_info=args.get("datasource_info", {}),
        )

        workflow_node_execution = self._handle_node_run_result(
            getter=lambda: WorkflowEntry.single_step_run(
                knowledge_retrieval=self._knowledge_retrieval,
                execution_driver=WorkflowRunAgg.run,
                workflow=draft_workflow,
                node_id=node_id,
                user_inputs={},
                user_id=current_user.id,
                variable_pool=_build_seeded_variable_pool(
                    build_bootstrap_variables(
                        system_variables=system_inputs,
                        rag_pipeline_variables=(),
                    )
                ),
                variable_loader=DraftVarLoader(
                    engine=self._session.get_bind().engine,
                    app_id=pipeline.id,
                    tenant_id=pipeline.tenant_id,
                    user_id=current_user.id,
                ),
            ),
            start_at=start_at,
            tenant_id=pipeline.tenant_id,
            node_id=node_id,
        )
        workflow_node_execution.workflow_id = draft_workflow.id

        # Create repository and save the node execution
        repository = self._writer(pipeline.tenant_id, current_user, pipeline.id)
        repository.save(workflow_node_execution)

        # Convert node_execution to WorkflowNodeExecution after save
        workflow_node_execution_db_model = self._node_execution_service_repo.get_execution_by_id(
            workflow_node_execution.id
        )
        if workflow_node_execution_db_model is None:
            raise ValueError("Workflow node execution not found")

        with self._sessions.begin() as session:
            draft_var_saver = DraftVariableSaver(
                session=session,
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                node_id=workflow_node_execution_db_model.node_id,
                node_type=workflow_node_execution_db_model.node_type,
                enclosing_node_id=enclosing_node_id,
                node_execution_id=workflow_node_execution.id,
                user=current_user,
                files=self._files,
            )
            draft_var_saver.save(
                process_data=workflow_node_execution.process_data,
                outputs=workflow_node_execution.outputs,
            )
        enqueue_draft_node_execution_trace(
            execution=workflow_node_execution_db_model,
            outputs=workflow_node_execution.outputs,
            workflow_execution_id=None,
            user_id=current_user.id,
        )
        return workflow_node_execution_db_model
