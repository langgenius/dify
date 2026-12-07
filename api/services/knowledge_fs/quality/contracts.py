"""Quality of an Agent Knowledge Base: recorded retrieval runs, golden questions, bad cases and replays.

A trace is one recorded retrieval run. A golden question is a question with the evidence a good
answer must retrieve. A bad case is a trace someone marked as wrong. A replay runs golden
questions again and reports which still retrieve their evidence.

Records hold what KnowledgeFS reported, already validated. ``QualityGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.query_image_previews.contracts import QueryImage
from services.knowledge_fs.space_access.contracts import SpaceGrant

type TraceMetadata = dict[str, object]


class KnowledgeFSTraceSource(StrEnum):
    """Where a recorded retrieval run was asked from."""

    RETRIEVAL_TEST = "retrieval_test"
    WORKFLOW = "workflow"
    SERVICE_API = "service_api"
    AGENT = "agent"
    MCP = "mcp"


class KnowledgeFSTraceMode(StrEnum):
    """The retrieval mode a run was asked with; ``auto`` left the choice to KnowledgeFS."""

    AUTO = "auto"
    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSTraceStepStatus(StrEnum):
    ERROR = "error"
    OK = "ok"
    SKIPPED = "skipped"


class KnowledgeFSTraceEntryKind(StrEnum):
    DIRECTORY = "directory"
    RESOURCE = "resource"


class TraceEntryView(StrEnum):
    """Which part of a run's evidence bundle to list."""

    CONFLICTS = "conflicts"
    EVIDENCE = "evidence"
    MISSING = "missing"


class KnowledgeFSGoldenQuestionMatchPolicy(StrEnum):
    """Whether a replay passes on ``all`` expected evidence or on ``any`` of it."""

    ALL = "all"
    ANY = "any"


class KnowledgeFSGoldenQuestionStatus(StrEnum):
    ACTIVE = "active"
    DRAFT = "draft"
    STALE = "stale"
    PAUSED = "paused"


class KnowledgeFSGoldenQuestionStatusReason(StrEnum):
    SOURCE_DELETED = "source-deleted"
    SOURCE_DISABLED = "source-disabled"


class KnowledgeFSGoldenQuestionImportStatus(StrEnum):
    ACTIVE = "active"
    DRAFT = "draft"


class KnowledgeFSBadCaseStatus(StrEnum):
    OPEN = "open"
    REPLAYING = "replaying"
    FIXED = "fixed"
    DISMISSED = "dismissed"


class KnowledgeFSQualityReplayState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    CANCELED = "canceled"


# --- traces ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TraceProfile:
    """The models and index versions a run used; a field is ``None`` when the run did not record it."""

    embedding_model: str | None
    embedding_vector_space_id: str | None
    projection_publication_id: str | None
    projection_version: int | None
    reasoning_model: str | None
    rerank_model: str | None
    retrieval_profile_revision: int | None


@dataclass(frozen=True, slots=True)
class TraceScores:
    final: float | None
    rerank: float | None
    retrieval: float | None


@dataclass(frozen=True, slots=True)
class TraceStage:
    candidate_count: int | None
    name: str
    status: KnowledgeFSTraceStepStatus


@dataclass(frozen=True, slots=True)
class TraceSummary:
    """One run in the trace list."""

    id: str
    completed: bool
    created_at: datetime
    duration_ms: int | None
    evidence_bundle_id: str | None
    evidence_state: str | None
    final_score: float | None
    mode: KnowledgeFSTraceMode
    # The open bad case filed for this run, if any.
    open_bad_case_id: str | None
    profile: TraceProfile
    query: str
    query_images: tuple[QueryImage, ...]
    result_count: int
    scores: TraceScores
    source: KnowledgeFSTraceSource
    stages: tuple[TraceStage, ...]


@dataclass(frozen=True, slots=True)
class TracePage:
    data: tuple[TraceSummary, ...]
    # ``None`` on the last page.
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class TraceStep:
    # ``None`` while the step is still running.
    ended_at: datetime | None
    metadata: TraceMetadata
    name: str
    started_at: datetime
    status: KnowledgeFSTraceStepStatus


@dataclass(frozen=True, slots=True)
class AnswerTrace:
    """One run with every step it took."""

    created_at: datetime
    evidence_bundle_id: str | None
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSTraceMode
    query: str
    query_images: tuple[QueryImage, ...]
    source: KnowledgeFSTraceSource
    steps: tuple[TraceStep, ...]


@dataclass(frozen=True, slots=True)
class TraceEntry:
    kind: KnowledgeFSTraceEntryKind
    metadata: TraceMetadata
    name: str
    path: str
    resource_type: str | None
    target_id: str | None
    version: int | None


@dataclass(frozen=True, slots=True)
class TraceEntryPage:
    consistency_class: str | None
    data: tuple[TraceEntry, ...]
    next_cursor: str | None
    path: str
    preview: bool | None
    truncated: bool


