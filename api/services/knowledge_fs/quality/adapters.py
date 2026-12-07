"""Quality over the remote KnowledgeFS service: request bodies out, validated replies in."""

from datetime import datetime

from pydantic import (
    AliasChoices,
    AliasGenerator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic.alias_generators import to_camel

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.errors import KnowledgeFSProductRemoteError, KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.quality.contracts import (
    AnswerTrace,
    BadCase,
    BadCaseChange,
    BadCasePage,
    BadCaseReport,
    BadCaseTraceReference,
    EvidenceLookup,
    EvidenceMatch,
    EvidenceNodeLookup,
    EvidenceTextLookup,
    GoldenQuestion,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportResult,
    GoldenQuestionPage,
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
    QualityReplay,
    QualityReplayFilter,
    QualityReplayPage,
    QualityReplayRequest,
    TraceEntryPage,
    TracePage,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant

# How KnowledgeFS names "every active golden question" in a replay request.
_SELECT_ALL_ACTIVE = "all-active"
# The origin KnowledgeFS records for golden questions created from imported rows.
_IMPORT_SOURCE = "csv"
_INVALID_EVIDENCE_MATCH = "KnowledgeFS returned an invalid evidence match response"


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _QueryImageReply(_Reply):
    upload_file_id: str
    byte_size: int | None = Field(default=None, ge=0)
    mime_type: str | None = None
    name: str | None = None
    preview_url: str | None = Field(default=None, validation_alias="preview_url")


class _TraceProfileReply(_Reply):
    embedding_model: str | None = None
    embedding_vector_space_id: str | None = None
    projection_publication_id: str | None = None
    projection_version: int | None = Field(default=None, ge=1)
    reasoning_model: str | None = None
    rerank_model: str | None = None
    retrieval_profile_revision: int | None = Field(default=None, ge=1)


class _TraceScoresReply(_Reply):
    final: float | None = Field(default=None, ge=0, le=1)
    rerank: float | None = Field(default=None, ge=0, le=1)
    retrieval: float | None = Field(default=None, ge=0, le=1)


class _TraceStageReply(_Reply):
    candidate_count: int | None = Field(default=None, ge=0)
    name: str
    status: KnowledgeFSTraceStepStatus


class _TraceSummaryReply(_Reply):
    id: str
    completed: bool
    created_at: datetime
    duration_ms: int | None = Field(default=None, ge=0)
    evidence_bundle_id: str | None = None
    evidence_state: str | None = None
    final_score: float | None = Field(default=None, ge=0, le=1)
    mode: KnowledgeFSTraceMode
    open_bad_case_id: str | None = None
    profile: _TraceProfileReply
    query: str
    query_images: list[_QueryImageReply] = Field(default_factory=list)
    result_count: int = Field(ge=0)
    scores: _TraceScoresReply
    source: KnowledgeFSTraceSource = KnowledgeFSTraceSource.RETRIEVAL_TEST
    stages: list[_TraceStageReply]


class _TracePageReply(_Reply):
    data: list[_TraceSummaryReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


class _TraceStepReply(_Reply):
    ended_at: datetime | None = None
    metadata: dict[str, object]
    name: str
    started_at: datetime
    status: KnowledgeFSTraceStepStatus


class _AnswerTraceReply(_Reply):
    created_at: datetime
    evidence_bundle_id: str | None = None
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSTraceMode
    query: str
    query_images: list[_QueryImageReply] = Field(default_factory=list)
    source: KnowledgeFSTraceSource = KnowledgeFSTraceSource.RETRIEVAL_TEST
    steps: list[_TraceStepReply]


class _TraceEntryReply(_Reply):
    kind: KnowledgeFSTraceEntryKind
    metadata: dict[str, object]
    name: str
    path: str
    resource_type: str | None = None
    target_id: str | None = None
    version: int | None = Field(default=None, ge=1)


class _TraceEntryPageReply(_Reply):
    consistency_class: str | None = None
    data: list[_TraceEntryReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None
    path: str
    preview: bool | None = None
    truncated: bool


class _GoldenQuestionReply(_Reply):
    """A golden question as KnowledgeFS stores it: the annotation and lifecycle live in ``metadata``."""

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

    @model_validator(mode="before")
    @classmethod
    def read_metadata(cls, value: object) -> object:
        """Lift the annotation, evidence text, match policy and status out of ``metadata``.

        A question without a recorded lifecycle is active once it has expected evidence and a
        draft until then. A stale question whose source was deleted, and an active one whose
        source is disabled (reported as paused), carry the reason.
        """
        if not isinstance(value, dict):
            return value
        metadata = value.get("metadata")
        annotation = metadata.get("annotation") if isinstance(metadata, dict) else None
        evidence_text = metadata.get("evidenceText") if isinstance(metadata, dict) else None
        match_policy = metadata.get("matchPolicy") if isinstance(metadata, dict) else None
        status = metadata.get("lifecycleStatus") if isinstance(metadata, dict) else None
        expected_evidence_ids = value.get("expectedEvidenceIds", value.get("expected_evidence_ids", []))
        if status not in _RECORDED_LIFECYCLE_STATUSES:
            status = (
                KnowledgeFSGoldenQuestionStatus.ACTIVE
                if isinstance(expected_evidence_ids, list) and expected_evidence_ids
                else KnowledgeFSGoldenQuestionStatus.DRAFT
            )
        status_reason = None
        if isinstance(metadata, dict):
            if status == KnowledgeFSGoldenQuestionStatus.STALE and metadata.get("staleReason") == "source-deleted":
                status_reason = KnowledgeFSGoldenQuestionStatusReason.SOURCE_DELETED
            elif status == KnowledgeFSGoldenQuestionStatus.ACTIVE and metadata.get("sourceAvailability") == "disabled":
                status = KnowledgeFSGoldenQuestionStatus.PAUSED
                status_reason = KnowledgeFSGoldenQuestionStatusReason.SOURCE_DISABLED
        return {
            **value,
            "annotation": annotation if isinstance(annotation, str) else "",
            "evidence_text": evidence_text if isinstance(evidence_text, str) else "",
            "match_policy": (
                match_policy if match_policy in _MATCH_POLICIES else KnowledgeFSGoldenQuestionMatchPolicy.ALL
            ),
            "status": status,
            "status_reason": status_reason,
        }


# The lifecycle statuses KnowledgeFS records in a golden question's metadata; "paused" is derived.
_RECORDED_LIFECYCLE_STATUSES = frozenset(
    {
        KnowledgeFSGoldenQuestionStatus.ACTIVE.value,
        KnowledgeFSGoldenQuestionStatus.DRAFT.value,
        KnowledgeFSGoldenQuestionStatus.STALE.value,
    }
)
_MATCH_POLICIES = frozenset(policy.value for policy in KnowledgeFSGoldenQuestionMatchPolicy)


class _GoldenQuestionPageReply(_Reply):
    data: list[_GoldenQuestionReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


class _EvidenceCandidateReply(_Reply):
    document_asset_id: str
    node_id: str
    page_number: int | None = None
    projection_id: str | None = None
    score: float | None = Field(default=None, ge=0, le=1)
    section_path: list[str]
    text: str


class _EvidenceMatchReply(_Reply):
    candidates: list[_EvidenceCandidateReply]
    evidence: str
    matched: bool


class _ImportItemReply(_Reply):
    expected_evidence_id: str | None = None
    question_id: str
    row_index: int = Field(ge=0)
    similarity: float | None = Field(default=None, ge=0, le=1)
    status: KnowledgeFSGoldenQuestionImportStatus


class _ImportResultReply(_Reply):
    active_count: int = Field(ge=0)
    draft_count: int = Field(ge=0)
    items: list[_ImportItemReply]


class _BadCaseReply(_Reply):
    id: str
    question: str = Field(default="", validation_alias=AliasChoices("question", "query"))
    reason: str
    replay_run_id: str | None = None
    revision: int = Field(ge=1)
    status: KnowledgeFSBadCaseStatus
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class _BadCasePageReply(_Reply):
    data: list[_BadCaseReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


class _BadCaseTraceReferenceReply(_Reply):
    trace_id: str


class _ReplayEvidenceItemReply(_Reply):
    available: bool
    document_name: str | None = None
    matched: bool
    ordinal: int = Field(ge=1)
    page_number: int | None = Field(default=None, ge=1)
    section_path: list[str] = Field(default_factory=list)
    text: str | None = None


class _ReplayEvidenceDiffReply(_Reply):
    evidence_items: list[_ReplayEvidenceItemReply] | None = None
    expected_count: int = Field(ge=0)
    matched_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    retrieved_count: int = Field(ge=0)


class _ReplayMetricsReply(_Reply):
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


class _ReplayItemResultReply(_Reply):
    evidence_diff: _ReplayEvidenceDiffReply
    metrics: _ReplayMetricsReply
    passed: bool


class _ReplayItemReply(_Reply):
    golden_question_id: str
    id: str
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    ordinal: int = Field(ge=1)
    question: str
    result: _ReplayItemResultReply | None = None
    state: KnowledgeFSQualityReplayState


class _ReplayEmbeddingProvenanceReply(_Reply):
    dimension: int = Field(gt=0)
    model: str
    vector_space_id: str


class _ReplayProjectionProvenanceReply(_Reply):
    projection_version: int = Field(gt=0)


class _ReplayRetrievalProvenanceReply(_Reply):
    profile_revision: int = Field(gt=0)
    reasoning_model: str
    rerank_model: str | None = None


class _ReplayProvenanceReply(_Reply):
    embedding: _ReplayEmbeddingProvenanceReply | None = None
    projection: _ReplayProjectionProvenanceReply
    retrieval: _ReplayRetrievalProvenanceReply


class _ReplaySummaryReply(_Reply):
    completed: int = Field(ge=0)
    failed: int = Field(ge=0)
    hit_rate: float = Field(ge=0, le=1)
    passed: int = Field(ge=0)
    total: int = Field(ge=0)


class _ReplayReply(_Reply):
    attempt: int = Field(ge=0)
    created_at: datetime
    error: str | None = None
    id: str
    items: list[_ReplayItemReply]
    knowledge_space_id: str
    mode: KnowledgeFSRetrievalMode
    provenance: _ReplayProvenanceReply
    revision: int = Field(ge=1)
    state: KnowledgeFSQualityReplayState
    summary: _ReplaySummaryReply
    updated_at: datetime


class _ReplayPageReply(_Reply):
    data: list[_ReplayReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


_TRACE_PAGE = TypeAdapter(TracePage)
_ANSWER_TRACE = TypeAdapter(AnswerTrace)
_TRACE_ENTRY_PAGE = TypeAdapter(TraceEntryPage)
_GOLDEN_QUESTION = TypeAdapter(GoldenQuestion)
_GOLDEN_QUESTION_PAGE = TypeAdapter(GoldenQuestionPage)
_EVIDENCE_MATCH = TypeAdapter(EvidenceMatch)
_IMPORT_RESULT = TypeAdapter(GoldenQuestionImportResult)
_BAD_CASE = TypeAdapter(BadCase)
_BAD_CASE_PAGE = TypeAdapter(BadCasePage)
_BAD_CASE_TRACE_REFERENCE = TypeAdapter(BadCaseTraceReference)
_REPLAY = TypeAdapter(QualityReplay)
_REPLAY_PAGE = TypeAdapter(QualityReplayPage)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: object) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump())
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid Quality reply") from error


def _query(*items: tuple[str, str | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters without the ones the caller left unset or empty."""
    return tuple((name, value) for name, value in items if value)


def _optional(*items: tuple[str, JsonValue]) -> dict[str, JsonValue]:
    """A request body without the fields the caller left unset; KnowledgeFS refuses explicit nulls."""
    return {name: value for name, value in items if value is not None}


def _page_query(*, limit: int, cursor: str | None) -> tuple[tuple[str, str], ...]:
    return _query(("limit", str(limit)), ("cursor", cursor))


def _draft_body(draft: GoldenQuestionDraft) -> JsonValue:
    metadata = _optional(
        ("annotation", draft.annotation),
        ("evidenceText", draft.evidence_text),
        ("matchPolicy", draft.match_policy.value),
        ("sourceBadCaseId", draft.source_bad_case_id),
    )
    return {
        "expectedEvidenceIds": list(draft.expected_evidence_ids),
        "metadata": metadata,
        "question": draft.question,
        "tags": list(draft.tags),
    }


def _edit_body(edit: GoldenQuestionEdit) -> JsonValue:
    metadata = _optional(
        ("annotation", edit.annotation),
        ("evidenceText", edit.evidence_text),
        ("matchPolicy", None if edit.match_policy is None else edit.match_policy.value),
        ("sourceBadCaseId", edit.source_bad_case_id),
    )
    return _optional(
        ("expectedEvidenceIds", None if edit.expected_evidence_ids is None else list(edit.expected_evidence_ids)),
        ("metadata", metadata),
        ("question", edit.question),
        ("tags", list(edit.tags)),
    )


def _lookup_body(lookup: EvidenceLookup) -> JsonValue:
    match lookup:
        case EvidenceTextLookup(evidence=evidence, minimum_similarity=minimum_similarity, top_k=top_k):
            return {"evidenceTexts": [evidence], "minimumSimilarity": minimum_similarity, "topK": top_k}
        case EvidenceNodeLookup(node_ids=node_ids, minimum_similarity=minimum_similarity, top_k=top_k):
            return {"minimumSimilarity": minimum_similarity, "nodeIds": list(node_ids), "topK": top_k}


def _evidence_match(lookup: EvidenceLookup, reply: JsonValue) -> EvidenceMatch:
    """Read the lookup's result: resolved nodes for a node lookup, the single text's match otherwise."""
    if not isinstance(reply, dict):
        raise KnowledgeFSProductRemoteError(_INVALID_EVIDENCE_MATCH)
    match lookup:
        case EvidenceNodeLookup():
            found: dict[str, object] = {
                "candidates": reply.get("resolvedEvidence", []),
                "evidence": "",
                "matched": False,
            }
        case EvidenceTextLookup(evidence=evidence):
            items = reply.get("items")
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
                raise KnowledgeFSProductRemoteError(_INVALID_EVIDENCE_MATCH)
            item = items[0]
            found = {
                "candidates": item.get("candidates", []),
                "evidence": item.get("evidenceText", evidence),
                "matched": item.get("matched", False),
            }
    return _read(_EvidenceMatchReply, _EVIDENCE_MATCH, found)


def _import_body(rows: GoldenQuestionImport) -> JsonValue:
    return {
        "matchPolicy": rows.match_policy.value,
        "minimumSimilarity": rows.minimum_similarity,
        "rows": [
            {
                "evidence": row.evidence,
                "metadata": {"evidenceText": row.evidence, "importSource": _IMPORT_SOURCE},
                "question": row.question,
                "tags": list(row.tags),
            }
            for row in rows.rows
        ],
    }


def _replay_body(request: QualityReplayRequest) -> JsonValue:
    return _optional(
        ("goldenQuestionIds", None if request.golden_question_ids is None else list(request.golden_question_ids)),
        ("mode", None if request.mode is None else request.mode.value),
        ("selection", _SELECT_ALL_ACTIVE if request.golden_question_ids is None else None),
    )


class RemoteQualityGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def list_traces(self, *, grant: SpaceGrant, cursor: str | None, source: KnowledgeFSTraceSource | None) -> TracePage:
        query = _query(("cursor", cursor), ("source", None if source is None else source.value))
        return _read(_TracePageReply, _TRACE_PAGE, self._remote.json(grant=grant, query=query))

    def get_trace(self, *, grant: SpaceGrant, trace_id: str) -> AnswerTrace:
        reply = self._remote.json(grant=grant, path_parameters=(("traceId", trace_id),))
        return _read(_AnswerTraceReply, _ANSWER_TRACE, reply)

    def list_trace_entries(self, *, grant: SpaceGrant, trace_id: str, limit: int, cursor: str | None) -> TraceEntryPage:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("traceId", trace_id),),
            query=_page_query(limit=limit, cursor=cursor),
        )
        return _read(_TraceEntryPageReply, _TRACE_ENTRY_PAGE, reply)

    def list_golden_questions(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> GoldenQuestionPage:
        reply = self._remote.json(grant=grant, query=_page_query(limit=limit, cursor=cursor))
        return _read(_GoldenQuestionPageReply, _GOLDEN_QUESTION_PAGE, reply)

    def create_golden_question(self, *, grant: SpaceGrant, draft: GoldenQuestionDraft) -> GoldenQuestion:
        reply = self._remote.json(grant=grant, payload=_draft_body(draft))
        return _read(_GoldenQuestionReply, _GOLDEN_QUESTION, reply)

    def update_golden_question(
        self, *, grant: SpaceGrant, question_id: str, edit: GoldenQuestionEdit
    ) -> GoldenQuestion:
        reply = self._remote.json(grant=grant, payload=_edit_body(edit), path_parameters=(("questionId", question_id),))
        return _read(_GoldenQuestionReply, _GOLDEN_QUESTION, reply)

    def delete_golden_question(self, *, grant: SpaceGrant, question_id: str) -> None:
        self._remote.json(grant=grant, path_parameters=(("questionId", question_id),))

    def match_evidence(self, *, grant: SpaceGrant, lookup: EvidenceLookup) -> EvidenceMatch:
        return _evidence_match(lookup, self._remote.json(grant=grant, payload=_lookup_body(lookup)))

    def import_golden_questions(self, *, grant: SpaceGrant, rows: GoldenQuestionImport) -> GoldenQuestionImportResult:
        reply = self._remote.json(grant=grant, payload=_import_body(rows))
        return _read(_ImportResultReply, _IMPORT_RESULT, reply)

    def list_bad_cases(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> BadCasePage:
        reply = self._remote.json(grant=grant, query=_page_query(limit=limit, cursor=cursor))
        return _read(_BadCasePageReply, _BAD_CASE_PAGE, reply)

    def create_bad_case(self, *, grant: SpaceGrant, report: BadCaseReport) -> BadCase:
        body: JsonValue = {"reason": report.reason, "tags": list(report.tags), "traceId": report.trace_id}
        return _read(_BadCaseReply, _BAD_CASE, self._remote.json(grant=grant, payload=body))

    def get_bad_case(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCase:
        reply = self._remote.json(grant=grant, path_parameters=(("badCaseId", bad_case_id),))
        return _read(_BadCaseReply, _BAD_CASE, reply)

    def update_bad_case(self, *, grant: SpaceGrant, bad_case_id: str, change: BadCaseChange) -> BadCase:
        body = _optional(
            ("expectedRevision", change.expected_revision),
            ("reason", change.reason),
            ("replayRunId", change.replay_run_id),
            ("status", change.status.value),
            ("tags", None if change.tags is None else list(change.tags)),
        )
        reply = self._remote.json(grant=grant, payload=body, path_parameters=(("badCaseId", bad_case_id),))
        return _read(_BadCaseReply, _BAD_CASE, reply)

    def get_bad_case_trace_reference(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCaseTraceReference:
        reply = self._remote.json(grant=grant, path_parameters=(("badCaseId", bad_case_id),))
        return _read(_BadCaseTraceReferenceReply, _BAD_CASE_TRACE_REFERENCE, reply)

    def create_replay(self, *, grant: SpaceGrant, request: QualityReplayRequest, idempotency_key: str) -> QualityReplay:
        reply = self._remote.json(
            grant=grant, payload=_replay_body(request), headers=(("Idempotency-Key", idempotency_key),)
        )
        return _read(_ReplayReply, _REPLAY, reply)

    def list_replays(self, *, grant: SpaceGrant, filters: QualityReplayFilter) -> QualityReplayPage:
        query = _query(
            ("limit", str(filters.limit)),
            ("cursor", filters.cursor),
            ("mode", None if filters.mode is None else filters.mode.value),
            ("state", None if filters.state is None else filters.state.value),
        )
        return _read(_ReplayPageReply, _REPLAY_PAGE, self._remote.json(grant=grant, query=query))

    def get_replay(self, *, grant: SpaceGrant, run_id: str, evidence_item_id: str | None) -> QualityReplay:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("runId", run_id),),
            query=_query(("evidenceItemId", evidence_item_id)),
        )
        return _read(_ReplayReply, _REPLAY, reply)
