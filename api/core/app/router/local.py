"""CE uses a single stable address for invocation and existing runs, even after rollback."""

from configs import dify_config
from models.workflow import WorkflowRun
from services.app_runtime import Revision, Run


def resolve_endpoint() -> str:
    """Return the configured CE address or fail before dispatch. Never retry on Celery."""
    if not dify_config.APP_RUNNER_ENDPOINT:
        raise ValueError("Missing APP_RUNNER_ENDPOINT")
    return dify_config.APP_RUNNER_ENDPOINT


def resolve_resume_endpoint() -> str | None:
    """Return the configured approval destination; None leaves the pause available for explicit recovery."""
    return dify_config.APP_RUNNER_RESUME_ENDPOINT


def owns_initial_run(run: WorkflowRun) -> bool:
    """Match the persisted generation-zero task ID even after rollback. Celery allocates independent UUID4s."""
    revision = Revision(run.tenant_id, run.app_id, run.workflow_id, 0)
    return run.task_id == Run(revision, run.id, run.created_by).task_id
