import datetime as _workflow_run_archiver_sqlite_datetime
import json
import uuid
from collections.abc import Callable
from datetime import datetime as _archive_workflow_run_logs_datetime
from types import SimpleNamespace
from typing import override
from unittest.mock import ANY, MagicMock, patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from enums import DeploymentEdition
from graphon.enums import WorkflowExecutionStatus
from libs.archive_storage import ArchiveStorage
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.workflow import WorkflowRun, WorkflowRunArchiveBundle, WorkflowType
from services.retention.workflow_run.archive_paid_plan_workflow_run import (
    ArchiveBundleIdentity,
    ArchiveBundleIndexDict,
    ArchiveResult,
    ArchiveSummary,
    ShardManifestEntryModel,
    TableStats,
    WorkflowRunArchiver,
)
from services.retention.workflow_run.constants import ARCHIVE_BUNDLE_FORMAT, ARCHIVE_BUNDLE_SCHEMA_VERSION
from tests.helpers import billing_builders as builders

"""SQLite and in-process coverage for workflow-run bundle archiving."""

TENANT_ID = "1251fe32-c0c7-4fe2-a7bd-a8105267faf5"


class FakeArchiveStorage(ArchiveStorage):
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects = {} if objects is None else objects

    @override
    def object_exists(self, key: str) -> bool:
        return key in self.objects

    @override
    def get_object(self, key: str) -> bytes:
        return self.objects[key]

    @override
    def put_object(self, key: str, data: bytes) -> str:
        self.objects[key] = data
        return "checksum"

    @override
    def list_objects(self, prefix: str) -> list[str]:
        return sorted(key for key in self.objects if key.startswith(prefix))


def _db_disconnect_error() -> OperationalError:
    return OperationalError(
        "select 1",
        {},
        RuntimeError("server closed the connection unexpectedly"),
        connection_invalidated=True,
    )


def _run(run_id: str = "run-1") -> WorkflowRun:
    """Build the mapped entity consumed by the archiver without persisting it."""
    workflow_record = WorkflowRun(
        id=run_id,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED,
        outputs="{}",
        error=None,
        elapsed_time=0,
        total_tokens=0,
        total_steps=0,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=_workflow_run_archiver_sqlite_datetime.datetime(2025, 3, 15, 10, 1, 0),
    )
    workflow_record.created_at = _workflow_run_archiver_sqlite_datetime.datetime(2025, 3, 15, 10, 0, 0)
    return workflow_record


def _identity() -> ArchiveBundleIdentity:
    """Return an identity with a bundle prefix below its shard prefix."""
    shard_prefix = f"workflow-runs/v2/tenant_prefix=1/tenant_id={TENANT_ID}/year=2025/month=03/shard=00-of-01"
    return ArchiveBundleIdentity(
        tenant_prefix="1",
        tenant_id=TENANT_ID,
        year=2025,
        month=3,
        shard="00-of-01",
        bundle_id="bundle-a",
        object_prefix=f"{shard_prefix}/bundle=bundle-a",
    )


def _index_payload() -> ArchiveBundleIndexDict:
    """Return a valid legacy index with the optional campaign_ids key omitted."""
    identity = _identity()
    return ArchiveBundleIndexDict(
        schema_version=ARCHIVE_BUNDLE_SCHEMA_VERSION,
        archive_format=ARCHIVE_BUNDLE_FORMAT,
        object_prefix=WorkflowRunArchiver._get_shard_object_prefix(identity),
        updated_at="2026-01-01T00:00:00+00:00",
        manifest_keys=[WorkflowRunArchiver._get_manifest_object_key(identity)],
        run_ids=["run-1"],
    )


def _manifest_json(
    *,
    schema_version: str = ARCHIVE_BUNDLE_SCHEMA_VERSION,
    archive_format: str = ARCHIVE_BUNDLE_FORMAT,
    run_ids: list[str],
    campaign_id: str | None = None,
) -> str:
    """Serialize the production manifest shape, omitting an absent campaign ID."""
    return ShardManifestEntryModel(
        schema_version=schema_version,
        archive_format=archive_format,
        run_ids=run_ids,
        campaign_id=campaign_id,
    ).model_dump_json(exclude_none=True)


def _load_index(payload: str) -> ArchiveBundleIndexDict:
    """Read stored index JSON with the real archiver and propagate validation failures."""
    archiver = WorkflowRunArchiver()
    identity = _identity()
    index_key = archiver._get_index_object_key(identity)
    storage = FakeArchiveStorage({index_key: payload.encode()})
    return archiver._load_bundle_index(storage, identity)


