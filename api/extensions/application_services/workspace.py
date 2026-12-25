"""Compose workspace use cases with the shared account and workspace repositories."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from events.tenant_event import workspace_member_will_be_removed
from extensions.application_services.external_agent_lifecycle import (
    fence_external_workspace as _fence_external_workspace,
)
from extensions.ext_redis import RedisClientWrapper
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.credentials.query_repository import CredentialQueryRepository
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.workspace.inner_command_repository import SQLAlchemyInnerWorkspaceCommandRepository
from repositories.workspace.inner_query_repository import SQLAlchemyInnerWorkspaceQueryRepository
from repositories.workspace.resource_cleanup_repository import WorkspaceResourceCleanupRepository
from repositories.workspace.workspace_repository import WorkspaceMemberRemovalRepository, WorkspaceRepository
from services.account.adapters import RedisInvitationTokenStore
from services.api_token_service import ApiTokenCache
from services.file_service import FileService
from services.plugin.plugin_parameter_gateway import DaemonPluginParameterGateway
from services.plugin.plugin_parameter_service import PluginParameterService, PluginParameterSubscriptions
from services.trigger.provider_loader import PluginTriggerProviderLoader
from services.trigger.trigger_subscription_builder_service import TriggerSubscriptionBuilderQuery
from services.workspace.contracts import WorkspaceMemberRemovalRequest
from services.workspace.gateways import (
    DeploymentWorkspaceCreationPolicy,
    DeploymentWorkspaceFeatureGateway,
    DeploymentWorkspaceMemberAccessGateway,
    DeploymentWorkspaceMemberRoleResolver,
    DeploymentWorkspacePlanGateway,
    RedisWorkspaceQuotaGuard,
    WorkspaceFileGateway,
    WorkspaceIdentityGateway,
    WorkspaceInvitationGateway,
    WorkspaceOwnerTransferGateway,
    WorkspaceProvisioningEffectsGateway,
)
from services.workspace.inner_command_service import InnerWorkspaceCommandService
from services.workspace.inner_query_service import InnerWorkspaceQueryService
from services.workspace.member_service import (
    InvitedAccountRegistration,
    WorkspaceInvitationService,
    WorkspaceMemberQueryService,
    WorkspaceMemberRemovalStore,
    WorkspaceMemberService,
    WorkspaceOwnerTransferService,
)
from services.workspace.provisioning_service import WorkspaceProvisioningService
from services.workspace.resource_cleanup_service import WorkspaceResourceCleanupService
from services.workspace.service import WorkspaceQueryService, WorkspaceService


@dataclass(frozen=True, slots=True)
class WorkspaceServices:
    queries: WorkspaceQueryService
    management: WorkspaceService
    provisioning: WorkspaceProvisioningService
    members: WorkspaceMemberService
    member_queries: WorkspaceMemberQueryService
    owner_transfer: WorkspaceOwnerTransferService
    invitations: WorkspaceInvitationService
    identity: WorkspaceIdentityGateway
    resource_cleanup: WorkspaceResourceCleanupService
    plugin_parameters: PluginParameterService
    inner_queries: InnerWorkspaceQueryService
    inner_commands: InnerWorkspaceCommandService


@contextmanager
def member_removal_transaction(
    session_factory: sessionmaker[Session],
    request: WorkspaceMemberRemovalRequest,
) -> Generator[WorkspaceMemberRemovalStore]:
    """Run receivers after membership validation and commit their changes with the removal."""
    with session_factory.begin() as session:

        def notify_before_removal() -> None:
            """Notify receivers after validation while the membership is present."""
            workspace_member_will_be_removed.send(request, session=session)

        yield WorkspaceMemberRemovalRepository(session, before_removal=notify_before_removal)


def build_workspace_membership_services(
    *,
    database_client: sessionmaker[Session],
    workspaces: WorkspaceRepository,
    accounts: SQLAlchemyAccountRepository,
    invitation_tokens: RedisInvitationTokenStore,
    redis: RedisClientWrapper,
) -> tuple[WorkspaceMemberService, WorkspaceProvisioningService]:
    """Build the workspace prerequisites shared by account registration and invitations."""
    members = WorkspaceMemberService(
        workspaces=workspaces,
        begin_member_removal=partial(member_removal_transaction, database_client),
        accounts=accounts,
        access=DeploymentWorkspaceMemberAccessGateway(invitations=invitation_tokens),
        invitation_links=WorkspaceInvitationGateway(tokens=invitation_tokens, redis=redis),
    )
    provisioning = WorkspaceProvisioningService(
        owners=accounts,
        provisioning=workspaces,
        effects=WorkspaceProvisioningEffectsGateway(),
        policies=DeploymentWorkspaceCreationPolicy(),
        quota_guard=RedisWorkspaceQuotaGuard(redis=redis),
        memberships=workspaces,
        members=members,
    )
    return members, provisioning


def build_workspace_services(
    *,
    database_client: sessionmaker[Session],
    workspaces: WorkspaceRepository,
    accounts: SQLAlchemyAccountRepository,
    files: FileService,
    redis: RedisClientWrapper,
    members: WorkspaceMemberService,
    provisioning: WorkspaceProvisioningService,
    registration: InvitedAccountRegistration,
    invitation_gateway: WorkspaceInvitationGateway,
    credentials: CredentialQueryRepository,
    trigger_subscriptions: PluginParameterSubscriptions,
    trigger_builders: TriggerSubscriptionBuilderQuery,
    trigger_providers: PluginTriggerProviderLoader,
) -> WorkspaceServices:
    return WorkspaceServices(
        queries=WorkspaceQueryService(workspaces=workspaces, plans=DeploymentWorkspacePlanGateway()),
        management=WorkspaceService(
            workspaces=workspaces,
            features=DeploymentWorkspaceFeatureGateway(),
            logos=WorkspaceFileGateway(files=files),
        ),
        provisioning=provisioning,
        members=members,
        member_queries=WorkspaceMemberQueryService(
            members=workspaces,
            roles=DeploymentWorkspaceMemberRoleResolver(),
        ),
        owner_transfer=WorkspaceOwnerTransferService(
            accounts=accounts,
            workspaces=workspaces,
            members=members,
            challenges=WorkspaceOwnerTransferGateway(redis=redis),
        ),
        invitations=WorkspaceInvitationService(
            accounts=registration,
            workspaces=workspaces,
            members=members,
            invitations=invitation_gateway,
        ),
        identity=WorkspaceIdentityGateway(workspaces=workspaces),
        resource_cleanup=WorkspaceResourceCleanupService(
            session_factory=database_client,
            apps=ConsoleAppRepository(session_factory=database_client),
            datasets=SQLAlchemyDatasetRepository(
                session_factory=database_client,
                revoke_keys_after_commit=partial(ApiTokenCache.delete_after_commit, scope="dataset"),
            ),
            agent_resources=WorkspaceResourceCleanupRepository(session_factory=database_client),
            external_cleanup=_fence_external_workspace,
        ),
        plugin_parameters=PluginParameterService(
            credentials=credentials,
            subscriptions=trigger_subscriptions,
            builders=trigger_builders,
            plugins=DaemonPluginParameterGateway(providers=trigger_providers),
        ),
        inner_queries=InnerWorkspaceQueryService(
            repository=SQLAlchemyInnerWorkspaceQueryRepository(session_factory=database_client),
        ),
        inner_commands=InnerWorkspaceCommandService(
            repository=SQLAlchemyInnerWorkspaceCommandRepository(session_factory=database_client),
        ),
    )
