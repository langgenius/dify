"""Composition root for application services used by transport adapters."""

import json
import logging
import secrets
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import cast
from uuid import uuid4

import httpx
from flask import Flask, current_app, has_app_context
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_files import AgentCallFiles
from adapters.agent_call_launch import AgentCallLaunchGateway
from adapters.agent_call_material_access import RuntimeCallMaterialAccess
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from adapters.agent_call_runtime_access import RuntimeAgentCallAccess
from adapters.agent_call_target_access import ConsoleAgentCallTargetAccess
from adapters.agent_call_tracing import AgentCallTracing
from clients.plugin.auth import PluginCredentialAuthClient
from configs import dify_config
from core.db.session_factory import get_session_maker
from core.plugin.impl.trigger import PluginTriggerClient
from core.plugin.plugin_service import PluginService
from core.schemas.schema_manager import SchemaManager
from core.tools.tool_file_manager import ToolFileManager
from core.tools.tool_manager import ToolManager
from enums import DeploymentEdition, WebAppAccessMode
from extensions.application_services.account import AccountServices, build_account_services
from extensions.application_services.agent import (
    AgentAppServices,
    build_agent_app_repository,
    build_agent_app_services,
    build_agent_difyctl_pat_service,
    build_agent_file_request_service,
    build_agent_invite_options_service,
    build_agent_llm_inner_service,
    build_agent_observability,
    build_agent_resource_collection_service,
    build_agent_sandbox_usage_service,
    build_agent_tool_inner_service,
    build_agent_version_service,
    build_workflow_composer,
    build_workspace_skill_reader,
)
from extensions.application_services.agent_retirement import build_workflow_agent_retirement_service
from extensions.application_services.app import AppServices, build_app_api_key_service, build_app_services
from extensions.application_services.authorization_server import (
    AuthorizationServerServices,
    build_authorization_server_services,
)
from extensions.application_services.consumer import build_consumer_service
from extensions.application_services.data_sources import (
    DataSourceServices,
    build_data_source_credentials,
    build_data_source_services,
)
from extensions.application_services.datasets import build_dataset_dependencies
from extensions.application_services.draft_variables import DraftVariableServices, build_draft_variable_services
from extensions.application_services.end_user_connections import (
    build_end_user_connection_oauth,
    build_end_user_connection_preflight,
    build_end_user_connection_runtime,
    build_end_user_connection_selections,
    build_end_user_connections,
)
from extensions.application_services.external_agents import ExternalAgentServices, build_external_agent_services
from extensions.application_services.installed_app import InstalledAppServices, build_installed_app_services
from extensions.application_services.knowledge import (
    KnowledgeServices,
    build_dataset_api_key_service,
    build_knowledge_services,
)
from extensions.application_services.knowledge_agent import (
    KnowledgeAgentServices,
    build_knowledge_agent_policy,
    build_knowledge_agent_services,
)
from extensions.application_services.knowledge_fs import KnowledgeFSServices, build_knowledge_fs_services
from extensions.application_services.moderation import build_moderation_service
from extensions.application_services.native_agent_calls import build_native_agent_calls
from extensions.application_services.personal_access_token import build_personal_access_token_service
from extensions.application_services.rbac import RBACServices, build_rbac_services
from extensions.application_services.resource_access_token import build_resource_access_token_service
from extensions.application_services.system import (
    build_code_based_extension_service,
    build_feature_queries,
    build_version_service,
)
from extensions.application_services.tracing import TracingServices, build_tracing_services
from extensions.application_services.trial_app import TrialAppServices, build_trial_app_services
from extensions.application_services.trigger import TriggerServices, build_trigger_services
from extensions.application_services.workspace import (
    WorkspaceServices,
    build_workspace_membership_services,
    build_workspace_services,
)
from extensions.ext_redis import RedisClientWrapper, redis_client
from extensions.ext_storage import storage
from extensions.tracing import bind_tracing
from libs.datetime_utils import naive_utc_now
from libs.helper import RateLimiter
from libs.passport import PassportService
from models.model import App, EndUser
from models.utils.file_input_compat import restore_input_files
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.account_activation_repository import SQLAlchemyAccountActivationRepository
from repositories.account_integration_repository import SQLAlchemyAccountIntegrationRepository
from repositories.agent.agent_roster_repository import SQLAlchemyAgentRosterRepository
from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.files import AgentCallFileRepository
from repositories.agent_calls.log_sources import AgentCallLogSources
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from repositories.agent_calls.scheduling import SqlAlchemyNativeCallScheduling
from repositories.agent_calls.tracing import AgentCallTraceRepository
from repositories.annotation_import_job_repository import RedisAnnotationImportJobRepository
from repositories.annotation_reply_job_repository import RedisAnnotationReplyJobRepository
from repositories.annotation_repository import AnnotationRepository
from repositories.api_based_extension_repository import APIBasedExtensionRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app.mcp_server_repository import AppMCPServerRepository
from repositories.app.site_command_repository import AppSiteCommandRepository
from repositories.app.tracing_config_repository import SQLAlchemyAppTracingConfigRepository
from repositories.app.workflow_comment_repository import WorkflowCommentRepository
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from repositories.app_preview_query_repository import AppPreviewQueryRepository
from repositories.app_scoped_end_user_repository import AppScopedEndUserRepo
from repositories.app_statistic_query_repository import AppStatisticQueryRepository
from repositories.conversation.message_file_preview_repository import MessageFilePreviewQueryRepository
from repositories.conversation_repository import ConversationRepository
from repositories.conversation_variable_repository import ConversationVariableRepository
from repositories.credentials.inner_repository import SQLAlchemyInnerCredentialRepository
from repositories.credentials.query_repository import CredentialQueryRepository
from repositories.end_user_connection_repository import EndUserConnectionRepository
from repositories.explore_banner_query_repository import ExploreBannerQueryRepository
from repositories.file.file_grant_repository import FileGrantRepository
from repositories.file.plugin_file_upload_repository import SQLAlchemyPluginFileUploadOwnerRepository
from repositories.file.tool_file_repository import ToolFileRepository
from repositories.file.upload_file_delivery_repository import UploadFileDeliveryQueryRepository
from repositories.file_transfer_repository import SQLAlchemyFileTransferRepository
from repositories.installation_state_repository import InstallationStateRepository
from repositories.log_export_email_repository import LogExportEmailRepository
from repositories.message_repository import MessageRepository
from repositories.network_access_group_repository import SQLAlchemyNetworkAccessGroupAppRepository
from repositories.oauth.device_token_repository import SQLAlchemyOAuthDeviceTokenRepository
from repositories.oauth_server_repository import RedisOAuthServerTokenRepository, SQLAlchemyOAuthServerRepository
from repositories.recommended_app_catalog_repository import DatabaseRecommendedAppCatalogRepository
from repositories.run_job_result_repository import SQLAlchemyRunResultReader
from repositories.run_job_store import RedisRunJobStore
from repositories.saved_message_repository import SQLAlchemySavedMessageRepository
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from repositories.sqlalchemy_execution_extra_content_repository import SQLAlchemyExecutionExtraContentRepository
from repositories.step_by_step_tour_repository import SQLAlchemyStepByStepTourStateRepository
from repositories.tag_repository import TagRepository
from repositories.trial_app_repository import TrialAppRepository
from repositories.trigger.subscription_repository import TriggerSubscriptionRepository
from repositories.web_migration_repository import WebMigrationRepository
from repositories.web_passport_repository import WebPassportRepository
from repositories.webapp_access_query_repository import WebAppAccessQueryRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from repositories.workflow.human_input.file_upload_repository import SQLAlchemyHumanInputFileUploadRepository
from repositories.workflow.inner_query_repository import SQLAlchemyInnerWorkflowQueryRepository
from repositories.workflow_app_log_query_repository import WorkflowAppLogQueryRepository
from repositories.workflow_run_archive_repository import WorkflowRunArchiveBundleQueryRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.account.adapters import (
    InstallationTelemetryGateway,
    RedisInvitationTokenStore,
)
from services.account.forgot_password_adapters import RedisForgotPasswordSecurityGateway
from services.account.forgot_password_service import (
    FORGOT_PASSWORD_SEND_RATE_LIMIT_MAX_ATTEMPTS,
    FORGOT_PASSWORD_SEND_RATE_LIMIT_PREFIX,
    FORGOT_PASSWORD_SEND_RATE_LIMIT_WINDOW_SECONDS,
)
from services.account.login_adapters import RedisConsoleAuthSecurityGateway
from services.account.service import AccountSetupProvisioner
from services.account_password_hasher import DefaultAccountPasswordHasher
from services.agent.agent_tracing_config_service import AgentTracingConfigService
from services.agent.app_composer import redact_published_agent_composer
from services.agent.difyctl_pat_service import AgentDifyctlPatService
from services.agent.file_request_service import AgentFileRequestService
from services.agent.invite_options import AgentInviteOptionsService
from services.agent.llm_inner_service import AgentLLMInnerService
from services.agent.log_command_service import AgentLogCommandService
from services.agent.observability_contracts import AgentLogExportFilters, AgentObservability
from services.agent.resource_collection_service import AgentResourceCollectionService
from services.agent.retirement_service import WorkflowAgentRetirementService
from services.agent.roster_package import RosterAgentPackageExporter
from services.agent.runtime_usage_service import SandboxUsageService
from services.agent.statistics_service import AgentStatisticsService
from services.agent.tool_inner_service import AgentToolInnerService
from services.agent.version_service import AgentVersionService
from services.agent.workflow_composer import WorkflowComposer
from services.agent.workflow_composer_store import WorkflowComposerStore
from services.agent_call_targets.service import CallTargetCatalog, RuntimeTargetResolver
from services.agent_calls.contracts import DispatchInput, TargetKind
from services.agent_calls.external_contracts import ExternalCallSnapshot
from services.agent_calls.external_execution import ExternalAgentCallWorker
from services.agent_calls.logs import AgentCallLogs
from services.agent_calls.native_execution import NativeAgentCallWorker
from services.agent_calls.runtime_policy import RuntimeAgentCallPolicy
from services.agent_calls.scheduling import LOCAL_TARGETS, DispatchLimits
from services.agent_calls.service import AgentCallService
from services.annotation_command_service import AnnotationCommandService
from services.annotation_import_service import AnnotationImportLimits, AnnotationImportQuota, AnnotationImportService
from services.annotation_query import AnnotationQuery
from services.annotation_reply_service import AnnotationReplyService
from services.api_based_extension_adapters import APIBasedExtensionPingProbe, WorkspaceTokenCipher
from services.api_based_extension_application_service import APIBasedExtensionApplicationService
from services.api_moderation_adapters import request_inputs, request_outputs
from services.api_moderation_service import APIModerationService
from services.app.advanced_prompt_template_service import AdvancedPromptTemplateService
from services.app.api_key_service import AppApiKeyService
from services.app.mcp_server_service import AppMCPServerService
from services.app.workflow_comment_mention_gateway import CeleryWorkflowCommentMentionNotifier
from services.app.workflow_comment_service import WorkflowCommentService
from services.app_definition_query_service import AppDefinitionQueryService
from services.app_generate_service import AppGenerateService
from services.app_preview_details_adapters import AppPreviewDetailsRuntime
from services.app_preview_details_service import AppPreviewDetails
from services.app_preview_query_service import AppPreviewQueryService
from services.app_scoped_end_user_query_service import AppScopedEndUserQueryService
from services.app_scoped_end_user_service import AppScopedEndUserService
from services.app_site_service import AppSiteService
from services.app_statistic_query import AppStatisticQuery
from services.app_task_service import AppTaskControlService
from services.app_tracing_config_service import AppTracingConfigService
from services.billing_portal_service import BillingPortalService
from services.billing_service import BillingService
from services.code_based_extension_service import CodeBasedExtensionService
from services.compliance_download_service import ComplianceDownloadService
from services.consumer_service import ConsumerService
from services.conversation_command_service import ConversationCommandService
from services.conversation_name_generator import DefaultModelConversationNameGenerator
from services.conversation_name_service import ConversationNameService
from services.conversation_query_service import ConversationQueryService
from services.conversation_service import ConversationService
from services.conversation_variable_command_service import ConversationVariableCommandService
from services.conversation_variable_query import ConversationVariableQuery
from services.credentials.inner_service import InnerCredentialService
from services.credentials.query import CredentialQuery
from services.data_source.auth.provider_gateway import DatasourceCredentialManagementAccess
from services.deployment_credential_composition import build_deployment_credential_service
from services.end_user_connection_adapters import PluginApiKeyCredentialGateway
from services.end_user_connection_revision_adapters import PluginConnectionRevisions
from services.end_user_connections.execution import ConnectionExecutionService
from services.end_user_connections.management import ConnectionService
from services.end_user_connections.oauth import OAuthConnectionService
from services.end_user_connections.preflight import ConnectionPreflightService
from services.end_user_connections.runtime import ConnectionRuntimeService
from services.end_user_connections.selections import ConnectionSelectionService
from services.enterprise.enterprise_service import EnterpriseService
from services.enterprise.rbac_service import RBACService
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.entities.file_grant_entities import FileGrantLimits
from services.errors.enterprise import EnterpriseServiceError
from services.explore_banner_query_service import ExploreBannerQueryService
from services.feature_query_service import FeatureQueryService
from services.feature_service import FeatureService
from services.feature_service_gateway import FeatureServiceGateway
from services.file_adapters import build_file_service
from services.file_grant_gateways import FileGrantFileGateway, FileGrantRemoteFileGateway, FileGrantTokenGateway
from services.file_grant_service import FileGrantService
from services.file_service import FileService
from services.file_transfer import (
    BUSY_RETRY_AFTER,
    DOWNLOAD_LINK_LIFE,
    MAX_UNPACKED_FILES,
    UPLOAD_LINK_LIFE,
    FileTransferService,
    TransferLimits,
)
from services.human_input_file_upload_service import HumanInputFileUploadService
from services.init_validation_service import InitValidationService
from services.inner_mail_service import InnerMailService
from services.knowledge.api_key_service import DatasetApiKeyService
from services.knowledge_fs.builtin_tool.knowledge_fs.knowledge_fs import KnowledgeFSProvider
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.knowledge_fs.workflow_runtime import build_knowledge_fs_node_dependencies
from services.message_feedback_service import MessageFeedbackService
from services.message_file_preview_service import MessageFilePreviewService
from services.message_more_like_this_generator import MessageMoreLikeThisGenerator
from services.message_more_like_this_service import MessageMoreLikeThisService
from services.message_query_adapters import ExecutionExtraContentReader, MessageFileResolver
from services.message_query_service import MessageQueryService
from services.message_suggested_questions_generator import SuggestedQuestionsGenerator
from services.message_suggested_questions_queries import SuggestedQuestionsQuery
from services.message_suggested_questions_service import MessageSuggestedQuestions, MessageSuggestedQuestionsService
from services.moderation_service import ModerationService
from services.network_access_group_gateway import (
    BillingNetworkAccessGroupEntitlementGateway,
    NetworkAccessGroupGateway,
)
from services.network_access_group_service import NetworkAccessGroupService
from services.notification_gateway import BillingNotificationGateway
from services.notification_service import NotificationService
from services.oauth_device_adapters import (
    DifyConfigOAuthDeviceSettings,
    EnterpriseOAuthDeviceSSOGateway,
    EnvironmentOAuthDeviceTokenTTLPolicy,
    OAuthDeviceTokenIssuanceGateway,
    RedisExternalApprovalLimiter,
)
from services.oauth_device_application_service import (
    DeviceWorkspaceQuery,
    OAuthDeviceAccountQuery,
    OAuthDeviceApplicationService,
)
from services.oauth_device_flow import DeviceFlowRedis
from services.oauth_server_service import OAUTH_ACCESS_TOKEN_EXPIRES_IN, OAuthServerService
from services.openapi_execution_service import OpenApiExecutionService
from services.personal_access_token_service import PersonalAccessTokenService
from services.plugin.app_invocation import PluginAppInvocationService
from services.plugin.node_invocation import PluginNodeInvocationService
from services.plugin.tool_invocation import PluginToolInvocationService
from services.plugin_file_upload_gateway import ToolFilePluginUploadGateway
from services.plugin_file_upload_service import PluginFileUploadService
from services.rbac.agent_list_gateway import AgentListVisibilityGateway
from services.recommended_app_catalog_gateway import (
    BuiltinRecommendedAppCatalogGateway,
    RecommendedAppCatalogRouter,
    RemoteRecommendedAppCatalogGateway,
)
from services.recommended_app_package_service import RecommendedAppPackageService
from services.recommended_app_query_service import RecommendedAppQueryService
from services.remote_file_service import RemoteFileService
from services.resource_access_token_service import ResourceAccessTokenService
from services.retention.agent.log_export_csv import AgentLogCsvWriter
from services.retention.conversation.log_export_csv import ConversationLogCsvWriter
from services.retention.log_export_command import LogExportCommandService
from services.retention.log_export_email import LogExportEmailNotifications
from services.retention.log_export_storage import (
    issue_log_export_download_url,
    open_log_export_csv_stream,
    store_console_log_export_csv,
)
from services.retention.log_export_task import (
    AgentLogExportTask,
    ConversationLogExportTask,
    LogExportKind,
    LogExportResults,
    LogExportTaskService,
    WorkflowLogExportTask,
)
from services.retention.log_export_task_cache import RedisLogExportResults, RedisLogExportTasks
from services.retention.workflow_run.archive_download_adapters import (
    dispatch_workflow_run_archive_deletion_task,
    dispatch_workflow_run_archive_download_task,
    sign_workflow_run_archive_download_url,
)
from services.retention.workflow_run.archive_download_task_cache import WorkflowRunArchiveDownloadTaskCache
from services.retention.workflow_run.archive_log_service import WorkflowRunArchiveService
from services.retention.workflow_run.log_export_csv import WorkflowLogCsvWriter
from services.run_job import RunJobService
from services.saved_message_service import SavedMessageService
from services.schema_definition_service import SchemaDefinitionService
from services.setup_adapters import RedisSetupLock
from services.setup_service import SetupService
from services.snippet_generate_service import SnippetGenerateService
from services.snippet_service import SnippetService
from services.step_by_step_tour_service import StepByStepTourService
from services.system_feature_service import SystemFeatureService
from services.tag_application_service import TagApplicationService
from services.tool_file_download_service import ToolFileDownloadService
from services.tracing.adapters import StoredPolicyTraceScopes
from services.trigger.provider_loader import PluginTriggerProviderLoader
from services.trigger.workflow_dispatch_gateway import AppScopedTriggerEndUsers
from services.upload_file_delivery_service import UploadFileDeliveryService
from services.version_service import VersionService
from services.web_app_runtime_query_service import WebAppRuntimeQueryService
from services.web_authentication_adapters import (
    AccountWebAuthenticationSecurityGateway,
    LoggingWebAuthenticationAuditGateway,
    PassportWebAppSessionGateway,
    TokenManagerWebAuthenticationGateway,
)
from services.web_authentication_service import WebAuthenticationService
from services.web_identity_service import WebIdentityService
from services.web_login_handoff import WebLoginHandoffService
from services.web_login_handoff_adapters import RedisWebLoginGrantStore
from services.web_migration_service import WebMigrationService
from services.web_passport_gateways import PassportTokenGateway
from services.web_passport_service import WebPassportService
from services.webapp_access_adapters import EnterpriseWebAppAccessPolicyGateway
from services.webapp_access_query_service import WebAppAccessQueryService, WebAppAccessUnavailableError
from services.workflow.inner_query_service import InnerWorkflowQueryService
from services.workflow_app_log_contracts import WorkflowLogExportFilters
from services.workflow_app_log_query_service import WorkflowAppLogQueryService
from services.workflow_run_agg import WorkflowRunAgg
from services.workflow_run_service import WorkflowRunService
from services.workflow_service import WorkflowService
from services.workflow_statistic_query_service import WorkflowStatisticQueryService
from services.workflow_test_credential_adapters import (
    BuilderTestAccessGateway,
    DraftTestCredentialPlanner,
    WorkspaceTestCredentialGateway,
)
from services.workflow_test_credentials import WorkflowTestCredentialService
from services.workspace.gateways import WorkspaceInvitationGateway
from tasks.annotation.add_annotation_to_index_task import add_annotation_to_index_task
from tasks.annotation.batch_import_annotations_task import batch_import_annotations_task
from tasks.annotation.delete_annotation_index_task import delete_annotation_index_task
from tasks.annotation.disable_annotation_reply_task import disable_annotation_reply_task
from tasks.annotation.enable_annotation_reply_task import enable_annotation_reply_task
from tasks.annotation.update_annotation_to_index_task import update_annotation_to_index_task
from tasks.collect_agent_resources_task import enqueue_agent_resource_collection
from tasks.log_export_tasks import dispatch_log_export_head
from tasks.mail_inner_task import enqueue_inner_mail
from tasks.mail_log_export_task import dispatch_log_export_email

