import logging
from collections.abc import Callable
from functools import wraps
from typing import Any, Concatenate, Self
from uuid import UUID

from flask import Response
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Conflict

from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import PlainApp, RBACCheck
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.app.error import (
    DraftWorkflowNotExist,
    SecretVariableResetUnsupportedHTTPError,
)
from controllers.console.app.wraps import get_app_model
from controllers.console.wraps import (
    RBACPermission,
    account_initialization_required,
    edit_permission_required,
    model_validate,
    rbac_permission_required,
    setup_required,
    with_current_user,
)
from core.app.file_access import DatabaseFileAccessController
from core.workflow.llm_environment_variable import environment_variable_value_type
from core.workflow.variable_prefixes import CONVERSATION_VARIABLE_NODE_ID, SYSTEM_VARIABLE_NODE_ID
from extensions.ext_database import db
from factories import variable_factory
from factories.file_factory import build_from_mapping, build_from_mappings
from factories.variable_factory import build_segment_with_type
from fields.base import ResponseModel
from fields.workflow_draft_variable_fields import (
    WorkflowDraftVariableFullContentResponse,
    WorkflowDraftVariableListResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableResponse,
    WorkflowDraftVariableWithoutValueResponse,
    draft_variable_list_response_source,
    draft_variable_response_source,
)
from graphon.variables import Segment
from graphon.variables.types import SegmentType
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import login_required
from models import Account, App, AppMode
from models.workflow import Workflow, WorkflowDraftVariable
from services.workflow_draft_variable_service import (
    DraftVariableTypeChangedError,
    SecretVariableResetError,
    VariableResetError,
    WorkflowDraftVariableList,
    WorkflowDraftVariableService,
)
from services.workflow_service import WorkflowService

logger = logging.getLogger(__name__)
_file_access_controller = DatabaseFileAccessController()


class WorkflowDraftVariableListQuery(BaseModel):
    page: int = Field(default=1, ge=1, le=100_000, description="Page number")
    limit: int = Field(default=20, ge=1, le=100, description="Items per page")


class WorkflowDraftVariableUpdatePayload(BaseModel):
    name: str | None = Field(default=None, description="Variable name")
    value: Any | None = Field(default=None, description="Variable value")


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


class EnvironmentVariableItemResponse(ResponseModel):
    id: str
    type: str
    name: str
    description: str | None = None
    selector: list[str]
    value_type: str
    value: Any
    edited: bool
    visible: bool
    editable: bool


class EnvironmentVariableListResponse(ResponseModel):
    items: list[EnvironmentVariableItemResponse]


register_schema_models(
    console_ns,
    WorkflowDraftVariableListQuery,
    WorkflowDraftVariableUpdatePayload,
    ConversationVariableItemPayload,
    ConversationVariableUpdatePayload,
    EnvironmentVariableItemPayload,
    EnvironmentVariableUpdatePayload,
)
register_response_schema_models(console_ns, SimpleResultResponse, EnvironmentVariableListResponse)
register_response_schema_models(
    console_ns,
    WorkflowDraftVariableFullContentResponse,
    WorkflowDraftVariableWithoutValueResponse,
    WorkflowDraftVariableResponse,
    WorkflowDraftVariableListWithoutValueResponse,
    WorkflowDraftVariableListResponse,
)


def ensure_variable_access(
    variable: WorkflowDraftVariable | None,
    app_id: str,
    variable_id: str,
    current_user_id: str,
) -> WorkflowDraftVariable:
    if variable is None:
        raise NotFoundError(description=f"variable not found, id={variable_id}")
    if variable.app_id != app_id or variable.user_id != current_user_id:
        raise NotFoundError(description=f"variable not found, id={variable_id}")
    return variable


