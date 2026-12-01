"""
Maintain V2 workflow-run archive bundles.

Archive V2 keeps object-store manifests as the recoverable bundle source of truth. Delete and restore discover a
bounded page of candidates from `workflow_run_archive_bundles`, optionally restricted to one exact archive shard, then
construct each immutable manifest key from the catalog identity. They never list the object-store namespace.
Object-store marker files keep delete/restore idempotent, while the caller persists a non-dry-run cursor only after a
candidate succeeds.

Each bundle is processed in its own database transaction. A failed bundle leaves source rows unchanged unless the
transaction has already committed; marker handling makes the next run able to reconcile the common committed-but-marker
not-updated case. Restore never skips a bundle with a missing deleted marker when deletion started or source rows have
drifted, so an external cursor cannot pass an interrupted delete.
"""

import datetime
import hashlib
import io
import json
import logging
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, TypedDict, cast

import pyarrow.parquet as pq
import sqlalchemy as sa
from botocore.exceptions import ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoCoreConnectionError
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_database import db
from extensions.ext_storage import storage as file_storage
from libs.archive_storage import (
    ArchiveStorage,
    ArchiveStorageError,
    ArchiveStorageNotConfiguredError,
    get_archive_storage,
)
from models.model import UploadFile
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    WorkflowAppLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
    WorkflowRunArchiveBundle,
)
from services.retention.workflow_run.archive_bundle_index import (
    ArchiveBundleTableManifestEntry,
    LegacyFileEntry,
    legacy_file_entry,
)
from services.retention.workflow_run.constants import (
    ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_DELETED_MARKER_NAME,
    ARCHIVE_BUNDLE_FORMAT,
    ARCHIVE_BUNDLE_MANIFEST_NAME,
    ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_RESTORED_MARKER_NAME,
    ARCHIVE_BUNDLE_SCHEMA_VERSION,
    OFFLOAD_FILES_TABLE,
)
from services.retention.workflow_run.offload_archive import (
    live_offload_files,
    pack_offload_files,
    read_offload_files,
    write_offload_files,
)

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 5_000


class BundleManifest(TypedDict):
    schema_version: str
    archive_format: str
    tenant_id: str
    tenant_prefix: str
    year: int
    month: int
    shard: str
    bundle_id: str
    object_prefix: str
    workflow_run_count: int
    workflow_node_execution_count: int
    min_created_at: str
    max_created_at: str
    min_run_id: str
    max_run_id: str
    archived_at: str
    tables: dict[str, ArchiveBundleTableManifestEntry]
    run_ids: list[str]


@dataclass(frozen=True)
class ArchiveBundleCatalogKey:
    """Tenant-scoped identity used to serialize access to one archive bundle."""

    catalog_id: str
    tenant_id: str


@dataclass(frozen=True)
class ArchiveBundleCatalogEntry(ArchiveBundleCatalogKey):
    """Immutable catalog identity and manifest-derived metrics for one V2 archive bundle."""

    year: int
    month: int
    shard: str
    bundle_id: str
    workflow_run_count: int
    row_count: int
    archive_bytes: int

    @classmethod
    def from_row(cls, bundle: WorkflowRunArchiveBundle) -> "ArchiveBundleCatalogEntry":
        """Capture the immutable manifest metrics, excluding storage added by supplements."""
        return cls(
            catalog_id=bundle.id,
            tenant_id=bundle.tenant_id,
            year=bundle.year,
            month=bundle.month,
            shard=bundle.shard,
            bundle_id=bundle.bundle_id,
            workflow_run_count=bundle.workflow_run_count,
            row_count=bundle.row_count,
            archive_bytes=bundle.archive_bytes,
        )


@dataclass(frozen=True)
class BundleReference:
    """Verified object-store reference for one catalog candidate."""

    catalog: ArchiveBundleCatalogEntry
    object_prefix: str
    manifest_key: str
    manifest_size_bytes: int
    manifest: BundleManifest


@dataclass
class BundleOperationResult:
    """Result for one V2 bundle delete or restore operation."""

    catalog_id: str
    bundle_id: str
    tenant_id: str
    object_prefix: str
    success: bool = False
    table_counts: dict[str, int] = field(default_factory=dict)
    archive_bytes: int = 0
    elapsed_time: float = 0.0
    validation_time: float = 0.0
    error: str | None = None

    @property
    def run_count(self) -> int:
        return self.table_counts.get("workflow_runs", 0)

    @property
    def row_count(self) -> int:
        return sum(self.table_counts.values())


@dataclass
class BundleOperationSummary:
    """Aggregate metrics for a V2 bundle maintenance command."""

    operation: str
    bundles_processed: int = 0
    bundles_succeeded: int = 0
    bundles_failed: int = 0
    rows_processed: int = 0
    runs_processed: int = 0
    archive_bytes: int = 0
    elapsed_time: float = 0.0
    validation_time: float = 0.0
    next_catalog_id: str | None = None
    preview_next_catalog_id: str | None = None
    table_counts: dict[str, int] = field(default_factory=dict)
    results: list[BundleOperationResult] = field(default_factory=list)

    @property
    def runs_per_second(self) -> float:
        if self.elapsed_time <= 0:
            return 0.0
        return self.runs_processed / self.elapsed_time

    @property
    def rows_per_second(self) -> float:
        if self.elapsed_time <= 0:
            return 0.0
        return self.rows_processed / self.elapsed_time

    @property
    def bytes_per_second(self) -> float:
        if self.elapsed_time <= 0:
            return 0.0
        return self.archive_bytes / self.elapsed_time


TABLE_MODELS: dict[str, Any] = {
    OFFLOAD_FILES_TABLE: UploadFile,
    "workflow_runs": WorkflowRun,
    "workflow_app_logs": WorkflowAppLog,
    "workflow_node_executions": WorkflowNodeExecutionModel,
    "workflow_node_execution_offload": WorkflowNodeExecutionOffload,
    "workflow_pauses": WorkflowPause,
    "workflow_pause_reasons": WorkflowPauseReason,
    "workflow_trigger_logs": WorkflowTriggerLog,
}

ARCHIVED_TABLES = [
    "workflow_runs",
    "workflow_app_logs",
    "workflow_node_executions",
    "workflow_node_execution_offload",
    "workflow_pauses",
    "workflow_pause_reasons",
    "workflow_trigger_logs",
]

RESTORE_ORDER = [
    "workflow_runs",
    "workflow_app_logs",
    "workflow_node_executions",
    "workflow_node_execution_offload",
    "workflow_pauses",
    "workflow_pause_reasons",
    "workflow_trigger_logs",
]

DELETE_ORDER = [
    "workflow_pause_reasons",
    "workflow_node_execution_offload",
    "workflow_trigger_logs",
    "workflow_app_logs",
    "workflow_node_executions",
    "workflow_pauses",
    "workflow_runs",
]


