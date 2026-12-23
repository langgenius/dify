"""Sending an app's runs to a tracing service: which one, and on or off. A person enters its keys in Dify."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from http import HTTPStatus
from typing import Final

from flask_restx import Resource
from werkzeug.exceptions import BadRequest, Conflict, NotFound

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._app_settings import REGULAR_MODES
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._errors import TracingNotSetUp
from controllers.openapi._models import AppTracing, AppTracingPatch
from controllers.openapi.auth.requirements import EDITOR_ROLES, account_app_guards, roster_agent_guards
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.app_tracing_config_service import (
    AppTracingConfigAppNotFoundError,
    AppTracingConfigConflictError,
    AppTracingConfigInvalidConfigurationError,
    AppTracingConfigInvalidProviderError,
    AppTracingConfigNotFoundError,
    AppTracingConfigProcessingError,
    AppTracingConfigProviderUnavailableError,
)

_READ_EXAMPLE: Final = Example(title="Look at it", input={"app_id": "<app_id>"})
_WRITE_EXAMPLE: Final = Example(
    title="Send runs to a service whose keys are saved",
    input={"app_id": "<app_id>", "enabled": True, "tracing_provider": "langfuse"},
)


@contextmanager
def _tracing_errors() -> Generator[None]:
    try:
        yield
    except (ConsoleAppNotFoundError, AppTracingConfigAppNotFoundError) as error:
        raise NotFound("App not found") from error
    except (AppTracingConfigInvalidProviderError, AppTracingConfigProviderUnavailableError) as error:
        raise BadRequest(str(error)) from error
    except (
        AppTracingConfigNotFoundError,
        AppTracingConfigInvalidConfigurationError,
        AppTracingConfigProcessingError,
    ) as error:
        raise TracingNotSetUp() from error
    except AppTracingConfigConflictError as error:
        raise Conflict("The tracing settings changed meanwhile. Look at them and try again.") from error


def _tracing(ctx: RequestContext, app_id: str) -> AppTracing:
    with _tracing_errors():
        return AppTracing.model_validate(application_services().apps.console.get_trace(ctx, app_id))


def _set_tracing(ctx: RequestContext, app_id: str, change: AppTracingPatch) -> AppTracing:
    console = application_services().apps.console
    with _tracing_errors():
        previous = console.get_trace(ctx, app_id)
        settings = replace(previous, **change.model_dump(exclude_unset=True))
        console.set_trace(ctx, app_id, settings, previous=previous)
    return AppTracing.model_validate(settings)


@openapi_ns.route("/apps/<string:app_id>/tracing")
class AppTracingApi(Resource):
    @endpoint(
        context="workspace",
        op="describe.tracing",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Which tracing service an app's runs go to, and whether it is on (Agents: describe.tracing.agent)",
        examples=(_READ_EXAMPLE,),
        requirements=account_app_guards(
            RBACPermission.APP_VIEW_LAYOUT, scope=Scope.APPS_READ, roles=None, modes=REGULAR_MODES
        ),
        returns=(HTTPStatus.OK, AppTracing, "Tracing"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        return _tracing(ctx, app_id)

    @endpoint(
        context="workspace",
        op="set.tracing",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Turn an app's tracing on or off; only the fields passed change (Agents: set.tracing.agent)",
        examples=(_WRITE_EXAMPLE,),
        requirements=account_app_guards(
            RBACPermission.APP_TRACING_CONFIG, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=REGULAR_MODES
        ),
        body=AppTracingPatch,
        returns=(HTTPStatus.OK, AppTracing, "Tracing"),
    )
    def patch(self, ctx: RequestContext, app_id: str, *, body: AppTracingPatch):
        return _set_tracing(ctx, app_id, body)


@openapi_ns.route("/apps/<string:app_id>/tracing/agent")
class AgentTracingApi(Resource):
    @endpoint(
        context="workspace",
        op="describe.tracing.agent",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Which tracing service a standalone Agent's runs go to, and whether it is on",
        examples=(_READ_EXAMPLE,),
        requirements=roster_agent_guards(RBACPermission.AGENT_MONITOR, scope=Scope.APPS_READ, roles=None),
        returns=(HTTPStatus.OK, AppTracing, "Tracing"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        return _tracing(ctx, app_id)

    @endpoint(
        context="workspace",
        op="set.tracing.agent",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Turn a standalone Agent's tracing on or off; only the fields passed change",
        examples=(_WRITE_EXAMPLE,),
        requirements=roster_agent_guards(RBACPermission.AGENT_EDIT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES),
        body=AppTracingPatch,
        returns=(HTTPStatus.OK, AppTracing, "Tracing"),
    )
    def patch(self, ctx: RequestContext, app_id: str, *, body: AppTracingPatch):
        return _set_tracing(ctx, app_id, body)
