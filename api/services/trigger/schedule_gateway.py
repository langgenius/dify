"""Celery and workflow execution adapters for scheduled triggers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from celery import current_app

if TYPE_CHECKING:
    from services.async_workflow_service import (
        TriggerExecutionLogs,
        TriggerWorkflowDispatcher,
        TriggerWorkflowQuery,
        WorkflowQueuePublisher,
    )
    from services.trigger.schedule_store import ScheduleExecution


def publish_schedules(schedule_ids: Sequence[str]) -> None:
    """Publish one schedule task per ID using a single shared broker producer.

    Preconditions:
    - ``schedule_ids`` contains the schedule IDs to dispatch for the current batch.

    Postconditions:
    - Each ID in ``schedule_ids`` is published independently to ``run_schedule_trigger``
      without creating a Celery ``GroupResult`` or registering result-backend subscriptions
      (which would start a Redis PubSub consumer and permanent drainer greenlet even when
      ``task_ignore_result=True``).
    - Empty ``schedule_ids`` performs no broker checkout or publication.
    - Broker publication failures propagate to the caller.
    """
    if not schedule_ids:
        return

    from tasks.workflow_schedule_tasks import run_schedule_trigger

    with current_app.producer_or_acquire() as producer:  # type: ignore[bad-context-manager]
        for schedule_id in schedule_ids:
            run_schedule_trigger.apply_async(args=(schedule_id,), producer=producer)


def record_schedule_failure(
    execution: ScheduleExecution,
    error: str,
    *,
    workflows: TriggerWorkflowQuery,
    logs: TriggerExecutionLogs,
    queues: WorkflowQueuePublisher,
) -> None:
    """Record a rejected occurrence without reserving quota or queueing a workflow."""
    from models.enums import CreatorUserRole
    from services.workflow.entities import ScheduleTriggerData, TriggerActor

    schedule = execution.schedule
    workflow = workflows.get_trigger_workflow(tenant_id=schedule.tenant_id, app_id=schedule.app_id, workflow_id=None)
    logs.record_invocation_failure(
        workflow=workflow,
        actor=TriggerActor(id=execution.account_id, role=CreatorUserRole.ACCOUNT),
        trigger_data=ScheduleTriggerData(
            app_id=schedule.app_id,
            tenant_id=schedule.tenant_id,
            workflow_id=workflow.id,
            root_node_id=schedule.node_id,
            inputs={},
        ),
        failure_inputs={"schedule_id": schedule.id},
        error=error,
        queue=queues.get_queue(schedule.tenant_id),
    )


class ScheduleWorkflowGateway:
    def __init__(self, *, workflows: TriggerWorkflowDispatcher) -> None:
        self._workflows = workflows

    def __call__(self, *, account_id: str, tenant_id: str, app_id: str, node_id: str) -> str:
        """Dispatch a workflow as the account and return its trigger log ID."""
        from models.enums import CreatorUserRole
        from services.workflow.entities import ScheduleTriggerData, TriggerActor

        response = self._workflows.trigger_workflow_async(
            actor=TriggerActor(id=account_id, role=CreatorUserRole.ACCOUNT),
            trigger_data=ScheduleTriggerData(app_id=app_id, root_node_id=node_id, inputs={}, tenant_id=tenant_id),
        )
        return response.workflow_trigger_log_id
