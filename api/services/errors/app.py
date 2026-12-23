from dataclasses import dataclass

from domain.app_quota import ResourceKind
from services.entities.app_list_entities import AppListMode


class ConsoleResourceLookupError(Exception):
    """A scoped resource lookup failed before the requested operation could proceed."""


class ConsoleAppNotFoundError(ConsoleResourceLookupError):
    """The App is absent or not visible to the caller."""


@dataclass(frozen=True, slots=True)
class ConsoleDisabledResourceIdentity:
    """Minimal display identity attached to a Console quota-disabled lookup error."""

    id: str
    name: str
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    can_export: bool | None = None


class ConsoleResourceQuotaDisabledError(ConsoleResourceLookupError):
    """A visible resource is locked by quota rather than missing."""

    def __init__(
        self,
        resource_type: ResourceKind = ResourceKind.APP,
        *,
        resource: ConsoleDisabledResourceIdentity | None = None,
        maintainer: str | None = None,
        bound_agent_id: str | None = None,
        bound_agent_creator: str | None = None,
    ) -> None:
        self.resource_type = resource_type
        self.resource = resource
        self.maintainer = maintainer
        self.bound_agent_id = bound_agent_id
        self.bound_agent_creator = bound_agent_creator
        super().__init__(f"{resource_type.capitalize()} disabled by quota")


class AppStillDeployedError(Exception):
    """The app is deployed, or being deployed, to an environment, which would lose its source."""


class AppDeploymentCheckError(Exception):
    """Whether the app is still deployed could not be determined."""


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


class AppImportListModeMismatchError(Exception):
    """The imported app is not one the app list the caller imports into shows."""

    def __init__(self, *, list_mode: AppListMode, app_mode: str) -> None:
        super().__init__(f"An app of type '{app_mode}' is not listed in mode '{list_mode}'.")
        self.list_mode = list_mode
        self.app_mode = app_mode


class IsDraftWorkflowError(Exception):
    pass


class WorkflowNotFoundError(Exception):
    pass


class WorkflowNotPublishedError(ValueError):
    """The app has no published workflow to run.

    A ValueError so surfaces that still map any ValueError keep their response.
    """

    def __init__(self) -> None:
        super().__init__("Workflow not published")


class WorkflowIdFormatError(Exception):
    pass


class PinnedWorkflowVersionNotAllowedError(Exception):
    """The workspace's plan runs only the current publication, not a chosen published version."""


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
