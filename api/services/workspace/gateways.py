"""Adapters for workspace plans, features, files, member roles, and provisioning."""

import logging
import secrets
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from threading import Event, Thread
from typing import Protocol, override
from uuid import uuid4

import httpx
from redis import RedisError
from redis.exceptions import LockError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_fixed
from werkzeug.exceptions import Forbidden

from configs import dify_config
from core.entities.provider_entities import ProviderQuotaType
from enums import CloudPlan, DeploymentEdition
from enums.creator import CreatorUserRole
from enums.model_billing import ModelBillingSource, TenantTokenerIntegrationStatus
from events.tenant_event import tenant_was_created
from extensions.ext_redis import RedisClientWrapper
from libs.helper import RateLimiter, TokenManager
from libs.key_providers import generate_key_pair
from libs.workspace_permission import check_workspace_member_invite_permission
from machinery.context import RequestContext
from models.account import (
    AccountStatus,
    Tenant,
    TenantAccountRole,
    TenantPluginAutoUpgradeCategory,
)
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.account.adapters import RedisInvitationTokenStore
from services.account.contracts import TokenerSignupEnrollment
from services.account.signup_adapter import configured_signup_enrollment
from services.account_security_gateway import RedisAccountEmailSecurityGateway
from services.billing_service import BillingService
from services.credit_pool_service import CreditPoolService
from services.enterprise import rbac_service as enterprise_rbac_service
from services.enterprise.enterprise_service import EnterpriseService
from services.enterprise.rbac_service import RBACService
from services.entities.account_activation_entities import InvitationToken, PendingWorkspaceInvitation
from services.entities.account_entities import AccountSnapshot
from services.entities.upload_file import FileUploadActor
from services.errors.base import NoPermissionError
from services.errors.billing import BillingError
from services.errors.enterprise import EnterpriseAPIError
from services.errors.workspace import (
    InvalidWorkspaceMemberRoleError,
    OwnerTransferSendRateLimitError,
    WorkspaceInvitationQuotaError,
    WorkspaceMemberLicenseQuotaError,
)
from services.feature_service import FeatureService, ProviderCatalogBilling
from services.file_service import FileService
from services.plugin.plugin_auto_upgrade_service import PluginAutoUpgradeService
from services.rbac.contracts import ListOption
from services.system_feature_service import SystemFeatureService
from services.workspace.contracts import (
    CreatedWorkspace,
    EffectiveCreditPool,
    OwnerTransferToken,
    WorkspaceCreation,
    WorkspaceFeatures,
    WorkspaceMemberRemoval,
    WorkspaceMemberRole,
    WorkspaceMemberRoleSubject,
    WorkspaceMemberWrite,
    WorkspacePermission,
)
from services.workspace.member_service import WorkspaceMemberRoleResolver
from services.workspace.provisioning_service import WorkspaceQuotaGuard
from services.workspace.service import WorkspaceFeatureGateway, WorkspaceLogoGateway, WorkspacePlanGateway
from tasks.mail_invite_member_task import send_invite_member_mail_task
from tasks.mail_owner_transfer_task import (
    send_new_owner_transfer_notify_email_task,
    send_old_owner_transfer_notify_email_task,
    send_owner_transfer_confirm_task,
)

logger = logging.getLogger(__name__)
_WORKSPACE_QUOTA_LOCK_KEY = "workspace:creation:quota"
_WORKSPACE_QUOTA_LOCK_TIMEOUT_SECONDS = 60
_WORKSPACE_QUOTA_LOCK_BLOCKING_TIMEOUT_SECONDS = 300
_WORKSPACE_QUOTA_LOCK_RENEW_INTERVAL_SECONDS = 20
_WORKSPACE_QUOTA_LOCK_HEARTBEAT_JOIN_TIMEOUT_SECONDS = 2


def _is_transient_rbac_error(error: BaseException) -> bool:
    if isinstance(error, httpx.RequestError):
        return True
    return isinstance(error, EnterpriseAPIError) and (
        error.status_code == 429 or error.status_code is not None and error.status_code >= 500
    )


class WorkspaceIdentityGateway:
    """Materialize workspace identities for adapters that require the ORM model."""

    def __init__(self, *, workspaces: WorkspaceRepository) -> None:
        self._workspaces = workspaces

    def get_workspace(self, workspace_id: str) -> Tenant | None:
        return self._workspaces.get_model(workspace_id)


