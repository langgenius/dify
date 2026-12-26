"""Cleanup expired workflow run logs for free-plan tenants.

The cleanup service owns billing eligibility decisions while repositories own database-efficient batch selection and
deletion. Free-plan cleanup intentionally scans lightweight workflow run references first, then re-queries the same
candidate cursor slice with eligible tenant IDs so paid tenants are skipped without hydrating full WorkflowRun models.
"""

import datetime
import logging
import random
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TypedDict

import click
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from enums import CloudPlan, DeploymentEdition
from extensions.ext_database import db
from graphon.enums import WorkflowType
from repositories.api_workflow_run_repository import (
    RunsWithRelatedCountsDict,
    WorkflowRunCleanupRef,
)
from repositories.sqlalchemy_workflow_trigger_log_repository import SQLAlchemyWorkflowTriggerLogRepository
from services.billing_client.billing import SubscriptionPlanItem
from services.billing_service import BillingService
from services.external_agents.retention import ExternalDeletionKind

logger = logging.getLogger(__name__)


if TYPE_CHECKING:
    from opentelemetry.metrics import Counter, Histogram


class RelatedCountsDict(TypedDict):
    node_executions: int
    offloads: int
    app_logs: int
    trigger_logs: int
    pauses: int
    pause_reasons: int


@dataclass(frozen=True)
class WorkflowRunCleanupBatchMetrics:
    batch_rows: int
    targeted_runs: int
    skipped_runs: int
    deleted_runs: int
    related_counts: RelatedCountsDict | None
    related_action: str | None
    batch_duration_seconds: float


@dataclass(frozen=True)
class WorkflowRunCleanupCompletionMetrics:
    status: str
    job_duration_seconds: float


