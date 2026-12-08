"""The markers a source keeps in its metadata while an asynchronous import runs and after it ends.

Dify commits an import by marking the source: ``pendingImport`` names the running import, and
``lastImport`` records how it ended. A source created with a first website crawl names that
crawl in ``initialImport`` instead. The background task that finishes an import, a retry of the
run and the console all read these markers, so they keep one shape:

- A marker is a mapping with a known ``kind``, the run's ``workflowId`` and the ``syncPolicy``
  the source takes once the import completes; a crawl preview selection also names its
  ``previewWorkflowId``.
- A marker belongs to one run: a marker naming another run is not this run's marker.
- Writing ``None`` under a marker key removes the marker (KnowledgeFS merges metadata).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from enums.knowledge_fs import KnowledgeFSSyncPolicyMode

PENDING_IMPORT_KEY = "pendingImport"
LAST_IMPORT_KEY = "lastImport"
INITIAL_IMPORT_KEY = "initialImport"
PREVIEW_KEY = "preview"
_PROVIDER_KIND_KEY = "providerKind"
_WEBSITE_PROVIDER_KIND = "website"
_COMPLETED_STATE = "completed"
_MIN_CUSTOM_INTERVAL_SECONDS = 3_600
_MAX_CUSTOM_INTERVAL_SECONDS = 2_592_000

# The sync policy of a source whose first website crawl did not record one.
MANUAL_SYNC_POLICY: Mapping[str, object] = {"enabled": False, "mode": "manual"}


class ImportMarkerKind(StrEnum):
    CRAWL_PREVIEW_SELECTION = "crawl-preview-selection"
    WEBSITE_CRAWL_IMPORT = "website-crawl-import"
    ONLINE_DOCUMENT_IMPORT = "online-document-import"
    ONLINE_DRIVE_IMPORT = "online-drive-import"


class ImportMarkerInvalidError(Exception):
    """A marker's sync policy is not one a source can take."""


@dataclass(frozen=True, slots=True)
class MarkerSyncPolicy:
    mode: KnowledgeFSSyncPolicyMode
    enabled: bool
    custom_interval_seconds: int | None


def matching_import_marker(value: object, workflow_id: str) -> Mapping[str, object] | None:
    """``value`` when it is an import marker of ``workflow_id``, else ``None``."""
    if not isinstance(value, Mapping):
        return None
    kinds = {kind.value for kind in ImportMarkerKind}
    if value.get("kind") not in kinds or value.get("workflowId") != workflow_id:
        return None
    return value


def matching_initial_website_import_marker(
    metadata: Mapping[str, object], workflow_id: str
) -> Mapping[str, object] | None:
    """The first website crawl of ``workflow_id``, read as a website import marker; else ``None``.

    A first crawl that recorded no sync policy takes ``MANUAL_SYNC_POLICY``.
    """
    value = metadata.get(INITIAL_IMPORT_KEY)
    if (
        not isinstance(value, Mapping)
        or value.get("workflowId") != workflow_id
        or metadata.get(_PROVIDER_KIND_KEY) != _WEBSITE_PROVIDER_KIND
    ):
        return None
    sync_policy = value.get("syncPolicy")
    return {
        "kind": ImportMarkerKind.WEBSITE_CRAWL_IMPORT.value,
        "syncPolicy": sync_policy if isinstance(sync_policy, Mapping) else MANUAL_SYNC_POLICY,
        "workflowId": workflow_id,
    }


def pending_import_marker(
    *, kind: object, preview_workflow_id: object, workflow_id: str, sync_policy: object
) -> dict[str, object]:
    """The ``pendingImport`` marker of a running import; ``previewWorkflowId`` only when there is one."""
    return {
        "kind": kind,
        **({"previewWorkflowId": preview_workflow_id} if preview_workflow_id is not None else {}),
        "workflowId": workflow_id,
        "syncPolicy": sync_policy,
    }


def completed_import_marker(marker: Mapping[str, object], workflow_id: str) -> dict[str, object]:
    """The ``lastImport`` marker of an import that completed, carried over from its pending marker."""
    preview_workflow_id = marker.get("previewWorkflowId")
    return {
        "kind": marker.get("kind"),
        **({"previewWorkflowId": preview_workflow_id} if preview_workflow_id is not None else {}),
        "state": _COMPLETED_STATE,
        "syncPolicy": marker.get("syncPolicy"),
        "workflowId": workflow_id,
    }


def failed_import_marker(
    marker: Mapping[str, object],
    *,
    workflow_id: str,
    state: str,
    error_code: str | None,
    error_message: str | None,
) -> dict[str, object]:
    """The ``lastImport`` marker of an import whose run ended without completing."""
    return {
        "errorCode": error_code,
        "errorMessage": error_message,
        "kind": marker.get("kind"),
        "previewWorkflowId": marker.get("previewWorkflowId"),
        "state": state,
        "syncPolicy": marker.get("syncPolicy"),
        "workflowId": workflow_id,
    }


def is_completed_marker(marker: Mapping[str, object] | None) -> bool:
    return marker is not None and marker.get("state") == _COMPLETED_STATE


def marker_sync_policy(marker: Mapping[str, object]) -> MarkerSyncPolicy:
    """The sync policy a marker asks for.

    Raises ``ImportMarkerInvalidError`` when it is not a mapping of ``enabled`` (a boolean),
    ``mode`` and, exactly for the custom mode, ``customIntervalSeconds`` between one hour and
    thirty days.
    """
    value = marker.get("syncPolicy")
    if not isinstance(value, Mapping):
        raise ImportMarkerInvalidError("Import marker has no sync policy")
    allowed = {"enabled", "mode", "customIntervalSeconds", "custom_interval_seconds"}
    if any(key not in allowed for key in value):
        raise ImportMarkerInvalidError("Import marker sync policy has unknown fields")
    enabled = value.get("enabled")
    mode = value.get("mode")
    interval = value.get("customIntervalSeconds", value.get("custom_interval_seconds"))
    modes = {member.value for member in KnowledgeFSSyncPolicyMode}
    if not isinstance(enabled, bool) or not isinstance(mode, str) or mode not in modes:
        raise ImportMarkerInvalidError("Import marker sync policy is invalid")
    if interval is not None and (
        isinstance(interval, bool)
        or not isinstance(interval, int)
        or not _MIN_CUSTOM_INTERVAL_SECONDS <= interval <= _MAX_CUSTOM_INTERVAL_SECONDS
    ):
        raise ImportMarkerInvalidError("Import marker sync interval is invalid")
    if (mode == KnowledgeFSSyncPolicyMode.CUSTOM) != (interval is not None):
        raise ImportMarkerInvalidError("Import marker sync interval does not match its mode")
    return MarkerSyncPolicy(mode=KnowledgeFSSyncPolicyMode(mode), enabled=enabled, custom_interval_seconds=interval)


def sync_policy_marker(
    *, mode: KnowledgeFSSyncPolicyMode, enabled: bool, custom_interval_seconds: int | None
) -> dict[str, object]:
    """The ``syncPolicy`` of a marker; every field is kept, an unset interval as ``None``."""
    return {"customIntervalSeconds": custom_interval_seconds, "enabled": enabled, "mode": mode.value}