class WorkspaceOwnerTransferGateway(RedisAccountEmailSecurityGateway):
    def __init__(self, *, redis: RedisClientWrapper) -> None:
        super().__init__(
            redis=redis,
            email_send_ip_limit_per_minute=dify_config.EMAIL_SEND_IP_LIMIT_PER_MINUTE,
            verification_failure_limit=5,
            verification_lockout_duration=dify_config.OWNER_TRANSFER_LOCKOUT_DURATION,
            verification_key_prefix="owner_transfer_error_rate_limit",
        )
        self._send_limits = RateLimiter(
            prefix="owner_transfer_rate_limit", max_attempts=1, time_window=60, redis_client=redis
        )

    def send_confirmation(self, account: AccountSnapshot, workspace_name: str, language: str) -> str:
        if self._send_limits.is_rate_limited(account.email):
            raise OwnerTransferSendRateLimitError(int(self._send_limits.time_window / 60))
        code = "".join(str(secrets.randbelow(10)) for _ in range(6))
        token = self.issue_token(OwnerTransferToken(account.email, code, account.id))
        send_owner_transfer_confirm_task.delay(language=language, to=account.email, code=code, workspace=workspace_name)
        self._send_limits.increment_rate_limit(account.email)
        return token

    def read_token(self, token: str) -> OwnerTransferToken | None:
        data = TokenManager.get_token_data(token, "owner_transfer")
        if data is None or not isinstance(data.get("email"), str) or not isinstance(data.get("code"), str):
            return None
        return OwnerTransferToken(data["email"], data["code"], data.get("account_id"))

    def issue_token(self, token: OwnerTransferToken) -> str:
        return TokenManager.generate_token(
            account_id=token.account_id,
            email=token.email,
            token_type="owner_transfer",
            additional_data={"code": token.code},
        )

    def revoke_token(self, token: str) -> None:
        TokenManager.revoke_token(token, "owner_transfer")

    def notify(self, *, old_owner: AccountSnapshot, new_owner: AccountSnapshot, workspace_name: str) -> None:
        send_new_owner_transfer_notify_email_task.delay(
            language=new_owner.interface_language or "en-US",
            to=new_owner.email,
            workspace=workspace_name,
        )
        send_old_owner_transfer_notify_email_task.delay(
            language=old_owner.interface_language or "en-US",
            to=old_owner.email,
            workspace=workspace_name,
            new_owner_email=new_owner.email,
        )


class DeploymentWorkspaceCreationPolicy:
    def is_workspace_creation_allowed(self) -> bool:
        return SystemFeatureService.is_workspace_creation_allowed()

    def has_workspace_capacity(self) -> bool:
        # Capacity is checked again while the global creation guard is held.
        # The regular license snapshot is cached for five seconds, which can
        # otherwise admit a second workspace after the first commit.
        return SystemFeatureService.get_uncached_license().workspaces.is_available()


class _RedisWorkspaceQuotaLock(Protocol):
    def acquire(self) -> bool: ...

    def owned(self) -> bool: ...

    def reacquire(self) -> bool: ...

    def release(self) -> None: ...


