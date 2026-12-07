"""Console routes of Quality: recorded retrieval runs, golden questions, bad cases and replays."""

from datetime import datetime
from http import HTTPStatus
from typing import Literal
from uuid import UUID

from flask import Response
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSConflictHTTPError,
    KnowledgeFSRateLimitHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import (
    KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS,
    knowledge_fs_enabled,
    knowledge_fs_idempotency_key,
    knowledge_fs_validate,
)
from enums.knowledge_fs import KnowledgeFSRetrievalMode
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.knowledge_fs.query_image import KnowledgeFSQueryImageResponse
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.quality.contracts import (
    BadCaseChange,
    BadCaseReport,
    EvidenceLookup,
    EvidenceNodeLookup,
    EvidenceTextLookup,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportRow,
    KnowledgeFSBadCaseStatus,
    KnowledgeFSGoldenQuestionImportStatus,
    KnowledgeFSGoldenQuestionMatchPolicy,
    KnowledgeFSGoldenQuestionStatus,
    KnowledgeFSGoldenQuestionStatusReason,
    KnowledgeFSQualityReplayState,
    KnowledgeFSTraceEntryKind,
    KnowledgeFSTraceMode,
    KnowledgeFSTraceSource,
    KnowledgeFSTraceStepStatus,
    QualityReplayFilter,
    QualityReplayRequest,
    TraceEntryView,
)


def _stripped(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _distinct_non_blank(values: list[str]) -> list[str]:
    """Trim the values and drop blanks and repeats, keeping first-seen order."""
    return list(dict.fromkeys(item.strip() for item in values if item.strip()))


class KnowledgeFSTraceListQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)
    source: KnowledgeFSTraceSource | None = Field(default=None)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSTraceEntriesQuery(BaseModel):
    limit: int = Field(default=100, ge=1, le=200)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSQualityListQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSQualityReplayListQuery(BaseModel):
    cursor: str | None = Field(default=None, max_length=1000)
    limit: int = Field(default=20, ge=1, le=100)
    mode: KnowledgeFSRetrievalMode | None = None
    state: KnowledgeFSQualityReplayState | None = None

    def to_filter(self) -> QualityReplayFilter:
        return QualityReplayFilter(limit=self.limit, cursor=self.cursor, mode=self.mode, state=self.state)


class KnowledgeFSQualityReplayDetailQuery(BaseModel):
    evidence_item_id: UUID | None = None


