"""The console requests of Quality recorded in ``fixtures/quality_console_baseline.json``.

The table imports nothing of the Quality slice, so the same cases can be replayed against the
commit the slice started from to record the baseline.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from pydantic import JsonValue

from tests.helpers.unit.knowledge_fs_console import ISSUER_ERRORS, REMOTE_ERRORS, ConsoleCase

SPACE = "11111111-1111-1111-1111-111111111111"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}"
TRACES = f"{BASE}/traces"
TRACE = f"{TRACES}/trace-9"
QUESTIONS = f"{BASE}/golden-questions"
QUESTION = f"{QUESTIONS}/question-1"
EVIDENCE_MATCHES = f"{QUESTIONS}/evidence-matches"
BULK_IMPORT = f"{QUESTIONS}/bulk-import"
BAD_CASES = f"{BASE}/quality/bad-cases"
BAD_CASE = f"{BAD_CASES}/bad-case-1"
REPLAYS = f"{BASE}/quality/replay-runs"
REPLAY = f"{REPLAYS}/run-1"
IDEMPOTENCY = (("Idempotency-Key", "replay-key-0001"),)

OWNED_IMAGE = "file-owned"
SIZED_IMAGE = "file-sized"
GONE_IMAGE = "file-gone"
# What the preview stand-in knows: the files the account still owns.
PREVIEWS: dict[str, dict[str, JsonValue]] = {
    OWNED_IMAGE: {"name": "owned.png", "mime_type": "image/png", "byte_size": 111, "preview_url": "https://f/owned"},
    SIZED_IMAGE: {"name": "sized.webp", "mime_type": None, "byte_size": 222, "preview_url": "https://f/sized"},
}

QUERY_IMAGES: list[JsonValue] = [
    {"uploadFileId": OWNED_IMAGE},
    {"uploadFileId": SIZED_IMAGE, "byteSize": 0, "mimeType": "image/jpeg", "name": "kept?", "extra": 1},
    {"upload_file_id": GONE_IMAGE, "byte_size": 9, "mime_type": "image/gif", "preview_url": "https://stale"},
    {"uploadFileId": OWNED_IMAGE, "previewUrl": "https://ignored"},
]
TRACE_PROFILE: dict[str, JsonValue] = {
    "embeddingModel": "text-embedding-3-large",
    "embeddingVectorSpaceId": "vs-1",
    "projectionPublicationId": "pub-1",
    "projectionVersion": 4,
    "reasoningModel": "gpt-5",
    "rerankModel": "rerank-3",
    "retrievalProfileRevision": 3,
}
TRACE_SUMMARY: dict[str, JsonValue] = {
    "id": "trace-9",
    "completed": True,
    "createdAt": "2026-01-01T00:00:00Z",
    "durationMs": 1200,
    "evidenceBundleId": "bundle-1",
    "evidenceState": "complete",
    "finalScore": 0.75,
    "mode": "deep",
    "openBadCaseId": "bad-case-1",
    "profile": TRACE_PROFILE,
    "query": "What is the refund policy?",
    "queryImages": QUERY_IMAGES,
    "resultCount": 3,
    "scores": {"final": 0.75, "rerank": 1, "retrieval": 0},
    "source": "workflow",
    "stages": [
        {"candidateCount": 12, "name": "dense", "status": "ok"},
        {"name": "rerank", "status": "skipped", "extra": True},
    ],
    "unknown": "dropped",
}
TRACE_SUMMARY_MINIMAL: dict[str, JsonValue] = {
    "id": "trace-2",
    "completed": False,
    "created_at": "2026-01-02T00:00:00+08:00",
    "mode": "auto",
    "profile": {},
    "query": "",
    "result_count": 0,
    "scores": {},
    "stages": [],
}
TRACE_SUMMARY_SNAKE: dict[str, JsonValue] = {
    "id": "trace-3",
    "completed": True,
    "created_at": "2026-01-03T00:00:00Z",
    "duration_ms": 0,
    "evidence_bundle_id": "bundle-3",
    "evidence_state": "partial",
    "final_score": 1,
    "mode": "research",
    "open_bad_case_id": None,
    "profile": {
        "embedding_model": "e",
        "embedding_vector_space_id": "vs",
        "projection_publication_id": "pub",
        "projection_version": 1,
        "reasoning_model": "r",
        "rerank_model": None,
        "retrieval_profile_revision": 1,
    },
    "query": "q",
    "query_images": [{"upload_file_id": SIZED_IMAGE}],
    "result_count": 1,
    "scores": {"final": None},
    "source": "mcp",
    "stages": [{"candidate_count": 0, "name": "fts", "status": "error"}],
}
TRACE_PAGE: dict[str, JsonValue] = {"items": [TRACE_SUMMARY, TRACE_SUMMARY_MINIMAL], "nextCursor": "next-1"}
TRACE_PAGE_SNAKE: dict[str, JsonValue] = {"data": [TRACE_SUMMARY_SNAKE], "next_cursor": None}
ANSWER_TRACE: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "evidenceBundleId": "bundle-1",
    "id": "trace-9",
    "knowledgeSpaceId": "ks-1",
    "mode": "fast",
    "query": "What is the refund policy?",
    "queryImages": QUERY_IMAGES,
    "source": "agent",
    "steps": [
        {
            "endedAt": "2026-01-01T00:00:01Z",
            "metadata": {"candidates": 3, "nested": {"a": [1, None]}},
            "name": "retrieve",
            "startedAt": "2026-01-01T00:00:00Z",
            "status": "ok",
        },
        {"metadata": {}, "name": "answer", "started_at": "2026-01-01T00:00:01Z", "status": "error"},
    ],
    "unknown": "dropped",
}
ANSWER_TRACE_MINIMAL: dict[str, JsonValue] = {
    "created_at": "2026-01-01T00:00:00Z",
    "id": "trace-9",
    "knowledge_space_id": "ks-1",
    "mode": "auto",
    "query": "q",
    "steps": [],
}
TRACE_ENTRIES: dict[str, JsonValue] = {
    "consistencyClass": "snapshot-consistent",
    "items": [
        {
            "kind": "resource",
            "metadata": {"score": 0.5},
            "name": "chunk-1",
            "path": "/evidence/chunk-1",
            "resourceType": "chunk",
            "targetId": "node-1",
            "version": 2,
        },
        {"kind": "directory", "metadata": {}, "name": "more", "path": "/evidence/more"},
    ],
    "nextCursor": "next-2",
    "path": "/evidence",
    "preview": True,
    "truncated": False,
}
TRACE_ENTRIES_SNAKE: dict[str, JsonValue] = {
    "consistency_class": None,
    "data": [{"kind": "resource", "metadata": {}, "name": "n", "path": "/p", "resource_type": "t", "target_id": "i"}],
    "next_cursor": None,
    "path": "/",
    "truncated": True,
}

QUESTION_REPLY: dict[str, JsonValue] = {
    "id": "question-1",
    "question": "What is the refund policy?",
    "expectedEvidenceIds": ["node-1", "node-2"],
    "metadata": {
        "annotation": "Check the policy page",
        "evidenceText": "Refunds within 30 days",
        "matchPolicy": "any",
        "lifecycleStatus": "active",
    },
    "tags": ["billing"],
    "createdAt": "2026-01-01T00:00:00Z",
    "updatedAt": "2026-01-02T00:00:00Z",
    "unknown": "dropped",
}
QUESTION_DRAFT_REPLY: dict[str, JsonValue] = {
    "id": "question-2",
    "question": "Draft?",
    "tags": [],
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z",
}


def _question(metadata: JsonValue, **changes: JsonValue) -> dict[str, JsonValue]:
    return {**QUESTION_REPLY, "metadata": metadata, **changes}


QUESTION_STALE_DELETED = _question({"lifecycleStatus": "stale", "staleReason": "source-deleted"})
QUESTION_STALE_OTHER = _question({"lifecycleStatus": "stale", "staleReason": "other"})
QUESTION_PAUSED = _question({"lifecycleStatus": "active", "sourceAvailability": "disabled"})
QUESTION_PAUSED_DERIVED = _question({"sourceAvailability": "disabled"})
QUESTION_DRAFT_DISABLED = _question({"lifecycleStatus": "draft", "sourceAvailability": "disabled"})
QUESTION_UNKNOWN_LIFECYCLE = _question({"lifecycleStatus": "archived", "matchPolicy": "most", "annotation": 5})
QUESTION_NO_EVIDENCE = _question({"evidenceText": None}, expectedEvidenceIds=[])
QUESTION_METADATA_NOT_OBJECT = _question("text")
# Both spellings of the evidence ids: the status reads the camelCase one, the list the snake_case one.
QUESTION_BOTH_SPELLINGS = _question({}, expectedEvidenceIds=[], expected_evidence_ids=["node-9"])
QUESTION_TOP_LEVEL_FIELDS = _question(
    {}, annotation="top", evidence_text="top", match_policy="any", status="stale", status_reason="source-deleted"
)
QUESTION_PAGE: dict[str, JsonValue] = {
    "items": [QUESTION_REPLY, QUESTION_DRAFT_REPLY, QUESTION_STALE_DELETED, QUESTION_PAUSED],
    "nextCursor": "next-3",
}
QUESTION_BODY: dict[str, JsonValue] = {
    "annotation": "  Check the policy page ",
    "evidence_text": " Refunds within 30 days ",
    "expected_evidence_ids": ["node-1", " node-1 ", "", "node-2"],
    "match_policy": "any",
    "question": "  What is the refund policy? ",
    "source_bad_case_id": "bad-case-1",
    "tags": [" billing ", "billing", " "],
}
QUESTION_BODY_MINIMAL: dict[str, JsonValue] = {"question": "Only a question"}

CANDIDATE: dict[str, JsonValue] = {
    "documentAssetId": "doc-1",
    "nodeId": "node-1",
    "pageNumber": 3,
    "projectionId": "proj-1",
    "score": 0.9,
    "sectionPath": ["Policies", "Refunds"],
    "text": "Refunds within 30 days",
    "extra": 1,
}
CANDIDATE_SNAKE: dict[str, JsonValue] = {
    "document_asset_id": "doc-2",
    "node_id": "node-2",
    "section_path": [],
    "text": "",
}
TEXT_MATCH: dict[str, JsonValue] = {
    "items": [{"candidates": [CANDIDATE, CANDIDATE_SNAKE], "evidenceText": "Refunds in 30 days", "matched": True}]
}
NODE_MATCH: dict[str, JsonValue] = {"resolvedEvidence": [CANDIDATE], "items": "ignored"}
IMPORT_BODY: dict[str, JsonValue] = {
    "match_policy": "any",
    "minimum_similarity": 1,
    "rows": [
        {"evidence": " Refunds within 30 days ", "question": " Refund policy? ", "tags": ["a", " a ", ""]},
        {"evidence": "e", "question": "q"},
    ],
}
IMPORT_REPLY: dict[str, JsonValue] = {
    "activeCount": 1,
    "draftCount": 1,
    "items": [
        {
            "expectedEvidenceId": "node-1",
            "questionId": "question-1",
            "rowIndex": 0,
            "similarity": 0.91,
            "status": "active",
        },
        {"question_id": "question-2", "row_index": 1, "status": "draft"},
    ],
}

BAD_CASE_REPLY: dict[str, JsonValue] = {
    "id": "bad-case-1",
    "query": "What is the refund policy?",
    "reason": "Wrong passage",
    "replayRunId": "run-1",
    "revision": 2,
    "status": "replaying",
    "tags": ["billing"],
    "createdAt": "2026-01-01T00:00:00Z",
    "updatedAt": "2026-01-02T00:00:00Z",
    "unknown": "dropped",
}
BAD_CASE_SNAKE: dict[str, JsonValue] = {
    "id": "bad-case-2",
    "question": "q",
    "query": "ignored",
    "reason": "r",
    "replay_run_id": None,
    "revision": 1,
    "status": "open",
    "tags": [],
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z",
}
BAD_CASE_NO_QUESTION: dict[str, JsonValue] = {k: v for k, v in BAD_CASE_SNAKE.items() if k not in {"question", "query"}}
BAD_CASE_PAGE: dict[str, JsonValue] = {"items": [BAD_CASE_REPLY, BAD_CASE_SNAKE, BAD_CASE_NO_QUESTION]}
BAD_CASE_CREATE: dict[str, JsonValue] = {"reason": "  Wrong passage ", "tags": [" a ", "a", ""], "trace_id": "trace-9"}
BAD_CASE_UPDATE: dict[str, JsonValue] = {
    "expected_revision": 2,
    "reason": " Fixed by reindex ",
    "replay_run_id": "run-1",
    "status": "fixed",
    "tags": [" kept as sent ", ""],
}
BAD_CASE_UPDATE_MINIMAL: dict[str, JsonValue] = {"expected_revision": 1, "status": "dismissed"}

REPLAY_ITEM: dict[str, JsonValue] = {
    "goldenQuestionId": "question-1",
    "id": "item-1",
    "matchPolicy": "all",
    "ordinal": 1,
    "question": "What is the refund policy?",
    "result": {
        "evidenceDiff": {
            "evidenceItems": [
                {
                    "available": True,
                    "documentName": "policy.pdf",
                    "matched": True,
                    "ordinal": 1,
                    "pageNumber": 3,
                    "sectionPath": ["Policies"],
                    "text": "Refunds within 30 days",
                },
                {"available": False, "matched": False, "ordinal": 2},
            ],
            "expectedCount": 2,
            "matchedCount": 1,
            "missingCount": 1,
            "retrievedCount": 5,
        },
        "metrics": {
            "denseCandidates": 10,
            "ftsCandidates": 8,
            "fusedCandidates": 12,
            "graphExpansionCandidates": 0,
            "pageIndexMatchedNodes": 1,
            "permissionFilteredCandidates": 0,
            "rerankCandidates": 12,
            "scoreThresholdFilteredCandidates": 2,
            "summaryCandidates": 3,
            "totalMs": 812.5,
        },
        "passed": False,
    },
    "state": "failed",
}
REPLAY_REPLY: dict[str, JsonValue] = {
    "attempt": 1,
    "createdAt": "2026-01-01T00:00:00Z",
    "error": None,
    "id": "run-1",
    "items": [REPLAY_ITEM, {**REPLAY_ITEM, "id": "item-2", "ordinal": 2, "result": None, "state": "queued"}],
    "knowledgeSpaceId": "ks-1",
    "mode": "deep",
    "provenance": {
        "embedding": {"dimension": 3072, "model": "text-embedding-3-large", "vectorSpaceId": "vs-1"},
        "projection": {"projectionVersion": 4},
        "retrieval": {"profileRevision": 3, "reasoningModel": "gpt-5", "rerankModel": "rerank-3"},
    },
    "revision": 2,
    "state": "running",
    "summary": {"completed": 1, "failed": 1, "hitRate": 0.5, "passed": 0, "total": 2},
    "updatedAt": "2026-01-01T00:01:00Z",
    "unknown": "dropped",
}
REPLAY_SNAKE: dict[str, JsonValue] = {
    "attempt": 0,
    "created_at": "2026-01-01T00:00:00Z",
    "error": "boom",
    "id": "run-2",
    "items": [
        {
            "golden_question_id": "question-1",
            "id": "item-1",
            "match_policy": "any",
            "ordinal": 1,
            "question": "q",
            "result": {
                "evidence_diff": {"expected_count": 0, "matched_count": 0, "missing_count": 0, "retrieved_count": 0},
                "metrics": {"total_ms": 0},
                "passed": True,
            },
            "state": "passed",
        }
    ],
    "knowledge_space_id": "ks-1",
    "mode": "research",
    "provenance": {
        "projection": {"projection_version": 1},
        "retrieval": {"profile_revision": 1, "reasoning_model": "r"},
    },
    "revision": 1,
    "state": "canceled",
    "summary": {"completed": 1, "failed": 0, "hit_rate": 1, "passed": 1, "total": 1},
    "updated_at": "2026-01-01T00:00:00Z",
}
REPLAY_PAGE: dict[str, JsonValue] = {"items": [REPLAY_REPLY, REPLAY_SNAKE], "nextCursor": "next-4"}
REPLAY_BY_IDS: dict[str, JsonValue] = {"golden_question_ids": ["question-1", "question-2"], "mode": "fast"}
REPLAY_ALL_ACTIVE: dict[str, JsonValue] = {"selection": "all-active"}


def _get(path: str, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", path, None, replies)


def _send(method: str, path: str, body: JsonValue, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase(method, path, body, replies)


def _replay(body: JsonValue, *replies: JsonValue, headers: tuple[tuple[str, str], ...] = IDEMPOTENCY) -> ConsoleCase:
    return ConsoleCase("POST", REPLAYS, body, replies, headers=headers)


SUCCESS: dict[str, ConsoleCase] = {
    "traces": _get(TRACES, TRACE_PAGE),
    "traces_snake_case_reply": _get(TRACES, TRACE_PAGE_SNAKE),
    "traces_empty": _get(TRACES, {"items": []}),
    "traces_no_images": _get(TRACES, {"items": [TRACE_SUMMARY_MINIMAL]}),
    "traces_filtered": _get(f"{TRACES}?cursor=c-1&source=service_api&limit=7", TRACE_PAGE),
    "traces_data_wins_over_items": _get(TRACES, {"data": [], "items": [TRACE_SUMMARY]}),
    "trace": _get(TRACE, ANSWER_TRACE),
    "trace_minimal": _get(TRACE, ANSWER_TRACE_MINIMAL),
    "trace_evidence": _get(f"{TRACE}/evidence", TRACE_ENTRIES),
    "trace_evidence_paged": _get(f"{TRACE}/evidence?limit=200&cursor=c-2", TRACE_ENTRIES_SNAKE),
    "trace_conflicts": _get(f"{TRACE}/conflicts", TRACE_ENTRIES),
    "trace_missing": _get(f"{TRACE}/missing?limit=1", TRACE_ENTRIES_SNAKE),
    "questions": _get(QUESTIONS, QUESTION_PAGE),
    "questions_paged": _get(f"{QUESTIONS}?limit=1&cursor=c-3", {"data": [], "next_cursor": None}),
    "question_create": _send("POST", QUESTIONS, QUESTION_BODY, QUESTION_REPLY),
    "question_create_minimal": _send("POST", QUESTIONS, QUESTION_BODY_MINIMAL, QUESTION_DRAFT_REPLY),
    "question_update": _send("PATCH", QUESTION, QUESTION_BODY, QUESTION_REPLY),
    "question_update_minimal": _send("PATCH", QUESTION, QUESTION_BODY_MINIMAL, QUESTION_DRAFT_REPLY),
    "question_update_clears_evidence": _send(
        "PATCH",
        QUESTION,
        {"question": "q", "evidence_text": "", "expected_evidence_ids": [], "match_policy": "all"},
        QUESTION_NO_EVIDENCE,
    ),
    "question_update_only_evidence_ids": _send(
        "PATCH", QUESTION, {"question": "q", "expected_evidence_ids": ["node-1"]}, QUESTION_REPLY
    ),
    "question_delete": _send("DELETE", QUESTION, None, None),
    "question_delete_ignores_reply": _send("DELETE", QUESTION, None, ["anything"]),
    "evidence_by_text": _send("POST", EVIDENCE_MATCHES, {"evidence": " Refunds in 30 days "}, TEXT_MATCH),
    "evidence_by_text_tuned": _send(
        "POST", EVIDENCE_MATCHES, {"evidence": "e", "minimum_similarity": 1, "top_k": 10, "node_ids": []}, TEXT_MATCH
    ),
    "evidence_by_text_defaults_from_request": _send("POST", EVIDENCE_MATCHES, {"evidence": "asked"}, {"items": [{}]}),
    "evidence_by_text_lax_types": _send(
        "POST", EVIDENCE_MATCHES, {"evidence": "e"}, {"items": [{"candidates": [], "matched": "yes"}]}
    ),
    "evidence_by_nodes": _send(
        "POST", EVIDENCE_MATCHES, {"node_ids": ["node-1", " node-1 ", "node-2"], "minimum_similarity": 0}, NODE_MATCH
    ),
    "evidence_by_nodes_nothing_resolved": _send("POST", EVIDENCE_MATCHES, {"node_ids": ["node-1"]}, {}),
    "bulk_import": _send("POST", BULK_IMPORT, IMPORT_BODY, IMPORT_REPLY),
    "bulk_import_defaults": _send(
        "POST",
        BULK_IMPORT,
        {"rows": [{"evidence": "e", "question": "q"}]},
        {"active_count": 0, "draft_count": 0, "items": []},
    ),
    "bad_cases": _get(BAD_CASES, BAD_CASE_PAGE),
    "bad_cases_paged": _get(f"{BAD_CASES}?limit=100&cursor=c-4", {"data": []}),
    "bad_case_create": _send("POST", BAD_CASES, BAD_CASE_CREATE, BAD_CASE_REPLY),
    "bad_case_create_minimal": _send("POST", BAD_CASES, {"reason": "r", "trace_id": "t"}, BAD_CASE_SNAKE),
    "bad_case": _get(BAD_CASE, BAD_CASE_REPLY),
    "bad_case_update": _send("PATCH", BAD_CASE, BAD_CASE_UPDATE, BAD_CASE_REPLY),
    "bad_case_update_minimal": _send("PATCH", BAD_CASE, BAD_CASE_UPDATE_MINIMAL, BAD_CASE_SNAKE),
    "bad_case_update_empty_tags": _send("PATCH", BAD_CASE, {**BAD_CASE_UPDATE_MINIMAL, "tags": []}, BAD_CASE_SNAKE),
    "bad_case_trace_reference": _get(f"{BAD_CASE}/trace-reference", {"traceId": "trace-9", "extra": 1}),
    "bad_case_trace_reference_snake": _get(f"{BAD_CASE}/trace-reference", {"trace_id": "trace-9"}),
    "replays": _get(REPLAYS, REPLAY_PAGE),
    "replays_filtered": _get(f"{REPLAYS}?cursor=c-5&limit=100&mode=research&state=canceled&other=x", REPLAY_PAGE),
    "replays_empty_cursor": _get(f"{REPLAYS}?cursor=", {"items": []}),
    "replay_create_by_ids": _replay(REPLAY_BY_IDS, REPLAY_REPLY),
    "replay_create_all_active": _replay(REPLAY_ALL_ACTIVE, REPLAY_SNAKE),
    "replay_create_all_active_with_mode": _replay({**REPLAY_ALL_ACTIVE, "mode": "research"}, REPLAY_REPLY),
    "replay": _get(REPLAY, REPLAY_REPLY),
    "replay_with_evidence_item": _get(
        f"{REPLAY}?evidence_item_id=AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA&other=x", REPLAY_SNAKE
    ),
}

# Golden question replies whose status Dify derives from the metadata KnowledgeFS stores.
QUESTION_STATUS: dict[str, ConsoleCase] = {
    name: _send("PATCH", QUESTION, QUESTION_BODY_MINIMAL, reply)
    for name, reply in {
        "stale_source_deleted": QUESTION_STALE_DELETED,
        "stale_other_reason": QUESTION_STALE_OTHER,
        "paused": QUESTION_PAUSED,
        "paused_without_lifecycle": QUESTION_PAUSED_DERIVED,
        "draft_with_disabled_source": QUESTION_DRAFT_DISABLED,
        "unknown_lifecycle": QUESTION_UNKNOWN_LIFECYCLE,
        "no_evidence": QUESTION_NO_EVIDENCE,
        "metadata_not_object": QUESTION_METADATA_NOT_OBJECT,
        "both_spellings_of_evidence_ids": QUESTION_BOTH_SPELLINGS,
        "top_level_fields_are_overwritten": QUESTION_TOP_LEVEL_FIELDS,
    }.items()
}

INVALID_INPUT: dict[str, ConsoleCase] = {
    "traces_unknown_source": _get(f"{TRACES}?source=console", TRACE_PAGE),
    "traces_unknown_key": _get(f"{TRACES}?mode=fast", TRACE_PAGE),
    "traces_limit_too_large": _get(f"{TRACES}?limit=101", TRACE_PAGE),
    "traces_empty_cursor": _get(f"{TRACES}?cursor=", TRACE_PAGE),
    "trace_unsafe_id": _get(f"{TRACES}/a%25b", ANSWER_TRACE),
    "trace_evidence_limit_too_large": _get(f"{TRACE}/evidence?limit=201", TRACE_ENTRIES),
    "trace_conflicts_unknown_key": _get(f"{TRACE}/conflicts?source=agent", TRACE_ENTRIES),
    "trace_missing_unsafe_id": _get(f"{TRACES}/%20x/missing", TRACE_ENTRIES),
    "questions_limit_zero": _get(f"{QUESTIONS}?limit=0", QUESTION_PAGE),
    "questions_unknown_key": _get(f"{QUESTIONS}?source=agent", QUESTION_PAGE),
    "question_create_empty": _send("POST", QUESTIONS, {}),
    "question_create_blank_question": _send("POST", QUESTIONS, {"question": "   "}),
    "question_create_unknown_key": _send("POST", QUESTIONS, {**QUESTION_BODY, "status": "active"}),
    "question_create_camel_case_key": _send("POST", QUESTIONS, {"question": "q", "evidenceText": "e"}),
    "question_create_unknown_policy": _send("POST", QUESTIONS, {"question": "q", "match_policy": "most"}),
    "question_create_too_many_tags": _send("POST", QUESTIONS, {"question": "q", "tags": ["t"] * 51}),
    "question_create_not_json": ConsoleCase("POST", QUESTIONS, content_type="text/plain"),
    "question_update_empty": _send("PATCH", QUESTION, {}),
    "question_update_unsafe_id": _send("PATCH", f"{QUESTIONS}/a%25b", QUESTION_BODY, QUESTION_REPLY),
    "question_delete_unsafe_id": _send("DELETE", f"{QUESTIONS}/a%25b", None, None),
    "evidence_neither": _send("POST", EVIDENCE_MATCHES, {}),
    "evidence_both": _send("POST", EVIDENCE_MATCHES, {"evidence": "e", "node_ids": ["n"]}),
    "evidence_blank_text": _send("POST", EVIDENCE_MATCHES, {"evidence": "  "}),
    "evidence_blank_nodes": _send("POST", EVIDENCE_MATCHES, {"node_ids": [" ", ""]}),
    "evidence_top_k_too_large": _send("POST", EVIDENCE_MATCHES, {"evidence": "e", "top_k": 11}),
    "evidence_similarity_out_of_range": _send("POST", EVIDENCE_MATCHES, {"evidence": "e", "minimum_similarity": 1.5}),
    "bulk_import_no_rows": _send("POST", BULK_IMPORT, {"rows": []}),
    "bulk_import_blank_evidence": _send("POST", BULK_IMPORT, {"rows": [{"evidence": " ", "question": "q"}]}),
    "bulk_import_row_unknown_key": _send(
        "POST", BULK_IMPORT, {"rows": [{"evidence": "e", "question": "q", "annotation": "a"}]}
    ),
    "bad_cases_limit_too_large": _get(f"{BAD_CASES}?limit=101", BAD_CASE_PAGE),
    "bad_case_create_no_trace": _send("POST", BAD_CASES, {"reason": "r"}),
    "bad_case_create_camel_case_key": _send("POST", BAD_CASES, {"reason": "r", "traceId": "t"}),
    "bad_case_create_blank_reason": _send("POST", BAD_CASES, {"reason": " ", "trace_id": "t"}),
    "bad_case_update_no_revision": _send("PATCH", BAD_CASE, {"status": "fixed"}),
    "bad_case_update_unknown_status": _send("PATCH", BAD_CASE, {"expected_revision": 1, "status": "closed"}),
    "bad_case_update_blank_reason": _send(
        "PATCH", BAD_CASE, {"expected_revision": 1, "status": "fixed", "reason": "  "}
    ),
    "bad_case_unsafe_id": _get(f"{BAD_CASES}/a%25b", BAD_CASE_REPLY),
    "bad_case_trace_reference_unsafe_id": _get(f"{BAD_CASES}/a%25b/trace-reference", {"traceId": "t"}),
    "replays_unknown_mode": _get(f"{REPLAYS}?mode=auto", REPLAY_PAGE),
    "replays_unknown_state": _get(f"{REPLAYS}?state=done", REPLAY_PAGE),
    "replays_limit_too_large": _get(f"{REPLAYS}?limit=101", REPLAY_PAGE),
    "replay_create_neither": _replay({}),
    "replay_create_both": _replay({**REPLAY_BY_IDS, **REPLAY_ALL_ACTIVE}),
    "replay_create_no_ids": _replay({"golden_question_ids": []}),
    "replay_create_unknown_selection": _replay({"selection": "all"}),
    "replay_create_unknown_mode": _replay({**REPLAY_ALL_ACTIVE, "mode": "auto"}),
    "replay_create_camel_case_key": _replay({"goldenQuestionIds": ["question-1"]}),
    "replay_create_no_key": _replay(REPLAY_ALL_ACTIVE, REPLAY_REPLY, headers=()),
    "replay_create_short_key": _replay(REPLAY_ALL_ACTIVE, REPLAY_REPLY, headers=(("Idempotency-Key", "short"),)),
    "replay_create_key_with_control_character": _replay(
        REPLAY_ALL_ACTIVE, REPLAY_REPLY, headers=(("Idempotency-Key", "replay\tkey-0001"),)
    ),
    "replay_create_no_key_and_bad_body": _replay({}, headers=()),
    "replay_evidence_item_not_uuid": _get(f"{REPLAY}?evidence_item_id=item-1", REPLAY_REPLY),
    "replay_unsafe_id": _get(f"{REPLAYS}/a%25b", REPLAY_REPLY),
}

# Remote replies Dify cannot read.
BAD_REPLY: dict[str, ConsoleCase] = {
    "traces_null": _get(TRACES, None),
    "traces_not_object": _get(TRACES, ["x"]),
    "traces_no_list": _get(TRACES, {}),
    "traces_unknown_mode": _get(TRACES, {"items": [{**TRACE_SUMMARY, "mode": "slow"}]}),
    "traces_unknown_source": _get(TRACES, {"items": [{**TRACE_SUMMARY, "source": "console"}]}),
    "traces_score_out_of_range": _get(TRACES, {"items": [{**TRACE_SUMMARY, "finalScore": 1.5}]}),
    "traces_image_without_id": _get(TRACES, {"items": [{**TRACE_SUMMARY, "queryImages": [{"byteSize": 1}]}]}),
    "traces_unknown_stage_status": _get(
        TRACES, {"items": [{**TRACE_SUMMARY, "stages": [{"name": "s", "status": "done"}]}]}
    ),
    "trace_empty": _get(TRACE, {}),
    "trace_bad_time": _get(TRACE, {**ANSWER_TRACE, "createdAt": "yesterday"}),
    "trace_step_without_metadata": _get(
        TRACE, {**ANSWER_TRACE, "steps": [{"name": "s", "startedAt": "2026-01-01T00:00:00Z", "status": "ok"}]}
    ),
    "trace_entries_empty": _get(f"{TRACE}/evidence", {}),
    "trace_entries_unknown_kind": _get(
        f"{TRACE}/conflicts", {**TRACE_ENTRIES, "items": [{"kind": "file", "metadata": {}, "name": "n", "path": "/p"}]}
    ),
    "trace_entries_version_zero": _get(
        f"{TRACE}/missing",
        {**TRACE_ENTRIES, "items": [{"kind": "resource", "metadata": {}, "name": "n", "path": "/p", "version": 0}]},
    ),
    "questions_no_list": _get(QUESTIONS, {"nextCursor": "c"}),
    "questions_item_not_object": _get(QUESTIONS, {"items": ["x"]}),
    "question_create_empty": _send("POST", QUESTIONS, QUESTION_BODY, {}),
    "question_create_null": _send("POST", QUESTIONS, QUESTION_BODY, None),
    "question_update_no_tags": _send(
        "PATCH", QUESTION, QUESTION_BODY, {k: v for k, v in QUESTION_REPLY.items() if k != "tags"}
    ),
    "question_update_ids_not_list": _send(
        "PATCH", QUESTION, QUESTION_BODY, _question({}, expectedEvidenceIds="node-1")
    ),
    "evidence_not_object": _send("POST", EVIDENCE_MATCHES, {"evidence": "e"}, ["x"]),
    "evidence_null": _send("POST", EVIDENCE_MATCHES, {"node_ids": ["n"]}, None),
    "evidence_by_text_no_items": _send("POST", EVIDENCE_MATCHES, {"evidence": "e"}, {}),
    "evidence_by_text_two_items": _send("POST", EVIDENCE_MATCHES, {"evidence": "e"}, {"items": [{}, {}]}),
    "evidence_by_text_item_not_object": _send("POST", EVIDENCE_MATCHES, {"evidence": "e"}, {"items": ["x"]}),
    "evidence_by_text_bad_candidate": _send(
        "POST", EVIDENCE_MATCHES, {"evidence": "e"}, {"items": [{"candidates": [{"nodeId": "n"}]}]}
    ),
    "evidence_by_text_evidence_not_text": _send(
        "POST", EVIDENCE_MATCHES, {"evidence": "e"}, {"items": [{"evidenceText": 5}]}
    ),
    "evidence_by_nodes_bad_candidate": _send(
        "POST", EVIDENCE_MATCHES, {"node_ids": ["n"]}, {"resolvedEvidence": [{**CANDIDATE, "score": 2}]}
    ),
    "evidence_by_nodes_not_list": _send("POST", EVIDENCE_MATCHES, {"node_ids": ["n"]}, {"resolvedEvidence": "x"}),
    "bulk_import_empty": _send("POST", BULK_IMPORT, IMPORT_BODY, {}),
    "bulk_import_unknown_status": _send(
        "POST",
        BULK_IMPORT,
        IMPORT_BODY,
        {**IMPORT_REPLY, "items": [{"questionId": "q", "rowIndex": 0, "status": "stale"}]},
    ),
    "bad_cases_no_list": _get(BAD_CASES, {}),
    "bad_case_revision_zero": _get(BAD_CASE, {**BAD_CASE_REPLY, "revision": 0}),
    "bad_case_unknown_status": _get(BAD_CASE, {**BAD_CASE_REPLY, "status": "closed"}),
    "bad_case_create_empty": _send("POST", BAD_CASES, BAD_CASE_CREATE, {}),
    "bad_case_update_not_object": _send("PATCH", BAD_CASE, BAD_CASE_UPDATE, "done"),
    "bad_case_trace_reference_empty": _get(f"{BAD_CASE}/trace-reference", {}),
    "replays_no_list": _get(REPLAYS, {}),
    "replay_empty": _get(REPLAY, {}),
    "replay_unknown_state": _get(REPLAY, {**REPLAY_REPLY, "state": "done"}),
    "replay_auto_mode": _get(REPLAY, {**REPLAY_REPLY, "mode": "auto"}),
    "replay_hit_rate_out_of_range": _get(
        REPLAY, {**REPLAY_REPLY, "summary": {"completed": 1, "failed": 1, "hitRate": 2, "passed": 0, "total": 2}}
    ),
    "replay_without_provenance": _get(REPLAY, {k: v for k, v in REPLAY_REPLY.items() if k != "provenance"}),
    "replay_create_empty": _replay(REPLAY_ALL_ACTIVE, {}),
}

# Every route once, for the failures of its one authorization and its one remote call.
ROUTES: dict[str, ConsoleCase] = {
    "traces": SUCCESS["traces"],
    "trace": SUCCESS["trace"],
    "trace_evidence": SUCCESS["trace_evidence"],
    "trace_conflicts": SUCCESS["trace_conflicts"],
    "trace_missing": SUCCESS["trace_missing"],
    "questions": SUCCESS["questions"],
    "question_create": SUCCESS["question_create"],
    "question_update": SUCCESS["question_update"],
    "question_delete": SUCCESS["question_delete"],
    "evidence_matches": SUCCESS["evidence_by_text"],
    "bulk_import": SUCCESS["bulk_import"],
    "bad_cases": SUCCESS["bad_cases"],
    "bad_case_create": SUCCESS["bad_case_create"],
    "bad_case": SUCCESS["bad_case"],
    "bad_case_update": SUCCESS["bad_case_update"],
    "bad_case_trace_reference": SUCCESS["bad_case_trace_reference"],
    "replays": SUCCESS["replays"],
    "replay_create": SUCCESS["replay_create_by_ids"],
    "replay": SUCCESS["replay"],
}


def _cases() -> Iterator[tuple[str, ConsoleCase]]:
    for group, table in (
        ("success", SUCCESS),
        ("question_status", QUESTION_STATUS),
        ("invalid_input", INVALID_INPUT),
        ("bad_reply", BAD_REPLY),
    ):
        for name, case in table.items():
            yield f"{group}/{name}", case
    for route, case in ROUTES.items():
        for name, issuer_error in ISSUER_ERRORS.items():
            yield f"issuer_error/{route}/{name}", replace(case, issuer_error=issuer_error)
        for name, remote_error in REMOTE_ERRORS.items():
            yield f"remote_error/{route}/{name}", replace(case, remote_error=remote_error)
        yield f"feature_off/{route}", replace(case, enabled=False)
        yield f"rate_limited/{route}", replace(case, rate_limited=True)
    yield "feature_off/invalid_input", replace(INVALID_INPUT["question_create_empty"], enabled=False)
    yield "rate_limited/invalid_input", replace(INVALID_INPUT["question_create_empty"], rate_limited=True)
    yield "rate_limited/replay_create_no_key", replace(INVALID_INPUT["replay_create_no_key"], rate_limited=True)


CASES: dict[str, ConsoleCase] = dict(_cases())