# --- golden questions -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GoldenQuestion:
    id: str
    question: str
    annotation: str
    evidence_text: str
    expected_evidence_ids: tuple[str, ...]
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    status: KnowledgeFSGoldenQuestionStatus
    # Why the question is stale or paused; ``None`` otherwise.
    status_reason: KnowledgeFSGoldenQuestionStatusReason | None
    tags: tuple[str, ...]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class GoldenQuestionPage:
    data: tuple[GoldenQuestion, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class GoldenQuestionDraft:
    """A golden question to create."""

    question: str
    annotation: str
    evidence_text: str
    expected_evidence_ids: tuple[str, ...]
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    # The bad case the question was written from, if any.
    source_bad_case_id: str | None
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GoldenQuestionEdit:
    """New content of a golden question.

    ``evidence_text``, ``match_policy`` and ``expected_evidence_ids`` are ``None`` to leave the
    stored value as it is; an empty value replaces it.
    """

    question: str
    annotation: str
    tags: tuple[str, ...]
    source_bad_case_id: str | None
    evidence_text: str | None
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy | None
    expected_evidence_ids: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class EvidenceTextLookup:
    """Find passages of the knowledge base that say what ``evidence`` says."""

    evidence: str
    minimum_similarity: float
    top_k: int


@dataclass(frozen=True, slots=True)
class EvidenceNodeLookup:
    """Resolve passages of the knowledge base by their node ids."""

    node_ids: tuple[str, ...]
    minimum_similarity: float
    top_k: int


type EvidenceLookup = EvidenceTextLookup | EvidenceNodeLookup


@dataclass(frozen=True, slots=True)
class EvidenceCandidate:
    document_asset_id: str
    node_id: str
    page_number: int | None
    projection_id: str | None
    score: float | None
    section_path: tuple[str, ...]
    text: str


@dataclass(frozen=True, slots=True)
class EvidenceMatch:
    """Passages found for a lookup.

    For a node lookup ``evidence`` is empty and ``matched`` is false: the candidates are the
    resolved nodes themselves.
    """

    candidates: tuple[EvidenceCandidate, ...]
    evidence: str
    matched: bool


@dataclass(frozen=True, slots=True)
class GoldenQuestionImportRow:
    evidence: str
    question: str
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GoldenQuestionImport:
    """Rows to create golden questions from, matching each row's evidence text against the knowledge base."""

    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    minimum_similarity: float
    rows: tuple[GoldenQuestionImportRow, ...]


@dataclass(frozen=True, slots=True)
class GoldenQuestionImportItem:
    # The passage the row's evidence matched; ``None`` leaves the question a draft.
    expected_evidence_id: str | None
    question_id: str
    row_index: int
    similarity: float | None
    status: KnowledgeFSGoldenQuestionImportStatus


@dataclass(frozen=True, slots=True)
class GoldenQuestionImportResult:
    active_count: int
    draft_count: int
    items: tuple[GoldenQuestionImportItem, ...]


# --- bad cases ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BadCase:
    id: str
    question: str
    reason: str
    replay_run_id: str | None
    revision: int
    status: KnowledgeFSBadCaseStatus
    tags: tuple[str, ...]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class BadCasePage:
    data: tuple[BadCase, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class BadCaseReport:
    """A trace to file as a bad case."""

    reason: str
    tags: tuple[str, ...]
    trace_id: str


@dataclass(frozen=True, slots=True)
class BadCaseChange:
    """A status change of a bad case at ``expected_revision``; ``None`` fields are left as they are."""

    expected_revision: int
    reason: str | None
    replay_run_id: str | None
    status: KnowledgeFSBadCaseStatus
    tags: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class BadCaseTraceReference:
    trace_id: str


# --- replays --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class QualityReplayRequest:
    """Golden questions to run again.

    ``golden_question_ids`` is ``None`` to replay every active golden question. ``mode`` is
    ``None`` to use the knowledge base's default retrieval mode.
    """

    golden_question_ids: tuple[str, ...] | None
    mode: KnowledgeFSRetrievalMode | None


@dataclass(frozen=True, slots=True)
class QualityReplayFilter:
    limit: int
    cursor: str | None
    mode: KnowledgeFSRetrievalMode | None
    state: KnowledgeFSQualityReplayState | None


@dataclass(frozen=True, slots=True)
class ReplayEvidenceItem:
    available: bool
    document_name: str | None
    matched: bool
    ordinal: int
    page_number: int | None
    section_path: tuple[str, ...]
    text: str | None


@dataclass(frozen=True, slots=True)
class ReplayEvidenceDiff:
    # Present only when the replay was read with an evidence item selected.
    evidence_items: tuple[ReplayEvidenceItem, ...] | None
    expected_count: int
    matched_count: int
    missing_count: int
    retrieved_count: int


@dataclass(frozen=True, slots=True)
class ReplayMetrics:
    """Candidate counts per retrieval stage; a count is ``None`` when the stage did not run."""

    dense_candidates: int | None
    fts_candidates: int | None
    fused_candidates: int | None
    graph_expansion_candidates: int | None
    page_index_matched_nodes: int | None
    permission_filtered_candidates: int | None
    rerank_candidates: int | None
    score_threshold_filtered_candidates: int | None
    summary_candidates: int | None
    total_ms: float | None


@dataclass(frozen=True, slots=True)
class ReplayItemResult:
    evidence_diff: ReplayEvidenceDiff
    metrics: ReplayMetrics
    passed: bool


@dataclass(frozen=True, slots=True)
class ReplayItem:
    golden_question_id: str
    id: str
    match_policy: KnowledgeFSGoldenQuestionMatchPolicy
    ordinal: int
    question: str
    # ``None`` until the item has run.
    result: ReplayItemResult | None
    state: KnowledgeFSQualityReplayState


@dataclass(frozen=True, slots=True)
class ReplayEmbeddingProvenance:
    dimension: int
    model: str
    vector_space_id: str


@dataclass(frozen=True, slots=True)
class ReplayProjectionProvenance:
    projection_version: int


@dataclass(frozen=True, slots=True)
class ReplayRetrievalProvenance:
    profile_revision: int
    reasoning_model: str
    rerank_model: str | None


@dataclass(frozen=True, slots=True)
class ReplayProvenance:
    """The profile and index version the replay ran against."""

    embedding: ReplayEmbeddingProvenance | None
    projection: ReplayProjectionProvenance
    retrieval: ReplayRetrievalProvenance


@dataclass(frozen=True, slots=True)
class ReplaySummary:
    completed: int
    failed: int
    hit_rate: float
    passed: int
    total: int


@dataclass(frozen=True, slots=True)
class QualityReplay:
    attempt: int
    created_at: datetime
    error: str | None
    id: str
    items: tuple[ReplayItem, ...]
    knowledge_space_id: str
    mode: KnowledgeFSRetrievalMode
    provenance: ReplayProvenance
    revision: int
    state: KnowledgeFSQualityReplayState
    summary: ReplaySummary
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class QualityReplayPage:
    data: tuple[QualityReplay, ...]
    next_cursor: str | None


class QualityGateway(Protocol):
    """Quality operations of KnowledgeFS, each run under the grant issued for it."""

    def list_traces(self, *, grant: SpaceGrant, cursor: str | None, source: KnowledgeFSTraceSource | None) -> TracePage:
        """List recorded runs, newest first, optionally only those asked from ``source``."""
        ...

    def get_trace(self, *, grant: SpaceGrant, trace_id: str) -> AnswerTrace: ...

    def list_trace_entries(self, *, grant: SpaceGrant, trace_id: str, limit: int, cursor: str | None) -> TraceEntryPage:
        """List the part of the run's evidence bundle the granted operation names."""
        ...

    def list_golden_questions(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> GoldenQuestionPage: ...

    def create_golden_question(self, *, grant: SpaceGrant, draft: GoldenQuestionDraft) -> GoldenQuestion: ...

    def update_golden_question(
        self, *, grant: SpaceGrant, question_id: str, edit: GoldenQuestionEdit
    ) -> GoldenQuestion: ...

    def delete_golden_question(self, *, grant: SpaceGrant, question_id: str) -> None: ...

    def match_evidence(self, *, grant: SpaceGrant, lookup: EvidenceLookup) -> EvidenceMatch: ...

    def import_golden_questions(
        self, *, grant: SpaceGrant, rows: GoldenQuestionImport
    ) -> GoldenQuestionImportResult: ...

    def list_bad_cases(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> BadCasePage: ...

    def create_bad_case(self, *, grant: SpaceGrant, report: BadCaseReport) -> BadCase: ...

    def get_bad_case(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCase: ...

    def update_bad_case(self, *, grant: SpaceGrant, bad_case_id: str, change: BadCaseChange) -> BadCase:
        """Change the bad case; KnowledgeFS refuses the change when ``expected_revision`` is stale."""
        ...

    def get_bad_case_trace_reference(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCaseTraceReference: ...

    def create_replay(self, *, grant: SpaceGrant, request: QualityReplayRequest, idempotency_key: str) -> QualityReplay:
        """Queue a replay; repeating the call with the same ``idempotency_key`` returns the same replay."""
        ...

    def list_replays(self, *, grant: SpaceGrant, filters: QualityReplayFilter) -> QualityReplayPage: ...

    def get_replay(self, *, grant: SpaceGrant, run_id: str, evidence_item_id: str | None) -> QualityReplay:
        """Read a replay; with ``evidence_item_id`` the item's evidence passages are included."""
        ...
