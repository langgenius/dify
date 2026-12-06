"""Tidy use cases: authorize the operation on the knowledge base, then forward it."""

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant
from services.knowledge_fs.tidy.contracts import (
    TidyAction,
    TidyFinding,
    TidyFindingFilter,
    TidyFindingPage,
    TidyGateway,
    TidyRetryResult,
    TidyScanFilter,
    TidyScanPage,
    TidySettings,
    TidySettingsChange,
    TidySummary,
)


class TidyService:
    def __init__(self, *, space_access: SpaceAccess, gateway: TidyGateway) -> None:
        self._space_access = space_access
        self._gateway = gateway

    def get_settings(self, *, context: RequestContext, control_space_id: str) -> TidySettings:
        """Read whether Tidy and its conflict detection are on, with the settings revision."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_TIDY_SETTINGS)
        return self._gateway.get_settings(grant=grant)

    def update_settings(
        self, *, context: RequestContext, control_space_id: str, change: TidySettingsChange
    ) -> TidySettings:
        """Switch Tidy or its conflict detection; KnowledgeFS refuses a stale revision."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.UPDATE_TIDY_SETTINGS)
        return self._gateway.update_settings(grant=grant, change=change)

    def get_summary(self, *, context: RequestContext, control_space_id: str) -> TidySummary:
        """Count findings by status and kind, and report scan progress."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_TIDY_SUMMARY)
        return self._gateway.get_summary(grant=grant)

    def list_findings(
        self, *, context: RequestContext, control_space_id: str, filters: TidyFindingFilter
    ) -> TidyFindingPage:
        """Return one page of the evidence pairs the caller may currently see."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_TIDY_FINDINGS)
        return self._gateway.list_findings(grant=grant, filters=filters)

    def list_scans(self, *, context: RequestContext, control_space_id: str, filters: TidyScanFilter) -> TidyScanPage:
        """Return one page of per-document scan records."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_TIDY_SCANS)
        return self._gateway.list_scans(grant=grant, filters=filters)

    def act_on_finding(
        self, *, context: RequestContext, control_space_id: str, finding_id: str, action: TidyAction
    ) -> TidyFinding:
        """Apply one version-checked action to a finding; a stale revision is a conflict."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.ACT_ON_TIDY_FINDING)
        return self._gateway.act_on_finding(grant=grant, finding_id=finding_id, action=action)

    def retry_scans(self, *, context: RequestContext, control_space_id: str) -> TidyRetryResult:
        """Resume the knowledge base's failed scans from their saved work."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.RETRY_TIDY_SCANS)
        return self._gateway.retry_scans(grant=grant)

    def _grant(self, context: RequestContext, control_space_id: str, operation: KnowledgeFSOperation) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=operation,
        )
