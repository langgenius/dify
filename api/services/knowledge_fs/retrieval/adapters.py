"""KnowledgeFS and upload-file adapters of the retrieval use cases."""

from collections.abc import Callable, Sequence
from typing import Literal, Protocol

from pydantic import Field, JsonValue, TypeAdapter

from enums.knowledge_fs import KnowledgeFSRetrievalMode, KnowledgeFSTraceMode
from services.knowledge_fs.errors import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSQueryImageError,
)
from services.knowledge_fs.operation_specs import KNOWLEDGE_FS_OPERATION_SPECS, KnowledgeFSTransport
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_dto import KnowledgeFSResearchTaskLimits
from services.knowledge_fs.product_operations import is_operation_ready
from services.knowledge_fs.product_remote import KnowledgeFSRemoteSSERequest, KnowledgeFSRemoteSSEResponse
from services.knowledge_fs.query_image_previews.adapters import QueryImageReply
from services.knowledge_fs.query_images import KnowledgeFSQueryImageMetadata
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls, compact_body, json_object, resolve_product_path
from services.knowledge_fs.remote_replies import ITEMS_OR_DATA, KnowledgeFSReply, ReplyReader
from services.knowledge_fs.retrieval.contracts import (
    AdmittedQuery,
    EventStream,
    KnowledgeFSQueryLanguage,
    KnowledgeFSResearchTaskStage,
    ResearchTask,
    ResearchTaskEventsRequest,
    ResearchTaskLimits,
    ResearchTaskPage,
    ResearchTaskPartialPage,
    ResearchTaskPlan,
    ResearchTaskPlanRequest,
    ResearchTaskRequest,
    StreamCredentials,
)
from services.knowledge_fs.retrieval.errors import (
    QueryImageNotFoundError,
    QueryImageRejectedError,
    QueryImageTooLargeError,
)
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse, KnowledgeFSQueryImageReference
from services.knowledge_fs.space_access.contracts import SpaceGrant

_QUERY_IMAGE_NOT_FOUND = "QUERY_IMAGE_NOT_FOUND"
_QUERY_IMAGE_TOO_LARGE = frozenset(
    {"QUERY_IMAGE_COUNT_EXCEEDED", "QUERY_IMAGE_TOO_LARGE", "QUERY_IMAGE_TOTAL_TOO_LARGE"}
)


class _ResearchTaskReply(KnowledgeFSReply):
    id: str
    knowledge_space_id: str
    query: str
    query_images: list[QueryImageReply] = Field(default_factory=list)
    budget_usd: float | None = Field(default=None, ge=0)
    completed_at: float | None = None
    cost: dict[str, object]
    # Read with the request model, which refuses unknown bounds, as the console always has.
    limits: KnowledgeFSResearchTaskLimits | None = None
    stage: KnowledgeFSResearchTaskStage
    mode: KnowledgeFSTraceMode | None = None
    top_k: int | None = None
    metadata: dict[str, object]
    error: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    created_at: float
    updated_at: float


class _ResearchTaskPageReply(KnowledgeFSReply):
    data: list[_ResearchTaskReply] = Field(validation_alias=ITEMS_OR_DATA)
    next_cursor: str | None = None


class _ResearchTaskPartialReply(KnowledgeFSReply):
    answer: str | None = Field(default=None, min_length=1, max_length=20_000)
    evidence_bundle: dict[str, object]
    knowledge_space_id: str
    research_task_job_id: str
    sequence: int = Field(ge=1)


class _ResearchTaskPartialPageReply(KnowledgeFSReply):
    data: list[_ResearchTaskPartialReply] = Field(validation_alias=ITEMS_OR_DATA)
    next_cursor: str | None = None


class _PlanBudgetReply(KnowledgeFSReply):
    budget_usd: float | None = Field(default=None, ge=0)
    exceeds_budget: bool
    remaining_budget_usd: float | None = None


class _RetrievalPlanReply(KnowledgeFSReply):
    dense_top_k: int = Field(ge=0)
    fts_top_k: int = Field(ge=0)
    fusion_limit: int = Field(ge=0)
    query_language: KnowledgeFSQueryLanguage
    requested_mode: KnowledgeFSTraceMode
    rerank_candidate_limit: int = Field(ge=0)
    resolved_mode: KnowledgeFSRetrievalMode
    strategy_version: str
    top_k: int = Field(ge=1)


