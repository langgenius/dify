"""The Quality gateway: what it sends KnowledgeFS and how it reads the replies."""

from collections.abc import Callable

import pytest
from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSRetrievalMode
from services.knowledge_fs.errors import KnowledgeFSProductRemoteError, KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.contracts import (
    BadCaseChange,
    BadCaseReport,
    EvidenceNodeLookup,
    EvidenceTextLookup,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportRow,
    KnowledgeFSBadCaseStatus,
    KnowledgeFSGoldenQuestionMatchPolicy,
    KnowledgeFSGoldenQuestionStatus,
    KnowledgeFSGoldenQuestionStatusReason,
    KnowledgeFSQualityReplayState,
    KnowledgeFSTraceSource,
    QualityReplayFilter,
    QualityReplayRequest,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from tests.helpers.unit.knowledge_fs_console import RecordingRemote
from tests.helpers.unit.knowledge_fs_space_access import space_grant
from tests.unit_tests.controllers.console.knowledge_fs import quality_cases as cases

Operation = KnowledgeFSOperation
Policy = KnowledgeFSGoldenQuestionMatchPolicy
Status = KnowledgeFSGoldenQuestionStatus
Reason = KnowledgeFSGoldenQuestionStatusReason
TEXT_LOOKUP = EvidenceTextLookup(evidence="asked", minimum_similarity=0.7, top_k=5)
NODE_LOOKUP = EvidenceNodeLookup(node_ids=("node-1", "node-2"), minimum_similarity=0.5, top_k=2)


def _gateway(reply: JsonValue) -> tuple[RemoteQualityGateway, RecordingRemote]:
    remote = RecordingRemote(reply=reply)
    return RemoteQualityGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)), remote


def _sent(remote: RecordingRemote) -> tuple[object, object, object, object]:
    (request,) = remote.requests
    return request["method"], request["path"], request["query"], request["payload"]


