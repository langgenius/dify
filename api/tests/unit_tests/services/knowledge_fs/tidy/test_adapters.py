"""The Tidy gateway: what it sends KnowledgeFS and how it reads the replies."""

from datetime import UTC, datetime

import pytest
from pydantic import JsonValue

from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.tidy.adapters import RemoteTidyGateway
from services.knowledge_fs.tidy.contracts import (
    TidyAction,
    TidyActionName,
    TidyCurrentScan,
    TidyDocumentCard,
    TidyFindingFilter,
    TidyFindingKind,
    TidyFindingStatus,
    TidyFurtherAction,
    TidyFurtherActionName,
    TidyRetryResult,
    TidyScanFilter,
    TidyScanState,
    TidySettingsChange,
    TidySettingsError,
)
from tests.helpers.unit.knowledge_fs_console import RecordingRemote

FINDING_ID = "f" * 64
SETTINGS_REPLY: JsonValue = {
    "enabled": True,
    "conflicts": False,
    "revision": 1,
    "lastError": "authorization_failed",
    "updatedAt": "2026-11-03",
}
FINDING_REPLY: JsonValue = {
    "id": FINDING_ID,
    "kind": "conflict",
    "left": {
        "documentId": "doc-a",
        "revision": 1,
        "title": "A",
        "chunkId": "chunk-a",
        "start": 0,
        "end": 3,
        "text": "十四天",
    },
    "right": {
        "documentId": "doc-b",
        "revision": 2,
        "title": "B",
        "chunkId": "chunk-b",
        "start": 0,
        "end": 2,
        "text": "七天",
    },
    "reason": "期限不同",
    "similarity": None,
    "status": "disabled",
    "revision": 2,
    "actionId": "action-1",
    "createdAt": "2026-11-03",
}


def _grant(operation: KnowledgeFSOperation) -> SpaceGrant:
    return SpaceGrant(
        operation=operation,
        workspace_id="ws-1",
        knowledge_space_id="ks-1",
        knowledge_space_revision=9,
        capability_token="capability-token",
        trace_id="trace-1",
        expires_at=datetime(2030, 1, 1, tzinfo=UTC),
    )


def _gateway(reply: JsonValue) -> tuple[RemoteTidyGateway, RecordingRemote]:
    remote = RecordingRemote(reply=reply)
    return RemoteTidyGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)), remote


def test_settings_are_read_and_changed_with_only_the_fields_the_caller_set() -> None:
    gateway, remote = _gateway(SETTINGS_REPLY)

    settings = gateway.get_settings(grant=_grant(KnowledgeFSOperation.GET_TIDY_SETTINGS))
    # Text-only scanning makes no model calls, so it needs no token acknowledgment.
    gateway.update_settings(
        grant=_grant(KnowledgeFSOperation.UPDATE_TIDY_SETTINGS),
        change=TidySettingsChange(enabled=True, conflicts=False, expected_revision=0, acknowledge_token_usage=False),
    )
    gateway.update_settings(
        grant=_grant(KnowledgeFSOperation.UPDATE_TIDY_SETTINGS),
        change=TidySettingsChange(enabled=False, conflicts=None, expected_revision=1, acknowledge_token_usage=False),
    )

    assert settings.last_error is TidySettingsError.AUTHORIZATION_FAILED
    assert (settings.enabled, settings.conflicts, settings.revision, settings.updated_at) == (
        True,
        False,
        1,
        "2026-11-03",
    )
    assert [(request["method"], request["path"]) for request in remote.requests] == [
        ("GET", "/knowledge-spaces/ks-1/tidy/settings"),
        ("PATCH", "/knowledge-spaces/ks-1/tidy/settings"),
        ("PATCH", "/knowledge-spaces/ks-1/tidy/settings"),
    ]
    assert remote.requests[0]["payload"] is None
    assert remote.requests[1]["payload"] == {
        "enabled": True,
        "conflicts": False,
        "expectedRevision": 0,
        "acknowledgeTokenUsage": False,
    }
    assert remote.requests[2]["payload"] == {"enabled": False, "expectedRevision": 1, "acknowledgeTokenUsage": False}
    assert all(
        (request["namespace_id"], request["knowledge_space_id"], request["capability_token"], request["trace_id"])
        == ("ws-1", "ks-1", "capability-token", "trace-1")
        for request in remote.requests
    )


def test_the_summary_reports_counts_progress_and_the_document_being_scanned() -> None:
    gateway, remote = _gateway(
        {
            "findings": [{"status": "open", "kind": "similar", "count": 2}],
            "documents": {"pending": 1, "scanning": 0, "complete": 4, "failed": 1},
            "modelCalls": 0,
            "current": {"documentId": "doc-a", "title": "Big.txt", "passagesDone": 179, "passagesTotal": 285},
        }
    )

    summary = gateway.get_summary(grant=_grant(KnowledgeFSOperation.GET_TIDY_SUMMARY))

    assert summary.documents.failed == 1
    assert (summary.findings[0].kind, summary.findings[0].status, summary.findings[0].count) == (
        TidyFindingKind.SIMILAR,
        TidyFindingStatus.OPEN,
        2,
    )
    assert summary.current == TidyCurrentScan(
        document_id="doc-a", title="Big.txt", passages_done=179, passages_total=285
    )
    assert remote.requests[0]["path"] == "/knowledge-spaces/ks-1/tidy/summary"