def _api_prerequisite[T, **P, R](
    f: Callable[Concatenate[T, Account, P], R],
) -> Callable[Concatenate[T, P], R | Response]:
    """Common prerequisites for all draft workflow variable APIs.

    It ensures the following conditions are satisfied:

    - Dify has been property setup.
    - The request user has logged in and initialized.
    - The requested app is a workflow or a chat flow.
    - The request user has the edit permission for the app.
    """

    @setup_required
    @login_required
    @account_initialization_required
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @get_app_model(mode=[AppMode.ADVANCED_CHAT, AppMode.WORKFLOW])
    @with_current_user
    @wraps(f)
    def wrapper(self: T, current_user: Account, *args: P.args, **kwargs: P.kwargs) -> R | Response:
        return f(self, current_user, *args, **kwargs)

    return wrapper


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
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @model_validate(WorkflowDraftVariableListQuery)
    def get(self, req_data: WorkflowDraftVariableListQuery, current_user: Account, app_model: App):
        """
        Get draft workflow
        """

        # fetch draft workflow by app_model
        workflow_service = WorkflowService()
        workflow_exist = workflow_service.is_workflow_exist(app_model=app_model, session=db.session())
        if not workflow_exist:
            raise DraftWorkflowNotExist()

        # fetch draft workflow by app_model
        with sessionmaker(bind=db.engine, expire_on_commit=False).begin() as session:
            draft_var_srv = WorkflowDraftVariableService(
                session=session,
            )
            workflow_vars = draft_var_srv.list_variables_without_values(
                app_id=app_model.id,
                page=req_data.page,
                limit=req_data.limit,
                user_id=current_user.id,
            )

        return dump_response(WorkflowDraftVariableListWithoutValueResponse, workflow_vars)

    @console_ns.doc("delete_workflow_variables")
    @console_ns.doc(description="Delete all draft workflow variables")
    @console_ns.response(204, "Workflow variables deleted successfully")
    @_api_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, app_model: App):
        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )
        draft_var_srv.delete_user_workflow_variables(app_model.id, user_id=current_user.id)
        return Response("", 204)


def validate_node_id(node_id: str) -> None:
    if node_id in [
        CONVERSATION_VARIABLE_NODE_ID,
        SYSTEM_VARIABLE_NODE_ID,
    ]:
        # NOTE(QuantumGhost): While we store the system and conversation variables as node variables
        # with specific `node_id` in database, we still want to make the API separated. By disallowing
        # accessing system and conversation variables in `WorkflowDraftNodeVariableListApi`,
        # we mitigate the risk that user of the API depending on the implementation detail of the API.
        #
        # ref: [Hyrum's Law](https://www.hyrumslaw.com/)

        raise InvalidArgumentError(
            f"invalid node_id, please use correspond api for conversation and system variables, node_id={node_id}",
        )


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/nodes/<string:node_id>/variables")
class NodeVariableCollectionApi(Resource):
    @console_ns.doc("get_node_variables")
    @console_ns.doc(description="Get variables for a specific node")
    @console_ns.doc(params={"app_id": "Application ID", "node_id": "Node ID"})
    @console_ns.response(
        200,
        "Node variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @with_session(write=False)
    def get(self, session: Session, current_user: Account, app_model: App, node_id: str):
        validate_node_id(node_id)
        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )
        node_vars = draft_var_srv.list_node_variables(app_model.id, node_id, user_id=current_user.id)
        return dump_response(
            WorkflowDraftVariableListResponse,
            draft_variable_list_response_source(node_vars, session=session),
        )

    @console_ns.doc("delete_node_variables")
    @console_ns.doc(description="Delete all variables for a specific node")
    @console_ns.response(204, "Node variables deleted successfully")
    @_api_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, app_model: App, node_id: str):
        validate_node_id(node_id)
        srv = WorkflowDraftVariableService(session)
        srv.delete_node_variables(app_model.id, node_id, user_id=current_user.id)
        return Response("", 204)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>")