def _build_index(payload: str) -> ArchiveBundleIndexDict:
    """Rebuild the index from stored manifest JSON and propagate validation failures."""
    archiver = WorkflowRunArchiver()
    identity = _identity()
    manifest_key = archiver._get_manifest_object_key(identity)
    storage = FakeArchiveStorage({manifest_key: payload.encode()})
    return archiver._build_bundle_index(storage, identity)


def test_merge_into_legacy_index_preserves_run_ids_and_records_campaign() -> None:
    """Merge a run into a stored index that predates campaign IDs."""
    archiver = WorkflowRunArchiver()
    identity = _identity()
    index_key = archiver._get_index_object_key(identity)
    storage = FakeArchiveStorage({index_key: json.dumps(_index_payload()).encode()})

    archiver._merge_bundle_manifest_into_index(storage, identity, ["run-2"], require_existing_index=True)

    stored = archiver._load_bundle_index(storage, identity)
    assert stored["run_ids"] == ["run-1", "run-2"]
    assert stored.get("campaign_ids") == [archiver.campaign_id]


def test_load_bundle_index_rejects_missing_mandatory_field() -> None:
    """Reject a stored index that omits manifest_keys."""
    payload = dict(_index_payload())
    del payload["manifest_keys"]

    with pytest.raises(ValueError, match="archive index is not valid"):
        _load_index(json.dumps(payload))


def test_load_bundle_index_rejects_prefix_mismatch() -> None:
    """Reject a structurally valid index that names a different shard."""
    payload = _index_payload()
    payload["object_prefix"] = "workflow-runs/v2/9/2025/03/00-of-01"

    with pytest.raises(ValueError, match="object_prefix does not match"):
        _load_index(json.dumps(payload))


def test_build_bundle_index_collects_run_ids_and_campaign_id() -> None:
    """Collect run and campaign IDs from a valid manifest."""
    index = _build_index(_manifest_json(run_ids=["run-1", "run-2"], campaign_id="campaign-a"))

    assert index["run_ids"] == ["run-1", "run-2"]
    assert index.get("campaign_ids") == ["campaign-a"]


def test_build_bundle_index_rejects_manifest_without_run_ids() -> None:
    """Reject a stored manifest that omits the required run_ids key."""
    payload = json.dumps({"schema_version": ARCHIVE_BUNDLE_SCHEMA_VERSION, "archive_format": ARCHIVE_BUNDLE_FORMAT})
    with pytest.raises(ValueError, match="archive manifest is not valid"):
        _build_index(payload)


def test_build_bundle_index_rejects_unsupported_manifest_schema_version() -> None:
    """Reject a manifest whose schema version is unsupported."""
    with pytest.raises(ValueError, match="unsupported bundle schema_version"):
        _build_index(_manifest_json(schema_version="v1", run_ids=["run-1"]))


def test_build_bundle_index_rejects_unsupported_manifest_archive_format() -> None:
    """Reject a manifest whose archive format is unsupported."""
    with pytest.raises(ValueError, match="unsupported bundle archive_format"):
        _build_index(_manifest_json(archive_format="unknown-format", run_ids=["run-1"]))


def test_build_bundle_index_omits_missing_campaign_id() -> None:
    """Build an empty campaign ID list when the manifest omits campaign_id."""
    index = _build_index(_manifest_json(run_ids=["run-1"]))

    assert index.get("campaign_ids") == []


