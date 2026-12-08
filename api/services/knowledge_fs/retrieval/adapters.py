"""KnowledgeFS and upload-file adapters of the retrieval use cases."""

from collections.abc import Callable, Sequence
from typing import Literal, Protocol

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from services.knowledge_fs.errors import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSQueryImageError,
    KnowledgeFSRemoteReplyInvalidError,
)
from services.knowledge_fs.operation_specs import KNOWLEDGE_FS_OPERATION_SPECS, KnowledgeFSTransport
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_dto import KnowledgeFSResearchTaskLimits
from services.knowledge_fs.product_operations import is_operation_ready
from services.knowledge_fs.product_remote import KnowledgeFSRemoteSSERequest, KnowledgeFSRemoteSSEResponse
from services.knowledge_fs.query_images import validate_query_image_references
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls, resolve_product_path
from services.knowledge_fs.retrieval.contracts import (
    AdmittedQuery,
    EventStream,
    KnowledgeFSQueryLanguage,
    KnowledgeFSRequestedRetrievalMode,
    KnowledgeFSResearchTaskStage,
    KnowledgeFSResolvedRetrievalMode,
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


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


def _items_or_data() -> AliasChoices:
    return AliasChoices("data", "items")


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _QueryImageReply(_Reply):
    upload_file_id: str
    byte_size: int | None = Field(default=None, ge=0)
    mime_type: str | None = None
    name: str | None = None
    preview_url: str | None = Field(default=None, validation_alias="preview_url")


class _ResearchTaskReply(_Reply):
    id: str
    knowledge_space_id: str
    query: str
    query_images: list[_QueryImageReply] = Field(default_factory=list)
    budget_usd: float | None = Field(default=None, ge=0)
    completed_at: float | None = None
    cost: dict[str, object]
    # Read with the request model, which refuses unknown bounds, as the console always has.
    limits: KnowledgeFSResearchTaskLimits | None = None
    stage: KnowledgeFSResearchTaskStage
    mode: KnowledgeFSRequestedRetrievalMode | None = None
    top_k: int | None = None
    metadata: dict[str, object]
    error: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    created_at: float
    updated_at: float


class _ResearchTaskPageReply(_Reply):
    data: list[_ResearchTaskReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _ResearchTaskPartialReply(_Reply):
    answer: str | None = Field(default=None, min_length=1, max_length=20_000)
    evidence_bundle: dict[str, object]
    knowledge_space_id: str
    research_task_job_id: str
    sequence: int = Field(ge=1)


class _ResearchTaskPartialPageReply(_Reply):
    data: list[_ResearchTaskPartialReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _PlanBudgetReply(_Reply):
    budget_usd: float | None = Field(default=None, ge=0)
    exceeds_budget: bool
    remaining_budget_usd: float | None = None


class _RetrievalPlanReply(_Reply):
    dense_top_k: int = Field(ge=0)
    fts_top_k: int = Field(ge=0)
    fusion_limit: int = Field(ge=0)
    query_language: KnowledgeFSQueryLanguage
    requested_mode: KnowledgeFSRequestedRetrievalMode
    rerank_candidate_limit: int = Field(ge=0)
    resolved_mode: KnowledgeFSResolvedRetrievalMode
    strategy_version: str
    top_k: int = Field(ge=1)


class _ResearchTaskPlanReply(_Reply):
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


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump(by_alias=False))
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid retrieval reply") from error


def _present(*items: tuple[str, JsonValue]) -> dict[str, JsonValue]:
    """Request fields in order, without the ones left unset; KnowledgeFS refuses explicit nulls."""
    return {name: value for name, value in items if value is not None}


def _query_images_body(upload_file_ids: tuple[str, ...]) -> JsonValue:
    # An empty list is left out, as the console always sent it.
    return [{"uploadFileId": upload_file_id} for upload_file_id in upload_file_ids] or None


def _limits_body(limits: ResearchTaskLimits | None) -> JsonValue:
    if limits is None:
        return None
    return _present(
        ("maxRetrievalSteps", limits.max_retrieval_steps),
        ("maxScannedResources", limits.max_scanned_resources),
        ("maxToolCalls", limits.max_tool_calls),
        ("timeoutMs", limits.timeout_ms),
    )


def _mode_body(mode: KnowledgeFSRequestedRetrievalMode | None) -> JsonValue:
    return None if mode is None else mode.value


def _research_task_body(request: ResearchTaskRequest, *, knowledge_space_id: str) -> JsonValue:
    body = _present(
        ("query", request.query),
        ("queryImages", _query_images_body(request.query_image_ids)),
        ("mode", _mode_body(request.mode)),
        ("topK", request.top_k),
        ("budgetUsd", request.budget_usd),
        ("limits", _limits_body(request.limits)),
    )
    body["metadata"] = _JSON_OBJECT.dump_python(request.metadata, mode="json")
    body["knowledgeSpaceId"] = knowledge_space_id
    return body


def _plan_body(request: ResearchTaskPlanRequest, *, knowledge_space_id: str) -> JsonValue:
    body = _present(
        ("query", request.query),
        ("queryImages", _query_images_body(request.query_image_ids)),
        ("budgetUsd", request.budget_usd),
        ("mode", _mode_body(request.mode)),
        ("topK", request.top_k),
    )
    body["knowledgeSpaceId"] = knowledge_space_id
    return body


_JSON_OBJECT = TypeAdapter(dict[str, object])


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
    body = _present(
        ("query", query.query),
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


class UploadedQueryImageReferences:
    """Checks query images against the workspace's uploaded files."""

    def check(self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool) -> None:
        try:
            validate_query_image_references(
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