Call = Callable[[RemoteQualityGateway, SpaceGrant], object]
# Each gateway call with the operation it runs under, a reply it accepts, and the request it must send:
# method, path, query and body.
REQUESTS: dict[str, tuple[Operation, JsonValue, Call, tuple[str, str, list[list[str]], JsonValue]]] = {
    "traces_filtered": (
        Operation.LIST_TRACES,
        cases.TRACE_PAGE,
        lambda g, grant: g.list_traces(grant=grant, cursor="c-1", source=KnowledgeFSTraceSource.MCP),
        ("GET", "/knowledge-spaces/ks-1/quality/traces", [["cursor", "c-1"], ["source", "mcp"]], None),
    ),
    "traces_unfiltered": (
        Operation.LIST_TRACES,
        cases.TRACE_PAGE,
        lambda g, grant: g.list_traces(grant=grant, cursor="", source=None),
        ("GET", "/knowledge-spaces/ks-1/quality/traces", [], None),
    ),
    "trace": (
        Operation.GET_TRACE,
        cases.ANSWER_TRACE,
        lambda g, grant: g.get_trace(grant=grant, trace_id="trace-9"),
        # A trace is addressed outside the knowledge base path, so the query names the knowledge base.
        ("GET", "/queries/trace-9", [["knowledgeSpaceId", "ks-1"]], None),
    ),
    "questions": (
        Operation.LIST_GOLDEN_QUESTIONS,
        cases.QUESTION_PAGE,
        lambda g, grant: g.list_golden_questions(grant=grant, limit=20, cursor=None),
        ("GET", "/knowledge-spaces/ks-1/golden-questions", [["limit", "20"]], None),
    ),
    "question_create": (
        Operation.CREATE_GOLDEN_QUESTION,
        cases.QUESTION_REPLY,
        lambda g, grant: g.create_golden_question(
            grant=grant,
            draft=GoldenQuestionDraft(
                question="q",
                annotation="",
                evidence_text="e",
                expected_evidence_ids=("node-1",),
                match_policy=Policy.ANY,
                source_bad_case_id=None,
                tags=("t",),
            ),
        ),
        (
            "POST",
            "/knowledge-spaces/ks-1/golden-questions",
            [],
            {
                "expectedEvidenceIds": ["node-1"],
                "metadata": {"annotation": "", "evidenceText": "e", "matchPolicy": "any"},
                "question": "q",
                "tags": ["t"],
            },
        ),
    ),
    "question_edit_leaving_evidence": (
        Operation.UPDATE_GOLDEN_QUESTION,
        cases.QUESTION_REPLY,
        lambda g, grant: g.update_golden_question(
            grant=grant,
            question_id="question-1",
            edit=GoldenQuestionEdit(
                question="q",
                annotation="a",
                tags=(),
                source_bad_case_id="bad-case-1",
                evidence_text=None,
                match_policy=None,
                expected_evidence_ids=None,
            ),
        ),
        (
            "PATCH",
            "/knowledge-spaces/ks-1/golden-questions/question-1",
            [],
            {"metadata": {"annotation": "a", "sourceBadCaseId": "bad-case-1"}, "question": "q", "tags": []},
        ),
    ),
    "question_edit_clearing_evidence": (
        Operation.UPDATE_GOLDEN_QUESTION,
        cases.QUESTION_REPLY,
        lambda g, grant: g.update_golden_question(
            grant=grant,
            question_id="question-1",
            edit=GoldenQuestionEdit(
                question="q",
                annotation="",
                tags=("t",),
                source_bad_case_id=None,
                evidence_text="",
                match_policy=Policy.ALL,
                expected_evidence_ids=(),
            ),
        ),
        (
            "PATCH",
            "/knowledge-spaces/ks-1/golden-questions/question-1",
            [],
            {
                "expectedEvidenceIds": [],
                "metadata": {"annotation": "", "evidenceText": "", "matchPolicy": "all"},
                "question": "q",
                "tags": ["t"],
            },
        ),
    ),
    "question_delete": (
        Operation.DELETE_GOLDEN_QUESTION,
        None,
        lambda g, grant: g.delete_golden_question(grant=grant, question_id="question-1"),
        ("DELETE", "/knowledge-spaces/ks-1/golden-questions/question-1", [], None),
    ),
    "evidence_by_text": (
        Operation.MATCH_GOLDEN_QUESTION_EVIDENCE,
        cases.TEXT_MATCH,
        lambda g, grant: g.match_evidence(grant=grant, lookup=TEXT_LOOKUP),
        (
            "POST",
            "/knowledge-spaces/ks-1/golden-questions/evidence-matches",
            [],
            {"evidenceTexts": ["asked"], "minimumSimilarity": 0.7, "topK": 5},
        ),
    ),
    "evidence_by_nodes": (
        Operation.MATCH_GOLDEN_QUESTION_EVIDENCE,
        cases.NODE_MATCH,
        lambda g, grant: g.match_evidence(grant=grant, lookup=NODE_LOOKUP),
        (
            "POST",
            "/knowledge-spaces/ks-1/golden-questions/evidence-matches",
            [],
            {"minimumSimilarity": 0.5, "nodeIds": ["node-1", "node-2"], "topK": 2},
        ),
    ),
    "import": (
        Operation.BULK_IMPORT_GOLDEN_QUESTIONS,
        cases.IMPORT_REPLY,
        lambda g, grant: g.import_golden_questions(
            grant=grant,
            rows=GoldenQuestionImport(
                match_policy=Policy.ANY,
                minimum_similarity=0.8,
                rows=(GoldenQuestionImportRow(evidence="e", question="q", tags=("t",)),),
            ),
        ),
        (
            "POST",
            "/knowledge-spaces/ks-1/golden-questions/bulk-import",
            [],
            {
                "matchPolicy": "any",
                "minimumSimilarity": 0.8,
                "rows": [
                    {
                        "evidence": "e",
                        "metadata": {"evidenceText": "e", "importSource": "csv"},
                        "question": "q",
                        "tags": ["t"],
                    }
                ],
            },
        ),
    ),
    "bad_cases": (
        Operation.LIST_QUALITY_BAD_CASES,
        cases.BAD_CASE_PAGE,
        lambda g, grant: g.list_bad_cases(grant=grant, limit=50, cursor="c-2"),
        ("GET", "/knowledge-spaces/ks-1/quality/bad-cases", [["limit", "50"], ["cursor", "c-2"]], None),
    ),
    "bad_case_create": (
        Operation.CREATE_QUALITY_BAD_CASE,
        cases.BAD_CASE_REPLY,
        lambda g, grant: g.create_bad_case(grant=grant, report=BadCaseReport(reason="r", tags=("t",), trace_id="t-9")),
        ("POST", "/knowledge-spaces/ks-1/quality/bad-cases", [], {"reason": "r", "tags": ["t"], "traceId": "t-9"}),
    ),
    "bad_case": (
        Operation.GET_QUALITY_BAD_CASE,
        cases.BAD_CASE_REPLY,
        lambda g, grant: g.get_bad_case(grant=grant, bad_case_id="bad-case-1"),
        ("GET", "/knowledge-spaces/ks-1/quality/bad-cases/bad-case-1", [], None),
    ),
    "bad_case_status_only": (
        Operation.UPDATE_QUALITY_BAD_CASE,
        cases.BAD_CASE_REPLY,
        lambda g, grant: g.update_bad_case(
            grant=grant,
            bad_case_id="bad-case-1",
            change=BadCaseChange(
                expected_revision=3,
                reason=None,
                replay_run_id=None,
                status=KnowledgeFSBadCaseStatus.DISMISSED,
                tags=None,
            ),
        ),
        (
            "PATCH",
            "/knowledge-spaces/ks-1/quality/bad-cases/bad-case-1",
            [],
            {"expectedRevision": 3, "status": "dismissed"},
        ),
    ),
    "bad_case_full_change": (
        Operation.UPDATE_QUALITY_BAD_CASE,
        cases.BAD_CASE_REPLY,
        lambda g, grant: g.update_bad_case(
            grant=grant,
            bad_case_id="bad-case-1",
            change=BadCaseChange(
                expected_revision=3,
                reason="r",
                replay_run_id="run-1",
                status=KnowledgeFSBadCaseStatus.FIXED,
                tags=(),
            ),
        ),
        (
            "PATCH",
            "/knowledge-spaces/ks-1/quality/bad-cases/bad-case-1",
            [],
            {"expectedRevision": 3, "reason": "r", "replayRunId": "run-1", "status": "fixed", "tags": []},
        ),
    ),
    "bad_case_trace_reference": (
        Operation.GET_QUALITY_BAD_CASE_TRACE_REFERENCE,
        {"traceId": "trace-9"},
        lambda g, grant: g.get_bad_case_trace_reference(grant=grant, bad_case_id="bad-case-1"),
        ("GET", "/knowledge-spaces/ks-1/quality/bad-cases/bad-case-1/trace-reference", [], None),
    ),
    "replay_of_chosen_questions": (
        Operation.CREATE_QUALITY_REPLAY,
        cases.REPLAY_REPLY,
        lambda g, grant: g.create_replay(
            grant=grant,
            request=QualityReplayRequest(golden_question_ids=("q-1",), mode=KnowledgeFSRetrievalMode.FAST),
            idempotency_key="key-1",
        ),
        ("POST", "/knowledge-spaces/ks-1/quality/replay-runs", [], {"goldenQuestionIds": ["q-1"], "mode": "fast"}),
    ),
    "replay_of_every_active_question": (
        Operation.CREATE_QUALITY_REPLAY,
        cases.REPLAY_REPLY,
        lambda g, grant: g.create_replay(
            grant=grant, request=QualityReplayRequest(golden_question_ids=None, mode=None), idempotency_key="key-1"
        ),
        ("POST", "/knowledge-spaces/ks-1/quality/replay-runs", [], {"selection": "all-active"}),
    ),
    "replays": (
        Operation.LIST_QUALITY_REPLAYS,
        cases.REPLAY_PAGE,
        lambda g, grant: g.list_replays(
            grant=grant,
            filters=QualityReplayFilter(
                limit=10,
                cursor=None,
                mode=KnowledgeFSRetrievalMode.DEEP,
                state=KnowledgeFSQualityReplayState.RUNNING,
            ),
        ),
        (
            "GET",
            "/knowledge-spaces/ks-1/quality/replay-runs",
            [["limit", "10"], ["mode", "deep"], ["state", "running"]],
            None,
        ),
    ),
    "replay_with_one_evidence_item": (
        Operation.GET_QUALITY_REPLAY,
        cases.REPLAY_REPLY,
        lambda g, grant: g.get_replay(grant=grant, run_id="run-1", evidence_item_id="item-1"),
        ("GET", "/knowledge-spaces/ks-1/quality/replay-runs/run-1", [["evidenceItemId", "item-1"]], None),
    ),
}


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_gateway_call_sends_the_request_knowledge_fs_expects(name: str) -> None:
    operation, reply, call, expected = REQUESTS[name]
    gateway, remote = _gateway(reply)

    call(gateway, space_grant(operation))

    assert _sent(remote) == expected


