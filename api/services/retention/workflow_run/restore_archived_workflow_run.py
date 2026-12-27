"""
Restore Archived Workflow Run Service.

This service restores archived workflow run data from S3-compatible storage
back to the database.
"""

import contextlib
import io
import logging
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any, NotRequired

import click
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from typing_extensions import TypedDict

from extensions.ext_database import db
from libs.archive_storage import (
    ArchiveStorage,
    ArchiveStorageNotConfiguredError,
    get_archive_storage,
)
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    WorkflowAppLog,
    WorkflowArchiveLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
)
from repositories.api_workflow_run_repository import APIWorkflowRunRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.retention.workflow_run.constants import ARCHIVE_BUNDLE_NAME


class _TableInfo(TypedDict, total=False):
    row_count: int


class ArchiveManifest(TypedDict, total=False):
    tables: dict[str, _TableInfo]
    schema_version: str


class ArchiveTableRecord(TypedDict, extra_items=Any):
    """One archived table row as stored in a JSONL table payload.

    Each table has its own columns; ``id`` is the only column every table shares
    and is what restore uses for idempotency. Unknown JSON columns stay legal
    through ``extra_items``.
    """

    id: NotRequired[str]


_manifest_adapter: TypeAdapter[ArchiveManifest] = TypeAdapter(ArchiveManifest)
_table_records_adapter: TypeAdapter[list[ArchiveTableRecord]] = TypeAdapter(list[ArchiveTableRecord])

logger = logging.getLogger(__name__)


# Mapping of table names to SQLAlchemy models
TABLE_MODELS = {
    "workflow_runs": WorkflowRun,
    "workflow_app_logs": WorkflowAppLog,
    "workflow_node_executions": WorkflowNodeExecutionModel,
    "workflow_node_execution_offload": WorkflowNodeExecutionOffload,
    "workflow_pauses": WorkflowPause,
    "workflow_pause_reasons": WorkflowPauseReason,
    "workflow_trigger_logs": WorkflowTriggerLog,
}

SchemaMapper = Callable[[ArchiveTableRecord], ArchiveTableRecord]

SCHEMA_MAPPERS: dict[str, dict[str, SchemaMapper]] = {
    "1.0": {},
}


@dataclass
class RestoreResult:
    """Result of restoring a single workflow run."""

    run_id: str
    tenant_id: str
    success: bool
    restored_counts: dict[str, int]
    error: str | None = None
    elapsed_time: float = 0.0


