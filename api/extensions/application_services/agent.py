"""Composition of the Agent App console use cases."""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial

from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from clients.agent_backend.factory import create_home_snapshot_client, create_workspace_client
from clients.agent_backend.resource_cleanup import AgentResourceCleanupGateway
from configs import dify_config
from core.helper.encrypter import encrypt_token
from core.tools.signature import get_signed_file_uri_for_plugin
from core.tools.tool_engine import ToolEngine
from enums import CloudPlan, DeploymentEdition
from extensions.ext_socketio import sio
from extensions.ext_storage import storage
from graphon.model_runtime.entities.model_entities import ModelType
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.agent import AgentConfigDraft, AgentConfigDraftType
from models.model import AppMode
from repositories.agent.agent_app_composer_queries import read_composer_state, require_composer_agent
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_collaboration_repository import AgentCollaborationRepository
from repositories.agent.agent_config_repository import AgentConfigRepository
from repositories.agent.agent_difyctl_pat_repository import AgentDifyctlPatRepository
from repositories.agent.agent_knowledge_repository import AgentKnowledgeRepository
from repositories.agent.agent_observability_repository import SQLAlchemyAgentObservabilityRepository
from repositories.agent.agent_presence_repository import AgentPresenceRepository
from repositories.agent.agent_roster_queries import find_agent_draft
from repositories.agent.agent_sandbox_repository import AgentSandboxRepository
from repositories.agent.agent_sandbox_usage_repository import AgentSandboxUsageRepository
from repositories.agent.agent_version_repository import SQLAlchemyAgentVersionRepository
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from repositories.file.tool_file_repository import ToolFileRepository
from repositories.knowledge_fs.query_image_file_repository import SQLAlchemyQueryImageFileRepository
from repositories.knowledge_fs_app_bindings import stage_published_agent_knowledge_bindings
from repositories.plugin_end_user_repository import PluginEndUserRepository
from repositories.workflow_agent_composer_queries import WorkflowComposerRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent.agent_app_feature_gateway import AgentAppFeatureValidator
from services.agent.agent_app_service import (
    AgentApiAccessService,
    AgentAppAccessService,
    AgentAppCollectionService,
    AgentAppDeletionService,
    AgentAppDetailService,
    AgentAppFeatureConfigService,
)
from services.agent.app_composer import AgentAppComposer
from services.agent.build_config_gateway import AgentBuildConfigGateway
from services.agent.build_session_service import AgentBuildSessionService
from services.agent.build_snapshot_gateway import AgentBuildSnapshotGateway
from services.agent.collaboration_document import decode, encode, synchronize
from services.agent.collaboration_service import AgentCollaborationService
from services.agent.composer_tools import list_workspace_dify_tools
from services.agent.config_assets_store import AgentConfigFileReader
from services.agent.config_service import AgentConfigService
from services.agent.console_runtime import AgentConsoleRuntime
from services.agent.difyctl_pat_service import AgentDifyctlPatService, PersonalAccessTokenIssuer
from services.agent.file_request_service import AgentFileRequestService
from services.agent.invite_options import AgentInviteOptionsService
from services.agent.invite_options_store import AgentInviteOptionsStore
from services.agent.knowledge_gateway import AgentKnowledgeGateway
from services.agent.knowledge_spaces import AgentKnowledgeAuthorization
from services.agent.knowledge_store import AgentKnowledgeAuthoringStore
from services.agent.llm_inner_service import AgentLLMInnerService
from services.agent.llm_runtime_gateway import resolve_agent_llm_model, resolve_agent_media_prompt_messages
from services.agent.log_command_service import AgentLogCommandService
from services.agent.observability_contracts import AgentObservability
from services.agent.resource_collection_service import AgentResourceCollectionService
from services.agent.resource_collection_store import AgentResourceCollectionStore
from services.agent.retirement_service import WorkflowAgentRetirementService
from services.agent.runtime_usage_service import SandboxUsageService
from services.agent.sandbox_file_gateway import AgentSandboxFileGateway, create_sandbox_client
from services.agent.sandbox_service import AgentAppSandboxService
from services.agent.statistics_service import AgentStatisticsService
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.agent.tool_inner_service import AgentToolInnerService
from services.agent.tool_runtime_gateway import AgentToolRuntimeGateway
from services.agent.version_service import AgentVersionService
from services.agent.workflow_composer import WorkflowComposer
from services.agent.workflow_composer_store import WorkflowComposerCreatedApp, WorkflowComposerStore
from services.agent.workspace_skills import WorkspaceSkillReader
from services.app.console_gateway import (
    AgentAppDetailPresentationGateway,
    notify_agent_app_updated,
    notify_app_created,
    notify_app_deleted,
    require_undeployed_app,
)
from services.app.initial_access import start_like_source
from services.app_generate_service import AppGenerateService
from services.app_service import AppService
from services.entities.app_entities import AppEvent
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from services.file_request_service import FileRequestService
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.knowledge_fs.app_binding_management import KnowledgeFSAppBindingManagementService
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.model_provider.service import ModelProviderService
from services.rbac.agent_list_gateway import AgentListVisibilityGateway
from services.rbac.members import MemberService
from services.skill_management_service import SkillManagementService
from tasks.collect_agent_resources_task import enqueue_agent_resource_collection

