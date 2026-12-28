"""Commands, results and the gateway of the Tidy use cases. KnowledgeFS owns scanning and review state."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.space_access.contracts import SpaceGrant

# The cursor of a findings page, as KnowledgeFS issues it; every transport refuses anything else.
TIDY_FINDING_CURSOR_PATTERN = r"^[a-f0-9]{64}$"


# The enums carry no docstring on purpose: pydantic would publish it as the schema description.
class TidyFindingStatus(StrEnum):
    OPEN = "open"
    DISMISSED = "dismissed"
    REVIEWED = "reviewed"
    DISABLED = "disabled"
    OUTDATED = "outdated"


class TidyFindingKind(StrEnum):
    DUPLICATE = "duplicate"
    SIMILAR = "similar"
    CONFLICT = "conflict"


class TidyScanState(StrEnum):
    PENDING = "pending"
    SCANNING = "scanning"
    COMPLETE = "complete"
    FAILED = "failed"


class TidySettingsError(StrEnum):
    SCAN_FAILED = "scan_failed"
    AUTHORIZATION_FAILED = "authorization_failed"
    MODEL_UNAVAILABLE = "model_unavailable"


class TidyFurtherActionName(StrEnum):
    DISMISS = "dismiss"
    REVIEW = "review"
    DISABLE_DOCUMENT = "disable_document"


class TidyActionName(StrEnum):
    DISMISS = "dismiss"
    REVIEW = "review"
    DISABLE_DOCUMENT = "disable_document"
    UNDO = "undo"
    ADOPT = "adopt"


@dataclass(frozen=True, slots=True)
class TidySettingsChange:
    """Turn Tidy or its conflict detection on or off against the settings revision the caller read."""

    enabled: bool
    conflicts: bool | None
    expected_revision: int
    acknowledge_token_usage: bool


@dataclass(frozen=True, slots=True)
class TidyFindingFilter:
    cursor: str | None = None
    status: TidyFindingStatus | None = None
    kind: TidyFindingKind | None = None


@dataclass(frozen=True, slots=True)
class TidyScanFilter:
    cursor: str | None = None
    state: TidyScanState | None = None


@dataclass(frozen=True, slots=True)
class TidyFurtherAction:
    """Another finding settled in the same transaction as the one the action addresses."""

    finding_id: str
    expected_revision: int
    action: TidyFurtherActionName
    document_id: str | None = None


@dataclass(frozen=True, slots=True)
class TidyAction:
    expected_revision: int
    action: TidyActionName
    document_id: str | None = None
    replacement: str | None = None
    also: tuple[TidyFurtherAction, ...] | None = None


@dataclass(frozen=True, slots=True)
class TidySettings:
    enabled: bool
    conflicts: bool
    revision: int
    last_error: TidySettingsError | None
    updated_at: str


@dataclass(frozen=True, slots=True)
class TidyFindingCount:
    status: TidyFindingStatus
    kind: TidyFindingKind
    count: int


@dataclass(frozen=True, slots=True)
class TidyDocumentProgress:
    pending: int
    scanning: int
    complete: int
    failed: int


@dataclass(frozen=True, slots=True)
class TidyCurrentScan:
    """How far the scanner is through the document it is scanning now."""

    document_id: str
    title: str
    passages_done: int
    passages_total: int


@dataclass(frozen=True, slots=True)
class TidySummary:
    findings: tuple[TidyFindingCount, ...]
    documents: TidyDocumentProgress
    model_calls: int
    current: TidyCurrentScan | None


@dataclass(frozen=True, slots=True)
class TidyEvidence:
    document_id: str
    revision: int
    title: str
    chunk_id: str
    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class TidyFinding:
    id: str
    kind: TidyFindingKind
    left: TidyEvidence
    right: TidyEvidence
    reason: str
    similarity: float | None
    status: TidyFindingStatus
    revision: int
    action_id: str | None
    created_at: str
    stale: bool


@dataclass(frozen=True, slots=True)
class TidyDocumentCard:
    """What the review page shows about a document a finding quotes."""

    title: str
    mime_type: str
    size_bytes: int
    published_at: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class TidyFindingPage:
    items: tuple[TidyFinding, ...]
    next_cursor: str | None
    # Keyed by document id; empty for KnowledgeFS releases before document cards existed.
    documents: Mapping[str, TidyDocumentCard] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TidyScan:
    document_id: str
    title: str
    state: TidyScanState
    windows: int
    model_calls: int
    error: str | None


@dataclass(frozen=True, slots=True)
class TidyScanPage:
    items: tuple[TidyScan, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class TidyRetryResult:
    resumed: int


class TidyGateway(Protocol):
    """Tidy operations of the remote KnowledgeFS service, each run under a grant for that operation.

    Every method raises ``KnowledgeFSRemoteReplyInvalidError`` when KnowledgeFS answers outside the
    operation's contract, and the remote errors of ``services.knowledge_fs.errors`` otherwise.
    """

    def get_settings(self, *, grant: SpaceGrant) -> TidySettings: ...

    def update_settings(self, *, grant: SpaceGrant, change: TidySettingsChange) -> TidySettings: ...

    def get_summary(self, *, grant: SpaceGrant) -> TidySummary: ...

    def list_findings(self, *, grant: SpaceGrant, filters: TidyFindingFilter) -> TidyFindingPage: ...

    def list_scans(self, *, grant: SpaceGrant, filters: TidyScanFilter) -> TidyScanPage: ...

    def act_on_finding(self, *, grant: SpaceGrant, finding_id: str, action: TidyAction) -> TidyFinding: ...

    def retry_scans(self, *, grant: SpaceGrant) -> TidyRetryResult: ...