class VariableApi(Resource):
    _PATCH_NAME_FIELD = "name"
    _PATCH_VALUE_FIELD = "value"

    @console_ns.doc("get_variable")
    @console_ns.doc(description="Get a specific workflow variable")
    @console_ns.doc(params={"app_id": "Application ID", "variable_id": "Variable ID"})
    @console_ns.response(
        200,
        "Variable retrieved successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @with_session(write=False)
    def get(self, session: Session, current_user: Account, app_model: App, variable_id: UUID):
        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )
        variable_id_str = str(variable_id)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id_str),
            app_id=app_model.id,
            variable_id=variable_id_str,
            current_user_id=current_user.id,
        )
        return dump_response(WorkflowDraftVariableResponse, draft_variable_response_source(variable, session=session))

    @console_ns.doc("update_variable")
    @console_ns.doc(description="Update a workflow variable")
    @console_ns.expect(console_ns.models[WorkflowDraftVariableUpdatePayload.__name__])
    @console_ns.response(
        200,
        "Variable updated successfully",
        console_ns.models[WorkflowDraftVariableResponse.__name__],
    )
    @console_ns.response(404, "Variable not found")
    @_api_prerequisite
    @model_validate(WorkflowDraftVariableUpdatePayload)
    @with_session
    def patch(
        self,
        session: Session,
        req_data: WorkflowDraftVariableUpdatePayload,
        current_user: Account,
        app_model: App,
        variable_id: UUID,
    ):
        # Request payload for file types:
        #
        # Local File:
        #
        #     {
        #         "type": "image",
        #         "transfer_method": "local_file",
        #         "url": "",
        #         "upload_file_id": "daded54f-72c7-4f8e-9d18-9b0abdd9f190"
        #     }
        #
        # Remote File:
        #
        #
        #     {
        #         "type": "image",
        #         "transfer_method": "remote_url",
        #         "url": "http://127.0.0.1:5001/files/1602650a-4fe4-423c-85a2-af76c083e3c4/file-preview?timestamp=1750041099&nonce=...&sign=...=",
        #         "upload_file_id": "1602650a-4fe4-423c-85a2-af76c083e3c4"
        #     }

        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )

        variable_id_str = str(variable_id)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id_str),
            app_id=app_model.id,
            variable_id=variable_id_str,
            current_user_id=current_user.id,
        )

        new_name = req_data.name
        raw_value = req_data.value
        if new_name is None and raw_value is None:
            return dump_response(
                WorkflowDraftVariableResponse, draft_variable_response_source(variable, session=session)
            )

        new_value = None
        if raw_value is not None:
            match variable.value_type:
                case SegmentType.FILE:
                    if not isinstance(raw_value, dict):
                        raise InvalidArgumentError(description=f"expected dict for file, got {type(raw_value)}")
                    raw_value = build_from_mapping(
                        mapping=raw_value,
                        tenant_id=app_model.tenant_id,
                        access_controller=_file_access_controller,
                    )
                case SegmentType.ARRAY_FILE:
                    if not isinstance(raw_value, list):
                        raise InvalidArgumentError(description=f"expected list for files, got {type(raw_value)}")
                    if len(raw_value) > 0 and not isinstance(raw_value[0], dict):
                        raise InvalidArgumentError(description=f"expected dict for files[0], got {type(raw_value)}")
                    raw_value = build_from_mappings(
                        mappings=raw_value,
                        tenant_id=app_model.tenant_id,
                        access_controller=_file_access_controller,
                    )
                case _:
                    pass
            new_value = build_segment_with_type(variable.value_type, raw_value)
        updated = update_draft_variable(draft_var_srv, variable, name=new_name, value=new_value)
        return dump_response(WorkflowDraftVariableResponse, draft_variable_response_source(updated, session=session))

    @console_ns.doc("delete_variable")
    @console_ns.doc(description="Delete a workflow variable")
    @console_ns.response(204, "Variable deleted successfully")
    @console_ns.response(404, "Variable not found")
    @_api_prerequisite
    @with_session
    def delete(self, session: Session, current_user: Account, app_model: App, variable_id: UUID):
        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )
        variable_id_str = str(variable_id)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id_str),
            app_id=app_model.id,
            variable_id=variable_id_str,
            current_user_id=current_user.id,
        )
        draft_var_srv.delete_variable(variable)
        return Response("", 204)


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/variables/<uuid:variable_id>/reset")
class VariableResetApi(Resource):
    @error_responses(SecretVariableResetUnsupportedHTTPError)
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
    @_api_prerequisite
    @with_session
    def put(self, session: Session, current_user: Account, app_model: App, variable_id: UUID):
        draft_var_srv = WorkflowDraftVariableService(
            session=session,
        )

        workflow_srv = WorkflowService()
        draft_workflow = workflow_srv.get_draft_workflow(app_model, session=session)
        if draft_workflow is None:
            raise NotFoundError(
                f"Draft workflow not found, app_id={app_model.id}",
            )
        variable_id_str = str(variable_id)
        variable = ensure_variable_access(
            variable=draft_var_srv.get_variable(variable_id=variable_id_str),
            app_id=app_model.id,
            variable_id=variable_id_str,
            current_user_id=current_user.id,
        )

        return reset_draft_variable(session, draft_var_srv, draft_workflow, variable)


