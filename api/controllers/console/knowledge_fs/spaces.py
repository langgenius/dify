"""Console routes of the Agent Knowledge Bases of a workspace: list, create, read, edit, delete, tags."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource
from pydantic import ValidationError

from controllers.common.rbac import RBACCheck, Workspace
from controllers.common.schema import (
    query_params_from_model,
    query_params_from_request,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSAccessDeniedHTTPError,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    KnowledgeFSSpaceNotFoundHTTPError,
    KnowledgeFSSpaceTagsInvalidHTTPError,
    KnowledgeFSUpstreamUnavailableHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from controllers.console.wraps import RBACPermission, cloud_edition_billing_rate_limit_check
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the dataset upgrade and the control-plane services, which build or answer with them too.
from services.knowledge_fs.product_dto import (
    KnowledgeFSSpaceCreatePayload,
    KnowledgeFSSpaceCreateResponse,
    KnowledgeFSSpaceDetailResponse,
    KnowledgeFSSpaceListQuery,
    KnowledgeFSSpaceListResponse,
    KnowledgeFSSpaceTagListResponse,
    KnowledgeFSSpaceTagsReplacePayload,
    KnowledgeFSSpaceUpdatePayload,
    space_creation,
)
from services.knowledge_fs.spaces.contracts import (
    SpaceFilter,
    SpaceUpdate,
)
from services.knowledge_fs.spaces.errors import (
    SpaceIntentConflictError,
    SpaceMetadataRevisionConflictError,
    SpaceRequestInvalidError,
    SpaceTagsInvalidError,
)

register_schema_models(
    console_ns,
    KnowledgeFSSpaceCreatePayload,
    KnowledgeFSSpaceListQuery,
    KnowledgeFSSpaceTagsReplacePayload,
    KnowledgeFSSpaceUpdatePayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSSpaceCreateResponse,
    KnowledgeFSSpaceDetailResponse,
    KnowledgeFSSpaceListResponse,
    KnowledgeFSSpaceTagListResponse,
)

_SPACE_CREATORS = frozenset(
    {
        TenantAccountRole.OWNER,
        TenantAccountRole.ADMIN,
        TenantAccountRole.EDITOR,
        TenantAccountRole.DATASET_OPERATOR,
    }
)


@contextmanager
def _spaces_errors() -> Generator[None]:
    """Translate what the knowledge base routes can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except SpaceIntentConflictError as error:
        raise KnowledgeFSConflictHTTPError() from error
    except SpaceMetadataRevisionConflictError as error:
        raise KnowledgeFSConflictHTTPError(error.failure) from error
    except SpaceRequestInvalidError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error
    except SpaceTagsInvalidError as error:
        raise KnowledgeFSSpaceTagsInvalidHTTPError(str(error)) from error


@console_ns.route("/knowledge-fs/spaces")
class KnowledgeFSSpacesApi(Resource):
    @error_responses(
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSSpaceListQuery))
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Bases", console_ns.models[KnowledgeFSSpaceListResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext):
        try:
            query = query_params_from_request(KnowledgeFSSpaceListQuery, list_fields=("creator_ids", "tag_ids"))
        except ValidationError as error:
            raise KnowledgeFSInvalidRequestHTTPError() from error
        with _spaces_errors():
            page = application_services().knowledge_fs.spaces.list_spaces(
                context=request_context,
                space_filter=SpaceFilter(
                    page=query.page,
                    limit=query.limit,
                    creator_ids=None if query.creator_ids is None else tuple(query.creator_ids),
                    tag_ids=None if query.tag_ids is None else tuple(query.tag_ids),
                    query=query.query,
                ),
            )
        return dump_response(KnowledgeFSSpaceListResponse, page)

    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSpaceCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base provisioning accepted",
        console_ns.models[KnowledgeFSSpaceCreateResponse.__name__],
    )
    @console_account_admission(
        allowed_roles=_SPACE_CREATORS,
        rbac_checks=(RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()),),
    )
    @cloud_edition_billing_rate_limit_check("knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSpaceCreatePayload)
    def post(self, payload: KnowledgeFSSpaceCreatePayload, request_context: RequestContext):
        with _spaces_errors():
            created = application_services().knowledge_fs.spaces.create_space(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                creation=space_creation(payload),
            )
        return dump_response(KnowledgeFSSpaceCreateResponse, created), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/tags")
class KnowledgeFSSpaceTagsApi(Resource):
    @error_responses(KnowledgeFSSpaceNotFoundHTTPError, KnowledgeFSOperationUnavailableHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base tags",
        console_ns.models[KnowledgeFSSpaceTagListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _spaces_errors():
            tags = application_services().knowledge_fs.spaces.list_tags(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSSpaceTagListResponse, {"data": tags})

    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSpaceTagsReplacePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base tags replaced",
        console_ns.models[KnowledgeFSSpaceTagListResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSpaceTagsReplacePayload)
    def put(self, payload: KnowledgeFSSpaceTagsReplacePayload, request_context: RequestContext, control_space_id: str):
        with _spaces_errors():
            tags = application_services().knowledge_fs.spaces.replace_tags(
                workspace_id=request_context.active_workspace_id,
                account_id=request_context.account_id,
                control_space_id=control_space_id,
                tag_ids=tuple(payload.tag_ids),
            )
        return dump_response(KnowledgeFSSpaceTagListResponse, {"data": tags})


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>")
class KnowledgeFSSpaceApi(Resource):
    @error_responses(KnowledgeFSSpaceNotFoundHTTPError, KnowledgeFSOperationUnavailableHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base",
        console_ns.models[KnowledgeFSSpaceDetailResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str):
        with _spaces_errors():
            space = application_services().knowledge_fs.spaces.get_space(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(KnowledgeFSSpaceDetailResponse, space)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSSpaceUpdatePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base updated",
        console_ns.models[KnowledgeFSSpaceDetailResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSSpaceUpdatePayload)
    def patch(self, payload: KnowledgeFSSpaceUpdatePayload, request_context: RequestContext, control_space_id: str):
        with _spaces_errors():
            space = application_services().knowledge_fs.spaces.update_space(
                context=request_context,
                control_space_id=control_space_id,
                update=SpaceUpdate(
                    name=payload.name,
                    icon=payload.icon,
                    icon_background=payload.icon_background,
                    description=payload.description,
                    visibility=payload.visibility,
                ),
            )
        return dump_response(KnowledgeFSSpaceDetailResponse, space)

    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.response(HTTPStatus.NO_CONTENT, "Agent Knowledge Base deletion accepted")
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str):
        with _spaces_errors():
            application_services().knowledge_fs.spaces.delete_space(
                context=request_context, control_space_id=control_space_id
            )
        return "", HTTPStatus.NO_CONTENT
