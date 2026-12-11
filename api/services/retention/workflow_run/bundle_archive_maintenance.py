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
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TypedDict, cast
from uuid import UUID, uuid4

import pyarrow.parquet as pq
import sqlalchemy as sa
from botocore.exceptions import ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoCoreConnectionError
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.ext_database import db
from extensions.ext_storage import storage as file_storage
from extensions.storage.storage_type import StorageType
from libs.archive_storage import (
    ArchiveStorage,
    ArchiveStorageError,
    ArchiveStorageNotConfiguredError,
    get_archive_storage,
)
from models.enums import CreatorUserRole, EndUserType
from models.model import EndUser, UploadFile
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
from repositories.file.upload_file_repository import get_archive_uploads
from services.retention.workflow_run.archive_parquet import (
    OFFLOAD_FILES_TABLE,
    live_offload_files,
    offload_file_ids,
    read_offload_files,
    write_offload_files,
)
from services.retention.workflow_run.constants import (
    ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_DELETED_MARKER_NAME,
    ARCHIVE_BUNDLE_FORMAT,
    ARCHIVE_BUNDLE_MANIFEST_NAME,
    ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_RESTORED_MARKER_NAME,
    ARCHIVE_BUNDLE_SCHEMA_VERSION,
)

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 5_000


class TableManifestEntry(TypedDict):
    row_count: int
    checksum: str
    size_bytes: int
    object_key: str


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
    tables: dict[str, TableManifestEntry]
    run_ids: list[str]