logger = logging.getLogger(__name__)

_EXTENSION_KEY = "application_services"
_TRANSFER_TOKEN_BYTES = 32


# TODO: Normalize EnterpriseService.WebAppAuth result/error contracts in the SDK,
# migrate its callers, then inject its batch methods directly and remove these wrappers.
# Define SDK errors for timeouts, transport failures, upstream status and invalid
# responses before adding finer HTTP mappings; these wrappers report unavailability.
# Validate required fields and real booleans there, replacing legacy permission
# truthiness conversion. Missing fields currently become False, {} or a default mode.
# Replace response-shape ValueError/KeyError/AttributeError with typed SDK errors;
# ordinary ValueError can still reach the global 400 invalid_param handler. The
# lost field information cannot be recovered by translating exceptions here.
def _batch_get_enterprise_webapp_access_modes(*, app_ids: Sequence[str]) -> Mapping[str, WebAppAccessMode]:
    try:
        settings = EnterpriseService.WebAppAuth.batch_get_app_access_mode_by_id(list(app_ids))
    except (EnterpriseServiceError, httpx.RequestError, json.JSONDecodeError, UnicodeDecodeError, ValidationError) as e:
        raise WebAppAccessUnavailableError from e
    access_modes: dict[str, WebAppAccessMode] = {}
    for app_id, setting in settings.items():
        try:
            access_mode = WebAppAccessMode(setting.access_mode)
        except ValueError:
            logger.warning("Skipping invalid web app access mode %r for app %s", setting.access_mode, app_id)
            continue
        access_modes[app_id] = access_mode
    return access_modes