class WorkflowRunCleanupMetrics:
    """
    Records low-cardinality OpenTelemetry metrics for workflow run cleanup jobs.

    Metrics are emitted with stable labels only (dry_run/window_mode/task_label/status)
    to keep dashboard and alert cardinality predictable in production clusters.
    """

    _job_runs_total: "Counter | None"
    _batches_total: "Counter | None"
    _runs_scanned_total: "Counter | None"
    _runs_targeted_total: "Counter | None"
    _runs_deleted_total: "Counter | None"
    _runs_skipped_total: "Counter | None"
    _related_records_total: "Counter | None"
    _job_duration_seconds: "Histogram | None"
    _batch_duration_seconds: "Histogram | None"
    _base_attributes: dict[str, str]

    def __init__(self, *, dry_run: bool, has_window: bool, task_label: str) -> None:
        self._job_runs_total = None
        self._batches_total = None
        self._runs_scanned_total = None
        self._runs_targeted_total = None
        self._runs_deleted_total = None
        self._runs_skipped_total = None
        self._related_records_total = None
        self._job_duration_seconds = None
        self._batch_duration_seconds = None
        self._base_attributes = {
            "job_name": "workflow_run_cleanup",
            "dry_run": str(dry_run).lower(),
            "window_mode": "between" if has_window else "before_cutoff",
            "task_label": task_label,
        }
        self._init_instruments()

    def _init_instruments(self) -> None:
        if not dify_config.ENABLE_OTEL:
            return

        try:
            from opentelemetry.metrics import get_meter

            meter = get_meter("workflow_run_cleanup", version=dify_config.project.version)
            self._job_runs_total = meter.create_counter(
                "workflow_run_cleanup_jobs_total",
                description="Total number of workflow run cleanup jobs by status.",
                unit="{job}",
            )
            self._batches_total = meter.create_counter(
                "workflow_run_cleanup_batches_total",
                description="Total number of processed cleanup batches.",
                unit="{batch}",
            )
            self._runs_scanned_total = meter.create_counter(
                "workflow_run_cleanup_scanned_runs_total",
                description="Total workflow runs scanned by cleanup jobs.",
                unit="{run}",
            )
            self._runs_targeted_total = meter.create_counter(
                "workflow_run_cleanup_targeted_runs_total",
                description="Total workflow runs targeted by cleanup policy.",
                unit="{run}",
            )
            self._runs_deleted_total = meter.create_counter(
                "workflow_run_cleanup_deleted_runs_total",
                description="Total workflow runs deleted by cleanup jobs.",
                unit="{run}",
            )
            self._runs_skipped_total = meter.create_counter(
                "workflow_run_cleanup_skipped_runs_total",
                description="Total workflow runs skipped because tenant is paid/unknown.",
                unit="{run}",
            )
            self._related_records_total = meter.create_counter(
                "workflow_run_cleanup_related_records_total",
                description="Total related records processed by cleanup jobs.",
                unit="{record}",
            )
            self._job_duration_seconds = meter.create_histogram(
                "workflow_run_cleanup_job_duration_seconds",
                description="Duration of workflow run cleanup jobs in seconds.",
                unit="s",
            )
            self._batch_duration_seconds = meter.create_histogram(
                "workflow_run_cleanup_batch_duration_seconds",
                description="Duration of workflow run cleanup batch processing in seconds.",
                unit="s",
            )
        except Exception:
            logger.exception("workflow_run_cleanup_metrics: failed to initialize instruments")

    def _attrs(self, **extra: str) -> dict[str, str]:
        return {**self._base_attributes, **extra}

    @staticmethod
    def _add(counter: "Counter | None", value: int, attributes: dict[str, str]) -> None:
        if not counter or value <= 0:
            return
        try:
            counter.add(value, attributes)
        except Exception:
            logger.exception("workflow_run_cleanup_metrics: failed to add counter value")

    @staticmethod
    def _record(histogram: "Histogram | None", value: float, attributes: dict[str, str]) -> None:
        if not histogram:
            return
        try:
            histogram.record(value, attributes)
        except Exception:
            logger.exception("workflow_run_cleanup_metrics: failed to record histogram value")

    def record_batch(self, metrics: WorkflowRunCleanupBatchMetrics) -> None:
        attributes = self._attrs()
        self._add(self._batches_total, 1, attributes)
        self._add(self._runs_scanned_total, metrics.batch_rows, attributes)
        self._add(self._runs_targeted_total, metrics.targeted_runs, attributes)
        self._add(self._runs_skipped_total, metrics.skipped_runs, attributes)
        self._add(self._runs_deleted_total, metrics.deleted_runs, attributes)
        self._record(self._batch_duration_seconds, metrics.batch_duration_seconds, attributes)

        if not metrics.related_counts or not metrics.related_action:
            return

        related_counts = metrics.related_counts
        for record_type, count in (
            ("node_executions", related_counts["node_executions"]),
            ("offloads", related_counts["offloads"]),
            ("app_logs", related_counts["app_logs"]),
            ("trigger_logs", related_counts["trigger_logs"]),
            ("pauses", related_counts["pauses"]),
            ("pause_reasons", related_counts["pause_reasons"]),
        ):
            self._add(
                self._related_records_total,
                count,
                self._attrs(action=metrics.related_action, record_type=record_type),
            )

    def record_completion(self, metrics: WorkflowRunCleanupCompletionMetrics) -> None:
        attributes = self._attrs(status=metrics.status)
        self._add(self._job_runs_total, 1, attributes)
        self._record(self._job_duration_seconds, metrics.job_duration_seconds, attributes)


class WorkflowRunCleanupMetricsRecorder(Protocol):
    """
    Metrics operations required by WorkflowRunCleanup.

    WorkflowRunCleanupMetrics structurally satisfies this protocol. Tests may supply a lightweight fake
    recording the emitted batch and completion metrics.
    """

    def record_batch(self, metrics: WorkflowRunCleanupBatchMetrics) -> None:
        """Record one processed batch."""
        ...

    def record_completion(self, metrics: WorkflowRunCleanupCompletionMetrics) -> None:
        """Record the terminal job outcome."""
        ...


