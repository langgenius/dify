import logging
from collections.abc import Callable
from functools import wraps

from flask import request
from flask_restx import Resource
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, InternalServerError, NotFound

from controllers.common.call_agent_publication import (
    CALL_AGENT_PUBLICATION_ERRORS,
    call_agent_publication_http_error,
    publication_request_context,
)
from controllers.common.controller_schemas import WorkflowUpdatePayload
from controllers.common.errors import InvalidArgumentError
from controllers.common.fields import GeneratedAppResponse, SimpleResultResponse
from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.common.session import with_session
from controllers.console import console_ns
from controllers.console.app.error import DraftWorkflowNotExist, DraftWorkflowNotSync
from controllers.console.app.workflow import (
    RESTORE_SOURCE_WORKFLOW_MUST_BE_PUBLISHED_MESSAGE,
    DefaultBlockConfigsResponse,
    WorkflowPaginationResponse,
    WorkflowPublishResponse,
    WorkflowResponse,
    WorkflowResponseSource,
    WorkflowRestoreResponse,
)
from controllers.console.snippets.payloads import (
    SnippetDraftNodeRunPayload,
    SnippetDraftRunPayload,
    SnippetDraftSyncPayload,
    SnippetIterationNodeRunPayload,
    SnippetLoopNodeRunPayload,
    SnippetPublishWorkflowPayload,
    SnippetWorkflowListQuery,
    SnippetWorkflowRunQuery,
)
from controllers.console.wraps import (
    RBACPermission,
    account_initialization_required,
    edit_permission_required,
    model_validate,
    rbac_permission_required,
    setup_required,
    with_current_user,
)
from core.app.entities.app_invoke_entities import InvokeFrom
from core.db.session_factory import session_factory
from extensions.ext_application_services import application_services
from fields.workflow_run_fields import (
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
    WorkflowRunPaginationResponse,
    node_execution_response_source,
    workflow_run_pagination_response_source,
    workflow_run_response_source,
)
from libs import helper
from libs.external_api import error_responses
from libs.helper import TimestampField
from libs.login import current_account_with_tenant, login_required
from models import Account
from models.model import AppMode
from models.snippet import CustomizedSnippet
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from services.agent_call_publication import CallAgentPublicationError
from services.app_task_service import AppTaskService
from services.errors.app import IsDraftWorkflowError, WorkflowHashNotEqualError, WorkflowNotFoundError
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.snippet_generate_service import SnippetGenerateService
from services.snippet_service import SnippetService

logger = logging.getLogger(__name__)

# Register Pydantic models with Swagger


def _snippet_service() -> SnippetService:
    return application_services().snippets


class SnippetWorkflowResponse(WorkflowResponse):
    input_fields: list[dict] = Field(default_factory=list)


class SnippetDraftConfigResponse(BaseModel):
    parallel_depth_limit: int


class SnippetWorkflowPaginationResponse(BaseModel):
    items: list[SnippetWorkflowResponse]
    page: int
    limit: int
    has_more: bool


register_schema_models(
    console_ns,
    SnippetDraftSyncPayload,
    SnippetDraftNodeRunPayload,
    SnippetDraftRunPayload,
    SnippetIterationNodeRunPayload,
    SnippetLoopNodeRunPayload,
    SnippetWorkflowListQuery,
    SnippetWorkflowRunQuery,
    WorkflowUpdatePayload,
    SnippetPublishWorkflowPayload,
)
register_response_schema_models(
    console_ns,
    DefaultBlockConfigsResponse,
    GeneratedAppResponse,
    SimpleResultResponse,
    SnippetDraftConfigResponse,
    SnippetWorkflowResponse,
    SnippetWorkflowPaginationResponse,
    WorkflowPublishResponse,
    WorkflowPaginationResponse,
    WorkflowRestoreResponse,
    WorkflowRunPaginationResponse,
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
)


class SnippetNotFoundError(Exception):
    """Snippet not found error."""

    pass