def _batch_get_enterprise_webapp_user_permissions(*, user_id: str, app_ids: Sequence[str]) -> Mapping[str, bool]:
    try:
        permissions = EnterpriseService.WebAppAuth.batch_is_user_allowed_to_access_webapps(
            user_id=user_id, app_ids=list(app_ids)
        )
    except (EnterpriseServiceError, httpx.RequestError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise WebAppAccessUnavailableError from e
    return {app_id: bool(allowed) for app_id, allowed in permissions.items()}


class _RedisInnerCredentialCacheInvalidator:
    """Best-effort Redis cache invalidator for inner provider and credential mutations."""

    def __init__(self, *, redis: RedisClientWrapper) -> None:
        self._redis = redis

    def invalidate_provider_config(self, tenant_ids: Sequence[str]) -> None:
        from core.provider_manager import ProviderManager

        for tenant_id in dict.fromkeys(tenant_ids):
            try:
                ProviderManager.invalidate_configurations_cache(tenant_id)
            except Exception:
                logger.warning("Failed to invalidate provider configuration cache for tenant %s", tenant_id)

    def invalidate_provider_credentials(self, entries: Sequence[tuple[str, str]]) -> None:
        from core.helper.model_provider_cache import ProviderCredentialsCache, ProviderCredentialsCacheType

        for tenant_id, identity_id in dict.fromkeys(entries):
            try:
                ProviderCredentialsCache(
                    tenant_id=tenant_id,
                    identity_id=identity_id,
                    cache_type=ProviderCredentialsCacheType.PROVIDER,
                    redis=self._redis,
                ).delete()
            except Exception:
                logger.warning("Failed to invalidate provider credential cache %s:%s", tenant_id, identity_id)

    def invalidate_model_credentials(self, entries: Sequence[tuple[str, str]]) -> None:
        from core.helper.model_provider_cache import ProviderCredentialsCache, ProviderCredentialsCacheType

        for tenant_id, identity_id in dict.fromkeys(entries):
            try:
                ProviderCredentialsCache(
                    tenant_id=tenant_id,
                    identity_id=identity_id,
                    cache_type=ProviderCredentialsCacheType.MODEL,
                    redis=self._redis,
                ).delete()
            except Exception:
                logger.warning("Failed to invalidate model credential cache %s:%s", tenant_id, identity_id)

    def invalidate_load_balancing_credentials(self, entries: Sequence[tuple[str, str]]) -> None:
        from core.helper.model_provider_cache import ProviderCredentialsCache, ProviderCredentialsCacheType

        for tenant_id, identity_id in dict.fromkeys(entries):
            try:
                ProviderCredentialsCache(
                    tenant_id=tenant_id,
                    identity_id=identity_id,
                    cache_type=ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
                    redis=self._redis,
                ).delete()
            except Exception:
                logger.warning("Failed to invalidate load-balancing credential cache %s:%s", tenant_id, identity_id)

    def invalidate_tool_credentials(self, entries: Sequence[tuple[str, str, str]]) -> None:
        from core.helper.provider_cache import ToolProviderCredentialsCache
        from models.provider_ids import ToolProviderID

        for tenant_id, provider, credential_id in dict.fromkeys(entries):
            provider_keys = {provider}
            try:
                tp = ToolProviderID(provider)
                provider_keys.add(str(tp))
                if str(ToolProviderID(tp.provider_name)) == str(tp):
                    provider_keys.add(tp.provider_name)
            except ValueError:
                pass
            for provider_key in provider_keys:
                try:
                    ToolProviderCredentialsCache(
                        tenant_id=tenant_id,
                        provider=provider_key,
                        credential_id=credential_id,
                        redis=self._redis,
                    ).delete()
                except Exception:
                    logger.warning(
                        "Failed to invalidate tool credential cache %s:%s:%s",
                        tenant_id,
                        provider_key,
                        credential_id,
                    )


@dataclass(frozen=True, slots=True)
class AppScopedEndUserServices:
    commands: AppScopedEndUserService[EndUser]
    queries: AppScopedEndUserQueryService


@dataclass(frozen=True, slots=True)
class ApplicationServices:
    consumer: ConsumerService
    moderation: ModerationService
    api_moderation: APIModerationService
    annotation_commands: AnnotationCommandService
    annotation_imports: AnnotationImportService
    annotation_queries: AnnotationQuery
    annotation_reply: AnnotationReplyService
    rbac: RBACServices
    agent_apps: AgentAppServices
    agent_resource_collection: AgentResourceCollectionService
    workflow_agent_retirement: WorkflowAgentRetirementService
    agent_file_requests: AgentFileRequestService
    agent_llm: AgentLLMInnerService
    agent_tools: AgentToolInnerService
    agent_sandbox_usage: SandboxUsageService
    plugin_apps: PluginAppInvocationService
    plugin_nodes: PluginNodeInvocationService
    plugin_tools: PluginToolInvocationService
    snippets: SnippetService
    draft_variables: DraftVariableServices
    snippet_generation: SnippetGenerateService
    app_generation: AppGenerateService
    workflow_composer_store: WorkflowComposerStore
    workflow_composer: WorkflowComposer
    call_target_catalog: CallTargetCatalog
    agent_calls: AgentCallService
    agent_call_parents: AgentCallParentRuntime
    agent_call_launch: AgentCallLaunchGateway
    agent_call_files: AgentCallFiles
    agent_call_logs: AgentCallLogs
    agent_call_trace_repository: AgentCallTraceRepository
    agent_call_log_sources: AgentCallLogSources
    native_agent_calls: NativeAgentCallWorker | None
    external_agent_calls: ExternalAgentCallWorker | None
    native_call_work: AgentCallRuntimeRegistration
    agent_versions: AgentVersionService
    agent_difyctl_pat: AgentDifyctlPatService
    agent_invite_options: AgentInviteOptionsService
    agent_observability: AgentObservability
    agent_log_commands: AgentLogCommandService
    agent_statistics: AgentStatisticsService
    agent_log_exports: LogExportTaskService[AgentLogExportFilters]
    advanced_prompt_templates: AdvancedPromptTemplateService
    code_based_extensions: CodeBasedExtensionService
    api_based_extensions: APIBasedExtensionApplicationService
    credential_queries: CredentialQuery
    inner_credentials: InnerCredentialService
    workflow_test_credentials: WorkflowTestCredentialService
    accounts: AccountServices
    app_api_keys: AppApiKeyService
    dataset_api_keys: DatasetApiKeyService
    resource_access_tokens: ResourceAccessTokenService
    personal_access_tokens: PersonalAccessTokenService
    openapi_executions: OpenApiExecutionService
    apps: AppServices
    app_definitions: AppDefinitionQueryService
    app_mcp_servers: AppMCPServerService
    app_preview_details: AppPreviewDetails
    app_previews: AppPreviewQueryService
    app_sites: AppSiteService
    conversation_variables: ConversationVariableQuery
    conversation_variable_commands: ConversationVariableCommandService
    app_statistics: AppStatisticQuery
    app_tracing_configs: AppTracingConfigService
    agent_tracing_configs: AgentTracingConfigService
    billing_portal: BillingPortalService
    compliance_downloads: ComplianceDownloadService
    conversation_names: ConversationNameService
    conversation_commands: ConversationCommandService
    conversation_queries: ConversationQueryService
    conversation_log_exports: LogExportTaskService[ConsoleConversationLogFilters]
    log_export_command: LogExportCommandService
    log_export_email_notifications: LogExportEmailNotifications
    log_export_email_repository: LogExportEmailRepository
    log_export_results: LogExportResults
    data_sources: DataSourceServices
    knowledge: KnowledgeServices
    knowledge_fs: KnowledgeFSServices
    knowledge_agent: KnowledgeAgentServices
    authorization_server: AuthorizationServerServices
    app_scoped_end_users: AppScopedEndUserServices
    webapp_access: WebAppAccessQueryService
    web_authentication: WebAuthenticationService
    web_app_runtime: WebAppRuntimeQueryService
    explore_banner_queries: ExploreBannerQueryService
    schema_definitions: SchemaDefinitionService
    setup: SetupService
    versions: VersionService
    feature_queries: FeatureQueryService
    file_grants: FileGrantService
    files: FileService
    human_input_file_uploads: HumanInputFileUploadService
    message_feedbacks: MessageFeedbackService
    message_queries: MessageQueryService
    message_file_previews: MessageFilePreviewService
    message_suggested_questions: MessageSuggestedQuestions
    message_more_like_this: MessageMoreLikeThisService
    plugin_file_uploads: PluginFileUploadService
    tool_file_downloads: ToolFileDownloadService
    upload_file_delivery: UploadFileDeliveryService
    oauth_server: OAuthServerService
    oauth_device: OAuthDeviceApplicationService
    init_validation: InitValidationService
    installed_apps: InstalledAppServices
    notifications: NotificationService
    network_access_groups: NetworkAccessGroupService
    step_by_step_tour: StepByStepTourService
    recommended_app_queries: RecommendedAppQueryService
    recommended_app_packages: RecommendedAppPackageService
    remote_files: RemoteFileService
    saved_messages: SavedMessageService
    app_tasks: AppTaskControlService
    run_jobs: RunJobService
    file_transfers: FileTransferService
    trial_apps: TrialAppServices
    workflow_run_archives: WorkflowRunArchiveService
    workflow_runs: WorkflowRunService
    inner_workflows: InnerWorkflowQueryService
    workspaces: WorkspaceServices
    triggers: TriggerServices
    workflow_app_logs: WorkflowAppLogQueryService
    workflow_log_exports: LogExportTaskService[WorkflowLogExportFilters]
    workflow_comments: WorkflowCommentService
    inner_mail: InnerMailService
    web_passport: WebPassportService[tuple[App, EndUser]]
    web_identity: WebIdentityService
    web_login_handoff: WebLoginHandoffService
    connection_selections: ConnectionSelectionService
    end_user_connection_execution: ConnectionExecutionService
    end_user_connection_runtime: ConnectionRuntimeService
    web_migration: WebMigrationService
    end_user_connections: ConnectionService
    end_user_connection_oauth: OAuthConnectionService
    end_user_connection_preflight: ConnectionPreflightService
    tags: TagApplicationService
    workflow_statistics: WorkflowStatisticQueryService
    tracing: TracingServices
    external_agents: ExternalAgentServices


def build_webapp_access(
    *, webapp_access_repository: WebAppAccessQueryRepository, webapp_auth_enabled: bool
) -> WebAppAccessQueryService:
    return WebAppAccessQueryService(
        access=webapp_access_repository,
        policy=EnterpriseWebAppAccessPolicyGateway(webapp_auth=EnterpriseService.WebAppAuth),
        webapp_auth_enabled=webapp_auth_enabled,
        get_access_modes=_batch_get_enterprise_webapp_access_modes,
        get_user_permissions=_batch_get_enterprise_webapp_user_permissions,
    )


def _build_oauth_server_service(
    *,
    database_client: sessionmaker[Session],
    redis: RedisClientWrapper,
) -> OAuthServerService:
    return OAuthServerService(
        repository=SQLAlchemyOAuthServerRepository(session_factory=database_client),
        tokens=RedisOAuthServerTokenRepository(redis=redis),
        access_token_expires_in=OAUTH_ACCESS_TOKEN_EXPIRES_IN,
    )


def _build_oauth_device_service(
    *,
    database_client: sessionmaker[Session],
    redis: RedisClientWrapper,
    accounts: OAuthDeviceAccountQuery,
    workspaces: DeviceWorkspaceQuery,
) -> OAuthDeviceApplicationService:
    token_repository = SQLAlchemyOAuthDeviceTokenRepository(session_factory=database_client, redis=redis)
    return OAuthDeviceApplicationService(
        store=DeviceFlowRedis(redis),
        accounts=accounts,
        workspaces=workspaces,
        tokens=OAuthDeviceTokenIssuanceGateway(
            tokens=token_repository,
            ttl_policy=EnvironmentOAuthDeviceTokenTTLPolicy(),
        ),
        sso=EnterpriseOAuthDeviceSSOGateway(
            redis=redis,
            enterprise_service=EnterpriseService(),
        ),
        external_approval_limiter=RedisExternalApprovalLimiter(redis=redis),
        settings=DifyConfigOAuthDeviceSettings(),
    )


def _build_file_transfer_service(*, database_client: sessionmaker[Session]) -> FileTransferService:
    return FileTransferService(
        transfers=SQLAlchemyFileTransferRepository(session_factory=database_client),
        blobs=storage,
        limits=TransferLimits(
            ttl=timedelta(seconds=dify_config.FILE_TRANSFER_TTL_SECONDS),
            upload_link_life=UPLOAD_LINK_LIFE,
            download_link_life=DOWNLOAD_LINK_LIFE,
            max_bytes=dify_config.FILE_TRANSFER_MAX_BYTES,
            max_unpacked_bytes=dify_config.FILE_TRANSFER_MAX_BYTES,
            max_unpacked_files=MAX_UNPACKED_FILES,
            max_per_owner=dify_config.FILE_TRANSFER_MAX_PER_OWNER,
            max_active=dify_config.FILE_TRANSFER_MAX_ACTIVE,
            busy_retry_after=BUSY_RETRY_AFTER,
        ),
        now=naive_utc_now,
        new_token=lambda: secrets.token_urlsafe(_TRANSFER_TOKEN_BYTES),
    )


def _build_file_grant_service(*, repository: FileGrantRepository, files: FileService) -> FileGrantService:
    """Wire the file grant service to the shared file metadata repository."""
    return FileGrantService(
        repository=repository,
        files=FileGrantFileGateway(
            load_end_user=repository.get_end_user,
            subject_exists=repository.subject_exists,
            file_service=files,
            tool_files=ToolFileManager(),
            storage=storage,
        ),
        remote_files=FileGrantRemoteFileGateway(),
        tokens=FileGrantTokenGateway(
            secret_key=dify_config.SECRET_KEY,
            external_files_url=dify_config.FILES_URL,
            internal_files_url=dify_config.INTERNAL_FILES_URL or dify_config.FILES_URL,
            content_token_ttl_seconds=dify_config.FILES_ACCESS_TIMEOUT,
            now=lambda: int(time.time()),
        ),
        limits=FileGrantLimits(
            file_size_limit=dify_config.UPLOAD_FILE_SIZE_LIMIT,
            image_file_size_limit=dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT,
            audio_file_size_limit=dify_config.UPLOAD_AUDIO_FILE_SIZE_LIMIT,
            video_file_size_limit=dify_config.UPLOAD_VIDEO_FILE_SIZE_LIMIT,
            workflow_file_upload_limit=dify_config.WORKFLOW_FILE_UPLOAD_LIMIT,
            batch_count_limit=dify_config.UPLOAD_FILE_BATCH_LIMIT,
        ),
        now=lambda: int(time.time()),
    )


def _collect_agent_workspaces(*, tenant_id: str, agent_workspace_ids: tuple[str, ...]) -> None:
    """Enqueue physical collection of committed RETIRED Agent workspaces of a tenant."""
    enqueue_agent_resource_collection(tenant_id=tenant_id, workspace_ids=agent_workspace_ids)


def _get_annotation_import_quota(*, tenant_id: str) -> AnnotationImportQuota | None:
    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
        return None
    quota = FeatureService.get_features(tenant_id, exclude_vector_space=True).annotation_quota_limit
    return AnnotationImportQuota(limit=quota.limit, size=quota.size)


def build_application_services(
    *,
    database_client: sessionmaker[Session],
    deployment_edition: DeploymentEdition,
    initialization_password: str,
    redis: RedisClientWrapper,
) -> ApplicationServices:
    app_tasks = AppTaskControlService(redis_client=redis)
    installation_state = InstallationStateRepository(session_factory=database_client)
    app_definition_repository = AppDefinitionQueryRepository(session_factory=database_client)
    app_definitions = AppDefinitionQueryService(
        definitions=app_definition_repository,
        plugin_verified=PluginService.is_plugin_verified,
        plugin_readme=PluginService.fetch_plugin_readme,
        plugin_asset=PluginService.extract_asset,
        connection_revisions=PluginConnectionRevisions(
            providers=PluginApiKeyCredentialGateway(auth=PluginCredentialAuthClient()),
            snapshots=EndUserConnectionRepository(session_factory=database_client),
        ),
        builtin_icon_url_prefix=(
            dify_config.CONSOLE_API_URL + "/console/api/workspaces/current/tool-provider/builtin/"
        ),
    )
    webapp_auth_enabled = SystemFeatureService.is_webapp_auth_enabled(deployment_edition=deployment_edition)
    webapp_access_repository = WebAppAccessQueryRepository(session_factory=database_client)
    webapp_access = build_webapp_access(
        webapp_access_repository=webapp_access_repository, webapp_auth_enabled=webapp_auth_enabled
    )
    app_preview_repository = AppPreviewQueryRepository(session_factory=database_client)
    feature_gateway = FeatureServiceGateway()
    accounts = SQLAlchemyAccountRepository(session_factory=database_client)
    integrations = SQLAlchemyAccountIntegrationRepository(session_factory=database_client)
    trial_app_enabled = SystemFeatureService.is_trial_app_enabled()
    trial_apps = TrialAppRepository(session_factory=database_client)
    database_catalog = DatabaseRecommendedAppCatalogRepository(session_factory=database_client, redis=redis)
    builtin_catalog = BuiltinRecommendedAppCatalogGateway()
    remote_catalog = RemoteRecommendedAppCatalogGateway()
    recommended_app_catalog = RecommendedAppCatalogRouter(
        remote=remote_catalog,
        database=database_catalog,
        builtin=builtin_catalog,
    )
    workspace_repository = WorkspaceRepository(session_factory=database_client)
    invitation_tokens = RedisInvitationTokenStore(redis=redis)
    workspace_members, workspace_provisioning = build_workspace_membership_services(
        database_client=database_client,
        workspaces=workspace_repository,
        accounts=accounts,
        invitation_tokens=invitation_tokens,
        redis=redis,
    )
    recommended_app_queries = RecommendedAppQueryService(
        catalog=recommended_app_catalog,
        trial_apps=trial_apps,
        trial_enabled=trial_app_enabled,
    )
    agent_roster_repository = SQLAlchemyAgentRosterRepository(session_factory=database_client)
    workspace_skills = build_workspace_skill_reader(database_client=database_client)
    agent_package_exporter = RosterAgentPackageExporter(
        storage_backend=storage, store=agent_roster_repository, workspace_skills=workspace_skills
    )
    recommended_app_packages = RecommendedAppPackageService(sources=database_catalog, exporter=agent_package_exporter)
    dataset_dependencies = build_dataset_dependencies(
        database_client=database_client,
        workspace_roles=workspace_repository,
    )
    credential_queries = CredentialQueryRepository(session_factory=database_client)
    datasource_credentials = build_data_source_credentials(database_client=database_client)
    data_sources = build_data_source_services(
        can_authorize_credentials=DatasourceCredentialManagementAccess(workspace_repository.active_member_role),
        database_client=database_client,
        dataset_access=dataset_dependencies.access,
        datasets=dataset_dependencies.datasets,
        documents=dataset_dependencies.documents,
        credentials=datasource_credentials,
        queries=credential_queries,
    )
    oauth_server = _build_oauth_server_service(database_client=database_client, redis=redis)
    console_apps = ConsoleAppRepository(session_factory=database_client)
    agent_app_repository = build_agent_app_repository(database_client=database_client)
    file_grant_repository = FileGrantRepository(session_factory=database_client)
    rbac = build_rbac_services(
        workspaces=workspace_repository,
        workspace_members=workspace_members,
        apps=console_apps,
        datasets=dataset_dependencies.datasets,
    )
    tracing = build_tracing_services(database_client=database_client)
    tracing_configs = AppTracingConfigService(
        configs=SQLAlchemyAppTracingConfigRepository(session_factory=database_client),
        provider=tracing.provider_configs,
    )
    apps = build_app_services(
        webapp_access=webapp_access,
        definitions=app_definition_repository,
        database_client=database_client,
        oauth=oauth_server,
        recommended_packages=recommended_app_packages,
        agent_packages=agent_package_exporter,
        workspace_skills=workspace_skills,
        agent_repository=agent_app_repository,
        repository=console_apps,
        rbac_members=rbac.members,
        rbac_resources=rbac.queries,
        tracing_configs=tracing_configs,
    )
    tag_repository = TagRepository(session_factory=database_client)
    tags = TagApplicationService(tags=tag_repository)
    file_service = build_file_service(session_factory=database_client)
    knowledge_fs = build_knowledge_fs_services(database_client=database_client, files=file_service)
    knowledge_agent_policy = build_knowledge_agent_policy(database_client=database_client)
    authorization_server = build_authorization_server_services(
        database_client=database_client,
        redis=redis,
        knowledge_policy=knowledge_agent_policy,
        workspaces=workspace_repository,
    )
    agent_resource_store = AgentResourceCollectionRepository(session_factory=database_client)
    workflow_agent_retirement = build_workflow_agent_retirement_service(store=agent_resource_store)
    knowledge = build_knowledge_services(
        database_client=database_client,
        files=file_service,
        dataset_access=dataset_dependencies.access,
        datasets=dataset_dependencies.datasets,
        documents=dataset_dependencies.documents,
        actor_credentials=datasource_credentials.actor,
        stored_credentials=datasource_credentials.stored,
        credential_queries=credential_queries,
        website_sources=data_sources.website_sources,
        redis=redis,
        tags=tags,
        rbac_members=rbac.members,
        workspaces=workspace_repository,
        subscription_limits=FeatureService.has_knowledge_subscription_limits(deployment_edition=deployment_edition),
        retire_workflow_agents=workflow_agent_retirement.retire_unowned,
    )
    app_generation = AppGenerateService(knowledge_retrieval=knowledge.retrieval)
    app_scoped_end_user_repository = AppScopedEndUserRepo(session_factory=database_client)
    app_scoped_end_users = AppScopedEndUserServices(
        commands=AppScopedEndUserService(end_users=app_scoped_end_user_repository),
        queries=AppScopedEndUserQueryService(end_users=app_scoped_end_user_repository),
    )
    call_target_store = SQLAlchemyAgentCallTargetStore(session_factory=database_client)
    runnable_kinds = (
        LOCAL_TARGETS | frozenset({TargetKind.EXTERNAL}) if dify_config.EXTERNAL_AGENTS_ENABLED else LOCAL_TARGETS
    )
    call_repository = SqlAlchemyAgentCallRepository(
        session_factory=database_client,
        dispatch_limits=lambda tenant_id: DispatchLimits(
            FeatureService.get_agent_call_concurrent_limit(tenant_id), runnable_kinds
        ),
        call_timeout=timedelta(seconds=dify_config.AGENT_CALL_EXECUTION_TIMEOUT_SECONDS),
        submission_lease=timedelta(seconds=dify_config.AGENT_CALL_DISPATCH_LEASE_SECONDS),
        retry_interval=timedelta(seconds=dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS),
    )
    call_access = RuntimeAgentCallAccess(
        parents=call_repository,
        apps=console_apps,
        workspaces=workspace_repository,
        end_users=app_scoped_end_user_repository,
        webapp_access=webapp_access,
        resources=rbac.queries,
        rbac_enabled=dify_config.RBAC_ENABLED,
        external_enabled=dify_config.EXTERNAL_AGENTS_ENABLED,
    )
    call_targets = RuntimeTargetResolver(store=call_target_store, access=call_access)
    call_policy = RuntimeAgentCallPolicy(
        parents=call_repository,
        access=call_access,
        targets=call_targets,
        materials=RuntimeCallMaterialAccess(session_factory=database_client),
    )
    from tasks.external_agent_call_task import enqueue_external_call
    from tasks.native_agent_call_task import enqueue_native_call

    native_backend = None if dify_config.AGENT_BACKEND_USE_FAKE else dify_config.AGENT_BACKEND_BASE_URL

    def enqueue_agent_call(kind: TargetKind, call_id: str) -> None:
        if kind == TargetKind.EXTERNAL:
            enqueue_external_call(call_id)
        elif native_backend:
            enqueue_native_call(kind, call_id)

    agent_calls = AgentCallService(
        call_repository,
        call_policy,
        on_admitted=enqueue_agent_call,
    )
    call_parents = AgentCallParentRuntime(agent_calls)
    call_registrations = AgentCallRuntimeRegistration(database_client)
    call_logs = AgentCallLogs(SQLAlchemyAgentCallLogs(database_client))
    call_trace_repository = AgentCallTraceRepository(database_client)
    call_tracing = AgentCallTracing(repository=call_trace_repository, traces=tracing.agent_traces)
    call_launch = AgentCallLaunchGateway(
        calls=agent_calls,
        parents=call_parents,
        configurations=call_repository,
        registrations=call_registrations,
        targets=call_targets,
        secret=dify_config.SECRET_KEY,
        app_timeout=60 * 60,
        workflow_timeout=dify_config.WORKFLOW_MAX_EXECUTION_TIME,
        logs=call_logs,
        tracing=call_tracing,
    )
    call_files = AgentCallFiles(
        repository=AgentCallFileRepository(database_client),
        registrations=call_registrations,
        launch=call_launch,
        access=call_access,
        secret=dify_config.SECRET_KEY,
        link_seconds=dify_config.FILES_ACCESS_TIMEOUT,
    )
    native_agent_calls = (
        build_native_agent_calls(
            database_client=database_client,
            calls=agent_calls,
            registrations=call_registrations,
            launches=call_launch,
            policy=call_policy,
            backend_url=native_backend,
            prepare_native_trace=call_tracing.prepare_native,
            record_native_usage=call_tracing.record_native_usage,
        )
        if native_backend
        else None
    )
    remote_file_service = RemoteFileService(files=file_service)
    passwords = DefaultAccountPasswordHasher()
    web_identity = WebIdentityService(
        accounts=accounts,
        allow_console_login=dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED,
        allow_webapp_login=deployment_edition == DeploymentEdition.ENTERPRISE,
    )
    web_passport_repository = WebPassportRepository(
        session_factory=database_client, generate_session_id=lambda: str(uuid4())
    )
    web_passport_tokens = PassportTokenGateway(passport=PassportService())
    web_app_sessions = PassportWebAppSessionGateway(
        sessions=webapp_access_repository,
        app_access=webapp_access,
        identities=web_identity,
    )
    web_authentication_tokens = TokenManagerWebAuthenticationGateway(
        reset_password_rate_limiter=RateLimiter(
            prefix=FORGOT_PASSWORD_SEND_RATE_LIMIT_PREFIX,
            max_attempts=FORGOT_PASSWORD_SEND_RATE_LIMIT_MAX_ATTEMPTS,
            time_window=FORGOT_PASSWORD_SEND_RATE_LIMIT_WINDOW_SECONDS,
            redis_client=redis,
        ),
        access_token_expire_minutes=dify_config.ACCESS_TOKEN_EXPIRE_MINUTES,
        identities=web_identity,
    )
    invitation_gateway = WorkspaceInvitationGateway(tokens=invitation_tokens, redis=redis)
    activation_accounts = SQLAlchemyAccountActivationRepository(session_factory=database_client)
    workflow_run_repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=database_client)
    workflow_node_execution_repository = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
        session_maker=database_client
    )
    workflow_run_query_repository = WorkflowRepositoryFactory.create_api_workflow_run_repository(
        session_maker=database_client
    )
    workflow_service = WorkflowService(session_maker=database_client)
    snippets = SnippetService(
        session_maker=database_client,
        node_executions=workflow_node_execution_repository,
        workflow_runs=workflow_run_query_repository,
    )
    account_services = build_account_services(
        database_client=database_client,
        deployment_edition=deployment_edition,
        redis=redis,
        accounts=accounts,
        integrations=integrations,
        workspace_repository=workspace_repository,
        workspace_provisioning=workspace_provisioning,
        passwords=passwords,
        invitation_tokens=invitation_tokens,
        activation_accounts=activation_accounts,
        invitation_quotas=invitation_gateway,
    )
    trigger_subscriptions = TriggerSubscriptionRepository(session_factory=database_client)
    trigger_providers = PluginTriggerProviderLoader(client=PluginTriggerClient())
    triggers = build_trigger_services(
        knowledge_retrieval=knowledge.retrieval,
        database_client=database_client,
        redis=redis,
        credentials=credential_queries,
        subscriptions=trigger_subscriptions,
        provider_loader=trigger_providers,
        workflow_queries=app_definition_repository,
        mark_rate_limited=apps.trigger_status.mark_tenant_triggers_rate_limited,
        trigger_end_users=AppScopedTriggerEndUsers(
            end_users=AppScopedEndUserService(end_users=app_scoped_end_user_repository)
        ),
    )
    workspace_services = build_workspace_services(
        database_client=database_client,
        workspaces=workspace_repository,
        accounts=accounts,
        files=file_service,
        redis=redis,
        members=workspace_members,
        provisioning=workspace_provisioning,
        registration=account_services.lifecycle,
        invitation_gateway=invitation_gateway,
        credentials=credential_queries,
        trigger_subscriptions=trigger_subscriptions,
        trigger_builders=triggers.builders,
        trigger_providers=trigger_providers,
    )
    conversations = ConversationRepository(session_factory=database_client)
    conversation_names = ConversationNameService(
        conversations=conversations,
        generate_name=DefaultModelConversationNameGenerator(trace_scopes=tracing.scopes),
    )
    conversation_commands = ConversationCommandService(
        conversations=conversations,
        enqueue_delete_cleanup=ConversationService.enqueue_delete_cleanup,
        collect_agent_workspaces=_collect_agent_workspaces,
    )
    message_files = MessageFileResolver()
    conversation_queries = ConversationQueryService(
        conversations=conversations, restore_inputs=restore_input_files, files=message_files
    )
    conversation_variables = ConversationVariableRepository(session_factory=database_client)
    annotations = AnnotationRepository(session_factory=database_client)
    messages = MessageRepository(session_factory=database_client)
    workflow_comment_repository = WorkflowCommentRepository(session_factory=database_client)
    suggested_questions = SuggestedQuestionsQuery(session_factory=database_client, repository=messages)
    end_user_connections = build_end_user_connections(database_client=database_client)
    end_user_connection_oauth = build_end_user_connection_oauth(database_client=database_client)
    end_user_connection_preflight = build_end_user_connection_preflight(
        database_client=database_client, connections=end_user_connections
    )
    web_passport = WebPassportService(
        passports=web_passport_repository,
        auth=webapp_access,
        tokens=web_passport_tokens,
        identities=web_identity,
        account_passports_enabled=dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED,
        now=lambda: datetime.now(UTC),
        access_token_expire_minutes=dify_config.ACCESS_TOKEN_EXPIRE_MINUTES,
    )
    installed_apps = build_installed_app_services(
        app_generation=app_generation,
        conversation_queries=conversation_queries,
        conversation_names=conversation_names,
        conversation_commands=conversation_commands,
        app_definitions=app_definitions,
        database_client=database_client,
        webapp_access=webapp_access,
        get_workspace_role=workspace_repository.get_account_role,
        webapp_auth_enabled=webapp_auth_enabled,
    )
    workflow_app_logs = WorkflowAppLogQueryService(
        logs=WorkflowAppLogQueryRepository(
            session_factory=database_client,
            include_evaluation=dify_config.ENABLE_EVALUATION,
        ),
    )
    agent_observability, agent_log_commands, agent_statistics = build_agent_observability(
        database_client=database_client, rbac_members=rbac.members
    )
    agent_log_csv = AgentLogCsvWriter(logs=agent_observability)
    personal_access_tokens = build_personal_access_token_service(
        database_client=database_client, apps=apps.console, datasets=knowledge.datasets
    )
    workflow_log_csv = WorkflowLogCsvWriter(logs=workflow_app_logs)
    conversation_log_csv = ConversationLogCsvWriter(logs=conversations)
    conversation_log_exports = LogExportTaskService(
        task_type=ConversationLogExportTask,
        export_kind=LogExportKind.CONVERSATION,
        tasks=RedisLogExportTasks(
            redis=redis, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
        ),
        dispatch=partial(dispatch_log_export_head, redis=redis),
        storage_prefix="conversation-log-exports",
        store_csv=store_console_log_export_csv,
        write_csv=conversation_log_csv.write_csv,
        issue_download_url=issue_log_export_download_url,
        open_csv=open_log_export_csv_stream,
    )

    external_agents = build_external_agent_services(
        sessions=database_client,
        workspaces=workspace_repository,
        rbac=rbac,
        tracing=tracing,
        files=file_service,
        call_files=call_files,
    )

    def retain_external_trace(attempt: DispatchInput, snapshot: ExternalCallSnapshot) -> None:
        """Attach normalized facts to the frozen root without affecting the business terminal."""
        try:
            facts = external_agents.call_facts.call_execution_facts(
                attempt.scope, attempt.permit.call_id, now=datetime.now(UTC)
            )
            if facts is not None:
                call_tracing.finish_external(attempt, snapshot, facts)
        except Exception:
            logger.warning("Could not read External trace facts for Call %s", attempt.permit.call_id)

    external_agent_calls = (
        ExternalAgentCallWorker(
            calls=agent_calls,
            work=call_registrations,
            transport=external_agents.call_transport,
            trace_start=call_tracing.prepare_native,
            trace_terminal=retain_external_trace,
            scheduling=SqlAlchemyNativeCallScheduling(
                database_client,
                submission_lease=timedelta(seconds=dify_config.AGENT_CALL_DISPATCH_LEASE_SECONDS),
                retry_interval=timedelta(seconds=dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS),
                target_kinds=frozenset({TargetKind.EXTERNAL}),
                observation_lease=timedelta(seconds=2 * external_agents.settings.io_timeout_seconds + 10),
                poll_interval=timedelta(seconds=dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS),
            ),
        )
        if dify_config.EXTERNAL_AGENTS_ENABLED or dify_config.EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED
        else None
    )

    workflow_composer_store, workflow_composer = build_workflow_composer(
        database_client=database_client, retirement=workflow_agent_retirement
    )

    return ApplicationServices(
        consumer=build_consumer_service(
            database_client=database_client,
            access=installed_apps.access,
            shared_apps_enabled=webapp_auth_enabled,
            management=end_user_connections,
            identities=web_identity,
            tokens=web_passport_tokens,
        ),
        moderation=build_moderation_service(database_client=database_client),
        api_moderation=APIModerationService(
            find_extension=APIBasedExtensionRepository(session_factory=database_client).find_extension,
            decrypt_key=WorkspaceTokenCipher().decrypt,
            request_inputs=request_inputs,
            request_outputs=request_outputs,
        ),
        annotation_commands=AnnotationCommandService(
            annotations=annotations,
            add_index=add_annotation_to_index_task.delay,
            update_index=update_annotation_to_index_task.delay,
            delete_index=delete_annotation_index_task.delay,
        ),
        annotation_queries=annotations,
        annotation_imports=AnnotationImportService(
            apps=annotations,
            jobs=RedisAnnotationImportJobRepository(redis=redis),
            publish=batch_import_annotations_task.delay,
            quota=_get_annotation_import_quota,
            limits=AnnotationImportLimits(
                min_records=dify_config.ANNOTATION_IMPORT_MIN_RECORDS,
                max_records=dify_config.ANNOTATION_IMPORT_MAX_RECORDS,
                requests_per_minute=dify_config.ANNOTATION_IMPORT_RATE_LIMIT_PER_MINUTE,
                requests_per_hour=dify_config.ANNOTATION_IMPORT_RATE_LIMIT_PER_HOUR,
                max_concurrent=dify_config.ANNOTATION_IMPORT_MAX_CONCURRENT,
            ),
        ),
        annotation_reply=AnnotationReplyService(
            apps=annotations,
            jobs=RedisAnnotationReplyJobRepository(redis=redis),
            enable_task=enable_annotation_reply_task.delay,
            disable_task=disable_annotation_reply_task.delay,
        ),
        rbac=rbac,
        conversation_names=conversation_names,
        conversation_commands=conversation_commands,
        conversation_queries=conversation_queries,
        conversation_log_exports=conversation_log_exports,
        log_export_command=LogExportCommandService(
            apps=console_apps,
            conversations=conversation_log_csv,
            write_workflow_csv=workflow_log_csv.write_scoped_csv,
            agents=agent_log_csv,
        ),
        log_export_email_notifications=LogExportEmailNotifications(redis=redis, dispatch=dispatch_log_export_email),
        log_export_email_repository=LogExportEmailRepository(session_factory=database_client),
        log_export_results=RedisLogExportResults(redis=redis),
        accounts=account_services,
        apps=apps,
        credential_queries=credential_queries,
        inner_credentials=InnerCredentialService(
            repository=SQLAlchemyInnerCredentialRepository(session_factory=database_client),
            cache_invalidator=_RedisInnerCredentialCacheInvalidator(redis=redis),
        ),
        agent_file_requests=build_agent_file_request_service(
            database_client=database_client, workspaces=workspace_repository
        ),
        agent_llm=build_agent_llm_inner_service(apps=app_definition_repository),
        agent_tools=build_agent_tool_inner_service(
            apps=app_definition_repository,
            database_client=database_client,
            knowledge_retrieval=knowledge.retrieval,
        ),
        agent_sandbox_usage=build_agent_sandbox_usage_service(database_client=database_client),
        plugin_apps=PluginAppInvocationService(
            session_factory=database_client,
            execution_driver=WorkflowRunAgg.run,
            end_users=app_scoped_end_users.commands,
            knowledge_retrieval=knowledge.retrieval,
        ),
        plugin_nodes=PluginNodeInvocationService(
            workflow=workflow_service,
            knowledge_retrieval=knowledge.retrieval,
        ),
        plugin_tools=PluginToolInvocationService(
            execution_driver=WorkflowRunAgg.run,
            knowledge_retrieval=knowledge.retrieval,
        ),
        snippets=snippets,
        draft_variables=build_draft_variable_services(
            database_client=database_client,
            app_owners=console_apps,
            definition_apps=console_apps,
            node_executions=workflow_node_execution_repository,
            storage=storage,
        ),
        snippet_generation=SnippetGenerateService(
            snippets=snippets,
            workflows=workflow_service,
            session_factory=database_client,
            knowledge_retrieval=knowledge.retrieval,
        ),
        app_generation=app_generation,
        workflow_composer_store=workflow_composer_store,
        workflow_composer=workflow_composer,
        call_target_catalog=CallTargetCatalog(
            store=call_target_store,
            access=ConsoleAgentCallTargetAccess(
                workspaces=workspace_repository,
                visibility=AgentListVisibilityGateway(members=rbac.members),
                queries=rbac.queries,
                external_enabled=dify_config.EXTERNAL_AGENTS_ENABLED,
            ),
        ),
        agent_calls=agent_calls,
        agent_call_parents=call_parents,
        agent_call_launch=call_launch,
        agent_call_files=call_files,
        agent_call_logs=call_logs,
        agent_call_trace_repository=call_trace_repository,
        agent_call_log_sources=AgentCallLogSources(database_client),
        native_agent_calls=native_agent_calls,
        external_agent_calls=external_agent_calls,
        native_call_work=call_registrations,
        workflow_test_credentials=WorkflowTestCredentialService(
            drafts=AppDefinitionQueryRepository(session_factory=database_client),
            access=BuilderTestAccessGateway(
                memberships=AppDefinitionQueryRepository(session_factory=database_client),
                rbac_enabled=dify_config.RBAC_ENABLED,
                can_run=lambda scope: RBACService.CheckAccess.check(
                    scope.tenant_id,
                    scope.account_id,
                    scene="app_test_and_run",
                    resource_type="app",
                    resource_id=scope.app_id,
                ),
            ),
            planner=DraftTestCredentialPlanner(),
            credentials=WorkspaceTestCredentialGateway(
                queries=CredentialQueryRepository(session_factory=database_client),
                auth=PluginCredentialAuthClient(),
            ),
        ),
        agent_apps=build_agent_app_services(
            database_client=database_client,
            rbac_members=rbac.members,
            apps=agent_app_repository,
            app_generation=app_generation,
            config_files=file_grant_repository,
            workspace_skills=workspace_skills,
        ),
        agent_resource_collection=build_agent_resource_collection_service(store=agent_resource_store),
        workflow_agent_retirement=workflow_agent_retirement,
        agent_versions=build_agent_version_service(database_client=database_client),
        agent_difyctl_pat=build_agent_difyctl_pat_service(
            database_client=database_client,
            personal_access_tokens=personal_access_tokens,
        ),
        agent_invite_options=build_agent_invite_options_service(
            store=agent_roster_repository, rbac_members=rbac.members
        ),
        agent_observability=agent_observability,
        agent_log_commands=agent_log_commands,
        agent_statistics=agent_statistics,
        agent_log_exports=LogExportTaskService(
            task_type=AgentLogExportTask,
            export_kind=LogExportKind.AGENT,
            tasks=RedisLogExportTasks(redis=redis, task_type=AgentLogExportTask, export_kind=LogExportKind.AGENT),
            dispatch=partial(dispatch_log_export_head, redis=redis),
            storage_prefix="agent-log-exports",
            store_csv=store_console_log_export_csv,
            write_csv=agent_log_csv.write_csv,
            issue_download_url=issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
        advanced_prompt_templates=AdvancedPromptTemplateService(),
        app_definitions=app_definitions,
        app_mcp_servers=AppMCPServerService(
            servers=AppMCPServerRepository(session_factory=database_client),
        ),
        app_preview_details=AppPreviewDetailsRuntime(details=app_preview_repository),
        app_previews=AppPreviewQueryService(
            apps=app_preview_repository,
            is_previewable=recommended_app_queries.is_previewable,
            redact_agent_composer=redact_published_agent_composer,
        ),
        app_sites=AppSiteService(
            sites=AppSiteCommandRepository(session_factory=database_client),
        ),
        conversation_variables=conversation_variables,
        conversation_variable_commands=ConversationVariableCommandService(variables=conversation_variables),
        app_api_keys=build_app_api_key_service(database_client=database_client),
        dataset_api_keys=build_dataset_api_key_service(
            database_client=database_client,
            dataset_access=dataset_dependencies.access,
        ),
        resource_access_tokens=build_resource_access_token_service(database_client=database_client),
        personal_access_tokens=personal_access_tokens,
        openapi_executions=OpenApiExecutionService(
            runs=lambda: WorkflowRepositoryFactory.create_api_workflow_run_repository(database_client),
        ),
        app_statistics=AppStatisticQueryRepository(session_factory=database_client),
        app_tracing_configs=tracing_configs,
        agent_tracing_configs=AgentTracingConfigService(
            owners=agent_app_repository,
            settings=apps.console,
            configs=tracing_configs,
        ),
        billing_portal=BillingPortalService(
            accounts=accounts,
            get_subscription=BillingService.get_subscription,
            get_invoices=BillingService.get_invoices,
        ),
        compliance_downloads=ComplianceDownloadService(
            fetch_link=BillingService.get_compliance_download_link,
            rate_limiter=RateLimiter(
                prefix="compliance_download_rate_limiter",
                max_attempts=4,
                time_window=60,
                redis_client=redis,
            ),
        ),
        data_sources=data_sources,
        knowledge=knowledge,
        knowledge_fs=knowledge_fs,
        knowledge_agent=build_knowledge_agent_services(
            database_client=database_client,
            policy=knowledge_agent_policy,
            accounts=accounts,
            roles=workspace_repository,
            authorization_server=authorization_server,
            document_detail=knowledge_fs.document_detail,
            documents=knowledge_fs.documents,
            tidy=knowledge_fs.tidy,
        ),
        authorization_server=authorization_server,
        app_scoped_end_users=app_scoped_end_users,
        webapp_access=webapp_access,
        web_authentication=WebAuthenticationService(
            accounts=accounts,
            passwords=passwords,
            tokens=web_authentication_tokens,
            security=AccountWebAuthenticationSecurityGateway(
                password_security=RedisForgotPasswordSecurityGateway(
                    redis=redis,
                    email_send_ip_limit_per_minute=dify_config.EMAIL_SEND_IP_LIMIT_PER_MINUTE,
                    verification_lockout_duration=dify_config.FORGOT_PASSWORD_LOCKOUT_DURATION,
                ),
                login_security=RedisConsoleAuthSecurityGateway(redis=redis),
            ),
            app_access=webapp_access,
            app_sessions=web_app_sessions,
            audit=LoggingWebAuthenticationAuditGateway(logger=logging.getLogger("controllers.web.login")),
            private_app_access_enabled=webapp_auth_enabled,
        ),
        installed_apps=installed_apps,
        web_app_runtime=WebAppRuntimeQueryService(
            runtime=app_definition_repository,
            file_service=file_service,
            workspace_features=feature_gateway.get_workspace_features,
            files_url=dify_config.FILES_URL,
            deployment_edition=deployment_edition,
        ),
        explore_banner_queries=ExploreBannerQueryService(
            banners=ExploreBannerQueryRepository(session_factory=database_client),
            enabled=SystemFeatureService.is_explore_banner_enabled(),
        ),
        schema_definitions=SchemaDefinitionService(source_factory=SchemaManager),
        setup=SetupService(
            state=installation_state,
            accounts=AccountSetupProvisioner(
                accounts=account_services.lifecycle,
                workspaces=workspace_services.provisioning,
                installation=installation_state,
                telemetry=InstallationTelemetryGateway(session_factory=database_client),
                credential_keys=build_deployment_credential_service(session_maker=database_client),
            ),
            lock=RedisSetupLock(client=redis),
            setup_required=deployment_edition != DeploymentEdition.CLOUD,
        ),
        versions=build_version_service(),
        feature_queries=build_feature_queries(feature_gateway),
        file_grants=_build_file_grant_service(repository=file_grant_repository, files=file_service),
        files=file_service,
        human_input_file_uploads=HumanInputFileUploadService(
            uploads=SQLAlchemyHumanInputFileUploadRepository(session_factory=database_client),
            workflow_run_repository=workflow_run_query_repository,
            files=file_service,
            remote_files=remote_file_service,
        ),
        message_feedbacks=MessageFeedbackService(repository=messages),
        message_queries=MessageQueryService(
            messages=messages,
            files=message_files,
            reply_files=call_files,
            extra_contents=ExecutionExtraContentReader(
                repository=SQLAlchemyExecutionExtraContentRepository(session_maker=database_client),
                session_factory=database_client,
            ),
        ),
        message_file_previews=MessageFilePreviewService(
            files=MessageFilePreviewQueryRepository(session_factory=database_client),
            storage=storage,
        ),
        message_more_like_this=MessageMoreLikeThisService(
            repository=messages,
            generator=MessageMoreLikeThisGenerator(
                session_factory=database_client,
                knowledge_retrieval=knowledge.retrieval,
            ),
        ),
        message_suggested_questions=MessageSuggestedQuestionsService(
            queries=suggested_questions,
            generator=SuggestedQuestionsGenerator(trace_scopes=tracing.scopes),
        ),
        plugin_file_uploads=PluginFileUploadService(
            owners=SQLAlchemyPluginFileUploadOwnerRepository(session_factory=database_client),
            files=ToolFilePluginUploadGateway(tool_files=ToolFileManager()),
        ),
        tool_file_downloads=ToolFileDownloadService(
            tool_files=ToolFileManager(), videos=ToolFileRepository(session_factory=database_client)
        ),
        upload_file_delivery=UploadFileDeliveryService(
            files=UploadFileDeliveryQueryRepository(session_factory=database_client),
            storage=storage,
            access=external_agents.test_file_access,
        ),
        oauth_server=oauth_server,
        oauth_device=_build_oauth_device_service(
            database_client=database_client,
            redis=redis,
            accounts=accounts,
            workspaces=workspace_repository,
        ),
        init_validation=InitValidationService(
            state=installation_state,
            validation_required=(deployment_edition != DeploymentEdition.CLOUD and bool(initialization_password)),
            expected_password=initialization_password,
        ),
        notifications=NotificationService(
            notifications=BillingNotificationGateway(),
        ),
        network_access_groups=NetworkAccessGroupService(
            control_plane=NetworkAccessGroupGateway(),
            apps=SQLAlchemyNetworkAccessGroupAppRepository(session_factory=database_client),
            memberships=workspace_repository,
            entitlement=BillingNetworkAccessGroupEntitlementGateway(),
            rbac_enabled=lambda: dify_config.RBAC_ENABLED,
        ),
        step_by_step_tour=StepByStepTourService(
            accounts=accounts,
            states=SQLAlchemyStepByStepTourStateRepository(session_factory=database_client),
            enabled=dify_config.ENABLE_STEP_BY_STEP_TOUR,
            rollout_started_at=dify_config.STEP_BY_STEP_TOUR_ROLLOUT_STARTED_AT,
            require_workspace_creation=SystemFeatureService.requires_first_workspace_activation(
                deployment_edition=deployment_edition
            ),
        ),
        recommended_app_queries=recommended_app_queries,
        recommended_app_packages=recommended_app_packages,
        remote_files=remote_file_service,
        saved_messages=SavedMessageService(
            saved_messages=SQLAlchemySavedMessageRepository(session_factory=database_client),
        ),
        app_tasks=app_tasks,
        run_jobs=RunJobService(
            store=RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS),
            results=SQLAlchemyRunResultReader(session_factory=database_client),
            tasks=app_tasks,
            run_time_limit=timedelta(seconds=dify_config.WORKFLOW_MAX_EXECUTION_TIME),
            paused_job_life=timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS),
        ),
        file_transfers=_build_file_transfer_service(database_client=database_client),
        trial_apps=build_trial_app_services(
            trial_apps=trial_apps,
            app_generation=app_generation,
        ),
        workflow_run_archives=WorkflowRunArchiveService(
            bundles=WorkflowRunArchiveBundleQueryRepository(session_factory=database_client),
            tasks=WorkflowRunArchiveDownloadTaskCache(redis=redis),
            dispatcher=dispatch_workflow_run_archive_download_task,
            sign_download_url=sign_workflow_run_archive_download_url,
            deletion_dispatcher=dispatch_workflow_run_archive_deletion_task,
        ),
        workflow_runs=WorkflowRunService(
            workflow_runs=workflow_run_repository,
            node_executions=workflow_node_execution_repository,
            session_factory=database_client,
        ),
        inner_workflows=InnerWorkflowQueryService(
            repository=SQLAlchemyInnerWorkflowQueryRepository(session_factory=database_client),
        ),
        workspaces=workspace_services,
        triggers=triggers,
        workflow_app_logs=workflow_app_logs,
        workflow_log_exports=LogExportTaskService(
            task_type=WorkflowLogExportTask,
            export_kind=LogExportKind.WORKFLOW,
            tasks=RedisLogExportTasks(redis=redis, task_type=WorkflowLogExportTask, export_kind=LogExportKind.WORKFLOW),
            dispatch=partial(dispatch_log_export_head, redis=redis),
            storage_prefix="workflow-log-exports",
            store_csv=store_console_log_export_csv,
            write_csv=workflow_log_csv.write_csv,
            issue_download_url=issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
        workflow_comments=WorkflowCommentService(
            threads=workflow_comment_repository,
            queries=workflow_comment_repository,
            notifier=CeleryWorkflowCommentMentionNotifier(),
            console_web_url=dify_config.CONSOLE_WEB_URL,
            now=naive_utc_now,
        ),
        inner_mail=InnerMailService(dispatch=enqueue_inner_mail),
        web_identity=web_identity,
        web_login_handoff=WebLoginHandoffService(
            grants=RedisWebLoginGrantStore(redis=redis),
            onboarding=accounts,
            apps=web_passport_repository,
            identities=web_identity,
            tokens=web_passport_tokens,
            enabled=dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED,
            app_web_url=dify_config.APP_WEB_URL,
            console_web_url=dify_config.CONSOLE_WEB_URL,
            now=lambda: datetime.now(UTC),
        ),
        connection_selections=build_end_user_connection_selections(database_client=database_client),
        end_user_connection_execution=ConnectionExecutionService(preflight=end_user_connection_preflight),
        end_user_connection_runtime=build_end_user_connection_runtime(
            database_client=database_client, connections=end_user_connections
        ),
        web_migration=WebMigrationService(
            store=WebMigrationRepository(session_factory=database_client),
            passports=web_passport,
            tokens=web_passport_tokens,
            identities=web_identity,
            tasks=AppTaskControlService(redis_client=redis),
        ),
        end_user_connections=end_user_connections,
        end_user_connection_preflight=end_user_connection_preflight,
        end_user_connection_oauth=end_user_connection_oauth,
        web_passport=web_passport,
        code_based_extensions=build_code_based_extension_service(),
        api_based_extensions=APIBasedExtensionApplicationService(
            extensions=APIBasedExtensionRepository(session_factory=database_client),
            secrets=WorkspaceTokenCipher(),
            probe=APIBasedExtensionPingProbe(),
        ),
        tags=tags,
        workflow_statistics=WorkflowStatisticQueryService(
            workflow_runs=workflow_run_query_repository,
        ),
        tracing=tracing,
        external_agents=external_agents,
    )


