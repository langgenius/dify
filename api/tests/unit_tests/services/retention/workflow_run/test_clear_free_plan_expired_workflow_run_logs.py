from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable, Sequence
from typing import override

import pytest
from sqlalchemy.orm import Session

from enums import DeploymentEdition
from graphon.enums import WorkflowType
from repositories.api_workflow_run_repository import RunsWithRelatedCountsDict, WorkflowRunCleanupRef
from services.billing_client.billing import SubscriptionPlanItem
from services.retention.workflow_run.clear_free_plan_expired_workflow_run_logs import (
    WorkflowRunCleanup,
    WorkflowRunCleanupMetrics,
)
from tests.helpers import billing_builders as builders


@pytest.fixture(autouse=True)
def _external_cleanup_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep native retention queries independent of the composed BYOA use case."""

    def ignore_external_cleanup(tenant_id: str, kind: str, owner_id: str) -> None:
        del tenant_id, kind, owner_id

    monkeypatch.setattr(
        "extensions.application_services.external_agent_lifecycle.fence_external_parent", ignore_external_cleanup
    )


"""
Unit tests for WorkflowRunCleanup service.
"""


def _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref(
    tenant_id: str = "t1", run_id: str = "r1", created_at: datetime.datetime | None = None
) -> WorkflowRunCleanupRef:
    return WorkflowRunCleanupRef(
        id=run_id,
        tenant_id=tenant_id,
        created_at=created_at or datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC),
    )


class TestClearFreePlanExpiredWorkflowRunLogsCases:
    @staticmethod
    @pytest.fixture
    def repo() -> FakeRepo:
        return FakeRepo([])

    @staticmethod
    @pytest.fixture(autouse=True)
    def _cleanup_config(config_overrides: Callable[..., None]) -> None:
        config_overrides(
            SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD=0,
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        )

    @staticmethod
    @pytest.fixture
    def cleanup(repo: FakeRepo) -> WorkflowRunCleanup:
        return WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo)

    # ---------------------------------------------------------------------------
    # Constructor validation
    # ---------------------------------------------------------------------------

    class TestWorkflowRunCleanupInit:
        def test_only_start_from_raises(self, repo: FakeRepo) -> None:
            with pytest.raises(ValueError, match="both set or both omitted"):
                WorkflowRunCleanup(
                    days=30,
                    batch_size=10,
                    start_from=datetime.datetime(2024, 1, 1),
                    workflow_run_repo=repo,
                )

        def test_only_end_before_raises(self, repo: FakeRepo) -> None:
            with pytest.raises(ValueError, match="both set or both omitted"):
                WorkflowRunCleanup(
                    days=30,
                    batch_size=10,
                    end_before=datetime.datetime(2024, 1, 1),
                    workflow_run_repo=repo,
                )

        def test_end_before_not_greater_than_start_raises(self, repo: FakeRepo) -> None:
            with pytest.raises(ValueError, match="end_before must be greater than start_from"):
                WorkflowRunCleanup(
                    days=30,
                    batch_size=10,
                    start_from=datetime.datetime(2024, 6, 1),
                    end_before=datetime.datetime(2024, 1, 1),
                    workflow_run_repo=repo,
                )

        def test_equal_start_end_raises(self, repo: FakeRepo) -> None:
            dt = datetime.datetime(2024, 1, 1)
            with pytest.raises(ValueError, match="end_before must be greater than start_from\\."):
                WorkflowRunCleanup(
                    days=30,
                    batch_size=10,
                    start_from=dt,
                    end_before=dt,
                    workflow_run_repo=repo,
                )

        def test_zero_batch_size_raises(self, repo: FakeRepo) -> None:
            with pytest.raises(ValueError, match="batch_size must be greater than 0"):
                WorkflowRunCleanup(days=30, batch_size=0, workflow_run_repo=repo)

        def test_negative_batch_size_raises(self, repo: FakeRepo) -> None:
            with pytest.raises(ValueError, match="batch_size must be greater than 0\\."):
                WorkflowRunCleanup(days=30, batch_size=-1, workflow_run_repo=repo)

        def test_valid_window_init(self, repo: FakeRepo, config_overrides: Callable[..., None]) -> None:
            config_overrides(SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD=7)
            start = datetime.datetime(2024, 1, 1)
            end = datetime.datetime(2024, 6, 1)
            c = WorkflowRunCleanup(
                days=30,
                batch_size=5,
                start_from=start,
                end_before=end,
                workflow_run_repo=repo,
            )
            assert c.window_start == start
            assert c.window_end == end

        def test_default_task_label_is_custom(self, repo: FakeRepo) -> None:
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo)

            assert isinstance(c._metrics, WorkflowRunCleanupMetrics)
            assert c._metrics._base_attributes["task_label"] == "custom"

    # ---------------------------------------------------------------------------
    # _empty_related_counts / _format_related_counts
    # ---------------------------------------------------------------------------

    class TestStaticHelpers:
        def test_empty_related_counts(self) -> None:
            counts = WorkflowRunCleanup._empty_related_counts()
            assert counts == {
                "node_executions": 0,
                "offloads": 0,
                "app_logs": 0,
                "trigger_logs": 0,
                "pauses": 0,
                "pause_reasons": 0,
            }

        def test_format_related_counts(self) -> None:
            counts = {
                "node_executions": 1,
                "offloads": 2,
                "app_logs": 3,
                "trigger_logs": 4,
                "pauses": 5,
                "pause_reasons": 6,
            }
            result = WorkflowRunCleanup._format_related_counts(counts)
            assert "node_executions 1" in result
            assert "offloads 2" in result
            assert "trigger_logs 4" in result

    # ---------------------------------------------------------------------------
    # _expiration_datetime
    # ---------------------------------------------------------------------------

    class TestExpirationDatetime:
        def test_negative_returns_none(self, cleanup: WorkflowRunCleanup) -> None:
            assert cleanup._expiration_datetime("t1", -1) is None

        def test_valid_timestamp(self, cleanup: WorkflowRunCleanup) -> None:
            ts = int(datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC).timestamp())
            result = cleanup._expiration_datetime("t1", ts)
            assert result is not None
            assert result.year == 2025

        def test_overflow_returns_none(self, cleanup: WorkflowRunCleanup) -> None:
            result = cleanup._expiration_datetime("t1", 2**62)
            assert result is None

    # ---------------------------------------------------------------------------
    # _is_within_grace_period
    # ---------------------------------------------------------------------------

    class TestIsWithinGracePeriod:
        def test_zero_grace_period_returns_false(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup.free_plan_grace_period_days = 0
            assert cleanup._is_within_grace_period("t1", builders.plan_item(expiration_date=9999999999)) is False

        def test_within_grace_period(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup.free_plan_grace_period_days = 30
            # expired just 1 day ago
            expired = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
            ts = int(expired.timestamp())
            assert cleanup._is_within_grace_period("t1", builders.plan_item(expiration_date=ts)) is True

        def test_outside_grace_period(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup.free_plan_grace_period_days = 5
            # expired 100 days ago
            expired = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=100)
            ts = int(expired.timestamp())
            assert cleanup._is_within_grace_period("t1", builders.plan_item(expiration_date=ts)) is False

        def test_missing_expiration_date_returns_false(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup.free_plan_grace_period_days = 30
            assert cleanup._is_within_grace_period("t1", builders.plan_item(expiration_date=-1)) is False

    # ---------------------------------------------------------------------------
    # _get_cleanup_whitelist
    # ---------------------------------------------------------------------------

    class TestGetCleanupWhitelist:
        def test_non_cloud_edition_returns_empty(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup._cleanup_whitelist = None
            result = cleanup._get_cleanup_whitelist()
            assert result == set()

        def test_cloud_edition_fetches_whitelist(self, repo: FakeRepo, config_overrides: Callable[..., None]) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(whitelist=["t1", "t2"])
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            result = c._get_cleanup_whitelist()
            assert result == {"t1", "t2"}
            assert billing.whitelist_calls == 1

        def test_cached_whitelist_returned(self, cleanup: WorkflowRunCleanup) -> None:
            cleanup._cleanup_whitelist = {"cached"}
            result = cleanup._get_cleanup_whitelist()
            assert result == {"cached"}

        def test_billing_service_error_returns_empty(
            self, repo: FakeRepo, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(whitelist_error=Exception("error"))
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            result = c._get_cleanup_whitelist()
            assert result == set()
            assert billing.whitelist_calls == 1

    # ---------------------------------------------------------------------------
    # _filter_free_tenants
    # ---------------------------------------------------------------------------

    class TestFilterFreeTenants:
        def test_non_cloud_edition_treats_all_tenants_as_free(self, cleanup: WorkflowRunCleanup) -> None:
            result = cleanup._filter_free_tenants(["t1", "t2"])
            assert result == {"t1", "t2"}

        def test_empty_tenants_returns_empty(
            self, cleanup: WorkflowRunCleanup, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            result = cleanup._filter_free_tenants([])
            assert result == set()

        def test_whitelisted_tenant_excluded(self, repo: FakeRepo, config_overrides: Callable[..., None]) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(
                plans={
                    "t1": builders.plan_item("sandbox", -1),
                    "t2": builders.plan_item("sandbox", -1),
                }
            )
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            c._cleanup_whitelist = {"t1"}
            result = c._filter_free_tenants(["t1", "t2"])
            assert "t1" not in result
            assert "t2" in result

        def test_paid_tenant_excluded(self, repo: FakeRepo, config_overrides: Callable[..., None]) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(plans={"t1": builders.plan_item("professional", -1)})
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            c._cleanup_whitelist = set()
            result = c._filter_free_tenants(["t1"])
            assert result == set()

        def test_missing_billing_info_treats_as_non_free(
            self, repo: FakeRepo, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(plans={})
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            c._cleanup_whitelist = set()
            result = c._filter_free_tenants(["t1"])
            assert result == set()

        def test_billing_bulk_error_treats_as_non_free(
            self, repo: FakeRepo, config_overrides: Callable[..., None]
        ) -> None:
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            billing = FakeBillingService(plans_error=Exception("fail"))
            c = WorkflowRunCleanup(days=30, batch_size=10, workflow_run_repo=repo, billing_service=billing)
            c._cleanup_whitelist = set()
            result = c._filter_free_tenants(["t1"])
            assert result == set()

    # ---------------------------------------------------------------------------
    # run() — delete mode
    # ---------------------------------------------------------------------------

    class TestRunDeleteMode:
        def _make_cleanup(
            self,
            repo: FakeRepo,
            *,
            free_tenant_filter: Callable[[Iterable[str]], set[str]] | None = None,
            sleep: FakeSleep | None = None,
        ) -> WorkflowRunCleanup:
            return WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                free_tenant_filter=free_tenant_filter,
                sleep=sleep or FakeSleep(),
            )

        def test_no_rows_stops_immediately(self, repo: FakeRepo) -> None:
            c = self._make_cleanup(repo)
            c.run()
            assert repo.deleted == []

        def test_all_paid_skips_delete(self, repo: FakeRepo) -> None:
            ref = _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref("t1")
            repo.batches = [[ref], list[WorkflowRunCleanupRef]()]
            c = self._make_cleanup(repo, free_tenant_filter=lambda tenant_ids: set())
            c.run()
            assert repo.deleted == []

        def test_runs_deleted_successfully(self, repo: FakeRepo) -> None:
            ref = _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref("t1")
            repo.batches = [[ref], list[WorkflowRunCleanupRef]()]
            repo.delete_result = {
                "runs": 1,
                "node_executions": 0,
                "offloads": 0,
                "app_logs": 0,
                "trigger_logs": 0,
                "pauses": 0,
                "pause_reasons": 0,
            }
            sleep = FakeSleep()
            c = self._make_cleanup(repo, sleep=sleep)
            c.run()
            assert repo.deleted == [["r1"]]
            assert len(sleep.calls) == 1

        def test_delete_exception_reraises(self, repo: FakeRepo) -> None:
            ref = _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref("t1")
            repo.batches = [[ref], list[WorkflowRunCleanupRef]()]
            repo.delete_error = RuntimeError("db error")
            c = self._make_cleanup(repo)
            with pytest.raises(RuntimeError):
                c.run()

        def test_summary_with_window_start(self, repo: FakeRepo) -> None:
            c = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                start_from=datetime.datetime(2024, 1, 1),
                end_before=datetime.datetime(2024, 6, 1),
                workflow_run_repo=repo,
            )
            c.run()

    # ---------------------------------------------------------------------------
    # run() — dry run mode
    # ---------------------------------------------------------------------------

    class TestRunDryRunMode:
        def _make_dry_cleanup(
            self,
            repo: FakeRepo,
            *,
            free_tenant_filter: Callable[[Iterable[str]], set[str]] | None = None,
        ) -> WorkflowRunCleanup:
            return WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                dry_run=True,
                free_tenant_filter=free_tenant_filter,
            )

        def test_dry_run_no_delete_called(self, repo: FakeRepo) -> None:
            ref = _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref("t1")
            repo.batches = [[ref], list[WorkflowRunCleanupRef]()]
            repo.count_result = {
                "runs": 1,
                "node_executions": 2,
                "offloads": 0,
                "app_logs": 0,
                "trigger_logs": 1,
                "pauses": 0,
                "pause_reasons": 0,
            }
            c = self._make_dry_cleanup(repo)
            c.run()
            assert repo.deleted == []
            assert repo.counted == [["r1"]]

        def test_dry_run_summary_with_window_start(self, repo: FakeRepo) -> None:
            c = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                start_from=datetime.datetime(2024, 1, 1),
                end_before=datetime.datetime(2024, 6, 1),
                workflow_run_repo=repo,
                dry_run=True,
            )
            c.run()

        def test_dry_run_all_paid_skips_count(self, repo: FakeRepo) -> None:
            ref = _workflow_run_clear_free_plan_expired_workflow_run_logs_make_ref("t1")
            repo.batches = [[ref], list[WorkflowRunCleanupRef]()]
            c = self._make_dry_cleanup(repo, free_tenant_filter=lambda tenant_ids: set())
            c.run()
            assert repo.counted == []

    # ---------------------------------------------------------------------------
    # _delete_trigger_logs / _count_trigger_logs
    # ---------------------------------------------------------------------------

    class TestTriggerLogMethods:
        @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
        def test_delete_trigger_logs(self, repo: FakeRepo, sqlite_session: Session) -> None:
            trigger_repo = FakeTriggerLogRepository(delete_result=5)
            cleanup = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                trigger_log_repo_factory=lambda session: trigger_repo,
            )
            result = cleanup._delete_trigger_logs(sqlite_session, ["r1", "r2"])
            assert result == 5
            assert trigger_repo.deleted == [["r1", "r2"]]

        @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
        def test_count_trigger_logs(self, repo: FakeRepo, sqlite_session: Session) -> None:
            trigger_repo = FakeTriggerLogRepository(count_result=3)
            cleanup = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                trigger_log_repo_factory=lambda session: trigger_repo,
            )
            result = cleanup._count_trigger_logs(sqlite_session, ["r1"])
            assert result == 3
            assert trigger_repo.counted == [["r1"]]

    # ---------------------------------------------------------------------------
    # _count_node_executions_by_run_ids / _delete_node_executions_by_run_ids
    # ---------------------------------------------------------------------------

    class TestNodeExecutionMethods:
        @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
        def test_count_node_executions(self, repo: FakeRepo, sqlite_session: Session) -> None:
            node_execution_repo = FakeNodeExecutionRepository(count_result=(10, 2))
            cleanup = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                node_execution_repo_factory=lambda session: node_execution_repo,
            )
            result = cleanup._count_node_executions_by_run_ids(sqlite_session, ["r1"])
            assert result == (10, 2)
            assert node_execution_repo.counted == [["r1"]]

        @pytest.mark.parametrize("sqlite_session", [()], indirect=True)
        def test_delete_node_executions(self, repo: FakeRepo, sqlite_session: Session) -> None:
            node_execution_repo = FakeNodeExecutionRepository(delete_result=(5, 1))
            cleanup = WorkflowRunCleanup(
                days=30,
                batch_size=10,
                workflow_run_repo=repo,
                node_execution_repo_factory=lambda session: node_execution_repo,
            )
            result = cleanup._delete_node_executions_by_run_ids(sqlite_session, ["r1"])
            assert result == (5, 1)
            assert node_execution_repo.deleted == [["r1"]]


def _services_clear_free_plan_expired_workflow_run_logs_make_ref(
    run_id: str, tenant_id: str, created_at: datetime.datetime
) -> WorkflowRunCleanupRef:
    return WorkflowRunCleanupRef(id=run_id, tenant_id=tenant_id, created_at=created_at)


class FakeBillingService:
    """
    In-memory WorkflowRunCleanupBillingService for retention cleanup tests.

    Preconditions: plans maps tenant identifiers to subscription plans; whitelist/whitelist_error and
    plans_error configure the two billing operations.
    Postconditions: get_plan_bulk_with_cache and get_expired_subscription_cleanup_whitelist record their
    calls and return the configured results or raise the configured errors.
    """

    def __init__(
        self,
        plans: dict[str, SubscriptionPlanItem] | None = None,
        whitelist: Sequence[str] = (),
        whitelist_error: Exception | None = None,
        plans_error: Exception | None = None,
    ) -> None:
        self.plans: dict[str, SubscriptionPlanItem] = plans or {}
        self.whitelist = list(whitelist)
        self.whitelist_error = whitelist_error
        self.plans_error = plans_error
        self.whitelist_calls = 0
        self.plan_calls: list[list[str]] = []

    def get_expired_subscription_cleanup_whitelist(self) -> Sequence[str]:
        self.whitelist_calls += 1
        if self.whitelist_error is not None:
            raise self.whitelist_error
        return self.whitelist

    def get_plan_bulk_with_cache(self, tenant_ids: Sequence[str]) -> dict[str, SubscriptionPlanItem]:
        self.plan_calls.append(list(tenant_ids))
        if self.plans_error is not None:
            raise self.plans_error
        return {tenant_id: self.plans[tenant_id] for tenant_id in tenant_ids if tenant_id in self.plans}


class FakeTriggerLogRepository:
    """
    In-memory WorkflowRunCleanupTriggerLogRepository for retention cleanup tests.

    Preconditions: delete_result/count_result configure the result of each operation.
    Postconditions: delete_by_run_ids and count_by_run_ids record their requested run IDs and
    return the configured results.
    """

    def __init__(self, delete_result: int = 0, count_result: int = 0) -> None:
        self.delete_result = delete_result
        self.count_result = count_result
        self.deleted: list[list[str]] = []
        self.counted: list[list[str]] = []

    def delete_by_run_ids(self, run_ids: Sequence[str]) -> int:
        self.deleted.append(list(run_ids))
        return self.delete_result

    def count_by_run_ids(self, run_ids: Sequence[str]) -> int:
        self.counted.append(list(run_ids))
        return self.count_result


class FakeNodeExecutionRepository:
    """
    In-memory WorkflowRunCleanupNodeExecutionRepository for retention cleanup tests.

    Preconditions: count_result/delete_result configure the result of each operation.
    Postconditions: count_by_runs and delete_by_runs record their requested run IDs and return
    the configured results.
    """

    def __init__(self, count_result: tuple[int, int] = (0, 0), delete_result: tuple[int, int] = (0, 0)) -> None:
        self.count_result = count_result
        self.delete_result = delete_result
        self.counted: list[list[str]] = []
        self.deleted: list[list[str]] = []

    def count_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        self.counted.append(list(run_ids))
        return self.count_result

    def delete_by_runs(self, session: Session, run_ids: Sequence[str]) -> tuple[int, int]:
        self.deleted.append(list(run_ids))
        return self.delete_result


class FakeSleep:
    """
    Records batch wait requests for WorkflowRunCleanup without sleeping.

    Preconditions: none.
    Postconditions: calls holds one duration in seconds per wait request; invocation returns immediately.
    """

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class FakeRepo:
    """
    In-memory WorkflowRunCleanupRepository for retention cleanup tests.

    Preconditions: batches are consumed in order as candidate ref queries.
    Postconditions: delete/count calls are recorded in deleted/counted and return delete_result/count_result
    with runs set to the number of requested run IDs.
    """

    def __init__(
        self,
        batches: list[list[WorkflowRunCleanupRef]],
        delete_result: RunsWithRelatedCountsDict | None = None,
        count_result: RunsWithRelatedCountsDict | None = None,
        delete_error: Exception | None = None,
    ) -> None:
        self.batches = batches
        self.candidate_call_idx = 0
        self.last_candidate_batch: list[WorkflowRunCleanupRef] = []
        self.cleanup_ref_calls: list[dict[str, object]] = []
        self.deleted: list[list[str]] = []
        self.counted: list[list[str]] = []
        self.delete_error = delete_error
        self.delete_result: RunsWithRelatedCountsDict = delete_result or {
            "runs": 0,
            "node_executions": 0,
            "offloads": 0,
            "app_logs": 0,
            "trigger_logs": 0,
            "pauses": 0,
            "pause_reasons": 0,
        }
        self.count_result: RunsWithRelatedCountsDict = count_result or {
            "runs": 0,
            "node_executions": 0,
            "offloads": 0,
            "app_logs": 0,
            "trigger_logs": 0,
            "pauses": 0,
            "pause_reasons": 0,
        }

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
    ) -> list[WorkflowRunCleanupRef]:
        self.cleanup_ref_calls.append(
            {
                "start_from": start_from,
                "end_before": end_before,
                "last_seen": last_seen,
                "batch_size": batch_size,
                "run_types": run_types,
                "tenant_ids": tenant_ids,
                "workflow_ids": workflow_ids,
                "upper_bound": upper_bound,
            }
        )
        if tenant_ids is not None or upper_bound is not None:
            refs = self.last_candidate_batch
            if tenant_ids is not None:
                tenant_id_set = set(tenant_ids)
                refs = [ref for ref in refs if ref.tenant_id in tenant_id_set]
            if upper_bound is not None:
                refs = [ref for ref in refs if (ref.created_at, ref.id) <= upper_bound]
            return refs[:batch_size]

        if self.candidate_call_idx >= len(self.batches):
            return []
        batch = self.batches[self.candidate_call_idx]
        self.candidate_call_idx += 1
        self.last_candidate_batch = batch
        return batch

    def delete_runs_with_related_by_ids(
        self,
        run_ids: Sequence[str],
        delete_node_executions: Callable[[Session, Sequence[str]], tuple[int, int]] | None = None,
        delete_trigger_logs: Callable[[Session, Sequence[str]], int] | None = None,
    ) -> RunsWithRelatedCountsDict:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(list(run_ids))
        result = self.delete_result.copy()
        result["runs"] = len(run_ids)
        return result

    def count_runs_with_related_by_ids(
        self,
        run_ids: Sequence[str],
        count_node_executions: Callable[[Session, Sequence[str]], tuple[int, int]] | None = None,
        count_trigger_logs: Callable[[Session, Sequence[str]], int] | None = None,
    ) -> RunsWithRelatedCountsDict:
        self.counted.append(list(run_ids))
        result = self.count_result.copy()
        result["runs"] = len(run_ids)
        return result


def plan_info(plan: str, expiration: int) -> SubscriptionPlanItem:
    return builders.plan_item(plan, expiration)


class FakeMetrics:
    """
    In-memory WorkflowRunCleanupMetricsRecorder for retention cleanup tests.

    Preconditions: none.
    Postconditions: record_batch and record_completion append their keyword arguments to batch_calls and
    completion_calls respectively.
    """

    def __init__(self) -> None:
        self.batch_calls: list[dict[str, object]] = []
        self.completion_calls: list[dict[str, object]] = []

    def record_batch(
        self,
        *,
        batch_rows: int,
        targeted_runs: int,
        skipped_runs: int,
        deleted_runs: int,
        related_counts: dict[str, int] | None,
        related_action: str | None,
        batch_duration_seconds: float,
    ) -> None:
        self.batch_calls.append(
            {
                "batch_rows": batch_rows,
                "targeted_runs": targeted_runs,
                "skipped_runs": skipped_runs,
                "deleted_runs": deleted_runs,
                "related_counts": related_counts,
                "related_action": related_action,
                "batch_duration_seconds": batch_duration_seconds,
            }
        )

    def record_completion(self, *, status: str, job_duration_seconds: float) -> None:
        self.completion_calls.append({"status": status, "job_duration_seconds": job_duration_seconds})


def create_cleanup(
    repo: FakeRepo,
    *,
    whitelist: set[str] | None = None,
    billing_service: FakeBillingService | None = None,
    sleep: FakeSleep | None = None,
    metrics: FakeMetrics | None = None,
    days: int = 30,
    batch_size: int = 10,
    start_from: datetime.datetime | None = None,
    end_before: datetime.datetime | None = None,
    dry_run: bool = False,
) -> WorkflowRunCleanup:
    """
    Create a WorkflowRunCleanup bound to a FakeRepo and injected collaborators.

    Preconditions: repo is a FakeRepo, billing_service is an optional FakeBillingService, sleep is an
    optional FakeSleep, metrics is an optional FakeMetrics, and days/batch_size/start_from/end_before/
    dry_run are valid WorkflowRunCleanup arguments.
    Postconditions: the cleanup reads its whitelist from the injected loader, its billing plans from the
    injected billing service, waits between batches through the injected sleep, records metrics through
    the injected recorder, and no monkeypatching is applied.
    """
    return WorkflowRunCleanup(
        days=days,
        batch_size=batch_size,
        start_from=start_from,
        end_before=end_before,
        dry_run=dry_run,
        workflow_run_repo=repo,
        cleanup_whitelist=lambda: whitelist or set(),
        billing_service=billing_service or FakeBillingService(),
        sleep=sleep or FakeSleep(),
        metrics_recorder=metrics,
    )


class TestClearFreePlanExpiredWorkflowRunLogsCasesServices:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _cleanup_config(config_overrides: Callable[..., None]) -> None:
        config_overrides(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD=0,
        )

    @staticmethod
    def test_filter_free_tenants_outside_cloud_edition() -> None:
        billing = FakeBillingService(plans_error=RuntimeError("should not call"))
        cleanup = create_cleanup(repo=FakeRepo([]), days=30, batch_size=10, billing_service=billing)

        tenants = {"t1", "t2"}
        free = cleanup._filter_free_tenants(tenants)

        assert free == tenants
        assert billing.plan_calls == []

    @staticmethod
    def test_filter_free_tenants_bulk_mixed(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        billing = FakeBillingService(
            plans={
                "t_free": plan_info("sandbox", -1),
                "t_paid": plan_info("team", -1),
                "t_missing": plan_info("sandbox", -1),
            }
        )
        cleanup = create_cleanup(repo=FakeRepo([]), days=30, batch_size=10, billing_service=billing)

        free = cleanup._filter_free_tenants({"t_free", "t_paid", "t_missing"})

        assert free == {"t_free", "t_missing"}
        assert billing.plan_calls == [["t_free", "t_missing", "t_paid"]]

    @staticmethod
    def test_filter_free_tenants_respects_grace_period(config_overrides: Callable[..., None]) -> None:
        config_overrides(
            DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
            SANDBOX_EXPIRED_RECORDS_CLEAN_GRACEFUL_PERIOD=45,
        )
        now = datetime.datetime.now(datetime.UTC)
        within_grace_ts = int((now - datetime.timedelta(days=10)).timestamp())
        outside_grace_ts = int((now - datetime.timedelta(days=90)).timestamp())
        billing = FakeBillingService(
            plans={
                "recently_downgraded": plan_info("sandbox", within_grace_ts),
                "long_sandbox": plan_info("sandbox", outside_grace_ts),
            }
        )
        cleanup = create_cleanup(repo=FakeRepo([]), days=30, batch_size=10, billing_service=billing)

        free = cleanup._filter_free_tenants({"recently_downgraded", "long_sandbox"})

        assert free == {"long_sandbox"}

    @staticmethod
    def test_filter_free_tenants_skips_cleanup_whitelist(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        billing = FakeBillingService(
            plans={
                "tenant_whitelist": plan_info("team", -1),
                "tenant_regular": plan_info("sandbox", -1),
            }
        )
        cleanup = create_cleanup(
            repo=FakeRepo([]),
            days=30,
            batch_size=10,
            whitelist={"tenant_whitelist"},
            billing_service=billing,
        )

        tenants = {"tenant_whitelist", "tenant_regular"}
        free = cleanup._filter_free_tenants(tenants)

        assert free == {"tenant_regular"}
        assert billing.whitelist_calls == 0

    @staticmethod
    def test_filter_free_tenants_bulk_failure(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        billing = FakeBillingService(plans_error=RuntimeError("boom"))
        cleanup = create_cleanup(repo=FakeRepo([]), days=30, batch_size=10, billing_service=billing)

        free = cleanup._filter_free_tenants({"t1", "t2"})

        assert free == set()

    @staticmethod
    def test_run_deletes_only_free_tenants(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[
                [
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref("run-free", "t_free", cutoff),
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref("run-paid", "t_paid", cutoff),
                ]
            ]
        )
        billing = FakeBillingService(
            plans={
                "t_free": plan_info("sandbox", -1),
                "t_paid": plan_info("team", -1),
            }
        )
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, billing_service=billing)

        cleanup.run()

        assert repo.deleted == [["run-free"]]
        assert repo.cleanup_ref_calls[1]["tenant_ids"] == ["t_free"]

    @staticmethod
    def test_run_filters_candidate_tenants_before_target_query(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[
                [
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref("run-free", "t_free", cutoff),
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref("run-paid", "t_paid", cutoff),
                ]
            ]
        )
        billing = FakeBillingService(
            plans={
                "t_free": plan_info("sandbox", -1),
                "t_paid": plan_info("team", -1),
            }
        )
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, billing_service=billing)

        cleanup.run()

        assert billing.plan_calls == [["t_free", "t_paid"]]
        assert repo.cleanup_ref_calls[1]["tenant_ids"] == ["t_free"]
        assert repo.deleted == [["run-free"]]

    @staticmethod
    def test_run_skips_when_no_free_tenants(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[[_services_clear_free_plan_expired_workflow_run_logs_make_ref("run-paid", "t_paid", cutoff)]]
        )
        billing = FakeBillingService(plans={"t_paid": plan_info("team", 1893456000)})
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, billing_service=billing)

        cleanup.run()

        assert repo.deleted == []
        assert len(repo.cleanup_ref_calls) == 2

    @staticmethod
    def test_run_paid_only_records_skipped_metrics(config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[[_services_clear_free_plan_expired_workflow_run_logs_make_ref("run-paid", "t_paid", cutoff)]]
        )
        billing = FakeBillingService(plans={"t_paid": plan_info("team", 1893456000)})
        metrics = FakeMetrics()
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, billing_service=billing, metrics=metrics)

        cleanup.run()

        assert repo.deleted == []
        assert repo.counted == []
        assert metrics.batch_calls[0]["batch_rows"] == 1
        assert metrics.batch_calls[0]["targeted_runs"] == 0
        assert metrics.batch_calls[0]["skipped_runs"] == 1
        assert metrics.batch_calls[0]["deleted_runs"] == 0

    @staticmethod
    def test_run_target_query_is_bounded_by_candidate_high_water() -> None:
        first_created_at = datetime.datetime(2024, 1, 1, 0, 0, 0)
        second_created_at = datetime.datetime(2024, 1, 1, 0, 1, 0)
        repo = FakeRepo(
            batches=[
                [
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref(
                        "run-free-1", "t_free", first_created_at
                    ),
                    _services_clear_free_plan_expired_workflow_run_logs_make_ref(
                        "run-free-2", "t_free", second_created_at
                    ),
                ]
            ]
        )
        cleanup = create_cleanup(repo=repo, days=30, batch_size=2)

        cleanup.run()

        assert repo.cleanup_ref_calls[1]["last_seen"] is None
        assert repo.cleanup_ref_calls[1]["upper_bound"] == (second_created_at, "run-free-2")
        assert repo.cleanup_ref_calls[2]["last_seen"] == (second_created_at, "run-free-2")

    @staticmethod
    def test_run_exits_on_empty_batch() -> None:
        cleanup = create_cleanup(repo=FakeRepo([]), days=30, batch_size=10)

        cleanup.run()

    @staticmethod
    def test_run_records_metrics_on_success() -> None:
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[[_services_clear_free_plan_expired_workflow_run_logs_make_ref("run-free", "t_free", cutoff)]],
            delete_result={
                "runs": 0,
                "node_executions": 2,
                "offloads": 1,
                "app_logs": 3,
                "trigger_logs": 4,
                "pauses": 5,
                "pause_reasons": 6,
            },
        )
        metrics = FakeMetrics()
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, metrics=metrics)

        cleanup.run()

        assert len(metrics.batch_calls) == 1
        assert metrics.batch_calls[0]["batch_rows"] == 1
        assert metrics.batch_calls[0]["targeted_runs"] == 1
        assert metrics.batch_calls[0]["deleted_runs"] == 1
        assert metrics.batch_calls[0]["related_action"] == "deleted"
        assert len(metrics.completion_calls) == 1
        assert metrics.completion_calls[0]["status"] == "success"

    @staticmethod
    def test_run_records_failed_metrics() -> None:
        class FailingRepo(FakeRepo):
            @override
            def delete_runs_with_related_by_ids(
                self,
                run_ids: Sequence[str],
                delete_node_executions: Callable[[Session, Sequence[str]], tuple[int, int]] | None = None,
                delete_trigger_logs: Callable[[Session, Sequence[str]], int] | None = None,
            ) -> RunsWithRelatedCountsDict:
                raise RuntimeError("delete failed")

        cutoff = datetime.datetime.now()
        repo = FailingRepo(
            batches=[[_services_clear_free_plan_expired_workflow_run_logs_make_ref("run-free", "t_free", cutoff)]]
        )
        metrics = FakeMetrics()
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, metrics=metrics)

        with pytest.raises(RuntimeError, match="delete failed"):
            cleanup.run()

        assert len(metrics.completion_calls) == 1
        assert metrics.completion_calls[0]["status"] == "failed"

    @staticmethod
    def test_run_dry_run_skips_deletions(capsys: pytest.CaptureFixture[str]) -> None:
        cutoff = datetime.datetime.now()
        repo = FakeRepo(
            batches=[[_services_clear_free_plan_expired_workflow_run_logs_make_ref("run-free", "t_free", cutoff)]],
            count_result={
                "runs": 0,
                "node_executions": 2,
                "offloads": 1,
                "app_logs": 3,
                "trigger_logs": 4,
                "pauses": 5,
                "pause_reasons": 6,
            },
        )
        cleanup = create_cleanup(repo=repo, days=30, batch_size=10, dry_run=True)

        cleanup.run()

        assert repo.deleted == []
        assert repo.counted == [["run-free"]]
        captured = capsys.readouterr().out
        assert "Dry run mode enabled" in captured
        assert "would delete 1 runs" in captured
        assert "related records" in captured
        assert "node_executions 2" in captured
        assert "offloads 1" in captured
        assert "app_logs 3" in captured
        assert "trigger_logs 4" in captured
        assert "pauses 5" in captured
        assert "pause_reasons 6" in captured

    @staticmethod
    def test_between_sets_window_bounds() -> None:
        start_from = datetime.datetime(2024, 5, 1, 0, 0, 0)
        end_before = datetime.datetime(2024, 6, 1, 0, 0, 0)
        cleanup = create_cleanup(
            repo=FakeRepo([]), days=30, batch_size=10, start_from=start_from, end_before=end_before
        )

        assert cleanup.window_start == start_from
        assert cleanup.window_end == end_before

    @staticmethod
    def test_between_requires_both_boundaries() -> None:
        with pytest.raises(ValueError, match="start_from and end_before must be both set or both omitted\\."):
            create_cleanup(
                repo=FakeRepo([]),
                days=30,
                batch_size=10,
                start_from=datetime.datetime.now(),
                end_before=None,
            )
        with pytest.raises(ValueError, match="start_from and end_before must be both set or both omitted\\."):
            create_cleanup(
                repo=FakeRepo([]),
                days=30,
                batch_size=10,
                start_from=None,
                end_before=datetime.datetime.now(),
            )

    @staticmethod
    def test_between_requires_end_after_start() -> None:
        start_from = datetime.datetime(2024, 6, 1, 0, 0, 0)
        end_before = datetime.datetime(2024, 5, 1, 0, 0, 0)
        with pytest.raises(ValueError, match="end_before must be greater than start_from\\."):
            create_cleanup(repo=FakeRepo([]), days=30, batch_size=10, start_from=start_from, end_before=end_before)