logger = logging.getLogger(__name__)


def _capture_shared_draft_changes(session: Session, _flush_context: object, _instances: object) -> None:
    """Reconcile server-only draft commands into activated CRDTs before their SQL write."""
    touched = session.info.setdefault("agent_collaboration_touched", set())
    for draft in session.new.union(session.dirty):
        if (
            isinstance(draft, AgentConfigDraft)
            and draft.draft_type == AgentConfigDraftType.DRAFT
            and draft.collaboration_snapshot is not None
        ):
            doc = decode(draft.collaboration_snapshot)
            synchronize(doc, draft.config_snapshot_dict)
            draft.collaboration_snapshot = encode(doc)
            touched.add((draft.tenant_id, draft.agent_id))


def _capture_shared_draft_payloads(session: Session, _flush_context: object) -> None:
    """Capture the final canonical payload while its committed transaction remains readable."""
    pending = session.info.setdefault("agent_collaboration_notifications", {})
    for tenant_id, agent_id in session.info.pop("agent_collaboration_touched", set()):
        draft = find_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
        )
        if draft is not None:
            pending[agent_id] = {
                "snapshot": draft.collaboration_snapshot,
                "state": asdict(
                    read_composer_state(
                        session, agent=require_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id)
                    )
                ),
            }


def _notify_shared_draft_commit(session: Session) -> None:
    """Broadcast commands only after durability; preserve commit success if Redis is unavailable."""
    for agent_id, payload in session.info.pop("agent_collaboration_notifications", {}).items():
        try:
            sio.emit("agent_update", payload, room=f"agent:{agent_id}")
        except Exception:
            logger.exception("Failed to notify shared Agent draft (agent_id=%s)", agent_id)


def _discard_shared_draft_notifications(session: Session) -> None:
    """A rolled-back command must not be announced by a later transaction."""
    session.info.pop("agent_collaboration_touched", None)
    session.info.pop("agent_collaboration_notifications", None)


def _register_shared_draft_events(database_client: sessionmaker[Session]) -> None:
    """Attach listeners once to the application-owned session factory, including CLI draft writers."""
    listeners = (
        ("before_flush", _capture_shared_draft_changes),
        ("after_flush_postexec", _capture_shared_draft_payloads),
        ("after_commit", _notify_shared_draft_commit),
        ("after_rollback", _discard_shared_draft_notifications),
    )
    for name, callback in listeners:
        if not event.contains(database_client, name, callback):
            event.listen(database_client, name, callback)


@dataclass(frozen=True, slots=True)
class AgentAppServices:
    collaboration: AgentCollaborationService
    access: AgentAppAccessService
    api_access: AgentApiAccessService
    lifecycle: AgentAppDeletionService
    detail: AgentAppDetailService
    collection: AgentAppCollectionService
    features: AgentAppFeatureConfigService
    sandbox: AgentAppSandboxService
    build_session: AgentBuildSessionService
    composer: AgentAppComposer
    config_assets: AgentConfigService
    knowledge: AgentKnowledgeGateway
    runtime: AgentConsoleRuntime