class TestWorkflowRunArchiverSqliteCases:
    class TestWorkflowRunArchiverInit:
        def test_start_from_without_end_before_raises(self) -> None:
            with pytest.raises(ValueError, match="start_from and end_before must be provided together"):
                WorkflowRunArchiver(start_from=_workflow_run_archiver_sqlite_datetime.datetime(2025, 1, 1))

        def test_end_before_without_start_from_raises(self) -> None:
            with pytest.raises(ValueError, match="start_from and end_before must be provided together"):
                WorkflowRunArchiver(end_before=_workflow_run_archiver_sqlite_datetime.datetime(2025, 1, 1))

        def test_start_equals_end_raises(self) -> None:
            ts = _workflow_run_archiver_sqlite_datetime.datetime(2025, 1, 1)
            with pytest.raises(ValueError, match="start_from must be earlier than end_before"):
                WorkflowRunArchiver(start_from=ts, end_before=ts)

        def test_start_after_end_raises(self) -> None:
            with pytest.raises(ValueError, match="start_from must be earlier than end_before"):
                WorkflowRunArchiver(
                    start_from=_workflow_run_archiver_sqlite_datetime.datetime(2025, 6, 1),
                    end_before=_workflow_run_archiver_sqlite_datetime.datetime(2025, 1, 1),
                )

        def test_workers_zero_raises(self) -> None:
            with pytest.raises(ValueError, match="workers must be at least 1"):
                WorkflowRunArchiver(workers=0)

        def test_run_shard_index_without_total_raises(self) -> None:
            with pytest.raises(ValueError, match="run_shard_index and run_shard_total must be provided together"):
                WorkflowRunArchiver(run_shard_index=0)

        def test_run_shard_total_without_index_raises(self) -> None:
            with pytest.raises(ValueError, match="run_shard_index and run_shard_total must be provided together"):
                WorkflowRunArchiver(run_shard_total=4)

        def test_run_shard_total_above_supported_range_raises(self) -> None:
            with pytest.raises(ValueError, match="run_shard_total must be between 1 and 16"):
                WorkflowRunArchiver(run_shard_index=0, run_shard_total=17)

        def test_run_shard_index_must_be_less_than_total(self) -> None:
            with pytest.raises(ValueError, match="run_shard_index must be between 0 and run_shard_total - 1"):
                WorkflowRunArchiver(run_shard_index=4, run_shard_total=4)

        def test_valid_init_defaults(self) -> None:
            archiver = WorkflowRunArchiver(days=30, batch_size=50)
            assert archiver.days == 30
            assert archiver.batch_size == 50
            assert archiver.dry_run is False
            assert archiver.delete_after_archive is False
            assert archiver.start_from is None

        def test_valid_init_with_time_range(self) -> None:
            start = _workflow_run_archiver_sqlite_datetime.datetime(2025, 1, 1)
            end = _workflow_run_archiver_sqlite_datetime.datetime(2025, 6, 1)
            archiver = WorkflowRunArchiver(start_from=start, end_before=end, workers=2)
            assert archiver.start_from is not None
            assert archiver.end_before is not None
            assert archiver.workers == 2

        def test_delete_after_archive_is_not_supported_for_bundle_archive(self) -> None:
            with pytest.raises(ValueError, match="delete_after_archive is not supported by bundle archive"):
                WorkflowRunArchiver(delete_after_archive=True)

        def test_get_runs_batch_passes_shard_options(self) -> None:
            repo = MagicMock()
            empty_runs: list[WorkflowRun] = []
            repo.get_runs_batch_by_time_range.return_value = empty_runs
            archiver = WorkflowRunArchiver(
                tenant_prefixes=["0", "a"],
                run_shard_index=1,
                run_shard_total=4,
                workflow_run_repo=repo,
            )

            archiver._get_runs_batch(None)

            repo.get_runs_batch_by_time_range.assert_called_once()
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["tenant_prefixes"] == ["0", "a"]
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["run_shard_index"] == 1
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["run_shard_total"] == 4

        def test_get_runs_batch_prefers_planned_tenant_ids_over_prefix_filter(self) -> None:
            repo = MagicMock()
            empty_runs: list[WorkflowRun] = []
            repo.get_runs_batch_by_time_range.return_value = empty_runs
            archiver = WorkflowRunArchiver(
                tenant_ids=["0tenant"],
                tenant_prefixes=["0"],
                paid_tenant_ids=["0tenant"],
                workflow_run_repo=repo,
            )

            archiver._get_runs_batch(None)

            repo.get_runs_batch_by_time_range.assert_called_once()
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["tenant_ids"] == ["0tenant"]
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["tenant_prefixes"] is None

        def test_get_runs_batch_uses_current_tenant_scan_scope(self) -> None:
            repo = MagicMock()
            empty_runs: list[WorkflowRun] = []
            repo.get_runs_batch_by_time_range.return_value = empty_runs
            archiver = WorkflowRunArchiver(
                tenant_ids=["tenant-a", "tenant-b"],
                workflow_run_repo=repo,
            )

            archiver._get_runs_batch(None, tenant_scope=["tenant-b"])

            repo.get_runs_batch_by_time_range.assert_called_once()
            assert repo.get_runs_batch_by_time_range.call_args.kwargs["tenant_ids"] == ["tenant-b"]

        def test_get_runs_batch_retries_retryable_db_disconnect(self) -> None:
            repo = MagicMock()
            empty_runs: list[WorkflowRun] = []
            repo.get_runs_batch_by_time_range.side_effect = [_db_disconnect_error(), empty_runs]
            archiver = WorkflowRunArchiver(workflow_run_repo=repo)

            with patch("services.retention.workflow_run.db_retry.time.sleep") as sleep:
                runs = archiver._get_runs_batch(None)

            assert runs == []
            assert repo.get_runs_batch_by_time_range.call_count == 2
            sleep.assert_called_once_with(1.0)

        def test_get_runs_batch_does_not_retry_non_db_broken_pipe_error(self) -> None:
            repo = MagicMock()
            repo.get_runs_batch_by_time_range.side_effect = RuntimeError("broken pipe")
            archiver = WorkflowRunArchiver(workflow_run_repo=repo)

            with (
                patch("services.retention.workflow_run.db_retry.time.sleep") as sleep,
                pytest.raises(RuntimeError, match="broken pipe"),
            ):
                archiver._get_runs_batch(None)

            repo.get_runs_batch_by_time_range.assert_called_once()
            sleep.assert_not_called()

        def test_start_message_includes_shard(self) -> None:
            archiver = WorkflowRunArchiver(tenant_prefixes=["0"], run_shard_index=1, run_shard_total=4)

            message = archiver._build_start_message()

            assert "tenant_prefixes=0" in message
            assert "run_shard=1/4" in message

        def test_start_message_summarizes_large_planned_tenant_list(self) -> None:
            tenant_ids = [f"tenant-{index}" for index in range(11)]
            archiver = WorkflowRunArchiver(tenant_ids=tenant_ids, tenant_prefixes=["0"])

            message = archiver._build_start_message()

            assert "tenant_ids=11 planned tenants" in message
            assert "tenant-10" not in message

    class TestBuildArchiveBundle:
        def test_bundle_contains_manifest_and_all_table_objects(self) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run(str(uuid.uuid4()))
            run.tenant_id = str(uuid.uuid4())
            identity = archiver._build_bundle_identity([run])
            table_data = {"workflow_runs": [{"id": run.id, "tenant_id": run.tenant_id}]}

            table_stats, table_payloads, manifest_data = archiver._build_archive_payload(identity, [run], table_data)
            manifest = json.loads(manifest_data)

            assert manifest["schema_version"] == ARCHIVE_BUNDLE_SCHEMA_VERSION
            assert manifest["archive_format"] == ARCHIVE_BUNDLE_FORMAT
            assert manifest["object_prefix"] == identity.object_prefix
            assert set(table_payloads) == set(archiver.ARCHIVED_TABLES)
            assert {stat.table_name for stat in table_stats} == set(archiver.ARCHIVED_TABLES)
            assert pq.read_table(pa.BufferReader(table_payloads["workflow_runs"])).num_rows == 1

    class TestGenerateManifest:
        def test_manifest_structure(self) -> None:
            start = _workflow_run_archiver_sqlite_datetime.datetime(
                2025, 1, 1, tzinfo=_workflow_run_archiver_sqlite_datetime.UTC
            )
            end = _workflow_run_archiver_sqlite_datetime.datetime(
                2025, 4, 1, tzinfo=_workflow_run_archiver_sqlite_datetime.UTC
            )
            archiver = WorkflowRunArchiver(start_from=start, end_before=end, run_shard_index=1, run_shard_total=4)
            run = _run(str(uuid.uuid4()))
            run.tenant_id = str(uuid.uuid4())
            identity = archiver._build_bundle_identity([run])

            stats = [
                TableStats(
                    table_name="workflow_runs",
                    row_count=1,
                    checksum="abc123",
                    size_bytes=512,
                    object_key="workflow_runs.parquet",
                ),
                TableStats(
                    table_name="workflow_node_executions",
                    row_count=2,
                    checksum="def456",
                    size_bytes=1024,
                    object_key="workflow_node_executions.parquet",
                ),
            ]

            manifest = archiver._generate_manifest(identity, [run], stats)

            assert manifest["schema_version"] == ARCHIVE_BUNDLE_SCHEMA_VERSION
            assert manifest["archive_format"] == ARCHIVE_BUNDLE_FORMAT
            assert manifest["bundle_id"] == identity.bundle_id
            assert manifest["tenant_id"] == run.tenant_id
            assert manifest["workflow_run_count"] == 1
            assert manifest["workflow_node_execution_count"] == 2
            assert manifest["run_ids"] == [run.id]
            assert manifest["campaign_id"] == "2025-01-01T00:00:00Z_2025-04-01T00:00:00Z"
            assert manifest["archive_window_start"] == "2025-01-01T00:00:00Z"
            assert manifest["archive_window_end"] == "2025-04-01T00:00:00Z"
            assert manifest["run_shard"] == "01-of-04"
            assert "tables" in manifest
            assert manifest["tables"]["workflow_runs"]["row_count"] == 1
            assert manifest["tables"]["workflow_runs"]["checksum"] == "abc123"
            assert manifest["tables"]["workflow_node_executions"]["row_count"] == 2

    class TestFilterPaidTenants:
        def test_all_tenants_paid_in_community_edition(self) -> None:
            archiver = WorkflowRunArchiver(days=90)
            tenant_ids = {"t1", "t2", "t3"}

            with patch("services.retention.workflow_run.archive_paid_plan_workflow_run.dify_config") as cfg:
                cfg.DEPLOYMENT_EDITION = DeploymentEdition.COMMUNITY
                result = archiver._filter_paid_tenants(tenant_ids)

            assert result == tenant_ids

        def test_empty_tenants_returns_empty(self) -> None:
            archiver = WorkflowRunArchiver(days=90)

            with patch("services.retention.workflow_run.archive_paid_plan_workflow_run.dify_config") as cfg:
                cfg.DEPLOYMENT_EDITION = DeploymentEdition.CLOUD
                result = archiver._filter_paid_tenants(set())

            assert result == set()

        def test_only_paid_plans_returned(self) -> None:
            archiver = WorkflowRunArchiver(days=90)

            mock_bulk = {
                "t1": builders.plan_item("professional"),
                "t2": builders.plan_item("sandbox"),
                "t3": builders.plan_item("team"),
            }

            with (
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.dify_config") as cfg,
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.BillingService") as billing,
            ):
                cfg.DEPLOYMENT_EDITION = DeploymentEdition.CLOUD
                billing.get_plan_bulk_with_cache.return_value = mock_bulk
                result = archiver._filter_paid_tenants({"t1", "t2", "t3"})

            assert "t1" in result
            assert "t3" in result
            assert "t2" not in result

        def test_billing_api_failure_returns_empty(self) -> None:
            archiver = WorkflowRunArchiver(days=90)

            with (
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.dify_config") as cfg,
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.BillingService") as billing,
            ):
                cfg.DEPLOYMENT_EDITION = DeploymentEdition.CLOUD
                billing.get_plan_bulk_with_cache.side_effect = RuntimeError("API down")
                result = archiver._filter_paid_tenants({"t1"})

            assert result == set()

        def test_planned_paid_tenants_skip_billing_lookup(self) -> None:
            archiver = WorkflowRunArchiver(days=90, paid_tenant_ids=["t1", "t3"])

            with (
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.dify_config") as cfg,
                patch("services.retention.workflow_run.archive_paid_plan_workflow_run.BillingService") as billing,
            ):
                cfg.DEPLOYMENT_EDITION = DeploymentEdition.CLOUD
                result = archiver._filter_paid_tenants({"t1", "t2", "t3"})

            billing.get_plan_bulk_with_cache.assert_not_called()
            assert result == {"t1", "t3"}

    class TestDryRunArchive:
        @patch("services.retention.workflow_run.archive_paid_plan_workflow_run.get_archive_storage")
        def test_dry_run_does_not_call_storage(self, mock_get_storage: MagicMock, sqlite_engine: Engine) -> None:
            archiver = WorkflowRunArchiver(days=90, dry_run=True)

            with (
                patch(
                    "services.retention.workflow_run.archive_paid_plan_workflow_run.db",
                    SimpleNamespace(engine=sqlite_engine),
                ),
                patch.object(archiver, "_get_runs_batch", return_value=[]),
            ):
                summary = archiver.run()

            mock_get_storage.assert_not_called()
            assert isinstance(summary, ArchiveSummary)
            assert summary.runs_failed == 0

        def test_dry_run_estimates_table_and_object_sizes(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90, dry_run=True)
            run = _run()
            table_data = {
                "workflow_runs": [{"id": "run-1", "tenant_id": "tenant-1"}],
                "workflow_app_logs": [{"id": "log-1", "workflow_run_id": "run-1"}],
            }

            with patch.object(archiver, "_extract_bundle_data", return_value=table_data):
                result = archiver._archive_bundle(sqlite_session, None, [run])

            stats_by_table = {stat.table_name: stat for stat in result.tables}
            assert result.success is True
            assert result.object_size_bytes > 0
            assert stats_by_table["workflow_runs"].row_count == 1
            assert stats_by_table["workflow_runs"].size_bytes > 0
            assert stats_by_table["workflow_app_logs"].row_count == 1
            assert stats_by_table["workflow_app_logs"].size_bytes > 0
            assert stats_by_table["workflow_node_executions"].row_count == 0
            assert stats_by_table["workflow_node_executions"].size_bytes > 0

        def test_summary_merges_dry_run_estimates(self) -> None:
            summary = ArchiveSummary()
            result = ArchiveResult(
                bundle_id="bundle-1",
                tenant_id="tenant-1",
                object_prefix="prefix",
                run_count=1,
                success=True,
                object_size_bytes=128,
                tables=[
                    TableStats(table_name="workflow_runs", row_count=1, checksum="", size_bytes=64),
                    TableStats(table_name="workflow_app_logs", row_count=2, checksum="", size_bytes=32),
                ],
            )

            WorkflowRunArchiver._merge_result_stats(summary, result)

            assert summary.total_object_size_bytes == 128
            assert summary.table_stats["workflow_runs"].row_count == 1
            assert summary.table_stats["workflow_runs"].size_bytes == 64
            assert summary.table_stats["workflow_app_logs"].row_count == 2
            assert summary.table_stats["workflow_app_logs"].size_bytes == 32

    class TestArchiveDbRetry:
        def test_archive_bundle_groups_retries_with_fresh_session(
            self, sqlite_session_factory: sessionmaker[Session]
        ) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            session_maker = MagicMock(wraps=sqlite_session_factory)
            success = ArchiveResult(
                bundle_id=archiver._build_bundle_identity([run]).bundle_id,
                tenant_id=run.tenant_id,
                object_prefix=archiver._build_bundle_identity([run]).object_prefix,
                run_count=1,
                success=True,
            )

            with (
                patch.object(
                    archiver, "_archive_bundle", side_effect=[_db_disconnect_error(), success]
                ) as archive_bundle,
                patch("services.retention.workflow_run.db_retry.time.sleep") as sleep,
            ):
                results = archiver._archive_bundle_groups(session_maker, MagicMock(), [[run]])

            assert results == [success]
            assert archive_bundle.call_count == 2
            assert session_maker.call_count == 2
            sleep.assert_called_once_with(1.0)

        def test_archive_bundle_groups_returns_failed_result_after_retry_exhaustion(
            self, sqlite_session_factory: sessionmaker[Session]
        ) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            session_maker = MagicMock(wraps=sqlite_session_factory)

            with (
                patch.object(archiver, "_archive_bundle", side_effect=[_db_disconnect_error()] * 3) as archive_bundle,
                patch("services.retention.workflow_run.db_retry.time.sleep") as sleep,
            ):
                results = archiver._archive_bundle_groups(session_maker, MagicMock(), [[run]])

            assert len(results) == 1
            assert results[0].success is False
            assert "server closed the connection unexpectedly" in (results[0].error or "")
            assert archive_bundle.call_count == archiver.DB_RETRY_ATTEMPTS
            assert session_maker.call_count == archiver.DB_RETRY_ATTEMPTS
            assert sleep.call_count == archiver.DB_RETRY_ATTEMPTS - 1

        def test_archive_bundle_uses_safe_rollback_when_failure_rolls_back_badly(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90, dry_run=True)

            with (
                patch.object(sqlite_session, "rollback", side_effect=RuntimeError("rollback failed")) as rollback,
                patch.object(archiver, "_extract_bundle_data", side_effect=RuntimeError("extract failed")),
            ):
                result = archiver._archive_bundle(sqlite_session, None, [_run()])

            assert result.success is False
            assert result.error == "extract failed"
            rollback.assert_called_once()

    class TestArchiveRunIdempotency:
        def _index_payload(
            self, archiver: WorkflowRunArchiver, run_ids: list[str], run: WorkflowRun
        ) -> tuple[str, bytes]:
            identity = archiver._build_bundle_identity([run])
            index_key = archiver._get_index_object_key(identity)
            payload = json.dumps(
                {
                    "schema_version": ARCHIVE_BUNDLE_SCHEMA_VERSION,
                    "archive_format": ARCHIVE_BUNDLE_FORMAT,
                    "object_prefix": archiver._get_shard_object_prefix(identity),
                    "updated_at": "2025-03-15T00:00:00Z",
                    "manifest_keys": [],
                    "run_ids": run_ids,
                }
            ).encode()
            return index_key, payload

        def test_locked_bundle_is_skipped(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()

            with (
                patch.object(archiver, "_lock_runs_for_archive", return_value=[]),
            ):
                storage = MagicMock()
                storage.object_exists.return_value = False
                result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is True
            assert result.skipped is True
            assert result.error == "one or more runs locked or deleted by another archiver"

        def test_already_archived_bundle_is_skipped(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            storage = MagicMock()
            storage.object_exists.return_value = True

            with patch.object(archiver, "_sync_existing_bundle_index") as sync_existing_bundle_index:
                result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is True
            assert result.skipped is True
            assert result.error == "bundle already archived"
            sync_existing_bundle_index.assert_called_once()

        def test_existing_bundle_catalog_publication_failure_is_not_success(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            storage = MagicMock()
            storage.object_exists.return_value = True

            with (
                patch.object(sqlite_session, "rollback", wraps=sqlite_session.rollback) as rollback,
                patch.object(archiver, "_sync_existing_bundle_index", side_effect=RuntimeError("catalog unavailable")),
            ):
                result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is False
            assert result.error == "catalog unavailable"
            rollback.assert_called_once()

        def test_retry_repairs_index_after_catalog_commit_then_index_write_failure(
            self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            identity = archiver._build_bundle_identity([run])
            index_key = archiver._get_index_object_key(identity)
            manifest_key = archiver._get_manifest_object_key(identity)
            storage = FakeArchiveStorage()
            original_put_object = storage.put_object
            index_write_count = 0

            def put_object(key: str, data: bytes) -> str:
                nonlocal index_write_count
                if key == index_key:
                    index_write_count += 1
                    if index_write_count == 2:
                        raise RuntimeError("index write failed")
                return original_put_object(key, data)

            monkeypatch.setattr(storage, "put_object", MagicMock(side_effect=put_object))
            table_data = {"workflow_runs": [{"id": run.id, "tenant_id": run.tenant_id}]}

            with (
                patch.object(archiver, "_lock_runs_for_archive", return_value=[run]),
                patch.object(archiver, "_extract_bundle_data", return_value=table_data),
            ):
                first_result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert first_result.success is False
            assert first_result.error == "index write failed"
            assert manifest_key in storage.objects
            assert json.loads(storage.objects[index_key])["run_ids"] == []

            list_objects = MagicMock(wraps=storage.list_objects)
            monkeypatch.setattr(storage, "list_objects", list_objects)
            retry_result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert retry_result.success is True
            assert retry_result.skipped is True
            assert json.loads(storage.objects[index_key])["manifest_keys"] == [manifest_key]
            assert json.loads(storage.objects[index_key])["run_ids"] == [run.id]
            list_objects.assert_not_called()

        def test_existing_manifest_with_missing_index_fails_without_partial_rebuild(
            self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            identity = archiver._build_bundle_identity([run])
            _, _, manifest_data = archiver._build_archive_payload(
                identity,
                [run],
                {"workflow_runs": [{"id": run.id, "tenant_id": run.tenant_id}]},
            )
            manifest_key = archiver._get_manifest_object_key(identity)
            index_key = archiver._get_index_object_key(identity)
            storage = FakeArchiveStorage({manifest_key: manifest_data})
            list_objects = MagicMock(wraps=storage.list_objects)
            monkeypatch.setattr(storage, "list_objects", list_objects)

            result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is False
            assert "archive shard index missing" in (result.error or "")
            assert index_key not in storage.objects
            list_objects.assert_not_called()

        def test_successful_bundle_persists_archive_index(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run(str(uuid.uuid4()))
            run.tenant_id = str(uuid.uuid4())
            storage = MagicMock()
            storage.object_exists.return_value = False
            table_data = {
                "workflow_runs": [{"id": run.id, "tenant_id": run.tenant_id}],
                "workflow_node_executions": [{"id": str(uuid.uuid4()), "workflow_run_id": run.id}],
            }

            with (
                patch.object(archiver, "_lock_runs_for_archive", return_value=[run]),
                patch.object(archiver, "_extract_bundle_data", return_value=table_data),
            ):
                result = archiver._archive_bundle(sqlite_session, storage, [run])

            archived_bundle = sqlite_session.scalar(
                select(WorkflowRunArchiveBundle).where(WorkflowRunArchiveBundle.tenant_id == run.tenant_id)
            )
            assert result.success is True
            assert isinstance(archived_bundle, WorkflowRunArchiveBundle)
            assert archived_bundle.tenant_id == run.tenant_id
            assert archived_bundle.year == 2025
            assert archived_bundle.month == 3
            assert archived_bundle.workflow_run_count == 1
            assert archived_bundle.row_count == 2

        def test_new_bundle_catalog_commit_failure_is_not_success(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run(str(uuid.uuid4()))
            run.tenant_id = str(uuid.uuid4())
            storage = MagicMock()
            storage.object_exists.return_value = False
            empty_keys: list[str] = []
            storage.list_objects.return_value = empty_keys
            table_data = {"workflow_runs": [{"id": run.id, "tenant_id": run.tenant_id}]}

            with (
                patch.object(sqlite_session, "commit", side_effect=RuntimeError("catalog commit failed")),
                patch.object(sqlite_session, "rollback", wraps=sqlite_session.rollback) as rollback,
                patch.object(archiver, "_lock_runs_for_archive", return_value=[run]),
                patch.object(archiver, "_extract_bundle_data", return_value=table_data),
            ):
                result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is False
            assert result.error == "catalog commit failed"
            rollback.assert_called_once()

        def test_index_skips_all_already_archived_runs(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            run = _run()
            index_key, index_payload = self._index_payload(archiver, ["run-1"], run)
            storage = FakeArchiveStorage({index_key: index_payload})

            result = archiver._archive_bundle(sqlite_session, storage, [run])

            assert result.success is True
            assert result.skipped is True
            assert result.run_count == 0
            assert result.skipped_run_count == 1
            assert result.error == "all runs already archived in shard index"

        def test_index_filters_duplicate_runs_before_archive(self, sqlite_session: Session) -> None:
            archiver = WorkflowRunArchiver(days=90)
            archived_run = _run()
            new_run = _run("run-2")
            new_run.created_at = _workflow_run_archiver_sqlite_datetime.datetime(2025, 3, 15, 11, 0, 0)
            index_key, index_payload = self._index_payload(archiver, ["run-1"], archived_run)
            storage = FakeArchiveStorage({index_key: index_payload})

            with (
                patch.object(archiver, "_lock_runs_for_archive", return_value=[new_run]) as lock_runs,
                patch.object(archiver, "_extract_bundle_data", return_value={"workflow_runs": [{"id": "run-2"}]}),
            ):
                result = archiver._archive_bundle(sqlite_session, storage, [archived_run, new_run])

            assert result.success is True
            assert result.skipped is False
            assert result.run_count == 1
            assert result.skipped_run_count == 1
            lock_runs.assert_called_once_with(ANY, ["run-2"])
            manifest_keys = [key for key in storage.objects if key.endswith("/manifest.json")]
            assert len(manifest_keys) == 1


"""
Unit tests for workflow run archiving functionality.

This module contains tests for:
- Archive service
- Rollback service
"""


class TestArchiveWorkflowRunLogsCases:
    class TestWorkflowRunArchiver:
        """Tests for the WorkflowRunArchiver class."""

        def test_archiver_initialization(self, config_overrides: Callable[..., None]) -> None:
            """Test archiver can be initialized with various options."""
            from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver

            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

            archiver = WorkflowRunArchiver(
                days=90,
                batch_size=100,
                tenant_ids=["test-tenant"],
                limit=50,
                dry_run=True,
            )

            assert archiver.days == 90
            assert archiver.batch_size == 100
            assert archiver.tenant_ids == ["test-tenant"]
            assert archiver.limit == 50
            assert archiver.dry_run is True

        def test_get_bundle_manifest_key(self) -> None:
            """Test V2 bundle manifest key generation."""
            from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver

            archiver = WorkflowRunArchiver(run_shard_index=1, run_shard_total=4)

            mock_run = MagicMock()
            mock_run.tenant_id = "9enant-123"
            mock_run.id = "run-456"
            mock_run.created_at = _archive_workflow_run_logs_datetime(2024, 1, 15, 12, 0, 0)

            identity = archiver._build_bundle_identity([mock_run])
            key = archiver._get_manifest_object_key(identity)

            assert key.endswith("/manifest.json")
            assert "workflow-runs/v2/tenant_prefix=9/tenant_id=9enant-123/year=2024/month=01" in key
            assert "/shard=01-of-04/" in key