@dataclass(frozen=True)
class ArchiveBundleCatalogEntry:
    """Immutable catalog identity and manifest-derived metrics for one V2 archive bundle."""

    catalog_id: str
    tenant_id: str
    year: int
    month: int
    shard: str
    bundle_id: str
    workflow_run_count: int
    row_count: int
    archive_bytes: int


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
        return [self._catalog_entry(bundle) for bundle in bundles]

    @staticmethod
    def _catalog_entry(bundle: WorkflowRunArchiveBundle) -> ArchiveBundleCatalogEntry:
        return ArchiveBundleCatalogEntry(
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

    def backfill_offload_files(self, catalog_id: str) -> None:
        """Upgrade one locked V2 bundle. Publish its verified payload before the manifest and reconcile the index last.

        A retry after publication checks the stored bundle again and repairs an interrupted index update.
        """
        storage = self.storage or self._get_archive_storage()
        with self.session_factory.begin() as session:
            row = session.get_one(WorkflowRunArchiveBundle, catalog_id, with_for_update=True)
            catalog = self._catalog_entry(row)
            self._lock_catalog_entry(session, catalog)
            prefix = self._catalog_object_prefix(catalog)
            manifest_key = f"{prefix}/{ARCHIVE_BUNDLE_MANIFEST_NAME}"
            data = storage.get_object(manifest_key)
            manifest = self._load_and_validate_manifest(data, object_prefix=prefix)
            tables = manifest["tables"]
            if OFFLOAD_FILES_TABLE in tables:
                # The object-store commit may have succeeded while the catalog transaction rolled back.
                catalog = replace(
                    catalog,
                    row_count=sum(t["row_count"] for t in tables.values()),
                    archive_bytes=len(data) + sum(t["size_bytes"] for t in tables.values()),
                )
            self._validate_manifest_catalog_identity(manifest, catalog)
            ref = BundleReference(catalog, prefix, manifest_key, len(data), manifest)
            _, records, _ = self._validate_archive_object(storage, ref)
            ids = offload_file_ids(records["workflow_node_execution_offload"], catalog.tenant_id)
            if not ids:
                return
            entry = tables.get(OFFLOAD_FILES_TABLE)
            needs_upgrade = entry is None
            if entry is None:
                entry = write_offload_files(session, storage, prefix, catalog.tenant_id, ids)
            for _ in read_offload_files(storage, entry, prefix, catalog.tenant_id, ids):
                pass
            if needs_upgrade:
                tables[OFFLOAD_FILES_TABLE] = entry
                data = json.dumps(manifest).encode()
                storage.put_object(manifest_key, data)
            row.row_count = sum(t["row_count"] for t in tables.values())
            row.archive_bytes = len(data) + sum(t["size_bytes"] for t in tables.values())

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
            manifest, table_records, archive_bytes = self._validate_archive_object(storage, bundle_ref)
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
                if entry := manifest["tables"].get(OFFLOAD_FILES_TABLE):
                    tenant_id = bundle_ref.catalog.tenant_id
                    ids = offload_file_ids(table_records["workflow_node_execution_offload"], tenant_id)
                    for _ in read_offload_files(storage, entry, bundle_ref.object_prefix, tenant_id, ids):
                        pass
                if not self.dry_run:
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME)
                    self._delete_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORED_MARKER_NAME)
                result.validation_time = time.time() - validation_start
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            self._validate_live_archive_subset(manifest, table_records, live_records)
            result.validation_time = time.time() - validation_start

            if OFFLOAD_FILES_TABLE in manifest["tables"] or live_records["workflow_node_execution_offload"]:
                self._reconcile_offload_files(session, storage, bundle_ref, table_records, restore=False)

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
                self._lock_catalog_entry(session, bundle_ref.catalog)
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
        written: dict[str, str] = {}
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
                if bundle_ref.manifest["tables"]["workflow_node_execution_offload"]["row_count"]:
                    _, records, _ = self._validate_archive_object(storage, bundle_ref)
                    self._restore_files_for_live_bundle(session, storage, bundle_ref, records, written)
                result.validation_time = time.time() - validation_start
                if restore_started and not self.dry_run:
                    self._mark_restored(storage, bundle_ref.object_prefix)
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            manifest, table_records, archive_bytes = self._validate_archive_object(storage, bundle_ref)
            result.table_counts = self._manifest_table_counts(manifest)
            result.archive_bytes = archive_bytes

            if self._live_counts_match(session, manifest, expected_present=True):
                if self.strict_content_validation:
                    self._validate_live_content(session, table_records)
                self._restore_files_for_live_bundle(session, storage, bundle_ref, table_records, written)
                result.validation_time = time.time() - validation_start
                if not self.dry_run:
                    self._mark_restored(storage, bundle_ref.object_prefix)
                result.success = True
                result.elapsed_time = time.time() - start_time
                return result

            self._validate_live_counts(session, manifest, expected_present=False)
            result.validation_time = time.time() - validation_start

            if not self.dry_run:
                self._put_marker(storage, bundle_ref.object_prefix, ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME)
            self._reconcile_offload_files(session, storage, bundle_ref, table_records, restore=True, written=written)
            if not self.dry_run:
                restored_counts = self._restore_bundle_rows(session, table_records)
                if restored_counts != result.table_counts:
                    self._validate_live_counts(session, manifest, expected_present=True)
                self._validate_live_counts(session, manifest, expected_present=True)
                if self.strict_content_validation:
                    self._validate_live_content(session, table_records)
                session.commit()
                written.clear()
                self._lock_catalog_entry(session, bundle_ref.catalog)
                self._mark_restored(storage, bundle_ref.object_prefix)
            result.success = True
        except Exception as e:
            session.rollback()
            if written:
                # A lost commit acknowledgement is ambiguous. Never remove a key the database adopted.
                failures = []
                with self.session_factory() as check:
                    current = get_archive_uploads(check, set(written), lock=False)
                    for file_id, key in written.items():
                        if file_id not in current or current[file_id].key != key:
                            try:
                                file_storage.delete(key)
                            except Exception as cleanup_error:
                                logger.exception("Could not remove rolled-back restore object %s", key)
                                failures.append(cleanup_error)
                if failures:
                    raise ExceptionGroup("Restore and rollback cleanup failed", [e, *failures]) from e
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
    def _lock_catalog_entry(session: Session, catalog_entry: ArchiveBundleCatalogEntry) -> None:
        locked_catalog = session.scalar(
            select(WorkflowRunArchiveBundle)
            .where(
                WorkflowRunArchiveBundle.id == catalog_entry.catalog_id,
                WorkflowRunArchiveBundle.tenant_id == catalog_entry.tenant_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_catalog is None:
            raise ValueError("archive catalog row disappeared before bundle maintenance")
        if locked_catalog.deletion_status is not None:
            raise ValueError("archive files are pending permanent deletion; source rows cannot be deleted or restored")

    def _validate_archive_object(
        self,
        storage: ArchiveStorage,
        bundle_ref: BundleReference,
    ) -> tuple[BundleManifest, dict[str, list[dict[str, Any]]], int]:
        manifest = bundle_ref.manifest
        table_records: dict[str, list[dict[str, Any]]] = {}
        total_size = bundle_ref.manifest_size_bytes
        for table_name in ARCHIVED_TABLES:
            info = manifest["tables"][table_name]
            payload = self._get_checked_object(storage, info["object_key"])
            total_size += len(payload)
            if len(payload) != info["size_bytes"]:
                raise ValueError(
                    f"Archive object size mismatch for {info['object_key']}: "
                    f"expected={info['size_bytes']}, actual={len(payload)}"
                )
            checksum = ArchiveStorage.compute_checksum(payload)
            if checksum != info["checksum"]:
                raise ValueError(
                    f"Archive object checksum mismatch for {info['object_key']}: "
                    f"expected={info['checksum']}, actual={checksum}"
                )
            records = self._deserialize_parquet(payload)
            if len(records) != info["row_count"]:
                raise ValueError(
                    f"Parquet row count mismatch for {info['object_key']}: "
                    f"expected={info['row_count']}, actual={len(records)}"
                )
            table_records[table_name] = records
        # The file table is verified on disk and never materialized with the log tables.
        if files := manifest["tables"].get(OFFLOAD_FILES_TABLE):
            total_size += files["size_bytes"]
        if total_size != bundle_ref.catalog.archive_bytes:
            raise ValueError(
                f"Archive object total size mismatch: expected={bundle_ref.catalog.archive_bytes}, actual={total_size}"
            )
        return manifest, table_records, total_size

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
            info = tables[table_name]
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

    def _restore_files_for_live_bundle(
        self,
        session: Session,
        storage: ArchiveStorage,
        ref: BundleReference,
        table_records: dict[str, list[dict[str, Any]]],
        written: dict[str, str],
    ) -> None:
        """Verify the current owners before repairing missing files on an already-present run or a retry."""
        archived = table_records["workflow_node_execution_offload"]
        if not archived:
            return
        node_ids = self._select_ids_by_run_ids(session, WorkflowNodeExecutionModel, ref.manifest["run_ids"])
        live = self._load_records_by_column(
            session,
            WorkflowNodeExecutionOffload,
            WorkflowNodeExecutionOffload.node_execution_id,
            node_ids,
            lock=not self.dry_run,
        )
        if self._records_checksum(live) != self._records_checksum(archived):
            raise ValueError("Live offload references differ from archive")
        self._reconcile_offload_files(session, storage, ref, table_records, restore=True, written=written)
        if not self.dry_run:
            session.commit()
            written.clear()
            self._lock_catalog_entry(session, ref.catalog)

    def _reconcile_offload_files(
        self,
        session: Session,
        storage: ArchiveStorage,
        ref: BundleReference,
        table_records: dict[str, list[dict[str, Any]]],
        *,
        restore: bool,
        written: dict[str, str] | None = None,
    ) -> None:
        """Verify all referenced files before deletion, or reinstate missing files before the restore commit.

        An old bundle can only restore references while the original uploads are readable. Preview never writes.
        """
        offloads = table_records["workflow_node_execution_offload"]
        tenant_id = ref.catalog.tenant_id
        ids = offload_file_ids(offloads, tenant_id)
        entry = ref.manifest["tables"].get(OFFLOAD_FILES_TABLE)
        if entry is None:
            if not restore:
                raise ValueError(
                    f"Cannot delete live offload references for legacy bundle {ref.catalog.bundle_id}. "
                    f"Run backfill-workflow-run-offload-files --catalog-id {ref.catalog.catalog_id}"
                )
            for _ in live_offload_files(session, tenant_id, ids, lock=not self.dry_run):
                pass
            return

        write_missing = restore and not self.dry_run
        # Stage only missing bytes on disk. Exhaust the validated archive and reject all conflicts
        # before writing to primary storage, which does not participate in the database transaction.
        with TemporaryDirectory() as directory:
            pending: dict[str, tuple[str, Path]] = {}
            end_user_uploads: dict[str, str] = {}
            uploads = get_archive_uploads(session, ids, lock=not self.dry_run)
            for upload, content in read_offload_files(storage, entry, ref.object_prefix, tenant_id, ids):
                file_id = upload["id"]
                live = uploads.get(file_id)
                restored_prefix = f"upload_files/{tenant_id}/{UUID(file_id)}-"
                if live is not None:
                    if (
                        live.tenant_id != tenant_id
                        or (
                            live.key != upload["key"]
                            and not re.fullmatch(re.escape(restored_prefix) + r"[0-9a-f]{32}\.json", live.key)
                        )
                        or live.created_by != upload["created_by"]
                        or live.created_by_role != upload["created_by_role"]
                        or live.size != upload["size"]
                        or (live.hash is not None and live.hash != hashlib.sha3_256(content).hexdigest())
                    ):
                        raise ValueError(f"Conflicting live upload for workflow node offload {file_id}")
                    try:
                        existing = file_storage.load(live.key)
                    except FileNotFoundError:
                        existing = None
                    if existing is not None and existing != content:
                        raise ValueError(f"Live offload file content differs from archive for {file_id}")
                else:
                    existing = None
                    if restore and upload["created_by_role"] == CreatorUserRole.END_USER:
                        end_user_uploads[upload["created_by"]] = file_id
                if write_missing and existing is None:
                    key = f"{restored_prefix}{uuid4().hex}.json"
                    if live is None:
                        restored = {**upload, "key": key, "storage_type": dify_config.STORAGE_TYPE}
                        session.execute(sa.insert(UploadFile).values(self._prepare_insert_record(UploadFile, restored)))
                    else:
                        live.key = key
                        live.storage_type = StorageType(dify_config.STORAGE_TYPE)
                    path = Path(directory) / str(len(pending))
                    path.write_bytes(content)
                    pending[file_id] = key, path
            # Guest claims update the live upload but do not record per-file transfer history.
            for owners in self._chunks(sorted(end_user_uploads), 500):
                confirmed = set(
                    session.scalars(
                        select(EndUser.id)
                        .where(
                            EndUser.id.in_(owners),
                            EndUser.tenant_id == tenant_id,
                            (EndUser.type != EndUserType.BROWSER) | EndUser.account_id.is_not(None),
                        )
                        .order_by(EndUser.id)
                        .with_for_update(read=True)
                    )
                )
                for owner in owners:
                    if owner not in confirmed:
                        raise ValueError(
                            f"Cannot establish current ownership of reclaimed upload {end_user_uploads[owner]}"
                        )
            for file_id, (key, path) in pending.items():
                assert written is not None
                content = path.read_bytes()
                written[file_id] = key
                file_storage.save(key, content)
                if file_storage.load(key) != content:
                    raise ValueError(f"Restored offload file content differs from archive for {key}")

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
            table = cast(Any, model.__table__)
            if session.get_bind().dialect.name == "mysql":
                # Full restore requires absent source rows. A concurrent insert must roll back the attempt.
                result = session.execute(sa.insert(table).values(converted))
            else:
                result = session.execute(
                    pg_insert(table).values(converted).on_conflict_do_nothing(index_elements=["id"])
                )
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