def get_snippet[**P, R](view_func: Callable[P, R]) -> Callable[P, R]:
    """Decorator to fetch and validate snippet access."""

    @wraps(view_func)
    def decorated_view(*args: P.args, **kwargs: P.kwargs) -> R:
        if not kwargs.get("snippet_id"):
            raise ValueError("missing snippet_id in path parameters")

        _, current_tenant_id = current_account_with_tenant()

        snippet_id = str(kwargs.get("snippet_id"))
        del kwargs["snippet_id"]

        snippet_service = _snippet_service()
        snippet = snippet_service.get_snippet_by_id(
            snippet_id=snippet_id,
            tenant_id=current_tenant_id,
        )

        if not snippet:
            raise NotFound("Snippet not found")

        kwargs["snippet"] = snippet

        return view_func(*args, **kwargs)

    return decorated_view


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft")
class SnippetDraftWorkflowApi(Resource):
    @error_responses(DraftWorkflowNotExist)
    @console_ns.doc("get_snippet_draft_workflow")
    @console_ns.response(
        200,
        "Draft workflow retrieved successfully",
        console_ns.models[SnippetWorkflowResponse.__name__],
    )
    @console_ns.response(404, "Snippet or draft workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_session(write=False)
    @get_snippet
    @edit_permission_required
    def get(self, session: Session, snippet: CustomizedSnippet):
        """Get draft workflow for snippet."""
        snippet_service = _snippet_service()
        workflow = snippet_service.get_draft_workflow(snippet=snippet)

        if not workflow:
            raise DraftWorkflowNotExist()

        workflow.conversation_variables = []
        response = SnippetWorkflowResponse.model_validate(
            WorkflowResponseSource(workflow, session=session), from_attributes=True
        ).model_dump(mode="json")
        response["graph"] = WorkflowAgentPublishService.project_draft_bindings_to_graph(
            session=session,
            draft_workflow=workflow,
        )
        response["input_fields"] = snippet.input_fields_list
        return response

    @error_responses(DraftWorkflowNotSync)
    @console_ns.doc("sync_snippet_draft_workflow")
    @console_ns.expect(console_ns.models.get(SnippetDraftSyncPayload.__name__))
    @console_ns.response(
        200,
        "Draft workflow synced successfully",
        console_ns.models[WorkflowRestoreResponse.__name__],
    )
    @console_ns.response(400, "Hash mismatch")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    @model_validate(SnippetDraftSyncPayload)
    def post(self, req_data: SnippetDraftSyncPayload, current_user: Account, snippet: CustomizedSnippet):
        """Sync draft workflow for snippet."""

        try:
            snippet_service = _snippet_service()
            workflow = snippet_service.sync_draft_workflow(
                snippet=snippet,
                graph=req_data.graph,
                unique_hash=req_data.hash,
                account=current_user,
                input_fields=req_data.input_fields,
            )
        except WorkflowHashNotEqualError as caught_error:
            raise DraftWorkflowNotSync() from caught_error
        except ValueError as e:
            raise InvalidArgumentError(str(e)) from e

        return {
            "result": "success",
            "hash": workflow.unique_hash,
            "updated_at": TimestampField().format(workflow.updated_at or workflow.created_at),
        }


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/config")
class SnippetDraftConfigApi(Resource):
    @console_ns.doc("get_snippet_draft_config")
    @console_ns.response(
        200,
        "Draft config retrieved successfully",
        console_ns.models[SnippetDraftConfigResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @edit_permission_required
    def get(self, snippet: CustomizedSnippet):
        """Get snippet draft workflow configuration limits."""
        return {
            "parallel_depth_limit": 3,
        }


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/publish")
class SnippetPublishedWorkflowApi(Resource):
    @console_ns.doc("get_snippet_published_workflow")
    @console_ns.response(
        200,
        "Published workflow retrieved successfully",
        console_ns.models[SnippetWorkflowResponse.__name__],
    )
    @console_ns.response(404, "Snippet not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_session(write=False)
    @get_snippet
    @edit_permission_required
    def get(self, session: Session, snippet: CustomizedSnippet):
        """Get published workflow for snippet."""
        if not snippet.is_published:
            return None

        snippet_service = _snippet_service()
        workflow = snippet_service.get_published_workflow(snippet=snippet)

        if not workflow:
            return None

        response = SnippetWorkflowResponse.model_validate(
            WorkflowResponseSource(workflow, session=session), from_attributes=True
        ).model_dump(mode="json")
        response["input_fields"] = snippet.input_fields_list
        return response

    @error_responses(*CALL_AGENT_PUBLICATION_ERRORS)
    @console_ns.doc("publish_snippet_workflow")
    @console_ns.expect(console_ns.models.get(SnippetPublishWorkflowPayload.__name__))
    @console_ns.response(200, "Workflow published successfully", console_ns.models[WorkflowPublishResponse.__name__])
    @console_ns.response(400, "No draft workflow found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @with_session
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    def post(self, session: Session, current_user: Account, snippet: CustomizedSnippet):
        """Publish snippet workflow."""
        snippet_service = _snippet_service()

        snippet = session.merge(snippet)
        # Rollback expires the snippet. Keep permission lookups from reopening the failed transaction.
        tenant_id, account_id = snippet.tenant_id, current_user.id
        try:
            workflow = snippet_service.publish_workflow(
                session=session,
                snippet=snippet,
                account=current_user,
            )
            workflow_created_at = TimestampField().format(workflow.created_at)
        except CallAgentPublicationError as exc:
            session.rollback()  # guard-ignore: no-new-controller-sqlalchemy -- release locks before RBAC HTTP checks
            context = publication_request_context(tenant_id=tenant_id, account_id=account_id)
            raise call_agent_publication_http_error(exc, context, inline_edit_allowed=True) from exc
        except ValueError as e:
            # This domain validation remains a 400 response, so it cannot escape to
            # the request-session decorator that normally owns rollback-on-error.
            session.rollback()  # guard-ignore: no-new-controller-sqlalchemy -- translated validation response
            raise InvalidArgumentError(str(e)) from e

        return {
            "result": "success",
            "created_at": workflow_created_at,
        }


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/default-workflow-block-configs")
class SnippetDefaultBlockConfigsApi(Resource):
    @console_ns.doc("get_snippet_default_block_configs")
    @console_ns.response(
        200,
        "Default block configs retrieved successfully",
        console_ns.models[DefaultBlockConfigsResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @edit_permission_required
    def get(self, snippet: CustomizedSnippet):
        """Get default block configurations for snippet workflow."""
        snippet_service = _snippet_service()
        return snippet_service.get_default_block_configs()


@console_ns.route("/snippets/<uuid:snippet_id>/workflows")
class SnippetPublishedAllWorkflowApi(Resource):
    @console_ns.doc(params=query_params_from_model(SnippetWorkflowListQuery))
    @console_ns.doc("get_all_snippet_published_workflows")
    @console_ns.doc(description="Get all published workflows for a snippet")
    @console_ns.doc(params={"snippet_id": "Snippet ID"})
    @console_ns.response(
        200,
        "Published workflows retrieved successfully",
        console_ns.models[SnippetWorkflowPaginationResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @with_session(write=False)
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    @model_validate(SnippetWorkflowListQuery)
    def get(
        self,
        req_data: SnippetWorkflowListQuery,
        session: Session,
        snippet: CustomizedSnippet,
    ):
        """Get all published workflow versions for snippet."""

        snippet_service = _snippet_service()
        workflows, has_more = snippet_service.get_all_published_workflows(
            session=session,
            snippet=snippet,
            page=req_data.page,
            limit=req_data.limit,
        )

        response = SnippetWorkflowPaginationResponse.model_validate(
            {
                "items": [WorkflowResponseSource(workflow, session=session) for workflow in workflows],
                "page": req_data.page,
                "limit": req_data.limit,
                "has_more": has_more,
            },
            from_attributes=True,
        ).model_dump(mode="json")
        for item in response["items"]:
            item["input_fields"] = snippet.input_fields_list
        return response


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/<string:workflow_id>/restore")
class SnippetDraftWorkflowRestoreApi(Resource):
    @console_ns.doc("restore_snippet_workflow_to_draft")
    @console_ns.doc(description="Restore a published snippet workflow version into the draft workflow")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "workflow_id": "Published workflow ID"})
    @console_ns.response(200, "Workflow restored successfully", console_ns.models[WorkflowRestoreResponse.__name__])
    @console_ns.response(400, "Source workflow must be published")
    @console_ns.response(404, "Workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    def post(self, current_user: Account, snippet: CustomizedSnippet, workflow_id: str):
        """Restore a published snippet workflow version into the draft workflow."""
        snippet_service = _snippet_service()

        try:
            workflow = snippet_service.restore_published_workflow_to_draft(
                snippet=snippet,
                workflow_id=workflow_id,
                account=current_user,
            )
        except IsDraftWorkflowError as exc:
            raise BadRequest(RESTORE_SOURCE_WORKFLOW_MUST_BE_PUBLISHED_MESSAGE) from exc
        except WorkflowNotFoundError as exc:
            raise NotFound(str(exc)) from exc
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

        return {
            "result": "success",
            "hash": workflow.unique_hash,
            "updated_at": TimestampField().format(workflow.updated_at or workflow.created_at),
        }


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/<string:workflow_id>")
class SnippetWorkflowByIdApi(Resource):
    @console_ns.doc("update_snippet_workflow_by_id")
    @console_ns.doc(description="Update published snippet workflow attributes")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "workflow_id": "Workflow ID"})
    @console_ns.expect(console_ns.models[WorkflowUpdatePayload.__name__])
    @console_ns.response(200, "Workflow updated successfully", console_ns.models[SnippetWorkflowResponse.__name__])
    @console_ns.response(400, "No valid fields to update")
    @console_ns.response(404, "Workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @with_session
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    @model_validate(WorkflowUpdatePayload)
    def patch(
        self,
        req_data: WorkflowUpdatePayload,
        session: Session,
        current_user: Account,
        snippet: CustomizedSnippet,
        workflow_id: str,
    ):
        """Update a published snippet workflow version's display metadata."""
        update_data = req_data.model_dump(exclude_unset=True)

        if not update_data:
            raise InvalidArgumentError("No valid fields to update")

        snippet_service = _snippet_service()
        workflow = snippet_service.update_workflow(
            session=session,
            snippet=snippet,
            workflow_id=workflow_id,
            account=current_user,
            data=update_data,
        )
        if not workflow:
            raise NotFound("Workflow not found")

        response = SnippetWorkflowResponse.model_validate(
            WorkflowResponseSource(workflow, session=session), from_attributes=True
        ).model_dump(mode="json")
        response["input_fields"] = snippet.input_fields_list
        return response

    @console_ns.doc("delete_snippet_workflow_by_id")
    @console_ns.doc(description="Delete a published snippet workflow version")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "workflow_id": "Workflow ID"})
    @console_ns.response(204, "Workflow deleted successfully")
    @console_ns.response(400, "Workflow is in use")
    @console_ns.response(404, "Workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @edit_permission_required
    @rbac_permission_required(RBACCheck(RBACPermission.SNIPPETS_CREATE_AND_MODIFY, Workspace()))
    def delete(self, snippet: CustomizedSnippet, workflow_id: str):
        """Delete a published snippet workflow version."""
        snippet_service = _snippet_service()
        with session_factory.get_session_maker().begin() as session:
            try:
                snippet_service.delete_workflow(
                    session=session,
                    snippet=snippet,
                    workflow_id=workflow_id,
                )
            except WorkflowInUseError as e:
                raise BadRequest(str(e)) from e
            except DraftWorkflowDeletionError as e:
                raise BadRequest(str(e)) from e
            except ValueError as e:
                raise NotFound(str(e)) from e

        return None, 204


@console_ns.route("/snippets/<uuid:snippet_id>/workflow-runs")
class SnippetWorkflowRunsApi(Resource):
    @console_ns.doc("list_snippet_workflow_runs")
    @console_ns.doc(params=query_params_from_model(SnippetWorkflowRunQuery))
    @console_ns.response(
        200,
        "Workflow runs retrieved successfully",
        console_ns.models[WorkflowRunPaginationResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @with_session(write=False)
    def get(self, session: Session, snippet: CustomizedSnippet):
        """List workflow runs for snippet."""
        query = SnippetWorkflowRunQuery.model_validate(
            {
                "last_id": request.args.get("last_id"),
                "limit": request.args.get("limit", type=int, default=20),
            }
        )
        args = {
            "last_id": query.last_id,
            "limit": query.limit,
        }

        snippet_service = _snippet_service()
        result = snippet_service.get_snippet_workflow_runs(snippet=snippet, args=args)

        return WorkflowRunPaginationResponse.model_validate(
            workflow_run_pagination_response_source(result, session=session), from_attributes=True
        ).model_dump(mode="json")


@console_ns.route("/snippets/<uuid:snippet_id>/workflow-runs/<uuid:run_id>")
class SnippetWorkflowRunDetailApi(Resource):
    @console_ns.doc("get_snippet_workflow_run_detail")
    @console_ns.response(
        200,
        "Workflow run detail retrieved successfully",
        console_ns.models[WorkflowRunDetailResponse.__name__],
    )
    @console_ns.response(404, "Workflow run not found")
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @with_session(write=False)
    def get(self, session: Session, snippet: CustomizedSnippet, run_id):
        """Get workflow run detail for snippet."""
        run_id = str(run_id)

        snippet_service = _snippet_service()
        workflow_run = snippet_service.get_snippet_workflow_run(snippet=snippet, run_id=run_id)

        if not workflow_run:
            raise NotFound("Workflow run not found")

        return WorkflowRunDetailResponse.model_validate(
            workflow_run_response_source(workflow_run, session=session), from_attributes=True
        ).model_dump(mode="json")


@console_ns.route("/snippets/<uuid:snippet_id>/workflow-runs/<uuid:run_id>/node-executions")
class SnippetWorkflowRunNodeExecutionsApi(Resource):
    @console_ns.doc("list_snippet_workflow_run_node_executions")
    @console_ns.response(
        200,
        "Node executions retrieved successfully",
        console_ns.models[WorkflowRunNodeExecutionListResponse.__name__],
    )
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    def get(self, snippet: CustomizedSnippet, run_id):
        """List node executions for a workflow run."""
        run_id = str(run_id)

        snippet_service = _snippet_service()
        node_executions = snippet_service.get_snippet_workflow_run_node_executions(
            snippet=snippet,
            run_id=run_id,
        )

        return WorkflowRunNodeExecutionListResponse.model_validate(
            {"data": node_executions}, from_attributes=True
        ).model_dump(mode="json")


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/run")
class SnippetDraftNodeRunApi(Resource):
    @console_ns.doc("run_snippet_draft_node")
    @console_ns.doc(description="Run a single node in snippet draft workflow (single-step debugging)")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "node_id": "Node ID"})
    @console_ns.expect(console_ns.models.get(SnippetDraftNodeRunPayload.__name__))
    @console_ns.response(
        200, "Node run completed successfully", console_ns.models[WorkflowRunNodeExecutionResponse.__name__]
    )
    @console_ns.response(404, "Snippet or draft workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @model_validate(SnippetDraftNodeRunPayload)
    def post(
        self,
        req_data: SnippetDraftNodeRunPayload,
        current_user: Account,
        snippet: CustomizedSnippet,
        node_id: str,
    ):
        """
        Run a single node in snippet draft workflow.

        Executes a specific node with provided inputs for single-step debugging.
        Returns the node execution result including status, outputs, and timing.
        """

        user_inputs = req_data.inputs

        # Get draft workflow for file parsing
        snippet_service = _snippet_service()
        draft_workflow = snippet_service.get_draft_workflow(snippet=snippet)
        if not draft_workflow:
            raise NotFound("Draft workflow not found")

        files = SnippetGenerateService.parse_files(draft_workflow, req_data.files)

        workflow_node_execution = application_services().snippet_generation.run_draft_node(
            snippet=snippet,
            node_id=node_id,
            user_inputs=user_inputs,
            account=current_user,
            query=req_data.query,
            files=files,
        )

        with session_factory.create_session() as session:
            return WorkflowRunNodeExecutionResponse.model_validate(
                node_execution_response_source(workflow_node_execution, session=session), from_attributes=True
            ).model_dump(mode="json")


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/nodes/<string:node_id>/last-run")
class SnippetDraftNodeLastRunApi(Resource):
    @console_ns.doc("get_snippet_draft_node_last_run")
    @console_ns.doc(description="Get last run result for a node in snippet draft workflow")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "node_id": "Node ID"})
    @console_ns.response(
        200, "Node last run retrieved successfully", console_ns.models[WorkflowRunNodeExecutionResponse.__name__]
    )
    @console_ns.response(404, "Snippet, draft workflow, or node last run not found")
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    def get(self, snippet: CustomizedSnippet, node_id: str):
        """
        Get the last run result for a specific node in snippet draft workflow.

        Returns the most recent execution record for the given node,
        including status, inputs, outputs, and timing information.
        """
        snippet_service = _snippet_service()
        draft_workflow = snippet_service.get_draft_workflow(snippet=snippet)
        if not draft_workflow:
            raise NotFound("Draft workflow not found")

        node_exec = snippet_service.get_snippet_node_last_run(
            snippet=snippet,
            workflow=draft_workflow,
            node_id=node_id,
        )
        if node_exec is None:
            raise NotFound("Node last run not found")

        with session_factory.create_session() as session:
            return WorkflowRunNodeExecutionResponse.model_validate(
                node_execution_response_source(node_exec, session=session), from_attributes=True
            ).model_dump(mode="json")


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/iteration/nodes/<string:node_id>/run")
class SnippetDraftRunIterationNodeApi(Resource):
    @console_ns.doc("run_snippet_draft_iteration_node")
    @console_ns.doc(description="Run draft workflow iteration node for snippet")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "node_id": "Node ID"})
    @console_ns.expect(console_ns.models.get(SnippetIterationNodeRunPayload.__name__))
    @console_ns.response(
        200,
        "Iteration node run started successfully (SSE stream)",
        console_ns.models[GeneratedAppResponse.__name__],
    )
    @console_ns.response(404, "Snippet or draft workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @model_validate(SnippetIterationNodeRunPayload)
    def post(
        self,
        req_data: SnippetIterationNodeRunPayload,
        current_user: Account,
        snippet: CustomizedSnippet,
        node_id: str,
    ):
        """
        Run a draft workflow iteration node for snippet.

        Iteration nodes execute their internal sub-graph multiple times over an input list.
        Returns an SSE event stream with iteration progress and results.
        """
        args = req_data.model_dump(exclude_none=True)

        try:
            response = application_services().snippet_generation.generate_single_iteration(
                snippet=snippet,
                user=current_user,
                node_id=node_id,
                args=args,
                streaming=True,
            )

            return helper.compact_generate_response(response)
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/loop/nodes/<string:node_id>/run")
class SnippetDraftRunLoopNodeApi(Resource):
    @console_ns.doc("run_snippet_draft_loop_node")
    @console_ns.doc(description="Run draft workflow loop node for snippet")
    @console_ns.doc(params={"snippet_id": "Snippet ID", "node_id": "Node ID"})
    @console_ns.expect(console_ns.models.get(SnippetLoopNodeRunPayload.__name__))
    @console_ns.response(
        200,
        "Loop node run started successfully (SSE stream)",
        console_ns.models[GeneratedAppResponse.__name__],
    )
    @console_ns.response(404, "Snippet or draft workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @model_validate(SnippetLoopNodeRunPayload)
    def post(
        self,
        req_data: SnippetLoopNodeRunPayload,
        current_user: Account,
        snippet: CustomizedSnippet,
        node_id: str,
    ):
        """
        Run a draft workflow loop node for snippet.

        Loop nodes execute their internal sub-graph repeatedly until a condition is met.
        Returns an SSE event stream with loop progress and results.
        """

        try:
            response = application_services().snippet_generation.generate_single_loop(
                snippet=snippet,
                user=current_user,
                node_id=node_id,
                args=req_data,
                streaming=True,
            )

            return helper.compact_generate_response(response)
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route("/snippets/<uuid:snippet_id>/workflows/draft/run")
class SnippetDraftWorkflowRunApi(Resource):
    @console_ns.doc("run_snippet_draft_workflow")
    @console_ns.expect(console_ns.models.get(SnippetDraftRunPayload.__name__))
    @console_ns.response(
        200,
        "Draft workflow run started successfully (SSE stream)",
        console_ns.models[GeneratedAppResponse.__name__],
    )
    @console_ns.response(404, "Snippet or draft workflow not found")
    @setup_required
    @login_required
    @account_initialization_required
    @with_current_user
    @get_snippet
    @edit_permission_required
    @model_validate(SnippetDraftRunPayload)
    def post(self, req_data: SnippetDraftRunPayload, current_user: Account, snippet: CustomizedSnippet):
        """
        Run draft workflow for snippet.

        Executes the snippet's draft workflow with the provided inputs
        and returns an SSE event stream with execution progress and results.
        """
        args = req_data.model_dump(exclude_none=True)

        try:
            response = application_services().snippet_generation.generate(
                snippet=snippet,
                user=current_user,
                args=args,
                invoke_from=InvokeFrom.DEBUGGER,
                streaming=True,
            )

            return helper.compact_generate_response(response)
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route("/snippets/<uuid:snippet_id>/workflow-runs/tasks/<string:task_id>/stop")
class SnippetWorkflowTaskStopApi(Resource):
    @console_ns.doc("stop_snippet_workflow_task")
    @console_ns.response(200, "Task stopped successfully", console_ns.models[SimpleResultResponse.__name__])
    @console_ns.response(404, "Snippet not found")
    @setup_required
    @login_required
    @account_initialization_required
    @get_snippet
    @edit_permission_required
    def post(self, snippet: CustomizedSnippet, task_id: str):
        """Stop a running or paused task belonging to this snippet."""
        AppTaskService.stop_workflow_task(
            tenant_id=snippet.tenant_id,
            app_id=snippet.id,
            task_id=task_id,
            app_mode=AppMode.WORKFLOW,
            owner=None,
        )

        return {"result": "success"}
