"""Console routes of retrieval: streamed queries and research tasks.

The two stream routes are admitted by the short-lived capability token another route issued, not
by the browser session: they check the token's form and forward it to KnowledgeFS, which decides.
"""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Literal
from urllib.parse import quote, urlencode

from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.console_urls import knowledge_fs_console_api_url
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSAccessDeniedHTTPError,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSQueryImageNotFoundHTTPError,
    KnowledgeFSQueryImageTooLargeHTTPError,
    KnowledgeFSRequestRejectedHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    KnowledgeFSSpaceNotFoundHTTPError,
    KnowledgeFSUpstreamUnavailableHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    knowledge_fs_body,
    knowledge_fs_enabled,
    knowledge_fs_query,
    knowledge_fs_validate,
)
from enums.knowledge_fs import KnowledgeFSTraceMode
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.knowledge_fs.common import KnowledgeFSCursorQuery
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext

# Shared with the Service API, which takes or answers with them too.
from services.knowledge_fs.product_dto import (
    KnowledgeFSAdmittedQueryRequest,
    KnowledgeFSQueryAdmissionResponse,
    KnowledgeFSQueryCreatePayload,
    KnowledgeFSResearchTaskCreatePayload,
    KnowledgeFSResearchTaskListResponse,
    KnowledgeFSResearchTaskPartialListResponse,
    KnowledgeFSResearchTaskPartialsQuery,
    KnowledgeFSResearchTaskPlanPayload,
    KnowledgeFSResearchTaskPlanResponse,
    KnowledgeFSResearchTaskResponse,
)
from services.knowledge_fs.retrieval.contracts import (
    AdmittedQuery,
    EventStream,
    ResearchTaskEventsRequest,
    ResearchTaskLimits,
    ResearchTaskPlanRequest,
    ResearchTaskRequest,
    StreamCredentials,
)
from services.knowledge_fs.retrieval.errors import (
    QueryImageNotFoundError,
    QueryImageRejectedError,
    QueryImageTooLargeError,
)

_MAX_STREAM_CAPABILITY_BYTES = 16 * 1024
_MAX_STREAM_TRACE_ID_BYTES = 255
_QUERY_STREAM_PROXY_PATH = "/knowledge-fs/query-stream"


class KnowledgeFSQueryResponse(ResponseModel):
    id: str
    status: str
    answer: str | None = None
    trace_id: str | None = None


class KnowledgeFSQueryStreamCapabilityResponse(ResponseModel):
    token: str
    expires_at: datetime
    operation_id: Literal["createQuery"]
    url: str


class KnowledgeFSStreamCapabilityPayload(BaseModel):
    control_space_id: str = Field(min_length=1, max_length=255)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSStreamCapabilityResponse(ResponseModel):
    token: str
    expires_at: datetime
    operation_id: Literal["streamResearchTask"]
    url: str


class KnowledgeFSResearchTaskStreamQuery(BaseModel):
    knowledge_space_id: str = Field(min_length=1, max_length=255, alias="knowledgeSpaceId")
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)
    limit: int = Field(default=25, ge=1, le=100)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


register_schema_models(
    console_ns,
    KnowledgeFSAdmittedQueryRequest,
    KnowledgeFSQueryCreatePayload,
    KnowledgeFSResearchTaskPartialsQuery,
    KnowledgeFSResearchTaskStreamQuery,
    KnowledgeFSResearchTaskPlanPayload,
    KnowledgeFSResearchTaskCreatePayload,
    KnowledgeFSStreamCapabilityPayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSQueryResponse,
    KnowledgeFSQueryAdmissionResponse,
    KnowledgeFSQueryStreamCapabilityResponse,
    KnowledgeFSResearchTaskResponse,
    KnowledgeFSResearchTaskPartialListResponse,
    KnowledgeFSResearchTaskPlanResponse,
    KnowledgeFSResearchTaskListResponse,
    KnowledgeFSStreamCapabilityResponse,
)