class WorkflowRunRestore:
    """
    Restore archived workflow run data from storage to database.

    This service reads archived data from storage and restores it to the
    database tables. It handles idempotency by skipping records that already
    exist in the database.
    """

    def __init__(
        self,
        dry_run: bool = False,
        workers: int = 1,
        *,
        session_maker: sessionmaker[Session] | None = None,
    ):
        """Initialize restore behavior and its database session dependency.

        Preconditions: an injected session maker targets the database containing the workflow
        and archive rows. When omitted, the Flask database engine is used lazily.
        Postconditions: the service retains the selected dependency without opening a session;
        all restore-owned sessions continue to use expire_on_commit=False by default.
        """
        self.dry_run = dry_run
        if workers < 1:
            raise ValueError("workers must be at least 1")
        self.workers = workers
        self._session_maker = session_maker
        self.workflow_run_repo: APIWorkflowRunRepository | None = None

    def _restore_from_run(
        self,
        run: WorkflowRun | WorkflowArchiveLog,
        *,
        session_maker: sessionmaker[Session],
    ) -> RestoreResult:
        start_time = time.time()
        run_id = run.workflow_run_id if isinstance(run, WorkflowArchiveLog) else run.id
        created_at = run.run_created_at if isinstance(run, WorkflowArchiveLog) else run.created_at
        result = RestoreResult(
            run_id=run_id,
            tenant_id=run.tenant_id,
            success=False,
            restored_counts={},
        )

        if not self.dry_run:
            click.echo(
                click.style(
                    f"Starting restore for workflow run {run_id} (tenant={run.tenant_id})",
                    fg="white",
                )
            )

        try:
            storage = get_archive_storage()
        except ArchiveStorageNotConfiguredError as e:
            result.error = str(e)
            click.echo(click.style(f"Archive storage not configured: {e}", fg="red"))
            result.elapsed_time = time.time() - start_time
            return result

        prefix = (
            f"{run.tenant_id}/app_id={run.app_id}/year={created_at.strftime('%Y')}/"
            f"month={created_at.strftime('%m')}/workflow_run_id={run_id}"
        )
        archive_key = f"{prefix}/{ARCHIVE_BUNDLE_NAME}"
        try:
            archive_data = storage.get_object(archive_key)
        except FileNotFoundError:
            result.error = f"Archive bundle not found: {archive_key}"
            click.echo(click.style(result.error, fg="red"))
            result.elapsed_time = time.time() - start_time
            return result

        with session_maker() as session:
            try:
                with zipfile.ZipFile(io.BytesIO(archive_data), mode="r") as archive:
                    try:
                        manifest = self._load_manifest_from_zip(archive)
                    except ValueError as e:
                        result.error = f"Archive bundle invalid: {e}"
                        click.echo(click.style(result.error, fg="red"))
                        return result

                    tables = manifest.get("tables", {})
                    schema_version = self._get_schema_version(manifest)
                    for table_name, info in tables.items():
                        row_count = info.get("row_count", 0)
                        if row_count == 0:
                            result.restored_counts[table_name] = 0
                            continue

                        if self.dry_run:
                            result.restored_counts[table_name] = row_count
                            continue

                        member_path = f"{table_name}.jsonl"
                        try:
                            data = archive.read(member_path)
                        except KeyError:
                            click.echo(
                                click.style(
                                    f"  Warning: Table data not found in archive: {member_path}",
                                    fg="yellow",
                                )
                            )
                            result.restored_counts[table_name] = 0
                            continue

                        records = _table_records_adapter.validate_python(ArchiveStorage.deserialize_from_jsonl(data))
                        restored = self._restore_table_records(
                            session,
                            table_name,
                            records,
                            schema_version=schema_version,
                        )
                        result.restored_counts[table_name] = restored
                        if not self.dry_run:
                            click.echo(
                                click.style(
                                    f"  Restored {restored}/{len(records)} records to {table_name}",
                                    fg="white",
                                )
                            )

                # Verify row counts match manifest
                manifest_total = sum(info.get("row_count", 0) for info in tables.values())
                restored_total = sum(result.restored_counts.values())

                if not self.dry_run:
                    # Note: restored count might be less than manifest count if records already exist
                    logger.info(
                        "Restore verification: manifest_total=%d, restored_total=%d",
                        manifest_total,
                        restored_total,
                    )

                    # Delete the archive log record after successful restore
                    repo = self._get_workflow_run_repo()
                    repo.delete_archive_log_by_run_id(session, run_id)

                    session.commit()

                result.success = True
                if not self.dry_run:
                    click.echo(
                        click.style(
                            f"Completed restore for workflow run {run_id}: restored={result.restored_counts}",
                            fg="green",
                        )
                    )

            except Exception as e:
                logger.exception("Failed to restore workflow run %s", run_id)
                result.error = str(e)
                session.rollback()
                click.echo(click.style(f"Restore failed: {e}", fg="red"))

        result.elapsed_time = time.time() - start_time
        return result

    def _get_session_maker(self) -> sessionmaker[Session]:
        """Return the injected session maker or one bound to the Flask database engine.

        Preconditions: when injected, the session maker is bound to the workflow database.
        Postconditions: returns a session maker without opening a session or transaction.
        """
        if self._session_maker is not None:
            return self._session_maker
        return sessionmaker(bind=db.engine, expire_on_commit=False)

    def _get_workflow_run_repo(self) -> APIWorkflowRunRepository:
        if self.workflow_run_repo is not None:
            return self.workflow_run_repo

        self.workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(self._get_session_maker())
        return self.workflow_run_repo

    @staticmethod
    def _load_manifest_from_zip(archive: zipfile.ZipFile) -> ArchiveManifest:
        try:
            data = archive.read("manifest.json")
        except KeyError as e:
            raise ValueError("manifest.json missing from archive bundle") from e
        return _manifest_adapter.validate_json(data)

    def _restore_table_records(
        self,
        session: Session,
        table_name: str,
        records: list[ArchiveTableRecord],
        *,
        schema_version: str,
    ) -> int:
        """
        Restore records to a table.

        Idempotency is by ``id`` only on both dialects: PostgreSQL uses
        ON CONFLICT (id) DO NOTHING, and MySQL prefilters rows whose ``id``
        already exists before a plain INSERT. Any other unique-key conflict
        raises IntegrityError so the caller's restore transaction rolls back
        and the archive log is kept for retry.

        Args:
            session: Database session
            table_name: Name of the table
            records: List of record dictionaries
            schema_version: Archived schema version from manifest

        Returns:
            Number of records actually inserted

        Raises:
            TypeError: If the insert result does not expose cursor rowcount.
        """
        if not records:
            return 0

        model = TABLE_MODELS.get(table_name)
        if not model:
            logger.warning("Unknown table: %s", table_name)
            return 0

        column_names, required_columns, non_nullable_with_default = self._get_model_column_info(model)
        unknown_fields: set[str] = set()

        # Apply schema mapping, filter to current columns, then convert datetimes
        converted_records = []
        for record in records:
            mapped = self._apply_schema_mapping(table_name, schema_version, record)
            unknown_fields.update(set(mapped.keys()) - column_names)
            filtered = {key: value for key, value in mapped.items() if key in column_names}
            for key in non_nullable_with_default:
                if key in filtered and filtered[key] is None:
                    filtered.pop(key)
            missing_required = [key for key in required_columns if key not in filtered or filtered.get(key) is None]
            if missing_required:
                missing_cols = ", ".join(sorted(missing_required))
                raise ValueError(
                    f"Missing required columns for {table_name} (schema_version={schema_version}): {missing_cols}"
                )
            converted = self._convert_datetime_fields(filtered, model)
            converted_records.append(converted)
        if unknown_fields:
            logger.warning(
                "Dropped unknown columns for %s (schema_version=%s): %s",
                table_name,
                schema_version,
                ", ".join(sorted(unknown_fields)),
            )

        if session.get_bind().dialect.name == "mysql":
            # PyMySQL sets CLIENT_FOUND_ROWS, so rowcount counts skipped
            # duplicates as affected. Count new rows explicitly instead.
            ids = [record["id"] for record in converted_records if record.get("id") is not None]
            existing: set[Any] = set(session.scalars(select(model.id).where(model.id.in_(ids)))) if ids else set()
            new_records = [r for r in converted_records if r.get("id") is None or r["id"] not in existing]
            if not new_records:
                return 0
            # A concurrent restore inserting the same ids between the prefilter
            # and the insert raises a duplicate-key error and rolls back, which
            # is safe to retry.
            session.execute(mysql_insert(model).values(new_records))
            return len(new_records)

        stmt = pg_insert(model).values(converted_records).on_conflict_do_nothing(index_elements=["id"])
        result = session.execute(stmt)
        if not isinstance(result, CursorResult):
            raise TypeError("Expected a cursor result for workflow-run insert rowcount")
        return result.rowcount or 0

    def _convert_datetime_fields(
        self,
        record: dict[str, Any],
        model: type[DeclarativeBase] | Any,
    ) -> dict[str, Any]:
        """Convert ISO datetime strings to datetime objects."""
        from sqlalchemy import DateTime

        result = dict(record)

        for column in model.__table__.columns:
            if isinstance(column.type, DateTime):
                value = result.get(column.key)
                if isinstance(value, str):
                    with contextlib.suppress(ValueError):
                        result[column.key] = datetime.fromisoformat(value)

        return result

    def _get_schema_version(self, manifest: ArchiveManifest) -> str:
        schema_version = manifest.get("schema_version")
        if not schema_version:
            logger.warning("Manifest missing schema_version; defaulting to 1.0")
            schema_version = "1.0"
        if schema_version not in SCHEMA_MAPPERS:
            raise ValueError(f"Unsupported schema_version {schema_version}. Add a mapping before restoring.")
        return schema_version

    def _apply_schema_mapping(
        self,
        table_name: str,
        schema_version: str,
        record: ArchiveTableRecord,
    ) -> ArchiveTableRecord:
        # Keep hook for forward/backward compatibility when schema evolves.
        mapper = SCHEMA_MAPPERS.get(schema_version, {}).get(table_name)
        if mapper is None:
            return record
        return mapper(record)

    def _get_model_column_info(
        self,
        model: type[DeclarativeBase] | Any,
    ) -> tuple[set[str], set[str], set[str]]:
        table = model.__table__
        columns = list(table.columns)
        autoincrement_column = getattr(table, "autoincrement_column", None)

        def has_insert_default(column: Any) -> bool:
            # SQLAlchemy may set column.autoincrement to "auto" on non-PK columns.
            # Only treat the resolved autoincrement column as DB-generated.
            return column.default is not None or column.server_default is not None or column is autoincrement_column

        column_names = {column.key for column in columns}
        required_columns = {column.key for column in columns if not column.nullable and not has_insert_default(column)}
        non_nullable_with_default = {
            column.key for column in columns if not column.nullable and has_insert_default(column)
        }
        return column_names, required_columns, non_nullable_with_default

    def restore_batch(
        self,
        tenant_ids: list[str] | None,
        start_date: datetime,
        end_date: datetime,
        limit: int = 100,
    ) -> list[RestoreResult]:
        """
        Restore multiple workflow runs by time range.

        Args:
            tenant_ids: Optional tenant IDs
            start_date: Start date filter
            end_date: End date filter
            limit: Maximum number of runs to restore (default: 100)

        Returns:
            List of RestoreResult objects
        """
        results: list[RestoreResult] = []
        if tenant_ids is not None and not tenant_ids:
            return results
        session_maker = self._get_session_maker()
        repo = self._get_workflow_run_repo()

        with session_maker() as session:
            archive_logs = repo.get_archived_logs_by_time_range(
                session=session,
                tenant_ids=tenant_ids,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
            )

        click.echo(
            click.style(
                f"Found {len(archive_logs)} archived workflow runs to restore",
                fg="white",
            )
        )

        def _restore_with_session(archive_log: WorkflowArchiveLog) -> RestoreResult:
            return self._restore_from_run(
                archive_log,
                session_maker=session_maker,
            )

        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            results = list(executor.map(_restore_with_session, archive_logs))

        total_counts: dict[str, int] = {}
        for result in results:
            for table_name, count in result.restored_counts.items():
                total_counts[table_name] = total_counts.get(table_name, 0) + count
        success_count = sum(1 for result in results if result.success)

        if self.dry_run:
            click.echo(
                click.style(
                    f"[DRY RUN] Would restore {len(results)} workflow runs: totals={total_counts}",
                    fg="yellow",
                )
            )
        else:
            click.echo(
                click.style(
                    f"Restored {success_count}/{len(results)} workflow runs: totals={total_counts}",
                    fg="green",
                )
            )

        return results

    def restore_by_run_id(
        self,
        run_id: str,
    ) -> RestoreResult:
        """
        Restore a single workflow run by run ID.
        """
        repo = self._get_workflow_run_repo()
        archive_log = repo.get_archived_log_by_run_id(run_id)

        if not archive_log:
            click.echo(click.style(f"Workflow run archive {run_id} not found", fg="red"))
            return RestoreResult(
                run_id=run_id,
                tenant_id="",
                success=False,
                restored_counts={},
                error=f"Workflow run archive {run_id} not found",
            )

        session_maker = self._get_session_maker()
        result = self._restore_from_run(archive_log, session_maker=session_maker)
        if self.dry_run and result.success:
            click.echo(
                click.style(
                    f"[DRY RUN] Would restore workflow run {run_id}: totals={result.restored_counts}",
                    fg="yellow",
                )
            )
        return result
