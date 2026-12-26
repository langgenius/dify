"""Application services and contracts for per-application log deletion."""

from .contracts import (
    CreateLogDeletionTaskCommand,
    LogDeletionBatchResult,
    LogDeletionPreviewResult,
    LogDeletionTaskPage,
    LogDeletionTaskRecord,
    task_record_from_agg,
)
from .errors import (
    LogDeletionError,
    LogDeletionExecutorNotConfiguredError,
    LogDeletionInvalidFilterAppError,
    LogDeletionRetryableError,
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
    LogDeletionUnsupportedAppModeAppError,
)
from .ports import (
    LogDeletionBatchDeleter,
    LogDeletionDispatcher,
    LogDeletionPreviewer,
    LogDeletionTaskStore,
    LogDeletionWorkspaceQueue,
)
from .task_service import (
    DEFAULT_LEASE_DURATION,
    DEFAULT_LIST_LIMIT,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_PENDING_RECOVERY_GRACE,
    MAX_LIST_LIMIT,
    LogDeletionTaskService,
)

__all__ = [
    "DEFAULT_LEASE_DURATION",
    "DEFAULT_LIST_LIMIT",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_PENDING_RECOVERY_GRACE",
    "MAX_LIST_LIMIT",
    "CreateLogDeletionTaskCommand",
    "LogDeletionBatchDeleter",
    "LogDeletionBatchResult",
    "LogDeletionDispatcher",
    "LogDeletionError",
    "LogDeletionExecutorNotConfiguredError",
    "LogDeletionInvalidFilterAppError",
    "LogDeletionPreviewResult",
    "LogDeletionPreviewer",
    "LogDeletionRetryableError",
    "LogDeletionTaskInProgressError",
    "LogDeletionTaskNotCancelableAppError",
    "LogDeletionTaskNotFoundError",
    "LogDeletionTaskPage",
    "LogDeletionTaskRecord",
    "LogDeletionTaskService",
    "LogDeletionTaskStore",
    "LogDeletionUnsupportedAppModeAppError",
    "LogDeletionWorkspaceQueue",
    "task_record_from_agg",
]
