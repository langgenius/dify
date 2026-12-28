"""Console endpoints of the draft-variable inspector for snippets.

Mirrors the app routes under ``/snippets/...``. A snippet never exposes system or conversation
variables: they are left out of lists and answered as not found; their two listings exist for
route parity with apps and are always empty.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from flask import Response
from flask_restx import Resource

from controllers.common.errors import ConflictError, InvalidArgumentError, NotFoundError
from controllers.common.schema import query_params_from_model
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, SecretVariableResetUnsupportedHTTPError
from controllers.console.draft_variable_admission import (
    DRAFT_EDITOR_ROLES,
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    draft_variable_errors,
    no_content,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from extensions.ext_application_services import application_services
from fields.workflow_draft_variable_fields import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
)
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.errors.snippet import SnippetNotFoundError
from services.workflow.draft_variables.errors import DraftWorkflowMissingError
from services.workflow.draft_variables.service import DraftVariableService


@contextmanager
def _draft_variable_errors() -> Generator[None]:
    try:
        with draft_variable_errors():
            yield
    except SnippetNotFoundError as error:
        raise NotFoundError(description=str(error)) from error


def _draft_variables() -> DraftVariableService:
    return application_services().draft_variables.snippets


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables")
class SnippetWorkflowVariableCollectionApi(Resource):
    @error_responses(NotFoundError, DraftWorkflowNotExist)
    @console_ns.doc(params=query_params_from_model(WorkflowDraftVariableListQuery))
    @console_ns.doc("get_snippet_workflow_variables")
    @console_ns.doc(description="List draft workflow variables without values (paginated, snippet scope)")
    @console_ns.response(
        200,
        "Workflow variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListWithoutValueResponse.__name__],
    )
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    @model_validate(WorkflowDraftVariableListQuery)
    def get(
        self, req_data: WorkflowDraftVariableListQuery, request_context: RequestContext, snippet_id: UUID
    ) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListWithoutValueResponse,
                _draft_variables().page(request_context, str(snippet_id), page=req_data.page, limit=req_data.limit),
            )

    @error_responses(NotFoundError)
    @console_ns.doc("delete_snippet_workflow_variables")
    @console_ns.doc(description="Delete all draft workflow variables for the current user (snippet scope)")
    @console_ns.response(204, "Workflow variables deleted successfully")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def delete(self, request_context: RequestContext, snippet_id: UUID) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete_all(request_context, str(snippet_id))
            return no_content()


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/variables")
class SnippetNodeVariableCollectionApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError)
    @console_ns.doc("get_snippet_node_variables")
    @console_ns.doc(description="Get variables for a specific node (snippet draft workflow)")
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def get(self, request_context: RequestContext, snippet_id: UUID, node_id: str) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListResponse,
                {"items": _draft_variables().list_node(request_context, str(snippet_id), node_id)},
            )

    @error_responses(NotFoundError, InvalidArgumentError)
    @console_ns.doc("delete_snippet_node_variables")
    @console_ns.doc(description="Delete all variables for a specific node (snippet draft workflow)")
    @console_ns.response(204, "Node variables deleted successfully")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def delete(self, request_context: RequestContext, snippet_id: UUID, node_id: str) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete_node(request_context, str(snippet_id), node_id)
            return no_content()


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables/<uuid:variable_id>")
class SnippetVariableApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError)
    @console_ns.doc("get_snippet_workflow_variable")
    @console_ns.doc(description="Get a specific draft workflow variable (snippet scope)")
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def get(self, request_context: RequestContext, snippet_id: UUID, variable_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableResponse,
                _draft_variables().get(request_context, str(snippet_id), str(variable_id)),
            )

    @error_responses(NotFoundError, InvalidArgumentError, ConflictError)
    @console_ns.doc("update_snippet_workflow_variable")
    @console_ns.doc(description="Update a draft workflow variable (snippet scope)")
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    @model_validate(WorkflowDraftVariableUpdatePayload)
    def patch(
        self,
        req_data: WorkflowDraftVariableUpdatePayload,
        request_context: RequestContext,
        snippet_id: UUID,
        variable_id: UUID,
    ) -> dict[str, Any]:
        """Rename a draft variable or replace its value; file values are file descriptions."""
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableResponse,
                _draft_variables().update(request_context, str(snippet_id), str(variable_id), req_data.to_patch()),
            )

    @error_responses(NotFoundError)
    @console_ns.doc("delete_snippet_workflow_variable")
    @console_ns.doc(description="Delete a draft workflow variable (snippet scope)")
    @console_ns.response(204, "Variable deleted successfully")
    @console_ns.response(404, "Variable not found")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def delete(self, request_context: RequestContext, snippet_id: UUID, variable_id: UUID) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete(request_context, str(snippet_id), str(variable_id))
            return no_content()


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class SnippetVariableResetApi(Resource):
    @error_responses(NotFoundError, InvalidArgumentError, SecretVariableResetUnsupportedHTTPError)
    @console_ns.doc("reset_snippet_workflow_variable")
    @console_ns.doc(description="Reset a draft workflow variable to its default value (snippet scope)")
    @console_ns.response(
        200,
        "Variable reset successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(204, "Variable reset (no content)")
    @console_ns.response(404, "Variable not found")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def put(self, request_context: RequestContext, snippet_id: UUID, variable_id: UUID) -> dict[str, Any] | Response:
        with _draft_variable_errors():
            try:
                variable = _draft_variables().reset(request_context, str(snippet_id), str(variable_id))
                return no_content() if variable is None else dump_response(WorkflowDraftVariableResponse, variable)
            except DraftWorkflowMissingError as error:
                raise NotFoundError(f"Draft workflow not found, snippet_id={snippet_id}") from error


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/conversation-variables")
class SnippetConversationVariableCollectionApi(Resource):
    @console_ns.doc("get_snippet_conversation_variables")
    @console_ns.doc(
        description="Conversation variables are not used in snippet workflows; returns an empty list for API parity"
    )
    @console_ns.response(
        200,
        "Conversation variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @error_responses(NotFoundError)
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def get(self, request_context: RequestContext, snippet_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListResponse,
                {"items": _draft_variables().list_conversation(request_context, str(snippet_id))},
            )


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/system-variables")
class SnippetSystemVariableCollectionApi(Resource):
    @console_ns.doc("get_snippet_system_variables")
    @console_ns.doc(
        description="System variables are not used in snippet workflows; returns an empty list for API parity"
    )
    @console_ns.response(
        200,
        "System variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @error_responses(NotFoundError)
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def get(self, request_context: RequestContext, snippet_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListResponse,
                {"items": _draft_variables().list_system(request_context, str(snippet_id))},
            )


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/environment-variables")
class SnippetEnvironmentVariableCollectionApi(Resource):
    @error_responses(NotFoundError, DraftWorkflowNotExist)
    @console_ns.doc("get_snippet_environment_variables")
    @console_ns.doc(description="Get environment variables from snippet draft workflow graph")
    @console_ns.response(
        200,
        "Environment variables retrieved successfully",
        console_ns.models[EnvironmentVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @console_account_admission(allowed_roles=DRAFT_EDITOR_ROLES)
    def get(self, request_context: RequestContext, snippet_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                EnvironmentVariableListResponse,
                {"items": _draft_variables().environment_variables(request_context, str(snippet_id))},
            )
