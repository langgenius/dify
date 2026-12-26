"""Run isolated pipeline nodes and persist debugger outputs through the configured engine adapters."""

import json
import time
from collections.abc import Callable, Generator, Sequence
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from core.workflow.system_variables import (
    build_bootstrap_variables,
    build_system_variables,
    default_system_variables,
)
from core.workflow.variable_pool_initializer import add_variables_to_pool
from core.workflow.workflow_entry import WorkflowEntry
from enterprise.telemetry.draft_trace import enqueue_draft_node_execution_trace
from enums.creator import CreatorUserRole
from graphon.engine_events import NodeEvent, NodeRunFailedEvent, NodeRunSucceededEvent
from graphon.entities import WorkflowNodeExecution
from graphon.enums import ErrorStrategy, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.errors import WorkflowNodeRunFailedError
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.container_effects import ContainerAwaitRequest
from graphon.runtime import VariablePool
from graphon.variables.variables import Variable
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
from libs.datetime_utils import naive_utc_now
from models import Account
from models.dataset import Pipeline
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
)
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from services.file_service import FileService
from services.workflow.node_execution_queries import DifyAPIWorkflowNodeExecutionRepository
from services.workflow.persistence import WorkflowNodeExecutionRepository
from services.workflow_draft_variable_service import DraftVariableSaver, DraftVarLoader
from services.workflow_run_agg import WorkflowRunAgg

if TYPE_CHECKING:
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


def _build_seeded_variable_pool(variables: Sequence[Variable]) -> VariablePool:
    variable_pool = VariablePool()
    add_variables_to_pool(variable_pool, variables)
    return variable_pool


def _datasource_execution_response(
    execution: WorkflowNodeExecution, *, pipeline: Pipeline, user: Account
) -> WorkflowNodeExecutionModel:
    """Build the immediate debug response even when persistence is asynchronous."""
    converter = WorkflowRuntimeTypeConverter()
    model = WorkflowNodeExecutionModel(
        id=execution.id,
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        workflow_id=execution.workflow_id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
        workflow_run_id=execution.workflow_execution_id,
        index=execution.index,
        predecessor_node_id=execution.predecessor_node_id,
        node_execution_id=execution.node_execution_id,
        node_id=execution.node_id,
        node_type=execution.node_type,
        title=execution.title,
        inputs=json.dumps(converter.to_json_encodable(execution.inputs)) if execution.inputs is not None else None,
        process_data=json.dumps(converter.to_json_encodable(execution.process_data))
        if execution.process_data is not None
        else None,
        outputs=json.dumps(converter.to_json_encodable(execution.outputs)) if execution.outputs is not None else None,
        status=execution.status,
        error=execution.error,
        elapsed_time=execution.elapsed_time,
        execution_metadata=json.dumps(
            converter.to_json_encodable({key.value: value for key, value in execution.metadata.items()})
        )
        if execution.metadata
        else None,
        finished_at=execution.finished_at,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user.id,
    )
    model.created_at = execution.created_at
    return model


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

    @staticmethod
    def _handle_node_run_result(
        getter: Callable[
            [],
            tuple[Node, Generator[NodeEvent | ContainerAwaitRequest]],
        ],
        start_at: float,
        node_id: str,
    ) -> WorkflowNodeExecution:
        """Build the execution record for a single debugger step."""
        try:
            node_instance, generator = getter()

            node_run_result: NodeRunResult | None = None
            for event in generator:
                if isinstance(event, (NodeRunSucceededEvent, NodeRunFailedEvent)):
                    node_run_result = event.node_run_result
                    break

            if not node_run_result:
                raise ValueError("Node run failed with no run result")
            if node_run_result.status == WorkflowNodeExecutionStatus.FAILED and node_instance.error_strategy:
                defaults = (
                    node_instance.default_value_dict
                    if node_instance.error_strategy is ErrorStrategy.DEFAULT_VALUE
                    else {}
                )
                node_run_result = NodeRunResult(
                    status=WorkflowNodeExecutionStatus.EXCEPTION,
                    error=node_run_result.error,
                    inputs=node_run_result.inputs,
                    metadata={WorkflowNodeExecutionMetadataKey.ERROR_STRATEGY: node_instance.error_strategy},
                    outputs={
                        **defaults,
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
            node_instance = e.node
            run_succeeded = False
            node_run_result = None
            error = e.error

        workflow_node_execution = WorkflowNodeExecution(
            id=str(uuid4()),
            workflow_id=node_instance.workflow_id,
            index=1,
            node_id=node_id,
            node_type=node_instance.node_type,
            title=node_instance.title,
            elapsed_time=time.perf_counter() - start_at,
            finished_at=naive_utc_now(),
            created_at=naive_utc_now(),
        )
        if run_succeeded and node_run_result:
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
            workflow_node_execution.status = node_run_result.status
            if node_run_result.status == WorkflowNodeExecutionStatus.EXCEPTION:
                workflow_node_execution.error = node_run_result.error
        else:
            workflow_node_execution.status = WorkflowNodeExecutionStatus.FAILED
            workflow_node_execution.error = error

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
            node_id=node_id,
        )
        workflow_node_execution.workflow_id = draft_workflow.id

        # Create repository and save the node execution
        repository = self._writer(pipeline.tenant_id, current_user, pipeline.id)
        repository.save(workflow_node_execution)

        workflow_node_execution_db_model = _datasource_execution_response(
            workflow_node_execution, pipeline=pipeline, user=current_user
        )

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