class KnowledgeFSGoldenQuestionPayload(BaseModel):
    annotation: str = Field(default="", max_length=2_000)
    evidence_text: str = Field(default="", max_length=8_000)
    expected_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy = KnowledgeFSGoldenQuestionMatchPolicy.ALL
    question: str = Field(min_length=1, max_length=4_000)
    source_bad_case_id: str | None = Field(default=None, max_length=255)
    tags: list[str] = Field(default_factory=list, max_length=50)

    model_config = ConfigDict(extra="forbid")

    @field_validator("annotation", "evidence_text", "question", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return _stripped(value)

    @field_validator("expected_evidence_ids", "tags")
    @classmethod
    def normalize_string_list(cls, value: list[str]) -> list[str]:
        return _distinct_non_blank(value)

    def to_draft(self) -> GoldenQuestionDraft:
        return GoldenQuestionDraft(
            question=self.question,
            annotation=self.annotation,
            evidence_text=self.evidence_text,
            expected_evidence_ids=tuple(self.expected_evidence_ids),
            match_policy=self.match_policy,
            source_bad_case_id=self.source_bad_case_id,
            tags=tuple(self.tags),
        )

    def to_edit(self) -> GoldenQuestionEdit:
        """An edit that replaces only the evidence fields the request named."""
        named = self.model_fields_set
        return GoldenQuestionEdit(
            question=self.question,
            annotation=self.annotation,
            tags=tuple(self.tags),
            source_bad_case_id=self.source_bad_case_id,
            evidence_text=self.evidence_text if "evidence_text" in named else None,
            match_policy=self.match_policy if "match_policy" in named else None,
            expected_evidence_ids=tuple(self.expected_evidence_ids) if "expected_evidence_ids" in named else None,
        )


class KnowledgeFSGoldenQuestionEvidenceMatchPayload(BaseModel):
    evidence: str | None = Field(default=None, min_length=1, max_length=8_000)
    minimum_similarity: float = Field(default=0.7, ge=0, le=1)
    node_ids: list[str] = Field(default_factory=list, max_length=50)
    top_k: int = Field(default=5, ge=1, le=10)

    model_config = ConfigDict(extra="forbid")

    @field_validator("evidence", mode="before")
    @classmethod
    def strip_evidence(cls, value: object) -> object:
        return _stripped(value)

    @field_validator("node_ids")
    @classmethod
    def normalize_node_ids(cls, value: list[str]) -> list[str]:
        return _distinct_non_blank(value)

    @model_validator(mode="after")
    def require_one_lookup(self) -> "KnowledgeFSGoldenQuestionEvidenceMatchPayload":
        if bool(self.evidence) == bool(self.node_ids):
            raise ValueError("Provide exactly one of evidence or node_ids")
        return self

    def to_lookup(self) -> EvidenceLookup:
        if self.evidence:
            return EvidenceTextLookup(
                evidence=self.evidence, minimum_similarity=self.minimum_similarity, top_k=self.top_k
            )
        return EvidenceNodeLookup(
            node_ids=tuple(self.node_ids), minimum_similarity=self.minimum_similarity, top_k=self.top_k
        )


class KnowledgeFSGoldenQuestionBulkImportRowPayload(BaseModel):
    evidence: str = Field(min_length=1, max_length=8_000)
    question: str = Field(min_length=1, max_length=4_000)
    tags: list[str] = Field(default_factory=list, max_length=50)

    model_config = ConfigDict(extra="forbid")

    @field_validator("evidence", "question", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        return _stripped(value)

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        return _distinct_non_blank(value)


class KnowledgeFSGoldenQuestionBulkImportPayload(BaseModel):
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy = KnowledgeFSGoldenQuestionMatchPolicy.ALL
    minimum_similarity: float = Field(default=0.7, ge=0, le=1)
    rows: list[KnowledgeFSGoldenQuestionBulkImportRowPayload] = Field(min_length=1, max_length=500)

    model_config = ConfigDict(extra="forbid")

    def to_import(self) -> GoldenQuestionImport:
        return GoldenQuestionImport(
            match_policy=self.match_policy,
            minimum_similarity=self.minimum_similarity,
            rows=tuple(
                GoldenQuestionImportRow(evidence=row.evidence, question=row.question, tags=tuple(row.tags))
                for row in self.rows
            ),
        )


class KnowledgeFSBadCaseUpdatePayload(BaseModel):
    expected_revision: int = Field(ge=1, serialization_alias="expectedRevision")
    reason: str | None = Field(default=None, min_length=1, max_length=4_000)
    replay_run_id: str | None = Field(default=None, serialization_alias="replayRunId")
    status: KnowledgeFSBadCaseStatus
    tags: list[str] | None = Field(default=None, max_length=50)

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    @field_validator("reason", mode="before")
    @classmethod
    def strip_optional_reason(cls, value: object) -> object:
        return _stripped(value)

    def to_change(self) -> BadCaseChange:
        return BadCaseChange(
            expected_revision=self.expected_revision,
            reason=self.reason,
            replay_run_id=self.replay_run_id,
            status=self.status,
            tags=None if self.tags is None else tuple(self.tags),
        )


class KnowledgeFSBadCaseCreatePayload(BaseModel):
    reason: str = Field(min_length=1, max_length=4_000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    trace_id: str = Field(min_length=1, serialization_alias="traceId")

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    @field_validator("reason", mode="before")
    @classmethod
    def strip_reason(cls, value: object) -> object:
        return _stripped(value)

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        return _distinct_non_blank(value)

    def to_report(self) -> BadCaseReport:
        return BadCaseReport(reason=self.reason, tags=tuple(self.tags), trace_id=self.trace_id)


class KnowledgeFSQualityReplayPayload(BaseModel):
    golden_question_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=1000,
        serialization_alias="goldenQuestionIds",
    )
    mode: KnowledgeFSRetrievalMode | None = None
    selection: Literal["all-active"] | None = None

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    @model_validator(mode="after")
    def validate_selection(self) -> "KnowledgeFSQualityReplayPayload":
        if (self.golden_question_ids is None) == (self.selection is None):
            raise ValueError("provide exactly one of golden_question_ids or selection")
        return self

    def to_request(self) -> QualityReplayRequest:
        ids = self.golden_question_ids
        return QualityReplayRequest(golden_question_ids=None if ids is None else tuple(ids), mode=self.mode)


class KnowledgeFSAnswerTraceStepResponse(ResponseModel):
    ended_at: datetime | None = None
    metadata: dict[str, object]
    name: str
    started_at: datetime
    status: KnowledgeFSTraceStepStatus


class KnowledgeFSAnswerTraceResponse(ResponseModel):
    created_at: datetime
    evidence_bundle_id: str | None = None
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSTraceMode
    query: str
    query_images: list[KnowledgeFSQueryImageResponse] = Field(default_factory=list, exclude_if=lambda value: not value)
    source: KnowledgeFSTraceSource = KnowledgeFSTraceSource.RETRIEVAL_TEST
    steps: list[KnowledgeFSAnswerTraceStepResponse]


class KnowledgeFSTraceEntryResponse(ResponseModel):
    kind: KnowledgeFSTraceEntryKind
    metadata: dict[str, object]
    name: str
    path: str
    resource_type: str | None = None
    target_id: str | None = None
    version: int | None = Field(default=None, ge=1)


class KnowledgeFSTraceEntryListResponse(ResponseModel):
    consistency_class: str | None = None
    data: list[KnowledgeFSTraceEntryResponse]
    next_cursor: str | None = None
    path: str
    preview: bool | None = None
    truncated: bool


class KnowledgeFSTraceProfileResponse(ResponseModel):
    embedding_model: str | None = None
    embedding_vector_space_id: str | None = None
    projection_publication_id: str | None = None
    projection_version: int | None = Field(default=None, ge=1)
    reasoning_model: str | None = None
    rerank_model: str | None = None
    retrieval_profile_revision: int | None = Field(default=None, ge=1)


class KnowledgeFSTraceScoresResponse(ResponseModel):
    final: float | None = Field(default=None, ge=0, le=1)
    rerank: float | None = Field(default=None, ge=0, le=1)
    retrieval: float | None = Field(default=None, ge=0, le=1)


class KnowledgeFSTraceStageResponse(ResponseModel):
    candidate_count: int | None = Field(default=None, ge=0)
    name: str
    status: KnowledgeFSTraceStepStatus


class KnowledgeFSTraceResponse(ResponseModel):
    id: str
    completed: bool
    created_at: datetime
    duration_ms: int | None = Field(default=None, ge=0)
    evidence_bundle_id: str | None = None
    evidence_state: str | None = None
    final_score: float | None = Field(default=None, ge=0, le=1)
    mode: KnowledgeFSTraceMode
    open_bad_case_id: str | None = None
    profile: KnowledgeFSTraceProfileResponse
    query: str
    query_images: list[KnowledgeFSQueryImageResponse] = Field(default_factory=list, exclude_if=lambda value: not value)
    result_count: int = Field(ge=0)
    scores: KnowledgeFSTraceScoresResponse
    source: KnowledgeFSTraceSource = KnowledgeFSTraceSource.RETRIEVAL_TEST
    stages: list[KnowledgeFSTraceStageResponse]


class KnowledgeFSTraceListResponse(ResponseModel):
    data: list[KnowledgeFSTraceResponse]
    next_cursor: str | None = None


class KnowledgeFSGoldenQuestionResponse(ResponseModel):
    id: str
    question: str
    annotation: str
    evidence_text: str = ""
    expected_evidence_ids: list[str] = Field(default_factory=list)
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy = KnowledgeFSGoldenQuestionMatchPolicy.ALL
    status: KnowledgeFSGoldenQuestionStatus
    status_reason: KnowledgeFSGoldenQuestionStatusReason | None = None
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class KnowledgeFSGoldenQuestionListResponse(ResponseModel):
    data: list[KnowledgeFSGoldenQuestionResponse]
    next_cursor: str | None = None


class KnowledgeFSGoldenQuestionEvidenceCandidateResponse(ResponseModel):
    document_asset_id: str
    node_id: str
    page_number: int | None = None
    projection_id: str | None = None
    score: float | None = Field(default=None, ge=0, le=1)
    section_path: list[str]
    text: str


class KnowledgeFSGoldenQuestionEvidenceMatchResponse(ResponseModel):
    candidates: list[KnowledgeFSGoldenQuestionEvidenceCandidateResponse]
    evidence: str
    matched: bool


class KnowledgeFSGoldenQuestionBulkImportItemResponse(ResponseModel):
    expected_evidence_id: str | None = None
    question_id: str
    row_index: int = Field(ge=0)
    similarity: float | None = Field(default=None, ge=0, le=1)
    status: KnowledgeFSGoldenQuestionImportStatus


class KnowledgeFSGoldenQuestionBulkImportResponse(ResponseModel):
    active_count: int = Field(ge=0)
    draft_count: int = Field(ge=0)
    items: list[KnowledgeFSGoldenQuestionBulkImportItemResponse]


class KnowledgeFSBadCaseResponse(ResponseModel):
    id: str
    question: str = ""
    reason: str
    replay_run_id: str | None = None
    revision: int = Field(ge=1)
    status: KnowledgeFSBadCaseStatus
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class KnowledgeFSBadCaseListResponse(ResponseModel):
    data: list[KnowledgeFSBadCaseResponse]
    next_cursor: str | None = None


class KnowledgeFSBadCaseTraceReferenceResponse(ResponseModel):
    trace_id: str


class KnowledgeFSQualityReplayEvidenceItem(ResponseModel):
    available: bool
    document_name: str | None = None
    matched: bool
    ordinal: int = Field(ge=1)
    page_number: int | None = Field(default=None, ge=1)
    section_path: list[str] = Field(default_factory=list)
    text: str | None = None


class KnowledgeFSQualityReplayEvidenceDiff(ResponseModel):
    evidence_items: list[KnowledgeFSQualityReplayEvidenceItem] | None = None
    expected_count: int = Field(ge=0)
    matched_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    retrieved_count: int = Field(ge=0)


class KnowledgeFSQualityReplayMetrics(ResponseModel):
    dense_candidates: int | None = Field(default=None, ge=0)
    fts_candidates: int | None = Field(default=None, ge=0)
    fused_candidates: int | None = Field(default=None, ge=0)
    graph_expansion_candidates: int | None = Field(default=None, ge=0)
    page_index_matched_nodes: int | None = Field(default=None, ge=0)
    permission_filtered_candidates: int | None = Field(default=None, ge=0)
    rerank_candidates: int | None = Field(default=None, ge=0)
    score_threshold_filtered_candidates: int | None = Field(default=None, ge=0)
    summary_candidates: int | None = Field(default=None, ge=0)
    total_ms: float | None = Field(default=None, ge=0)


class KnowledgeFSQualityReplayItemResult(ResponseModel):
    evidence_diff: KnowledgeFSQualityReplayEvidenceDiff
    metrics: KnowledgeFSQualityReplayMetrics
    passed: bool


class KnowledgeFSQualityReplayItem(ResponseModel):
    golden_question_id: str
    id: str
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    ordinal: int = Field(ge=1)
    question: str
    result: KnowledgeFSQualityReplayItemResult | None = None
    state: KnowledgeFSQualityReplayState


class KnowledgeFSQualityReplayEmbeddingProvenance(ResponseModel):
    dimension: int = Field(gt=0)
    model: str
    vector_space_id: str


class KnowledgeFSQualityReplayProjectionProvenance(ResponseModel):
    projection_version: int = Field(gt=0)


class KnowledgeFSQualityReplayRetrievalProvenance(ResponseModel):
    profile_revision: int = Field(gt=0)
    reasoning_model: str
    rerank_model: str | None = None


class KnowledgeFSQualityReplayProvenance(ResponseModel):
    embedding: KnowledgeFSQualityReplayEmbeddingProvenance | None = None
    projection: KnowledgeFSQualityReplayProjectionProvenance
    retrieval: KnowledgeFSQualityReplayRetrievalProvenance


class KnowledgeFSQualityReplaySummary(ResponseModel):
    completed: int = Field(ge=0)
    failed: int = Field(ge=0)
    hit_rate: float = Field(ge=0, le=1)
    passed: int = Field(ge=0)
    total: int = Field(ge=0)


class KnowledgeFSQualityReplayResponse(ResponseModel):
    attempt: int = Field(ge=0)
    created_at: datetime
    error: str | None = None
    id: str
    items: list[KnowledgeFSQualityReplayItem]
    knowledge_space_id: str
    mode: KnowledgeFSRetrievalMode
    provenance: KnowledgeFSQualityReplayProvenance
    revision: int = Field(ge=1)
    state: KnowledgeFSQualityReplayState
    summary: KnowledgeFSQualityReplaySummary
    updated_at: datetime


class KnowledgeFSQualityReplayListResponse(ResponseModel):
    data: list[KnowledgeFSQualityReplayResponse]
    next_cursor: str | None = None


register_schema_models(
    console_ns,
    KnowledgeFSBadCaseCreatePayload,
    KnowledgeFSBadCaseUpdatePayload,
    KnowledgeFSGoldenQuestionBulkImportPayload,
    KnowledgeFSGoldenQuestionEvidenceMatchPayload,
    KnowledgeFSGoldenQuestionPayload,
    KnowledgeFSQualityReplayPayload,
)
register_response_schema_models(
    console_ns,
    KnowledgeFSAnswerTraceResponse,
    KnowledgeFSBadCaseListResponse,
    KnowledgeFSBadCaseResponse,
    KnowledgeFSBadCaseTraceReferenceResponse,
    KnowledgeFSGoldenQuestionBulkImportResponse,
    KnowledgeFSGoldenQuestionEvidenceMatchResponse,
    KnowledgeFSGoldenQuestionListResponse,
    KnowledgeFSGoldenQuestionResponse,
    KnowledgeFSQualityReplayListResponse,
    KnowledgeFSQualityReplayResponse,
    KnowledgeFSTraceEntryListResponse,
    KnowledgeFSTraceListResponse,
)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/traces")
class KnowledgeFSSpaceTracesApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTraceListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base traces",
        console_ns.models[KnowledgeFSTraceListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTraceListQuery)
    def get(self, query: KnowledgeFSTraceListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            traces = application_services().knowledge_fs.quality.list_traces(
                context=request_context, control_space_id=control_space_id, cursor=query.cursor, source=query.source
            )
        return dump_response(KnowledgeFSTraceListResponse, traces)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/golden-questions")
class KnowledgeFSSpaceGoldenQuestionsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSQualityListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base golden questions",
        console_ns.models[KnowledgeFSGoldenQuestionListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQualityListQuery)
    def get(self, query: KnowledgeFSQualityListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            questions = application_services().knowledge_fs.quality.list_golden_questions(
                context=request_context, control_space_id=control_space_id, limit=query.limit, cursor=query.cursor
            )
        return dump_response(KnowledgeFSGoldenQuestionListResponse, questions)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSRateLimitHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSGoldenQuestionPayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base golden question created",
        console_ns.models[KnowledgeFSGoldenQuestionResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSGoldenQuestionPayload)
    def post(self, payload: KnowledgeFSGoldenQuestionPayload, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            question = application_services().knowledge_fs.quality.create_golden_question(
                context=request_context, control_space_id=control_space_id, draft=payload.to_draft()
            )
        return dump_response(KnowledgeFSGoldenQuestionResponse, question), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/golden-questions/evidence-matches")
class KnowledgeFSSpaceGoldenQuestionEvidenceMatchesApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSGoldenQuestionEvidenceMatchPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base golden question evidence matches",
        console_ns.models[KnowledgeFSGoldenQuestionEvidenceMatchResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSGoldenQuestionEvidenceMatchPayload)
    def post(
        self,
        payload: KnowledgeFSGoldenQuestionEvidenceMatchPayload,
        request_context: RequestContext,
        control_space_id: str,
    ):
        with knowledge_fs_space_call_errors():
            match = application_services().knowledge_fs.quality.match_evidence(
                context=request_context, control_space_id=control_space_id, lookup=payload.to_lookup()
            )
        return dump_response(KnowledgeFSGoldenQuestionEvidenceMatchResponse, match)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/golden-questions/bulk-import")
class KnowledgeFSSpaceGoldenQuestionBulkImportApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSRateLimitHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSGoldenQuestionBulkImportPayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base golden questions imported",
        console_ns.models[KnowledgeFSGoldenQuestionBulkImportResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSGoldenQuestionBulkImportPayload)
    def post(
        self,
        payload: KnowledgeFSGoldenQuestionBulkImportPayload,
        request_context: RequestContext,
        control_space_id: str,
    ):
        with knowledge_fs_space_call_errors():
            imported = application_services().knowledge_fs.quality.import_golden_questions(
                context=request_context, control_space_id=control_space_id, rows=payload.to_import()
            )
        return dump_response(KnowledgeFSGoldenQuestionBulkImportResponse, imported), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/golden-questions/<string:question_id>")
class KnowledgeFSSpaceGoldenQuestionApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.expect(console_ns.models[KnowledgeFSGoldenQuestionPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base golden question updated",
        console_ns.models[KnowledgeFSGoldenQuestionResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSGoldenQuestionPayload)
    def patch(
        self,
        payload: KnowledgeFSGoldenQuestionPayload,
        request_context: RequestContext,
        control_space_id: str,
        question_id: str,
    ):
        with knowledge_fs_space_call_errors():
            question = application_services().knowledge_fs.quality.update_golden_question(
                context=request_context,
                control_space_id=control_space_id,
                question_id=question_id,
                edit=payload.to_edit(),
            )
        return dump_response(KnowledgeFSGoldenQuestionResponse, question)

    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(HTTPStatus.NO_CONTENT, "Agent Knowledge Base golden question deleted")
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    def delete(self, request_context: RequestContext, control_space_id: str, question_id: str):
        with knowledge_fs_space_call_errors():
            application_services().knowledge_fs.quality.delete_golden_question(
                context=request_context, control_space_id=control_space_id, question_id=question_id
            )
        return Response(status=HTTPStatus.NO_CONTENT)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/quality/bad-cases")
class KnowledgeFSSpaceBadCasesApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSQualityListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base bad cases",
        console_ns.models[KnowledgeFSBadCaseListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQualityListQuery)
    def get(self, query: KnowledgeFSQualityListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            bad_cases = application_services().knowledge_fs.quality.list_bad_cases(
                context=request_context, control_space_id=control_space_id, limit=query.limit, cursor=query.cursor
            )
        return dump_response(KnowledgeFSBadCaseListResponse, bad_cases)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSBadCaseCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED,
        "Agent Knowledge Base bad case created",
        console_ns.models[KnowledgeFSBadCaseResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBadCaseCreatePayload)
    def post(self, payload: KnowledgeFSBadCaseCreatePayload, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            bad_case = application_services().knowledge_fs.quality.create_bad_case(
                context=request_context, control_space_id=control_space_id, report=payload.to_report()
            )
        return dump_response(KnowledgeFSBadCaseResponse, bad_case), HTTPStatus.CREATED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/quality/replay-runs")
class KnowledgeFSSpaceQualityReplayApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSQualityReplayListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base quality replay history",
        console_ns.models[KnowledgeFSQualityReplayListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQualityReplayListQuery)
    def get(self, query: KnowledgeFSQualityReplayListQuery, request_context: RequestContext, control_space_id: str):
        with knowledge_fs_space_call_errors():
            replays = application_services().knowledge_fs.quality.list_replays(
                context=request_context, control_space_id=control_space_id, filters=query.to_filter()
            )
        return dump_response(KnowledgeFSQualityReplayListResponse, replays)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSQualityReplayPayload.__name__])
    @console_ns.doc(params=KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS)
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Agent Knowledge Base quality replay queued",
        console_ns.models[KnowledgeFSQualityReplayResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQualityReplayPayload)
    def post(self, payload: KnowledgeFSQualityReplayPayload, request_context: RequestContext, control_space_id: str):
        idempotency_key = knowledge_fs_idempotency_key()
        with knowledge_fs_space_call_errors():
            replay = application_services().knowledge_fs.quality.create_replay(
                context=request_context,
                control_space_id=control_space_id,
                request=payload.to_request(),
                idempotency_key=idempotency_key,
            )
        return dump_response(KnowledgeFSQualityReplayResponse, replay), HTTPStatus.ACCEPTED


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/quality/replay-runs/<string:run_id>")
class KnowledgeFSSpaceQualityReplayDetailApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.doc(params=query_params_from_model(KnowledgeFSQualityReplayDetailQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base quality replay run",
        console_ns.models[KnowledgeFSQualityReplayResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSQualityReplayDetailQuery)
    def get(
        self,
        query: KnowledgeFSQualityReplayDetailQuery,
        request_context: RequestContext,
        control_space_id: str,
        run_id: str,
    ):
        with knowledge_fs_space_call_errors():
            replay = application_services().knowledge_fs.quality.get_replay(
                context=request_context,
                control_space_id=control_space_id,
                run_id=run_id,
                evidence_item_id=str(query.evidence_item_id) if query.evidence_item_id else None,
            )
        return dump_response(KnowledgeFSQualityReplayResponse, replay)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/quality/bad-cases/<string:bad_case_id>/trace-reference"
)
class KnowledgeFSSpaceBadCaseTraceReferenceApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base bad case trace reference",
        console_ns.models[KnowledgeFSBadCaseTraceReferenceResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, bad_case_id: str):
        with knowledge_fs_space_call_errors():
            reference = application_services().knowledge_fs.quality.get_bad_case_trace_reference(
                context=request_context, control_space_id=control_space_id, bad_case_id=bad_case_id
            )
        return dump_response(KnowledgeFSBadCaseTraceReferenceResponse, reference)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/quality/bad-cases/<string:bad_case_id>")
class KnowledgeFSSpaceBadCaseApi(Resource):
    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base bad case",
        console_ns.models[KnowledgeFSBadCaseResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, bad_case_id: str):
        with knowledge_fs_space_call_errors():
            bad_case = application_services().knowledge_fs.quality.get_bad_case(
                context=request_context, control_space_id=control_space_id, bad_case_id=bad_case_id
            )
        return dump_response(KnowledgeFSBadCaseResponse, bad_case)

    @error_responses(
        *KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError, KnowledgeFSConflictHTTPError
    )
    @console_ns.expect(console_ns.models[KnowledgeFSBadCaseUpdatePayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base bad case updated",
        console_ns.models[KnowledgeFSBadCaseResponse.__name__],
    )
    @console_account_admission(billing_rate_limit="knowledge")
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSBadCaseUpdatePayload)
    def patch(
        self,
        payload: KnowledgeFSBadCaseUpdatePayload,
        request_context: RequestContext,
        control_space_id: str,
        bad_case_id: str,
    ):
        with knowledge_fs_space_call_errors():
            bad_case = application_services().knowledge_fs.quality.update_bad_case(
                context=request_context,
                control_space_id=control_space_id,
                bad_case_id=bad_case_id,
                change=payload.to_change(),
            )
        return dump_response(KnowledgeFSBadCaseResponse, bad_case)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>")
class KnowledgeFSSpaceTraceApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base answer trace", console_ns.models[KnowledgeFSAnswerTraceResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, trace_id: str):
        with knowledge_fs_space_call_errors():
            trace = application_services().knowledge_fs.quality.get_trace(
                context=request_context, control_space_id=control_space_id, trace_id=trace_id
            )
        return dump_response(KnowledgeFSAnswerTraceResponse, trace)


def _trace_entries(
    *,
    query: KnowledgeFSTraceEntriesQuery,
    request_context: RequestContext,
    control_space_id: str,
    trace_id: str,
    view: TraceEntryView,
) -> dict[str, object]:
    with knowledge_fs_space_call_errors():
        entries = application_services().knowledge_fs.quality.list_trace_entries(
            context=request_context,
            control_space_id=control_space_id,
            trace_id=trace_id,
            view=view,
            limit=query.limit,
            cursor=query.cursor,
        )
    return dump_response(KnowledgeFSTraceEntryListResponse, entries)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/evidence")
class KnowledgeFSSpaceTraceEvidenceApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTraceEntriesQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base trace evidence view",
        console_ns.models[KnowledgeFSTraceEntryListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTraceEntriesQuery)
    def get(
        self, query: KnowledgeFSTraceEntriesQuery, request_context: RequestContext, control_space_id: str, trace_id: str
    ):
        return _trace_entries(
            query=query,
            request_context=request_context,
            control_space_id=control_space_id,
            trace_id=trace_id,
            view=TraceEntryView.EVIDENCE,
        )


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/conflicts")
class KnowledgeFSSpaceTraceConflictsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTraceEntriesQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base trace conflicts",
        console_ns.models[KnowledgeFSTraceEntryListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTraceEntriesQuery)
    def get(
        self, query: KnowledgeFSTraceEntriesQuery, request_context: RequestContext, control_space_id: str, trace_id: str
    ):
        return _trace_entries(
            query=query,
            request_context=request_context,
            control_space_id=control_space_id,
            trace_id=trace_id,
            view=TraceEntryView.CONFLICTS,
        )


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/traces/<string:trace_id>/missing")
class KnowledgeFSSpaceTraceMissingApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSTraceEntriesQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base trace missing evidence",
        console_ns.models[KnowledgeFSTraceEntryListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSTraceEntriesQuery)
    def get(
        self, query: KnowledgeFSTraceEntriesQuery, request_context: RequestContext, control_space_id: str, trace_id: str
    ):
        return _trace_entries(
            query=query,
            request_context=request_context,
            control_space_id=control_space_id,
            trace_id=trace_id,
            view=TraceEntryView.MISSING,
        )