class _ResearchTaskPlanReply(KnowledgeFSReply):
    budget: _PlanBudgetReply
    estimates: dict[str, object]
    knowledge_space_id: str
    query: str
    # Read with the request model, which requires a UUID and refuses unknown fields, as the console always has.
    query_images: list[KnowledgeFSQueryImageReference] = Field(default_factory=list)
    retrieval_plan: _RetrievalPlanReply
    steps: list[dict[str, object]]
    strategy_version: Literal["research-dry-run-planner-v1"]


_RESEARCH_TASK = TypeAdapter(ResearchTask)
_RESEARCH_TASK_PAGE = TypeAdapter(ResearchTaskPage)
_RESEARCH_TASK_PARTIAL_PAGE = TypeAdapter(ResearchTaskPartialPage)
_RESEARCH_TASK_PLAN = TypeAdapter(ResearchTaskPlan)


_read = ReplyReader("retrieval")


def _query_images_body(upload_file_ids: tuple[str, ...]) -> JsonValue:
    # An empty list is left out, as the console always sent it.
    return [{"uploadFileId": upload_file_id} for upload_file_id in upload_file_ids] or None


def _limits_body(limits: ResearchTaskLimits | None) -> JsonValue:
    if limits is None:
        return None
    return compact_body(
        ("maxRetrievalSteps", limits.max_retrieval_steps),
        ("maxScannedResources", limits.max_scanned_resources),
        ("maxToolCalls", limits.max_tool_calls),
        ("timeoutMs", limits.timeout_ms),
    )


def _mode_body(mode: KnowledgeFSTraceMode | None) -> JsonValue:
    return None if mode is None else mode.value


def _research_task_body(request: ResearchTaskRequest, *, knowledge_space_id: str) -> JsonValue:
    body = compact_body(
        ("query", request.query),
        ("queryImages", _query_images_body(request.query_image_ids)),
        ("mode", _mode_body(request.mode)),
        ("topK", request.top_k),
        ("budgetUsd", request.budget_usd),
        ("limits", _limits_body(request.limits)),
    )
    body["metadata"] = json_object(request.metadata)
    body["knowledgeSpaceId"] = knowledge_space_id
    return body


def _plan_body(request: ResearchTaskPlanRequest, *, knowledge_space_id: str) -> JsonValue:
    body = compact_body(
        ("query", request.query),
        ("queryImages", _query_images_body(request.query_image_ids)),
        ("budgetUsd", request.budget_usd),
        ("mode", _mode_body(request.mode)),
        ("topK", request.top_k),
    )
    body["knowledgeSpaceId"] = knowledge_space_id
    return body


class RemoteRetrievalGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def list_research_tasks(self, *, grant: SpaceGrant, cursor: str | None) -> ResearchTaskPage:
        query = (("cursor", cursor),) if cursor else ()
        return _read(_ResearchTaskPageReply, _RESEARCH_TASK_PAGE, self._remote.json(grant=grant, query=query))

    def create_research_task(self, *, grant: SpaceGrant, request: ResearchTaskRequest) -> ResearchTask:
        body = _research_task_body(request, knowledge_space_id=grant.knowledge_space_id)
        return _read(_ResearchTaskReply, _RESEARCH_TASK, self._remote.json(grant=grant, payload=body))

    def plan_research_task(self, *, grant: SpaceGrant, request: ResearchTaskPlanRequest) -> ResearchTaskPlan:
        body = _plan_body(request, knowledge_space_id=grant.knowledge_space_id)
        return _read(_ResearchTaskPlanReply, _RESEARCH_TASK_PLAN, self._remote.json(grant=grant, payload=body))

    def get_research_task(self, *, grant: SpaceGrant, task_id: str) -> ResearchTask:
        return _read(_ResearchTaskReply, _RESEARCH_TASK, self._remote.json(grant=grant, resource_id=task_id))

    def cancel_research_task(self, *, grant: SpaceGrant, task_id: str) -> ResearchTask:
        return _read(_ResearchTaskReply, _RESEARCH_TASK, self._remote.json(grant=grant, resource_id=task_id))

    def list_research_task_partials(
        self, *, grant: SpaceGrant, task_id: str, cursor: str | None, limit: int
    ) -> ResearchTaskPartialPage:
        query = (("limit", str(limit)),) + ((("cursor", cursor),) if cursor else ())
        return _read(
            _ResearchTaskPartialPageReply,
            _RESEARCH_TASK_PARTIAL_PAGE,
            self._remote.json(grant=grant, query=query, resource_id=task_id),
        )


class KnowledgeFSStreamRemote(Protocol):
    def execute_sse(self, request: KnowledgeFSRemoteSSERequest) -> KnowledgeFSRemoteSSEResponse: ...


