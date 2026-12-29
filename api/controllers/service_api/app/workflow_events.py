"""
Service API workflow resume event stream endpoints.
"""

import json
from collections.abc import Generator

from dify_app_proto.routing.v1 import routing_pb2 as routing
from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, Field
from werkzeug.exceptions import NotFound

from controllers.common.fields import EventStreamResponse
from controllers.common.schema import query_params_from_model, register_response_schema_model, register_schema_models
from controllers.service_api import service_api_ns
from controllers.service_api.app.error import NotWorkflowAppError
from controllers.service_api.schema import event_stream_response
from controllers.service_api.wraps import FetchUserArg, WhereisUserArg, validate_app_token
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
from core.app.apps.message_generator import MessageGenerator
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.task_entities import StreamEvent
from core.app.router.local import LocalRouter
from core.db.session_factory import session_factory
from core.workflow.human_input_policy import HumanInputSurface
from enums.creator import CreatorUserRole
from libs.external_api import error_responses
from models.model import App, AppMode, EndUser
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.workflow_event_snapshot_service import build_workflow_event_stream


class WorkflowEventsQuery(BaseModel):
    user: str = Field(
        ...,
        description="End-user identifier that originally triggered the run. Must match the creator of the run.",
    )
    include_state_snapshot: bool = Field(
        default=False,
        description=(
            "When `true`, replay from the persisted state snapshot to include a status summary of already-executed "
            "nodes before streaming new events."
        ),
    )
    continue_on_pause: bool = Field(
        default=False,
        description=(
            "Set to `true` to keep the stream open across multiple `workflow_paused` events, which is useful when "
            "the workflow has more than one Human Input node in sequence. By default, the stream closes after the "
            "first pause."
        ),
    )


register_schema_models(service_api_ns, WorkflowEventsQuery)
register_response_schema_model(service_api_ns, EventStreamResponse)


@service_api_ns.route("/workflow/<string:workflow_run_id>/events")
class WorkflowEventsApi(Resource):
    """Service API for getting workflow execution events after resume."""

    @error_responses(NotWorkflowAppError)
    @service_api_ns.doc(
        summary="Stream Workflow Events",
        description=(
            "Resume the Server-Sent Events stream for a workflow run after a pause or a dropped SSE "
            "connection. For runs that have already finished, the stream emits a single "
            "`workflow_finished` event and closes."
        ),
        tags=["Chatflows", "Workflows"],
        responses={
            200: (
                "Server-Sent Events stream. Each event is delivered as `data: {JSON}\\n\\n`. Event payloads "
                "follow the same schemas as the original streaming response."
            ),
            400: "`not_workflow_app` : Please check if your app mode matches the right API route.",
            404: "`not_found` : Workflow run not found.",
        },
    )
    @event_stream_response(service_api_ns)
    @service_api_ns.doc("get_workflow_events")
    @service_api_ns.doc(description="Get workflow execution events stream after resume")
    @service_api_ns.doc(params={"workflow_run_id": "Workflow run ID returned by the original workflow run request."})
    @service_api_ns.doc(params=query_params_from_model(WorkflowEventsQuery))
    @service_api_ns.doc(
        responses={
            200: "SSE event stream",
            401: "Unauthorized - invalid API token",
            404: "Workflow run not found",
        }
    )
    @service_api_ns.response(200, "SSE event stream", service_api_ns.models[EventStreamResponse.__name__])
    @validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.QUERY, required=True))
    def get(self, app_model: App, end_user: EndUser, workflow_run_id: str):
        app_mode = AppMode.value_of(app_model.mode)
        if app_mode not in {AppMode.WORKFLOW, AppMode.ADVANCED_CHAT}:
            raise NotWorkflowAppError()

        session_maker = session_factory.get_session_maker()
        repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker)
        workflow_run = repo.get_workflow_run_by_id_and_tenant_id(
            tenant_id=app_model.tenant_id,
            run_id=workflow_run_id,
        )

        if workflow_run is None:
            raise NotFound("Workflow run not found")

        if workflow_run.app_id != app_model.id:
            raise NotFound("Workflow run not found")

        if workflow_run.created_by_role != CreatorUserRole.END_USER:
            raise NotFound("Workflow run not found")

        if workflow_run.created_by != end_user.id:
            raise NotFound("Workflow run not found")

        workflow_run_entity = workflow_run
        resolved = (
            LocalRouter(session_factory=session_maker).resolve_run(
                routing.ResolveRunRequest(
                    tenant_id=app_model.tenant_id,
                    app_id=app_model.id,
                    run_id=workflow_run.id,
                    task_id=workflow_run.task_id or "",
                )
            )
            if app_mode == AppMode.WORKFLOW
            else routing.ResolveRunResponse(found=False)
        )
        standalone = resolved.found and resolved.route.backend == routing.BACKEND_KIND_STANDALONE

        if workflow_run_entity.finished_at is not None:
            response = WorkflowResponseConverter.workflow_run_result_to_finish_response(
                task_id=(workflow_run_entity.task_id or workflow_run_entity.id)
                if standalone
                else workflow_run_entity.id,
                workflow_run=workflow_run_entity,
                creator_user=end_user,
            )

            payload = response.model_dump(mode="json")
            payload["event"] = response.event.value

            def _generate_finished_events() -> Generator[str]:
                yield f"data: {json.dumps(payload)}\n\n"

            event_generator = _generate_finished_events
        else:
            msg_generator = MessageGenerator()
            generator: type[BaseAppGenerator]
            if app_mode == AppMode.ADVANCED_CHAT:
                generator = AdvancedChatAppGenerator
            elif app_mode == AppMode.WORKFLOW:
                generator = WorkflowAppGenerator
            else:
                raise NotWorkflowAppError()

            include_state_snapshot = request.args.get("include_state_snapshot", "false").lower() == "true"
            continue_on_pause = request.args.get("continue_on_pause", "false").lower() == "true"
            terminal_events: list[StreamEvent] | None = [] if continue_on_pause else None

            def _generate_stream_events():
                # Standalone streams live on the owning runner, including for clients omitting the snapshot flag.
                if standalone or include_state_snapshot:
                    return generator.convert_to_event_stream(
                        build_workflow_event_stream(
                            app_mode=app_mode,
                            workflow_run=workflow_run_entity,
                            tenant_id=app_model.tenant_id,
                            app_id=app_model.id,
                            session_maker=session_maker,
                            human_input_surface=HumanInputSurface.SERVICE_API,
                            close_on_pause=not continue_on_pause,
                        )
                    )
                return generator.convert_to_event_stream(
                    msg_generator.retrieve_events(
                        app_mode,
                        workflow_run_entity.id,
                        terminal_events=terminal_events,
                    ),
                )

            event_generator = _generate_stream_events

        return Response(
            event_generator(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )
