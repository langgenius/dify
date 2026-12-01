"""Remove one app from V2 bundles. Publish surviving runs before retiring a mixed bundle."""

import json
from collections.abc import Callable
from operator import itemgetter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.archive_storage import ArchiveStorage
from models.workflow import WorkflowRunArchiveBundle
from services.retention.workflow_run.archive_bundle_index import (
    ArchiveBundleManifest,
    ArchiveBundleTableManifestEntry,
    legacy_file_entry,
    replacement_prefix,
    upsert_archive_bundle_index_from_manifest,
)
from services.retention.workflow_run.archive_deletion import _list_scoped_objects
from services.retention.workflow_run.archive_download_preparation import build_archive_download_month_prefix
from services.retention.workflow_run.archive_download_task_cache import WorkflowRunArchiveDownloadTaskCache
from services.retention.workflow_run.archive_month_lock import WorkflowRunArchiveMonthLease, WorkflowRunArchiveMonthLock
from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver
from services.retention.workflow_run.bundle_archive_maintenance import (
    ArchiveBundleCatalogEntry,
    BundleReference,
    WorkflowRunBundleArchiveMaintenance,
)
from services.retention.workflow_run.constants import (
    ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_DELETED_MARKER_NAME,
    ARCHIVE_BUNDLE_INDEX_NAME,
    ARCHIVE_BUNDLE_MANIFEST_NAME,
    ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME,
    ARCHIVE_BUNDLE_RESTORED_MARKER_NAME,
    OFFLOAD_FILES_TABLE,
)
from services.retention.workflow_run.offload_archive import pack_offload_files, read_offload_files


def _copy_survivors(
    session: Session,
    storage: ArchiveStorage,
    maintenance: WorkflowRunBundleArchiveMaintenance,
    ref: BundleReference,
    app_id: str,
    lease: WorkflowRunArchiveMonthLease,
) -> set[str]:
    """Build a separately restorable bundle from archived rows, including shared files still owned by survivors."""
    manifest, rows, _ = maintenance._validate_archive_object(storage, ref)
    runs = [row for row in rows["workflow_runs"] if row["app_id"] != app_id]
    if not runs:
        return set()
    run_ids = {row["id"] for row in runs}
    rows["workflow_runs"] = runs
    for table in ("workflow_app_logs", "workflow_node_executions", "workflow_pauses", "workflow_trigger_logs"):
        rows[table] = [row for row in rows[table] if row["workflow_run_id"] in run_ids]
    nodes = {row["id"] for row in rows["workflow_node_executions"]}
    pauses = {row["id"] for row in rows["workflow_pauses"]}
    all_ids = {row["file_id"] for row in rows["workflow_node_execution_offload"]}
    rows["workflow_node_execution_offload"] = [
        row for row in rows["workflow_node_execution_offload"] if row["node_execution_id"] in nodes
    ]
    rows["workflow_pause_reasons"] = [row for row in rows["workflow_pause_reasons"] if row["pause_id"] in pauses]

    target = replacement_prefix(ref.object_prefix, app_id)
    tables: dict[str, ArchiveBundleTableManifestEntry] = {}
    for table, records in rows.items():
        key = f"{target}/{table}.parquet"
        payload = WorkflowRunArchiver._serialize_to_parquet(records)
        lease.assert_owned()
        tables[table] = ArchiveBundleTableManifestEntry(
            object_key=key, row_count=len(records), size_bytes=len(payload), checksum=storage.put_object(key, payload)
        )
    keep = {row["file_id"] for row in rows["workflow_node_execution_offload"]}
    if keep:
        files = manifest["tables"].get(OFFLOAD_FILES_TABLE) or legacy_file_entry(storage, ref.object_prefix)
        if files is not None:
            key = f"{target}/{OFFLOAD_FILES_TABLE}.parquet"
            with TemporaryDirectory() as directory:
                path = Path(directory) / "files.parquet"
                items = read_offload_files(storage, files, ref.object_prefix, ref.catalog.tenant_id, all_ids)
                entry = pack_offload_files(
                    path, key, ((meta, raw.decode("utf-8")) for meta, raw in items if meta["id"] in keep)
                )
                lease.assert_owned()
                storage.upload_file(key, str(path))
            maintenance._verify_files(storage, target, ref.catalog.tenant_id, entry, keep, compare_live=False)
            tables[OFFLOAD_FILES_TABLE] = entry
    ordered = sorted(runs, key=itemgetter("created_at", "id"))
    replacement = cast(ArchiveBundleManifest, dict(manifest))
    replacement.update(
        object_prefix=target,
        bundle_id=target.rsplit("=", 1)[1],
        tables=tables,
        workflow_run_count=len(runs),
        workflow_node_execution_count=len(nodes),
        run_ids=[row["id"] for row in ordered],
        min_run_id=min(run_ids),
        max_run_id=max(run_ids),
        min_created_at=str(ordered[0]["created_at"]),
        max_created_at=str(ordered[-1]["created_at"]),
    )
    for marker in (
        ARCHIVE_BUNDLE_DELETED_MARKER_NAME,
        ARCHIVE_BUNDLE_DELETE_STARTED_MARKER_NAME,
        ARCHIVE_BUNDLE_RESTORED_MARKER_NAME,
        ARCHIVE_BUNDLE_RESTORE_STARTED_MARKER_NAME,
    ):
        if storage.object_exists(f"{ref.object_prefix}/{marker}"):
            storage.put_object(f"{target}/{marker}", b"")
    data = json.dumps(replacement).encode()
    lease.assert_owned()
    storage.put_object(f"{target}/{ARCHIVE_BUNDLE_MANIFEST_NAME}", data)
    upsert_archive_bundle_index_from_manifest(session, replacement, len(data))
    return run_ids


def _update_shard_index(storage: ArchiveStorage, ref: BundleReference, app_id: str, survivors: set[str]) -> None:
    """Retire the old manifest locator without discarding entries added to the shard by another archive worker."""
    key = f"{ref.object_prefix.rsplit('/', 1)[0]}/{ARCHIVE_BUNDLE_INDEX_NAME}"
    if storage.object_exists(key):
        payload = storage.get_object(key)
        index = json.loads(payload)
        keys = set(index["manifest_keys"]) - {ref.manifest_key}
        if survivors:
            keys.add(f"{replacement_prefix(ref.object_prefix, app_id)}/{ARCHIVE_BUNDLE_MANIFEST_NAME}")
        index["manifest_keys"] = sorted(keys)
        index["run_ids"] = sorted((set(index["run_ids"]) - set(ref.manifest["run_ids"])) | survivors)
        # JSON index objects are single-PUTs with a verified MD5 ETag.
        storage.put_object(key, json.dumps(index).encode(), if_match=f'"{ArchiveStorage.compute_checksum(payload)}"')


def purge_app_archives(
    tenant_id: str,
    app_id: str,
    *,
    sessions: sessionmaker[Session],
    storage: ArchiveStorage,
    download_storage: Callable[[], ArchiveStorage] | None,
    month_lock: WorkflowRunArchiveMonthLock,
    cache: WorkflowRunArchiveDownloadTaskCache,
) -> None:
    """Resume interrupted app purges, then remove this app under the same month lease as downloads and deletion.

    The catalog fences readers before copying. The replacement and the source's prepared flag commit together.
    Old ZIPs and source objects disappear before the source catalog row, so failed work remains discoverable.
    """
    catalog = WorkflowRunArchiveBundle
    maintenance = WorkflowRunBundleArchiveMaintenance(session_factory=sessions, storage=storage)
    with sessions() as session:
        months = session.execute(
            select(catalog.year, catalog.month).where(catalog.tenant_id == tenant_id).distinct()
        ).all()
    for year, month in months:
        scope = (catalog.tenant_id == tenant_id, catalog.year == year, catalog.month == month)
        with month_lock(tenant_id=tenant_id, year=year, month=month) as lease:
            # Completing an earlier app's copy may introduce a new bundle containing this app.
            for resume in (True, False):
                with sessions() as session:
                    condition = catalog.purging_app_id.is_not(None) if resume else catalog.purging_app_id.is_(None)
                    ids = session.scalars(select(catalog.id).where(*scope, condition).order_by(catalog.id)).all()
                for catalog_id in ids:
                    _purge_bundle(maintenance, storage, download_storage, cache, lease, tenant_id, app_id, catalog_id)


def _purge_bundle(
    maintenance: WorkflowRunBundleArchiveMaintenance,
    storage: ArchiveStorage,
    download_storage: Callable[[], ArchiveStorage] | None,
    cache: WorkflowRunArchiveDownloadTaskCache,
    lease: WorkflowRunArchiveMonthLease,
    tenant_id: str,
    app_id: str,
    catalog_id: str,
) -> None:
    """Hold a row lock within each copy or retirement transaction. A retry resumes its committed phase."""
    with maintenance.session_factory() as session:
        locked = (
            select(WorkflowRunArchiveBundle)
            .execution_options(populate_existing=True)
            .where(WorkflowRunArchiveBundle.tenant_id == tenant_id, WorkflowRunArchiveBundle.id == catalog_id)
            .with_for_update()
        )
        row = session.scalar(locked)
        if row is None:
            return
        if row.deletion_status:
            raise RuntimeError("Month deletion is in progress; retry app archive cleanup")
        entry = ArchiveBundleCatalogEntry.from_row(row)
        if row.purging_app_id is None:
            ref = maintenance._build_bundle_reference(storage, entry)
            runs = maintenance._read_table(storage, ref.manifest["tables"]["workflow_runs"])
            if all(run["app_id"] != app_id for run in runs):
                return
            row.purging_app_id = app_id
            lease.assert_owned()
            session.commit()
            row = session.execute(locked).scalar_one()

        if row.deletion_status:
            raise RuntimeError("Month deletion superseded app archive cleanup")
        if not row.app_purge_prepared:
            ref = maintenance._build_bundle_reference(storage, entry)
            assert row.purging_app_id is not None
            survivors = _copy_survivors(session, storage, maintenance, ref, row.purging_app_id, lease)
            lease.assert_owned()
            _update_shard_index(storage, ref, row.purging_app_id, survivors)
            row.app_purge_prepared = True
            lease.assert_owned()
            session.commit()
            row = session.execute(locked).scalar_one()
        if row.deletion_status:
            raise RuntimeError("Month deletion superseded app archive cleanup")

        if download_storage is not None:
            exports = download_storage()
            month_prefix = build_archive_download_month_prefix(tenant_id=tenant_id, year=entry.year, month=entry.month)
            for key in _list_scoped_objects(exports, month_prefix):
                lease.assert_owned()
                download_id = key.removeprefix(month_prefix).split("/", 1)[0]
                cache.delete(tenant_id=tenant_id, download_id=download_id)
                exports.delete_object(key)
            if _list_scoped_objects(exports, month_prefix):
                raise RuntimeError("Cached archive downloads remain after deletion")
        prefix = maintenance._catalog_object_prefix(entry) + "/"
        for key in _list_scoped_objects(storage, prefix):
            lease.assert_owned()
            storage.delete_object(key)
        if _list_scoped_objects(storage, prefix):
            raise RuntimeError("App archive objects remain after deletion")
        lease.assert_owned()
        session.delete(row)
        session.commit()
