"""Who may open an app's web app (Enterprise). The service decides whether the member may read or change it."""

from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, Field
from werkzeug.exceptions import Forbidden

from controllers.common.fields import SimpleResultResponse
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import (
    AppNotFoundError,
    WebAppAccessUnavailableHTTPError,
    WebAppPublicAccessDisabledHTTPError,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate, only_edition_enterprise
from enums import WebAppAccessMode
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.app.run_access import AppTarget
from services.app.webapp_access_settings import (
    PublicWebAppAccessDisabledError,
    WebAppAccessChange,
    WebAppAccessSettingsRefusedError,
)
from services.webapp_access_query_service import WebAppAccessUnavailableError


class WebAppAccessUpdatePayload(BaseModel):
    access_mode: WebAppAccessMode
    group_ids: list[str] = Field(default_factory=list, description="Groups let in when access_mode is private")
    member_ids: list[str] = Field(default_factory=list, description="Members let in when access_mode is private")


class WebAppAllowedGroupResponse(ResponseModel):
    id: str
    name: str
    size: int


class WebAppAllowedMemberResponse(ResponseModel):
    id: str
    name: str
    email: str
    avatar: str


class WebAppAllowedSubjectsResponse(ResponseModel):
    groups: list[WebAppAllowedGroupResponse]
    members: list[WebAppAllowedMemberResponse]


register_schema_models(console_ns, WebAppAccessUpdatePayload)
register_response_schema_models(console_ns, SimpleResultResponse, WebAppAllowedSubjectsResponse)


@console_ns.route("/apps/<uuid:app_id>/webapp-access")
class AppWebAppAccessApi(Resource):
    @error_responses(AppNotFoundError, WebAppPublicAccessDisabledHTTPError, WebAppAccessUnavailableHTTPError)
    @console_ns.doc("update_app_webapp_access")
    @console_ns.doc(description="Set who may open an app's web app")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[WebAppAccessUpdatePayload.__name__])
    @console_ns.response(200, "Web app access updated", console_ns.models[SimpleResultResponse.__name__])
    @only_edition_enterprise
    @console_account_admission(require_browser_session=True)
    @model_validate(WebAppAccessUpdatePayload)
    def put(self, req_data: WebAppAccessUpdatePayload, request_context: RequestContext, app_id: UUID):
        change = WebAppAccessChange(
            mode=req_data.access_mode, group_ids=req_data.group_ids, member_ids=req_data.member_ids
        )
        try:
            application_services().apps.webapp_access_settings.update(
                request_context.account_id, _target(request_context, app_id), change
            )
        except ConsoleAppNotFoundError as error:
            raise AppNotFoundError() from error
        except WebAppAccessSettingsRefusedError as error:
            raise Forbidden() from error
        except PublicWebAppAccessDisabledError as error:
            raise WebAppPublicAccessDisabledHTTPError() from error
        except WebAppAccessUnavailableError as error:
            raise WebAppAccessUnavailableHTTPError() from error
        return SimpleResultResponse(result="success").model_dump(mode="json")


@console_ns.route("/apps/<uuid:app_id>/webapp-access/subjects")
class AppWebAppAccessSubjectsApi(Resource):
    @error_responses(AppNotFoundError, WebAppAccessUnavailableHTTPError)
    @console_ns.doc("get_app_webapp_access_subjects")
    @console_ns.doc(description="List the groups and members a private web app lets in")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(200, "Allowed groups and members", console_ns.models[WebAppAllowedSubjectsResponse.__name__])
    @only_edition_enterprise
    @console_account_admission(require_browser_session=True)
    def get(self, request_context: RequestContext, app_id: UUID):
        try:
            subjects = application_services().apps.webapp_access_settings.get_allowed_subjects(
                request_context.account_id, _target(request_context, app_id)
            )
        except ConsoleAppNotFoundError as error:
            raise AppNotFoundError() from error
        except WebAppAccessSettingsRefusedError as error:
            raise Forbidden() from error
        except WebAppAccessUnavailableError as error:
            raise WebAppAccessUnavailableHTTPError() from error
        return dump_response(WebAppAllowedSubjectsResponse, subjects)


def _target(context: RequestContext, app_id: UUID) -> AppTarget:
    return AppTarget(workspace_id=context.active_workspace_id, app_id=str(app_id))