def init_app(app: Flask) -> None:
    from core.moderation.base import AppModeration as AppModerationPort
    from extensions.application_services.app_moderation import AppModeration
    from extensions.application_services.tools import resolve_tool_credentials
    from extensions.ext_login import bind_account_loader, bind_account_only_loader

    app.extensions["knowledge_fs_node_dependencies"] = build_knowledge_fs_node_dependencies
    # The Agent Knowledge Base tool cannot run without KnowledgeFS, so keep it out of tool lists when disabled.
    if get_knowledge_fs_features().enabled:
        ToolManager.register_hardcoded_provider_class(KnowledgeFSProvider)
    ToolManager.configure_credential_resolver(resolve_tool_credentials)
    services = build_application_services(
        database_client=get_session_maker(),
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password=dify_config.INIT_PASSWORD,
        redis=redis_client,
    )
    app.extensions[_EXTENSION_KEY] = services
    app.extensions["api_moderation"] = services.api_moderation
    app_moderation: AppModerationPort = AppModeration()
    app.extensions["app_moderation"] = app_moderation
    bind_tracing(app, scopes=StoredPolicyTraceScopes(services.tracing.scopes), hooks=services.tracing.hooks)
    bind_account_loader(app, services.accounts.identity.load_user)
    bind_account_only_loader(app, services.accounts.identity.load_account)


def application_services() -> ApplicationServices:
    """Return the application services bound to the current Flask app."""
    return cast(ApplicationServices, current_app.extensions[_EXTENSION_KEY])


def application_agent_call_launch() -> AgentCallLaunchGateway | None:
    """Resolve the actual runtime wiring without requiring an app in standalone builders."""
    if not has_app_context() or dify_config.AGENT_BACKEND_USE_FAKE:
        return None
    services = current_app.extensions.get(_EXTENSION_KEY)
    return services.agent_call_launch if isinstance(services, ApplicationServices) else None
