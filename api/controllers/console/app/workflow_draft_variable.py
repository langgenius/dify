"""Console endpoints of the draft-variable inspector for chatflow and workflow apps.

The conversation-variable and environment-variable listings share their routes with the
operations that edit those definitions on the draft, so they live with them in ``workflow.py``.
"""

from typing import Any
from uuid import UUID

from flask import Response
from flask_restx import Resource

from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.schema import query_params_from_model
from controllers.console import console_ns
from controllers.console.app.error import (
    AppNotFoundError,
    DraftWorkflowNotExist,
    SecretVariableResetUnsupportedHTTPError,
)
from controllers.console.draft_variable_transport import (
    DraftVariableChangedHTTPError,
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    draft_variable_admission,
    dump_page,
    dump_reset,
    dump_variable,
    dump_variables,
    no_content,
)
from controllers.console.wraps import RBACPermission, model_validate
from extensions.ext_application_services import application_services
from fields.workflow_draft_variable_fields import (
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
)
from libs.external_api import error_responses
from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.app.draft_variables import AppDraftVariables
from services.workflow.draft_variables.errors import DraftWorkflowMissingError

app_draft_variable_editor = draft_variable_admission(
    rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    owner_not_found=ConsoleAppNotFoundError,
    owner_http_error=lambda error: AppNotFoundError(str(error)),
    documented_owner_error=AppNotFoundError,
)


def _draft_variables() -> AppDraftVariables:
    return application_services().draft_variables.apps


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables")
class WorkflowVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc(params=query_params_from_model(WorkflowDraftVariableListQuery))
    @console_ns.doc("get_workflow_variables")
    @console_ns.doc(description="Get draft workflow variables")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.doc(params={"page": "Page number (1-100000)", "limit": "Number of items per page (1-100)"})
    @console_ns.response(
        200,
        "Workflow variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListWithoutValueResponse.__name__],
    )
    @app_draft_variable_editor
    @model_validate(WorkflowDraftVariableListQuery)
    def get(self, req_data: WorkflowDraftVariableListQuery, context: RequestContext, app_id: UUID) -> dict[str, Any]:
        """List the member's draft variables without values."""
        return dump_page(_draft_variables().page(context, str(app_id), page=req_data.page, limit=req_data.limit))

    @console_ns.doc("delete_workflow_variables")
    @console_ns.doc(description="Delete all draft workflow variables")
    @console_ns.response(204, "Workflow variables deleted successfully")
    @app_draft_variable_editor
    def delete(self, context: RequestContext, app_id: UUID) -> Response:
        _draft_variables().delete_all(context, str(app_id))
        return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/variables")
class NodeVariableCollectionApi(Resource):
    @error_responses(InvalidArgumentError)
    @console_ns.doc("get_node_variables")
    @console_ns.doc(description="Get variables for a specific node")
    @console_ns.doc(params={"app_id": "Application ID", "node_id": "Node ID"})
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @app_draft_variable_editor
    def get(self, context: RequestContext, app_id: UUID, node_id: str) -> dict[str, Any]:
        return dump_variables(_draft_variables().list_node(context, str(app_id), node_id))

    @error_responses(InvalidArgumentError)
    @console_ns.doc("delete_node_variables")
    @console_ns.doc(description="Delete all variables for a specific node")
    @console_ns.response(204, "Node variables deleted successfully")
    @app_draft_variable_editor
    def delete(self, context: RequestContext, app_id: UUID, node_id: str) -> Response:
        _draft_variables().delete_node(context, str(app_id), node_id)
        return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>")
class VariableApi(Resource):
    @error_responses(NotFoundError)
    @console_ns.doc("get_variable")
    @console_ns.doc(description="Get a specific workflow variable")
    @console_ns.doc(params={"app_id": "Application ID", "variable_id": "Variable ID"})
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @app_draft_variable_editor
    def get(self, context: RequestContext, app_id: UUID, variable_id: UUID) -> dict[str, Any]:
        return dump_variable(_draft_variables().get(context, str(app_id), str(variable_id)))

    @error_responses(NotFoundError, InvalidArgumentError, DraftVariableChangedHTTPError)
    @console_ns.doc("update_variable")
    @console_ns.doc(description="Update a workflow variable")
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @app_draft_variable_editor
    @model_validate(WorkflowDraftVariableUpdatePayload)
    def patch(
        self, req_data: WorkflowDraftVariableUpdatePayload, context: RequestContext, app_id: UUID, variable_id: UUID
    ) -> dict[str, Any]:
        """Rename a draft variable or replace its value.

        A file value is a file description, for example
        ``{"type": "image", "transfer_method": "local_file", "upload_file_id": "..."}``;
        a file-list variable takes a list of them.
        """
        return dump_variable(_draft_variables().update(context, str(app_id), str(variable_id), req_data.to_patch()))

    @error_responses(NotFoundError)
    @console_ns.doc("delete_variable")
    @console_ns.doc(description="Delete a workflow variable")
    @console_ns.response(204, "Variable deleted successfully")
    @console_ns.response(404, "Variable not found")
    @app_draft_variable_editor
    def delete(self, context: RequestContext, app_id: UUID, variable_id: UUID) -> Response:
        _draft_variables().delete(context, str(app_id), str(variable_id))
        return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class VariableResetApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError, SecretVariableResetUnsupportedHTTPError)
    @console_ns.doc("reset_variable")
    @console_ns.doc(description="Reset a workflow variable to its default value")
    @console_ns.doc(params={"app_id": "Application ID", "variable_id": "Variable ID"})
    @console_ns.response(
        200,
        "Variable reset successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(204, "Variable reset (no content)")
    @console_ns.response(404, "Variable not found")
    @app_draft_variable_editor
    def put(self, context: RequestContext, app_id: UUID, variable_id: UUID) -> dict[str, Any] | Response:
        try:
            return dump_reset(_draft_variables().reset(context, str(app_id), str(variable_id)))
        except DraftWorkflowMissingError as error:
            raise NotFoundError(f"Draft workflow not found, app_id={app_id}") from error


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/system-variables")
class SystemVariableCollectionApi(Resource):
    @console_ns.doc("get_system_variables")
    @console_ns.doc(description="Get system variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "System variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @app_draft_variable_editor
    def get(self, context: RequestContext, app_id: UUID) -> dict[str, Any]:
        return dump_variables(_draft_variables().list_system(context, str(app_id)))
