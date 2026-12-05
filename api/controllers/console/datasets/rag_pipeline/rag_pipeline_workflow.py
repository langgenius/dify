"""HTTP adapter for console pipeline workflows, runs and dataset conversion."""

import json
from typing import Any, Literal
from uuid import UUID

from flask import abort, request
from flask_restx import Resource
from pydantic import BaseModel, Field, RootModel

from controllers.common.controller_schemas import DefaultBlockConfigQuery, WorkflowListQuery, WorkflowUpdatePayload
from controllers.common.errors import InvalidArgumentError
from controllers.common.fields import SimpleResultResponse
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, DraftWorkflowNotSync
from controllers.console.app.workflow import DefaultBlockConfigResponse, DefaultBlockConfigsResponse
from controllers.console.datasets.error import DatasetConcurrentUpdateError, PipelineNotFoundError
from controllers.console.datasets.rag_pipeline.workflow_admission import (
    dataset_transform,
    pipeline_edit,
    pipeline_history,
    workflow_errors,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.workspace.tool_providers import ToolProviderApiEntityResponse
from controllers.console.wraps import validate_request
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.entities.task_entities import WorkflowAppBlockingResponse
from core.entities.knowledge_entities import PipelineGenerateResponse
from core.plugin.entities.plugin_daemon import PluginDatasourceProviderEntity
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.workflow_run_fields import (
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
    WorkflowRunPaginationResponse,
)
from fields.workflow_version_fields import PipelineVariableResponse, WorkflowPaginationResponse, WorkflowResponse
from libs.external_api import error_responses
from libs.helper import UUIDStrOrEmpty, compact_generate_response, dump_response, to_timestamp
from machinery.context import RequestContext
from services.rag_pipeline.entity.workflow import DraftChanges, DraftRevision, PipelineScope
from services.workflow_service import WorkflowService


class DraftWorkflowSyncPayload(BaseModel):
    graph: dict[str, Any]
    hash: str | None = None
    environment_variables: list[dict[str, Any]] | None = Field(default=None)
    conversation_variables: list[dict[str, Any]] | None = Field(default=None)
    rag_pipeline_variables: list[dict[str, Any]] | None = Field(default=None)
    features: dict[str, Any] | None = Field(default=None)


class NodeRunPayload(BaseModel):
    inputs: dict[str, Any] | None = Field(default=None)


class NodeRunRequiredPayload(BaseModel):
    inputs: dict[str, Any]


class DatasourceNodeRunPayload(BaseModel):
    inputs: dict[str, Any]
    datasource_type: str
    credential_id: UUIDStrOrEmpty | None = None


class RagPipelineDraftWorkflowRunPayload(BaseModel):
    inputs: dict[str, Any]
    datasource_type: str
    datasource_info_list: list[dict[str, Any]]
    start_node_id: str


class PublishedWorkflowRunPayload(RagPipelineDraftWorkflowRunPayload):
    is_preview: bool = False
    response_mode: Literal["streaming", "blocking"] = "streaming"
    original_document_id: str | None = None


class NodeIdQuery(BaseModel):
    node_id: str


class RagPipelineWorkflowRunQuery(BaseModel):
    last_id: UUIDStrOrEmpty | None = None
    limit: int = Field(default=20, ge=1, le=100)


class DatasourceVariablesPayload(BaseModel):
    datasource_type: str
    datasource_info: dict[str, Any]
    start_node_id: str
    start_node_title: str


class RagPipelineRecommendedPluginQuery(BaseModel):
    type: str = "all"


class RagPipelineWorkflowSyncResponse(ResponseModel):
    result: str
    hash: str
    updated_at: int


class RagPipelineWorkflowPublishResponse(ResponseModel):
    result: str
    created_at: int


class RagPipelineOpaqueResponse(RootModel[Any]):
    root: Any


class RagPipelineDatasourceProviderResponse(PluginDatasourceProviderEntity, ResponseModel):
    pass


class RagPipelineDatasourceListResponse(RootModel[list[RagPipelineDatasourceProviderResponse]]):
    pass


class RagPipelineStepParametersResponse(ResponseModel):
    variables: list[PipelineVariableResponse]


class RagPipelinePublishedRunResponse(RootModel[PipelineGenerateResponse | WorkflowAppBlockingResponse]):
    """Blocking run result: a preview run returns the workflow result, a processing run the queued batch."""


class RagPipelineTransformResponse(ResponseModel):
    pipeline_id: str
    dataset_id: str
    status: str


class RagPipelineRecommendedPluginsResponse(ResponseModel):
    installed_recommended_plugins: list[ToolProviderApiEntityResponse]
    # Marketplace plugin manifests, proxied as the marketplace returns them.
    uninstalled_recommended_plugins: list[dict[str, Any]]


class RagPipelinePublishedWorkflowResponse(RootModel[WorkflowResponse | None]):
    """A null response means the pipeline has no published workflow."""


register_schema_models(
    console_ns,
    DraftWorkflowSyncPayload,
    NodeRunPayload,
    NodeRunRequiredPayload,
    DatasourceNodeRunPayload,
    RagPipelineDraftWorkflowRunPayload,
    PublishedWorkflowRunPayload,
    DefaultBlockConfigQuery,
    WorkflowListQuery,
    WorkflowUpdatePayload,
    NodeIdQuery,
    RagPipelineWorkflowRunQuery,
    DatasourceVariablesPayload,
    RagPipelineRecommendedPluginQuery,
)
register_response_schema_models(
    console_ns,
    DefaultBlockConfigResponse,
    DefaultBlockConfigsResponse,
    RagPipelineDatasourceListResponse,
    RagPipelineDatasourceProviderResponse,
    RagPipelineOpaqueResponse,
    RagPipelinePublishedRunResponse,
    RagPipelinePublishedWorkflowResponse,
    RagPipelineRecommendedPluginsResponse,
    RagPipelineStepParametersResponse,
    RagPipelineTransformResponse,
    RagPipelineWorkflowPublishResponse,
    RagPipelineWorkflowSyncResponse,
    SimpleResultResponse,
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
    WorkflowRunPaginationResponse,
)


def _sync_result(revision: DraftRevision):
    return {"result": "success", "hash": revision.hash, "updated_at": to_timestamp(revision.updated_at)}


class PipelineResource(Resource):
    method_decorators = [workflow_errors]


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft")
class DraftRagPipelineApi(PipelineResource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.response(
        200,
        "Draft workflow retrieved successfully",
        console_ns.models[WorkflowResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get draft rag pipeline's workflow"""
        return dump_response(WorkflowResponse, application_services().knowledge.pipeline.workflows.draft(scope))

    @error_responses(DraftWorkflowNotSync)
    @console_ns.expect(console_ns.models[DraftWorkflowSyncPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineWorkflowSyncResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope):
        """Sync draft workflow"""
        if request.mimetype == "application/json":
            payload = validate_request(DraftWorkflowSyncPayload)
        elif request.mimetype == "text/plain":
            try:
                payload = DraftWorkflowSyncPayload.model_validate_json(request.data)
            except ValueError as exc:
                raise InvalidArgumentError("Invalid JSON data") from exc
        else:
            abort(415)
        changes = DraftChanges(
            payload.graph,
            payload.hash,
            payload.environment_variables,
            payload.conversation_variables,
            payload.rag_pipeline_variables,
        )
        return _sync_result(application_services().knowledge.pipeline.workflows.save(scope, changes))


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/iteration/nodes/<string:node_id>/run")
class RagPipelineDraftRunIterationNodeApi(PipelineResource):
    @console_ns.expect(console_ns.models[NodeRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineOpaqueResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run draft workflow iteration node"""
        payload = validate_request(NodeRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.run_iteration(
                scope, node_id, payload.model_dump(exclude_none=True)
            )
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/loop/nodes/<string:node_id>/run")
class RagPipelineDraftRunLoopNodeApi(PipelineResource):
    @console_ns.expect(console_ns.models[NodeRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineOpaqueResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run draft workflow loop node"""
        payload = validate_request(NodeRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.run_loop(
                scope, node_id, payload.model_dump(exclude_none=True)
            )
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/run")
class DraftRagPipelineRunApi(PipelineResource):
    @error_responses(InvokeRateLimitHttpError, PipelineNotFoundError)
    @console_ns.expect(console_ns.models[RagPipelineDraftWorkflowRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineOpaqueResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope):
        """Run draft workflow"""
        payload = validate_request(RagPipelineDraftWorkflowRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.run_draft(scope, payload.model_dump())
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/published/run")
class PublishedRagPipelineRunApi(PipelineResource):
    @error_responses(InvokeRateLimitHttpError, PipelineNotFoundError, DatasetConcurrentUpdateError)
    @console_ns.expect(console_ns.models[PublishedWorkflowRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelinePublishedRunResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope):
        """Run published workflow"""
        payload = validate_request(PublishedWorkflowRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.run_published(scope, payload.model_dump(exclude_none=True))
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/published/datasource/nodes/<string:node_id>/run")
class RagPipelinePublishedDatasourceNodeRunApi(PipelineResource):
    @console_ns.expect(console_ns.models[DatasourceNodeRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineOpaqueResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run rag pipeline datasource"""
        payload = validate_request(DatasourceNodeRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.datasource(
                scope, node_id, payload.inputs, payload.datasource_type, payload.credential_id, published=True
            )
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/datasource/nodes/<string:node_id>/run")
class RagPipelineDraftDatasourceNodeRunApi(PipelineResource):
    @console_ns.expect(console_ns.models[DatasourceNodeRunPayload.__name__])
    @console_ns.response(200, "Success", console_ns.models[RagPipelineOpaqueResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run rag pipeline datasource"""
        payload = validate_request(DatasourceNodeRunPayload)
        return compact_generate_response(
            application_services().knowledge.pipeline.runs.datasource(
                scope, node_id, payload.inputs, payload.datasource_type, payload.credential_id, published=False
            )
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/nodes/<string:node_id>/run")
class RagPipelineDraftNodeRunApi(PipelineResource):
    @console_ns.expect(console_ns.models[NodeRunRequiredPayload.__name__])
    @console_ns.response(
        200,
        "Node run started successfully",
        console_ns.models[WorkflowRunNodeExecutionResponse.__name__],
    )
    @pipeline_edit
    def post(self, scope: PipelineScope, node_id: str):
        """Run draft workflow node"""
        payload = validate_request(NodeRunRequiredPayload)
        return (
            application_services()
            .knowledge.pipeline.runs.run_node(scope, node_id, payload.inputs)
            .model_dump(mode="json")
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflow-runs/tasks/<string:task_id>/stop")
class RagPipelineTaskStopApi(PipelineResource):
    @console_ns.response(200, "Task stopped successfully", console_ns.models[SimpleResultResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, task_id: str):
        """Stop workflow task"""
        application_services().knowledge.pipeline.runs.stop(scope, task_id)
        return {"result": "success"}


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/publish")
class PublishedRagPipelineApi(PipelineResource):
    @console_ns.response(
        200,
        "Published workflow retrieved successfully, or null if not exist",
        console_ns.models[RagPipelinePublishedWorkflowResponse.__name__],
    )
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get published pipeline"""
        return dump_response(
            RagPipelinePublishedWorkflowResponse, application_services().knowledge.pipeline.workflows.published(scope)
        )

    @console_ns.response(200, "Success", console_ns.models[RagPipelineWorkflowPublishResponse.__name__])
    @error_responses(DatasetConcurrentUpdateError)
    @pipeline_edit
    def post(self, scope: PipelineScope):
        """Publish workflow"""
        return {
            "result": "success",
            "created_at": to_timestamp(application_services().knowledge.pipeline.workflows.publish(scope)),
        }


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/default-workflow-block-configs")
class DefaultRagPipelineBlockConfigsApi(PipelineResource):
    @console_ns.response(
        200,
        "Default block configs retrieved successfully",
        console_ns.models[DefaultBlockConfigsResponse.__name__],
    )
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get default block config"""
        return WorkflowService.get_default_block_configs()


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/default-workflow-block-configs/<string:block_type>")
class DefaultRagPipelineBlockConfigApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(DefaultBlockConfigQuery))
    @console_ns.response(
        200,
        "Default block config retrieved successfully",
        console_ns.models[DefaultBlockConfigResponse.__name__],
    )
    @pipeline_edit
    def get(self, scope: PipelineScope, block_type: str):
        """Get default block config"""
        payload = validate_request(DefaultBlockConfigQuery)
        try:
            filters = json.loads(payload.q) if payload.q else None
        except json.JSONDecodeError as exc:
            raise InvalidArgumentError("Invalid filters") from exc
        return WorkflowService.get_default_block_config(block_type, filters) or None


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows")
class PublishedAllRagPipelineApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(WorkflowListQuery))
    @console_ns.response(
        200,
        "Published workflows retrieved successfully",
        console_ns.models[WorkflowPaginationResponse.__name__],
    )
    @console_ns.response(403, "Permission denied")
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get published workflows"""
        payload = validate_request(WorkflowListQuery)
        return dump_response(
            WorkflowPaginationResponse,
            application_services().knowledge.pipeline.workflows.history(
                scope, payload.page, payload.limit, payload.user_id, payload.named_only
            ),
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/<uuid:workflow_id>/restore")
class RagPipelineDraftWorkflowRestoreApi(PipelineResource):
    @console_ns.response(200, "Success", console_ns.models[RagPipelineWorkflowSyncResponse.__name__])
    @pipeline_edit
    def post(self, scope: PipelineScope, workflow_id: UUID):
        return _sync_result(application_services().knowledge.pipeline.workflows.restore(scope, str(workflow_id)))


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/<uuid:workflow_id>")
class RagPipelineByIdApi(PipelineResource):
    @console_ns.response(200, "Workflow updated successfully", console_ns.models[WorkflowResponse.__name__])
    @console_ns.response(400, "No valid fields to update")
    @console_ns.response(403, "Permission denied")
    @console_ns.response(404, "Workflow not found")
    @console_ns.expect(console_ns.models[WorkflowUpdatePayload.__name__])
    @pipeline_edit
    def patch(self, scope: PipelineScope, workflow_id: UUID):
        """Update workflow attributes"""
        payload = validate_request(WorkflowUpdatePayload)
        return dump_response(
            WorkflowResponse,
            application_services().knowledge.pipeline.workflows.update(
                scope, str(workflow_id), payload.model_dump(exclude_none=True)
            ),
        )

    @console_ns.response(204, "Workflow deleted successfully")
    @pipeline_edit
    def delete(self, scope: PipelineScope, workflow_id: UUID):
        """Delete a published workflow version that is not currently active on the pipeline."""
        application_services().knowledge.pipeline.workflows.delete(scope, str(workflow_id))
        return None, 204


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/published/processing/parameters")
class PublishedRagPipelineSecondStepApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(NodeIdQuery))
    @console_ns.response(200, "Success", console_ns.models[RagPipelineStepParametersResponse.__name__])
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get second step parameters of rag pipeline"""
        payload = validate_request(NodeIdQuery)
        variables = application_services().knowledge.pipeline.workflows.parameters(
            scope, payload.node_id, draft=False, preprocessing=False
        )
        return dump_response(RagPipelineStepParametersResponse, {"variables": variables}, exclude_unset=True)


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/published/pre-processing/parameters")
class PublishedRagPipelineFirstStepApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(NodeIdQuery))
    @console_ns.response(200, "Success", console_ns.models[RagPipelineStepParametersResponse.__name__])
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get first step parameters of rag pipeline"""
        payload = validate_request(NodeIdQuery)
        variables = application_services().knowledge.pipeline.workflows.parameters(
            scope, payload.node_id, draft=False, preprocessing=True
        )
        return dump_response(RagPipelineStepParametersResponse, {"variables": variables}, exclude_unset=True)


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/pre-processing/parameters")
class DraftRagPipelineFirstStepApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(NodeIdQuery))
    @console_ns.response(200, "Success", console_ns.models[RagPipelineStepParametersResponse.__name__])
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get first step parameters of rag pipeline"""
        payload = validate_request(NodeIdQuery)
        variables = application_services().knowledge.pipeline.workflows.parameters(
            scope, payload.node_id, draft=True, preprocessing=True
        )
        return dump_response(RagPipelineStepParametersResponse, {"variables": variables}, exclude_unset=True)


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/processing/parameters")
class DraftRagPipelineSecondStepApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(NodeIdQuery))
    @console_ns.response(200, "Success", console_ns.models[RagPipelineStepParametersResponse.__name__])
    @pipeline_edit
    def get(self, scope: PipelineScope):
        """Get second step parameters of rag pipeline"""
        payload = validate_request(NodeIdQuery)
        variables = application_services().knowledge.pipeline.workflows.parameters(
            scope, payload.node_id, draft=True, preprocessing=False
        )
        return dump_response(RagPipelineStepParametersResponse, {"variables": variables}, exclude_unset=True)


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflow-runs")
class RagPipelineWorkflowRunListApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(RagPipelineWorkflowRunQuery))
    @console_ns.response(
        200,
        "Workflow runs retrieved successfully",
        console_ns.models[WorkflowRunPaginationResponse.__name__],
    )
    @pipeline_history
    def get(self, scope: PipelineScope):
        """Get workflow run list"""
        payload = validate_request(RagPipelineWorkflowRunQuery)
        return (
            application_services()
            .knowledge.pipeline.runs.list_runs(scope, payload.last_id or None, payload.limit)
            .model_dump(mode="json")
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflow-runs/<uuid:run_id>")
class RagPipelineWorkflowRunDetailApi(PipelineResource):
    @console_ns.response(
        200,
        "Workflow run detail retrieved successfully",
        console_ns.models[WorkflowRunDetailResponse.__name__],
    )
    @pipeline_history
    def get(self, scope: PipelineScope, run_id: UUID):
        """Get workflow run detail"""
        return application_services().knowledge.pipeline.runs.detail(scope, str(run_id)).model_dump(mode="json")


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflow-runs/<uuid:run_id>/node-executions")
class RagPipelineWorkflowRunNodeExecutionListApi(PipelineResource):
    @console_ns.response(
        200,
        "Node executions retrieved successfully",
        console_ns.models[WorkflowRunNodeExecutionListResponse.__name__],
    )
    @pipeline_history
    def get(self, scope: PipelineScope, run_id: UUID):
        """Get workflow run node execution list"""
        return application_services().knowledge.pipeline.runs.executions(scope, str(run_id)).model_dump(mode="json")


@console_ns.route("/rag/pipelines/datasource-plugins")
class DatasourceListApi(PipelineResource):
    @console_ns.response(200, "Success", console_ns.models[RagPipelineDatasourceListResponse.__name__])
    @console_account_admission()
    def get(self, context: RequestContext):
        return dump_response(
            RagPipelineDatasourceListResponse, application_services().knowledge.pipeline.catalog.datasources(context)
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/nodes/<string:node_id>/last-run")
class RagPipelineWorkflowLastRunApi(PipelineResource):
    @console_ns.response(
        200,
        "Node last run retrieved successfully",
        console_ns.models[WorkflowRunNodeExecutionResponse.__name__],
    )
    @pipeline_history
    def get(self, scope: PipelineScope, node_id: str):
        return application_services().knowledge.pipeline.runs.last_execution(scope, node_id).model_dump(mode="json")


@console_ns.route("/rag/pipelines/transform/datasets/<uuid:dataset_id>")
class RagPipelineTransformApi(PipelineResource):
    @console_ns.response(200, "Success", console_ns.models[RagPipelineTransformResponse.__name__])
    @console_ns.response(404, "Dataset or pipeline not found")
    @error_responses(DatasetConcurrentUpdateError)
    @dataset_transform
    def post(self, context: RequestContext, dataset_id: UUID):
        return dump_response(
            RagPipelineTransformResponse,
            application_services().knowledge.pipeline.transform.transform_dataset(context, str(dataset_id)),
        )


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/datasource/variables-inspect")
class RagPipelineDatasourceVariableApi(PipelineResource):
    @console_ns.expect(console_ns.models[DatasourceVariablesPayload.__name__])
    @console_ns.response(
        200,
        "Datasource variables set successfully",
        console_ns.models[WorkflowRunNodeExecutionResponse.__name__],
    )
    @pipeline_edit
    def post(self, scope: PipelineScope):
        """Set datasource variables"""
        payload = validate_request(DatasourceVariablesPayload)
        return (
            application_services()
            .knowledge.pipeline.runs.inspect_variables(scope, payload.model_dump())
            .model_dump(mode="json")
        )


@console_ns.route("/rag/pipelines/recommended-plugins")
class RagPipelineRecommendedPluginApi(PipelineResource):
    @console_ns.doc(params=query_params_from_model(RagPipelineRecommendedPluginQuery))
    @console_ns.response(200, "Success", console_ns.models[RagPipelineRecommendedPluginsResponse.__name__])
    @console_account_admission()
    def get(self, context: RequestContext):
        payload = validate_request(RagPipelineRecommendedPluginQuery)
        return dump_response(
            RagPipelineRecommendedPluginsResponse,
            application_services().knowledge.pipeline.catalog.recommended(context, payload.type),
            exclude_unset=True,
        )