@contextmanager
def _retrieval_errors() -> Generator[None]:
    """Translate what the retrieval routes can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except QueryImageNotFoundError as error:
        raise KnowledgeFSQueryImageNotFoundHTTPError() from error
    except QueryImageTooLargeError as error:
        raise KnowledgeFSQueryImageTooLargeHTTPError() from error
    except QueryImageRejectedError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def _stream_credentials() -> StreamCredentials:
    """Read the capability and trace the client presents; checked for form only, KnowledgeFS verifies them."""
    scheme, separator, credential = request.headers.get("Authorization", "").partition(" ")
    token = credential.strip()
    trace_id = request.headers.get("X-Trace-ID", "").strip()
    if (
        separator != " "
        or scheme.lower() != "bearer"
        or not token
        or len(token.encode("utf-8")) > _MAX_STREAM_CAPABILITY_BYTES
        or any(character.isspace() for character in token)
    ):
        raise KnowledgeFSAccessDeniedHTTPError()
    if (
        not trace_id
        or len(trace_id.encode("utf-8")) > _MAX_STREAM_TRACE_ID_BYTES
        or any(character in trace_id for character in ("\0", "\r", "\n"))
    ):
        raise KnowledgeFSRequestRejectedHTTPError()
    return StreamCredentials(capability_token=token, trace_id=trace_id)


def _stream_response(upstream: EventStream) -> Response:
    headers = dict(upstream.headers)
    if HTTPStatus.OK <= upstream.status_code < HTTPStatus.MULTIPLE_CHOICES:
        headers.setdefault("cache-control", "no-cache")
        headers.setdefault("content-type", "text/event-stream")
        headers.setdefault("x-accel-buffering", "no")

    def generate() -> Iterator[bytes]:
        try:
            yield from upstream.chunks
        finally:
            upstream.close()

    return Response(generate(), status=upstream.status_code, headers=headers, direct_passthrough=True)


def _mode(mode: str | None) -> KnowledgeFSTraceMode | None:
    return None if mode is None else KnowledgeFSTraceMode(mode)


def _research_task_events_url(*, task_id: str, knowledge_space_id: str) -> str:
    path = f"/knowledge-fs/research-tasks/{quote(task_id, safe='')}/events"
    query = urlencode({"knowledgeSpaceId": knowledge_space_id})
    return f"{knowledge_fs_console_api_url(path)}?{query}"


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/queries")
class KnowledgeFSSpaceQueriesApi(Resource):
    @error_responses(KnowledgeFSOperationUnavailableHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSQueryCreatePayload.__name__])
    @console_ns.doc(deprecated=True)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base query accepted",
        console_ns.models[KnowledgeFSQueryResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str):
        # Buffered query creation is gone; clients use queries/admission and the query stream.
        raise KnowledgeFSOperationUnavailableHTTPError()


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/queries/admission")
class KnowledgeFSSpaceQueryAdmissionApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSQueryCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base streaming query admitted through Dify API",
        console_ns.models[KnowledgeFSQueryAdmissionResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQueryCreatePayload)
    def post(self, payload: KnowledgeFSQueryCreatePayload, request_context: RequestContext, control_space_id: str):
        with _retrieval_errors():
            admission = application_services().knowledge_fs.retrieval.admit_query(
                context=request_context,
                control_space_id=control_space_id,
                query_image_ids=tuple(image.upload_file_id for image in payload.query_images),
            )
        try:
            admitted_request = KnowledgeFSAdmittedQueryRequest.model_validate(
                {
                    **payload.model_dump(mode="json", by_alias=True, exclude_none=True),
                    "knowledgeSpaceId": admission.knowledge_space_id,
                }
            )
        except ValidationError as error:
            raise KnowledgeFSInvalidRequestHTTPError() from error
        return dump_response(
            KnowledgeFSQueryAdmissionResponse,
            KnowledgeFSQueryAdmissionResponse(
                token=admission.capability_token,
                trace_id=admission.trace_id,
                expires_at=admission.expires_at,
                operation_id="createQuery",
                request=admitted_request,
                url=knowledge_fs_console_api_url(_QUERY_STREAM_PROXY_PATH),
            ),
        )


@console_ns.route(_QUERY_STREAM_PROXY_PATH)
class KnowledgeFSQueryStreamProxyApi(Resource):
    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSAdmittedQueryRequest.__name__])
    @console_ns.doc(produces=["text/event-stream"])
    @console_ns.response(HTTPStatus.OK, "Agent Knowledge Base query event stream")
    @knowledge_fs_enabled
    def post(self):
        """Validate the presented capability headers and query before forwarding a single stream request."""
        credentials = _stream_credentials()
        payload = knowledge_fs_body(KnowledgeFSAdmittedQueryRequest)
        with _retrieval_errors():
            upstream = application_services().knowledge_fs.retrieval.stream_query(
                credentials=credentials,
                query=AdmittedQuery(
                    knowledge_space_id=payload.knowledge_space_id,
                    query=payload.query,
                    query_image_ids=tuple(image.upload_file_id for image in payload.query_images),
                    mode=_mode(payload.mode),
                    active_document_ids=tuple(payload.active_document_ids),
                    active_entity_ids=tuple(payload.active_entity_ids),
                    session_id=payload.session_id,
                    filters=payload.filters.model_dump(mode="json", by_alias=True, exclude_none=True)
                    if payload.filters is not None
                    else None,
                ),
            )
        return _stream_response(upstream)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/research-tasks")
class KnowledgeFSSpaceResearchTasksApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSCursorQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base research tasks",
        console_ns.models[KnowledgeFSResearchTaskListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSCursorQuery)
    def get(self, query: KnowledgeFSCursorQuery, request_context: RequestContext, control_space_id: str):
        with _retrieval_errors():
            page = application_services().knowledge_fs.retrieval.list_research_tasks(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor
            )
        return dump_response(KnowledgeFSResearchTaskListResponse, page)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS,
        KnowledgeFSResourceNotFoundHTTPError,
        KnowledgeFSConflictHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSResearchTaskCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base research task accepted",
        console_ns.models[KnowledgeFSResearchTaskResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSResearchTaskCreatePayload)
    def post(
        self, payload: KnowledgeFSResearchTaskCreatePayload, request_context: RequestContext, control_space_id: str
    ):
        limits = payload.limits
        with _retrieval_errors():
            task = application_services().knowledge_fs.retrieval.create_research_task(
                context=request_context,
                control_space_id=control_space_id,
                request=ResearchTaskRequest(
                    query=payload.query,
                    query_image_ids=tuple(image.upload_file_id for image in payload.query_images),
                    mode=_mode(payload.mode),
                    top_k=payload.top_k,
                    budget_usd=payload.budget_usd,
                    limits=None
                    if limits is None
                    else ResearchTaskLimits(
                        max_retrieval_steps=limits.max_retrieval_steps,
                        max_scanned_resources=limits.max_scanned_resources,
                        max_tool_calls=limits.max_tool_calls,
                        timeout_ms=limits.timeout_ms,
                    ),
                    metadata=payload.metadata,
                ),
            )
        return dump_response(KnowledgeFSResearchTaskResponse, task), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/research-tasks/plan")
class KnowledgeFSSpaceResearchTaskPlanApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSResearchTaskPlanPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base research task plan",
        console_ns.models[KnowledgeFSResearchTaskPlanResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSResearchTaskPlanPayload)
    def post(self, payload: KnowledgeFSResearchTaskPlanPayload, request_context: RequestContext, control_space_id: str):
        with _retrieval_errors():
            plan = application_services().knowledge_fs.retrieval.plan_research_task(
                context=request_context,
                control_space_id=control_space_id,
                request=ResearchTaskPlanRequest(
                    query=payload.query,
                    query_image_ids=tuple(image.upload_file_id for image in payload.query_images),
                    budget_usd=payload.budget_usd,
                    mode=_mode(payload.mode),
                    top_k=payload.top_k,
                ),
            )
        return dump_response(KnowledgeFSResearchTaskPlanResponse, plan)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/research-tasks/<string:task_id>")
class KnowledgeFSSpaceResearchTaskApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base research task",
        console_ns.models[KnowledgeFSResearchTaskResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, task_id: str):
        with _retrieval_errors():
            task = application_services().knowledge_fs.retrieval.get_research_task(
                context=request_context, control_space_id=control_space_id, task_id=task_id
            )
        return dump_response(KnowledgeFSResearchTaskResponse, task)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base research task canceled",
        console_ns.models[KnowledgeFSResearchTaskResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, task_id: str):
        with _retrieval_errors():
            task = application_services().knowledge_fs.retrieval.cancel_research_task(
                context=request_context, control_space_id=control_space_id, task_id=task_id
            )
        return dump_response(KnowledgeFSResearchTaskResponse, task)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/research-tasks/<string:task_id>/partials")
class KnowledgeFSSpaceResearchTaskPartialsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSResearchTaskPartialsQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base research task partial evidence",
        console_ns.models[KnowledgeFSResearchTaskPartialListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSResearchTaskPartialsQuery)
    def get(
        self,
        query: KnowledgeFSResearchTaskPartialsQuery,
        request_context: RequestContext,
        control_space_id: str,
        task_id: str,
    ):
        with _retrieval_errors():
            page = application_services().knowledge_fs.retrieval.list_research_task_partials(
                context=request_context,
                control_space_id=control_space_id,
                task_id=task_id,
                cursor=query.cursor,
                limit=query.limit,
            )
        return dump_response(KnowledgeFSResearchTaskPartialListResponse, page)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/query-stream-capability")
class KnowledgeFSSpaceQueryStreamCapabilityApi(Resource):
    # Older alternative to /queries/admission. Both admit one createQuery operation on their own;
    # clients use one of them and never chain them.
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.doc(deprecated=True)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base Dify API query stream capability",
        console_ns.models[KnowledgeFSQueryStreamCapabilityResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def post(self, request_context: RequestContext, control_space_id: str):
        with _retrieval_errors():
            admission = application_services().knowledge_fs.retrieval.admit_query_stream(
                context=request_context, control_space_id=control_space_id
            )
        return dump_response(
            KnowledgeFSQueryStreamCapabilityResponse,
            KnowledgeFSQueryStreamCapabilityResponse(
                token=admission.capability_token,
                expires_at=admission.expires_at,
                operation_id="createQuery",
                url=knowledge_fs_console_api_url(_QUERY_STREAM_PROXY_PATH),
            ),
        )


@console_ns.route("/knowledge-fs/tasks/<string:task_id>/stream-capability")
class KnowledgeFSTaskStreamCapabilityApi(Resource):
    @error_responses(
        KnowledgeFSSpaceNotFoundHTTPError,
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
    )
    @console_ns.expect(console_ns.models[KnowledgeFSStreamCapabilityPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base task stream capability",
        console_ns.models[KnowledgeFSStreamCapabilityResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSStreamCapabilityPayload)
    def post(self, payload: KnowledgeFSStreamCapabilityPayload, request_context: RequestContext, task_id: str):
        with _retrieval_errors():
            admission = application_services().knowledge_fs.retrieval.admit_research_task_events(
                context=request_context, control_space_id=payload.control_space_id, task_id=task_id
            )
        return dump_response(
            KnowledgeFSStreamCapabilityResponse,
            KnowledgeFSStreamCapabilityResponse(
                token=admission.capability_token,
                expires_at=admission.expires_at,
                operation_id="streamResearchTask",
                url=_research_task_events_url(task_id=task_id, knowledge_space_id=admission.knowledge_space_id),
            ),
        )


@console_ns.route("/knowledge-fs/research-tasks/<string:task_id>/events")
class KnowledgeFSResearchTaskStreamProxyApi(Resource):
    @error_responses(
        KnowledgeFSAccessDeniedHTTPError,
        KnowledgeFSInvalidRequestHTTPError,
        KnowledgeFSRequestRejectedHTTPError,
        KnowledgeFSOperationUnavailableHTTPError,
        KnowledgeFSUpstreamUnavailableHTTPError,
    )
    @console_ns.doc(
        params=query_params_from_model(KnowledgeFSResearchTaskStreamQuery),
        produces=["text/event-stream"],
    )
    @console_ns.response(HTTPStatus.OK, "Agent Knowledge Base research task event stream")
    @knowledge_fs_enabled
    def get(self, task_id: str):
        credentials = _stream_credentials()
        query = knowledge_fs_query(KnowledgeFSResearchTaskStreamQuery)
        with _retrieval_errors():
            upstream = application_services().knowledge_fs.retrieval.stream_research_task_events(
                credentials=credentials,
                request=ResearchTaskEventsRequest(
                    task_id=task_id,
                    knowledge_space_id=query.knowledge_space_id,
                    cursor=query.cursor,
                    limit=query.limit,
                ),
            )
        return _stream_response(upstream)
