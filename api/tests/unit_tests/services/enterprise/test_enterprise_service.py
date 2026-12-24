"""Unit tests for enterprise service integrations.

Covers:
- Default workspace auto-join behavior
- License status caching (get_cached_license_status)
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from unittest.mock import patch

import httpx
import pytest

from enums import DeploymentEdition
from services.enterprise.base import MCPIdentityRefreshError, MCPNoRefreshTokenError, MCPTokenError
from services.enterprise.enterprise_service import (
    DefaultWorkspaceJoinResult,
    EnterpriseService,
    WebAppSettings,
    WorkspacePermission,
    try_join_default_workspace,
)
from services.entities.feature_entities import LicenseStatus
from services.errors.enterprise import (
    EnterpriseAPIError,
    EnterpriseAPIForbiddenError,
    EnterpriseAPIUnauthorizedError,
    EnterpriseServiceError,
)

MODULE = "services.enterprise.enterprise_service"


class TestEnterpriseServiceInfo:
    def test_get_info_delegates_and_caches(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"version": "1.0"}
            result = EnterpriseService.get_info()
            assert EnterpriseService.get_info() == result

        req.send_request.assert_called_once_with("GET", "/info")
        assert result == {"version": "1.0"}

    def test_get_workspace_info_delegates(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"name": "ws"}
            result = EnterpriseService.get_workspace_info("tenant-1")

        req.send_request.assert_called_once_with("GET", "/workspace/tenant-1/info")
        assert result == {"name": "ws"}


@pytest.mark.parametrize(
    ("get_last_update_time", "endpoint"),
    [
        (EnterpriseService.get_app_sso_settings_last_update_time, "/sso/app/last-update-time"),
        (EnterpriseService.get_workspace_sso_settings_last_update_time, "/sso/workspace/last-update-time"),
    ],
    ids=["app", "workspace"],
)
class TestSsoSettingsLastUpdateTime:
    @pytest.mark.parametrize(
        ("response", "expected"),
        [
            ("2025-01-15T10:30:00+00:00", datetime(2025, 1, 15, 10, 30, tzinfo=UTC)),
            ("2025-06-01T00:00:00+00:00", datetime(2025, 6, 1, tzinfo=UTC)),
        ],
    )
    def test_parses_valid_timestamp(
        self, get_last_update_time: Callable[[], datetime], endpoint: str, response: str, expected: datetime
    ) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = response
            result = get_last_update_time()

        assert result == expected
        req.send_request.assert_called_once_with("GET", endpoint)

    @pytest.mark.parametrize(
        ("response", "message"),
        [("", "No data found"), (None, "No data found"), ("not-a-date", "Invalid date format: not-a-date")],
    )
    def test_rejects_unusable_response(
        self, get_last_update_time: Callable[[], datetime], endpoint: str, response: str | None, message: str
    ) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = response
            with pytest.raises(ValueError, match=message):
                get_last_update_time()

        req.send_request.assert_called_once_with("GET", endpoint)


class TestWorkspacePermissionService:
    def test_raises_on_empty_workspace_id(self) -> None:
        with pytest.raises(ValueError, match="workspace_id must be provided"):
            EnterpriseService.WorkspacePermissionService.get_permission("")

    @pytest.mark.parametrize("response", [None, {"other": "data"}])
    def test_raises_on_missing_permission(self, response: dict[str, str] | None) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = response
            with pytest.raises(ValueError, match="No data found"):
                EnterpriseService.WorkspacePermissionService.get_permission("ws-1")

    def test_returns_parsed_permission(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {
                "permission": {
                    "workspaceId": "ws-1",
                    "allowMemberInvite": True,
                    "allowOwnerTransfer": False,
                }
            }
            result = EnterpriseService.WorkspacePermissionService.get_permission("ws-1")

        req.send_request.assert_called_once_with("GET", "/workspaces/ws-1/permission")
        assert isinstance(result, WorkspacePermission)
        assert result.workspace_id == "ws-1"
        assert result.allow_member_invite is True
        assert result.allow_owner_transfer is False


class TestWebAppAuth:
    @pytest.mark.parametrize("allowed", [True, False])
    def test_is_user_allowed_returns_result_field(self, allowed: bool) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"result": allowed}
            assert EnterpriseService.WebAppAuth.is_user_allowed_to_access_webapp("u1", "a1") is allowed

        req.send_request.assert_called_once_with("GET", "/webapp/permission", params={"userId": "u1", "appId": "a1"})

    @pytest.mark.parametrize("response", [{}, None, [], {"result": None}, {"result": "false"}, {"result": 1}])
    def test_is_user_allowed_rejects_invalid_decisions(self, monkeypatch: pytest.MonkeyPatch, response: object) -> None:
        monkeypatch.setattr(f"{MODULE}.EnterpriseRequest.send_request", lambda *_args, **_kwargs: response)
        with pytest.raises(EnterpriseServiceError):
            EnterpriseService.WebAppAuth.is_user_allowed_to_access_webapp("u1", "a1")

    def test_batch_is_user_allowed_returns_empty_for_no_apps(self) -> None:
        assert EnterpriseService.WebAppAuth.batch_is_user_allowed_to_access_webapps("u1", []) == {}

    def test_batch_is_user_allowed_returns_each_decision(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"permissions": {"a1": True, "a2": False}}
            result = EnterpriseService.WebAppAuth.batch_is_user_allowed_to_access_webapps("u1", ["a1", "a2"])

        assert result == {"a1": True, "a2": False}
        req.send_request.assert_called_once_with(
            "POST", "/webapp/permission/batch", json={"userId": "u1", "appIds": ["a1", "a2"]}
        )

    def test_batch_is_user_allowed_raises_on_empty_response(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = None
            with pytest.raises(ValueError, match="No data found"):
                EnterpriseService.WebAppAuth.batch_is_user_allowed_to_access_webapps("u1", ["a1"])

    def test_get_app_access_mode_raises_on_empty_app_id(self) -> None:
        with pytest.raises(ValueError, match="app_id must be provided"):
            EnterpriseService.WebAppAuth.get_app_access_mode_by_id("")

    def test_get_app_access_mode_returns_settings(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"accessMode": "public"}
            result = EnterpriseService.WebAppAuth.get_app_access_mode_by_id("a1")

        req.send_request.assert_called_once_with("GET", "/webapp/access-mode/id", params={"appId": "a1"})
        assert isinstance(result, WebAppSettings)
        assert result.access_mode == "public"

    def test_get_app_access_mode_raises_service_error_on_empty_response(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = None
            with pytest.raises(EnterpriseServiceError, match="No data found"):
                EnterpriseService.WebAppAuth.get_app_access_mode_by_id("a1")

    def test_batch_get_returns_empty_for_no_apps(self) -> None:
        assert EnterpriseService.WebAppAuth.batch_get_app_access_mode_by_id([]) == {}

    def test_batch_get_maps_access_modes(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"accessModes": {"a1": "public", "a2": "private"}}
            result = EnterpriseService.WebAppAuth.batch_get_app_access_mode_by_id(["a1", "a2"])

        req.send_request.assert_called_once_with("POST", "/webapp/access-mode/batch/id", json={"appIds": ["a1", "a2"]})
        assert result["a1"].access_mode == "public"
        assert result["a2"].access_mode == "private"

    def test_batch_get_raises_on_invalid_format(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"accessModes": "not-a-dict"}
            with pytest.raises(ValueError, match="Invalid data format"):
                EnterpriseService.WebAppAuth.batch_get_app_access_mode_by_id(["a1"])

    def test_update_access_mode_raises_on_empty_app_id(self) -> None:
        with pytest.raises(ValueError, match="app_id must be provided"):
            EnterpriseService.WebAppAuth.update_app_access_mode("", "public")

    def test_update_access_mode_raises_on_invalid_mode(self) -> None:
        with pytest.raises(ValueError, match="access_mode must be"):
            EnterpriseService.WebAppAuth.update_app_access_mode("a1", "invalid")

    def test_update_access_mode_accepts_sso_verified(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"message": "success"}
            EnterpriseService.WebAppAuth.update_app_access_mode("a1", "sso_verified")

        req.send_request.assert_called_once_with(
            "POST", "/webapp/access-mode", json={"appId": "a1", "accessMode": "sso_verified"}
        )

    def test_update_access_mode_sends_the_allowed_groups_and_members(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"message": "success"}
            EnterpriseService.WebAppAuth.update_app_access_mode("a1", "private", group_ids=["g1"], member_ids=["m1"])

        req.send_request.assert_called_once_with(
            "POST",
            "/webapp/access-mode",
            json={
                "appId": "a1",
                "accessMode": "private",
                "subjects": [
                    {"subjectId": "g1", "subjectType": "group"},
                    {"subjectId": "m1", "subjectType": "account"},
                ],
            },
        )

    def test_cleanup_webapp_raises_on_empty_app_id(self) -> None:
        with pytest.raises(ValueError, match="app_id must be provided"):
            EnterpriseService.WebAppAuth.cleanup_webapp("")

    def test_cleanup_webapp_delegates(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            EnterpriseService.WebAppAuth.cleanup_webapp("a1")

        req.send_request.assert_called_once_with("DELETE", "/webapp/clean", params={"appId": "a1"})

    def test_list_externally_accessible_apps_minimal_call(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"data": list[object](), "total": 0, "hasMore": False}
            result = EnterpriseService.WebAppAuth.list_externally_accessible_apps(page=1, limit=10)

        assert result == {"data": [], "total": 0, "hasMore": False}
        req.send_request.assert_called_once_with(
            "POST",
            "/webapp/externally-accessible-apps",
            json={"page": 1, "limit": 10},
            timeout=5.0,
        )

    def test_list_externally_accessible_apps_with_filters(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"data": list[object](), "total": 0, "hasMore": False}
            EnterpriseService.WebAppAuth.list_externally_accessible_apps(page=2, limit=5, mode="workflow", name="alpha")

        req.send_request.assert_called_once_with(
            "POST",
            "/webapp/externally-accessible-apps",
            json={"page": 2, "limit": 5, "mode": "workflow", "name": "alpha"},
            timeout=5.0,
        )


class TestJoinDefaultWorkspace:
    def test_join_default_workspace_success(self) -> None:
        account_id = "11111111-1111-1111-1111-111111111111"
        response = {"workspace_id": "22222222-2222-2222-2222-222222222222", "joined": True, "message": "ok"}

        with patch("services.enterprise.enterprise_service.EnterpriseRequest.send_request") as mock_send_request:
            mock_send_request.return_value = response

            result = EnterpriseService.join_default_workspace(account_id=account_id)

            assert isinstance(result, DefaultWorkspaceJoinResult)
            assert result.workspace_id == response["workspace_id"]
            assert result.joined is True
            assert result.message == "ok"

            mock_send_request.assert_called_once_with(
                "POST",
                "/default-workspace/members",
                json={"account_id": account_id},
                timeout=1.0,
            )

    def test_join_default_workspace_invalid_response_format_raises(self) -> None:
        account_id = "11111111-1111-1111-1111-111111111111"

        with patch("services.enterprise.enterprise_service.EnterpriseRequest.send_request") as mock_send_request:
            mock_send_request.return_value = "not-a-dict"

            with pytest.raises(ValueError, match="Invalid response format"):
                EnterpriseService.join_default_workspace(account_id=account_id)

    def test_join_default_workspace_invalid_account_id_raises(self) -> None:
        with pytest.raises(ValueError, match="account_id must be a valid UUID: not\\-a\\-uuid"):
            EnterpriseService.join_default_workspace(account_id="not-a-uuid")

    def test_join_default_workspace_missing_required_fields_raises(self) -> None:
        account_id = "11111111-1111-1111-1111-111111111111"
        response = {"workspace_id": "", "message": "ok"}  # missing "joined"

        with patch("services.enterprise.enterprise_service.EnterpriseRequest.send_request") as mock_send_request:
            mock_send_request.return_value = response

            with pytest.raises(ValueError, match="Invalid response payload"):
                EnterpriseService.join_default_workspace(account_id=account_id)

    def test_join_default_workspace_joined_without_workspace_id_raises(self) -> None:
        with pytest.raises(ValueError, match="workspace_id must be non-empty when joined is True"):
            DefaultWorkspaceJoinResult(workspace_id="", joined=True, message="ok")


class TestTryJoinDefaultWorkspace:
    @pytest.fixture(autouse=True)
    def _enterprise_edition(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

    def test_try_join_default_workspace_non_enterprise_edition_noop(
        self, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        with patch("services.enterprise.enterprise_service.EnterpriseService.join_default_workspace") as mock_join:
            try_join_default_workspace("11111111-1111-1111-1111-111111111111")

            mock_join.assert_not_called()

    @pytest.mark.parametrize(
        ("result", "message"),
        [
            (
                DefaultWorkspaceJoinResult(
                    workspace_id="22222222-2222-2222-2222-222222222222", joined=True, message="ok"
                ),
                "Joined enterprise default workspace for account 11111111-1111-1111-1111-111111111111 "
                "(workspace_id=22222222-2222-2222-2222-222222222222)",
            ),
            (
                DefaultWorkspaceJoinResult(workspace_id="", joined=False, message="no default workspace configured"),
                "Skipped joining enterprise default workspace for account 11111111-1111-1111-1111-111111111111 "
                "(message=no default workspace configured)",
            ),
        ],
        ids=["joined", "skipped"],
    )
    def test_try_join_default_workspace_logs_the_outcome(
        self, caplog: pytest.LogCaptureFixture, result: DefaultWorkspaceJoinResult, message: str
    ) -> None:
        caplog.set_level(logging.INFO, logger=MODULE)
        with patch("services.enterprise.enterprise_service.EnterpriseService.join_default_workspace") as mock_join:
            mock_join.return_value = result

            try_join_default_workspace("11111111-1111-1111-1111-111111111111")

            mock_join.assert_called_once_with(account_id="11111111-1111-1111-1111-111111111111")
        assert caplog.record_tuples == [(MODULE, logging.INFO, message)]

    def test_try_join_default_workspace_api_failure_soft_fails(self, caplog: pytest.LogCaptureFixture) -> None:
        account_id = "11111111-1111-1111-1111-111111111111"

        with patch("services.enterprise.enterprise_service.EnterpriseService.join_default_workspace") as mock_join:
            mock_join.side_effect = Exception("network failure")

            # Should not raise
            try_join_default_workspace(account_id)

            mock_join.assert_called_once_with(account_id=account_id)
        assert caplog.record_tuples == [
            (MODULE, logging.WARNING, f"Failed to join enterprise default workspace for account {account_id}")
        ]

    def test_try_join_default_workspace_invalid_account_id_soft_fails(self) -> None:
        # Should not raise even though UUID parsing fails inside join_default_workspace
        try_join_default_workspace("not-a-uuid")


# ---------------------------------------------------------------------------
# get_cached_license_status
# ---------------------------------------------------------------------------

_EE_SVC = "services.enterprise.enterprise_service"


class TestGetCachedLicenseStatus:
    """Tests for EnterpriseService.get_cached_license_status."""

    @pytest.fixture(autouse=True)
    def _enterprise_edition(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

    def test_returns_none_outside_enterprise_edition(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        assert EnterpriseService.get_cached_license_status() is None

    def test_cache_hit_returns_license_status_enum(self) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.return_value = b"active"

            result = EnterpriseService.get_cached_license_status()

            assert result == LicenseStatus.ACTIVE
            assert isinstance(result, LicenseStatus)
            mock_get_info.assert_not_called()

    @pytest.mark.parametrize(
        ("status", "ttl"),
        [("active", 600), ("expiring", 600), ("inactive", 30), ("expired", 30), ("lost", 30)],
    )
    def test_cache_miss_fetches_api_and_caches_status(self, status: str, ttl: int) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.return_value = None
            mock_get_info.return_value = {"License": {"status": status}}

            result = EnterpriseService.get_cached_license_status()

            assert result == LicenseStatus(status)
            mock_redis.get.assert_called_once_with("enterprise:license:status")
            mock_redis.setex.assert_called_once_with("enterprise:license:status", ttl, LicenseStatus(status))

    def test_redis_read_failure_falls_through_to_api(self) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.side_effect = ConnectionError("redis down")
            mock_get_info.return_value = {"License": {"status": "active"}}

            result = EnterpriseService.get_cached_license_status()

            assert result == LicenseStatus.ACTIVE
            mock_get_info.assert_called_once()

    def test_redis_write_failure_still_returns_status(self) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.return_value = None
            mock_redis.setex.side_effect = ConnectionError("redis down")
            mock_get_info.return_value = {"License": {"status": "expiring"}}

            result = EnterpriseService.get_cached_license_status()

            assert result == LicenseStatus.EXPIRING

    def test_api_failure_returns_none(self) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.return_value = None
            mock_get_info.side_effect = Exception("network failure")

            assert EnterpriseService.get_cached_license_status() is None

    def test_api_returns_no_license_info(self) -> None:
        with (
            patch(f"{_EE_SVC}.redis_client") as mock_redis,
            patch.object(EnterpriseService, "get_info") as mock_get_info,
        ):
            mock_redis.get.return_value = None
            mock_get_info.return_value = dict[str, object]()  # no "License" key

            assert EnterpriseService.get_cached_license_status() is None
            mock_redis.setex.assert_not_called()


class TestIssueMCPToken:
    """Coverage for EnterpriseService.issue_mcp_token (M2).

    The function wraps `POST /inner/api/mcp/issue-token` and must map
    EnterpriseServiceError subclasses to MCP-typed errors so the workflow
    layer can halt with a precise message instead of leaking transport text.
    """

    @staticmethod
    def _call() -> tuple[str, int]:
        return EnterpriseService.issue_mcp_token(
            user_id="user-uuid",
            tenant_id="tenant-uuid",
            app_id="app-uuid",
            audience="https://mcp.example.com/mcp/",
        )

    def test_happy_path_returns_token_and_expiry(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"token": "abc.def.ghi", "expires_at": 1900000000}
            token, exp = self._call()

        assert token == "abc.def.ghi"
        assert exp == 1900000000
        req.send_request.assert_called_once_with(
            "POST",
            "/mcp/issue-token",
            json={
                "user_id": "user-uuid",
                "tenant_id": "tenant-uuid",
                "app_id": "app-uuid",
                "audience": "https://mcp.example.com/mcp/",
                "user_type": "account",
            },
        )

    def test_end_user_type_is_forwarded(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"token": "t", "expires_at": 1900000000}
            EnterpriseService.issue_mcp_token(
                user_id="end-user-uuid",
                tenant_id="tenant-uuid",
                app_id="app-uuid",
                audience="https://mcp.example.com/mcp/",
                user_type="end_user",
            )
        body = req.send_request.call_args.kwargs["json"]
        assert body["user_type"] == "end_user"
        assert body["app_id"] == "app-uuid"

    @pytest.mark.parametrize(
        ("error", "error_type", "message"),
        [
            # The IdP rejected the refresh.
            (
                EnterpriseAPIUnauthorizedError("refresh rejected by IdP"),
                MCPIdentityRefreshError,
                "refresh rejected by IdP",
            ),
            # 428 PreconditionRequired is what EE returns when there's no stored SSO refresh token for the user.
            (
                EnterpriseAPIError("user has not completed SSO", status_code=428),
                MCPNoRefreshTokenError,
                "user has not completed SSO",
            ),
            # The tenant is not licensed.
            (
                EnterpriseAPIForbiddenError("not licensed for MCP forwarding"),
                MCPIdentityRefreshError,
                "not licensed for MCP forwarding",
            ),
            (
                EnterpriseAPIError("upstream 502", status_code=502),
                MCPTokenError,
                "issue_mcp_token failed (status=502): upstream 502",
            ),
        ],
        ids=["401", "428", "403", "502"],
    )
    def test_enterprise_error_maps_to_mcp_error(
        self, error: EnterpriseServiceError, error_type: type[MCPTokenError], message: str
    ) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.side_effect = error
            with pytest.raises(MCPTokenError) as raised:
                self._call()

        assert type(raised.value) is error_type
        assert str(raised.value) == message

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            ("not-a-dict", "invalid response shape"),
            ({"expires_at": 1700000000}, "missing or non-string token"),
            # bool is a subclass of int, but it is not a timestamp.
            ({"token": "t", "expires_at": True}, "non-numeric expires_at"),
        ],
        ids=["not-a-dict", "no-token", "bool-expiry"],
    )
    def test_malformed_response_raises_token_error(self, response: str | dict[str, object], message: str) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = response
            with pytest.raises(MCPTokenError, match=message):
                self._call()

    def test_float_expires_at_is_accepted(self) -> None:
        """expires_at may arrive as float (time.time()) — must be coerced."""
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"token": "t", "expires_at": 1900000000.5}
            token, exp = self._call()
        assert token == "t"
        assert exp == 1900000000
        assert isinstance(exp, int)


class TestVerifyMCPIdentityToken:
    def test_returns_verified_email(self) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = {"email": "alice@example.com"}
            email = EnterpriseService.verify_mcp_identity_token("id.token.jwt", "app-uuid")

        assert email == "alice@example.com"
        req.send_request.assert_called_once_with(
            "POST",
            "/mcp/verify-token",
            json={"token": "id.token.jwt", "app_id": "app-uuid"},
        )

    @pytest.mark.parametrize(
        "error",
        [
            EnterpriseAPIUnauthorizedError("forwarded identity token is invalid or expired"),
            EnterpriseAPIError("workspace OIDC SSO is not configured", status_code=503),
        ],
    )
    def test_enterprise_rejection_maps_to_token_error_with_reason(self, error: EnterpriseServiceError) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.side_effect = error
            with pytest.raises(MCPTokenError, match=str(error)):
                EnterpriseService.verify_mcp_identity_token("id.token.jwt", "app-uuid")

    @pytest.mark.parametrize(
        "error",
        [
            httpx.ConnectError("connection refused"),
            httpx.ReadTimeout("timed out"),
            ValueError("Expecting value: line 1 column 1 (char 0)"),
        ],
    )
    def test_unreachable_or_non_json_enterprise_maps_to_token_error(self, error: Exception) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.side_effect = error
            with pytest.raises(MCPTokenError, match=type(error).__name__):
                EnterpriseService.verify_mcp_identity_token("id.token.jwt", "app-uuid")

    @pytest.mark.parametrize("response", ["not-a-dict", {}, {"email": ""}])
    def test_malformed_response_raises_token_error(self, response: object) -> None:
        with patch(f"{MODULE}.EnterpriseRequest") as req:
            req.send_request.return_value = response
            with pytest.raises(MCPTokenError, match="invalid response shape"):
                EnterpriseService.verify_mcp_identity_token("id.token.jwt", "app-uuid")
