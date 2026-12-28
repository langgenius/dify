"""Console endpoints of the draft-variable inspector for chatflow and workflow apps.

The conversation-variable and environment-variable routes also carry the operations that edit
those definitions on the draft workflow.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, Self
from uuid import UUID

from flask import Response
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, model_validator

from controllers.common.errors import ConflictError, InvalidArgumentError, NotFoundError
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.schema import query_params_from_model, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import (
    AppNotFoundError,
    DraftWorkflowNotExist,
    SecretVariableResetUnsupportedHTTPError,
)
from controllers.console.draft_variable_admission import (
    DRAFT_EDITOR_ROLES,
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    draft_variable_errors,
    no_content,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, model_validate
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
from services.app.console_service import ConsoleAppNotFoundError
from services.app.draft_definition_errors import DraftDefinitionRejectedError
from services.app.draft_definition_service import AppDraftDefinitionService
from services.workflow.draft_variables.errors import DraftWorkflowMissingError
from services.workflow.draft_variables.service import DraftVariableService


class WorkflowVariableItemPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    name: str | None = None
    value_type: str | None = None
    value: Any | None = None
    description: str | None = None


class ConversationVariableItemPayload(WorkflowVariableItemPayload):
    pass


class EnvironmentVariableItemPayload(WorkflowVariableItemPayload):
    pass


class ConversationVariableUpdatePayload(BaseModel):
    conversation_variables: list[ConversationVariableItemPayload] = Field(
        ...,
        description="Conversation variables for the draft workflow",
    )


class EnvironmentVariableUpdatePayload(BaseModel):
    environment_variables: list[EnvironmentVariableItemPayload] = Field(
        ...,
        description="Environment variables for the draft workflow",
    )
    patch: bool = Field(
        default=False,
        description="Treat environment_variables as per-ID upserts instead of replacing the full collection",
    )
    deleted_environment_variable_ids: list[str] = Field(
        default_factory=list,
        description="Environment variable IDs to delete when patch is true",
    )

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        """Validate the per-variable patch contract without changing legacy replacement requests."""
        if not self.patch:
            if self.deleted_environment_variable_ids:
                raise ValueError("deleted_environment_variable_ids requires patch=true")
            return self

        upsert_ids = [variable.id for variable in self.environment_variables]
        if any(not variable_id for variable_id in upsert_ids):
            raise ValueError("patched environment variables require an id")
        if len(set(upsert_ids)) != len(upsert_ids):
            raise ValueError("patched environment variable ids must be unique")
        if any(not variable_id for variable_id in self.deleted_environment_variable_ids):
            raise ValueError("deleted environment variable ids must not be empty")
        if len(set(self.deleted_environment_variable_ids)) != len(self.deleted_environment_variable_ids):
            raise ValueError("deleted environment variable ids must be unique")
        if set(upsert_ids).intersection(self.deleted_environment_variable_ids):
            raise ValueError("an environment variable cannot be upserted and deleted in the same patch")
        return self


register_schema_models(
    console_ns,
    ConversationVariableItemPayload,
    ConversationVariableUpdatePayload,
    EnvironmentVariableItemPayload,
    EnvironmentVariableUpdatePayload,
)


def _draft_variables() -> DraftVariableService:
    return application_services().draft_variables.apps


def _draft_definitions() -> AppDraftDefinitionService:
    return application_services().draft_variables.app_definitions


@contextmanager
def _draft_variable_errors() -> Generator[None]:
    try:
        with draft_variable_errors():
            yield
    except ConsoleAppNotFoundError as error:
        raise AppNotFoundError(str(error)) from error


@contextmanager
def _definition_errors() -> Generator[None]:
    try:
        yield
    except ConsoleAppNotFoundError as error:
        raise AppNotFoundError(str(error)) from error
    except DraftDefinitionRejectedError as error:
        raise InvalidArgumentError(description=str(error)) from error


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables")
class WorkflowVariableCollectionApi(Resource):
    @error_responses(AppNotFoundError, DraftWorkflowNotExist)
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
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    @model_validate(WorkflowDraftVariableListQuery)
    def get(
        self, req_data: WorkflowDraftVariableListQuery, request_context: RequestContext, app_id: UUID
    ) -> dict[str, Any]:
        """List the member's draft variables without values."""
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListWithoutValueResponse,
                _draft_variables().page(request_context, str(app_id), page=req_data.page, limit=req_data.limit),
            )

    @error_responses(AppNotFoundError)
    @console_ns.doc("delete_workflow_variables")
    @console_ns.doc(description="Delete all draft workflow variables")
    @console_ns.response(204, "Workflow variables deleted successfully")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def delete(self, request_context: RequestContext, app_id: UUID) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete_all(request_context, str(app_id))
            return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/variables")
