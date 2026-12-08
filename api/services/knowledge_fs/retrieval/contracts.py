"""Retrieval on an Agent Knowledge Base: streamed queries and research tasks.

A query streams its answer: the console is admitted first and then opens the event stream with
the short-lived capability it was given. A research task runs in the background; the console
plans it, starts it, reads its state and partial evidence, cancels it, or follows its events.

Records hold what KnowledgeFS reported, already validated. ``RetrievalGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.documents.contracts import PublicFailure
from services.knowledge_fs.query_image_previews.contracts import QueryImage
from services.knowledge_fs.space_access.contracts import SpaceGrant

type FreeFormObject = dict[str, object]


class KnowledgeFSResearchTaskStage(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    RETRIEVING = "retrieving"
    ANALYZING = "analyzing"
    GENERATING = "generating"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class KnowledgeFSRequestedRetrievalMode(StrEnum):
    """The retrieval mode a run was asked with; ``auto`` leaves the choice to KnowledgeFS."""

    AUTO = "auto"
    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSResolvedRetrievalMode(StrEnum):
    """The retrieval mode KnowledgeFS chose for a run."""

    DEEP = "deep"
    FAST = "fast"
    RESEARCH = "research"


class KnowledgeFSQueryLanguage(StrEnum):
    CJK = "cjk"
    LATIN = "latin"
    MIXED_CJK_LATIN = "mixed-cjk-latin"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class ResearchTaskLimits:
    """Upper bounds of one research task; ``None`` leaves a bound to KnowledgeFS."""

    max_retrieval_steps: int | None = None
    max_scanned_resources: int | None = None
    max_tool_calls: int | None = None
    timeout_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ResearchTask:
    """One research task as KnowledgeFS reports it; times are Unix seconds."""

    id: str
    knowledge_space_id: str
    query: str
    query_images: tuple[QueryImage, ...]
    budget_usd: float | None
    completed_at: float | None
    cost: FreeFormObject
    limits: ResearchTaskLimits | None
    stage: KnowledgeFSResearchTaskStage
    mode: KnowledgeFSRequestedRetrievalMode | None
    top_k: int | None
    metadata: FreeFormObject
    error: str | None
    failure: PublicFailure | None
    created_at: float
    updated_at: float


@dataclass(frozen=True, slots=True)
class ResearchTaskPage:
    data: tuple[ResearchTask, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ResearchTaskPartial:
    """Evidence a running research task has gathered so far, in ``sequence`` order."""

    answer: str | None
    evidence_bundle: FreeFormObject
    knowledge_space_id: str
    research_task_job_id: str
    sequence: int


@dataclass(frozen=True, slots=True)
class ResearchTaskPartialPage:
    data: tuple[ResearchTaskPartial, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ResearchTaskPlanBudget:
    budget_usd: float | None
    exceeds_budget: bool
    remaining_budget_usd: float | None


@dataclass(frozen=True, slots=True)
class RetrievalPlan:
    dense_top_k: int
    fts_top_k: int
    fusion_limit: int
    query_language: KnowledgeFSQueryLanguage
    requested_mode: KnowledgeFSRequestedRetrievalMode
    rerank_candidate_limit: int
    resolved_mode: KnowledgeFSResolvedRetrievalMode
    strategy_version: str
    top_k: int


@dataclass(frozen=True, slots=True)
class QueryImageReference:
    upload_file_id: str


@dataclass(frozen=True, slots=True)
class ResearchTaskPlan:
    """What a research task would do and cost, worked out without running it."""

    budget: ResearchTaskPlanBudget
    estimates: FreeFormObject
    knowledge_space_id: str
    query: str
    query_images: tuple[QueryImageReference, ...]
    retrieval_plan: RetrievalPlan
    steps: tuple[FreeFormObject, ...]
    strategy_version: str


@dataclass(frozen=True, slots=True)
class ResearchTaskRequest:
    """A research task to start; ``query`` or ``query_image_ids`` is set, both already validated."""

    query: str | None
    query_image_ids: tuple[str, ...]
    mode: KnowledgeFSRequestedRetrievalMode | None
    top_k: int | None
    budget_usd: float | None
    limits: ResearchTaskLimits | None
    metadata: FreeFormObject


@dataclass(frozen=True, slots=True)
class ResearchTaskPlanRequest:
    """A research task to plan without running it."""

    query: str | None
    query_image_ids: tuple[str, ...]
    budget_usd: float | None
    mode: KnowledgeFSRequestedRetrievalMode | None
    top_k: int | None


@dataclass(frozen=True, slots=True)
class StreamAdmission:
    """A short-lived capability to open one event stream of a knowledge base."""

    knowledge_space_id: str
    capability_token: str = field(repr=False)
    trace_id: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StreamCredentials:
    """The capability and trace a client presents to open an admitted event stream."""

    capability_token: str = field(repr=False)
    trace_id: str


@dataclass(frozen=True, slots=True)
class EventStream:
    """An open KnowledgeFS event stream; ``close`` releases it once the chunks are read or abandoned."""

    status_code: int
    headers: tuple[tuple[str, str], ...]
    chunks: Iterator[bytes]
    close: Callable[[], None]


@dataclass(frozen=True, slots=True)
class AdmittedQuery:
    """A query the console was admitted for, as the client sends it to open the answer stream."""

    knowledge_space_id: str
    query: str | None
    query_image_ids: tuple[str, ...]
    mode: KnowledgeFSRequestedRetrievalMode | None
    active_document_ids: tuple[str, ...]
    active_entity_ids: tuple[str, ...]
    session_id: str | None


@dataclass(frozen=True, slots=True)
class ResearchTaskEventsRequest:
    task_id: str
    knowledge_space_id: str
    cursor: str | None
    limit: int


class QueryImageReferences(Protocol):
    def check(self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool) -> None:
        """Check that the account may ask with these uploaded images; ``mark_used`` records them as used.

        Raises ``QueryImageNotFoundError``, ``QueryImageTooLargeError`` or ``QueryImageRejectedError``.
        """
        ...


class RetrievalGateway(Protocol):
    def list_research_tasks(self, *, grant: SpaceGrant, cursor: str | None) -> ResearchTaskPage: ...

    def create_research_task(self, *, grant: SpaceGrant, request: ResearchTaskRequest) -> ResearchTask: ...

    def plan_research_task(self, *, grant: SpaceGrant, request: ResearchTaskPlanRequest) -> ResearchTaskPlan: ...

    def get_research_task(self, *, grant: SpaceGrant, task_id: str) -> ResearchTask: ...

    def cancel_research_task(self, *, grant: SpaceGrant, task_id: str) -> ResearchTask: ...

    def list_research_task_partials(
        self, *, grant: SpaceGrant, task_id: str, cursor: str | None, limit: int
    ) -> ResearchTaskPartialPage: ...


class RetrievalStreams(Protocol):
    def open_query(self, *, credentials: StreamCredentials, query: AdmittedQuery) -> EventStream: ...

    def open_research_task_events(
        self, *, credentials: StreamCredentials, request: ResearchTaskEventsRequest
    ) -> EventStream: ...
