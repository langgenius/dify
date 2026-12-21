from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import datetime

import httpx
from cachetools.func import ttl_cache
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from configs import dify_config
from enums import DeploymentEdition, WebAppAccessMode
from extensions.ext_redis import redis_client
from services.enterprise.base import (
    EnterpriseRequest,
    MCPIdentityRefreshError,
    MCPNoRefreshTokenError,
    MCPTokenError,
)
from services.entities.feature_entities import LicenseStatus
from services.errors.enterprise import (
    EnterpriseServiceError,
)

logger = logging.getLogger(__name__)

DEFAULT_WORKSPACE_JOIN_TIMEOUT_SECONDS = 1.0
APP_DELETABLE_TIMEOUT_SECONDS = 2.0
# License status cache configuration
LICENSE_STATUS_CACHE_KEY = "enterprise:license:status"
VALID_LICENSE_CACHE_TTL = 600  # 10 minutes — valid licenses are stable
INVALID_LICENSE_CACHE_TTL = 30  # 30 seconds — short so admin fixes are picked up quickly


PERMISSION_CHECK_MODES: frozenset[WebAppAccessMode] = frozenset(
    {WebAppAccessMode.PRIVATE, WebAppAccessMode.PRIVATE_ALL}
)


class WebAppSettings(BaseModel):
    access_mode: str = Field(
        description=f"Access mode for the web app. One of: {', '.join(m.value for m in WebAppAccessMode)}",
        default=WebAppAccessMode.PRIVATE.value,
        alias="accessMode",
    )


class WorkspacePermission(BaseModel):
    workspace_id: str = Field(
        description="The ID of the workspace.",
        alias="workspaceId",
    )
    allow_member_invite: bool = Field(
        description="Whether to allow members to invite new members to the workspace.",
        default=False,
        alias="allowMemberInvite",
    )
    allow_owner_transfer: bool = Field(
        description="Whether to allow owners to transfer ownership of the workspace.",
        default=False,
        alias="allowOwnerTransfer",
    )


class AppDeletability(BaseModel):
    """Whether no environment runs the app."""

    deletable: StrictBool


class DefaultWorkspaceJoinResult(BaseModel):
    """
    Result of ensuring an account is a member of the enterprise default workspace.

    - joined=True is idempotent (already a member also returns True)
    - joined=False means enterprise default workspace is not configured or invalid/archived
    """

    workspace_id: str = Field(default="", alias="workspaceId")
    joined: bool
    message: str

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _check_workspace_id_when_joined(self) -> DefaultWorkspaceJoinResult:
        if self.joined and not self.workspace_id:
            raise ValueError("workspace_id must be non-empty when joined is True")
        return self


def try_join_default_workspace(account_id: str) -> None:
    """
    Enterprise-only side-effect: ensure account is a member of the default workspace.

    This is a best-effort integration. Failures must not block user registration.
    """

    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
        return

    try:
        result = EnterpriseService.join_default_workspace(account_id=account_id)
        if result.joined:
            logger.info(
                "Joined enterprise default workspace for account %s (workspace_id=%s)",
                account_id,
                result.workspace_id,
            )
        else:
            logger.info(
                "Skipped joining enterprise default workspace for account %s (message=%s)",
                account_id,
                result.message,
            )
    except Exception:
        logger.warning("Failed to join enterprise default workspace for account %s", account_id, exc_info=True)


