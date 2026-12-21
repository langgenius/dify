"""Explicit PAT admission domains and scope-availability reasons."""

from enum import StrEnum


class PersonalAccessTokenPolicy(StrEnum):
    RESOURCE_CALLS = "resource_calls"
    RESOURCE_DISCOVERY = "resource_discovery"
    WORKSPACE_OPERATIONS = "workspace_operations"
    WORKSPACE_DISCOVERY = "workspace_discovery"
    IDENTITY_DISCOVERY = "identity_discovery"


class PersonalAccessTokenResourceUnavailableReason(StrEnum):
    """Reason a saved PAT resource grant is currently unavailable.

    ``WORKSPACE_NOT_CURRENT`` applies only to ``app_deployment`` grants whose active
    workspace is not the caller's current Console workspace and does not count as an
    access issue.
    """

    ACCESS_REMOVED = "access_removed"
    WORKSPACE_MEMBER_DISABLED = "workspace_member_disabled"
    WORKSPACE_NOT_CURRENT = "workspace_not_current"


class PersonalAccessTokenWorkspaceUnavailableReason(StrEnum):
    """Reason a saved PAT workspace grant is currently unavailable."""

    NOT_A_MEMBER = "not_a_member"
    WORKSPACE_MEMBER_DISABLED = "workspace_member_disabled"
