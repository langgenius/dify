"""How import markers are stored in a source's metadata, read and written by the source imports gateway.

Stored shapes, which earlier Dify versions also wrote and read:

- ``pendingImport``: ``kind``, ``previewWorkflowId`` (only when there is one), ``workflowId`` and
  ``syncPolicy``.
- ``lastImport`` of a completed run: ``kind``, ``previewWorkflowId`` (only when there is one),
  ``policyRevision``, ``state`` (``completed``), ``syncPolicy`` and ``workflowId``.
- ``lastImport`` of a run that did not complete: ``errorCode``, ``errorMessage``, ``kind``,
  ``previewWorkflowId`` (``None`` when there is none), ``state``, ``syncPolicy`` and ``workflowId``.
- ``initialImport`` of a website source created with a first crawl: ``workflowId`` and optionally
  ``syncPolicy``; it counts only while ``providerKind`` is ``website``.

KnowledgeFS merges metadata, so writing ``None`` under a key removes that marker. Every change also
writes ``preview`` as ``False``. Each change keeps the key order earlier versions wrote.
"""

from collections.abc import Mapping

from domain.knowledge_fs.source_import_markers import (
    CompletedImportMarker,
    FailedImportMarker,
    ImportMarker,
    ImportMarkerKind,
    LastImportMarker,
    RecordedSyncPolicy,
    initial_website_import,
)
from services.knowledge_fs.source_imports.contracts import (
    ImportEnded,
    ImportPending,
    ImportResumed,
    ImportStateChange,
)

_PENDING_IMPORT_KEY = "pendingImport"
_LAST_IMPORT_KEY = "lastImport"
_INITIAL_IMPORT_KEY = "initialImport"
_PREVIEW_KEY = "preview"
_PROVIDER_KIND_KEY = "providerKind"
_WEBSITE_PROVIDER_KIND = "website"
_COMPLETED_STATE = "completed"


def pending_import(metadata: Mapping[str, object]) -> ImportMarker | None:
    """The source's ``pendingImport``; ``None`` when it holds none or not a marker of a known kind."""
    return _marker(metadata.get(_PENDING_IMPORT_KEY))


def last_import(metadata: Mapping[str, object]) -> LastImportMarker | None:
    """The source's ``lastImport``; completed exactly when its ``state`` is ``completed``.

    A ``policyRevision`` that is not a whole number of at least zero reads as not recorded.
    """
    value = metadata.get(_LAST_IMPORT_KEY)
    marker = _marker(value)
    if marker is None or not isinstance(value, Mapping):
        return None
    state = value.get("state")
    if state == _COMPLETED_STATE:
        return CompletedImportMarker(marker=marker, policy_revision=_revision(value.get("policyRevision")))
    return FailedImportMarker(
        marker=marker,
        state=_text(state),
        error_code=_text(value.get("errorCode")),
        error_message=_text(value.get("errorMessage")),
    )


def initial_import(metadata: Mapping[str, object]) -> ImportMarker | None:
    """A website source's first crawl as a website import marker; ``None`` for any other source."""
    value = metadata.get(_INITIAL_IMPORT_KEY)
    if not isinstance(value, Mapping) or metadata.get(_PROVIDER_KIND_KEY) != _WEBSITE_PROVIDER_KIND:
        return None
    workflow_id = value.get("workflowId")
    if not isinstance(workflow_id, str):
        return None
    sync_policy = value.get("syncPolicy")
    return initial_website_import(
        workflow_id, RecordedSyncPolicy(sync_policy) if isinstance(sync_policy, Mapping) else None
    )


def metadata_change(change: ImportStateChange) -> dict[str, object]:
    """The metadata merge patch that applies ``change``."""
    match change:
        case ImportPending(marker=marker):
            return {_PREVIEW_KEY: False, _PENDING_IMPORT_KEY: _pending(marker)}
        case ImportEnded(marker=marker):
            return {_PENDING_IMPORT_KEY: None, _LAST_IMPORT_KEY: _ended(marker), _PREVIEW_KEY: False}
        case ImportResumed(marker=marker):
            return {
                _INITIAL_IMPORT_KEY: None,
                _LAST_IMPORT_KEY: None,
                _PREVIEW_KEY: False,
                _PENDING_IMPORT_KEY: _pending(marker),
            }


def _marker(value: object) -> ImportMarker | None:
    if not isinstance(value, Mapping):
        return None
    kind = value.get("kind")
    workflow_id = value.get("workflowId")
    if kind not in {member.value for member in ImportMarkerKind} or not isinstance(workflow_id, str):
        return None
    return ImportMarker(
        kind=ImportMarkerKind(kind),
        workflow_id=workflow_id,
        sync_policy=RecordedSyncPolicy(value.get("syncPolicy")),
        preview_workflow_id=_text(value.get("previewWorkflowId")),
    )


def _pending(marker: ImportMarker) -> dict[str, object]:
    return {
        "kind": marker.kind.value,
        **_preview_workflow(marker),
        "workflowId": marker.workflow_id,
        "syncPolicy": marker.sync_policy.value,
    }


def _ended(ended: LastImportMarker) -> dict[str, object]:
    marker = ended.marker
    match ended:
        case CompletedImportMarker(policy_revision=policy_revision):
            return {
                "kind": marker.kind.value,
                **_preview_workflow(marker),
                "policyRevision": policy_revision,
                "state": _COMPLETED_STATE,
                "syncPolicy": marker.sync_policy.value,
                "workflowId": marker.workflow_id,
            }
        case FailedImportMarker(state=state, error_code=error_code, error_message=error_message):
            return {
                "errorCode": error_code,
                "errorMessage": error_message,
                "kind": marker.kind.value,
                "previewWorkflowId": marker.preview_workflow_id,
                "state": state,
                "syncPolicy": marker.sync_policy.value,
                "workflowId": marker.workflow_id,
            }


def _preview_workflow(marker: ImportMarker) -> dict[str, object]:
    return {} if marker.preview_workflow_id is None else {"previewWorkflowId": marker.preview_workflow_id}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _revision(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value