class EnterpriseService:
    @classmethod
    @ttl_cache(ttl=5)
    def get_info(cls):
        return cls.get_uncached_info()

    @classmethod
    def get_uncached_info(cls):
        """Read current enterprise state for write admission decisions."""
        return EnterpriseRequest.send_request("GET", "/info")

    @classmethod
    def get_workspace_info(cls, tenant_id: str):
        return EnterpriseRequest.send_request("GET", f"/workspace/{tenant_id}/info")

    @classmethod
    def issue_mcp_token(
        cls,
        user_id: str,
        tenant_id: str,
        app_id: str | None,
        audience: str,
        user_type: str = "account",
    ) -> tuple[str, int]:
        """Mint a short-lived SSO id_token (or OAuth2 access_token) representing
        the calling Dify user, audience-scoped to the given MCP server identifier.

        Used by MCPTool.invoke_remote_mcp_tool to stamp the
        X-Dify-SSO-Token header on outbound MCP requests when the
        provider's identity_mode is set to "idp_token".

        Returns:
            (token, expires_at_unix_seconds)

        Raises:
            MCPNoRefreshTokenError: user has no stored SSO refresh_token on the
                enterprise side; surface to the workflow as "please log in via SSO".
            MCPIdentityRefreshError: enterprise tried to refresh against the IdP
                and the IdP rejected (revoked/expired session).
            MCPTokenError: any other failure of the enterprise endpoint.
        """
        try:
            response = EnterpriseRequest.send_request(
                "POST",
                "/mcp/issue-token",
                json={
                    "user_id": user_id,
                    "tenant_id": tenant_id,
                    "app_id": app_id or "",
                    "audience": audience,
                    "user_type": user_type,
                },
            )
        except EnterpriseServiceError as e:
            # The HTTP-status subclasses (400/401/403/404) inherit directly
            # from EnterpriseServiceError, not EnterpriseAPIError, so we
            # must catch the base class to route them all.
            status = getattr(e, "status_code", None)
            if status == 401:
                # Enterprise side returns 401 when the IdP rejected the refresh.
                raise MCPIdentityRefreshError(str(e) or "identity refresh failed; please re-authenticate") from e
            if status == 428:
                raise MCPNoRefreshTokenError(
                    str(e) or "user has no stored SSO refresh token; please re-authenticate"
                ) from e
            if status == 403:
                # 403 most often means the tenant isn't licensed for MCP
                # identity-forwarding. Surface as identity-refresh-failure so
                # the workflow halts loudly rather than retrying.
                raise MCPIdentityRefreshError(
                    str(e) or "enterprise refused to issue an MCP identity token (license or policy)"
                ) from e
            raise MCPTokenError(f"issue_mcp_token failed (status={status}): {e}") from e

        if not isinstance(response, dict):
            raise MCPTokenError("invalid response shape from enterprise /mcp/issue-token")

        token = response.get("token")
        expires_at = response.get("expires_at")
        # Accept int or float for expires_at (some clocks emit float
        # seconds-since-epoch). Reject bools explicitly because `bool` is
        # an `int` subclass in Python and would pass isinstance(_, int).
        if not isinstance(token, str) or not token:
            raise MCPTokenError(f"missing or non-string token in enterprise response: {response!r}")
        if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
            raise MCPTokenError(f"missing or non-numeric expires_at in enterprise response: {response!r}")
        return token, int(expires_at)

    @classmethod
    def verify_mcp_identity_token(cls, token: str, app_id: str) -> str:
        try:
            response = EnterpriseRequest.send_request(
                "POST",
                "/mcp/verify-token",
                json={"token": token, "app_id": app_id},
            )
        except EnterpriseServiceError as e:
            raise MCPTokenError(str(e) or "forwarded identity verification failed") from e
        except (httpx.HTTPError, ValueError) as e:
            raise MCPTokenError(f"Enterprise API request failed: {type(e).__name__}: {e}") from e

        email = response.get("email") if isinstance(response, dict) else None
        if not isinstance(email, str) or not email:
            raise MCPTokenError("invalid response shape from enterprise /mcp/verify-token")
        return email

    @classmethod
    def initiate_device_flow_sso(cls, signed_state: str) -> dict:
        return EnterpriseRequest.send_request(
            "POST",
            "/device-flow/sso-initiate",
            json={"signed_state": signed_state},
            raise_for_status=True,
        )

    @classmethod
    def join_default_workspace(cls, *, account_id: str) -> DefaultWorkspaceJoinResult:
        """
        Call enterprise inner API to add an account to the default workspace.

        NOTE: EnterpriseRequest.base_url is expected to already include the `/inner/api` prefix,
        so the endpoint here is `/default-workspace/members`.
        """

        # Ensure we are sending a UUID-shaped string (enterprise side validates too).
        try:
            uuid.UUID(account_id)
        except ValueError as e:
            raise ValueError(f"account_id must be a valid UUID: {account_id}") from e

        data = EnterpriseRequest.send_request(
            "POST",
            "/default-workspace/members",
            json={"account_id": account_id},
            timeout=DEFAULT_WORKSPACE_JOIN_TIMEOUT_SECONDS,
        )
        if not isinstance(data, dict):
            raise ValueError("Invalid response format from enterprise default workspace API")
        if "joined" not in data or "message" not in data:
            raise ValueError("Invalid response payload from enterprise default workspace API")
        return DefaultWorkspaceJoinResult.model_validate(data)

    @classmethod
    def is_app_deletable(cls, app_id: str) -> bool:
        """Whether the app is deployed, or being deployed, to no environment."""
        response = EnterpriseRequest.send_request(
            "POST",
            "/app-deploy/lifecycle/app-deletable",
            json={"appId": app_id},
            timeout=APP_DELETABLE_TIMEOUT_SECONDS,
        )
        return AppDeletability.model_validate(response).deletable

    @classmethod
    def get_app_sso_settings_last_update_time(cls) -> datetime:
        data = EnterpriseRequest.send_request("GET", "/sso/app/last-update-time")
        if not data:
            raise ValueError("No data found.")
        try:
            # parse the UTC timestamp from the response
            return datetime.fromisoformat(data)
        except ValueError as e:
            raise ValueError(f"Invalid date format: {data}") from e

    @classmethod
    def get_workspace_sso_settings_last_update_time(cls) -> datetime:
        data = EnterpriseRequest.send_request("GET", "/sso/workspace/last-update-time")
        if not data:
            raise ValueError("No data found.")
        try:
            # parse the UTC timestamp from the response
            return datetime.fromisoformat(data)
        except ValueError as e:
            raise ValueError(f"Invalid date format: {data}") from e

    class WorkspacePermissionService:
        @classmethod
        def get_permission(cls, workspace_id: str):
            if not workspace_id:
                raise ValueError("workspace_id must be provided.")
            data = EnterpriseRequest.send_request("GET", f"/workspaces/{workspace_id}/permission")
            if not data or "permission" not in data:
                raise ValueError("No data found.")
            return WorkspacePermission.model_validate(data["permission"])

    class WebAppAuth:
        @classmethod
        def is_user_allowed_to_access_webapp(cls, user_id: str, app_id: str) -> bool:
            """Return only explicit permission decisions, including for callers outside the policy gateway."""
            params = {"userId": user_id, "appId": app_id}
            data = EnterpriseRequest.send_request("GET", "/webapp/permission", params=params)

            if not isinstance(data, dict) or not isinstance(result := data.get("result"), bool):
                raise EnterpriseServiceError("Invalid Web App permission response.")
            return result

        @classmethod
        def batch_is_user_allowed_to_access_webapps(cls, user_id: str, app_ids: list[str]):
            if not app_ids:
                return {}
            body = {"userId": user_id, "appIds": app_ids}
            data = EnterpriseRequest.send_request("POST", "/webapp/permission/batch", json=body)
            if not data:
                raise ValueError("No data found.")
            return data.get("permissions", {})

        @classmethod
        def get_app_access_mode_by_id(cls, app_id: str) -> WebAppSettings:
            if not app_id:
                raise ValueError("app_id must be provided.")
            params = {"appId": app_id}
            data = EnterpriseRequest.send_request("GET", "/webapp/access-mode/id", params=params)
            if not data:
                raise EnterpriseServiceError("No data found.")
            return WebAppSettings.model_validate(data)

        @classmethod
        def batch_get_app_access_mode_by_id(cls, app_ids: list[str]) -> dict[str, WebAppSettings]:
            if not app_ids:
                return {}
            body = {"appIds": app_ids}
            data: dict[str, str] = EnterpriseRequest.send_request("POST", "/webapp/access-mode/batch/id", json=body)
            if not data:
                raise ValueError("No data found.")

            if not isinstance(data["accessModes"], dict):
                raise ValueError("Invalid data format.")

            ret = {}
            for key, value in data["accessModes"].items():
                curr = WebAppSettings()
                curr.access_mode = value
                ret[key] = curr

            return ret

        @classmethod
        def get_app_allowed_subjects(cls, app_id: str) -> object:
            return EnterpriseRequest.send_request("GET", "/webapp/subjects", params={"appId": app_id})

        @classmethod
        def update_app_access_mode(
            cls, app_id: str, access_mode: str, *, group_ids: Sequence[str] = (), member_ids: Sequence[str] = ()
        ) -> None:
            """Save the mode; for private apps also replace the groups and members let in."""
            if not app_id:
                raise ValueError("app_id must be provided.")
            allowed = {
                WebAppAccessMode.PUBLIC,
                WebAppAccessMode.PRIVATE,
                WebAppAccessMode.PRIVATE_ALL,
                WebAppAccessMode.SSO_VERIFIED,
            }
            if access_mode not in allowed:
                raise ValueError(f"access_mode must be one of: {', '.join(m.value for m in allowed)}")

            subjects = [
                *({"subjectId": group_id, "subjectType": "group"} for group_id in group_ids),
                *({"subjectId": member_id, "subjectType": "account"} for member_id in member_ids),
            ]
            data: dict[str, object] = {"appId": app_id, "accessMode": access_mode}
            if subjects:
                data["subjects"] = subjects

            EnterpriseRequest.send_request("POST", "/webapp/access-mode", json=data)

        @classmethod
        def cleanup_webapp(cls, app_id: str):
            if not app_id:
                raise ValueError("app_id must be provided.")

            params = {"appId": app_id}
            EnterpriseRequest.send_request("DELETE", "/webapp/clean", params=params)

        @classmethod
        def list_externally_accessible_apps(
            cls,
            *,
            page: int,
            limit: int,
            mode: str | None = None,
            name: str | None = None,
        ) -> dict:
            """Call EE InnerListExternallyAccessibleApps; returns raw camelCase response.

            Response shape: ``{"data": [{"appId", "tenantId", "mode", "name", "updatedAt"}],
            "total": int, "hasMore": bool}``.
            """
            body: dict[str, str | int] = {"page": page, "limit": limit}
            if mode is not None:
                body["mode"] = mode
            if name is not None:
                body["name"] = name
            return EnterpriseRequest.send_request(
                "POST",
                "/webapp/externally-accessible-apps",
                json=body,
                timeout=5.0,
            )

    @classmethod
    def get_cached_license_status(cls) -> LicenseStatus | None:
        """Get enterprise license status with Redis caching to reduce HTTP calls.

        Caches valid statuses (active/expiring) for 10 minutes and invalid statuses
        (inactive/expired/lost) for 30 seconds.  The shorter TTL for invalid statuses
        balances prompt license-fix detection against DoS mitigation — without
        caching, every request on an expired license would hit the enterprise API.

        Returns:
            LicenseStatus enum value, or None outside the Enterprise edition or when unreachable.
        """
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
            return None

        cached = cls._read_cached_license_status()
        if cached is not None:
            return cached

        return cls._fetch_and_cache_license_status()

    @classmethod
    def _read_cached_license_status(cls) -> LicenseStatus | None:
        """Read license status from Redis cache, returning None on miss or failure."""
        try:
            raw = redis_client.get(LICENSE_STATUS_CACHE_KEY)
            if raw:
                value = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                return LicenseStatus(value)
        except Exception:
            logger.debug("Failed to read license status from cache", exc_info=True)
        return None

    @classmethod
    def _fetch_and_cache_license_status(cls) -> LicenseStatus | None:
        """Fetch license status from enterprise API and cache the result."""
        try:
            info = cls.get_info()
            license_info = info.get("License")
            if not license_info:
                return None

            status = LicenseStatus(license_info.get("status", LicenseStatus.INACTIVE))
            ttl = (
                VALID_LICENSE_CACHE_TTL
                if status in (LicenseStatus.ACTIVE, LicenseStatus.EXPIRING)
                else INVALID_LICENSE_CACHE_TTL
            )
            try:
                redis_client.setex(LICENSE_STATUS_CACHE_KEY, ttl, status)
            except Exception:
                logger.debug("Failed to cache license status", exc_info=True)
            return status
        except Exception:
            logger.debug("Failed to fetch enterprise license status", exc_info=True)
        return None