class NodeVariableCollectionApi(Resource):
    @error_responses(AppNotFoundError, InvalidArgumentError)
    @console_ns.doc("get_node_variables")
    @console_ns.doc(description="Get variables for a specific node")
    @console_ns.doc(params={"app_id": "Application ID", "node_id": "Node ID"})
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def get(self, request_context: RequestContext, app_id: UUID, node_id: str) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListResponse,
                {"items": _draft_variables().list_node(request_context, str(app_id), node_id)},
            )

    @error_responses(AppNotFoundError, InvalidArgumentError)
    @console_ns.doc("delete_node_variables")
    @console_ns.doc(description="Delete all variables for a specific node")
    @console_ns.response(204, "Node variables deleted successfully")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def delete(self, request_context: RequestContext, app_id: UUID, node_id: str) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete_node(request_context, str(app_id), node_id)
            return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>")
class VariableApi(Resource):
    @error_responses(AppNotFoundError, NotFoundError, InvalidArgumentError)
    @console_ns.doc("get_variable")
    @console_ns.doc(description="Get a specific workflow variable")
    @console_ns.doc(params={"app_id": "Application ID", "variable_id": "Variable ID"})
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def get(self, request_context: RequestContext, app_id: UUID, variable_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableResponse, _draft_variables().get(request_context, str(app_id), str(variable_id))
            )

    @error_responses(AppNotFoundError, NotFoundError, InvalidArgumentError, ConflictError)
    @console_ns.doc("update_variable")
    @console_ns.doc(description="Update a workflow variable")
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    @model_validate(WorkflowDraftVariableUpdatePayload)
    def patch(
        self,
        req_data: WorkflowDraftVariableUpdatePayload,
        request_context: RequestContext,
        app_id: UUID,
        variable_id: UUID,
    ) -> dict[str, Any]:
        """Rename a draft variable or replace its value.

        A file value is a file description, for example
        ``{"type": "image", "transfer_method": "local_file", "upload_file_id": "..."}``;
        a file-list variable takes a list of them.
        """
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableResponse,
                _draft_variables().update(request_context, str(app_id), str(variable_id), req_data.to_patch()),
            )

    @error_responses(AppNotFoundError, NotFoundError)
    @console_ns.doc("delete_variable")
    @console_ns.doc(description="Delete a workflow variable")
    @console_ns.response(204, "Variable deleted successfully")
    @console_ns.response(404, "Variable not found")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def delete(self, request_context: RequestContext, app_id: UUID, variable_id: UUID) -> Response:
        with _draft_variable_errors():
            _draft_variables().delete(request_context, str(app_id), str(variable_id))
            return no_content()


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class VariableResetApi(Resource):
    @error_responses(AppNotFoundError, NotFoundError, InvalidArgumentError, SecretVariableResetUnsupportedHTTPError)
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
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def put(self, request_context: RequestContext, app_id: UUID, variable_id: UUID) -> dict[str, Any] | Response:
        with _draft_variable_errors():
            try:
                variable = _draft_variables().reset(request_context, str(app_id), str(variable_id))
                return no_content() if variable is None else dump_response(WorkflowDraftVariableResponse, variable)
            except DraftWorkflowMissingError as error:
                raise NotFoundError(f"Draft workflow not found, app_id={app_id}") from error


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/system-variables")
class SystemVariableCollectionApi(Resource):
    @error_responses(AppNotFoundError, InvalidArgumentError)
    @console_ns.doc("get_system_variables")
    @console_ns.doc(description="Get system variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "System variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                WorkflowDraftVariableListResponse,
                {"items": _draft_variables().list_system(request_context, str(app_id))},
            )


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/conversation-variables")
class ConversationVariableCollectionApi(Resource):
    @error_responses(AppNotFoundError, NotFoundError, InvalidArgumentError)
    @console_ns.doc("get_conversation_variables")
    @console_ns.doc(description="Get conversation variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Conversation variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, Any]:
        """List the member's conversation draft variables, creating missing ones from the defined defaults."""
        with _draft_variable_errors():
            try:
                return dump_response(
                    WorkflowDraftVariableListResponse,
                    {"items": _draft_variables().list_conversation(request_context, str(app_id))},
                )
            except DraftWorkflowMissingError as error:
                raise NotFoundError(description=f"draft workflow not found, id={app_id}") from error

    @error_responses(AppNotFoundError, InvalidArgumentError)
    @console_ns.expect(console_ns.models[ConversationVariableUpdatePayload.__name__])
    @console_ns.doc("update_conversation_variables")
    @console_ns.doc(description="Update conversation variables for workflow draft")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Conversation variables updated successfully",
        console_ns.models[SimpleResultResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_EDIT, PlainApp()),),
    )
    @model_validate(ConversationVariableUpdatePayload)
    def post(
        self, req_data: ConversationVariableUpdatePayload, request_context: RequestContext, app_id: UUID
    ) -> dict[str, str]:
        """Replace the conversation variables defined on a chatflow draft."""
        with _definition_errors():
            _draft_definitions().replace_conversation_variables(
                request_context,
                str(app_id),
                [variable.model_dump(mode="json", exclude_unset=True) for variable in req_data.conversation_variables],
            )
        return {"result": "success"}


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/environment-variables")
class EnvironmentVariableCollectionApi(Resource):
    @error_responses(AppNotFoundError, DraftWorkflowNotExist)
    @console_ns.doc("get_environment_variables")
    @console_ns.doc(description="Get environment variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Environment variables retrieved successfully",
        console_ns.models[EnvironmentVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),),
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, Any]:
        with _draft_variable_errors():
            return dump_response(
                EnvironmentVariableListResponse,
                {"items": _draft_variables().environment_variables(request_context, str(app_id))},
            )

    @error_responses(AppNotFoundError, InvalidArgumentError)
    @console_ns.expect(console_ns.models[EnvironmentVariableUpdatePayload.__name__])
    @console_ns.doc("update_environment_variables")
    @console_ns.doc(description="Update environment variables for workflow draft")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Environment variables updated successfully",
        console_ns.models[SimpleResultResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=DRAFT_EDITOR_ROLES,
        rbac_checks=(RBACCheck(RBACPermission.APP_EDIT, PlainApp()),),
    )
    @model_validate(EnvironmentVariableUpdatePayload)
    def post(
        self, req_data: EnvironmentVariableUpdatePayload, request_context: RequestContext, app_id: UUID
    ) -> dict[str, str]:
        """Replace the environment variables of a draft, or patch them by identifier when ``patch`` is set."""
        definitions = [
            variable.model_dump(mode="json", exclude_unset=True) for variable in req_data.environment_variables
        ]
        with _definition_errors():
            if req_data.patch:
                _draft_definitions().patch_environment_variables(
                    request_context,
                    str(app_id),
                    upserts=definitions,
                    deleted_ids=req_data.deleted_environment_variable_ids,
                )
            else:
                _draft_definitions().replace_environment_variables(request_context, str(app_id), definitions)
        return {"result": "success"}