class WorkflowRunBundleArchiveMaintenance:
    """
    Delete and restore V2 workflow-run archive bundles.

    Delete accepts already-missing source rows only when every remaining row in the bundle scope is an unchanged
    archive subset. It then removes only those verified primary keys, so unrelated or unarchived rows fail closed.
    Non-dry-run delete and restore serialize on the existing archive catalog row before checking markers or changing
    source rows.

    Args:
        dry_run: Validate and report counts without changing source rows or object-store markers.
        strict_content_validation: Compare restored source-table content checksums against Parquet content. Delete
            always validates that every remaining live row belongs to and matches the archive before removing it.
        storage: Optional archive storage implementation. Tests may provide an in-memory implementation.
        session_factory: Optional session factory. Each candidate is processed in its own transaction.

    Batches stop at the first error so a returned cursor cannot pass an unhandled candidate.
    """

    dry_run: bool
    strict_content_validation: bool
    storage: ArchiveStorage | None
    session_factory: sessionmaker[Session]

    def __init__(
        self,
        *,
        dry_run: bool = False,
        strict_content_validation: bool = True,
        storage: ArchiveStorage | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.dry_run = dry_run
        self.strict_content_validation = strict_content_validation
        self.storage = storage
        self.session_factory = session_factory or sessionmaker(bind=db.engine, expire_on_commit=False)

    def delete_batch(
        self,
        *,
        tenant_ids: Sequence[str] | None,
        target_year: int,
        target_month: int,
        after_catalog_id: str | None,
        limit: int,
        shard: str | None = None,
    ) -> BundleOperationSummary:
        """Validate and delete one keyset page, optionally scoped to an exact archive shard."""
        return self._process_batch(
            operation="delete",
            tenant_ids=tenant_ids,
            target_year=target_year,
            target_month=target_month,
            after_catalog_id=after_catalog_id,
            limit=limit,
            shard=shard,
        )

    def restore_batch(
        self,
        *,
        tenant_ids: Sequence[str] | None,
        target_year: int,
        target_month: int,
        after_catalog_id: str | None,
        limit: int,
    ) -> BundleOperationSummary:
        """Restore source rows for a keyset page of deleted V2 bundles in one calendar month."""
        return self._process_batch(
            operation="restore",
            tenant_ids=tenant_ids,
            target_year=target_year,
            target_month=target_month,
            after_catalog_id=after_catalog_id,
            limit=limit,
            shard=None,
        )

    def validate_catalog_shards(
        self,
        *,
        target_year: int,
        target_month: int,
        shard_total: int,
        tenant_ids: Sequence[str] | None = None,
    ) -> None:
        """
        Fail before a parallel delete when the requested closed-month scope contains a different shard layout.

        A subset of the expected shards is valid because an archive shard may legitimately contain no bundles. Any
        other shard name indicates a historical or mixed-layout month that must be handled by the serial delete path.
        """
        if not 1 <= shard_total <= 16:
            raise ValueError("shard_total must be between 1 and 16")
        expected_shards = tuple(f"{index:02d}-of-{shard_total:02d}" for index in range(shard_total))
        conditions = [
            WorkflowRunArchiveBundle.year == target_year,
            WorkflowRunArchiveBundle.month == target_month,
            WorkflowRunArchiveBundle.deletion_status.is_(None),
        ]
        if tenant_ids is not None:
            conditions.append(WorkflowRunArchiveBundle.tenant_id.in_(tenant_ids))
        statement = (
            select(WorkflowRunArchiveBundle.shard)
            .where(
                *conditions,
                WorkflowRunArchiveBundle.shard.not_in(expected_shards),
            )
            .distinct()
            .order_by(WorkflowRunArchiveBundle.shard.asc())
        )
        with self.session_factory() as session:
            unexpected_shards = list(session.scalars(statement))
        if unexpected_shards:
            raise ValueError(
                "archive catalog month contains unexpected shards for "
                f"{shard_total}-way delete: {', '.join(unexpected_shards)}"
            )

    def _process_batch(
        self,
        *,
        operation: str,
        tenant_ids: Sequence[str] | None,
        target_year: int,
        target_month: int,
        after_catalog_id: str | None,
        limit: int,
        shard: str | None,
    ) -> BundleOperationSummary:
        start_time = time.time()
        summary = BundleOperationSummary(operation=operation)
        if tenant_ids is not None and not tenant_ids:
            return summary

        storage = self.storage or self._get_archive_storage()
        catalog_entries = self._list_catalog_entries(
            tenant_ids=tenant_ids,
            target_year=target_year,
            target_month=target_month,
            after_catalog_id=after_catalog_id,
            limit=limit,
            shard=shard,
        )

        logger.info(
            "Found %s V2 archive catalog candidates for %s: year=%s month=%s shard=%s after_catalog_id=%s",
            len(catalog_entries),
            operation,
            target_year,
            target_month,
            shard,
            after_catalog_id,
        )
        for catalog_entry in catalog_entries:
            try:
                bundle_ref = self._build_bundle_reference(storage, catalog_entry)
                with self.session_factory() as session:
                    if operation == "delete":
                        result = self._delete_bundle(session, storage, bundle_ref)
                    elif operation == "restore":
                        result = self._restore_bundle(session, storage, bundle_ref)
                    else:
                        raise ValueError(f"Unsupported operation: {operation}")
            except Exception as exc:
                result = self._new_result_from_catalog_entry(catalog_entry)
                result.error = str(exc)
                logger.exception(
                    "Failed to prepare V2 archive bundle %s from catalog %s",
                    catalog_entry.bundle_id,
                    catalog_entry.catalog_id,
                )

            self._merge_result(summary, result)
            if result.success:
                if self.dry_run:
                    summary.preview_next_catalog_id = catalog_entry.catalog_id
                else:
                    summary.next_catalog_id = catalog_entry.catalog_id
            else:
                logger.error("Stopping V2 bundle %s after failure: %s", operation, result.error)
                break

        summary.elapsed_time = time.time() - start_time
        return summary

    def _list_catalog_entries(
        self,
        *,
        tenant_ids: Sequence[str] | None,
        target_year: int,
        target_month: int,
        after_catalog_id: str | None,
        limit: int,
        shard: str | None = None,
    ) -> list[ArchiveBundleCatalogEntry]:
        """Read one bounded, stable-order candidate page from the database catalog."""
        conditions = [
            WorkflowRunArchiveBundle.year == target_year,
            WorkflowRunArchiveBundle.month == target_month,
            WorkflowRunArchiveBundle.deletion_status.is_(None),
        ]
        if tenant_ids:
            conditions.append(WorkflowRunArchiveBundle.tenant_id.in_(tenant_ids))
        if shard is not None:
            conditions.append(WorkflowRunArchiveBundle.shard == shard)
        if after_catalog_id:
            conditions.append(WorkflowRunArchiveBundle.id > after_catalog_id)

        statement = (
            select(WorkflowRunArchiveBundle).where(*conditions).order_by(WorkflowRunArchiveBundle.id.asc()).limit(limit)
        )
        with self.session_factory() as session:
            if after_catalog_id:
                cursor_bundle = session.get(WorkflowRunArchiveBundle, after_catalog_id)
                self._validate_catalog_cursor_scope(
                    cursor_bundle,
                    tenant_ids=tenant_ids,
                    target_year=target_year,
                    target_month=target_month,
                    shard=shard,
                )
            bundles = list(session.scalars(statement))
        return [ArchiveBundleCatalogEntry.from_row(bundle) for bundle in bundles]

    @staticmethod
    def _validate_catalog_cursor_scope(
        cursor_bundle: WorkflowRunArchiveBundle | None,
        *,
        tenant_ids: Sequence[str] | None,
        target_year: int,
        target_month: int,
        shard: str | None,
    ) -> None:
        """Validate the cursor scope when its catalog row still exists."""
        if cursor_bundle is None:
            # Permanent archive deletion can remove a saved cursor; its immutable ID remains an exclusive boundary.
            return
        if cursor_bundle.year != target_year or cursor_bundle.month != target_month:
            raise ValueError("after_catalog_id is outside the requested archive month")
        if tenant_ids is not None and cursor_bundle.tenant_id not in tenant_ids:
            raise ValueError("after_catalog_id is outside the requested tenant scope")
        if shard is not None and cursor_bundle.shard != shard:
            raise ValueError("after_catalog_id is outside the requested archive shard")

    def _build_bundle_reference(
        self,
        storage: ArchiveStorage,
        catalog_entry: ArchiveBundleCatalogEntry,
    ) -> BundleReference:
        """Load and bind one manifest to the catalog row that selected it."""
        object_prefix = self._catalog_object_prefix(catalog_entry)
        manifest_key = f"{object_prefix}/{ARCHIVE_BUNDLE_MANIFEST_NAME}"
        manifest_data = storage.get_object(manifest_key)
        manifest = self._load_and_validate_manifest(manifest_data, object_prefix=object_prefix)
        self._validate_manifest_catalog_identity(manifest, catalog_entry)
        return BundleReference(
            catalog=catalog_entry,
            object_prefix=object_prefix,
            manifest_key=manifest_key,
            manifest_size_bytes=len(manifest_data),
            manifest=manifest,
        )

    @staticmethod
    def _catalog_object_prefix(catalog_entry: ArchiveBundleCatalogEntry) -> str:
        """Construct the immutable V2 bundle prefix from its database catalog identity."""
        if not catalog_entry.tenant_id:
            raise ValueError("archive catalog tenant_id must not be empty")
        if not 1 <= catalog_entry.month <= 12:
            raise ValueError(f"archive catalog month is invalid: {catalog_entry.month}")
        return (
            f"workflow-runs/v2/tenant_prefix={catalog_entry.tenant_id[0].lower()}/"
            f"tenant_id={catalog_entry.tenant_id}/year={catalog_entry.year:04d}/"
            f"month={catalog_entry.month:02d}/shard={catalog_entry.shard}/bundle={catalog_entry.bundle_id}"
        )

    @staticmethod
    def _validate_manifest_catalog_identity(
        manifest: BundleManifest,
        catalog_entry: ArchiveBundleCatalogEntry,
    ) -> None:
        """Fail closed when the catalog locator and manifest identify different immutable bundles."""
        expected_identity = (
            catalog_entry.tenant_id,
            catalog_entry.year,
            catalog_entry.month,
            catalog_entry.shard,
            catalog_entry.bundle_id,
        )
        manifest_identity = (
            manifest["tenant_id"],
            manifest["year"],
            manifest["month"],
            manifest["shard"],
            manifest["bundle_id"],
        )
        if manifest_identity != expected_identity:
            raise ValueError(
                f"archive manifest identity does not match catalog: expected={expected_identity}, "
                f"actual={manifest_identity}"
            )
        if manifest["workflow_run_count"] != catalog_entry.workflow_run_count:
            raise ValueError("archive manifest workflow_run_count does not match catalog")
        manifest_row_count = sum(table["row_count"] for table in manifest["tables"].values())
        if manifest_row_count != catalog_entry.row_count:
            raise ValueError("archive manifest row_count does not match catalog")

    def _delete_bundle(
        self,
        session: Session,
        storage: ArchiveStorage,
        bundle_ref: BundleReference,
    ) -> BundleOperationResult:
        start_time = time.time()
        result = self._new_result(bundle_ref.manifest, bundle_ref.catalog.catalog_id)
        try:
            validation_start = time.time()
            if not self.dry_run:
                self._lock_catalog_entry(session, bundle_ref.catalog)
            if self._is_restore_started(storage, bundle_ref.object_prefix):
                raise ValueError("restore started marker exists; reconcile restore before delete")

            deleted_marker_exists = self._is_deleted(storage, bundle_ref.object_prefix)
            manifest, table_records, archive_bytes = self._validate_archive_object(
                storage, bundle_ref, delete_session=None if deleted_marker_exists else session
            )
            result.table_counts = self._manifest_table_counts(manifest)
            result.archive_bytes = archive_bytes

            live_records = self._load_live_bundle_records(
                session,
                manifest,
                table_records,
                lock=not self.dry_run,
            )
            if deleted_marker_exists:
                live_counts = {table_name: len(live_records[table_name]) for table_name in ARCHIVED_TABLES}
                if any(live_counts.values()):
                    raise ValueError(f"Live rows exist for bundle with deleted marker: {live_counts}")
                if not self.dry_run:
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME)
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORED_MARKER_NAME)
                result.validation_time = time.time() - validation_start
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            self._validate_live_archive_subset(manifest, table_records, live_records)
            result.validation_time = time.time() - validation_start

            if not any(live_records[table_name] for table_name in ARCHIVED_TABLES):
                if not self.dry_run:
                    self._mark_deleted(storage, bundle_ref.object_prefix)
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME)
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORED_MARKER_NAME)
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            if not self.dry_run:
                self._put_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME)
                expected_deleted_counts = {table_name: len(live_records[table_name]) for table_name in ARCHIVED_TABLES}
                deleted_counts = self._delete_bundle_rows(session, live_records)
                if deleted_counts != expected_deleted_counts:
                    raise ValueError(
                        f"Deleted row count mismatch: expected={expected_deleted_counts}, actual={deleted_counts}"
                    )
                remaining_records = self._load_live_bundle_records(session, manifest, table_records, lock=True)
                remaining_counts = {table_name: len(remaining_records[table_name]) for table_name in ARCHIVED_TABLES}
                if any(remaining_counts.values()):
                    raise ValueError(f"Live rows remain after bundle delete: {remaining_counts}")
                session.commit()
                self._mark_deleted(storage, bundle_ref.object_prefix)
                self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME)
                self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORED_MARKER_NAME)
            result.success = True
        except Exception as e:
            session.rollback()
            result.error = str(e)
            logger.exception("Failed to delete V2 archive bundle %s", bundle_ref.object_prefix)
        result.elapsed_time = time.time() - start_time
        return result

    def _restore_bundle(
        self,
        session: Session,
        storage: ArchiveStorage,
        bundle_ref: BundleReference,
    ) -> BundleOperationResult:
        start_time = time.time()
        result = self._new_result(bundle_ref.manifest, bundle_ref.catalog.catalog_id)
        try:
            validation_start = time.time()
            if not self.dry_run:
                self._lock_catalog_entry(session, bundle_ref.catalog)
            if not self._is_deleted(storage, bundle_ref.object_prefix):
                # A committed delete may be interrupted before `.deleted` is written. Do not let restore advance its
                # cursor over that state: retry delete to reconcile it, or investigate source-row drift first.
                if self._is_delete_started(storage, bundle_ref.object_prefix):
                    raise ValueError("delete started marker exists without a deleted marker; reconcile delete first")
                restore_started = self._is_restore_started(storage, bundle_ref.object_prefix)
                self._validate_live_counts(session, bundle_ref.manifest, expected_present=True)
                offload_info = bundle_ref.manifest["tables"]["workflow_node_execution_offload"]
                if offload_info["row_count"]:
                    self._restore_offload_files(
                        session, storage, bundle_ref, self._read_table(storage, offload_info), references_present=True
                    )
                    if not self.dry_run:
                        session.commit()
                result.validation_time = time.time() - validation_start
                if restore_started and not self.dry_run:
                    self._mark_restored(storage, bundle_ref.object_prefix)
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            manifest, table_records, archive_bytes = self._validate_archive_object(storage, bundle_ref)
            result.table_counts = self._manifest_table_counts(manifest)
            result.archive_bytes = archive_bytes

            already_restored = self._live_counts_match(session, manifest, expected_present=True)
            if not already_restored:
                self._validate_live_counts(session, manifest, expected_present=False)
                if not self.dry_run:
                    self._put_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME)
            self._restore_offload_files(
                session,
                storage,
                bundle_ref,
                table_records["workflow_node_execution_offload"],
                references_present=already_restored,
            )
            result.validation_time = time.time() - validation_start

            if not already_restored and not self.dry_run:
                self._restore_bundle_rows(session, table_records)
                self._validate_live_counts(session, manifest, expected_present=True)
            if self.strict_content_validation and (already_restored or not self.dry_run):
                self._validate_live_content(session, table_records)
            if not self.dry_run:
                session.commit()
                self._mark_restored(storage, bundle_ref.object_prefix)
            result.success = True
        except Exception as e:
            session.rollback()
            result.error = str(e)
            logger.exception("Failed to restore V2 archive bundle %s", bundle_ref.object_prefix)
        result.elapsed_time = time.time() - start_time
        return result

    @staticmethod
    def _new_result(manifest: BundleManifest, catalog_id: str) -> BundleOperationResult:
        return BundleOperationResult(
            catalog_id=catalog_id,
            bundle_id=manifest["bundle_id"],
            tenant_id=manifest["tenant_id"],
            object_prefix=manifest["object_prefix"],
        )

    @staticmethod
    def _new_result_from_catalog_entry(catalog_entry: ArchiveBundleCatalogEntry) -> BundleOperationResult:
        try:
            object_prefix = WorkflowRunBundleArchiveMaintenance._catalog_object_prefix(catalog_entry)
        except ValueError:
            object_prefix = "<invalid archive catalog identity>"
        return BundleOperationResult(
            catalog_id=catalog_entry.catalog_id,
            bundle_id=catalog_entry.bundle_id,
            tenant_id=catalog_entry.tenant_id,
            object_prefix=object_prefix,
        )

    @staticmethod
    def _lock_catalog_entry(session: Session, catalog_entry: ArchiveBundleCatalogKey) -> None:
        locked_catalog = session.scalar(
            select(WorkflowRunArchiveBundle)
            .where(
                WorkflowRunArchiveBundle.id == catalog_entry.catalog_id,
                WorkflowRunArchiveBundle.tenant_id == catalog_entry.tenant_id,
            )
            .with_for_update()
        )
        if locked_catalog is None:
            raise ValueError("archive catalog row disappeared before bundle maintenance")
        if locked_catalog.deletion_status is not None or locked_catalog.purging_app_id is not None:
            raise ValueError("archive files are pending permanent deletion; source rows cannot be deleted or restored")

    def _validate_archive_object(
        self,
        storage: ArchiveStorage,
        bundle_ref: BundleReference,
        *,
        delete_session: Session | None = None,
    ) -> tuple[BundleManifest, dict[str, list[dict[str, Any]]], int]:
        """Check catalog sizes and table checksums. Secure the files before deleting live offload owners."""
        manifest = bundle_ref.manifest
        table_records = {name: self._read_table(storage, manifest["tables"][name]) for name in ARCHIVED_TABLES}
        total_size = bundle_ref.manifest_size_bytes + sum(entry["size_bytes"] for entry in manifest["tables"].values())
        if total_size != bundle_ref.catalog.archive_bytes:
            raise ValueError(
                f"Archive object total size mismatch: expected={bundle_ref.catalog.archive_bytes}, actual={total_size}"
            )
        offloads = table_records["workflow_node_execution_offload"]
        if delete_session is not None and offloads:
            ids = {row["file_id"] for row in offloads}
            entry = manifest["tables"].get(OFFLOAD_FILES_TABLE)
            if entry is None:
                # A committed, interrupted delete has no remaining owners to remove. Allow its marker to reconcile.
                live_owner = delete_session.scalar(
                    select(WorkflowNodeExecutionOffload.id)
                    .where(WorkflowNodeExecutionOffload.id.in_([row["id"] for row in offloads]))
                    .limit(1)
                )
                if live_owner is not None:
                    self._secure_legacy_files(
                        delete_session, storage, bundle_ref.object_prefix, bundle_ref.catalog, ids
                    )
            else:
                self._verify_files(
                    storage, bundle_ref.object_prefix, bundle_ref.catalog.tenant_id, entry, ids, compare_live=True
                )
        return manifest, table_records, total_size

    def _read_table(self, storage: ArchiveStorage, info: ArchiveBundleTableManifestEntry) -> list[dict[str, Any]]:
        """Read one log table, raising before its rows are used on any manifest mismatch."""
        payload = self._get_checked_object(storage, info["object_key"])
        if len(payload) != info["size_bytes"] or ArchiveStorage.compute_checksum(payload) != info["checksum"]:
            raise ValueError(f"Archive object size or checksum mismatch for {info['object_key']}")
        records = self._deserialize_parquet(payload)
        if len(records) != info["row_count"]:
            raise ValueError(f"Parquet row count mismatch for {info['object_key']}")
        return records

    @staticmethod
    def _verify_files(
        storage: ArchiveStorage,
        prefix: str,
        tenant_id: str,
        entry: ArchiveBundleTableManifestEntry,
        ids: set[str],
        *,
        compare_live: bool,
        if_match: str | None = None,
    ) -> None:
        """Check archive bytes and IDs. Before releasing an owner, compare any surviving copy without an upload hash."""
        for upload, content in read_offload_files(storage, entry, prefix, tenant_id, ids, if_match=if_match):
            if compare_live and upload["hash"] is None and file_storage.exists(upload["key"]):
                if file_storage.load(upload["key"]) != content:
                    raise ValueError(f"Live offload file content differs from archive for {upload['id']}")

    def _secure_legacy_files(
        self, session: Session, storage: ArchiveStorage, prefix: str, catalog: ArchiveBundleCatalogKey, ids: set[str]
    ) -> ArchiveBundleTableManifestEntry:
        """With the catalog row locked, verify or publish a complete supplement for an immutable legacy bundle."""
        tenant_id = catalog.tenant_id
        entry = legacy_file_entry(storage, prefix)
        compare_live = entry is not None
        if entry is None:
            written = write_offload_files(session, None if self.dry_run else storage, prefix, tenant_id, ids)
            if self.dry_run:
                return written
            entry = LegacyFileEntry(**written)
        self._verify_legacy_files(storage, prefix, tenant_id, entry, ids, compare_live=compare_live)
        if not self.dry_run:
            self._record_supplement_size(session, catalog, entry)
        return entry

    @staticmethod
    def _record_supplement_size(session: Session, catalog: ArchiveBundleCatalogKey, entry: LegacyFileEntry) -> None:
        """Store the supplement payload size separately so retries and index rebuilds preserve manifest totals."""
        session.execute(
            sa.update(WorkflowRunArchiveBundle)
            .where(
                WorkflowRunArchiveBundle.id == catalog.catalog_id,
                WorkflowRunArchiveBundle.tenant_id == catalog.tenant_id,
            )
            .values(supplement_bytes=entry["size_bytes"])
        )

    def _verify_legacy_files(
        self,
        storage: ArchiveStorage,
        prefix: str,
        tenant_id: str,
        entry: LegacyFileEntry,
        ids: set[str],
        *,
        compare_live: bool,
    ) -> None:
        """Under the catalog lock, reuse verification only for the same object, manifest fields and referenced IDs."""
        etag = storage.get_object_etag(entry["object_key"])
        identity = [entry["object_key"], entry["checksum"], entry["size_bytes"], entry["row_count"], etag, sorted(ids)]
        token = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        verified = entry.get("verification_token") == token
        if compare_live or not verified:
            # If the object changes after HEAD, the conditional GET fails before this proof is published.
            self._verify_files(storage, prefix, tenant_id, entry, ids, compare_live=compare_live, if_match=etag)
        if not verified and not self.dry_run:
            entry["verification_token"] = token
            storage.put_object(f"{prefix}/{OFFLOAD_FILES_TABLE}.json", json.dumps(entry).encode())

    def prepare_legacy_download_files(
        self,
        storage: ArchiveStorage,
        prefix: str,
        tenant_id: str,
        catalog_id: str,
        offloads: ArchiveBundleTableManifestEntry,
        nodes: ArchiveBundleTableManifestEntry,
        local_path: Path,
    ) -> tuple[ArchiveBundleTableManifestEntry, list[dict[str, str]]]:
        """Publish only complete supplements. A partial file belongs to this download's temporary directory."""
        catalog = ArchiveBundleCatalogKey(catalog_id=catalog_id, tenant_id=tenant_id)
        with self.session_factory.begin() as session:
            self._lock_catalog_entry(session, catalog)
            refs = self._read_table(storage, offloads)
            ids = {row["file_id"] for row in refs}
            entry = legacy_file_entry(storage, prefix)
            if entry is None:
                missing: set[str] = set()
                rows = live_offload_files(session, tenant_id, ids, lock=False, missing_ids=missing)
                packed = pack_offload_files(local_path, f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet", rows)
                if missing:
                    run_by_node = {row["id"]: row["workflow_run_id"] for row in self._read_table(storage, nodes)}
                    return packed, [
                        {
                            "workflow_run_id": run_by_node[r["node_execution_id"]],
                            "node_execution_id": r["node_execution_id"],
                            "file_id": r["file_id"],
                        }
                        for r in refs
                        if r["file_id"] in missing
                    ]
                storage.upload_file(packed["object_key"], str(local_path))
                local_path.unlink()
                entry = LegacyFileEntry(**packed)
            self._verify_legacy_files(storage, prefix, tenant_id, entry, ids, compare_live=False)
            self._record_supplement_size(session, catalog, entry)
            return entry, []

    def _offload_bundles(self, tenant_id: str) -> Iterator[tuple[Session, ArchiveStorage, BundleReference, set[str]]]:
        """Yield verified references while holding their catalog lock against permanent deletion."""
        with self.session_factory() as session:
            months = session.execute(
                select(WorkflowRunArchiveBundle.year, WorkflowRunArchiveBundle.month)
                .where(WorkflowRunArchiveBundle.tenant_id == tenant_id)
                .distinct()
            ).all()
        for year, month in months:
            cursor = None
            while entries := self._list_catalog_entries(
                tenant_ids=[tenant_id], target_year=year, target_month=month, after_catalog_id=cursor, limit=100
            ):
                storage = self.storage or self._get_archive_storage()
                for catalog in entries:
                    with self.session_factory.begin() as session:
                        self._lock_catalog_entry(session, catalog)
                        ref = self._build_bundle_reference(storage, catalog)
                        tables = ref.manifest["tables"]
                        offloads = tables["workflow_node_execution_offload"]
                        if offloads["row_count"]:
                            ids = {row["file_id"] for row in self._read_table(storage, offloads)}
                            yield session, storage, ref, ids
                cursor = entries[-1].catalog_id

    def secure_orphaned_files(self, tenant_id: str, candidates: set[str]) -> None:
        """Require a verified copy in each referencing bundle before releasing live upload metadata."""
        for session, storage, ref, ids in self._offload_bundles(tenant_id):
            if not ids.isdisjoint(candidates):
                if OFFLOAD_FILES_TABLE in ref.manifest["tables"]:
                    self._verify_manifest_files(storage, ref, ids, compare_live=True)
                else:
                    self._secure_legacy_files(session, storage, ref.object_prefix, ref.catalog, ids)

    def _verify_manifest_files(
        self, storage: ArchiveStorage, ref: BundleReference, ids: set[str], *, compare_live: bool
    ) -> None:
        """Always take expected metrics from the immutable manifest; a sidecar can only cache a successful check."""
        entry = LegacyFileEntry(**ref.manifest["tables"][OFFLOAD_FILES_TABLE])
        proof = legacy_file_entry(storage, ref.object_prefix)
        if proof and "verification_token" in proof:
            entry["verification_token"] = proof["verification_token"]
        self._verify_legacy_files(
            storage, ref.object_prefix, ref.catalog.tenant_id, entry, ids, compare_live=compare_live
        )

    def missing_legacy_uploads(self, tenant_id: str) -> set[str]:
        """Find unbacked file IDs whose lost upload row prevents mapping them to orphan storage keys."""
        missing: set[str] = set()
        for session, storage, ref, ids in self._offload_bundles(tenant_id):
            live_ids = session.scalars(
                select(UploadFile.id).where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
            )
            unmapped = ids.difference(live_ids)
            if unmapped and OFFLOAD_FILES_TABLE in ref.manifest["tables"]:
                self._verify_manifest_files(storage, ref, ids, compare_live=False)
            elif unmapped:
                entry = legacy_file_entry(storage, ref.object_prefix)
                if entry is None:
                    missing.update(unmapped)
                else:
                    self._verify_legacy_files(storage, ref.object_prefix, tenant_id, entry, ids, compare_live=False)
                    self._record_supplement_size(session, ref.catalog, entry)
        return missing

    @staticmethod
    def _get_checked_object(storage: ArchiveStorage, object_key: str) -> bytes:
        return storage.get_object(object_key)

    @staticmethod
    def _load_and_validate_manifest(
        manifest_data: bytes,
        *,
        object_prefix: str,
    ) -> BundleManifest:
        loaded = json.loads(manifest_data)
        if not isinstance(loaded, dict):
            raise ValueError("manifest.json must be an object")
        required_fields = {
            "schema_version",
            "archive_format",
            "tenant_id",
            "tenant_prefix",
            "year",
            "month",
            "shard",
            "bundle_id",
            "object_prefix",
            "workflow_run_count",
            "workflow_node_execution_count",
            "tables",
            "run_ids",
        }
        missing_fields = sorted(required_fields - set(loaded))
        if missing_fields:
            raise ValueError(f"manifest missing required fields: {', '.join(missing_fields)}")
        manifest = cast(BundleManifest, loaded)
        if manifest["schema_version"] != ARCHIVE_BUNDLE_SCHEMA_VERSION:
            raise ValueError(f"unsupported bundle schema_version: {manifest['schema_version']}")
        if manifest["archive_format"] != ARCHIVE_BUNDLE_FORMAT:
            raise ValueError(f"unsupported bundle archive_format: {manifest['archive_format']}")
        if manifest["object_prefix"] != object_prefix:
            raise ValueError("manifest object_prefix does not match object key")
        if manifest["tenant_id"][0].lower() != manifest["tenant_prefix"]:
            raise ValueError("manifest tenant_prefix does not match tenant_id")
        if len(manifest["run_ids"]) != manifest["workflow_run_count"]:
            raise ValueError("manifest run_ids count does not match workflow_run_count")

        tables = manifest["tables"]
        if not isinstance(tables, dict):
            raise ValueError("manifest tables must be an object")
        for table_name in ARCHIVED_TABLES:
            if table_name not in tables:
                raise ValueError(f"manifest missing table: {table_name}")
        for table_name, info in tables.items():
            if table_name not in TABLE_MODELS:
                raise ValueError(f"Unknown archive table: {table_name}")
            for key in ("row_count", "checksum", "size_bytes", "object_key"):
                if key not in info:
                    raise ValueError(f"manifest table {table_name} missing {key}")
            expected_key = f"{object_prefix}/{table_name}.parquet"
            if info["object_key"] != expected_key:
                raise ValueError(
                    f"manifest object_key mismatch for {table_name}: "
                    f"expected={expected_key}, actual={info['object_key']}"
                )
        return manifest

    @staticmethod
    def _deserialize_parquet(payload: bytes) -> list[dict[str, Any]]:
        table = pq.read_table(io.BytesIO(payload))
        return table.to_pylist()

    def _load_live_bundle_records(
        self,
        session: Session,
        manifest: BundleManifest,
        table_records: dict[str, list[dict[str, Any]]],
        *,
        lock: bool,
    ) -> dict[str, list[dict[str, Any]]]:
        """Load the complete live scope for a bundle, including archived rows whose relationship fields drifted."""
        run_ids = manifest["run_ids"]
        archive_ids = {
            table_name: [str(record["id"]) for record in table_records[table_name]] for table_name in ARCHIVED_TABLES
        }
        live_node_ids = self._select_ids_by_run_ids(session, WorkflowNodeExecutionModel, run_ids)
        live_pause_ids = self._select_ids_by_run_ids(session, WorkflowPause, run_ids)
        node_ids = sorted(set(archive_ids["workflow_node_executions"]) | set(live_node_ids))
        pause_ids = sorted(set(archive_ids["workflow_pauses"]) | set(live_pause_ids))

        def load_scope(
            table_name: str,
            model: Any,
            scope_column: Any,
            scope_ids: Sequence[str],
        ) -> list[dict[str, Any]]:
            return self._merge_records_by_id(
                self._load_records_by_column(session, model, scope_column, scope_ids, lock=lock),
                self._load_records_by_column(session, model, model.id, archive_ids[table_name], lock=lock),
            )

        return {
            "workflow_pause_reasons": load_scope(
                "workflow_pause_reasons", WorkflowPauseReason, WorkflowPauseReason.pause_id, pause_ids
            ),
            "workflow_node_execution_offload": load_scope(
                "workflow_node_execution_offload",
                WorkflowNodeExecutionOffload,
                WorkflowNodeExecutionOffload.node_execution_id,
                node_ids,
            ),
            "workflow_trigger_logs": load_scope(
                "workflow_trigger_logs", WorkflowTriggerLog, WorkflowTriggerLog.workflow_run_id, run_ids
            ),
            "workflow_app_logs": load_scope(
                "workflow_app_logs", WorkflowAppLog, WorkflowAppLog.workflow_run_id, run_ids
            ),
            "workflow_node_executions": load_scope(
                "workflow_node_executions",
                WorkflowNodeExecutionModel,
                WorkflowNodeExecutionModel.workflow_run_id,
                run_ids,
            ),
            "workflow_pauses": load_scope("workflow_pauses", WorkflowPause, WorkflowPause.workflow_run_id, run_ids),
            "workflow_runs": self._load_records_by_column(
                session,
                WorkflowRun,
                WorkflowRun.id,
                sorted(set(run_ids) | set(archive_ids["workflow_runs"])),
                lock=lock,
            ),
        }

    @classmethod
    def _validate_live_archive_subset(
        cls,
        manifest: BundleManifest,
        table_records: dict[str, list[dict[str, Any]]],
        live_records: dict[str, list[dict[str, Any]]],
    ) -> None:
        """Require every live row to match its archive row, except for null live-only fields."""
        manifest_run_ids = {str(run_id) for run_id in manifest["run_ids"]}
        if len(manifest_run_ids) != len(manifest["run_ids"]):
            raise ValueError("archive manifest contains duplicate workflow run IDs")

        archive_records_by_id: dict[str, dict[str, dict[str, Any]]] = {}
        for table_name in ARCHIVED_TABLES:
            records_by_id = {str(record["id"]): record for record in table_records[table_name]}
            if len(records_by_id) != len(table_records[table_name]):
                raise ValueError(f"archive contains duplicate row IDs for {table_name}")
            archive_records_by_id[table_name] = records_by_id

        if set(archive_records_by_id["workflow_runs"]) != manifest_run_ids:
            raise ValueError("archive workflow run IDs do not match manifest run_ids")

        for table_name in ARCHIVED_TABLES:
            live_ids = [str(record["id"]) for record in live_records[table_name]]
            if len(set(live_ids)) != len(live_ids):
                raise ValueError(f"live scope contains duplicate row IDs for {table_name}")

            archive_by_id = archive_records_by_id[table_name]
            extra_ids = sorted(set(live_ids) - set(archive_by_id))
            if extra_ids:
                raise ValueError(
                    f"Live bundle scope contains rows missing from archive for {table_name}: {extra_ids[:10]}"
                )

            archive_subset = [archive_by_id[row_id] for row_id in live_ids]
            live_subset = []
            for live_record, archive_record in zip(live_records[table_name], archive_subset, strict=True):
                live_only_fields = live_record.keys() - archive_record.keys()
                if live_only_fields and all(live_record[field] is None for field in live_only_fields):
                    live_record = {
                        field: value for field, value in live_record.items() if field not in live_only_fields
                    }
                live_subset.append(live_record)

            live_checksum = cls._records_checksum(live_subset)
            archive_checksum = cls._records_checksum(archive_subset)
            if live_checksum != archive_checksum:
                raise ValueError(
                    f"Live/archive subset content checksum mismatch for {table_name}: "
                    f"expected={archive_checksum}, actual={live_checksum}"
                )

    def _validate_live_counts(
        self,
        session: Session,
        manifest: BundleManifest,
        *,
        expected_present: bool,
    ) -> None:
        expected_counts = self._manifest_table_counts(manifest)
        actual_counts = self._count_live_rows(session, manifest["run_ids"])
        if not expected_present:
            expected_counts = dict.fromkeys(expected_counts, 0)
        if actual_counts != expected_counts:
            state = "present" if expected_present else "deleted"
            raise ValueError(
                f"Live row count mismatch for {state} bundle: expected={expected_counts}, actual={actual_counts}"
            )

    def _live_counts_match(self, session: Session, manifest: BundleManifest, *, expected_present: bool) -> bool:
        expected_counts = self._manifest_table_counts(manifest)
        if not expected_present:
            expected_counts = dict.fromkeys(expected_counts, 0)
        return self._count_live_rows(session, manifest["run_ids"]) == expected_counts

    @staticmethod
    def _manifest_table_counts(manifest: BundleManifest) -> dict[str, int]:
        return {table_name: manifest["tables"][table_name]["row_count"] for table_name in ARCHIVED_TABLES}

    def _count_live_rows(self, session: Session, run_ids: Sequence[str]) -> dict[str, int]:
        node_ids = self._select_ids_by_run_ids(session, WorkflowNodeExecutionModel, run_ids)
        pause_ids = self._select_ids_by_run_ids(session, WorkflowPause, run_ids)
        return {
            "workflow_runs": self._count_by_run_ids(session, WorkflowRun, run_ids),
            "workflow_app_logs": self._count_by_run_ids(session, WorkflowAppLog, run_ids),
            "workflow_node_executions": len(node_ids),
            "workflow_node_execution_offload": self._count_by_column(
                session, WorkflowNodeExecutionOffload, WorkflowNodeExecutionOffload.node_execution_id, node_ids
            ),
            "workflow_pauses": len(pause_ids),
            "workflow_pause_reasons": self._count_by_column(
                session, WorkflowPauseReason, WorkflowPauseReason.pause_id, pause_ids
            ),
            "workflow_trigger_logs": self._count_by_run_ids(session, WorkflowTriggerLog, run_ids),
        }

    def _validate_live_content(
        self,
        session: Session,
        table_records: dict[str, list[dict[str, Any]]],
    ) -> None:
        run_ids = [str(record["id"]) for record in table_records["workflow_runs"]]
        node_ids = [str(record["id"]) for record in table_records["workflow_node_executions"]]
        pause_ids = [str(record["id"]) for record in table_records["workflow_pauses"]]

        live_records = {
            "workflow_runs": self._load_records_by_run_ids(session, WorkflowRun, run_ids),
            "workflow_app_logs": self._load_records_by_run_ids(session, WorkflowAppLog, run_ids),
            "workflow_node_executions": self._load_records_by_run_ids(session, WorkflowNodeExecutionModel, run_ids),
            "workflow_node_execution_offload": self._load_records_by_column(
                session, WorkflowNodeExecutionOffload, WorkflowNodeExecutionOffload.node_execution_id, node_ids
            ),
            "workflow_pauses": self._load_records_by_run_ids(session, WorkflowPause, run_ids),
            "workflow_pause_reasons": self._load_records_by_column(
                session, WorkflowPauseReason, WorkflowPauseReason.pause_id, pause_ids
            ),
            "workflow_trigger_logs": self._load_records_by_run_ids(session, WorkflowTriggerLog, run_ids),
        }
        for table_name in ARCHIVED_TABLES:
            live_checksum = self._records_checksum(live_records[table_name])
            archive_checksum = self._records_checksum(table_records[table_name])
            if live_checksum != archive_checksum:
                raise ValueError(
                    f"Live/archive content checksum mismatch for {table_name}: "
                    f"expected={archive_checksum}, actual={live_checksum}"
                )

    def _delete_bundle_rows(
        self,
        session: Session,
        live_records: dict[str, list[dict[str, Any]]],
    ) -> dict[str, int]:
        deleted_counts = dict.fromkeys(ARCHIVED_TABLES, 0)
        for table_name in DELETE_ORDER:
            model = TABLE_MODELS[table_name]
            row_ids = [str(record["id"]) for record in live_records[table_name]]
            deleted_counts[table_name] = self._delete_by_column(session, model, model.id, row_ids)
        return deleted_counts

    def _validate_live_offload_references(
        self, session: Session, ref: BundleReference, offloads: list[dict[str, Any]]
    ) -> None:
        """Require the same node, payload type, reference and upload before repairing an already-live bundle."""
        tenant_id = ref.catalog.tenant_id
        offload = WorkflowNodeExecutionOffload
        live_files = {}
        for run_ids in self._chunks(ref.manifest["run_ids"], _CHUNK_SIZE):
            stmt = (
                select(offload.node_execution_id, offload.type_, offload.id, offload.file_id)
                .join(WorkflowNodeExecutionModel, WorkflowNodeExecutionModel.id == offload.node_execution_id)
                .where(
                    WorkflowNodeExecutionModel.workflow_run_id.in_(run_ids),
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    offload.tenant_id == tenant_id,
                )
                .order_by(offload.id)
            )
            if not self.dry_run:
                stmt = stmt.with_for_update()
            for node, kind, ref_id, file_id in session.execute(stmt):
                live_files[node, kind] = (ref_id, file_id)
        for archived in offloads:
            node, kind = archived["node_execution_id"], archived["type"]
            expected = (archived["id"], archived["file_id"])
            actual = live_files.pop((node, kind), None)
            if actual != expected:
                raise ValueError(
                    f"Offload reference mismatch for node {node} ({kind}): "
                    f"expected (reference, file)={expected}, live={actual}"
                )
        if live_files:
            raise ValueError(f"Unexpected live offload reference: {next(iter(live_files.items()))}")

    def _restore_offload_files(
        self,
        session: Session,
        storage: ArchiveStorage,
        ref: BundleReference,
        offloads: list[dict[str, Any]],
        *,
        references_present: bool,
    ) -> None:
        """Verify live conflicts in both modes; restore one archived file at a time before committing references."""
        ids = {row["file_id"] for row in offloads}
        if not ids:
            return
        tenant_id = ref.catalog.tenant_id
        if references_present:
            self._validate_live_offload_references(session, ref, offloads)
        entry = ref.manifest["tables"].get(OFFLOAD_FILES_TABLE)
        if entry is None:
            entry = legacy_file_entry(storage, ref.object_prefix)
        if entry is None:
            for _ in live_offload_files(session, tenant_id, ids, lock=True):
                pass
            return
        for upload, content in read_offload_files(storage, entry, ref.object_prefix, tenant_id, ids):
            if not self.dry_run:
                self._restore_table_records(session, OFFLOAD_FILES_TABLE, [upload])
            live_upload = session.scalar(select(UploadFile).where(UploadFile.id == upload["id"]).with_for_update())
            if live_upload is not None and (live_upload.tenant_id != tenant_id or live_upload.key != upload["key"]):
                raise ValueError(f"Conflicting live upload for workflow node offload {upload['id']}")
            if file_storage.exists(upload["key"]):
                if file_storage.load(upload["key"]) != content:
                    raise ValueError(f"Live offload file content differs from archive for {upload['id']}")
            elif not self.dry_run:
                file_storage.save(upload["key"], content)

    def _restore_bundle_rows(
        self,
        session: Session,
        table_records: dict[str, list[dict[str, Any]]],
    ) -> dict[str, int]:
        restored_counts = dict.fromkeys(ARCHIVED_TABLES, 0)
        for table_name in RESTORE_ORDER:
            restored_counts[table_name] = self._restore_table_records(session, table_name, table_records[table_name])
        return restored_counts

    def _restore_table_records(
        self,
        session: Session,
        table_name: str,
        records: list[dict[str, Any]],
    ) -> int:
        if not records:
            return 0
        model = TABLE_MODELS[table_name]
        total = 0
        for chunk in self._chunks(records, _CHUNK_SIZE):
            converted = [self._prepare_insert_record(model, record) for record in chunk]
            stmt = pg_insert(cast(Any, model.__table__)).values(converted)
            stmt = stmt.on_conflict_do_nothing(index_elements=["id"])
            result = session.execute(stmt)
            total += cast(CursorResult, result).rowcount or 0
        return total

    def _prepare_insert_record(
        self,
        model: Any,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        table = model.__table__
        columns_by_name = {column.name: column for column in table.columns}
        prepared = {key: value for key, value in record.items() if key in columns_by_name}
        for column_name, value in list(prepared.items()):
            column = columns_by_name[column_name]
            if value is None:
                continue
            if isinstance(column.type, sa.DateTime) and isinstance(value, str):
                prepared[column_name] = datetime.datetime.fromisoformat(value)
            elif isinstance(column.type, sa.JSON) and isinstance(value, str):
                prepared[column_name] = json.loads(value)
        return prepared

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        mapper = inspect(row).mapper
        return {str(column.name): getattr(row, mapper.get_property_by_column(column).key) for column in mapper.columns}

    @staticmethod
    def _normalize_record_for_checksum(record: dict[str, Any]) -> dict[str, Any]:
        def normalize(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if isinstance(value, dict | list):
                return json.dumps(value, default=str, ensure_ascii=False)
            return value

        return {key: normalize(value) for key, value in record.items()}

    @classmethod
    def _records_checksum(cls, records: list[dict[str, Any]]) -> str:
        normalized = [cls._normalize_record_for_checksum(record) for record in records]
        normalized.sort(key=lambda record: json.dumps(record, sort_keys=True, default=str, ensure_ascii=False))
        payload = json.dumps(normalized, sort_keys=True, default=str, ensure_ascii=False, separators=(",", ":"))
        return ArchiveStorage.compute_checksum(payload.encode("utf-8"))

    @staticmethod
    def _select_ids_by_run_ids(
        session: Session,
        model: Any,
        run_ids: Sequence[str],
    ) -> list[str]:
        if not run_ids:
            return []
        ids: list[str] = []
        for chunk in WorkflowRunBundleArchiveMaintenance._chunks(run_ids, _CHUNK_SIZE):
            ids.extend(
                str(row_id) for row_id in session.scalars(select(model.id).where(model.workflow_run_id.in_(chunk)))
            )
        return ids

    @staticmethod
    def _count_by_run_ids(
        session: Session,
        model: Any,
        run_ids: Sequence[str],
    ) -> int:
        return WorkflowRunBundleArchiveMaintenance._count_by_column(
            session, model, WorkflowRunBundleArchiveMaintenance._run_id_column(model), run_ids
        )

    @staticmethod
    def _count_by_column(
        session: Session,
        model: Any,
        column: Any,
        values: Sequence[str],
    ) -> int:
        if not values:
            return 0
        total = 0
        for chunk in WorkflowRunBundleArchiveMaintenance._chunks(values, _CHUNK_SIZE):
            total += session.scalar(select(func.count()).select_from(model).where(column.in_(chunk))) or 0
        return total

    def _load_records_by_run_ids(
        self,
        session: Session,
        model: Any,
        run_ids: Sequence[str],
        *,
        lock: bool = False,
    ) -> list[dict[str, Any]]:
        return self._load_records_by_column(
            session,
            model,
            self._run_id_column(model),
            run_ids,
            lock=lock,
        )

    def _load_records_by_column(
        self,
        session: Session,
        model: Any,
        column: Any,
        values: Sequence[str],
        *,
        lock: bool = False,
    ) -> list[dict[str, Any]]:
        if not values:
            return []
        rows: list[Any] = []
        for chunk in self._chunks(values, _CHUNK_SIZE):
            statement = select(model).where(column.in_(chunk)).order_by(model.id.asc())
            if lock:
                statement = statement.with_for_update()
            rows.extend(session.scalars(statement))
        return [self._row_to_dict(row) for row in rows]

    @staticmethod
    def _merge_records_by_id(*record_groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        records_by_id = {str(record["id"]): record for record_group in record_groups for record in record_group}
        return [records_by_id[row_id] for row_id in sorted(records_by_id)]

    @staticmethod
    def _run_id_column(model: Any) -> Any:
        if model is WorkflowRun:
            return WorkflowRun.id
        return model.workflow_run_id

    @staticmethod
    def _delete_by_column(
        session: Session,
        model: Any,
        column: Any,
        values: Sequence[str],
    ) -> int:
        if not values:
            return 0
        total = 0
        for chunk in WorkflowRunBundleArchiveMaintenance._chunks(values, _CHUNK_SIZE):
            result = session.execute(delete(model).where(column.in_(chunk)))
            total += cast(CursorResult, result).rowcount or 0
        return total

    @staticmethod
    def _is_deleted(storage: ArchiveStorage, object_prefix: str) -> bool:
        return storage.object_exists(f"{object_prefix}/{ARCHIVE_BUNDLE_DELETED_MARKER_NAME}")

    @staticmethod
    def _is_delete_started(storage: ArchiveStorage, object_prefix: str) -> bool:
        return storage.object_exists(f"{object_prefix}/{ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME}")

    @staticmethod
    def _is_restore_started(storage: ArchiveStorage, object_prefix: str) -> bool:
        return storage.object_exists(f"{object_prefix}/{ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME}")

    @staticmethod
    def _mark_deleted(storage: ArchiveStorage, object_prefix: str) -> None:
        WorkflowRunBundleArchiveMaintenance._put_marker(storage, object_prefix, ARCHIVE_BUNDLE_DELETED_MARKER_NAME)

    @staticmethod
    def _mark_restored(storage: ArchiveStorage, object_prefix: str) -> None:
        WorkflowRunBundleArchiveMaintenance._delete_marker(storage, object_prefix, ARCHIVE_BUNDLE_DELETED_MARKER_NAME)
        WorkflowRunBundleArchiveMaintenance._put_marker(storage, object_prefix, ARCHIVE_BUNDLE_RESTORED_MARKER_NAME)
        WorkflowRunBundleArchiveMaintenance._delete_marker(
            storage, object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME
        )
        WorkflowRunBundleArchiveMaintenance._delete_marker(
            storage, object_prefix, ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME
        )

    @staticmethod
    def _put_marker(storage: ArchiveStorage, object_prefix: str, marker_name: str) -> None:
        payload = json.dumps({"created_at": datetime.datetime.now(datetime.UTC).isoformat()}).encode("utf-8")
        storage.put_object(f"{object_prefix}/{marker_name}", payload)

    @staticmethod
    def _delete_marker(storage: ArchiveStorage, object_prefix: str, marker_name: str) -> None:
        marker_key = f"{object_prefix}/{marker_name}"
        retry_delays = (0.5, 1.0)
        retryable_error_codes = frozenset(
            {
                "408",
                "429",
                "500",
                "502",
                "503",
                "504",
                "InternalError",
                "RequestLimitExceeded",
                "RequestTimeout",
                "RequestTimeoutException",
                "ServiceUnavailable",
                "SlowDown",
                "Throttling",
                "ThrottlingException",
                "TooManyRequestsException",
            }
        )

        def is_retryable(error: ArchiveStorageError) -> bool:
            cause = error.__cause__
            if isinstance(cause, BotoCoreConnectionError | HTTPClientError):
                return True
            if not isinstance(cause, ClientError):
                return False
            error_code = str(cause.response.get("Error", {}).get("Code", ""))
            status_code = str(cause.response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
            return error_code in retryable_error_codes or status_code in retryable_error_codes

        attempts = len(retry_delays) + 1
        for attempt in range(attempts):
            delete_error: ArchiveStorageError | None = None
            try:
                storage.delete_object(marker_key)
            except ArchiveStorageError as error:
                if not is_retryable(error):
                    raise
                delete_error = error
                logger.warning(
                    "Retryable archive marker delete failed; verifying marker state: key=%s, attempt=%s/%s",
                    marker_key,
                    attempt + 1,
                    attempts,
                    exc_info=True,
                )

            if not storage.object_exists(marker_key):
                return
            if attempt == attempts - 1:
                raise ArchiveStorageError(
                    f"Archive marker still exists after {attempts} delete attempts: {marker_key}"
                ) from delete_error

            logger.warning(
                "Archive marker still exists after delete; retrying: key=%s, attempt=%s/%s",
                marker_key,
                attempt + 1,
                attempts,
            )
            time.sleep(retry_delays[attempt])

    @staticmethod
    def _chunks(values: Sequence[Any], size: int) -> list[Sequence[Any]]:
        return [values[index : index + size] for index in range(0, len(values), size)]

    @staticmethod
    def _get_archive_storage() -> ArchiveStorage:
        try:
            return get_archive_storage()
        except ArchiveStorageNotConfiguredError as e:
            raise RuntimeError(f"Archive storage not configured: {e}") from e

    @staticmethod
    def _merge_result(summary: BundleOperationSummary, result: BundleOperationResult) -> None:
        summary.results.append(result)
        summary.bundles_processed += 1
        summary.validation_time += result.validation_time
        if result.success:
            summary.bundles_succeeded += 1
            summary.rows_processed += result.row_count
            summary.runs_processed += result.run_count
            summary.archive_bytes += result.archive_bytes
            for table_name, count in result.table_counts.items():
                summary.table_counts[table_name] = summary.table_counts.get(table_name, 0) + count
        else:
            summary.bundles_failed += 1