@pytest.mark.parametrize(
    ("operation", "path"),
    [
        (Operation.LIST_TRACE_EVIDENCE, "/queries/trace-9/evidence"),
        (Operation.LIST_TRACE_MISSING, "/queries/trace-9/missing"),
        (Operation.LIST_TRACE_CONFLICTS, "/queries/trace-9/conflicts"),
    ],
)
def test_trace_entries_are_listed_from_the_view_the_grant_names(operation: Operation, path: str) -> None:
    gateway, remote = _gateway(cases.TRACE_ENTRIES)

    page = gateway.list_trace_entries(grant=space_grant(operation), trace_id="trace-9", limit=5, cursor="c")

    assert _sent(remote) == ("GET", path, [["limit", "5"], ["cursor", "c"], ["knowledgeSpaceId", "ks-1"]], None)
    assert len(page.data) == len(cases.TRACE_ENTRIES["items"])  # type: ignore[arg-type]


def test_a_replay_is_requested_once_under_the_callers_idempotency_key() -> None:
    gateway, remote = _gateway(cases.REPLAY_REPLY)

    gateway.create_replay(
        grant=space_grant(Operation.CREATE_QUALITY_REPLAY),
        request=QualityReplayRequest(golden_question_ids=None, mode=None),
        idempotency_key="replay-key-0001",
    )

    assert remote.requests[0]["headers"] == [["Idempotency-Key", "replay-key-0001"]]