def test_an_idle_scanner_has_no_current_document() -> None:
    gateway, _ = _gateway(
        {"findings": [], "documents": {"pending": 0, "scanning": 0, "complete": 0, "failed": 0}, "modelCalls": 0}
    )

    assert gateway.get_summary(grant=_grant(KnowledgeFSOperation.GET_TIDY_SUMMARY)).current is None


def test_list_filters_become_query_parameters_in_a_stable_order() -> None:
    gateway, remote = _gateway({"items": [], "nextCursor": None})

    gateway.list_findings(
        grant=_grant(KnowledgeFSOperation.LIST_TIDY_FINDINGS),
        filters=TidyFindingFilter(cursor="a" * 64, status=TidyFindingStatus.OPEN, kind=TidyFindingKind.SIMILAR),
    )
    gateway.list_findings(grant=_grant(KnowledgeFSOperation.LIST_TIDY_FINDINGS), filters=TidyFindingFilter())
    gateway.list_scans(
        grant=_grant(KnowledgeFSOperation.LIST_TIDY_SCANS), filters=TidyScanFilter(state=TidyScanState.FAILED)
    )

    assert [request["query"] for request in remote.requests] == [
        [["cursor", "a" * 64], ["status", "open"], ["kind", "similar"]],
        [],
        [["state", "failed"]],
    ]


def test_finding_pages_carry_document_cards_and_tolerate_older_knowledge_fs() -> None:
    card: JsonValue = {
        "title": "Handbook",
        "mimeType": "text/html",
        "sizeBytes": 2048,
        "publishedAt": "2026-08-01T00:00:00.000Z",
        "enabled": False,
    }
    gateway, _ = _gateway({"items": [FINDING_REPLY], "nextCursor": "c" * 64, "documents": {"doc-1": card}})
    older, _ = _gateway({"items": [], "nextCursor": None})
    grant = _grant(KnowledgeFSOperation.LIST_TIDY_FINDINGS)

    page = gateway.list_findings(grant=grant, filters=TidyFindingFilter())

    assert page.documents == {
        "doc-1": TidyDocumentCard(
            title="Handbook",
            mime_type="text/html",
            size_bytes=2048,
            published_at="2026-08-01T00:00:00.000Z",
            enabled=False,
        )
    }
    assert (page.items[0].left.text, page.items[0].right.text, page.next_cursor) == ("十四天", "七天", "c" * 64)
    assert page.items[0].stale is False
    assert older.list_findings(grant=grant, filters=TidyFindingFilter()).documents == {}


def test_an_action_names_the_finding_in_the_path_and_sends_further_actions_without_nulls() -> None:
    gateway, remote = _gateway(FINDING_REPLY)

    finding = gateway.act_on_finding(
        grant=_grant(KnowledgeFSOperation.ACT_ON_TIDY_FINDING),
        finding_id=FINDING_ID,
        action=TidyAction(
            expected_revision=1,
            action=TidyActionName.DISABLE_DOCUMENT,
            document_id="doc-b",
            also=(TidyFurtherAction(finding_id="e" * 64, expected_revision=2, action=TidyFurtherActionName.REVIEW),),
        ),
    )

    assert (finding.status, finding.action_id) == (TidyFindingStatus.DISABLED, "action-1")
    assert remote.requests[0]["path"] == f"/knowledge-spaces/ks-1/tidy/findings/{FINDING_ID}/actions"
    assert remote.requests[0]["payload"] == {
        "expectedRevision": 1,
        "action": "disable_document",
        "documentId": "doc-b",
        "also": [{"findingId": "e" * 64, "expectedRevision": 2, "action": "review"}],
    }


def test_retry_reports_how_many_scans_were_resumed() -> None:
    gateway, remote = _gateway({"resumed": 1})

    assert gateway.retry_scans(grant=_grant(KnowledgeFSOperation.RETRY_TIDY_SCANS)) == TidyRetryResult(resumed=1)
    assert (remote.requests[0]["method"], remote.requests[0]["path"]) == ("POST", "/knowledge-spaces/ks-1/tidy/retry")


@pytest.mark.parametrize(
    "reply",
    [None, ["not", "an", "object"], {"enabled": True}, {**SETTINGS_REPLY, "lastError": "unknown_reason"}],  # type: ignore[dict-item]
)
def test_a_reply_outside_the_contract_is_reported_as_an_invalid_remote_reply(reply: JsonValue) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.get_settings(grant=_grant(KnowledgeFSOperation.GET_TIDY_SETTINGS))
