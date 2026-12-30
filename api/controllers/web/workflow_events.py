"""
Web App Workflow Resume APIs.
"""

import json
from collections.abc import Generator

from flask import Response, request

from controllers.common.errors import InvalidArgumentError, NotFoundError
from controllers.common.fields import EventStreamResponse
from controllers.common.schema import register_response_schema_model
from controllers.web import api, web_ns
from controllers.web.wraps import WebApiResource
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.common.workflow_response_converter import WorkflowResponseConverter
from core.app.apps.message_generator import MessageGenerator
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.db.session_factory import session_factory
from core.workflow.human_input_policy import HumanInputSurface
from enums.creator import CreatorUserRole
from libs.external_api import error_responses
from models.model import App, AppMode, EndUser
from repositories.conversation_access import may_read_conversation_run, original_run_creator
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.workflow_event_snapshot_service import build_workflow_event_stream, is_standalone_run

register_response_schema_model(web_ns, EventStreamResponse)


class WorkflowEventsApi(WebApiResource):
    """API for getting workflow execution events after resume."""

    @error_responses(InvalidArgumentError)
    @web_ns.response(200, "SSE event stream", web_ns.models[EventStreamResponse.__name__])
    def get(self, app_model: App, end_user: EndUser, task_id: str):
        """
        Get workflow execution events stream after resume.

        GET /api/workflow/<task_id>/events

        Returns Server-Sent Events stream.

        Requires a run owned by the current app and end user. Pending V1 forms
        expose only Web App recipient tokens; invalid ownership returns 404.
        """
        workflow_run_id = task_id
        session_maker = session_factory.get_session_maker()
        repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker)
        workflow_run = repo.get_workflow_run_by_id_and_tenant_id(
            tenant_id=app_model.tenant_id,
            run_id=workflow_run_id,
        )

        if workflow_run is None:
            raise NotFoundError(f"WorkflowRun not found, id={workflow_run_id}")

        if workflow_run.app_id != app_model.id:
            raise NotFoundError(f"WorkflowRun not found, id={workflow_run_id}")

        if workflow_run.created_by_role != CreatorUserRole.END_USER:
            raise NotFoundError(f"WorkflowRun not created by end user, id={workflow_run_id}")

        with session_maker() as access_session:
            allowed = may_read_conversation_run(
                access_session,
                app_id=app_model.id,
                user=end_user,
                run_id=workflow_run.id,
                original_end_user_id=workflow_run.created_by,
            )
            creator = original_run_creator(
                access_session, tenant_id=app_model.tenant_id, app_id=app_model.id, end_user_id=workflow_run.created_by
            )
        if not allowed:
            raise NotFoundError(f"WorkflowRun not owned by the current end user, id={workflow_run_id}")

        standalone = is_standalone_run(workflow_run, session_maker)
        if workflow_run.finished_at is not None:
            response = WorkflowResponseConverter.workflow_run_result_to_finish_response(
                task_id=(workflow_run.task_id or workflow_run.id) if standalone else workflow_run.id,
                workflow_run=workflow_run,
                creator_user=creator,
            )

            payload = response.to_ignore_detail_dict()
            payload["event"] = response.event.value

            def _generate_finished_events() -> Generator[str]:
                yield f"data: {json.dumps(payload)}\n\n"

            event_generator = _generate_finished_events
        else:
            app_mode = AppMode.value_of(app_model.mode)
            msg_generator = MessageGenerator()
            generator: type[BaseAppGenerator]
            match app_mode:
                case AppMode.ADVANCED_CHAT:
                    generator = AdvancedChatAppGenerator
                case AppMode.WORKFLOW:
                    generator = WorkflowAppGenerator
                case _:
                    raise InvalidArgumentError(f"cannot subscribe to workflow run, workflow_run_id={workflow_run.id}")

            include_state_snapshot = request.args.get("include_state_snapshot", "false").lower() == "true"
            continue_on_pause = request.args.get("continue_on_pause", "false").lower() == "true"

            def _generate_stream_events():
                if standalone or include_state_snapshot:
                    return generator.convert_to_event_stream(
                        build_workflow_event_stream(
                            app_mode=app_mode,
                            workflow_run=workflow_run,
                            tenant_id=app_model.tenant_id,
                            app_id=app_model.id,
                            session_maker=session_maker,
                            human_input_surface=HumanInputSurface.WEB_APP,
                            close_on_pause=not continue_on_pause,
                        )
                    )
                return generator.convert_to_event_stream(
                    msg_generator.retrieve_events(app_mode, workflow_run.id),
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


# Register the APIs
api.add_resource(WorkflowEventsApi, "/workflow/<string:task_id>/events")
