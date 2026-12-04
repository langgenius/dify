"""
Snippet draft workflow variable APIs.

Mirrors console app routes under /apps/.../workflows/draft/variables for snippet scope,
using CustomizedSnippet.id as WorkflowDraftVariable.app_id (same invariant as snippet execution).

Snippet workflows do not expose system variables (`node_id == sys`) or conversation variables
(`node_id == conversation`): paginated list queries exclude those rows; single-variable GET/PATCH/DELETE/reset
reject them; `GET .../system-variables` and `GET .../conversation-variables` return empty lists for API parity.
Other routes mirror `workflow_draft_variable` app APIs under `/snippets/...`.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any, Concatenate
from uuid import UUID

from flask import Response
from flask_restx import Resource
from sqlalchemy.orm import Session

from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.schema import query_params_from_model
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, SecretVariableResetUnsupportedHTTPError
from controllers.console.app.workflow_draft_variable import (
    EnvironmentVariableListResponse,
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    ensure_variable_access,
    reset_draft_variable,
    update_draft_variable,
    validate_node_id,
)
from controllers.console.snippets.snippet_workflow import get_snippet
from controllers.console.wraps import (
    account_initialization_required,
    edit_permission_required,
    model_validate,
    setup_required,
    with_current_user,
)
from core.app.file_access import DatabaseFileAccessController
from core.workflow.llm_environment_variable import environment_variable_value_type
from core.workflow.variable_prefixes import CONVERSATION_VARIABLE_NODE_ID, SYSTEM_VARIABLE_NODE_ID
from extensions.ext_application_services import application_services
from factories.file_factory import build_from_mapping, build_from_mappings
from factories.variable_factory import build_segment_with_type
from fields.workflow_draft_variable_fields import (
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
    draft_variable_list_response_source,
    draft_variable_response_source,
)
from graphon.variables.types import SegmentType
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import login_required
from models import Account
from models.snippet import CustomizedSnippet
from models.workflow import WorkflowDraftVariable
from services.snippet_service import SnippetService
from services.workflow_draft_variable_service import WorkflowDraftVariableList, WorkflowDraftVariableService

_SNIPPET_EXCLUDED_DRAFT_VARIABLE_NODE_IDS: frozenset[str] = frozenset(
    {SYSTEM_VARIABLE_NODE_ID, CONVERSATION_VARIABLE_NODE_ID}
)
_file_access_controller = DatabaseFileAccessController()


def _snippet_service() -> SnippetService:
    return application_services().snippets


def _ensure_snippet_draft_variable_row_allowed(
    *,
    variable: WorkflowDraftVariable,
    variable_id: str,
) -> None:
    """Snippet scope only supports canvas-node draft variables; treat sys/conversation rows as not found."""
    if variable.node_id in _SNIPPET_EXCLUDED_DRAFT_VARIABLE_NODE_IDS:
        raise NotFoundError(description=f"variable not found, id={variable_id}")


def _snippet_draft_var_prerequisite[T, **P, R](
    f: Callable[Concatenate[T, Account, P], R],
) -> Callable[Concatenate[T, P], R | Response]:
    """Setup, auth, snippet resolution, and tenant edit permission (same stack as snippet workflow APIs)."""

    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @edit_permission_required
    @with_current_user
    @wraps(f)
    def wrapper(self: T, current_user: Account, *args: P.args, **kwargs: P.kwargs) -> R | Response:
        return f(self, current_user, *args, **kwargs)

    return wrapper


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables")
class SnippetWorkflowVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc(params=query_params_from_model(WorkflowDraftVariableListQuery))
    @console_ns.doc("get_snippet_workflow_variables")
    @console_ns.doc(description="List draft workflow variables without values (paginated, snippet scope)")
    @console_ns.response(
        200,
        "Workflow variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListWithoutValueResponse.__name__],
    )
    @_snippet_draft_var_prerequisite
    @model_validate(WorkflowDraftVariableListQuery)
    @with_session(write=False)
    def get(
        self,
        session: Session,
        args: WorkflowDraftVariableListQuery,
        current_user: Account,
        snippet: CustomizedSnippet,
    ) -> dict[str, Any]:
        snippet_service = _snippet_service()
        if snippet_service.get_draft_workflow(snippet=snippet) is None:
            raise DraftWorkflowNotExist()

        draft_var_srv = WorkflowDraftVariableService(session=session)
        workflow_vars = draft_var_srv.list_variables_without_values(
            app_id=snippet.id,
            page=args.page,
            limit=args.limit,
            user_id=current_user.id,
            exclude_node_ids=_SNIPPET_EXCLUDED_DRAFT_VARIABLE_NODE_IDS,
        )

        return dump_response(WorkflowDraftVariableListWithoutValueResponse, workflow_vars)

    @console_ns.doc("delete_snippet_workflow_variables")
    @console_ns.doc(description="Delete all draft workflow variables for the current user (snippet scope)")
    @console_ns.response(204, "Workflow variables deleted successfully")
    @_snippet_draft_var_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, snippet: CustomizedSnippet) -> Response:
        draft_var_srv = WorkflowDraftVariableService(session=session)
        draft_var_srv.delete_user_workflow_variables(snippet.id, user_id=current_user.id)
        return Response("", 204)


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/variables")
class SnippetNodeVariableCollectionApi(Resource):
    @console_ns.doc("get_snippet_node_variables")
    @console_ns.doc(description="Get variables for a specific node (snippet draft workflow)")
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @_snippet_draft_var_prerequisite
    @with_session(write=False)
    def get(self, session: Session, current_user: Account, snippet: CustomizedSnippet, node_id: str) -> dict[str, Any]:
        validate_node_id(node_id)
        draft_var_srv = WorkflowDraftVariableService(session=session)
        node_vars = draft_var_srv.list_node_variables(snippet.id, node_id, user_id=current_user.id)

        return dump_response(
            WorkflowDraftVariableListResponse, draft_variable_list_response_source(node_vars, session=session)
        )

    @console_ns.doc("delete_snippet_node_variables")
    @console_ns.doc(description="Delete all variables for a specific node (snippet draft workflow)")
    @console_ns.response(204, "Node variables deleted successfully")
    @_snippet_draft_var_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, snippet: CustomizedSnippet, node_id: str) -> Response:
        validate_node_id(node_id)
        srv = WorkflowDraftVariableService(session)
        srv.delete_node_variables(snippet.id, node_id, user_id=current_user.id)
        return Response("", 204)


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables/<uuid:variable_id>")
class SnippetVariableApi(Resource):
    @console_ns.doc("get_snippet_workflow_variable")
    @console_ns.doc(description="Get a specific draft workflow variable (snippet scope)")
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @_snippet_draft_var_prerequisite
    @with_session(write=False)
    def get(
        self, session: Session, current_user: Account, snippet: CustomizedSnippet, variable_id: str
    ) -> dict[str, Any]:
        draft_var_srv = WorkflowDraftVariableService(session=session)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id),
            app_id=snippet.id,
            variable_id=variable_id,
            current_user_id=current_user.id,
        )
        _ensure_snippet_draft_variable_row_allowed(variable=variable, variable_id=variable_id)
        return dump_response(WorkflowDraftVariableResponse, draft_variable_response_source(variable, session=session))

    @console_ns.doc("update_snippet_workflow_variable")
    @console_ns.doc(description="Update a draft workflow variable (snippet scope)")
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @_snippet_draft_var_prerequisite
    @with_session
    @model_validate(WorkflowDraftVariableUpdatePayload)
    def patch(
        self,
        req_data: WorkflowDraftVariableUpdatePayload,
        session: Session,
        current_user: Account,
        snippet: CustomizedSnippet,
        variable_id: str,
    ) -> dict[str, Any]:
        draft_var_srv = WorkflowDraftVariableService(session=session)

        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id),
            app_id=snippet.id,
            variable_id=variable_id,
            current_user_id=current_user.id,
        )
        _ensure_snippet_draft_variable_row_allowed(variable=variable, variable_id=variable_id)

        new_name = req_data.name
        raw_value = req_data.value
        if new_name is None and raw_value is None:
            return dump_response(
                WorkflowDraftVariableResponse, draft_variable_response_source(variable, session=session)
            )

        new_value = None
        if raw_value is not None:
            if variable.value_type == SegmentType.FILE:
                if not isinstance(raw_value, dict):
                    raise InvalidArgumentError(description=f"expected dict for file, got {type(raw_value)}")
                raw_value = build_from_mapping(
                    mapping=raw_value,
                    tenant_id=snippet.tenant_id,
                    access_controller=_file_access_controller,
                )
            elif variable.value_type == SegmentType.ARRAY_FILE:
                if not isinstance(raw_value, list):
                    raise InvalidArgumentError(description=f"expected list for files, got {type(raw_value)}")
                if len(raw_value) > 0 and not isinstance(raw_value[0], dict):
                    raise InvalidArgumentError(description=f"expected dict for files[0], got {type(raw_value)}")
                raw_value = build_from_mappings(
                    mappings=raw_value,
                    tenant_id=snippet.tenant_id,
                    access_controller=_file_access_controller,
                )
            new_value = build_segment_with_type(variable.value_type, raw_value)
        updated = update_draft_variable(draft_var_srv, variable, name=new_name, value=new_value)
        return dump_response(WorkflowDraftVariableResponse, draft_variable_response_source(updated, session=session))

    @console_ns.doc("delete_snippet_workflow_variable")
    @console_ns.doc(description="Delete a draft workflow variable (snippet scope)")
    @console_ns.response(204, "Variable deleted successfully")
    @console_ns.response(404, "Variable not found")
    @_snippet_draft_var_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, snippet: CustomizedSnippet, variable_id: str) -> Response:
        draft_var_srv = WorkflowDraftVariableService(session=session)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id),
            app_id=snippet.id,
            variable_id=variable_id,
            current_user_id=current_user.id,
        )
        _ensure_snippet_draft_variable_row_allowed(variable=variable, variable_id=variable_id)
        draft_var_srv.delete_variable(variable)
        return Response("", 204)


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class SnippetVariableResetApi(Resource):
    @error_responses(SecretVariableResetUnsupportedHTTPError)
    @console_ns.doc("reset_snippet_workflow_variable")
    @console_ns.doc(description="Reset a draft workflow variable to its default value (snippet scope)")
    @console_ns.response(
        200,
        "Variable reset successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(204, "Variable reset (no content)")
    @console_ns.response(404, "Variable not found")
    @_snippet_draft_var_prerequisite
    @with_session
    def put(
        self, session: Session, current_user: Account, snippet: CustomizedSnippet, variable_id: UUID
    ) -> Response | Any:
        draft_var_srv = WorkflowDraftVariableService(session=session)
        snippet_service = _snippet_service()
        draft_workflow = snippet_service.get_draft_workflow(snippet=snippet)
        if draft_workflow is None:
            raise NotFoundError(
                f"Draft workflow not found, snippet_id={snippet.id}",
            )
        variable_id_str = str(variable_id)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id_str),
            app_id=snippet.id,
            variable_id=variable_id_str,
            current_user_id=current_user.id,
        )
        _ensure_snippet_draft_variable_row_allowed(variable=variable, variable_id=variable_id_str)

        return reset_draft_variable(session, draft_var_srv, draft_workflow, variable)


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
    @_snippet_draft_var_prerequisite
    def get(self, _current_user: Account, snippet: CustomizedSnippet) -> dict[str, Any]:
        return dump_response(WorkflowDraftVariableListResponse, WorkflowDraftVariableList(variables=[]))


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
    @_snippet_draft_var_prerequisite
    def get(self, _current_user: Account, snippet: CustomizedSnippet) -> dict[str, Any]:
        return dump_response(WorkflowDraftVariableListResponse, WorkflowDraftVariableList(variables=[]))


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/environment-variables")
class SnippetEnvironmentVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc("get_snippet_environment_variables")
    @console_ns.doc(description="Get environment variables from snippet draft workflow graph")
    @console_ns.response(
        200,
        "Environment variables retrieved successfully",
        console_ns.models[EnvironmentVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @_snippet_draft_var_prerequisite
    def get(self, _current_user: Account, snippet: CustomizedSnippet) -> dict[str, list[dict[str, Any]]]:
        snippet_service = _snippet_service()
        workflow = snippet_service.get_draft_workflow(snippet=snippet)
        if workflow is None:
            raise DraftWorkflowNotExist()

        env_vars_list: list[dict[str, Any]] = []
        for v in workflow.environment_variables:
            env_vars_list.append(
                {
                    "id": v.id,
                    "type": "env",
                    "name": v.name,
                    "description": v.description,
                    "selector": v.selector,
                    "value_type": environment_variable_value_type(v),
                    "value": v.value,
                    "edited": False,
                    "visible": True,
                    "editable": True,
                }
            )

        return {"items": env_vars_list}