class RedisWorkspaceQuotaGuard(WorkspaceQuotaGuard):
    """Serialize the license check and committed workspace aggregate globally.

    Only Enterprise deployments carry a workspace-count license limit (see
    ``SystemFeatureService.get_uncached_license``). Every other edition has no
    limit to protect, so ``acquire`` yields immediately without touching Redis
    and workspace creation neither serializes globally nor depends on Redis.
    """

    def __init__(self, *, redis: RedisClientWrapper) -> None:
        self._redis = redis

    @contextmanager
    def acquire(self) -> Generator[Callable[[], None]]:
        if not SystemFeatureService.limits_workspace_count():
            yield lambda: None
            return

        lock: _RedisWorkspaceQuotaLock = self._redis.lock(
            _WORKSPACE_QUOTA_LOCK_KEY,
            timeout=_WORKSPACE_QUOTA_LOCK_TIMEOUT_SECONDS,
            blocking_timeout=_WORKSPACE_QUOTA_LOCK_BLOCKING_TIMEOUT_SECONDS,
            thread_local=False,
        )
        try:
            acquired = lock.acquire()
        except (LockError, RedisError) as error:
            raise RuntimeError("Workspace quota guard is unavailable") from error
        if not acquired:
            raise RuntimeError("Workspace quota guard acquisition timed out")

        stopped = Event()

        def assert_owned() -> None:
            try:
                owned = lock.owned()
            except Exception as error:
                raise RuntimeError("Workspace quota guard ownership could not be verified") from error
            if not owned:
                raise RuntimeError("Workspace quota guard ownership was lost")

        def renew() -> None:
            while not stopped.wait(_WORKSPACE_QUOTA_LOCK_RENEW_INTERVAL_SECONDS):
                try:
                    if not lock.reacquire():
                        raise RuntimeError("Redis refused to renew the workspace quota guard")
                except Exception:
                    logger.exception("Workspace quota guard renewal failed")
                    return

        heartbeat = Thread(target=renew, daemon=True, name="WorkspaceQuotaGuard")
        heartbeat.start()
        try:
            yield assert_owned
        finally:
            stopped.set()
            heartbeat.join(timeout=_WORKSPACE_QUOTA_LOCK_HEARTBEAT_JOIN_TIMEOUT_SECONDS)
            if heartbeat.is_alive():
                logger.warning("Workspace quota guard heartbeat did not stop before release")
            try:
                lock.release()
            except Exception:
                logger.warning("Failed to release workspace quota guard", exc_info=True)


def _ensure_role_enabled(role: str) -> None:
    if role == "dataset_operator" and not dify_config.DATASET_OPERATOR_ENABLED:
        raise InvalidWorkspaceMemberRoleError()


class WorkspaceInvitationGateway:
    def __init__(
        self,
        *,
        tokens: RedisInvitationTokenStore,
        redis: RedisClientWrapper,
    ) -> None:
        self._tokens = tokens
        self._redis = redis

    @property
    def requires_capacity_check(self) -> bool:
        return dify_config.DEPLOYMENT_EDITION in {DeploymentEdition.CLOUD, DeploymentEdition.ENTERPRISE}

    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        return self._redis.lock(f"workspace_member_invite:{workspace_id}", timeout=60)

    def ensure_role_enabled(self, role: str) -> None:
        _ensure_role_enabled(role)

    def check_invitation_quota(self, workspace_id: str) -> None:
        """Admit a single invitation using the advertised plan and license limits.

        Unlike batch capacity checks, this gate also applies to reinvitations
        and uses the billing-reported member count.
        """
        features = FeatureService.get_features(tenant_id=workspace_id, exclude_vector_space=True)
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            if 0 < features.members.limit <= features.members.size:
                raise WorkspaceInvitationQuotaError()
        if features.workspace_members.enabled and not features.workspace_members.is_available(1):
            raise WorkspaceMemberLicenseQuotaError()

    def check_capacity(
        self,
        workspace_id: str,
        *,
        current_members: int,
        pending_invitations: int,
        new_members: int,
        new_accounts: int,
    ) -> None:
        """Admit a batch when joined members, live invitations and the batch fit the member limit."""
        if dify_config.DEPLOYMENT_EDITION not in {DeploymentEdition.CLOUD, DeploymentEdition.ENTERPRISE}:
            return
        features = FeatureService.get_features(tenant_id=workspace_id, exclude_vector_space=True)
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE:
            quota = features.workspace_members
            if quota.enabled and not quota.is_available(pending_invitations + new_members):
                raise WorkspaceMemberLicenseQuotaError()
            if new_accounts and not SystemFeatureService.get_license().seats.is_available(new_accounts):
                raise WorkspaceInvitationQuotaError(seats=True)
        elif 0 < features.members.limit < current_members + pending_invitations + new_members:
            raise WorkspaceInvitationQuotaError()

    def ensure_allowed(self, workspace_id: str) -> None:
        try:
            check_workspace_member_invite_permission(workspace_id)
        except Forbidden as error:
            raise NoPermissionError(error.description) from error

    def create(self, invitation: InvitationToken) -> str:
        """Issue an indexed invitation link.

        Raises:
            RedisError: The link could not be issued together with its index entry.
        """
        return self._tokens.create(invitation, pending_delivery=True)

    def list_pending(self, workspace_id: str) -> tuple[PendingWorkspaceInvitation, ...]:
        """List the outstanding invitation links indexed for this workspace."""
        return self._tokens.list_pending(workspace_id)

    def revoke_pending(self, workspace_id: str, email: str, *, account_id: str | None, keep_token: str | None) -> None:
        self._tokens.revoke_pending(workspace_id, email, account_id=account_id, keep_token=keep_token)

    def discard(self, workspace_id: str, token: str) -> None:
        self._tokens.discard(workspace_id, token)

    def send(self, *, language: str, email: str, token: str, inviter_name: str, workspace_name: str) -> None:
        send_invite_member_mail_task.delay(
            language=language,
            to=email,
            token=token,
            inviter_name=inviter_name,
            workspace_name=workspace_name,
        )


