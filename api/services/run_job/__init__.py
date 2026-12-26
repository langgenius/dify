"""Run jobs: an app run started in the background, whose result its owner reads later.

``RunJobService.start`` launches a workflow or chatflow run and reads its frames inside the start call, or hands an
Agent run to a worker, which calls ``run_to_end``; ``view``, ``wait`` and ``stop`` serve the job's owner. Chat,
agent-chat and completion apps cannot run as jobs yet. A job's
state lives in a ``RunJobStore``; the run's result is read through a ``RunResultReader`` and its stop goes through
``RunTaskControl``. The host passes the store, the reader, the task control and the limits; the package reads no
configuration and knows no route or login.
"""

from services.run_job.contracts import (
    JobEnding,
    JobFailure,
    JobIds,
    JobKey,
    JobOwner,
    JobRecord,
    JobStatus,
    RunJobStore,
    RunPlan,
)
from services.run_job.frames import pending_form
from services.run_job.reader import RUN_STATUS_TO_JOB_STATUS
from services.run_job.schemas import IDEMPOTENCY_KEY_MAX_LENGTH, JobResult, JobStartFields, JobWaitQuery
from services.run_job.service import (
    WAIT_MAX_SECONDS,
    JobModeNotSupportedError,
    JobNotFoundError,
    JobNotSupportedError,
    JobOpening,
    JobView,
    MessageResult,
    RunJobService,
    RunResult,
    RunResultReader,
    RunTaskControl,
)

__all__ = [
    "IDEMPOTENCY_KEY_MAX_LENGTH",
    "RUN_STATUS_TO_JOB_STATUS",
    "WAIT_MAX_SECONDS",
    "JobEnding",
    "JobFailure",
    "JobIds",
    "JobKey",
    "JobModeNotSupportedError",
    "JobNotFoundError",
    "JobNotSupportedError",
    "JobOpening",
    "JobOwner",
    "JobRecord",
    "JobResult",
    "JobStartFields",
    "JobStatus",
    "JobView",
    "JobWaitQuery",
    "MessageResult",
    "RunJobService",
    "RunJobStore",
    "RunPlan",
    "RunResult",
    "RunResultReader",
    "RunTaskControl",
    "pending_form",
]
