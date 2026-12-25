"""Adapter for the pipeline engine's ORM inputs and generation responses."""

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.datasource.datasource_manager import DatasourceManager
from core.datasource.entities.datasource_entities import (
    DatasourceMessage,
    DatasourceProviderType,
    GetOnlineDocumentPageContentRequest,
)
from core.datasource.online_document.online_document_plugin import OnlineDocumentDatasourcePlugin
from enums.creator import CreatorUserRole
from fields.workflow_run_fields import WorkflowRunNodeExecutionResponse, node_execution_response_source
from models.dataset import Pipeline
from models.model import AppMode
from models.workflow import Workflow
from repositories.knowledge.rag_pipeline.pipeline_query_repository import (
    get_pipeline_workflow,
    read_pipeline_retry,
    require_pipeline,
    require_pipeline_actor,
    require_pipeline_dataset,
)
from services.app_task_service import AppTaskControlService
from services.data_source.credential_gateway import ActorAwareDatasourceCredentialGateway
from services.errors.app import WorkflowNotFoundError
from services.knowledge.entities.resource_scope import DocumentRef
from services.rag_pipeline.adapters.node_engine import PipelineNodeEngine
from services.rag_pipeline.datasource_parameters import resolve_datasource_parameters
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.rag_pipeline import stream_datasource_node


def _datasource_error_message(error: Exception) -> str:
    """Keep SQL and bound values out of every datasource event, including lazy plugin failures."""
    if isinstance(error, SQLAlchemyError):
        return "Failed to load datasource configuration"
    return str(error)


def _require_workflow(pipeline: Pipeline, session: Session, *, published: bool) -> Workflow:
    workflow = get_pipeline_workflow(pipeline, session, published=published)
    if workflow is None:
        raise ValueError("Workflow not published" if published else "Workflow not initialized")
    return workflow


