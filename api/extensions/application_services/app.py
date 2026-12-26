"""Composition of App use cases."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.application_services.agent import app_folder_limits, build_roster_agent_directory
from extensions.ext_socketio import sio
from extensions.ext_storage import storage
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.agent.agent_app_repository import AgentAppRepository
from repositories.agent.agent_package_resources import SQLAlchemyAgentPackageResourceRepository
from repositories.app.api_key_repository import AppApiKeyRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app.dsl_import_repository import DslImportRepository
from repositories.app.enterprise_app_repository import EnterpriseAppRepository
from repositories.app.export_repository import AppExportRepository
from repositories.app.step_sign_in_repository import StepSignInRepository
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from repositories.trigger.app_repository import SQLAlchemyAppTriggerRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.agent.package_resource import AgentPackageResourceImporter
from services.agent.package_store import RosterAgentPackageImportStore
from services.agent.roster_package import RosterAgentPackageExporter, RosterAgentPackageImporter
from services.agent.workspace_skills import WorkspaceSkillReader
from services.api_token_service import ApiTokenCache
from services.app.api_key_service import AppApiKeyService
from services.app.audio import provider_gateway as audio_provider_gateway
from services.app.audio.service import AppAudioService
from services.app.console_gateway import AppLifecycleGateway, AppTransferGateway, EnterpriseConsoleAppAccess
from services.app.console_service import ConsoleAppService
from services.app.creators_platform_gateway import CreatorsPlatformGateway
from services.app.discovery_gateway import EnterpriseAppDiscoveryAccess
from services.app.editor_notice_gateway import EditorNoticeGateway
from services.app.enterprise_app_service import EnterpriseAppService
from services.app.export_service import AppExportService
from services.app.import_service import AppImportService
from services.app.installed_plugin_gateway import InstalledPluginGateway
from services.app.knowledge_base_gateway import AccessibleDatasets, KnowledgeBaseGateway
from services.app.package_folder_references import FolderReferences, LinkedAgents, SearchedKnowledge
from services.app.package_folder_service import AppPackageFolderService
from services.app.query_service import AppDiscoveryService
from services.app.run_access import AppRunAccessService
from services.app.run_access_gateway import MemberAppPermissions
from services.app.step_tool_gateway import StepToolGateway
from services.app.usable_model_gateway import UsableModelGateway
from services.app.webapp_access_settings import WebAppAccessSettingsService
from services.app.workflow_folder import WorkflowFolder
from services.app_dsl_service import AppDslService
from services.app_package_service import AppPackageService
from services.app_service import AppService
from services.app_tracing_config_service import AppTracingConfigService
from services.enterprise.enterprise_service import EnterpriseService
from services.evaluation_service import EvaluationService
from services.feature_service import FeatureService
from services.oauth_server_service import OAuthServerService
from services.rbac.members import MemberService
from services.rbac.resource_queries import ResourceQueryService
from services.recommended_app_package_service import RecommendedAppPackageService
from services.trigger.app_trigger_service import AppTriggerPublicationService, AppTriggerService
from services.trigger.app_trigger_store import AppTriggerStore
from services.webapp_access_adapters import EnterpriseWebAppAccessPolicyGateway
from services.webapp_access_query_service import WebAppAccessQueryService
from services.workflow.dsl_import import DslImportService
from services.workflow.step_schema import NodeStepSchema


@dataclass(frozen=True, slots=True)
class AppServices:
    audio: AppAudioService
    imports: AppImportService
    exports: AppExportService
    dsl_imports: DslImportService
    package_folders: AppPackageFolderService
    discovery: AppDiscoveryService
    run_access: AppRunAccessService
    webapp_access_settings: WebAppAccessSettingsService
    console: ConsoleAppService
    enterprise: EnterpriseAppService
    triggers: AppTriggerStore
    trigger_status: AppTriggerService
    create_trigger_publication_service: Callable[[Session], AppTriggerPublicationService]


def build_roster_agent_package_importer(
    *, database_client: sessionmaker[Session], repository: RosterAgentPackageImportStore
) -> RosterAgentPackageImporter:
    """Share Agent App persistence; wire resource records and post-commit effects separately."""
    return RosterAgentPackageImporter(
        store=repository,
        resources=AgentPackageResourceImporter(
            store=SQLAlchemyAgentPackageResourceRepository(
                database_client, storage_type=StorageType(dify_config.STORAGE_TYPE)
            ),
            storage_backend=storage,
        ),
        allow_premium_site_settings=FeatureService.can_import_premium_site_settings,
        notify_created=lambda event, account_id, agent_id: AppService.notify_created_app(
            event=event, account_id=account_id, backing_agent_id=agent_id
        ),
        cache_dependencies=lambda app_id, dependencies: AppDslService.cache_import_dependencies(
            app_id=app_id, dependencies=dependencies
        ),
    )


def build_app_services(
    *,
    database_client: sessionmaker[Session],
    oauth: OAuthServerService,
    recommended_packages: RecommendedAppPackageService,
    agent_packages: RosterAgentPackageExporter,
    workspace_skills: WorkspaceSkillReader,
    agent_repository: AgentAppRepository,
    repository: ConsoleAppRepository,
    definitions: AppDefinitionQueryRepository,
    webapp_access: WebAppAccessQueryService,
    rbac_members: MemberService,
    rbac_resources: ResourceQueryService,
    tracing_configs: AppTracingConfigService,
    datasets: AccessibleDatasets,
) -> AppServices:
    open_editors = EditorNoticeGateway(emit=sio.emit)
    transfers = AppTransferGateway(
        session_factory=database_client,
        dsl_factory=AppDslService,
        packages=AppPackageService(),
        agent_packages=agent_packages,
        workspace_skills=workspace_skills,
        agent_importer=build_roster_agent_package_importer(
            database_client=database_client, repository=agent_repository
        ),
        recommended_packages=recommended_packages,
    )
    triggers = SQLAlchemyAppTriggerRepository(session_factory=database_client)
    dsl_imports = DslImportService(store=DslImportRepository(session_factory=database_client))
    workspaces = WorkspaceRepository(database_client)
    member_permissions = MemberAppPermissions(resources=rbac_resources, workspaces=workspaces)
    return AppServices(
        audio=AppAudioService(
            apps=repository,
            published=definitions,
            agents=agent_repository,
            provider=audio_provider_gateway,
            access=webapp_access,
        ),
        imports=AppImportService(
            accounts=SQLAlchemyAccountRepository(database_client), definitions=transfers, open_editors=open_editors
        ),
        exports=AppExportService(
            apps=AppExportRepository(session_factory=database_client), serialize=AppDslService.serialize_export_data
        ),
        dsl_imports=dsl_imports,
        package_folders=AppPackageFolderService(
            kind=WorkflowFolder(
                packages=transfers,
                validator=AppPackageService(),
                saves=transfers,
                graph=dsl_imports,
                tools=StepToolGateway(),
                schema=NodeStepSchema(),
                sign_ins=StepSignInRepository(session_factory=database_client),
                references=FolderReferences(
                    LinkedAgents(
                        agents=build_roster_agent_directory(database_client=database_client, rbac_members=rbac_members)
                    ),
                    SearchedKnowledge(knowledge_bases=KnowledgeBaseGateway(datasets=datasets)),
                ),
                plugins=InstalledPluginGateway(),
                models=UsableModelGateway(),
                open_editors=open_editors,
            ),
            limits=app_folder_limits(),
        ),
        discovery=AppDiscoveryService(
            apps=repository,
            workspaces=workspaces,
            access=EnterpriseAppDiscoveryAccess(),
        ),
        run_access=AppRunAccessService(console=member_permissions, web=webapp_access),
        webapp_access_settings=WebAppAccessSettingsService(
            apps=repository,
            permissions=member_permissions,
            store=EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseService.WebAppAuth),
            public_access_enabled=dify_config.WEBAPP_PUBLIC_ACCESS_ENABLED,
        ),
        console=ConsoleAppService(
            apps=repository,
            access=EnterpriseConsoleAppAccess(members=rbac_members),
            transfers=transfers,
            creators=CreatorsPlatformGateway(oauth=oauth),
            tracing=tracing_configs,
            lifecycle=AppLifecycleGateway(
                session_factory=database_client,
                stage_evaluation_cleanup=EvaluationService.stage_target_evaluation_cleanup,
            ),
        ),
        enterprise=EnterpriseAppService(
            apps=EnterpriseAppRepository(
                session_factory=database_client,
                app_web_url=dify_config.APP_WEB_URL,
                service_api_url=dify_config.SERVICE_API_URL,
            ),
            workflow_runs=WorkflowRepositoryFactory.create_api_workflow_run_repository(session_maker=database_client),
            now=naive_utc_now,
        ),
        triggers=triggers,
        trigger_status=AppTriggerService(triggers=triggers),
        # Retain the session only within the caller's publication transaction.
        create_trigger_publication_service=lambda session: AppTriggerPublicationService(
            sync_triggers=partial(triggers.sync_publication, session=session)
        ),
    )


def build_app_api_key_service(*, database_client: sessionmaker[Session]) -> AppApiKeyService:
    return AppApiKeyService(
        keys=AppApiKeyRepository(session_factory=database_client),
        cache=ApiTokenCache,
    )