class WorkflowRunCleanupRepository(Protocol):
    """
    Repository operations required by WorkflowRunCleanup.

    APIWorkflowRunRepository structurally satisfies this protocol. Tests may supply a lightweight fake
    implementing only these cleanup-facing methods.
    """

    def get_cleanup_refs_batch_by_time_range(
        self,
        start_from: datetime.datetime | None,
        end_before: datetime.datetime,
        last_seen: tuple[datetime.datetime, str] | None,
        batch_size: int,
        run_types: Sequence[WorkflowType] | None = None,
        tenant_ids: Sequence[str] | None = None,
        workflow_ids: Sequence[str] | None = None,
        upper_bound: tuple[datetime.datetime, str] | None = None,
    ) -> Sequence[WorkflowRunCleanupRef]:
        """
        Return lightweight ended workflow run refs in the time window for one cleanup batch.

        Preconditions: batch_size is positive; start_from/end_before and last_seen/upper_bound, when supplied,
        bound a consistent window and cursor.
        Postconditions: the returned refs are ordered and bounded by batch_size.
        """
        ...

    def delete_runs_with_related_by_ids(
        self,
        run_ids: Sequence[str],
        delete_node_executions: Callable[[Session, Sequence[str]], tuple[int, int]] | None = None,
        delete_trigger_logs: Callable[[Session, Sequence[str]], int] | None = None,
    ) -> RunsWithRelatedCountsDict:
        """
        Delete the given workflow runs and their related records.

        Preconditions: run_ids contains existing workflow run identifiers selected for cleanup.
        Postconditions: returned counts summarize the deleted runs and related records.
        """
        ...

    def count_runs_with_related_by_ids(
        self,
        run_ids: Sequence[str],
        count_node_executions: Callable[[Session, Sequence[str]], tuple[int, int]] | None = None,
        count_trigger_logs: Callable[[Session, Sequence[str]], int] | None = None,
    ) -> RunsWithRelatedCountsDict:
        """
        Count the given workflow runs and their related records without deleting data.

        Preconditions: run_ids contains existing workflow run identifiers selected for cleanup.
        Postconditions: returned counts summarize the runs and related records.
        """
        ...


class WorkflowRunCleanupTriggerLogRepository(Protocol):
    """
    Trigger log cleanup operations required by WorkflowRunCleanup.

    SQLAlchemyWorkflowTriggerLogRepository structurally satisfies this protocol. Tests may supply a
    lightweight fake implementing only these cleanup-facing methods.
    """

    def delete_by_run_ids(self, run_ids: Sequence[str]) -> int:
        """
        Delete trigger logs for the given workflow run identifiers.

        Postconditions: returns the number of deleted trigger log rows.
        """
        ...

    def count_by_run_ids(self, run_ids: Sequence[str]) -> int:
        """
        Count trigger logs for the given workflow run identifiers.

        Postconditions: returns the number of matching trigger log rows.
        """
        ...


