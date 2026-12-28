"""The console requests of Space settings recorded in ``fixtures/space_settings_console_baseline.json``.

The table imports nothing of the Space settings slice, so the same cases can be replayed against
the commit the slice started from to record the baseline.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from pydantic import JsonValue

from tests.helpers.unit.knowledge_fs_console import ISSUER_ERRORS, REMOTE_ERRORS, ConsoleCase

SPACE = "11111111-1111-1111-1111-111111111111"
MIGRATION = "migration-1"
SETTINGS_PATH = f"/console/api/knowledge-fs/spaces/{SPACE}/settings"
MIGRATION_PATH = f"{SETTINGS_PATH}/migrations/{MIGRATION}"

EMBEDDING: dict[str, JsonValue] = {
    "model": "text-embedding-3-large",
    "pluginId": "langgenius/openai",
    "provider": "openai",
    "dimension": 3072,
    "revision": 2,
    "vectorSpaceId": "vs-1",
    "unknown": "dropped",
}
REASONING: dict[str, JsonValue] = {"model": "gpt-5", "pluginId": "langgenius/openai", "provider": "openai"}
RERANK_MODEL: dict[str, JsonValue] = {"model": "rerank-3", "pluginId": "langgenius/cohere", "provider": "cohere"}
RETRIEVAL: dict[str, JsonValue] = {
    "defaultMode": "fast",
    "reasoningModel": REASONING,
    "rerank": {"enabled": True, "model": RERANK_MODEL},
    "scoreThreshold": {"enabled": True, "stage": "rerank", "value": 0.5},
    "topK": 8,
    "revision": 3,
}
CAPABILITIES: dict[str, JsonValue] = {
    "deep": True,
    "ingest": True,
    "index": True,
    "sourceSync": False,
    "query": True,
    "research": False,
}
# A knowledge base with an active embedding and retrieval profile: model changes go through a migration.
ACTIVE: dict[str, JsonValue] = {
    "revision": 5,
    "configurationState": "active",
    "activeProfileAvailable": True,
    "activeProfileRevisions": {"embedding": 2, "retrieval": 3},
    "capabilities": CAPABILITIES,
    "embedding": EMBEDDING,
    "issues": [{"field": "rerank", "code": "unavailable", "retryable": True, "extra": 1}],
    "retrieval": RETRIEVAL,
    "unknown": "dropped",
}
# A knowledge base still being set up: settings are a draft that is edited in place.
DRAFT: dict[str, JsonValue] = {
    "revision": 1,
    "configurationState": "setup-required",
    "activeProfileAvailable": False,
    "activeProfileRevisions": {},
    "capabilities": {**CAPABILITIES, "deep": False, "query": False},
    "embedding": None,
    "issues": [],
    "retrieval": None,
}
EMBEDDING_ONLY: dict[str, JsonValue] = {
    **ACTIVE,
    "activeProfileRevisions": {"embedding": 2},
    "retrieval": None,
}
SNAKE_CASE: dict[str, JsonValue] = {
    "revision": 5,
    "configuration_state": "pending-validation",
    "active_profile_available": True,
    "active_profile_revisions": {"embedding": 2, "retrieval": None},
    "capabilities": {**{k: v for k, v in CAPABILITIES.items() if k != "sourceSync"}, "source_sync": True},
    "embedding": {"model": "m", "plugin_id": "p", "provider": "o", "vector_space_id": "vs-2"},
    "issues": [],
    "retrieval": {
        "default_mode": "research",
        "reasoning_model": {"model": "m", "plugin_id": "p", "provider": "o"},
        "rerank": {"enabled": False},
        "score_threshold": {"enabled": False},
        "top_k": 100,
    },
}
MIGRATION_REPLY: dict[str, JsonValue] = {
    "candidatePublicationFingerprint": "fp-1",
    "changedKind": "embedding",
    "checkpoint": "candidate-built",
    "completedAt": None,
    "createdAt": "2026-01-01T00:00:00Z",
    "errorCode": None,
    "evaluationSummary": {"passed": True, "score": 0.9, "samples": 12, "note": "ok"},
    "id": MIGRATION,
    "knowledgeSpaceId": "ks-1",
    "rebuildScope": "full-vector-space",
    "runState": "running",
    "updatedAt": "2026-01-01T00:05:00+00:00",
    "unknown": "dropped",
}
MIGRATION_SNAKE_CASE: dict[str, JsonValue] = {
    "changed_kind": "retrieval",
    "checkpoint": "activated",
    "completed_at": "2026-01-02T00:00:00Z",
    "created_at": "2026-01-01T00:00:00Z",
    "error_code": "E1",
    "id": MIGRATION,
    "knowledge_space_id": "ks-1",
    "rebuild_scope": "clone-publication",
    "run_state": "succeeded",
    "updated_at": "2026-01-02T00:00:00Z",
}

EMBEDDING_CHOICE: dict[str, JsonValue] = {"model": "text-embedding-3-small", "pluginId": "p", "provider": "openai"}
RETRIEVAL_CHOICE: dict[str, JsonValue] = {
    "defaultMode": "deep",
    "reasoningModel": REASONING,
    "rerank": {"enabled": True, "model": RERANK_MODEL},
    "scoreThreshold": {"enabled": False},
    "topK": 20,
}
CHANGE_EMBEDDING: dict[str, JsonValue] = {"expectedRevision": 5, "embedding": EMBEDDING_CHOICE}
CHANGE_RETRIEVAL: dict[str, JsonValue] = {"expectedRevision": 5, "retrieval": RETRIEVAL_CHOICE}
CHANGE_BOTH: dict[str, JsonValue] = {**CHANGE_EMBEDDING, "retrieval": RETRIEVAL_CHOICE}


def _get(*replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", SETTINGS_PATH, None, replies)


def _patch(body: JsonValue, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("PATCH", SETTINGS_PATH, body, replies)


def _migration(*replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", MIGRATION_PATH, None, replies)


SUCCESS: dict[str, ConsoleCase] = {
    "get_active": _get(ACTIVE),
    "get_draft": _get(DRAFT),
    "get_embedding_only": _get(EMBEDDING_ONLY),
    "get_snake_case_reply": _get(SNAKE_CASE),
    "migration": _migration(MIGRATION_REPLY),
    "migration_snake_case_reply": _migration(MIGRATION_SNAKE_CASE),
    # Draft settings: one read, one in-place update.
    "patch_draft_embedding": _patch({"expectedRevision": 1, "embedding": EMBEDDING_CHOICE}, DRAFT, ACTIVE),
    "patch_draft_both": _patch({**CHANGE_BOTH, "expectedRevision": 9}, DRAFT, ACTIVE),
    "patch_draft_retrieval_snake_case_body": _patch(
        {
            "expected_revision": 1,
            "retrieval": {
                "default_mode": "research",
                "reasoning_model": {"model": "m", "plugin_id": "p", "provider": "o"},
                "rerank": {"enabled": True, "model": RERANK_MODEL},
                "score_threshold": {"enabled": True, "stage": "mode-final", "value": 0.2},
                "top_k": 1,
            },
        },
        DRAFT,
        SNAKE_CASE,
    ),
    # Active profiles: the changed model starts a migration, or applies at once.
    "patch_embedding_starts_migration": _patch(CHANGE_EMBEDDING, ACTIVE, MIGRATION_REPLY),
    "patch_embedding_migration_snake_case_reply": _patch(CHANGE_EMBEDDING, ACTIVE, MIGRATION_SNAKE_CASE),
    "patch_embedding_applied_at_once": _patch(CHANGE_EMBEDDING, ACTIVE, EMBEDDING, EMBEDDING_ONLY),
    "patch_retrieval_starts_migration": _patch(
        CHANGE_RETRIEVAL, ACTIVE, {**MIGRATION_REPLY, "changedKind": "retrieval", "rebuildScope": "clone-publication"}
    ),
    "patch_retrieval_applied_at_once": _patch(CHANGE_RETRIEVAL, ACTIVE, RETRIEVAL, SNAKE_CASE),
    "patch_embedding_on_embedding_only": _patch(CHANGE_EMBEDDING, EMBEDDING_ONLY, MIGRATION_REPLY),
}

# Changes the settings rule refuses after reading the current settings.
REFUSED: dict[str, ConsoleCase] = {
    "stale_revision": _patch({**CHANGE_EMBEDDING, "expectedRevision": 4}, ACTIVE),
    "stale_revision_both": _patch({**CHANGE_BOTH, "expectedRevision": 6}, ACTIVE),
    "both_models_on_active": _patch(CHANGE_BOTH, ACTIVE),
    "retrieval_without_active_retrieval": _patch(CHANGE_RETRIEVAL, EMBEDDING_ONLY),
}

INVALID_INPUT: dict[str, ConsoleCase] = {
    "patch_empty": _patch({}),
    "patch_no_setting": _patch({"expectedRevision": 1}),
    "patch_revision_zero": _patch({"expectedRevision": 0, "embedding": EMBEDDING_CHOICE}),
    "patch_no_revision": _patch({"embedding": EMBEDDING_CHOICE}),
    "patch_unknown_key": _patch({**CHANGE_EMBEDDING, "other": 1}),
    "patch_embedding_unknown_key": _patch({"expectedRevision": 1, "embedding": {**EMBEDDING_CHOICE, "dimension": 3}}),
    "patch_embedding_empty_model": _patch({"expectedRevision": 1, "embedding": {**EMBEDDING_CHOICE, "model": ""}}),
    "patch_rerank_disabled": _patch(
        {"expectedRevision": 1, "retrieval": {**RETRIEVAL_CHOICE, "rerank": {"enabled": False}}}
    ),
    "patch_rerank_without_model": _patch(
        {"expectedRevision": 1, "retrieval": {**RETRIEVAL_CHOICE, "rerank": {"enabled": True}}}
    ),
    "patch_top_k_too_large": _patch({"expectedRevision": 1, "retrieval": {**RETRIEVAL_CHOICE, "topK": 101}}),
    "patch_unknown_mode": _patch({"expectedRevision": 1, "retrieval": {**RETRIEVAL_CHOICE, "defaultMode": "slow"}}),
    "patch_threshold_out_of_range": _patch(
        {
            "expectedRevision": 1,
            "retrieval": {**RETRIEVAL_CHOICE, "scoreThreshold": {"enabled": True, "value": 1.5}},
        }
    ),
    "patch_unknown_threshold_stage": _patch(
        {
            "expectedRevision": 1,
            "retrieval": {**RETRIEVAL_CHOICE, "scoreThreshold": {"enabled": True, "stage": "early", "value": 0.5}},
        }
    ),
    "patch_not_json": ConsoleCase("PATCH", SETTINGS_PATH, content_type="text/plain"),
    "patch_body_is_a_list": _patch(["x"]),
    "migration_unsafe_id": ConsoleCase("GET", f"{SETTINGS_PATH}/migrations/a%25b", None, (MIGRATION_REPLY,)),
}

# Remote replies Dify cannot read.
BAD_REPLY: dict[str, ConsoleCase] = {
    "get_empty": _get({}),
    "get_not_object": _get(["x"]),
    "get_null": _get(None),
    "get_revision_zero": _get({**ACTIVE, "revision": 0}),
    "get_unknown_state": _get({**ACTIVE, "configurationState": "paused"}),
    "get_rerank_unknown_key": _get({**ACTIVE, "retrieval": {**RETRIEVAL, "rerank": {"enabled": True, "extra": 1}}}),
    "get_top_k_too_large": _get({**ACTIVE, "retrieval": {**RETRIEVAL, "topK": 101}}),
    "get_unknown_issue_code": _get({**ACTIVE, "issues": [{"field": "rerank", "code": "odd", "retryable": True}]}),
    "get_missing_embedding_key": _get({k: v for k, v in ACTIVE.items() if k != "embedding"}),
    "migration_empty": _migration({}),
    "migration_unknown_run_state": _migration({**MIGRATION_REPLY, "runState": "paused"}),
    "migration_bad_time": _migration({**MIGRATION_REPLY, "createdAt": "yesterday"}),
    "migration_nested_summary": _migration({**MIGRATION_REPLY, "evaluationSummary": {"detail": {"a": 1}}}),
    "patch_current_unreadable": _patch(CHANGE_EMBEDDING, {}),
    "patch_draft_update_unreadable": _patch({"expectedRevision": 1, "embedding": EMBEDDING_CHOICE}, DRAFT, {}),
    "patch_migration_unreadable": _patch(CHANGE_EMBEDDING, ACTIVE, {"runState": "running"}),
    "patch_embedding_result_unreadable": _patch(CHANGE_EMBEDDING, ACTIVE, {"model": "m"}),
    "patch_embedding_result_not_object": _patch(CHANGE_EMBEDDING, ACTIVE, ["x"]),
    "patch_retrieval_result_unreadable": _patch(CHANGE_RETRIEVAL, ACTIVE, {"defaultMode": "fast"}),
    "patch_refreshed_settings_unreadable": _patch(CHANGE_EMBEDDING, ACTIVE, EMBEDDING, {}),
}

# Every route with the replies of its longest path, for failures at each of its steps.
ROUTES: dict[str, ConsoleCase] = {
    "get": _get(ACTIVE),
    "migration": _migration(MIGRATION_REPLY),
    "patch_draft": _patch({"expectedRevision": 1, "embedding": EMBEDDING_CHOICE}, DRAFT, ACTIVE),
    "patch_embedding": _patch(CHANGE_EMBEDDING, ACTIVE, EMBEDDING, EMBEDDING_ONLY),
    "patch_retrieval": _patch(CHANGE_RETRIEVAL, ACTIVE, RETRIEVAL, ACTIVE),
}


def _cases() -> Iterator[tuple[str, ConsoleCase]]:
    for group, table in (
        ("success", SUCCESS),
        ("refused", REFUSED),
        ("invalid_input", INVALID_INPUT),
        ("bad_reply", BAD_REPLY),
    ):
        for name, case in table.items():
            yield f"{group}/{name}", case
    for route, case in ROUTES.items():
        for step in range(len(case.replies)):
            for name, issuer_error in ISSUER_ERRORS.items():
                yield (
                    f"issuer_error/{route}/step{step}/{name}",
                    replace(case, issuer_error=issuer_error, issuer_error_at=step),
                )
            for name, remote_error in REMOTE_ERRORS.items():
                yield (
                    f"remote_error/{route}/step{step}/{name}",
                    replace(case, remote_error=remote_error, remote_error_at=step),
                )
        yield f"feature_off/{route}", replace(case, enabled=False)
        yield f"rate_limited/{route}", replace(case, rate_limited=True)
    yield "feature_off/invalid_input", replace(INVALID_INPUT["patch_empty"], enabled=False)
    yield "feature_off/rate_limited", replace(ROUTES["patch_draft"], enabled=False, rate_limited=True)
    yield "rate_limited/invalid_input", replace(INVALID_INPUT["patch_empty"], rate_limited=True)


CASES: dict[str, ConsoleCase] = dict(_cases())