def _can_restore_version(
    tenant_id: str, *, edition: DeploymentEdition, get_plan: Callable[[str], CloudPlan | None]
) -> bool:
    """Require a paid plan for Cloud restores; other editions do not query billing."""
    return edition != DeploymentEdition.CLOUD or ((plan := get_plan(tenant_id)) is not None and plan.is_paid)


def build_agent_app_repository(*, database_client: sessionmaker[Session]) -> AgentAppRepository:
    """Build the shared Agent App repository with its publication transaction participant."""
    return AgentAppRepository(
        session_factory=database_client,
        stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
        stage_publication_bindings=partial(
            stage_published_agent_knowledge_bindings,
            load_stager=lambda: get_knowledge_fs_runtime(database_client).app_bindings,
        ),
    )


def build_agent_resource_collection_service(*, store: AgentResourceCollectionStore) -> AgentResourceCollectionService:
    """Wire the retired-resource store and the Agent backend cleanup client."""
    return AgentResourceCollectionService(
        store=store,
        backend=AgentResourceCleanupGateway(
            binding_client_factory=create_workspace_client,
            snapshot_client_factory=create_home_snapshot_client,
        ),
    )


def build_agent_knowledge_authorization(
    *, database_client: sessionmaker[Session], store: AgentKnowledgeAuthoringStore
) -> AgentKnowledgeAuthorization:
    """Wire scoped Knowledge reads and defer KnowledgeFS binding authorization until needed."""

    def authorize_bindings(*, tenant_id: str, actor_account_id: str, control_space_ids: list[str]) -> None:
        """Use the product binding manager to authorize the requested publication targets."""
        get_knowledge_fs_runtime(database_client).app_bindings.authorize_agent_bindings(
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_ids=control_space_ids,
        )

    return AgentKnowledgeAuthorization(
        store=store, rbac=DifyKnowledgeFSProductRBACPort(), authorize_bindings=authorize_bindings
    )


def build_workflow_composer(
    *, database_client: sessionmaker[Session], retirement: WorkflowAgentRetirementService
) -> tuple[WorkflowComposerStore, WorkflowComposer]:
    """Share one Composer store across detached reads and saves, with post-commit App and Agent effects."""

    def load_binding_manager() -> KnowledgeFSAppBindingManagementService:
        """Resolve KnowledgeFS only when a save has relevant bindings."""
        return get_knowledge_fs_runtime(database_client).app_bindings

    def authorize_bindings(context: RequestContext, control_space_ids: list[str]) -> None:
        """Authorize roster binding targets before opening the Composer write transaction."""
        load_binding_manager().authorize_agent_bindings(
            tenant_id=context.active_workspace_id,
            actor_account_id=context.account_id,
            control_space_ids=control_space_ids,
        )

    def notify_created(context: RequestContext, app: WorkflowComposerCreatedApp) -> None:
        """Initialize the App's access and notify listeners after the node and App are committed."""
        AppService.notify_created_app(
            event=AppEvent(app.app_id, context.active_workspace_id, AppMode.AGENT.value),
            account_id=context.account_id,
            backing_agent_id=app.agent_id,
        )

    def retire_displaced(context: RequestContext, agent_id: str) -> None:
        """Retire the displaced inline Agent only if it has no remaining owners after commit."""
        retirement.retire_unowned(
            tenant_id=context.active_workspace_id, agent_ids=(agent_id,), account_id=context.account_id
        )

    store = WorkflowComposerRepository(
        session_factory=database_client,
        stage_publication_bindings=partial(stage_published_agent_knowledge_bindings, load_stager=load_binding_manager),
    )
    knowledge = build_agent_knowledge_authorization(
        database_client=database_client, store=AgentKnowledgeRepository(session_factory=database_client)
    )
    return store, WorkflowComposer(
        store=store,
        workspace_tools=list_workspace_dify_tools,
        tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(database_client)),
        authorize_knowledge=knowledge.authorize,
        authorize_publication_bindings=authorize_bindings,
        prepare_app_creation=AppService.prepare_creation,
        resolve_default_model=partial(
            ModelProviderService().resolve_default_model_selection,
            model_type=ModelType.LLM,
            session_factory=database_client,
        ),
        notify_app_created=notify_created,
        retire_displaced_agent=retire_displaced,
    )