@pytest.mark.parametrize(
    ("reply", "status", "reason"),
    [
        (cases.QUESTION_REPLY, Status.ACTIVE, None),
        (cases.QUESTION_DRAFT_REPLY, Status.DRAFT, None),
        (cases.QUESTION_STALE_DELETED, Status.STALE, Reason.SOURCE_DELETED),
        (cases.QUESTION_STALE_OTHER, Status.STALE, None),
        (cases.QUESTION_PAUSED, Status.PAUSED, Reason.SOURCE_DISABLED),
        (cases.QUESTION_PAUSED_DERIVED, Status.PAUSED, Reason.SOURCE_DISABLED),
        (cases.QUESTION_DRAFT_DISABLED, Status.DRAFT, None),
        (cases.QUESTION_UNKNOWN_LIFECYCLE, Status.ACTIVE, None),
        (cases.QUESTION_NO_EVIDENCE, Status.DRAFT, None),
        (cases.QUESTION_METADATA_NOT_OBJECT, Status.ACTIVE, None),
        # The status reads the camelCase evidence ids, which are empty here.
        (cases.QUESTION_BOTH_SPELLINGS, Status.DRAFT, None),
        # Status fields outside ``metadata`` are not KnowledgeFS's and are ignored.
        (cases.QUESTION_TOP_LEVEL_FIELDS, Status.ACTIVE, None),
    ],
)
# spec: knowledge-quality/a-stale-question-shows-its-reason
# spec: knowledge-quality/a-paused-question-shows-its-reason
# spec: knowledge-quality/a-question-without-a-recorded-status
def test_golden_question_status_is_derived_from_its_metadata(
    reply: JsonValue, status: Status, reason: Reason | None
) -> None:
    question = _gateway(reply)[0].create_golden_question(
        grant=space_grant(Operation.CREATE_GOLDEN_QUESTION),
        draft=GoldenQuestionDraft(
            question="q",
            annotation="",
            evidence_text="",
            expected_evidence_ids=(),
            match_policy=Policy.ALL,
            source_bad_case_id=None,
            tags=(),
        ),
    )

    assert (question.status, question.status_reason) == (status, reason)