class WorkspaceMemberCapacityGateway:
    """Admit invitation acceptances only while the workspace has a free member seat."""

    def __init__(self, *, workspaces: WorkspaceRepository, redis: RedisClientWrapper) -> None:
        self._workspaces = workspaces
        self._redis = redis

    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        return self._redis.lock(f"workspace_member_invite:{workspace_id}", timeout=60)

    def can_join(self, workspace_id: str, account_id: str) -> bool:
        if dify_config.DEPLOYMENT_EDITION not in {DeploymentEdition.CLOUD, DeploymentEdition.ENTERPRISE}:
            return True
        if self._workspaces.member_role(workspace_id, account_id) is not None:
            return True
        features = FeatureService.get_features(tenant_id=workspace_id, exclude_vector_space=True)
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE:
            quota = features.workspace_members
            return not quota.enabled or quota.is_available(1)
        return not 0 < features.members.limit <= self._workspaces.count_members(workspace_id)


class DeploymentWorkspaceMemberAccessGateway:
    def __init__(self, *, invitations: RedisInvitationTokenStore) -> None:
        self._invitations = invitations

    def ensure_role_enabled(self, role: str) -> None:
        _ensure_role_enabled(role)

    @property
    def rbac_enabled(self) -> bool:
        return dify_config.RBAC_ENABLED

    def permission_keys(self, workspace_id: str, actor_id: str) -> set[str]:
        permissions = RBACService.MyPermissions.get(workspace_id, actor_id)
        return set(permissions.workspace.permission_keys)

    def is_owner(self, workspace_id: str, actor_id: str, member_id: str) -> bool:
        roles = RBACService.MemberRoles.get(workspace_id, actor_id, member_id).roles
        return any(
            role.is_builtin and role.category == "global_system_default" and role.role_tag == "owner" for role in roles
        )

    @staticmethod
    def _role_id(workspace_id: str, actor_id: str | None, tag: str) -> str:
        roles = RBACService.Roles.list(
            workspace_id, actor_id, options=ListOption(page_number=1, results_per_page=100)
        ).data
        for role in roles:
            if role.is_builtin and role.category == "global_system_default" and role.role_tag == tag:
                return str(role.id)
        raise ValueError(f"Builtin RBAC role not found for tag {tag!r} in tenant {workspace_id}")

    def owner_id(self, workspace_id: str, actor_id: str) -> str:
        members = RBACService.Roles.members(
            tenant_id=workspace_id,
            account_id=actor_id,
            role_id=self._role_id(workspace_id, actor_id, "owner"),
            options=ListOption(page_number=1, results_per_page=1),
        ).data
        if not members:
            raise ValueError(f"Workspace RBAC owner not found for tenant {workspace_id}.")
        return members[0].account_id

    def assign_role(self, workspace_id: str, actor_id: str, member_id: str, role_id: str) -> None:
        RBACService.MemberRoles.replace(
            tenant_id=workspace_id,
            account_id=actor_id,
            member_account_id=member_id,
            role_ids=[role_id],
        )

    def change_role(self, workspace_id: str, actor_id: str, member_id: str, role: TenantAccountRole) -> None:
        if not TenantAccountRole.is_non_owner_role(role):
            raise InvalidWorkspaceMemberRoleError("Owner changes require ownership transfer.")
        self.assign_role(workspace_id, actor_id, member_id, self._role_id(workspace_id, actor_id, role.value))

    def transfer_owner(self, workspace_id: str, actor_id: str, member_id: str) -> None:
        old_owner_id = self.owner_id(workspace_id, actor_id)
        self.reconcile_owner(workspace_id, old_owner_id, member_id, actor_id=actor_id)

    def reconcile_owner(
        self,
        workspace_id: str,
        old_owner_id: str,
        new_owner_id: str,
        *,
        actor_id: str | None,
    ) -> None:
        """Idempotently converge RBAC ownership without a database transaction."""
        owner_role_id = self._role_id(workspace_id, actor_id, "owner")
        no_access_id = self._role_id(workspace_id, actor_id, "no_access")
        old_roles = RBACService.MemberRoles.get(workspace_id, actor_id, old_owner_id).roles
        old_role_ids = [str(item.id) for item in old_roles]
        if owner_role_id in old_role_ids:
            remaining = [role_id for role_id in old_role_ids if role_id != owner_role_id]
            RBACService.MemberRoles.replace(
                tenant_id=workspace_id,
                account_id=actor_id,
                member_account_id=old_owner_id,
                role_ids=remaining or [no_access_id],
            )
        new_roles = RBACService.MemberRoles.get(workspace_id, actor_id, new_owner_id).roles
        if [str(item.id) for item in new_roles] != [owner_role_id]:
            RBACService.MemberRoles.replace(
                tenant_id=workspace_id,
                account_id=actor_id,
                member_account_id=new_owner_id,
                role_ids=[owner_role_id],
            )

    def membership_changed(self, membership: WorkspaceMemberWrite, operator_account_id: str | None) -> None:
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            BillingService.clean_billing_info_cache(membership.workspace_id)
        if (
            membership.created
            and self.rbac_enabled
            and membership.role != TenantAccountRole.OWNER
            and membership.account_status != AccountStatus.PENDING
        ):
            from tasks.initialize_created_app_rbac_access_task import sync_joined_workspace_member_rbac_access_task

            sync_joined_workspace_member_rbac_access_task.delay(
                membership.workspace_id,
                membership.account_id,
                operator_account_id=operator_account_id,
            )

    def member_removed(self, workspace_id: str, removal: WorkspaceMemberRemoval) -> None:
        if removal.account_deleted:
            logger.info("Deleted orphaned pending account: account_id=%s, email=%s", removal.account_id, removal.email)
        errors: list[Exception] = []
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            try:
                BillingService.clean_billing_info_cache(workspace_id)
            except Exception as error:
                logger.exception(
                    "Failed to invalidate billing cache after workspace member removal: workspace_id=%s",
                    workspace_id,
                )
                errors.append(error)
        from services.enterprise.account_deletion_sync import sync_workspace_member_removal

        try:
            if not sync_workspace_member_removal(
                workspace_id=workspace_id, member_id=removal.account_id, source="workspace_member_removed"
            ):
                error = RuntimeError("Enterprise workspace member removal sync did not complete")
                logger.warning(
                    "Enterprise workspace member removal sync failed: workspace_id=%s, member_id=%s",
                    workspace_id,
                    removal.account_id,
                )
                errors.append(error)
        except Exception as error:
            logger.exception(
                "Failed to synchronize enterprise workspace member removal: workspace_id=%s, member_id=%s",
                workspace_id,
                removal.account_id,
            )
            errors.append(error)
        if self.rbac_enabled:
            try:
                RBACService.MemberRoles.delete_rbac_bindings(tenant_id=workspace_id, account_id=removal.account_id)
            except Exception as error:
                logger.exception(
                    "Failed to delete RBAC bindings after workspace member removal: workspace_id=%s, member_id=%s",
                    workspace_id,
                    removal.account_id,
                )
                errors.append(error)
        if errors:
            raise errors[0]

    def revoke_pending_invitations(self, workspace_id: str, account_id: str) -> None:
        self._invitations.revoke_subject(workspace_id, account_id)

    def can_replay_member_removal(self, workspace_id: str, account_id: str) -> bool:
        return self._invitations.is_subject_revoked(workspace_id, account_id)

    def acquire_invitation_admission(self, workspace_id: str) -> AbstractContextManager[object]:
        return self._invitations.acquire_workspace_admission(workspace_id)