def build_workspace_skill_reader(*, database_client: Callable[[], Session]) -> WorkspaceSkillReader:
    """Bind the Agent's scoped Skill metadata to storage and the editor's stateless ZIP codec."""
    return WorkspaceSkillReader(
        store=AgentConfigRepository(session_factory=database_client),
        load_archive=storage.load_once,
        codec=SkillManagementService,
    )


def build_agent_app_services(
    *,
    database_client: sessionmaker[Session],
    rbac_members: MemberService,
    apps: AgentAppRepository,
    app_generation: AppGenerateService,
    config_files: AgentConfigFileReader,
    workspace_skills: WorkspaceSkillReader,
) -> AgentAppServices:
    """Wire Agent App use cases to the shared repositories and their post-commit effects."""
    _register_shared_draft_events(database_client)
    configs = AgentConfigRepository(session_factory=database_client)
    knowledge_store = AgentKnowledgeRepository(session_factory=database_client)
    knowledge_authorization = build_agent_knowledge_authorization(
        database_client=database_client, store=knowledge_store
    )
    deletion_service = AgentAppDeletionService(
        store=apps, require_undeployed=require_undeployed_app, notify_deleted=notify_app_deleted
    )
    detail = AgentAppDetailService(
        store=apps,
        presentation=AgentAppDetailPresentationGateway(members=rbac_members),
        notify_updated=notify_agent_app_updated,
    )
    return AgentAppServices(
        collaboration=AgentCollaborationService(
            AgentCollaborationRepository(
                session_factory=database_client, authorize_knowledge=knowledge_authorization.authorize
            ),
            AgentPresenceRepository(),
        ),
        access=AgentAppAccessService(store=apps),
        api_access=AgentApiAccessService(store=apps, notify_updated=notify_agent_app_updated),
        lifecycle=deletion_service,
        detail=detail,
        collection=AgentAppCollectionService(
            store=apps,
            access=AgentListVisibilityGateway(members=rbac_members),
            prepare_creation=AppService.prepare_creation,
            resolve_default_model=partial(
                ModelProviderService().resolve_default_model_selection,
                model_type=ModelType.LLM,
                session_factory=database_client,
            ),
            notify_created=notify_app_created,
            detail=detail,
            inherit_webapp_access=start_like_source,
        ),
        features=AgentAppFeatureConfigService(features=apps, validator=AgentAppFeatureValidator()),
        runtime=AgentConsoleRuntime(
            session_factory=database_client,
            preview_enabled=FeatureService.is_agent_preview_enabled,
            generate=app_generation.generate,
            collect_resources=enqueue_agent_resource_collection,
        ),
        config_assets=AgentConfigService(configs=configs, files=config_files, workspace_skills=workspace_skills),
        knowledge=AgentKnowledgeGateway(
            configs=configs,
            contexts=knowledge_store,
            load_runtime=lambda: get_knowledge_fs_runtime(database_client),
            validate_query_images=SQLAlchemyQueryImageFileRepository(session_maker=database_client).check_references,
        ),
        composer=AgentAppComposer(
            store=apps,
            authorize_knowledge=knowledge_authorization.authorize,
            workspace_tools=list_workspace_dify_tools,
            tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(database_client)),
            authorize_publication_bindings=knowledge_authorization.authorize_publication,
        ),
        build_session=AgentBuildSessionService(
            store=apps,
            collect_resources=enqueue_agent_resource_collection,
            config=AgentBuildConfigGateway(
                knowledge=knowledge_authorization,
                tool_catalog=AgentToolCatalog(AgentToolCatalogRepository(database_client)),
            ),
            snapshots=AgentBuildSnapshotGateway(create_home_snapshot_client),
        ),
        sandbox=AgentAppSandboxService(
            bindings=AgentSandboxRepository(session_factory=database_client, apps=apps),
            files=AgentSandboxFileGateway(
                client_factory=create_sandbox_client,
                file_requests=FileRequestService(),
                files_url=dify_config.FILES_URL,
            ),
        ),
    )


