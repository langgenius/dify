"""Framework-neutral failures owned by workspace application services."""


class WorkspaceApplicationError(Exception):
    """Base class for workspace use-case failures, mapped by transport adapters."""


class AccountAlreadyInTenantError(WorkspaceApplicationError):
    pass


class InvalidActionError(WorkspaceApplicationError):
    pass


class CannotOperateSelfError(WorkspaceApplicationError):
    pass


class MemberNotInTenantError(WorkspaceApplicationError):
    pass


class RoleAlreadyAssignedError(WorkspaceApplicationError):
    pass


class WorkSpaceNotAllowedCreateError(WorkspaceApplicationError):
    pass


class ActiveWorkspaceAlreadyExistsError(WorkspaceApplicationError):
    """The account already has at least one normal workspace with an active seat."""


class WorkspacesLimitExceededError(WorkspaceApplicationError):
    pass


class WorkspaceNotFoundError(WorkspaceApplicationError):
    pass


class WorkspaceIDConflictError(WorkspaceApplicationError):
    pass


class WorkspaceArchivedError(WorkspaceApplicationError):
    pass


class WorkspaceNotLinkedError(WorkspaceApplicationError):
    pass


class WorkspaceMemberDisabledError(WorkspaceApplicationError):
    """The account's seat in the target workspace is disabled."""


class WorkspaceOwnerNotFoundError(WorkspaceApplicationError):
    pass


class WorkspaceAlreadyHasOwnerError(WorkspaceApplicationError):
    """An owner cannot join a workspace that already has one."""


class WorkspacePostCommitNotificationError(WorkspaceApplicationError):
    """A workspace was committed, but its post-commit notification failed."""

    def __init__(self, workspace_id: str, cause: Exception) -> None:
        super().__init__(str(cause))
        self.workspace_id = workspace_id


class InvalidWorkspaceMemberRoleError(WorkspaceApplicationError):
    pass


class OwnerTransferSendIPLimitedError(WorkspaceApplicationError):
    """The caller IP exceeded the ownership-transfer email-send policy."""


class OwnerTransferSendRateLimitError(WorkspaceApplicationError):
    """Too many ownership-transfer confirmation messages were requested."""

    def __init__(self, retry_after_minutes: int) -> None:
        super().__init__("Too many ownership-transfer confirmation messages")
        self.retry_after_minutes = retry_after_minutes


class OwnerTransferVerificationLimitError(WorkspaceApplicationError):
    """Too many invalid ownership-transfer verification codes were submitted."""


class InvalidOwnerTransferTokenError(WorkspaceApplicationError):
    """The ownership-transfer token is missing or invalid."""


class InvalidOwnerTransferEmailError(WorkspaceApplicationError):
    """The ownership-transfer token belongs to another email address."""


class InvalidOwnerTransferCodeError(WorkspaceApplicationError):
    """The verification code does not match the ownership-transfer token."""


class PendingInvitationNotFoundError(WorkspaceApplicationError):
    """No live invitation exists for the email in this workspace."""


class WorkspaceInvitationQuotaError(WorkspaceApplicationError):
    def __init__(self, *, seats: bool = False) -> None:
        super().__init__("Workspace invitation quota exceeded")
        self.seats = seats


class WorkspaceMemberLicenseQuotaError(WorkspaceInvitationQuotaError):
    """The workspace member allowance in the license is exhausted."""