class DeploymentWorkspacePlanGateway(WorkspacePlanGateway):
    """Resolve workspace plans using deployment-specific Billing and Feature sources."""

    @override
    def resolve_many(self, workspace_ids: Sequence[str]) -> Mapping[str, str]:
        ids = tuple(workspace_ids)
        if not ids:
            return {}

        is_enterprise_only = dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE
        if is_enterprise_only:
            return dict.fromkeys(ids, str(CloudPlan.SANDBOX))

        is_saas = dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD
        bulk_plans = BillingService.get_plan_bulk(ids) if is_saas else {}
        if is_saas and not bulk_plans:
            logger.warning("get_plan_bulk returned empty result, falling back to FeatureService")

        resolved: dict[str, str] = {}
        for workspace_id in ids:
            tenant_plan = bulk_plans.get(workspace_id)
            if tenant_plan:
                resolved[workspace_id] = tenant_plan.plan or CloudPlan.SANDBOX
                continue

            # Workspace payloads keep reporting non-Cloud workspaces as sandbox.
            resolved[workspace_id] = FeatureService.get_workspace_plan(workspace_id) or CloudPlan.SANDBOX

        return resolved


class DeploymentWorkspaceFeatureGateway(WorkspaceFeatureGateway):
    @override
    def get_features(self, workspace_id: str) -> WorkspaceFeatures:
        features = FeatureService.get_features(workspace_id, exclude_vector_space=True)
        credits = self._billing_context(workspace_id)
        if FeatureService.supports_workspace_subscription_billing():
            plan = CloudPlan(features.billing.subscription.plan)
            credits = (
                replace(credits, plan=plan)
                if credits.model_billing_source == ModelBillingSource.TOKENER
                else self._credit_pool(workspace_id, plan, features.next_credit_reset_date)
            )
        return WorkspaceFeatures(can_replace_logo=features.can_replace_logo, credits=credits)

    @override
    def get_effective_credit_pool(self, workspace_id: str) -> EffectiveCreditPool:
        """Read credits for the resolved billing source, without making up balances during outages."""
        context = self._billing_context(workspace_id)
        if context.model_billing_source == ModelBillingSource.TOKENER:
            return context
        if not FeatureService.supports_workspace_subscription_billing():
            return context
        billing = ProviderCatalogBilling(workspace_id).subscription
        if billing is None:
            return context
        return self._credit_pool(workspace_id, CloudPlan(billing.subscription.plan), billing.next_credit_reset_date)

    @staticmethod
    def _billing_context(workspace_id: str) -> EffectiveCreditPool:
        profile = FeatureService.get_model_billing_resolution(workspace_id)
        return EffectiveCreditPool(
            model_billing_source=profile.model_billing_source,
            tokener_bootstrap_status=profile.tokener_bootstrap_status.value
            if profile.tokener_bootstrap_status
            else None,
        )

    def get_model_provider_credits(self, workspace_id: str) -> EffectiveCreditPool:
        """Enrich only a ready native cohort, never query its legacy credit pool."""
        context = self.get_effective_credit_pool(workspace_id)
        if (
            not FeatureService.supports_workspace_subscription_billing()
            or context.model_billing_source != ModelBillingSource.TOKENER
            or context.tokener_bootstrap_status != TenantTokenerIntegrationStatus.READY.value
        ):
            return context
        try:
            metering = BillingService.get_tokener_metering(workspace_id)
        except BillingError:
            logger.warning("Tokener metering is unavailable for tenant %s", workspace_id)
            return context
        return replace(context, tokener_metering=metering)

    @staticmethod
    def _credit_pool(workspace_id: str, plan: CloudPlan, reset_date: int | None) -> EffectiveCreditPool:
        # In Cloud, CreditPoolService reads the billing quota API, without an ORM Session.
        credit_pool_type = FeatureService.get_credit_pool_type(workspace_id, plan=plan)
        if credit_pool_type is None:
            return EffectiveCreditPool(plan=plan, next_credit_reset_date=reset_date)
        metadata = EffectiveCreditPool(
            plan=plan,
            pool_type="paid" if credit_pool_type == ProviderQuotaType.PAID else "trial",
            next_credit_reset_date=reset_date,
        )
        pool = CreditPoolService.get_pool_if_available(tenant_id=workspace_id, pool_type=credit_pool_type)
        if pool is None:
            return metadata
        exhausted_at = pool.exhausted_at
        if not (
            isinstance(exhausted_at, int)
            and exhausted_at > 0
            and pool.quota_limit > 0
            and pool.quota_used >= pool.quota_limit
        ):
            exhausted_at = None
        return replace(metadata, quota_limit=pool.quota_limit, quota_used=pool.quota_used, exhausted_at=exhausted_at)

    @override
    def logo_url(self, workspace_id: str) -> str:
        return f"{dify_config.FILES_URL}/files/workspaces/{workspace_id}/webapp-logo"

    @override
    def get_permission(self, workspace_id: str) -> WorkspacePermission:
        permission = EnterpriseService.WorkspacePermissionService.get_permission(workspace_id)
        return WorkspacePermission(
            workspace_id=permission.workspace_id,
            allow_member_invite=permission.allow_member_invite,
            allow_owner_transfer=permission.allow_owner_transfer,
        )