def build_agent_file_request_service(
    *, database_client: sessionmaker[Session], workspaces: WorkspaceRepository
) -> AgentFileRequestService:
    """Wire trusted Agent file requests without carrying ORM identities or sessions into the use case."""

    def resolve_tenant_id(tenant_id: str) -> str | None:
        """Return the persisted workspace identifier, or None if it does not exist."""
        workspace = workspaces.get(tenant_id)
        return workspace.id if workspace is not None else None

    return AgentFileRequestService(
        resolve_tenant_id=resolve_tenant_id,
        account_is_member=lambda tenant_id, account_id: workspaces.member_role(tenant_id, account_id) is not None,
        resolve_end_user_id=PluginEndUserRepository(session_factory=database_client).resolve_id,
        sign_upload=get_signed_file_uri_for_plugin,
        download_files=FileRequestService().request_download,
    )


def build_agent_llm_inner_service(*, apps: AppDefinitionQueryRepository) -> AgentLLMInnerService:
    """Inject detached app lookups and the existing model runtime into the Inner API use case."""
    return AgentLLMInnerService(
        get_app_identity=apps.get_runtime_identity,
        resolve_model=resolve_agent_llm_model,
        resolve_prompt_messages=resolve_agent_media_prompt_messages,
    )


def build_agent_tool_inner_service(
    *,
    apps: AppDefinitionQueryRepository,
    database_client: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> AgentToolInnerService:
    """Wire detached App admission, tool execution and fresh ToolFile metadata reads."""
    runtime = AgentToolRuntimeGateway(session_factory=database_client, knowledge_retrieval=knowledge_retrieval)
    return AgentToolInnerService(
        get_app_identity=apps.get_runtime_identity,
        execute_tool=runtime.execute,
        read_tool_files=ToolFileRepository(session_factory=database_client).read_metadata,
        render_messages=ToolEngine.tool_response_to_str,
    )


def build_agent_sandbox_usage_service(*, database_client: sessionmaker[Session]) -> SandboxUsageService:
    """Wire the configured metering scope to a store over the application database."""
    return SandboxUsageService(
        store=AgentSandboxUsageRepository(session_factory=database_client, now=naive_utc_now),
        enabled=dify_config.AGENT_SANDBOX_METERING_ENABLED,
        project_id=dify_config.AGENT_SANDBOX_METERING_PROJECT_ID,
        start_at=dify_config.AGENT_SANDBOX_METERING_START_AT,
    )


def build_agent_version_service(*, database_client: sessionmaker[Session]) -> AgentVersionService:
    """Wire roster version history with tenant-scoped storage and Cloud plan checks."""
    return AgentVersionService(
        store=SQLAlchemyAgentVersionRepository(session_factory=database_client),
        restore_allowed=lambda tenant_id: _can_restore_version(
            tenant_id, edition=dify_config.DEPLOYMENT_EDITION, get_plan=FeatureService.get_workspace_plan
        ),
    )


def build_agent_invite_options_service(
    *, store: AgentInviteOptionsStore, rbac_members: MemberService
) -> AgentInviteOptionsService:
    """Wire the Agent directory query and its shared workspace visibility rules."""
    return AgentInviteOptionsService(
        store=store,
        visibility=AgentListVisibilityGateway(members=rbac_members),
    )


def build_agent_observability(
    *, database_client: sessionmaker[Session]
) -> tuple[AgentObservability, AgentLogCommandService, AgentStatisticsService]:
    """Share the workspace-scoped repository across log queries, read receipts and statistics."""
    repository = SQLAlchemyAgentObservabilityRepository(session_factory=database_client)
    return repository, AgentLogCommandService(store=repository), AgentStatisticsService(store=repository)


def build_agent_difyctl_pat_service(
    *,
    database_client: sessionmaker[Session],
    personal_access_tokens: PersonalAccessTokenIssuer,
) -> AgentDifyctlPatService:
    """Wire managed ``difyctl`` PAT lifecycle to tenant-scoped storage, PAT issuance, and token encryption."""
    return AgentDifyctlPatService(
        store=AgentDifyctlPatRepository(session_factory=database_client, now=naive_utc_now),
        personal_access_tokens=personal_access_tokens,
        encrypt_token=encrypt_token,
    )