class PipelineExecutionGateway:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        generator: PipelineGenerator,
        node_engine: Callable[[Session], PipelineNodeEngine],
        credentials: ActorAwareDatasourceCredentialGateway,
        tasks: AppTaskControlService,
    ) -> None:
        self._sessions = sessions
        self._generator = generator
        self._node_engine = node_engine
        self._credentials = credentials
        self._tasks = tasks

    def retry_document(self, ref: DocumentRef, account_id: str) -> None:
        dataset, pipeline, workflow, user, log = read_pipeline_retry(ref, account_id, sessions=self._sessions)
        # The generator requires an engine-bound session. The input read has already released its connection.
        with self._sessions() as session:
            self._generator.generate(
                session=session,
                dataset=dataset,
                pipeline=pipeline,
                workflow=workflow,
                user=user,
                args={
                    "inputs": log.input_data,
                    "start_node_id": log.datasource_node_id,
                    "datasource_type": log.datasource_type,
                    "datasource_info_list": [json.loads(log.datasource_info)],
                    "original_document_id": ref.document_id,
                },
                invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
                streaming=False,
                call_depth=0,
                workflow_thread_pool_id=None,
                is_retry=True,
                credential_actor_id=account_id,
            )

    def generate(
        self,
        scope: PipelineScope,
        args: dict[str, Any],
        *,
        published: bool,
        preview: bool,
        streaming: bool,
        credential_actor_id: str | None,
    ):
        """Hand scoped engine inputs to generation and commit pending document writes before returning."""
        with self._sessions() as session:
            dataset, pipeline = require_pipeline_dataset(session, scope)
            user = require_pipeline_actor(session, scope.context)
            workflow = _require_workflow(pipeline, session, published=published)
            if preview and "original_document_id" in args:
                args = {key: value for key, value in args.items() if key != "original_document_id"}
            return PipelineGenerator.convert_to_event_stream(
                self._generator.generate(
                    session=session,
                    dataset=dataset,
                    pipeline=pipeline,
                    workflow=workflow,
                    user=user,
                    args=args,
                    invoke_from=InvokeFrom.DEBUGGER if preview else InvokeFrom.PUBLISHED_PIPELINE,
                    credential_actor_id=credential_actor_id,
                    streaming=streaming,
                    call_depth=0,
                    workflow_thread_pool_id=None,
                )
            )

    def container(self, scope: PipelineScope, node_id: str, args: dict[str, Any], *, loop: bool):
        """Start a loop or iteration in the admitted dataset's draft."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            user = require_pipeline_actor(session, scope.context)
            workflow = _require_workflow(pipeline, session, published=False)
            return PipelineGenerator.convert_to_event_stream(
                self._generator.generate_container(
                    session=session,
                    dataset_id=scope.dataset_id,
                    pipeline=pipeline,
                    workflow=workflow,
                    user=user,
                    node_id=node_id,
                    args=args,
                    loop=loop,
                    streaming=True,
                )
            )

    def datasource(
        self,
        scope: PipelineScope,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
        *,
        published: bool,
        credential_actor_id: str | None,
    ):
        """Resolve the workflow before streaming; an absent credential actor selects only workspace-visible grants."""
        workflow = self._workflow(scope, published=published)

        def credentials(provider: str, plugin_id: str, saved_id: str | None) -> dict[str, object]:
            return self._credentials.resolve_pipeline_node(
                scope.dataset.tenant_id,
                provider,
                plugin_id,
                credential_id or saved_id,
                actor_id=credential_actor_id,
            )

        return PipelineGenerator.convert_to_event_stream(
            stream_datasource_node(
                workflow=workflow,
                tenant_id=scope.dataset.tenant_id,
                actor_id=scope.context.account_id,
                node_id=node_id,
                user_inputs=inputs,
                datasource_type=datasource_type,
                credentials=credentials,
                error_message=_datasource_error_message,
            )
        )

    def _workflow(self, scope: PipelineScope, *, published: bool):
        with self._sessions() as session:
            return get_pipeline_workflow(require_pipeline(session, scope), session, published=published)

    def preview(
        self,
        scope: PipelineScope,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
    ) -> dict[str, Any]:
        """Resolve the admitted account's grant before contacting the published online-document provider."""
        workflow = self._workflow(scope, published=True)
        if workflow is None:
            raise WorkflowNotFoundError("Workflow not published")
        node = next((n["data"] for n in workflow.graph_dict.get("nodes", []) if n.get("id") == node_id), None)
        if not node:
            raise ValueError("Datasource node data not found")
        if (
            datasource_type != DatasourceProviderType.ONLINE_DOCUMENT
            or node.get("provider_type", datasource_type) != datasource_type
        ):
            raise ValueError("Only online document nodes support content preview")
        provider, plugin = node["provider_name"], node["plugin_id"]
        credentials = self._credentials.resolve_pipeline_node(
            scope.dataset.tenant_id,
            provider,
            plugin,
            credential_id or node.get("credential_id"),
            actor_id=scope.context.account_id,
        )
        runtime = DatasourceManager.get_datasource_runtime(
            provider_id=f"{plugin}/{provider}",
            datasource_name=node["datasource_name"],
            tenant_id=scope.dataset.tenant_id,
            datasource_type=DatasourceProviderType.ONLINE_DOCUMENT,
        )
        if not isinstance(runtime, OnlineDocumentDatasourcePlugin):
            raise ValueError("Expected an online document datasource")
        runtime.runtime.credentials = credentials
        parameters = {**resolve_datasource_parameters(node.get("datasource_parameters", {}), inputs), **inputs}
        messages = runtime.get_online_document_page_content(
            user_id=scope.context.account_id,
            datasource_parameters=GetOnlineDocumentPageContentRequest.model_validate(
                {key: parameters.get(key, "") for key in ("workspace_id", "page_id", "type")}
            ),
            provider_type=DatasourceProviderType.ONLINE_DOCUMENT,
        )
        result: dict[str, Any] = {}
        for message in messages:
            if message.type == DatasourceMessage.MessageType.VARIABLE and isinstance(
                message.message, DatasourceMessage.VariableMessage
            ):
                value = message.message
                if value.stream:
                    if not isinstance(value.variable_value, str):
                        raise ValueError("Streamed datasource variables must contain text")
                    result[value.variable_name] = result.get(value.variable_name, "") + value.variable_value
                else:
                    result[value.variable_name] = value.variable_value
        return result

    def run_node(
        self, scope: PipelineScope, node_id: str, inputs: dict[str, Any]
    ) -> WorkflowRunNodeExecutionResponse | None:
        """Execute an owned draft node and materialize its terminal record."""
        with self._sessions() as session:
            row = self._node_engine(session).run_draft_workflow_node(
                pipeline=require_pipeline(session, scope),
                node_id=node_id,
                user_inputs=inputs,
                account=require_pipeline_actor(session, scope.context),
            )
            if row is None:
                return None
            return WorkflowRunNodeExecutionResponse.model_validate(node_execution_response_source(row, session=session))

    def inspect_variables(self, scope: PipelineScope, args: dict[str, Any]) -> WorkflowRunNodeExecutionResponse:
        """Persist the datasource inspector's execution and return its detached projection."""
        with self._sessions() as session:
            row = self._node_engine(session).set_datasource_variables(
                pipeline=require_pipeline(session, scope),
                args=args,
                current_user=require_pipeline_actor(session, scope.context),
            )
            return WorkflowRunNodeExecutionResponse.model_validate(node_execution_response_source(row, session=session))

    def stop(self, scope: PipelineScope, task_id: str) -> bool:
        """Only acknowledge a task belonging to this pipeline and account."""
        return self._tasks.stop_workflow_task(
            tenant_id=scope.dataset.tenant_id,
            app_id=scope.pipeline_id,
            task_id=task_id,
            app_mode=AppMode.RAG_PIPELINE,
            owner=(CreatorUserRole.ACCOUNT, scope.context.account_id),
        )
