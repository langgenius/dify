"""Console routes for the apps that read an Agent Knowledge Base."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KnowledgeFSAccessDeniedHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSSpaceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.app_bindings.errors import AppBindingRequestInvalidError

# Shared with the app binding records and the agent roster, which answer with the same shapes.
from services.knowledge_fs.product_dto import KnowledgeFSAppBindingListResponse, KnowledgeFSAppBindingResponse
from services.knowledge_fs.retrieval_contracts import KnowledgeFSAppBindingPayload

register_schema_models(console_ns, KnowledgeFSAppBindingPayload)
register_response_schema_models(console_ns, KnowledgeFSAppBindingListResponse, KnowledgeFSAppBindingResponse)


@contextmanager
def _binding_errors() -> Generator[None]:
    try:
        with knowledge_fs_space_call_errors():
            yield
    except AppBindingRequestInvalidError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/app-bindings")
class KnowledgeFSSpaceAppBindingsApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base app bindings",
        console_ns.models[KnowledgeFSAppBindingListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _binding_errors():
            bindings = application_services().knowledge_fs.app_bindings.list_bindings(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
            )
        return dump_response(KnowledgeFSAppBindingListResponse, {"data": bindings})

    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSAppBindingPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base app binding enabled",
        console_ns.models[KnowledgeFSAppBindingResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSAppBindingPayload)
    def put(self, payload: KnowledgeFSAppBindingPayload, request_context: RequestContext, control_space_id: str):
        with _binding_errors():
            binding = application_services().knowledge_fs.app_bindings.enable(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
                app_id=payload.app_id,
                caller_kind=payload.caller_kind,
            )
        return dump_response(KnowledgeFSAppBindingResponse, binding)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/app-bindings/<string:caller_kind>/<string:app_id>")
class KnowledgeFSSpaceAppBindingApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.response(HTTPStatus.NO_CONTENT, "Agent Knowledge Base app binding revoked")
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, caller_kind: str, app_id: str):
        try:
            kind = KnowledgeFSAppSpaceJoinType(caller_kind)
        except ValueError as error:
            raise KnowledgeFSInvalidRequestHTTPError() from error
        with _binding_errors():
            application_services().knowledge_fs.app_bindings.revoke(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
                app_id=app_id,
                caller_kind=kind,
            )
        return "", HTTPStatus.NO_CONTENT