def test_golden_question_content_outside_the_vocabulary_falls_back_to_the_defaults() -> None:
    gateway, _ = _gateway(cases.QUESTION_UNKNOWN_LIFECYCLE)

    question = gateway.update_golden_question(
        grant=space_grant(Operation.UPDATE_GOLDEN_QUESTION),
        question_id="question-1",
        edit=GoldenQuestionEdit(
            question="q",
            annotation="",
            tags=(),
            source_bad_case_id=None,
            evidence_text=None,
            match_policy=None,
            expected_evidence_ids=None,
        ),
    )

    assert (question.annotation, question.evidence_text, question.match_policy) == ("", "", Policy.ALL)


def test_a_text_lookup_reads_the_single_match_and_its_candidates() -> None:
    match = _gateway(cases.TEXT_MATCH)[0].match_evidence(
        grant=space_grant(Operation.MATCH_GOLDEN_QUESTION_EVIDENCE), lookup=TEXT_LOOKUP
    )

    assert (match.evidence, match.matched) == ("Refunds in 30 days", True)
    assert [candidate.node_id for candidate in match.candidates] == ["node-1", "node-2"]
    assert match.candidates[0].section_path == ("Policies", "Refunds")
    assert (match.candidates[1].page_number, match.candidates[1].score) == (None, None)


def test_a_text_match_without_its_own_text_is_reported_for_the_text_asked() -> None:
    match = _gateway({"items": [{}]})[0].match_evidence(
        grant=space_grant(Operation.MATCH_GOLDEN_QUESTION_EVIDENCE), lookup=TEXT_LOOKUP
    )

    assert (match.candidates, match.evidence, match.matched) == ((), "asked", False)


def test_a_node_lookup_reads_the_resolved_nodes_as_unmatched_candidates() -> None:
    match = _gateway(cases.NODE_MATCH)[0].match_evidence(
        grant=space_grant(Operation.MATCH_GOLDEN_QUESTION_EVIDENCE), lookup=NODE_LOOKUP
    )

    assert (match.evidence, match.matched) == ("", False)
    assert [candidate.node_id for candidate in match.candidates] == ["node-1"]


@pytest.mark.parametrize(
    ("lookup", "reply"),
    [
        (TEXT_LOOKUP, None),
        (TEXT_LOOKUP, []),
        (TEXT_LOOKUP, {}),
        (TEXT_LOOKUP, {"items": []}),
        (TEXT_LOOKUP, {"items": [{}, {}]}),
        (TEXT_LOOKUP, {"items": ["text"]}),
        (NODE_LOOKUP, "text"),
    ],
)
def test_an_evidence_reply_of_the_wrong_shape_is_a_remote_failure(
    lookup: EvidenceTextLookup | EvidenceNodeLookup, reply: JsonValue
) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSProductRemoteError):
        gateway.match_evidence(grant=space_grant(Operation.MATCH_GOLDEN_QUESTION_EVIDENCE), lookup=lookup)


