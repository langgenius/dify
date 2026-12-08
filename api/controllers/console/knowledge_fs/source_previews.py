"""Console routes that preview a datasource for the first source of a new Agent Knowledge Base."""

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
    KnowledgeFSPreviewJobNotFoundHTTPError,
    KnowledgeFSPreviewUrlMissingHTTPError,
    KnowledgeFSUpstreamUnavailableHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the preview task and the initial source import, which build or read the same shapes.
from services.knowledge_fs.product_dto import (
    KnowledgeFSInitialSourcePreviewJobCreateResponse,
    KnowledgeFSInitialSourcePreviewJobResponse,
    KnowledgeFSInitialSourcePreviewPayload,
    KnowledgeFSInitialSourcePreviewResponse,
    KnowledgeFSInitialWebsiteSourcePreviewPayload,
    knowledge_fs_initial_preview_configuration_fingerprint,
)
from services.knowledge_fs.source_previews.contracts import WebsitePreviewRequest
from services.knowledge_fs.source_previews.errors import (
    PreviewJobNotFoundError,
    PreviewRejectedError,
    PreviewUrlMissingError,
)

register_schema_models(
    console_ns, KnowledgeFSInitialSourcePreviewPayload, KnowledgeFSInitialWebsiteSourcePreviewPayload
)
register_response_schema_models(
    console_ns,
    KnowledgeFSInitialSourcePreviewResponse,
    KnowledgeFSInitialSourcePreviewJobCreateResponse,
    KnowledgeFSInitialSourcePreviewJobResponse,
)


@contextmanager
def _preview_errors() -> Generator[None]:
    try:
        with knowledge_fs_space_call_errors():
            yield
    except PreviewUrlMissingError as error:
        raise KnowledgeFSPreviewUrlMissingHTTPError() from error
    except PreviewJobNotFoundError as error:
        raise KnowledgeFSPreviewJobNotFoundHTTPError() from error
    except PreviewRejectedError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


@console_ns.route("/knowledge-fs/source-provider-preview")
class KnowledgeFSInitialSourcePreviewApi(Resource):
    @error_responses(KnowledgeFSAccessDeniedHTTPError, KnowledgeFSInvalidRequestHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSInitialSourcePreviewPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Datasource resources available for an initial Source",
        console_ns.models[KnowledgeFSInitialSourcePreviewResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSInitialSourcePreviewPayload)
    def post(self, payload: KnowledgeFSInitialSourcePreviewPayload, request_context: RequestContext):
        with _preview_errors():
            preview = application_services().knowledge_fs.source_previews.preview(
                context=request_context, selection=payload.model_dump(mode="json")
            )
        return dump_response(KnowledgeFSInitialSourcePreviewResponse, preview)


@console_ns.route("/knowledge-fs/source-provider-preview/jobs")
class KnowledgeFSInitialSourcePreviewJobsApi(Resource):
    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSInitialWebsiteSourcePreviewPayload.__name__])
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Website datasource preview queued",
        console_ns.models[KnowledgeFSInitialSourcePreviewJobCreateResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSInitialWebsiteSourcePreviewPayload)
    def post(self, payload: KnowledgeFSInitialWebsiteSourcePreviewPayload, request_context: RequestContext):
        with _preview_errors():
            job_id = application_services().knowledge_fs.source_previews.start_website_preview(
                context=request_context,
                selection=payload.model_dump(mode="json"),
                request=WebsitePreviewRequest(
                    credential_id=payload.credential_id,
                    datasource=payload.datasource,
                    plugin_id=payload.plugin_id,
                    provider=payload.provider,
                    parameters=payload.parameters,
                    configuration_fingerprint=knowledge_fs_initial_preview_configuration_fingerprint(payload),
                ),
            )
        return dump_response(
            KnowledgeFSInitialSourcePreviewJobCreateResponse,
            KnowledgeFSInitialSourcePreviewJobCreateResponse(job_id=job_id),
        ), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/source-provider-preview/jobs/<string:job_id>")
class KnowledgeFSInitialSourcePreviewJobApi(Resource):
    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Website datasource preview status",
        console_ns.models[KnowledgeFSInitialSourcePreviewJobResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, job_id: str):
        with _preview_errors():
            job = application_services().knowledge_fs.source_previews.get_website_preview(
                context=request_context, job_id=job_id
            )
        return dump_response(KnowledgeFSInitialSourcePreviewJobResponse, job)

    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Website datasource preview canceled",
        console_ns.models[KnowledgeFSInitialSourcePreviewJobResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, job_id: str):
        with _preview_errors():
            job = application_services().knowledge_fs.source_previews.cancel_website_preview(
                context=request_context, job_id=job_id
            )
        return dump_response(KnowledgeFSInitialSourcePreviewJobResponse, job)
