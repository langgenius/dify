"""The markers a source keeps while an asynchronous import runs and after it ends.

Dify commits an import by marking the source: a pending marker names the running import, and the
last-import marker records how it ended. A source created with a first website crawl names that
crawl as its initial import instead. The background task that finishes an import, a retry of the
run and the console all read these markers, so they keep one shape:

- A marker has a known ``kind``, the run's workflow id and the sync policy the source takes once
  the import completes; a crawl preview selection also names its preview run.
- A marker belongs to one run: a marker naming another run is not this run's marker.
- A completed marker records the policy revision its sync policy may replace, so a repeated
  finish never overwrites a policy someone changed after the import.
- The sync policy is kept as it was stored, so rewriting a marker never changes it; it is decoded
  only when the source takes it.

How markers are stored in the source's metadata is the gateway's concern.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Self

from enums.knowledge_fs import KnowledgeFSSyncPolicyMode

_MIN_CUSTOM_INTERVAL_SECONDS = 3_600
_MAX_CUSTOM_INTERVAL_SECONDS = 2_592_000


class ImportMarkerKind(StrEnum):
    CRAWL_PREVIEW_SELECTION = "crawl-preview-selection"
    WEBSITE_CRAWL_IMPORT = "website-crawl-import"
    ONLINE_DOCUMENT_IMPORT = "online-document-import"
    ONLINE_DRIVE_IMPORT = "online-drive-import"


class ImportMarkerInvalidError(Exception):
    """A marker's sync policy is not one a source can take."""


@dataclass(frozen=True, slots=True)
class SyncPolicySetting:
    """When a source should sync; ``custom_interval_seconds`` is set exactly when ``mode`` is ``custom``."""

    mode: KnowledgeFSSyncPolicyMode
    enabled: bool
    custom_interval_seconds: int | None


@dataclass(frozen=True, slots=True)
class RecordedSyncPolicy:
    """A marker's sync policy exactly as it was stored; ``decode`` reads it.

    ``value`` is whatever the marker held, so a marker carried over to another run keeps it
    unchanged, even when it is not a policy a source can take.
    """

    value: object

    @classmethod
    def of(cls, policy: SyncPolicySetting) -> Self:
        """The stored form of ``policy``; every field is kept, an unset interval as ``None``."""
        return cls(
            {
                "customIntervalSeconds": policy.custom_interval_seconds,
                "enabled": policy.enabled,
                "mode": policy.mode.value,
            }
        )

    def decode(self) -> SyncPolicySetting:
        """The sync policy this marker asks for.

        Raises ``ImportMarkerInvalidError`` when it is not a mapping of ``enabled`` (a boolean),
        ``mode`` and, exactly for the custom mode, ``customIntervalSeconds`` between one hour and
        thirty days.
        """
        value = self.value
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
        return SyncPolicySetting(
            mode=KnowledgeFSSyncPolicyMode(mode), enabled=enabled, custom_interval_seconds=interval
        )


# The sync policy of a source whose first website crawl did not record one.
MANUAL_SYNC_POLICY = RecordedSyncPolicy({"enabled": False, "mode": "manual"})


@dataclass(frozen=True, slots=True)
class ImportMarker:
    """The pending marker of one import run: what it imports and the sync policy it gives the source."""

    kind: ImportMarkerKind
    workflow_id: str
    sync_policy: RecordedSyncPolicy
    preview_workflow_id: str | None = None

    def of_run(self, workflow_id: str) -> Self | None:
        """This marker when it belongs to ``workflow_id``, else ``None``."""
        return self if self.workflow_id == workflow_id else None

    def for_run(self, workflow_id: str) -> Self:
        """The pending marker of ``workflow_id`` that resumes this import."""
        return replace(self, workflow_id=workflow_id)

    def completed(self, workflow_id: str, *, policy_revision: int) -> "CompletedImportMarker":
        """The last-import marker of ``workflow_id`` completing; ``policy_revision`` is the revision it may replace."""
        return CompletedImportMarker(marker=self.for_run(workflow_id), policy_revision=policy_revision)

    def failed(
        self, workflow_id: str, *, state: str, error_code: str | None, error_message: str | None
    ) -> "FailedImportMarker":
        """The last-import marker of ``workflow_id`` ending in ``state`` without completing."""
        return FailedImportMarker(
            marker=self.for_run(workflow_id), state=state, error_code=error_code, error_message=error_message
        )


@dataclass(frozen=True, slots=True)
class CompletedImportMarker:
    """The last-import marker of a run that completed.

    ``policy_revision`` is the sync policy revision the import may replace; ``None`` for markers
    completed before Dify recorded it, which replace the latest revision.
    """

    marker: ImportMarker
    policy_revision: int | None

    def of_run(self, workflow_id: str) -> Self | None:
        return self if self.marker.workflow_id == workflow_id else None


@dataclass(frozen=True, slots=True)
class FailedImportMarker:
    """The last-import marker of a run that ended without completing; ``state`` is how it ended, as stored."""

    marker: ImportMarker
    state: str | None
    error_code: str | None
    error_message: str | None

    def of_run(self, workflow_id: str) -> Self | None:
        return self if self.marker.workflow_id == workflow_id else None


type LastImportMarker = CompletedImportMarker | FailedImportMarker


def initial_website_import(workflow_id: str, sync_policy: RecordedSyncPolicy | None) -> ImportMarker:
    """A source's first website crawl, read as a website import marker.

    A first crawl that recorded no sync policy takes ``MANUAL_SYNC_POLICY``.
    """
    return ImportMarker(
        kind=ImportMarkerKind.WEBSITE_CRAWL_IMPORT,
        workflow_id=workflow_id,
        sync_policy=MANUAL_SYNC_POLICY if sync_policy is None else sync_policy,
    )