class WorkspaceFileGateway(WorkspaceLogoGateway):
    def __init__(self, *, files: FileService) -> None:
        self._files = files

    @override
    def upload(self, context: RequestContext, *, filename: str, content: bytes, mimetype: str) -> str:
        return self._files.upload_file(
            filename=filename,
            content=content,
            mimetype=mimetype,
            actor=FileUploadActor(id=context.account_id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=context.active_workspace_id,
        ).id


class DeploymentWorkspaceMemberRoleResolver(WorkspaceMemberRoleResolver):
    """Preserve deployment-specific legacy and enterprise role behavior."""

    @override
    def resolve_many(
        self,
        workspace_id: str,
        actor_account_id: str,
        subjects: Sequence[WorkspaceMemberRoleSubject],
        *,
        language: str | None = None,
    ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
        role_subjects = tuple(subjects)
        if not role_subjects:
            return {}

        if not dify_config.RBAC_ENABLED:
            return {
                subject.account_id: (WorkspaceMemberRole(id=subject.legacy_role, name=subject.legacy_role),)
                for subject in role_subjects
            }

        member_roles = enterprise_rbac_service.RBACService.MemberRoles.batch_get(
            workspace_id,
            actor_account_id,
            [subject.account_id for subject in role_subjects],
            language=language,
        )
        return {
            item.account_id: tuple(WorkspaceMemberRole(id=role.id, name=role.name) for role in item.roles)
            for item in member_roles
        }


class WorkspaceProvisioningEffectsGateway:
    """Prepare external resources and publish committed workspace creation."""

    def prepare(self, name: str) -> WorkspaceCreation:
        workspace_id = str(uuid4())
        return WorkspaceCreation(
            id=workspace_id,
            name=name,
            encrypt_public_key=generate_key_pair(workspace_id),
            plugin_upgrade_time=PluginAutoUpgradeService.default_upgrade_time_of_day(workspace_id),
            plugin_upgrade_settings={
                category.value: PluginAutoUpgradeService.default_strategy_setting_for_category(category).value
                for category in TenantPluginAutoUpgradeCategory
            },
        )

    def signup_enrollment(self) -> TokenerSignupEnrollment | None:
        return configured_signup_enrollment()

    def bind_owner(self, workspace_id: str, account_id: str) -> None:
        if not dify_config.RBAC_ENABLED:
            return
        self._bind_owner(workspace_id, account_id)

    @staticmethod
    @retry(
        retry=retry_if_exception(_is_transient_rbac_error),
        stop=stop_after_attempt(3),
        wait=wait_fixed(0.1),
        reraise=True,
    )
    def _bind_owner(workspace_id: str, account_id: str) -> None:
        """Idempotently replace the owner role, retrying only transient RPC failures."""
        role_id = DeploymentWorkspaceMemberAccessGateway._role_id(workspace_id, account_id, "owner")
        RBACService.MemberRoles.replace(
            tenant_id=workspace_id,
            account_id=account_id,
            member_account_id=account_id,
            role_ids=[role_id],
        )

    def created(self, workspace: CreatedWorkspace, *, owner_id: str | None) -> None:
        if owner_id is not None and dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            BillingService.clean_billing_info_cache(workspace.id)
        tenant_was_created.send(workspace)

    def join_default_workspace(self, account_id: str) -> None:
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.ENTERPRISE:
            from services.enterprise.enterprise_service import try_join_default_workspace

            try_join_default_workspace(account_id)
