import logging
from collections.abc import Callable
from unittest.mock import Mock, patch

import pytest
from werkzeug.exceptions import Forbidden

from enums import DeploymentEdition
from libs.workspace_permission import (
    check_workspace_member_invite_permission,
    check_workspace_owner_transfer_permission,
)
from services.enterprise.enterprise_service import WorkspacePermission


class TestWorkspacePermissionHelper:
    """Test workspace permission helper functions."""

    @patch("libs.workspace_permission.EnterpriseService")
    def test_community_edition_allows_invite(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """Community edition should always allow invitations without calling any service."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

        # Should not raise
        check_workspace_member_invite_permission("test-workspace-id")

        # EnterpriseService should NOT be called in community edition
        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_not_called()

    def test_community_edition_allows_transfer(self, config_overrides: Callable[..., None]) -> None:
        """Community edition should check billing plan but not call enterprise service."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

        # Should not raise
        check_workspace_owner_transfer_permission("test-workspace-id", owner_transfer_allowed=True)

    @patch("libs.workspace_permission.EnterpriseService")
    def test_enterprise_blocks_invite_when_disabled(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """Enterprise edition should block invitations when workspace policy is False."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

        mock_permission = WorkspacePermission(workspaceId="test-workspace-id", allowMemberInvite=False)
        mock_enterprise_service.WorkspacePermissionService.get_permission.return_value = mock_permission

        with pytest.raises(Forbidden, match="Workspace policy prohibits member invitations"):
            check_workspace_member_invite_permission("test-workspace-id")

        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_called_once_with("test-workspace-id")

    @patch("libs.workspace_permission.EnterpriseService")
    def test_enterprise_allows_invite_when_enabled(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """Enterprise edition should allow invitations when workspace policy is True."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

        mock_permission = WorkspacePermission(workspaceId="test-workspace-id", allowMemberInvite=True)
        mock_enterprise_service.WorkspacePermissionService.get_permission.return_value = mock_permission

        # Should not raise
        check_workspace_member_invite_permission("test-workspace-id")

        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_called_once_with("test-workspace-id")

    @patch("libs.workspace_permission.EnterpriseService")
    def test_billing_plan_blocks_transfer(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """SANDBOX billing plan should block owner transfer before checking enterprise policy."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        with pytest.raises(Forbidden, match="Your current plan does not allow workspace ownership transfer"):
            check_workspace_owner_transfer_permission("test-workspace-id", owner_transfer_allowed=False)

        # Enterprise service should NOT be called since billing plan already blocks
        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_not_called()

    @patch("libs.workspace_permission.EnterpriseService")
    def test_enterprise_blocks_transfer_when_disabled(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """Enterprise edition should block transfer when workspace policy is False."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        mock_permission = WorkspacePermission(workspaceId="test-workspace-id", allowOwnerTransfer=False)
        mock_enterprise_service.WorkspacePermissionService.get_permission.return_value = mock_permission

        with pytest.raises(Forbidden, match="Workspace policy prohibits ownership transfer"):
            check_workspace_owner_transfer_permission("test-workspace-id", owner_transfer_allowed=True)

        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_called_once_with("test-workspace-id")

    @patch("libs.workspace_permission.EnterpriseService")
    def test_enterprise_allows_transfer_when_both_enabled(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None]
    ) -> None:
        """Enterprise edition should allow transfer when both billing and workspace policy allow."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        mock_permission = WorkspacePermission(workspaceId="test-workspace-id", allowOwnerTransfer=True)
        mock_enterprise_service.WorkspacePermissionService.get_permission.return_value = mock_permission

        # Should not raise
        check_workspace_owner_transfer_permission("test-workspace-id", owner_transfer_allowed=True)

        mock_enterprise_service.WorkspacePermissionService.get_permission.assert_called_once_with("test-workspace-id")

    @patch("libs.workspace_permission.EnterpriseService")
    def test_enterprise_service_error_denies_invite(
        self, mock_enterprise_service: Mock, config_overrides: Callable[..., None], caplog: pytest.LogCaptureFixture
    ) -> None:
        """When the enterprise policy cannot be read, the invitation must be denied, not allowed."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

        # Simulate enterprise service error (e.g. HTTP 503, a timeout, or an unparsable payload)
        mock_enterprise_service.WorkspacePermissionService.get_permission.side_effect = Exception("Service unavailable")

        with (
            caplog.at_level(logging.WARNING, logger="libs.workspace_permission"),
            pytest.raises(Forbidden, match="Workspace policy could not be verified"),
        ):
            check_workspace_member_invite_permission("test-workspace-id")

        assert "Failed to check workspace invite permission for test-workspace-id" in caplog.text
        assert "denying the invitation" in caplog.text