def _admitted_query_body(query: AdmittedQuery) -> JsonValue:
    """Build one KnowledgeFS request from validated fields, omitting absent filters and preserving empty ones."""
    body = compact_body(
        ("query", query.query),
        ("filters", json_object(query.filters)),
        ("queryImages", _query_images_body(query.query_image_ids)),
        ("mode", _mode_body(query.mode)),
    )
    body["activeDocumentIds"] = list(query.active_document_ids)
    body["activeEntityIds"] = list(query.active_entity_ids)
    if query.session_id is not None:
        body["sessionId"] = query.session_id
    body["knowledgeSpaceId"] = query.knowledge_space_id
    return body


def _stream_path(operation: KnowledgeFSOperation, *, unavailable: str) -> str:
    spec = KNOWLEDGE_FS_OPERATION_SPECS[operation]
    if not is_operation_ready(operation):
        raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation}")
    if spec.transport is not KnowledgeFSTransport.SSE:
        raise KnowledgeFSOperationUnavailableError(
            f"KnowledgeFS operation does not allow the streaming BFF: {operation}"
        )
    if spec.kfs_path is None:
        raise KnowledgeFSOperationUnavailableError(unavailable)
    return spec.kfs_path


def _event_stream(response: KnowledgeFSRemoteSSEResponse) -> EventStream:
    return EventStream(
        status_code=response.status_code, headers=response.headers, chunks=response.chunks, close=response.close
    )


class RemoteRetrievalStreams:
    """Opens event streams with the capability the client presents; Dify grants nothing new here."""

    def __init__(self, *, load_remote: Callable[[], KnowledgeFSStreamRemote]) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_remote = load_remote

    def open_query(self, *, credentials: StreamCredentials, query: AdmittedQuery) -> EventStream:
        operation = KnowledgeFSOperation.CREATE_QUERY
        path = _stream_path(operation, unavailable="KnowledgeFS query stream path is unavailable")
        return _event_stream(
            self._load_remote().execute_sse(
                KnowledgeFSRemoteSSERequest(
                    operation_id=operation,
                    method=KNOWLEDGE_FS_OPERATION_SPECS[operation].method,
                    path=path,
                    capability_token=credentials.capability_token,
                    trace_id=credentials.trace_id,
                    payload=_admitted_query_body(query),
                )
            )
        )

    def open_research_task_events(
        self, *, credentials: StreamCredentials, request: ResearchTaskEventsRequest
    ) -> EventStream:
        operation = KnowledgeFSOperation.STREAM_RESEARCH_TASK
        spec = KNOWLEDGE_FS_OPERATION_SPECS[operation]
        template = _stream_path(operation, unavailable="KnowledgeFS research stream path is unavailable")
        path = resolve_product_path(
            template=template,
            knowledge_space_id=request.knowledge_space_id,
            resource_id=request.task_id,
            resource_resolver=spec.resource_resolver,
            path_parameters=(),
        )
        query: tuple[tuple[str, str], ...] = (
            ("knowledgeSpaceId", request.knowledge_space_id),
            ("limit", str(request.limit)),
        )
        if request.cursor is not None:
            query = (*query, ("cursor", request.cursor))
        return _event_stream(
            self._load_remote().execute_sse(
                KnowledgeFSRemoteSSERequest(
                    operation_id=operation,
                    method=spec.method,
                    path=path,
                    capability_token=credentials.capability_token,
                    trace_id=credentials.trace_id,
                    payload=None,
                    query=query,
                )
            )
        )


class QueryImageFileChecks(Protocol):
    """Checks uploaded query-image files and marks them used when asked."""

    def check_references(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool
    ) -> Sequence[KnowledgeFSQueryImageMetadata]: ...


class UploadedQueryImageReferences:
    """Checks query images against the workspace's uploaded files."""

    def __init__(self, *, files: QueryImageFileChecks) -> None:
        self._files = files

    def check(self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool) -> None:
        try:
            self._files.check_references(
                tenant_id=workspace_id,
                account_id=account_id,
                upload_file_ids=list(upload_file_ids),
                mark_used=mark_used,
            )
        except KnowledgeFSQueryImageError as error:
            if error.code == _QUERY_IMAGE_NOT_FOUND:
                raise QueryImageNotFoundError(str(error)) from error
            if error.code in _QUERY_IMAGE_TOO_LARGE:
                raise QueryImageTooLargeError(str(error)) from error
            raise QueryImageRejectedError(str(error)) from error
