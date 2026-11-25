"""Run jobs: an app run started in the background, whose result its owner reads later.

``RunJobService.start`` launches a workflow or chatflow run and reads its frames inside the start call; ``view``,
``wait`` and ``stop`` serve the job's owner. Chat, agent-chat and completion apps cannot run as jobs yet. A job's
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
)

__all__ = [
    "JobEnding",
    "JobFailure",
    "JobIds",
    "JobKey",
    "JobOwner",
    "JobRecord",
    "JobStatus",
    "RunJobStore",
]
