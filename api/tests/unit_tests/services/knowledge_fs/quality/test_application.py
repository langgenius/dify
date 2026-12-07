"""Quality use cases: which operation each asks for, on which resource, and what it forwards."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from machinery.context import RequestContext
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.quality.contracts import (
    AnswerTrace,
    BadCase,
    BadCaseChange,
    BadCasePage,
    BadCaseReport,
    BadCaseTraceReference,
    EvidenceLookup,
    EvidenceMatch,
    EvidenceTextLookup,
    GoldenQuestion,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportResult,
    GoldenQuestionPage,
    KnowledgeFSBadCaseStatus,
    KnowledgeFSGoldenQuestionMatchPolicy,
    KnowledgeFSQualityReplayState,
    KnowledgeFSTraceMode,
    KnowledgeFSTraceSource,
    QualityReplay,
    QualityReplayFilter,
    QualityReplayPage,
    QualityReplayRequest,
    TraceEntryPage,
    TraceEntryView,
    TracePage,
    TraceProfile,
    TraceScores,
    TraceSummary,
)
from services.knowledge_fs.query_image_previews.contracts import QueryImage, QueryImagePreview
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess, space_grant
from tests.unit_tests.controllers.console.knowledge_fs import quality_cases as cases

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "space-1"
Operation = KnowledgeFSOperation
DRAFT = GoldenQuestionDraft(
    question="q",
    annotation="",
    evidence_text="",
    expected_evidence_ids=(),
    match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ALL,
    source_bad_case_id=None,
    tags=(),
)
EDIT = GoldenQuestionEdit(
    question="q",
    annotation="",
    tags=(),
    source_bad_case_id=None,
    evidence_text=None,
    match_policy=None,
    expected_evidence_ids=None,
)
LOOKUP = EvidenceTextLookup(evidence="e", minimum_similarity=0.7, top_k=5)
ROWS = GoldenQuestionImport(match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ANY, minimum_similarity=0.7, rows=())
REPORT = BadCaseReport(reason="r", tags=(), trace_id="trace-9")
CHANGE = BadCaseChange(
    expected_revision=1, reason=None, replay_run_id=None, status=KnowledgeFSBadCaseStatus.FIXED, tags=None
)
REPLAY_REQUEST = QualityReplayRequest(golden_question_ids=None, mode=KnowledgeFSRetrievalMode.DEEP)
FILTER = QualityReplayFilter(limit=20, cursor="c", mode=None, state=KnowledgeFSQualityReplayState.RUNNING)
PREVIEW = QueryImagePreview(name="diagram.png", mime_type="image/png", byte_size=7, preview_url="https://f/1")


def _trace(trace_id: str, *file_ids: str) -> TraceSummary:
    return TraceSummary(
        id=trace_id,
        completed=True,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        duration_ms=None,
        evidence_bundle_id=None,
        evidence_state=None,
        final_score=None,
        mode=KnowledgeFSTraceMode.AUTO,
        open_bad_case_id=None,
        profile=TraceProfile(None, None, None, None, None, None, None),
        query="q",
        query_images=tuple(QueryImage(upload_file_id=file_id) for file_id in file_ids),
        result_count=0,
        scores=TraceScores(final=None, rerank=None, retrieval=None),
        source=KnowledgeFSTraceSource.AGENT,
        stages=(),
    )


ANSWER_TRACE = AnswerTrace(
    created_at=datetime(2026, 1, 1, tzinfo=UTC),
    evidence_bundle_id=None,
    id="trace-9",
    knowledge_space_id="ks-1",
    mode=KnowledgeFSTraceMode.FAST,
    query="q",
    query_images=(QueryImage(upload_file_id="file-1"), QueryImage(upload_file_id="file-2")),
    source=KnowledgeFSTraceSource.WORKFLOW,
    steps=(),
)


NO_TRACES = TracePage(data=(), next_cursor=None)


@dataclass(frozen=True)
class Records:
    """One record of each kind the gateway returns, read from the replies of ``quality_cases``."""

    entries: TraceEntryPage
    questions: GoldenQuestionPage
    question: GoldenQuestion
    match: EvidenceMatch
    imported: GoldenQuestionImportResult
    bad_cases: BadCasePage
    bad_case: BadCase
    reference: BadCaseTraceReference
    replay: QualityReplay
    replays: QualityReplayPage


def _records() -> Records:
    remote = RecordingRemote()
    gateway = RemoteQualityGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote))

    def read[RecordT](
        reply: JsonValue, operation: KnowledgeFSOperation, call: Callable[[SpaceGrant], RecordT]
    ) -> RecordT:
        remote.reply = reply
        return call(space_grant(operation))

    return Records(
        entries=read(
            cases.TRACE_ENTRIES,
            Operation.LIST_TRACE_EVIDENCE,
            lambda grant: gateway.list_trace_entries(grant=grant, trace_id="t", limit=1, cursor=None),
        ),
        questions=read(
            cases.QUESTION_PAGE,
            Operation.LIST_GOLDEN_QUESTIONS,
            lambda grant: gateway.list_golden_questions(grant=grant, limit=1, cursor=None),
        ),
        question=read(
            cases.QUESTION_REPLY,
            Operation.CREATE_GOLDEN_QUESTION,
            lambda grant: gateway.create_golden_question(grant=grant, draft=DRAFT),
        ),
        match=read(
            cases.TEXT_MATCH,
            Operation.MATCH_GOLDEN_QUESTION_EVIDENCE,
            lambda grant: gateway.match_evidence(grant=grant, lookup=LOOKUP),
        ),
        imported=read(
            cases.IMPORT_REPLY,
            Operation.BULK_IMPORT_GOLDEN_QUESTIONS,
            lambda grant: gateway.import_golden_questions(grant=grant, rows=ROWS),
        ),
        bad_cases=read(
            cases.BAD_CASE_PAGE,
            Operation.LIST_QUALITY_BAD_CASES,
            lambda grant: gateway.list_bad_cases(grant=grant, limit=1, cursor=None),
        ),
        bad_case=read(
            cases.BAD_CASE_REPLY,
            Operation.GET_QUALITY_BAD_CASE,
            lambda grant: gateway.get_bad_case(grant=grant, bad_case_id="b"),
        ),
        reference=read(
            {"traceId": "trace-9"},
            Operation.GET_QUALITY_BAD_CASE_TRACE_REFERENCE,
            lambda grant: gateway.get_bad_case_trace_reference(grant=grant, bad_case_id="b"),
        ),
        replay=read(
            cases.REPLAY_REPLY,
            Operation.GET_QUALITY_REPLAY,
            lambda grant: gateway.get_replay(grant=grant, run_id="r", evidence_item_id=None),
        ),
        replays=read(
            cases.REPLAY_PAGE,
            Operation.LIST_QUALITY_REPLAYS,
            lambda grant: gateway.list_replays(grant=grant, filters=FILTER),
        ),
    )


RECORDS = _records()


@dataclass
class RecordingQualityGateway:
    """Answers each operation with a record of its kind and records the call with the granted operation."""

    trace_page: TracePage = NO_TRACES
    answer_trace: AnswerTrace = ANSWER_TRACE
    calls: list[tuple[str, KnowledgeFSOperation, dict[str, object]]] = field(default_factory=list)

    def _record(self, name: str, grant: SpaceGrant, **arguments: object) -> None:
        self.calls.append((name, grant.operation, arguments))

    def list_traces(self, *, grant: SpaceGrant, cursor: str | None, source: KnowledgeFSTraceSource | None) -> TracePage:
        self._record("list_traces", grant, cursor=cursor, source=source)
        return self.trace_page

    def get_trace(self, *, grant: SpaceGrant, trace_id: str) -> AnswerTrace:
        self._record("get_trace", grant, trace_id=trace_id)
        return self.answer_trace

    def list_trace_entries(self, *, grant: SpaceGrant, trace_id: str, limit: int, cursor: str | None) -> TraceEntryPage:
        self._record("list_trace_entries", grant, trace_id=trace_id, limit=limit, cursor=cursor)
        return RECORDS.entries

    def list_golden_questions(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> GoldenQuestionPage:
        self._record("list_golden_questions", grant, limit=limit, cursor=cursor)
        return RECORDS.questions

    def create_golden_question(self, *, grant: SpaceGrant, draft: GoldenQuestionDraft) -> GoldenQuestion:
        self._record("create_golden_question", grant, draft=draft)
        return RECORDS.question

    def update_golden_question(
        self, *, grant: SpaceGrant, question_id: str, edit: GoldenQuestionEdit
    ) -> GoldenQuestion:
        self._record("update_golden_question", grant, question_id=question_id, edit=edit)
        return RECORDS.question

    def delete_golden_question(self, *, grant: SpaceGrant, question_id: str) -> None:
        self._record("delete_golden_question", grant, question_id=question_id)

    def match_evidence(self, *, grant: SpaceGrant, lookup: EvidenceLookup) -> EvidenceMatch:
        self._record("match_evidence", grant, lookup=lookup)
        return RECORDS.match

    def import_golden_questions(self, *, grant: SpaceGrant, rows: GoldenQuestionImport) -> GoldenQuestionImportResult:
        self._record("import_golden_questions", grant, rows=rows)
        return RECORDS.imported

    def list_bad_cases(self, *, grant: SpaceGrant, limit: int, cursor: str | None) -> BadCasePage:
        self._record("list_bad_cases", grant, limit=limit, cursor=cursor)
        return RECORDS.bad_cases

    def create_bad_case(self, *, grant: SpaceGrant, report: BadCaseReport) -> BadCase:
        self._record("create_bad_case", grant, report=report)
        return RECORDS.bad_case

    def get_bad_case(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCase:
        self._record("get_bad_case", grant, bad_case_id=bad_case_id)
        return RECORDS.bad_case

    def update_bad_case(self, *, grant: SpaceGrant, bad_case_id: str, change: BadCaseChange) -> BadCase:
        self._record("update_bad_case", grant, bad_case_id=bad_case_id, change=change)
        return RECORDS.bad_case

    def get_bad_case_trace_reference(self, *, grant: SpaceGrant, bad_case_id: str) -> BadCaseTraceReference:
        self._record("get_bad_case_trace_reference", grant, bad_case_id=bad_case_id)
        return RECORDS.reference

    def create_replay(self, *, grant: SpaceGrant, request: QualityReplayRequest, idempotency_key: str) -> QualityReplay:
        self._record("create_replay", grant, request=request, idempotency_key=idempotency_key)
        return RECORDS.replay

    def list_replays(self, *, grant: SpaceGrant, filters: QualityReplayFilter) -> QualityReplayPage:
        self._record("list_replays", grant, filters=filters)
        return RECORDS.replays

    def get_replay(self, *, grant: SpaceGrant, run_id: str, evidence_item_id: str | None) -> QualityReplay:
        self._record("get_replay", grant, run_id=run_id, evidence_item_id=evidence_item_id)
        return RECORDS.replay


@dataclass
class RecordingPreviews:
    known: dict[str, QueryImagePreview] = field(default_factory=dict)
    requests: list[tuple[str, str, list[str]]] = field(default_factory=list)

    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        self.requests.append((workspace_id, account_id, list(upload_file_ids)))
        return self.known


@dataclass
class Quality:
    service: QualityService
    access: RecordingSpaceAccess
    gateway: RecordingQualityGateway
    previews: RecordingPreviews


def _quality(
    *,
    trace_page: TracePage = NO_TRACES,
    refusal: Exception | None = None,
) -> Quality:
    access = RecordingSpaceAccess(refusal=refusal)
    gateway = RecordingQualityGateway(trace_page=trace_page)
    previews = RecordingPreviews(known={"file-1": PREVIEW})
    service = QualityService(space_access=access, gateway=gateway, query_image_previews=previews)
    return Quality(service=service, access=access, gateway=gateway, previews=previews)


UseCase = Callable[[QualityService], object]
# Each use case with the operation it must be granted, the resource the grant is bound to, and the gateway call.
FORWARDED: dict[str, tuple[UseCase, KnowledgeFSOperation, str | None, str, dict[str, object]]] = {
    "trace_evidence": (
        lambda s: s.list_trace_entries(
            context=CONTEXT, control_space_id=SPACE, trace_id="t", view=TraceEntryView.EVIDENCE, limit=9, cursor="c"
        ),
        Operation.LIST_TRACE_EVIDENCE,
        "t",
        "list_trace_entries",
        {"trace_id": "t", "limit": 9, "cursor": "c"},
    ),
    "trace_conflicts": (
        lambda s: s.list_trace_entries(
            context=CONTEXT, control_space_id=SPACE, trace_id="t", view=TraceEntryView.CONFLICTS, limit=9, cursor=None
        ),
        Operation.LIST_TRACE_CONFLICTS,
        "t",
        "list_trace_entries",
        {"trace_id": "t", "limit": 9, "cursor": None},
    ),
    "trace_missing": (
        lambda s: s.list_trace_entries(
            context=CONTEXT, control_space_id=SPACE, trace_id="t", view=TraceEntryView.MISSING, limit=9, cursor=None
        ),
        Operation.LIST_TRACE_MISSING,
        "t",
        "list_trace_entries",
        {"trace_id": "t", "limit": 9, "cursor": None},
    ),
    "questions": (
        lambda s: s.list_golden_questions(context=CONTEXT, control_space_id=SPACE, limit=5, cursor="c"),
        Operation.LIST_GOLDEN_QUESTIONS,
        None,
        "list_golden_questions",
        {"limit": 5, "cursor": "c"},
    ),
    "question_create": (
        lambda s: s.create_golden_question(context=CONTEXT, control_space_id=SPACE, draft=DRAFT),
        Operation.CREATE_GOLDEN_QUESTION,
        None,
        "create_golden_question",
        {"draft": DRAFT},
    ),
    "question_update": (
        lambda s: s.update_golden_question(context=CONTEXT, control_space_id=SPACE, question_id="q-1", edit=EDIT),
        Operation.UPDATE_GOLDEN_QUESTION,
        "q-1",
        "update_golden_question",
        {"question_id": "q-1", "edit": EDIT},
    ),
    "question_delete": (
        lambda s: s.delete_golden_question(context=CONTEXT, control_space_id=SPACE, question_id="q-1"),
        Operation.DELETE_GOLDEN_QUESTION,
        "q-1",
        "delete_golden_question",
        {"question_id": "q-1"},
    ),
    "evidence": (
        lambda s: s.match_evidence(context=CONTEXT, control_space_id=SPACE, lookup=LOOKUP),
        Operation.MATCH_GOLDEN_QUESTION_EVIDENCE,
        None,
        "match_evidence",
        {"lookup": LOOKUP},
    ),
    "import": (
        lambda s: s.import_golden_questions(context=CONTEXT, control_space_id=SPACE, rows=ROWS),
        Operation.BULK_IMPORT_GOLDEN_QUESTIONS,
        None,
        "import_golden_questions",
        {"rows": ROWS},
    ),
    "bad_cases": (
        lambda s: s.list_bad_cases(context=CONTEXT, control_space_id=SPACE, limit=5, cursor=None),
        Operation.LIST_QUALITY_BAD_CASES,
        None,
        "list_bad_cases",
        {"limit": 5, "cursor": None},
    ),
    "bad_case_create": (
        lambda s: s.create_bad_case(context=CONTEXT, control_space_id=SPACE, report=REPORT),
        Operation.CREATE_QUALITY_BAD_CASE,
        None,
        "create_bad_case",
        {"report": REPORT},
    ),
    "bad_case": (
        lambda s: s.get_bad_case(context=CONTEXT, control_space_id=SPACE, bad_case_id="b-1"),
        Operation.GET_QUALITY_BAD_CASE,
        "b-1",
        "get_bad_case",
        {"bad_case_id": "b-1"},
    ),
    "bad_case_update": (
        lambda s: s.update_bad_case(context=CONTEXT, control_space_id=SPACE, bad_case_id="b-1", change=CHANGE),
        Operation.UPDATE_QUALITY_BAD_CASE,
        "b-1",
        "update_bad_case",
        {"bad_case_id": "b-1", "change": CHANGE},
    ),
    "bad_case_trace_reference": (
        lambda s: s.get_bad_case_trace_reference(context=CONTEXT, control_space_id=SPACE, bad_case_id="b-1"),
        Operation.GET_QUALITY_BAD_CASE_TRACE_REFERENCE,
        "b-1",
        "get_bad_case_trace_reference",
        {"bad_case_id": "b-1"},
    ),
    "replay_create": (
        lambda s: s.create_replay(
            context=CONTEXT, control_space_id=SPACE, request=REPLAY_REQUEST, idempotency_key="key-00001"
        ),
        Operation.CREATE_QUALITY_REPLAY,
        None,
        "create_replay",
        {"request": REPLAY_REQUEST, "idempotency_key": "key-00001"},
    ),
    "replays": (
        lambda s: s.list_replays(context=CONTEXT, control_space_id=SPACE, filters=FILTER),
        Operation.LIST_QUALITY_REPLAYS,
        None,
        "list_replays",
        {"filters": FILTER},
    ),
    "replay": (
        lambda s: s.get_replay(context=CONTEXT, control_space_id=SPACE, run_id="r-1", evidence_item_id="item-1"),
        Operation.GET_QUALITY_REPLAY,
        "r-1",
        "get_replay",
        {"run_id": "r-1", "evidence_item_id": "item-1"},
    ),
}
TRACE_READS: dict[str, UseCase] = {
    "traces": lambda s: s.list_traces(context=CONTEXT, control_space_id=SPACE, cursor=None, source=None),
    "trace": lambda s: s.get_trace(context=CONTEXT, control_space_id=SPACE, trace_id="t"),
}
# What the gateway fake answers each forwarded call with; the use case must hand it back untouched.
ANSWERS: dict[str, object] = {
    "list_trace_entries": RECORDS.entries,
    "list_golden_questions": RECORDS.questions,
    "create_golden_question": RECORDS.question,
    "update_golden_question": RECORDS.question,
    "delete_golden_question": None,
    "match_evidence": RECORDS.match,
    "import_golden_questions": RECORDS.imported,
    "list_bad_cases": RECORDS.bad_cases,
    "create_bad_case": RECORDS.bad_case,
    "get_bad_case": RECORDS.bad_case,
    "update_bad_case": RECORDS.bad_case,
    "get_bad_case_trace_reference": RECORDS.reference,
    "create_replay": RECORDS.replay,
    "list_replays": RECORDS.replays,
    "get_replay": RECORDS.replay,
}


@pytest.mark.parametrize("name", sorted(FORWARDED))
def test_use_case_forwards_under_a_grant_for_its_operation_and_resource(name: str) -> None:
    use_case, operation, resource_id, gateway_call, arguments = FORWARDED[name]
    quality = _quality()

    result = use_case(quality.service)

    assert result == ANSWERS[gateway_call]
    assert quality.access.asked == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "operation": operation,
            "resource_id": resource_id,
        }
    ]
    assert quality.gateway.calls == [(gateway_call, operation, arguments)]
    assert quality.previews.requests == []


@pytest.mark.parametrize("name", sorted({**FORWARDED, **TRACE_READS}))
def test_refused_use_case_forwards_nothing(name: str) -> None:
    use_case = FORWARDED[name][0] if name in FORWARDED else TRACE_READS[name]
    quality = _quality(refusal=KnowledgeFSAccessDeniedError())

    with pytest.raises(KnowledgeFSAccessDeniedError):
        use_case(quality.service)

    assert quality.gateway.calls == []
    assert quality.previews.requests == []


def test_trace_list_loads_previews_once_and_gives_each_trace_its_own_images() -> None:
    page = TracePage(
        data=(_trace("t-1", "file-1", "file-2"), _trace("t-2"), _trace("t-3", "file-1")), next_cursor="next"
    )
    quality = _quality(trace_page=page)

    shown = quality.service.list_traces(
        context=CONTEXT, control_space_id=SPACE, cursor="c", source=KnowledgeFSTraceSource.MCP
    )

    assert quality.access.asked[0]["operation"] is Operation.LIST_TRACES
    assert quality.access.asked[0]["resource_id"] is None
    assert quality.gateway.calls == [
        ("list_traces", Operation.LIST_TRACES, {"cursor": "c", "source": KnowledgeFSTraceSource.MCP})
    ]
    assert quality.previews.requests == [("ws-1", "account-1", ["file-1", "file-2", "file-1"])]
    assert shown.next_cursor == "next"
    assert [[image.preview_url for image in trace.query_images] for trace in shown.data] == [
        ["https://f/1", None],
        [],
        ["https://f/1"],
    ]
    assert [trace.id for trace in shown.data] == ["t-1", "t-2", "t-3"]


def test_trace_list_without_images_loads_no_previews() -> None:
    page = TracePage(data=(_trace("t-1"),), next_cursor=None)
    quality = _quality(trace_page=page)

    assert quality.service.list_traces(context=CONTEXT, control_space_id=SPACE, cursor=None, source=None) == page
    assert quality.previews.requests == []


def test_trace_is_read_under_a_grant_for_that_trace_and_shown_with_previews() -> None:
    quality = _quality()

    trace = quality.service.get_trace(context=CONTEXT, control_space_id=SPACE, trace_id="trace-9")

    assert quality.access.asked[0]["operation"] is Operation.GET_TRACE
    assert quality.access.asked[0]["resource_id"] == "trace-9"
    assert quality.gateway.calls == [("get_trace", Operation.GET_TRACE, {"trace_id": "trace-9"})]
    assert quality.previews.requests == [("ws-1", "account-1", ["file-1", "file-2"])]
    assert trace == replace(
        ANSWER_TRACE,
        query_images=(
            QueryImage(
                upload_file_id="file-1",
                byte_size=7,
                mime_type="image/png",
                name="diagram.png",
                preview_url="https://f/1",
            ),
            QueryImage(upload_file_id="file-2"),
        ),
    )
