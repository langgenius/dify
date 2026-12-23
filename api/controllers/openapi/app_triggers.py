"""What starts a workflow app by itself: its published triggers, on or off, and the address of a webhook step."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus
from typing import Final

from flask_restx import Resource
from werkzeug.exceptions import NotFound

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._errors import AppTriggerNotFound, WebhookNotFound, require_uuid
from controllers.openapi._models import AppTriggerListResponse, AppTriggerPatch, AppTriggerRow, AppWebhookResponse
from controllers.openapi.auth.requirements import EDITOR_ROLES, account_app_guards
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from models.model import AppMode
from models.utils.trigger_endpoint import generate_webhook_trigger_endpoint
from services.app.console_service import ConsoleAppNotFoundError
from services.trigger.app_trigger_store import AppTriggerNotFoundError, WebhookTriggerNotFoundError

_READ_GUARDS: Final = account_app_guards(
    RBACPermission.APP_VIEW_LAYOUT, scope=Scope.APPS_READ, roles=None, modes=(AppMode.WORKFLOW,)
)
_WRITE_GUARDS: Final = account_app_guards(
    RBACPermission.APP_EDIT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=(AppMode.WORKFLOW,)
)


@contextmanager
def _trigger_errors() -> Generator[None]:
    try:
        yield
    except ConsoleAppNotFoundError as error:
        raise NotFound("App not found") from error
    except AppTriggerNotFoundError as error:
        raise AppTriggerNotFound() from error
    except WebhookTriggerNotFoundError as error:
        raise WebhookNotFound() from error


@openapi_ns.route("/apps/<string:app_id>/triggers")
class AppTriggersApi(Resource):
    @endpoint(
        context="workspace",
        op="get.console_app.trigger",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="A workflow app's published triggers, and whether each is on",
        examples=(Example(title="List the triggers", input={"app_id": "<app_id>"}),),
        requirements=_READ_GUARDS,
        returns=(HTTPStatus.OK, AppTriggerListResponse, "Triggers"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        with _trigger_errors():
            triggers = application_services().apps.triggers.list_triggers(ctx, app_id)
        return AppTriggerListResponse(data=[AppTriggerRow.model_validate(trigger) for trigger in triggers])


@openapi_ns.route("/apps/<string:app_id>/triggers/<string:trigger_id>")
class AppTriggerApi(Resource):
    @endpoint(
        context="workspace",
        op="set.console_app.trigger",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Turn one published trigger of a workflow app on or off",
        examples=(
            Example(title="Stop it", input={"app_id": "<app_id>", "trigger_id": "<trigger_id>", "enabled": False}),
        ),
        requirements=_WRITE_GUARDS,
        body=AppTriggerPatch,
        returns=(HTTPStatus.OK, AppTriggerRow, "Trigger"),
    )
    def patch(self, ctx: RequestContext, app_id: str, trigger_id: str, *, body: AppTriggerPatch):
        trigger_id = require_uuid(trigger_id, not_found=AppTriggerNotFound)
        with _trigger_errors():
            trigger = application_services().apps.triggers.set_enabled(ctx, app_id, trigger_id, enabled=body.enabled)
        return AppTriggerRow.model_validate(trigger)


@openapi_ns.route("/apps/<string:app_id>/webhooks/<string:node_id>")
class AppWebhookApi(Resource):
    @endpoint(
        context="workspace",
        op="describe.console_app.webhook",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="The address of a webhook step; whoever has it can start the app",
        examples=(Example(title="Get the address", input={"app_id": "<app_id>", "node_id": "<step id>"}),),
        requirements=_READ_GUARDS,
        returns=(HTTPStatus.OK, AppWebhookResponse, "Webhook"),
    )
    def get(self, ctx: RequestContext, app_id: str, node_id: str):
        with _trigger_errors():
            webhook = application_services().apps.triggers.get_webhook(ctx, app_id, node_id)
        return AppWebhookResponse(
            node_id=webhook.node_id,
            url=generate_webhook_trigger_endpoint(webhook.webhook_id),
            test_url=generate_webhook_trigger_endpoint(webhook.webhook_id, debug=True),
        )