@pytest.mark.parametrize(
    ("lookup", "reply"),
    [
        (TEXT_LOOKUP, {"items": [{"candidates": [{"nodeId": "node-1"}]}]}),
        (TEXT_LOOKUP, {"items": [{"matched": "perhaps"}]}),
        (NODE_LOOKUP, {"resolvedEvidence": "none"}),
        (NODE_LOOKUP, {"resolvedEvidence": [{**cases.CANDIDATE, "score": 2}]}),
    ],
)
def test_evidence_candidates_outside_the_contract_are_refused(
    lookup: EvidenceTextLookup | EvidenceNodeLookup, reply: JsonValue
) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.match_evidence(grant=space_grant(Operation.MATCH_GOLDEN_QUESTION_EVIDENCE), lookup=lookup)


INVALID_REPLIES: dict[str, tuple[Operation, JsonValue, Call]] = {
    "trace_page_not_an_object": (Operation.LIST_TRACES, [], REQUESTS["traces_unfiltered"][2]),
    "trace_summary_unknown_mode": (
        Operation.LIST_TRACES,
        {"items": [{**cases.TRACE_SUMMARY, "mode": "slow"}]},
        REQUESTS["traces_unfiltered"][2],
    ),
    "trace_without_steps": (
        Operation.GET_TRACE,
        {key: value for key, value in cases.ANSWER_TRACE.items() if key != "steps"},
        REQUESTS["trace"][2],
    ),
    "question_without_tags": (
        Operation.CREATE_GOLDEN_QUESTION,
        {key: value for key, value in cases.QUESTION_REPLY.items() if key != "tags"},
        REQUESTS["question_create"][2],
    ),
    "question_page_of_text": (Operation.LIST_GOLDEN_QUESTIONS, {"items": ["text"]}, REQUESTS["questions"][2]),
    "import_negative_count": (
        Operation.BULK_IMPORT_GOLDEN_QUESTIONS,
        {**cases.IMPORT_REPLY, "activeCount": -1},
        REQUESTS["import"][2],
    ),
    "bad_case_revision_zero": (
        Operation.GET_QUALITY_BAD_CASE,
        {**cases.BAD_CASE_REPLY, "revision": 0},
        REQUESTS["bad_case"][2],
    ),
    "bad_case_unknown_status": (
        Operation.GET_QUALITY_BAD_CASE,
        {**cases.BAD_CASE_REPLY, "status": "ignored"},
        REQUESTS["bad_case"][2],
    ),
    "trace_reference_missing": (
        Operation.GET_QUALITY_BAD_CASE_TRACE_REFERENCE,
        {},
        REQUESTS["bad_case_trace_reference"][2],
    ),
    "replay_unknown_state": (
        Operation.GET_QUALITY_REPLAY,
        {**cases.REPLAY_REPLY, "state": "paused"},
        REQUESTS["replay_with_one_evidence_item"][2],
    ),
    "replay_page_without_items": (Operation.LIST_QUALITY_REPLAYS, {"nextCursor": None}, REQUESTS["replays"][2]),
}


@pytest.mark.parametrize("name", sorted(INVALID_REPLIES))
def test_a_reply_outside_the_contract_is_refused_not_repaired(name: str) -> None:
    operation, reply, call = INVALID_REPLIES[name]
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        call(gateway, space_grant(operation))


def test_replies_in_either_spelling_are_read_the_same_way_and_snake_case_wins() -> None:
    gateway, _ = _gateway({"data": [cases.BAD_CASE_SNAKE], "items": [], "next_cursor": "n", "nextCursor": "other"})

    page = gateway.list_bad_cases(grant=space_grant(Operation.LIST_QUALITY_BAD_CASES), limit=1, cursor=None)

    assert (len(page.data), page.next_cursor) == (1, "n")


def test_a_bad_case_without_its_question_is_read_with_an_empty_one() -> None:
    gateway, _ = _gateway(cases.BAD_CASE_NO_QUESTION)

    assert gateway.get_bad_case(grant=space_grant(Operation.GET_QUALITY_BAD_CASE), bad_case_id="b").question == ""
