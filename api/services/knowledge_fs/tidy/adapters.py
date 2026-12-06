"""Tidy over the remote KnowledgeFS service: request bodies out, validated replies in."""

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.tidy.contracts import (
    TidyAction,
    TidyFinding,
    TidyFindingFilter,
    TidyFindingKind,
    TidyFindingPage,
    TidyFindingStatus,
    TidyFurtherAction,
    TidyRetryResult,
    TidyScanFilter,
    TidyScanPage,
    TidyScanState,
    TidySettings,
    TidySettingsChange,
    TidySettingsError,
    TidySummary,
)


class _Reply(BaseModel):
    """A KnowledgeFS reply body: camelCase on the wire, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=to_camel, extra="ignore")


class _SettingsReply(_Reply):
    enabled: bool
    conflicts: bool
    revision: int
    last_error: TidySettingsError | None
    updated_at: str


class _FindingCountReply(_Reply):
    status: TidyFindingStatus
    kind: TidyFindingKind
    count: int


class _DocumentProgressReply(_Reply):
    pending: int
    scanning: int
    complete: int
    failed: int


class _CurrentScanReply(_Reply):
    document_id: str
    title: str
    passages_done: int
    passages_total: int


class _SummaryReply(_Reply):
    findings: list[_FindingCountReply]
    documents: _DocumentProgressReply
    model_calls: int
    current: _CurrentScanReply | None = None


class _EvidenceReply(_Reply):
    document_id: str
    revision: int
    title: str
    chunk_id: str
    start: int
    end: int
    text: str


class _FindingReply(_Reply):
    id: str
    kind: TidyFindingKind
    left: _EvidenceReply
    right: _EvidenceReply
    reason: str
    similarity: float | None
    status: TidyFindingStatus
    revision: int
    action_id: str | None
    created_at: str
    stale: bool = False


class _DocumentCardReply(_Reply):
    title: str
    mime_type: str
    size_bytes: int
    published_at: str
    enabled: bool


class _FindingPageReply(_Reply):
    items: list[_FindingReply]
    next_cursor: str | None
    # Absent from KnowledgeFS releases before document cards existed.
    documents: dict[str, _DocumentCardReply] = Field(default_factory=dict)


class _ScanReply(_Reply):
    document_id: str
    title: str
    state: TidyScanState
    windows: int
    model_calls: int
    error: str | None


class _ScanPageReply(_Reply):
    items: list[_ScanReply]
    next_cursor: str | None


class _RetryReply(_Reply):
    resumed: int


_SETTINGS = TypeAdapter(TidySettings)
_SUMMARY = TypeAdapter(TidySummary)
_FINDING = TypeAdapter(TidyFinding)
_FINDING_PAGE = TypeAdapter(TidyFindingPage)
_SCAN_PAGE = TypeAdapter(TidyScanPage)
_RETRY = TypeAdapter(TidyRetryResult)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump())
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid Tidy reply") from error


def _optional(*items: tuple[str, JsonValue]) -> dict[str, JsonValue]:
    """A request body without the fields the caller left unset; KnowledgeFS refuses explicit nulls."""
    return {name: value for name, value in items if value is not None}


def _further_action_body(action: TidyFurtherAction) -> JsonValue:
    return _optional(
        ("findingId", action.finding_id),
        ("expectedRevision", action.expected_revision),
        ("action", action.action.value),
        ("documentId", action.document_id),
    )


class RemoteTidyGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def get_settings(self, *, grant: SpaceGrant) -> TidySettings:
        return _read(_SettingsReply, _SETTINGS, self._remote.json(grant=grant))

    def update_settings(self, *, grant: SpaceGrant, change: TidySettingsChange) -> TidySettings:
        body = _optional(
            ("enabled", change.enabled),
            ("conflicts", change.conflicts),
            ("expectedRevision", change.expected_revision),
            ("acknowledgeTokenUsage", change.acknowledge_token_usage),
        )
        return _read(_SettingsReply, _SETTINGS, self._remote.json(grant=grant, payload=body))

    def get_summary(self, *, grant: SpaceGrant) -> TidySummary:
        return _read(_SummaryReply, _SUMMARY, self._remote.json(grant=grant))

    def list_findings(self, *, grant: SpaceGrant, filters: TidyFindingFilter) -> TidyFindingPage:
        query = _query(("cursor", filters.cursor), ("status", filters.status), ("kind", filters.kind))
        return _read(_FindingPageReply, _FINDING_PAGE, self._remote.json(grant=grant, query=query))

    def list_scans(self, *, grant: SpaceGrant, filters: TidyScanFilter) -> TidyScanPage:
        query = _query(("cursor", filters.cursor), ("state", filters.state))
        return _read(_ScanPageReply, _SCAN_PAGE, self._remote.json(grant=grant, query=query))

    def act_on_finding(self, *, grant: SpaceGrant, finding_id: str, action: TidyAction) -> TidyFinding:
        body = _optional(
            ("expectedRevision", action.expected_revision),
            ("action", action.action.value),
            ("documentId", action.document_id),
            ("replacement", action.replacement),
            ("also", None if action.also is None else [_further_action_body(further) for further in action.also]),
        )
        reply = self._remote.json(grant=grant, payload=body, path_parameters=(("findingId", finding_id),))
        return _read(_FindingReply, _FINDING, reply)

    def retry_scans(self, *, grant: SpaceGrant) -> TidyRetryResult:
        return _read(_RetryReply, _RETRY, self._remote.json(grant=grant))


def _query(*items: tuple[str, str | None]) -> tuple[tuple[str, str], ...]:
    return tuple((name, str(value)) for name, value in items if value is not None)
