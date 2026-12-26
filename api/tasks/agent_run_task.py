"""Run an Agent job in a worker."""

from celery import shared_task

from tasks.workflow_execution_contract import WORKFLOW_BASED_APP_EXECUTION_QUEUE


@shared_task(queue=WORKFLOW_BASED_APP_EXECUTION_QUEUE)
def run_agent_job(payload: str) -> None:
    """Run the accepted job AgentRunService.start enqueued; its outcome is in the job, so nothing is retried."""
    # The application services import enqueue_agent_job from here.
    from extensions.ext_application_services import application_services

    application_services().agent_runs.run_in_worker(payload)


def enqueue_agent_job(payload: str) -> None:
    run_agent_job.delay(payload)