class WorkflowRunCleanupNodeExecutionRepository(Protocol):
    """
    Node execution cleanup operations required by WorkflowRunCleanup.

    The API workflow node execution repository structurally satisfies this protocol. Tests may
    supply a lightweight fake implementing only these cleanup-facing methods.
    """

    def count_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Count node executions and offloads for the given workflow run identifiers.

        Postconditions: returns (node_execution_count, offload_count).
        """
        ...

    def delete_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        """
        Delete node executions and offloads for the given workflow run identifiers.

        Postconditions: returns (deleted_node_execution_count, deleted_offload_count).
        """
        ...


def _create_node_execution_repository(session: Session) -> WorkflowRunCleanupNodeExecutionRepository:
    """
    Build the default API workflow node execution repository for cleanup operations.

    Preconditions: session is bound to a SQLAlchemy engine.
    Postconditions: returns a repository whose session maker is bound to the same engine.
    """
    from repositories.workflow.factory import WorkflowRepositoryFactory

    return WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
        session_maker=sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    )


class WorkflowRunCleanupBillingService(Protocol):
    """
    Billing operations required by WorkflowRunCleanup.

    BillingService structurally satisfies this protocol. Tests may supply a lightweight fake
    implementing only these cleanup-facing methods.
    """

    def get_expired_subscription_cleanup_whitelist(self) -> Sequence[str]:
        """
        Return tenant identifiers whose expired subscriptions are excluded from cleanup.

        Postconditions: returns the tenant identifiers from the billing cleanup whitelist.
        Failure behavior: exceptions propagate to the caller, which treats them as an empty whitelist.
        """
        ...

    def get_plan_bulk_with_cache(self, tenant_ids: Sequence[str]) -> dict[str, SubscriptionPlanItem]:
        """
        Return subscription plans for the given tenants.

        Postconditions: maps tenant identifiers to their subscription plans; tenants without billing
        information are omitted from the mapping.
        """
        ...


class WorkflowRunCleanup:
    """
    Coordinates free-plan workflow run retention cleanup.

    The cleanup cursor advances by candidate refs, not target refs. This keeps pagination stable
    when billing filters out paid or unknown tenants before the repository performs the target lookup.
    """

    def __init__(
        self,
        days: int,
        batch_size: int,
        start_from: datetime.datetime | None = None,
        end_before: datetime.datetime | None = None,
        workflow_run_repo: WorkflowRunCleanupRepository | None = None,
        dry_run: bool = False,
        task_label: str = "custom",
        free_tenant_filter: Callable[[Iterable[str]], set[str]] | None = None,
        cleanup_whitelist: Callable[[], set[str]] | None = None,
        billing_service: WorkflowRunCleanupBillingService | None = None,
        trigger_log_repo_factory: Callable[[Session], WorkflowRunCleanupTriggerLogRepository] | None = None,
        node_execution_repo_factory: Callable[[Session], WorkflowRunCleanupNodeExecutionRepository] | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        metrics_recorder: WorkflowRunCleanupMetricsRecorder | None = None,
    ):
        """
        Configure a cleanup run.

        Preconditions: batch_size is positive; start_from and end_before are both set or both omitted,
        with end_before greater than start_from when both are present. free_tenant_filter overrides tenant
        eligibility, cleanup_whitelist overrides the whitelist source when supplied, billing_service
        overrides the billing service used for cloud-edition eligibility decisions, trigger_log_repo_factory
        and node_execution_repo_factory override the related-record repositories, sleep overrides
        the wait function used between batches, and metrics_recorder overrides the metrics recorder.
        Postconditions: the instance is bound to workflow_run_repo (or a default repository),
        billing_service (or BillingService), the injected or default related-record repository factories,
        sleep (or time.sleep), and the injected or default metrics recorder, with an unpopulated
        whitelist cache.
        """
        if (start_from is None) ^ (end_before is None):
            raise ValueError("start_from and end_before must be both set or both omitted.")

        computed_cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        self.window_start = start_from
        self.window_end = end_before or computed_cutoff

        if self.window_start and self.window_end <= self.window_start:
            raise ValueError("end_before must be greater than start_from.")

        if batch_size <= 0:
            raise ValueError("batch_size must be greater than 0.")

        self.batch_size = batch_size
        self._free_tenant_filter = free_tenant_filter
        self._cleanup_whitelist_loader = cleanup_whitelist
        self._cleanup_whitelist: set[str] | None = None
        self._billing_service: WorkflowRunCleanupBillingService = (
            billing_service if billing_service is not None else BillingService
        )
        self._trigger_log_repo_factory: Callable[[Session], WorkflowRunCleanupTriggerLogRepository] = (
            trigger_log_repo_factory
            if trigger_log_repo_factory is not None
            else lambda session: SQLAlchemyWorkflowTriggerLogRepository(session)
        )
        self._node_execution_repo_factory: Callable[[Session], WorkflowRunCleanupNodeExecutionRepository] = (
            node_execution_repo_factory
            if node_execution_repo_factory is not None
            else _create_node_execution_repository
        )
        self._sleep: Callable[[float], None] = sleep
        self.dry_run = dry_run
        self._metrics: WorkflowRunCleanupMetricsRecorder = (
            metrics_recorder
            if metrics_recorder is not None
            else WorkflowRunCleanupMetrics(
                dry_run=dry_run,
                has_window=bool(start_from),
                task_label=task_label,
            )
        )
        self.free_plan_grace_period_days = dify_config.SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD
        self.workflow_run_repo: WorkflowRunCleanupRepository
        if workflow_run_repo:
            self.workflow_run_repo = workflow_run_repo
        else:
            # Lazy import to avoid circular dependencies during module import
            from repositories.workflow.factory import WorkflowRepositoryFactory

            session_maker = sessionmaker(bind=db.engine, expire_on_commit=False)
            self.workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker)

    def run(self) -> None:
        click.echo(
            click.style(
                f"{'Inspecting' if self.dry_run else 'Cleaning'} workflow runs "
                f"{'between ' + self.window_start.isoformat() + ' and ' if self.window_start else 'before '}"
                f"{self.window_end.isoformat()} (batch={self.batch_size})",
                fg="white",
            )
        )
        if self.dry_run:
            click.echo(click.style("Dry run mode enabled. No data will be deleted.", fg="yellow"))

        total_runs_deleted = 0
        total_runs_targeted = 0
        related_totals: RelatedCountsDict | None = self._empty_related_counts() if self.dry_run else None
        batch_index = 0
        last_seen: tuple[datetime.datetime, str] | None = None
        status = "success"
        run_start = time.monotonic()
        max_batch_interval_ms = dify_config.SANDBOX_EXPIRED_RECORDS_CLEAN_BATCH_MAX_INTERVAL

        try:
            while True:
                batch_start = time.monotonic()

                fetch_start = time.monotonic()
                candidate_last_seen = last_seen
                candidate_refs = self.workflow_run_repo.get_cleanup_refs_batch_by_time_range(
                    start_from=self.window_start,
                    end_before=self.window_end,
                    last_seen=candidate_last_seen,
                    batch_size=self.batch_size,
                )
                if not candidate_refs:
                    logger.info("workflow_run_cleanup (batch #%s): no more rows to process", batch_index + 1)
                    break

                batch_index += 1
                candidate_high_water = self._cursor_from_ref(candidate_refs[-1])
                last_seen = candidate_high_water
                logger.info(
                    "workflow_run_cleanup (batch #%s): fetched %s candidate refs in %sms",
                    batch_index,
                    len(candidate_refs),
                    int((time.monotonic() - fetch_start) * 1000),
                )

                tenant_ids = {ref.tenant_id for ref in candidate_refs}

                filter_start = time.monotonic()
                free_tenants = self._filter_free_tenants(tenant_ids)
                logger.info(
                    "workflow_run_cleanup (batch #%s): filtered %s free tenants from %s tenants in %sms",
                    batch_index,
                    len(free_tenants),
                    len(tenant_ids),
                    int((time.monotonic() - filter_start) * 1000),
                )

                target_refs: Sequence[WorkflowRunCleanupRef] = []
                if free_tenants:
                    target_fetch_start = time.monotonic()
                    target_refs = self.workflow_run_repo.get_cleanup_refs_batch_by_time_range(
                        start_from=self.window_start,
                        end_before=self.window_end,
                        last_seen=candidate_last_seen,
                        batch_size=self.batch_size,
                        tenant_ids=sorted(free_tenants),
                        upper_bound=candidate_high_water,
                    )
                    logger.info(
                        "workflow_run_cleanup (batch #%s): fetched %s target refs in %sms",
                        batch_index,
                        len(target_refs),
                        int((time.monotonic() - target_fetch_start) * 1000),
                    )

                target_run_ids = [ref.id for ref in target_refs]
                paid_or_skipped = max(len(candidate_refs) - len(target_run_ids), 0)

                if not target_run_ids:
                    skipped_message = (
                        f"[batch #{batch_index}] skipped (no sandbox runs in batch, {paid_or_skipped} paid/unknown)"
                    )
                    click.echo(
                        click.style(
                            skipped_message,
                            fg="yellow",
                        )
                    )
                    self._metrics.record_batch(
                        WorkflowRunCleanupBatchMetrics(
                            batch_rows=len(candidate_refs),
                            targeted_runs=0,
                            skipped_runs=paid_or_skipped,
                            deleted_runs=0,
                            related_counts=None,
                            related_action=None,
                            batch_duration_seconds=time.monotonic() - batch_start,
                        )
                    )
                    continue

                total_runs_targeted += len(target_run_ids)

                if self.dry_run:
                    count_start = time.monotonic()
                    batch_counts = self.workflow_run_repo.count_runs_with_related_by_ids(
                        target_run_ids,
                        count_node_executions=self._count_node_executions_by_run_ids,
                        count_trigger_logs=self._count_trigger_logs,
                    )
                    logger.info(
                        "workflow_run_cleanup (batch #%s, dry_run): counted related records in %sms",
                        batch_index,
                        int((time.monotonic() - count_start) * 1000),
                    )
                    if related_totals is not None:
                        self._accumulate_related_counts(related_totals, batch_counts)
                    sample_ids = ", ".join(target_run_ids[:5])
                    click.echo(
                        click.style(
                            f"[batch #{batch_index}] would delete {len(target_run_ids)} runs "
                            f"(sample ids: {sample_ids}) and skip {paid_or_skipped} paid/unknown",
                            fg="yellow",
                        )
                    )
                    logger.info(
                        "workflow_run_cleanup (batch #%s, dry_run): batch total %sms",
                        batch_index,
                        int((time.monotonic() - batch_start) * 1000),
                    )
                    self._metrics.record_batch(
                        WorkflowRunCleanupBatchMetrics(
                            batch_rows=len(candidate_refs),
                            targeted_runs=len(target_run_ids),
                            skipped_runs=paid_or_skipped,
                            deleted_runs=0,
                            related_counts=RelatedCountsDict(
                                node_executions=batch_counts["node_executions"],
                                offloads=batch_counts["offloads"],
                                app_logs=batch_counts["app_logs"],
                                trigger_logs=batch_counts["trigger_logs"],
                                pauses=batch_counts["pauses"],
                                pause_reasons=batch_counts["pause_reasons"],
                            ),
                            related_action="would_delete",
                            batch_duration_seconds=time.monotonic() - batch_start,
                        )
                    )
                    continue

                try:
                    from extensions.application_services.external_agent_lifecycle import fence_external_parent

                    for target_ref in target_refs:
                        fence_external_parent(target_ref.tenant_id, ExternalDeletionKind.WORKFLOW_RUN, target_ref.id)
                    delete_start = time.monotonic()
                    counts = self.workflow_run_repo.delete_runs_with_related_by_ids(
                        target_run_ids,
                        delete_node_executions=self._delete_node_executions_by_run_ids,
                        delete_trigger_logs=self._delete_trigger_logs,
                    )
                    delete_ms = int((time.monotonic() - delete_start) * 1000)
                except Exception:
                    logger.exception("Failed to delete workflow runs batch ending at %s", candidate_high_water[0])
                    raise

                total_runs_deleted += counts["runs"]
                click.echo(
                    click.style(
                        f"[batch #{batch_index}] deleted runs: {counts['runs']} "
                        f"(nodes {counts['node_executions']}, offloads {counts['offloads']}, "
                        f"app_logs {counts['app_logs']}, trigger_logs {counts['trigger_logs']}, "
                        f"pauses {counts['pauses']}, pause_reasons {counts['pause_reasons']}); "
                        f"skipped {paid_or_skipped} paid/unknown",
                        fg="green",
                    )
                )
                logger.info(
                    "workflow_run_cleanup (batch #%s): delete %sms, batch total %sms",
                    batch_index,
                    delete_ms,
                    int((time.monotonic() - batch_start) * 1000),
                )
                self._metrics.record_batch(
                    WorkflowRunCleanupBatchMetrics(
                        batch_rows=len(candidate_refs),
                        targeted_runs=len(target_run_ids),
                        skipped_runs=paid_or_skipped,
                        deleted_runs=counts["runs"],
                        related_counts=RelatedCountsDict(
                            node_executions=counts["node_executions"],
                            offloads=counts["offloads"],
                            app_logs=counts["app_logs"],
                            trigger_logs=counts["trigger_logs"],
                            pauses=counts["pauses"],
                            pause_reasons=counts["pause_reasons"],
                        ),
                        related_action="deleted",
                        batch_duration_seconds=time.monotonic() - batch_start,
                    )
                )

                # Random sleep between batches to avoid overwhelming the database
                sleep_ms = random.uniform(0, max_batch_interval_ms)  # noqa: S311
                logger.info("workflow_run_cleanup (batch #%s): sleeping for %.2fms", batch_index, sleep_ms)
                self._sleep(sleep_ms / 1000)

            if self.dry_run:
                if self.window_start:
                    summary_message = (
                        f"Dry run complete. Would delete {total_runs_targeted} workflow runs "
                        f"between {self.window_start.isoformat()} and {self.window_end.isoformat()}"
                    )
                else:
                    summary_message = (
                        f"Dry run complete. Would delete {total_runs_targeted} workflow runs "
                        f"before {self.window_end.isoformat()}"
                    )
                if related_totals is not None:
                    summary_message = (
                        f"{summary_message}; related records: {self._format_related_counts(related_totals)}"
                    )
                summary_color = "yellow"
            else:
                if self.window_start:
                    summary_message = (
                        f"Cleanup complete. Deleted {total_runs_deleted} workflow runs "
                        f"between {self.window_start.isoformat()} and {self.window_end.isoformat()}"
                    )
                else:
                    summary_message = (
                        f"Cleanup complete. Deleted {total_runs_deleted} workflow runs "
                        f"before {self.window_end.isoformat()}"
                    )
                summary_color = "white"

            click.echo(click.style(summary_message, fg=summary_color))
        except Exception:
            status = "failed"
            raise
        finally:
            self._metrics.record_completion(
                WorkflowRunCleanupCompletionMetrics(
                    status=status,
                    job_duration_seconds=time.monotonic() - run_start,
                )
            )

    def _filter_free_tenants(self, tenant_ids: Iterable[str]) -> set[str]:
        if self._free_tenant_filter is not None:
            return self._free_tenant_filter(tenant_ids)

        tenant_id_list = sorted(set(tenant_ids))

        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
            return set(tenant_id_list)

        if not tenant_id_list:
            return set()

        cleanup_whitelist = self._get_cleanup_whitelist()

        try:
            bulk_info = self._billing_service.get_plan_bulk_with_cache(tenant_id_list)
        except Exception:
            bulk_info = {}
            logger.exception("Failed to fetch billing plans in bulk for tenants: %s", tenant_id_list)

        eligible_free_tenants: set[str] = set()
        for tenant_id in tenant_id_list:
            if tenant_id in cleanup_whitelist:
                continue

            info = bulk_info.get(tenant_id)
            if info is None:
                logger.warning("Missing billing info for tenant %s in bulk resp; treating as non-free", tenant_id)
                continue

            if info.plan != CloudPlan.SANDBOX:
                continue

            if self._is_within_grace_period(tenant_id, info):
                continue

            eligible_free_tenants.add(tenant_id)

        return eligible_free_tenants

    def _expiration_datetime(self, tenant_id: str, expiration_value: int) -> datetime.datetime | None:
        if expiration_value < 0:
            return None

        try:
            return datetime.datetime.fromtimestamp(expiration_value, datetime.UTC)
        except (OverflowError, OSError, ValueError):
            logger.exception("Failed to parse expiration timestamp for tenant %s", tenant_id)
            return None

    def _is_within_grace_period(self, tenant_id: str, info: SubscriptionPlanItem) -> bool:
        if self.free_plan_grace_period_days <= 0:
            return False

        expiration_at = self._expiration_datetime(tenant_id, info.expiration_date)
        if expiration_at is None:
            return False

        grace_deadline = expiration_at + datetime.timedelta(days=self.free_plan_grace_period_days)
        return datetime.datetime.now(datetime.UTC) < grace_deadline

    def _get_cleanup_whitelist(self) -> set[str]:
        """
        Return the cleanup whitelist, resolving and caching it on first use.

        Preconditions: none beyond a constructed instance.
        Postconditions: after a return the whitelist cache holds a set; billing service failures yield an
        empty set.
        """
        if self._cleanup_whitelist is not None:
            return self._cleanup_whitelist

        if self._cleanup_whitelist_loader is not None:
            self._cleanup_whitelist = set(self._cleanup_whitelist_loader())
            return self._cleanup_whitelist

        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
            self._cleanup_whitelist = set()
            return self._cleanup_whitelist

        try:
            whitelist_ids = self._billing_service.get_expired_subscription_cleanup_whitelist()
        except Exception:
            logger.exception("Failed to fetch cleanup whitelist from billing service")
            whitelist_ids = []

        self._cleanup_whitelist = set(whitelist_ids)
        return self._cleanup_whitelist

    def _delete_trigger_logs(self, session: Session, run_ids: Sequence[str]) -> int:
        return self._trigger_log_repo_factory(session).delete_by_run_ids(run_ids)

    def _count_trigger_logs(self, session: Session, run_ids: Sequence[str]) -> int:
        return self._trigger_log_repo_factory(session).count_by_run_ids(run_ids)

    @staticmethod
    def _empty_related_counts() -> RelatedCountsDict:
        return {
            "node_executions": 0,
            "offloads": 0,
            "app_logs": 0,
            "trigger_logs": 0,
            "pauses": 0,
            "pause_reasons": 0,
        }

    @staticmethod
    def _format_related_counts(counts: RelatedCountsDict) -> str:
        return (
            f"node_executions {counts['node_executions']}, "
            f"offloads {counts['offloads']}, "
            f"app_logs {counts['app_logs']}, "
            f"trigger_logs {counts['trigger_logs']}, "
            f"pauses {counts['pauses']}, "
            f"pause_reasons {counts['pause_reasons']}"
        )

    @staticmethod
    def _accumulate_related_counts(totals: RelatedCountsDict, batch: RunsWithRelatedCountsDict) -> None:
        totals["node_executions"] += batch.get("node_executions", 0)
        totals["offloads"] += batch.get("offloads", 0)
        totals["app_logs"] += batch.get("app_logs", 0)
        totals["trigger_logs"] += batch.get("trigger_logs", 0)
        totals["pauses"] += batch.get("pauses", 0)
        totals["pause_reasons"] += batch.get("pause_reasons", 0)

    @staticmethod
    def _cursor_from_ref(ref: WorkflowRunCleanupRef) -> tuple[datetime.datetime, str]:
        return ref.created_at, ref.id

    def _count_node_executions_by_run_ids(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        return self._node_execution_repo_factory(session).count_by_runs(session, run_ids)

    def _delete_node_executions_by_run_ids(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        return self._node_execution_repo_factory(session).delete_by_runs(session, run_ids)
