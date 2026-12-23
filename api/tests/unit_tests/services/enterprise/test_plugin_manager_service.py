"""Unit tests for PluginManagerService.

This module covers the pre-uninstall plugin hook behavior:
- Successful API call: no exception raised, correct request sent
- API failure: soft-fail (logs and does not re-raise)
"""

import logging
from unittest.mock import patch

import pytest
from httpx import HTTPStatusError, Request, Response

from configs import dify_config
from core.entities.plugin_credential_type import PluginCredentialType
from services.enterprise.plugin_manager_service import (
    CheckCredentialPolicyComplianceRequest,
    CredentialPolicyViolationError,
    PluginManagerService,
    PreUninstallPluginRequest,
)

MODULE = "services.enterprise.plugin_manager_service"


class TestTryPreUninstallPlugin:
    def test_try_pre_uninstall_plugin_success(self) -> None:
        body = PreUninstallPluginRequest(
            tenant_id="tenant-123",
            plugin_unique_identifier="com.example.my_plugin",
        )

        with patch(
            "services.enterprise.plugin_manager_service.EnterprisePluginManagerRequest.send_request"
        ) as mock_send_request:
            mock_send_request.return_value = dict[str, object]()

            PluginManagerService.try_pre_uninstall_plugin(body)

            mock_send_request.assert_called_once_with(
                "POST",
                "/pre-uninstall-plugin",
                json={"tenant_id": "tenant-123", "plugin_unique_identifier": "com.example.my_plugin"},
                timeout=dify_config.ENTERPRISE_REQUEST_TIMEOUT,
            )

    @pytest.mark.parametrize(
        ("error", "tenant_id", "plugin_id"),
        [
            (
                HTTPStatusError(
                    "502 Bad Gateway",
                    request=Request("POST", "https://example.com"),
                    response=Response(502),
                ),
                "tenant-456",
                "com.example.other_plugin",
            ),
            (ConnectionError("network unreachable"), "tenant-789", "com.example.failing_plugin"),
        ],
        ids=["http-error", "network-error"],
    )
    def test_try_pre_uninstall_plugin_soft_fails(
        self, caplog: pytest.LogCaptureFixture, error: Exception, tenant_id: str, plugin_id: str
    ) -> None:
        body = PreUninstallPluginRequest(
            tenant_id=tenant_id,
            plugin_unique_identifier=plugin_id,
        )

        with patch(
            "services.enterprise.plugin_manager_service.EnterprisePluginManagerRequest.send_request"
        ) as mock_send_request:
            mock_send_request.side_effect = error

            PluginManagerService.try_pre_uninstall_plugin(body)

            mock_send_request.assert_called_once_with(
                "POST",
                "/pre-uninstall-plugin",
                json={"tenant_id": tenant_id, "plugin_unique_identifier": plugin_id},
                timeout=dify_config.ENTERPRISE_REQUEST_TIMEOUT,
            )
        assert caplog.record_tuples == [
            (
                MODULE,
                logging.ERROR,
                f"failed to perform pre uninstall plugin hook. tenant_id: {tenant_id}, "
                f"plugin_unique_identifier: {plugin_id}",
            )
        ]


class TestCheckCredentialPolicyCompliance:
    def _request(
        self, cred_type: PluginCredentialType = PluginCredentialType.MODEL
    ) -> CheckCredentialPolicyComplianceRequest:
        return CheckCredentialPolicyComplianceRequest(
            dify_credential_id="cred-1", provider="openai", credential_type=cred_type
        )

    # The plugin manager expects 0 for model and 1 for tool credentials.
    @pytest.mark.parametrize(("cred_type", "number"), [(PluginCredentialType.MODEL, 0), (PluginCredentialType.TOOL, 1)])
    def test_passes_when_result_true(self, cred_type: PluginCredentialType, number: int) -> None:
        with patch(f"{MODULE}.EnterprisePluginManagerRequest") as req:
            req.send_request.return_value = {"result": True}
            PluginManagerService.check_credential_policy_compliance(self._request(cred_type))

        req.send_request.assert_called_once_with(
            "POST",
            "/check-credential-policy-compliance",
            json={"dify_credential_id": "cred-1", "provider": "openai", "credential_type": number},
        )

    @pytest.mark.parametrize(
        ("response", "message"),
        [({"result": False}, "Credentials not available"), ("not-a-dict", "error occurred"), ({}, "error occurred")],
    )
    def test_raises_violation_without_an_approval(self, response: str | dict[str, bool], message: str) -> None:
        with patch(f"{MODULE}.EnterprisePluginManagerRequest") as req:
            req.send_request.return_value = response
            with pytest.raises(CredentialPolicyViolationError, match=message):
                PluginManagerService.check_credential_policy_compliance(self._request())

    def test_raises_violation_on_api_exception(self) -> None:
        with patch(f"{MODULE}.EnterprisePluginManagerRequest") as req:
            req.send_request.side_effect = ConnectionError("network fail")
            with pytest.raises(CredentialPolicyViolationError, match="error occurred"):
                PluginManagerService.check_credential_policy_compliance(self._request())
