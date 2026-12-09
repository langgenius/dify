from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from models.model import AppMode
    from services.entities.dsl_entities import AppImportDestination


class AppDiscoveryNotFoundError(Exception):
    pass


class PermittedAppsUnavailableError(Exception):
    pass


class AppQuotaCheckError(Exception):
    """The app quota could not be determined because its lookup failed."""


class MoreLikeThisDisabledError(Exception):
    pass


class AppAbnormalStatusError(Exception):
    """The app is not in its normal operating state."""


class AppApiDisabledError(Exception):
    """The app owner has disabled Service API access."""


class WorkflowHashNotEqualError(Exception):
    pass


class DraftChangedError(Exception):
    """The draft no longer matches the export an overwrite is based on."""


class AppImportDestinationMismatchError(Exception):
    """The imported app's type does not belong in the destination the caller imports into."""

    def __init__(self, *, destination: AppImportDestination, app_mode: AppMode) -> None:
        super().__init__(f"An app of type {app_mode.value!r} cannot be imported into {destination.value}.")
        self.destination = destination
        self.app_mode = app_mode


class IsDraftWorkflowError(Exception):
    pass


class WorkflowNotFoundError(Exception):
    pass


class WorkflowIdFormatError(Exception):
    pass


TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_CODE = "trigger_workflow_service_mode_unavailable"
TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_MESSAGE = (
    "This workflow uses a trigger entry and cannot be invoked through Web App, Service API, OpenAPI, or MCP."
)


class TriggerWorkflowServiceModeUnavailableError(Exception):
    """Raised when a trigger-entry Workflow is invoked through a manual service surface."""

    error_code = TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_CODE

    def __init__(self) -> None:
        super().__init__(TRIGGER_WORKFLOW_SERVICE_MODE_UNAVAILABLE_MESSAGE)


class QuotaExceededError(ValueError):
    """Raised when billing quota is exceeded for a feature."""

    def __init__(self, feature: str, tenant_id: str, required: int):
        self.feature = feature
        self.tenant_id = tenant_id
        self.required = required
        super().__init__(f"Quota exceeded for feature '{feature}' (tenant: {tenant_id}). Required: {required}")


class TriggerNodeLimitExceededError(ValueError):
    """Raised when trigger node count exceeds the plan limit."""

    def __init__(self, count: int, limit: int):
        self.count = count
        self.limit = limit
        super().__init__(
            f"Trigger node count ({count}) exceeds the limit ({limit}) for your subscription plan. "
            f"Please upgrade your plan or reduce the number of trigger nodes."
        )