def update_draft_variable(
    service: WorkflowDraftVariableService,
    variable: WorkflowDraftVariable,
    *,
    name: str | None,
    value: Segment | None,
) -> WorkflowDraftVariable:
    """Apply an authorized edit, reporting a conflict if a rerun changed the variable type."""
    try:
        return service.update_variable(variable, name=name, value=value)
    except DraftVariableTypeChangedError as exc:
        raise Conflict("The variable type changed while you were editing. Refresh and try again.") from exc


def reset_draft_variable(
    session: Session, service: WorkflowDraftVariableService, workflow: Workflow, variable: WorkflowDraftVariable
) -> Response | dict[str, Any]:
    """Reset an authorized draft variable and serialize its current value, or return 204 if removed.

    A rejected reset raises a client error so the request session rolls back.
    """
    try:
        result = service.reset_variable(workflow, variable)
    except SecretVariableResetError as exc:
        raise SecretVariableResetUnsupportedHTTPError() from exc
    except VariableResetError as exc:
        raise InvalidArgumentError(str(exc)) from exc
    if result is None:
        return Response("", 204)
    return dump_response(WorkflowDraftVariableResponse, draft_variable_response_source(result, session=session))


def _get_variable_list(
    app_model: App, node_id: str, current_user_id: str, *, session: Session
) -> WorkflowDraftVariableList:
    draft_var_srv = WorkflowDraftVariableService(
        session=session,
    )
    if node_id == CONVERSATION_VARIABLE_NODE_ID:
        draft_vars = draft_var_srv.list_conversation_variables(app_model.id, user_id=current_user_id)
    elif node_id == SYSTEM_VARIABLE_NODE_ID:
        draft_vars = draft_var_srv.list_system_variables(app_model.id, user_id=current_user_id)
    else:
        draft_vars = draft_var_srv.list_node_variables(
            app_id=app_model.id,
            node_id=node_id,
            user_id=current_user_id,
        )
    return draft_vars


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/conversation-variables")
class ConversationVariableCollectionApi(Resource):
    @console_ns.doc("get_conversation_variables")
    @console_ns.doc(description="Get conversation variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Conversation variables retrieved successfully",
        console_ns.models[WorkflowDraftVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @with_session
    def get(self, session: Session, current_user: Account, app_model: App):
        # NOTE(QuantumGhost): Prefill conversation variables into the draft variables table
        # so their IDs can be returned to the caller.
        workflow_srv = WorkflowService()
        draft_workflow = workflow_srv.get_draft_workflow(app_model, session=session)
        if draft_workflow is None:
            raise NotFoundError(description=f"draft workflow not found, id={app_model.id}")
        draft_var_srv = WorkflowDraftVariableService(session)
        draft_var_srv.prefill_conversation_variable_default_values(draft_workflow, user_id=current_user.id)
        return dump_response(
            WorkflowDraftVariableListResponse,
            draft_variable_list_response_source(
                _get_variable_list(app_model, CONVERSATION_VARIABLE_NODE_ID, current_user.id, session=session),
                session=session,
            ),
        )

    @console_ns.expect(console_ns.models[ConversationVariableUpdatePayload.__name__])
    @console_ns.doc("update_conversation_variables")
    @console_ns.doc(description="Update conversation variables for workflow draft")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Conversation variables updated successfully",
        console_ns.models[SimpleResultResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.APP_EDIT, PlainApp()))
    @with_current_user
    @get_app_model(mode=AppMode.ADVANCED_CHAT)
    @model_validate(ConversationVariableUpdatePayload)
    def post(self, req_data: ConversationVariableUpdatePayload, current_user: Account, app_model: App):
        workflow_service = WorkflowService()

        conversation_variables_list = [
            variable.model_dump(mode="json", exclude_unset=True) for variable in req_data.conversation_variables
        ]
        conversation_variables = [
            variable_factory.build_conversation_variable_from_mapping(obj) for obj in conversation_variables_list
        ]

        workflow_service.update_draft_workflow_conversation_variables(
            app_model=app_model,
            account=current_user,
            conversation_variables=conversation_variables,
            session=db.session(),
        )

        return {"result": "success"}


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
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    @with_session(write=False)
    def get(self, session: Session, current_user: Account, app_model: App):
        return dump_response(
            WorkflowDraftVariableListResponse,
            draft_variable_list_response_source(
                _get_variable_list(app_model, SYSTEM_VARIABLE_NODE_ID, current_user.id, session=session),
                session=session,
            ),
        )


@console_ns.route("/apps/<uuid:app_id>/workflows/draft/environment-variables")
class EnvironmentVariableCollectionApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc("get_environment_variables")
    @console_ns.doc(description="Get environment variables for workflow")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Environment variables retrieved successfully",
        console_ns.models[EnvironmentVariableListResponse.__name__],
    )
    @console_ns.response(404, "Draft workflow not found")
    @_api_prerequisite
    @rbac_permission_required(RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()))
    def get(self, _current_user: Account, app_model: App):
        """
        Get draft workflow
        """
        # fetch draft workflow by app_model
        workflow_service = WorkflowService()
        workflow = workflow_service.get_draft_workflow(app_model=app_model, session=db.session())
        if workflow is None:
            raise DraftWorkflowNotExist()

        env_vars = workflow.environment_variables
        env_vars_list = []
        for v in env_vars:
            env_vars_list.append(
                {
                    "id": v.id,
                    "type": "env",
                    "name": v.name,
                    "description": v.description,
                    "selector": v.selector,
                    "value_type": environment_variable_value_type(v),
                    "value": v.value,
                    # Do not track edited for env vars.
                    "edited": False,
                    "visible": True,
                    "editable": True,
                }
            )

        return {"items": env_vars_list}

    @console_ns.expect(console_ns.models[EnvironmentVariableUpdatePayload.__name__])
    @console_ns.doc("update_environment_variables")
    @console_ns.doc(description="Update environment variables for workflow draft")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        200,
        "Environment variables updated successfully",
        console_ns.models[SimpleResultResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.APP_EDIT, PlainApp()))
    @with_current_user
    @get_app_model(mode=[AppMode.ADVANCED_CHAT, AppMode.WORKFLOW])
    @model_validate(EnvironmentVariableUpdatePayload)
    def post(self, req_data: EnvironmentVariableUpdatePayload, current_user: Account, app_model: App):
        workflow_service = WorkflowService()

        environment_variables_list = [
            variable.model_dump(mode="json", exclude_unset=True) for variable in req_data.environment_variables
        ]
        environment_variables = [
            variable_factory.build_environment_variable_from_mapping(obj) for obj in environment_variables_list
        ]

        if req_data.patch:
            workflow_service.patch_draft_workflow_environment_variables(
                app_model=app_model,
                account=current_user,
                environment_variables=environment_variables,
                deleted_environment_variable_ids=req_data.deleted_environment_variable_ids,
                session=db.session(),
            )
        else:
            workflow_service.update_draft_workflow_environment_variables(
                app_model=app_model,
                account=current_user,
                environment_variables=environment_variables,
                session=db.session(),
            )

        return {"result": "success"}
