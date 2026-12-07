"""Console endpoints of the draft-variable inspector for knowledge pipelines."""

from typing import Any
from uuid import UUID

from flask import Response
from flask_restx import Resource

from controllers.common.errors import ConflictError, InvalidArgumentError, NotFoundError
from controllers.common.rbac import DatasetByPipeline, RBACCheck
from controllers.common.schema import query_params_from_model
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, SecretVariableResetUnsupportedHTTPError
from controllers.console.datasets.error import PipelineNotFoundError
from controllers.console.draft_variable_admission import (
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    draft_variable_admission,
    dump_environment_variables,
    dump_page,
    dump_reset,
    dump_variable,
    dump_variables,
    no_content,
)
from controllers.console.wraps import RBACPermission, model_validate
from extensions.ext_application_services import application_services
from fields.workflow_draft_variable_fields import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
)
from libs.external_api import error_responses
from machinery.context import RequestContext
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.workflow.draft_variables.errors import DraftWorkflowMissingError
from services.workflow.draft_variables.service import DraftVariableService

_pipeline_editor = draft_variable_admission(
    rbac_checks=(RBACCheck(RBACPermission.DATASET_EDIT, DatasetByPipeline()),),
    owner_not_found=RagPipelineResourceNotFoundError,
    owner_http_error=lambda _: PipelineNotFoundError(),
    documented_owner_error=PipelineNotFoundError,
)


def _draft_variables() -> DraftVariableService:
    return application_services().draft_variables.pipelines


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/variables")
class RagPipelineVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc(params=query_params_from_model(WorkflowDraftVariableListQuery))
    @console_ns.response(
        200,
        "Workflow variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListWithoutValueResponse.__name__],
    )
    @_pipeline_editor
    @model_validate(WorkflowDraftVariableListQuery)
    def get(
        self, req_data: WorkflowDraftVariableListQuery, request_context: RequestContext, pipeline_id: UUID
    ) -> dict[str, Any]:
        """List the member's draft variables without values."""
        return dump_page(
            _draft_variables().page(request_context, str(pipeline_id), page=req_data.page, limit=req_data.limit)
        )

    @console_ns.response(204, "Workflow variables deleted successfully")
    @_pipeline_editor
    def delete(self, request_context: RequestContext, pipeline_id: UUID) -> Response:
        _draft_variables().delete_all(request_context, str(pipeline_id))
        return no_content()


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/nodes/<string:node_id>/variables")
class RagPipelineNodeVariableCollectionApi(Resource):
    @error_responses(InvalidArgumentError)
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @_pipeline_editor
    def get(self, request_context: RequestContext, pipeline_id: UUID, node_id: str) -> dict[str, Any]:
        return dump_variables(_draft_variables().list_node(request_context, str(pipeline_id), node_id))

    @error_responses(InvalidArgumentError)
    @console_ns.response(204, "Node variables deleted successfully")
    @_pipeline_editor
    def delete(self, request_context: RequestContext, pipeline_id: UUID, node_id: str) -> Response:
        _draft_variables().delete_node(request_context, str(pipeline_id), node_id)
        return no_content()


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/variables/<uuid:variable_id>")
class RagPipelineVariableApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError)
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @_pipeline_editor
    def get(self, request_context: RequestContext, pipeline_id: UUID, variable_id: UUID) -> dict[str, Any]:
        return dump_variable(_draft_variables().get(request_context, str(pipeline_id), str(variable_id)))

    @error_responses(NotFoundError, InvalidArgumentError, ConflictError)
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @_pipeline_editor
    @model_validate(WorkflowDraftVariableUpdatePayload)
    def patch(
        self,
        req_data: WorkflowDraftVariableUpdatePayload,
        request_context: RequestContext,
        pipeline_id: UUID,
        variable_id: UUID,
    ) -> dict[str, Any]:
        """Rename a draft variable or replace its value.

        A file value is a file description, for example
        ``{"type": "image", "transfer_method": "local_file", "upload_file_id": "..."}``;
        a file-list variable takes a list of them.
        """
        return dump_variable(
            _draft_variables().update(request_context, str(pipeline_id), str(variable_id), req_data.to_patch())
        )

    @error_responses(NotFoundError)
    @console_ns.response(204, "Variable deleted successfully")
    @_pipeline_editor
    def delete(self, request_context: RequestContext, pipeline_id: UUID, variable_id: UUID) -> Response:
        _draft_variables().delete(request_context, str(pipeline_id), str(variable_id))
        return no_content()


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class RagPipelineVariableResetApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError, SecretVariableResetUnsupportedHTTPError)
    @console_ns.response(
        200,
        "Variable reset successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(204, "Variable reset (no content)")
    @_pipeline_editor
    def put(self, request_context: RequestContext, pipeline_id: UUID, variable_id: UUID) -> dict[str, Any] | Response:
        try:
            return dump_reset(_draft_variables().reset(request_context, str(pipeline_id), str(variable_id)))
        except DraftWorkflowMissingError as error:
            raise NotFoundError(f"Draft workflow not found, pipeline_id={pipeline_id}") from error


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/system-variables")
class RagPipelineSystemVariableCollectionApi(Resource):
    @error_responses(InvalidArgumentError)
    @console_ns.response(
        200,
        "System variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @_pipeline_editor
    def get(self, request_context: RequestContext, pipeline_id: UUID) -> dict[str, Any]:
        return dump_variables(_draft_variables().list_system(request_context, str(pipeline_id)))


@console_ns.route("/rag/pipelines/<uuid:pipeline_id>/workflows/draft/environment-variables")
class RagPipelineEnvironmentVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.response(
        200,
        "Environment variables retrieved successfully",
        console_ns.models[EnvironmentVariableListResponse.__name__],
    )
    @_pipeline_editor
    def get(self, request_context: RequestContext, pipeline_id: UUID) -> dict[str, Any]:
        return dump_environment_variables(_draft_variables().environment_variables(request_context, str(pipeline_id)))
