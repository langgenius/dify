import json

import pytest

from domain.knowledge_fs.source_import_markers import (
    MANUAL_SYNC_POLICY,
    CompletedImportMarker,
    FailedImportMarker,
    ImportMarker,
    ImportMarkerInvalidError,
    ImportMarkerKind,
    RecordedSyncPolicy,
    SyncPolicySetting,
)
from enums.knowledge_fs import KnowledgeFSSyncPolicyMode
from services.knowledge_fs.source_imports.contracts import ImportEnded, ImportPending, ImportResumed
from services.knowledge_fs.source_imports.markers import initial_import, last_import, metadata_change, pending_import

_POLICY = {"customIntervalSeconds": None, "enabled": True, "mode": "interval"}


def _marker(preview_workflow_id: str | None = None) -> ImportMarker:
    return ImportMarker(
        kind=ImportMarkerKind.ONLINE_DOCUMENT_IMPORT,
        workflow_id="run-1",
        sync_policy=RecordedSyncPolicy(_POLICY),
        preview_workflow_id=preview_workflow_id,
    )


def test_pending_marker_round_trips_with_main_key_order() -> None:
    marker = _marker(preview_workflow_id="preview-1")

    patch = metadata_change(ImportPending(marker))

    assert json.dumps(patch) == json.dumps(
        {
            "preview": False,
            "pendingImport": {
                "kind": "online-document-import",
                "previewWorkflowId": "preview-1",
                "workflowId": "run-1",
                "syncPolicy": _POLICY,
            },
        }
    )
    assert pending_import({"pendingImport": patch["pendingImport"]}) == marker


def test_completed_marker_records_policy_revision() -> None:
    completed = _marker().completed("run-2", policy_revision=4)

    patch = metadata_change(ImportEnded(completed))

    assert json.dumps(patch) == json.dumps(
        {
            "pendingImport": None,
            "lastImport": {
                "kind": "online-document-import",
                "policyRevision": 4,
                "state": "completed",
                "syncPolicy": _POLICY,
                "workflowId": "run-2",
            },
            "preview": False,
        }
    )
    assert last_import({"lastImport": patch["lastImport"]}) == completed


def test_failed_marker_always_names_preview_run() -> None:
    failed = _marker().failed("run-1", state="failed", error_code="boom", error_message="Broke")

    patch = metadata_change(ImportEnded(failed))

    assert json.dumps(patch["lastImport"]) == json.dumps(
        {
            "errorCode": "boom",
            "errorMessage": "Broke",
            "kind": "online-document-import",
            "previewWorkflowId": None,
            "state": "failed",
            "syncPolicy": _POLICY,
            "workflowId": "run-1",
        }
    )
    assert last_import({"lastImport": patch["lastImport"]}) == failed


def test_resumed_marker_removes_last_and_initial_imports() -> None:
    patch = metadata_change(ImportResumed(_marker()))

    assert list(patch) == ["initialImport", "lastImport", "preview", "pendingImport"]
    assert patch["initialImport"] is None
    assert patch["lastImport"] is None


@pytest.mark.parametrize(
    "value",
    [None, "text", {"kind": "unknown", "workflowId": "run-1"}, {"kind": "online-drive-import", "workflowId": 7}],
)
def test_values_that_are_not_markers_read_as_none(value: object) -> None:
    assert pending_import({"pendingImport": value}) is None
    assert last_import({"lastImport": value}) is None


def test_stored_sync_policy_is_carried_unchanged() -> None:
    stored = {"kind": "website-crawl-import", "workflowId": "run-1", "syncPolicy": ["not", "a", "policy"]}

    marker = pending_import({"pendingImport": stored})

    assert marker is not None
    assert metadata_change(ImportPending(marker.for_run("run-2")))["pendingImport"] == {
        "kind": "website-crawl-import",
        "workflowId": "run-2",
        "syncPolicy": ["not", "a", "policy"],
    }
    with pytest.raises(ImportMarkerInvalidError):
        marker.sync_policy.decode()


@pytest.mark.parametrize("revision", [-1, True, "3", 1.5])
def test_unusable_policy_revision_reads_as_not_recorded(revision: object) -> None:
    stored = {"kind": "online-drive-import", "workflowId": "run-1", "state": "completed", "policyRevision": revision}

    marker = last_import({"lastImport": stored})

    assert isinstance(marker, CompletedImportMarker)
    assert marker.policy_revision is None


def test_last_import_not_completed_is_failed_marker() -> None:
    stored = {"kind": "online-drive-import", "workflowId": "run-1", "state": 3, "errorCode": "x"}

    marker = last_import({"lastImport": stored})

    assert marker == FailedImportMarker(
        marker=ImportMarker(
            kind=ImportMarkerKind.ONLINE_DRIVE_IMPORT, workflow_id="run-1", sync_policy=RecordedSyncPolicy(None)
        ),
        state=None,
        error_code="x",
        error_message=None,
    )


def test_initial_import_counts_only_for_website_sources() -> None:
    first_crawl = {"workflowId": "run-1"}

    assert initial_import({"initialImport": first_crawl, "providerKind": "notion"}) is None
    assert initial_import({"initialImport": {"workflowId": 1}, "providerKind": "website"}) is None
    assert initial_import({"initialImport": first_crawl, "providerKind": "website"}) == ImportMarker(
        kind=ImportMarkerKind.WEBSITE_CRAWL_IMPORT, workflow_id="run-1", sync_policy=MANUAL_SYNC_POLICY
    )
    recorded = initial_import(
        {"initialImport": {"workflowId": "run-1", "syncPolicy": _POLICY}, "providerKind": "website"}
    )
    assert recorded is not None
    assert recorded.sync_policy == RecordedSyncPolicy(_POLICY)


def test_recorded_policy_decodes_custom_interval() -> None:
    policy = SyncPolicySetting(mode=KnowledgeFSSyncPolicyMode.CUSTOM, enabled=True, custom_interval_seconds=7_200)

    assert RecordedSyncPolicy.of(policy).decode() == policy
