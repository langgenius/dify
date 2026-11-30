import logging
import time
from collections.abc import Callable
from typing import Any, cast

import click
import sqlalchemy as sa
from celery import shared_task
from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants.resource_access_token import ResourceAccessTokenResourceType
from core.db.session_factory import session_factory
from enums import DeploymentEdition
from extensions.application_services.end_user_connections import build_end_user_connection_cleanup
from extensions.application_services.resource_access_token import build_resource_access_token_cleanup_service
from extensions.ext_database import db
from libs.archive_storage import ArchiveStorageNotConfiguredError, get_archive_storage
from models import (
    ApiToken,
    AppAnnotationHitHistory,
    AppAnnotationSetting,
    AppDatasetJoin,
    AppMCPServer,
    AppModelConfig,
    AppStar,
    AppTrigger,
    Conversation,
    EndUser,
    InstalledApp,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
    RecommendedApp,
    Site,
    TagBinding,
    TraceAppConfig,
    WorkflowSchedulePlan,
)
from models.account_webapp import AccountWebApp
from models.agent import WorkflowAgentNodeBinding
from models.dify_builder import DifyBuilderExecutionRequest, DifyBuilderRealCallConsent
from models.installed_app_connection import InstalledAppConnectionConfiguration
from models.tools import WorkflowToolProvider
from models.trigger import WorkflowPluginTrigger, WorkflowTriggerLog, WorkflowWebhookTrigger
from models.web import PinnedConversation, SavedMessage
from models.workflow import (
    ConversationVariable,
    Workflow,
    WorkflowAppLog,
    WorkflowArchiveLog,
)
from repositories.factory import DifyAPIRepositoryFactory
from services.api_token_service import ApiTokenCache
from services.app_storage_cleanup_service import cleanup_app_storage

logger = logging.getLogger(__name__)

NETWORK_ACCESS_BINDING_CLEANUP_DELAY_SECONDS = 10
NETWORK_ACCESS_BINDING_CLEANUP_RETRY_BASE_SECONDS = 15
NETWORK_ACCESS_BINDING_CLEANUP_RETRY_MAX_SECONDS = 10 * 60


def _network_access_binding_cleanup_retry_delay(retries: int) -> int:
    exponent = min(max(retries, 0), 6)
    return min(
        NETWORK_ACCESS_BINDING_CLEANUP_RETRY_BASE_SECONDS * (2**exponent),
        NETWORK_ACCESS_BINDING_CLEANUP_RETRY_MAX_SECONDS,
    )


@shared_task(queue="app_deletion", bind=True, max_retries=24)
def cleanup_app_network_access_group_binding_task(self, tenant_id: str, app_id: str) -> None:
    """Reliably remove a SaaS binding after its owning App was committed deleted."""

    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
        return
    try:
        # Import lazily because AppService imports this task module while the
        # application-service composition root imports AppService dependencies.
        from extensions.ext_application_services import application_services

        application_services().network_access_groups.cleanup_app_binding(
            workspace_id=tenant_id,
            app_id=app_id,
        )
    except Exception as e:
        countdown = _network_access_binding_cleanup_retry_delay(self.request.retries)
        logger.exception(
            "Failed to clean up App network access group binding",
            extra={"tenant_id": tenant_id, "app_id": app_id, "retry_countdown": countdown},
        )
        raise self.retry(exc=e, countdown=countdown) from e


def _schedule_app_network_access_group_binding_cleanup(tenant_id: str, app_id: str) -> None:
    """Schedule only from App lifecycle cleanup, never account/member deletion."""

    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
        return
    cleanup_app_network_access_group_binding_task.apply_async(
        kwargs={"tenant_id": tenant_id, "app_id": app_id},
        countdown=NETWORK_ACCESS_BINDING_CLEANUP_DELAY_SECONDS,
    )


@shared_task(queue="app_deletion", bind=True, max_retries=3)
def remove_app_and_related_data_task(self, tenant_id: str, app_id: str):
    logger.info(click.style(f"Start deleting app and related data: {tenant_id}:{app_id}", fg="green"))
    start_at = time.perf_counter()
    try:
        # AppService publishes this task after the App transaction commits.
        # Schedule the independent high-retry SaaS cleanup before legacy local
        # cleanup so a later local failure cannot strand the binding.
        _schedule_app_network_access_group_binding_cleanup(tenant_id, app_id)
        # Preserve ownership records until storage cleanup succeeds, so retries
        # can still locate files. External I/O runs outside DB transactions.
        cleanup_app_storage(tenant_id, app_id)
        # Delete related data
        _delete_app_evaluation_data(tenant_id, app_id)
        _delete_app_model_configs(tenant_id, app_id)
        _delete_app_site(tenant_id, app_id)
        _delete_app_mcp_servers(tenant_id, app_id)
        _delete_app_api_tokens(tenant_id, app_id)
        _delete_app_resource_access_token_relations(tenant_id, app_id)
        _delete_installed_apps(tenant_id, app_id)
        _delete_app_stars(tenant_id, app_id)
        _delete_account_webapps(tenant_id, app_id)
        _delete_installed_app_connections(tenant_id, app_id)
        _delete_app_connections(tenant_id, app_id)
        _delete_recommended_apps(tenant_id, app_id)
        _delete_app_annotation_data(tenant_id, app_id)
        _delete_app_dataset_joins(tenant_id, app_id)
        _delete_builder_real_call_consents(tenant_id, app_id)
        _delete_builder_execution_requests(tenant_id, app_id)
        _delete_workflow_agent_node_bindings(tenant_id, app_id)
        _delete_app_workflows(tenant_id, app_id)
        _delete_app_workflow_node_executions(tenant_id, app_id)
        _delete_app_workflow_runs(tenant_id, app_id)
        _delete_app_workflow_app_logs(tenant_id, app_id)
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD and dify_config.ARCHIVE_STORAGE_ENABLED:
            _delete_app_workflow_archive_logs(tenant_id, app_id)
            _delete_archived_workflow_run_files(tenant_id, app_id)
        _delete_app_conversations(tenant_id, app_id)
        _delete_app_messages(tenant_id, app_id)
        _delete_workflow_tool_providers(tenant_id, app_id)
        _delete_app_tag_bindings(tenant_id, app_id)
        _delete_end_users(tenant_id, app_id)
        _delete_trace_app_configs(tenant_id, app_id)
        _delete_conversation_variables(app_id=app_id)
        _delete_draft_variables(app_id)
        _delete_app_triggers(tenant_id, app_id)
        _delete_workflow_plugin_triggers(tenant_id, app_id)
        _delete_workflow_webhook_triggers(tenant_id, app_id)
        _delete_workflow_schedule_plans(tenant_id, app_id)
        _delete_workflow_trigger_logs(tenant_id, app_id)
        end_at = time.perf_counter()
        logger.info(click.style(f"App and related data deleted: {app_id} latency: {end_at - start_at}", fg="green"))
    except SQLAlchemyError as e:
        logger.exception(click.style(f"Database error occurred while deleting app {app_id} and related data", fg="red"))
        raise self.retry(exc=e, countdown=60) from e  # Retry after 60 seconds
    except Exception as e:
        logger.exception(click.style(f"Error occurred while deleting app {app_id} and related data", fg="red"))
        raise self.retry(exc=e, countdown=60) from e  # Retry after 60 seconds


def _delete_app_evaluation_data(tenant_id: str, app_id: str) -> None:
    from models.evaluation import EvaluationTargetType
    from services.evaluation_service import EvaluationService

    with session_factory.create_session() as session:
        EvaluationService.stage_target_evaluation_cleanup(
            session=session,
            tenant_id=tenant_id,
            target_type=EvaluationTargetType.APPS.value,
            target_id=app_id,
        )
        session.commit()


def _delete_app_model_configs(tenant_id: str, app_id: str):
    def del_model_config(session: Session, model_config_id: str):
        session.execute(
            delete(AppModelConfig)
            .where(AppModelConfig.id == model_config_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_model_configs where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_model_config,
        "app model config",
    )


def _delete_app_site(tenant_id: str, app_id: str):
    def del_site(session: Session, site_id: str):
        session.execute(delete(Site).where(Site.id == site_id).execution_options(synchronize_session=False))

    _delete_records(
        """select id from sites where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_site,
        "site",
    )


def _delete_app_mcp_servers(tenant_id: str, app_id: str):
    def del_mcp_server(session: Session, mcp_server_id: str):
        session.execute(
            delete(AppMCPServer).where(AppMCPServer.id == mcp_server_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_mcp_servers where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_mcp_server,
        "app mcp server",
    )


def _delete_app_api_tokens(tenant_id: str, app_id: str):
    def del_api_token(session: Session, api_token_id: str):
        # Fetch token details for cache invalidation
        token_obj = session.scalar(select(ApiToken).where(ApiToken.id == api_token_id).limit(1))
        if token_obj:
            # Invalidate cache before deletion
            ApiTokenCache.delete(token_obj.token, token_obj.type)

        session.execute(
            delete(ApiToken).where(ApiToken.id == api_token_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from api_tokens where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_api_token,
        "api token",
    )


def _delete_app_resource_access_token_relations(tenant_id: str, app_id: str):
    with session_factory.get_session_maker()() as session:
        build_resource_access_token_cleanup_service(session=session).delete_resource_relations(
            tenant_id=tenant_id, resource_type=ResourceAccessTokenResourceType.APP, resource_id=app_id
        )
        session.commit()


def _delete_installed_apps(tenant_id: str, app_id: str):
    def del_installed_app(session: Session, installed_app_id: str):
        session.execute(
            delete(InstalledApp).where(InstalledApp.id == installed_app_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from installed_apps where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_installed_app,
        "installed app",
    )


def _delete_account_webapps(tenant_id: str, app_id: str) -> None:
    def delete_state(session: Session, state_id: str) -> None:
        session.execute(
            delete(AccountWebApp).where(
                AccountWebApp.id == state_id, AccountWebApp.tenant_id == tenant_id, AccountWebApp.app_id == app_id
            )
        )

    _delete_records(
        "select id from account_webapps where tenant_id=:tenant_id and app_id=:app_id limit 1000",
        {"tenant_id": tenant_id, "app_id": app_id},
        delete_state,
        "personal WebApp",
    )


def _delete_installed_app_connections(tenant_id: str, app_id: str) -> None:
    def delete_state(session: Session, state_id: str) -> None:
        session.execute(
            delete(InstalledAppConnectionConfiguration).where(
                InstalledAppConnectionConfiguration.id == state_id,
                InstalledAppConnectionConfiguration.tenant_id == tenant_id,
                InstalledAppConnectionConfiguration.app_id == app_id,
            )
        )

    _delete_records(
        "select id from installed_app_connection_configurations "
        "where tenant_id=:tenant_id and app_id=:app_id limit 1000",
        {"tenant_id": tenant_id, "app_id": app_id},
        delete_state,
        "installed App member Connection",
    )


def _delete_app_connections(tenant_id: str, app_id: str) -> None:
    """Remove a committed-deleted App's choices; preserve credentials and propagate failures for retry."""
    cleanup = build_end_user_connection_cleanup(database_client=session_factory.get_session_maker())
    deleted_count = cleanup.delete_app_connections(tenant_id=tenant_id, app_id=app_id)
    logger.info("Deleted %s Connection selections for tenant %s App %s", deleted_count, tenant_id, app_id)


def _delete_app_stars(tenant_id: str, app_id: str):
    def del_app_star(session, app_star_id: str):
        session.execute(delete(AppStar).where(AppStar.id == app_star_id).execution_options(synchronize_session=False))

    _delete_records(
        """select id from app_stars where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_app_star,
        "app star",
    )


def _delete_recommended_apps(tenant_id: str, app_id: str):
    def del_recommended_app(session: Session, recommended_app_id: str):
        session.execute(
            delete(RecommendedApp)
            .where(RecommendedApp.id == recommended_app_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from recommended_apps where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_recommended_app,
        "recommended app",
    )


def _delete_app_annotation_data(tenant_id: str, app_id: str):
    def del_annotation_hit_history(session: Session, annotation_hit_history_id: str):
        session.execute(
            delete(AppAnnotationHitHistory)
            .where(AppAnnotationHitHistory.id == annotation_hit_history_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_annotation_hit_histories where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_annotation_hit_history,
        "annotation hit history",
    )

    def del_annotation_setting(session: Session, annotation_setting_id: str):
        session.execute(
            delete(AppAnnotationSetting)
            .where(AppAnnotationSetting.id == annotation_setting_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_annotation_settings where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_annotation_setting,
        "annotation setting",
    )


def _delete_app_dataset_joins(tenant_id: str, app_id: str):
    def del_dataset_join(session: Session, dataset_join_id: str):
        session.execute(
            delete(AppDatasetJoin)
            .where(AppDatasetJoin.id == dataset_join_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_dataset_joins where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_dataset_join,
        "dataset join",
    )


def _delete_app_workflows(tenant_id: str, app_id: str):
    def del_workflow(session: Session, workflow_id: str):
        session.execute(delete(Workflow).where(Workflow.id == workflow_id).execution_options(synchronize_session=False))

    _delete_records(
        """select id from workflows where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_workflow,
        "workflow",
    )


def _delete_builder_real_call_consents(tenant_id: str, app_id: str) -> None:
    """Remove real-call consent records with their tenant-owned App.

    Runs before the execution sidecars they reference. Same bounded, idempotent
    deletion owner; selection and deletion both keep the full tenant/App scope.
    """

    def del_consent(session: Session, consent_id: str) -> None:
        session.execute(
            delete(DifyBuilderRealCallConsent)
            .where(
                DifyBuilderRealCallConsent.id == consent_id,
                DifyBuilderRealCallConsent.tenant_id == tenant_id,
                DifyBuilderRealCallConsent.app_id == app_id,
            )
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from dify_builder_real_call_consents
        where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_consent,
        "Builder real-call consent",
    )


def _delete_builder_execution_requests(tenant_id: str, app_id: str) -> None:
    """Retain execution evidence until its tenant-owned App is removed.

    Use the existing bounded deletion owner for retry/idempotency; both the
    batch selection and row deletion retain the complete tenant/App scope.
    """

    def del_execution_request(session: Session, request_id: str) -> None:
        session.execute(
            delete(DifyBuilderExecutionRequest)
            .where(
                DifyBuilderExecutionRequest.id == request_id,
                DifyBuilderExecutionRequest.tenant_id == tenant_id,
                DifyBuilderExecutionRequest.app_id == app_id,
            )
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from dify_builder_execution_requests
        where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_execution_request,
        "Builder execution request",
    )


def _delete_workflow_agent_node_bindings(tenant_id: str, app_id: str) -> None:
    with session_factory.create_session() as session:
        session.execute(
            delete(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == tenant_id,
                WorkflowAgentNodeBinding.app_id == app_id,
            )
        )
        session.commit()


def _delete_app_workflow_runs(tenant_id: str, app_id: str):
    """Delete all workflow runs for an app using the service repository."""
    session_maker = sessionmaker(bind=db.engine)
    workflow_run_repo = DifyAPIRepositoryFactory.create_api_workflow_run_repository(session_maker)

    deleted_count = workflow_run_repo.delete_runs_by_app(
        tenant_id=tenant_id,
        app_id=app_id,
        batch_size=1000,
    )

    logger.info("Deleted %s workflow runs for app %s", deleted_count, app_id)


def _delete_app_workflow_node_executions(tenant_id: str, app_id: str):
    """Delete all workflow node executions for an app using the service repository."""
    session_maker = sessionmaker(bind=db.engine)
    node_execution_repo = DifyAPIRepositoryFactory.create_api_workflow_node_execution_repository(session_maker)

    deleted_count = node_execution_repo.delete_executions_by_app(
        tenant_id=tenant_id,
        app_id=app_id,
        batch_size=1000,
    )

    logger.info("Deleted %s workflow node executions for app %s", deleted_count, app_id)


def _delete_app_workflow_app_logs(tenant_id: str, app_id: str):
    def del_workflow_app_log(session: Session, workflow_app_log_id: str):
        session.execute(
            delete(WorkflowAppLog)
            .where(WorkflowAppLog.id == workflow_app_log_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_app_logs where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_workflow_app_log,
        "workflow app log",
    )


def _delete_app_workflow_archive_logs(tenant_id: str, app_id: str):
    def del_workflow_archive_log(session: Session, workflow_archive_log_id: str):
        session.execute(
            delete(WorkflowArchiveLog)
            .where(WorkflowArchiveLog.id == workflow_archive_log_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_archive_logs where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_workflow_archive_log,
        "workflow archive log",
    )


def _delete_archived_workflow_run_files(tenant_id: str, app_id: str):
    prefix = f"{tenant_id}/app_id={app_id}/"
    try:
        archive_storage = get_archive_storage()
    except ArchiveStorageNotConfiguredError as e:
        logger.info("Archive storage not configured, skipping archive file cleanup: %s", e)
        return

    try:
        keys = archive_storage.list_objects(prefix)
    except Exception:
        logger.exception("Failed to list archive files for app %s", app_id)
        return

    deleted = 0
    for key in keys:
        try:
            archive_storage.delete_object(key)
            deleted += 1
        except Exception:
            logger.exception("Failed to delete archive object %s", key)

    logger.info("Deleted %s archive objects for app %s", deleted, app_id)


def _delete_app_conversations(tenant_id: str, app_id: str):
    def del_conversation(session: Session, conversation_id: str):
        session.execute(
            delete(PinnedConversation)
            .where(PinnedConversation.conversation_id == conversation_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(Conversation).where(Conversation.id == conversation_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from conversations where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_conversation,
        "conversation",
    )


def _delete_conversation_variables(*, app_id: str):
    with session_factory.create_session() as session:
        stmt = delete(ConversationVariable).where(ConversationVariable.app_id == app_id)
        session.execute(stmt)
        session.commit()
        logger.info(click.style(f"Deleted conversation variables for app {app_id}", fg="green"))


def _delete_app_messages(tenant_id: str, app_id: str):
    def del_message(session: Session, message_id: str):
        session.execute(
            delete(MessageFeedback)
            .where(MessageFeedback.message_id == message_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(MessageAnnotation)
            .where(MessageAnnotation.message_id == message_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(MessageChain)
            .where(MessageChain.message_id == message_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(MessageAgentThought)
            .where(MessageAgentThought.message_id == message_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(MessageFile).where(MessageFile.message_id == message_id).execution_options(synchronize_session=False)
        )
        session.execute(
            delete(SavedMessage)
            .where(SavedMessage.message_id == message_id)
            .execution_options(synchronize_session=False)
        )
        session.execute(delete(Message).where(Message.id == message_id).execution_options(synchronize_session=False))

    _delete_records(
        """select id from messages where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_message,
        "message",
    )


def _delete_workflow_tool_providers(tenant_id: str, app_id: str):
    def del_tool_provider(session: Session, tool_provider_id: str):
        session.execute(
            delete(WorkflowToolProvider)
            .where(WorkflowToolProvider.id == tool_provider_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from tool_workflow_providers where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_tool_provider,
        "tool workflow provider",
    )


def _delete_app_tag_bindings(tenant_id: str, app_id: str):
    def del_tag_binding(session: Session, tag_binding_id: str):
        session.execute(
            delete(TagBinding).where(TagBinding.id == tag_binding_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from tag_bindings where tenant_id=:tenant_id and target_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_tag_binding,
        "tag binding",
    )


def _delete_end_users(tenant_id: str, app_id: str):
    def del_end_user(session: Session, end_user_id: str):
        session.execute(delete(EndUser).where(EndUser.id == end_user_id).execution_options(synchronize_session=False))

    _delete_records(
        """select id from end_users where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_end_user,
        "end user",
    )


def _delete_trace_app_configs(tenant_id: str, app_id: str):
    def del_trace_app_config(session: Session, trace_app_config_id: str):
        session.execute(
            delete(TraceAppConfig)
            .where(TraceAppConfig.id == trace_app_config_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from trace_app_config where app_id=:app_id limit 1000""",
        {"app_id": app_id},
        del_trace_app_config,
        "trace app config",
    )


def _delete_draft_variables(app_id: str):
    """Delete all workflow draft variables for an app in batches."""
    return delete_draft_variables_batch(app_id, batch_size=1000)


def delete_draft_variables_batch(app_id: str, batch_size: int = 1000) -> int:
    """
    Delete draft variables for an app in batches.

    This function now handles cleanup of associated Offload data including:
    - WorkflowDraftVariableFile records
    - UploadFile records
    - Object storage files

    Args:
        app_id: The ID of the app whose draft variables should be deleted
        batch_size: Number of records to delete per batch

    Returns:
        Total number of records deleted
    """
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    total_deleted = 0
    total_files_deleted = 0

    while True:
        # Read the batch in a transaction of its own: the offload cleanup in between
        # must run with no transaction open.
        with session_factory.create_session() as session:
            # Get a batch of draft variable IDs along with their file_ids
            query_sql = """
                SELECT id, file_id FROM workflow_draft_variables
                WHERE app_id = :app_id
                LIMIT :batch_size
            """
            result = session.execute(sa.text(query_sql), {"app_id": app_id, "batch_size": batch_size})

            rows = list(result)

        if not rows:
            break

        draft_var_ids = [row[0] for row in rows]
        file_ids = [row[1] for row in rows if row[1] is not None]

        # Clean up associated Offload data first, outside any transaction, so the rows
        # remain visible if the storage cleanup has to be retried.
        if file_ids:
            files_deleted = _delete_draft_variable_offload_data(file_ids)
            total_files_deleted += files_deleted

        # Delete the draft variables
        with session_factory.create_session() as session, session.begin():
            delete_sql = """
                DELETE FROM workflow_draft_variables
                WHERE id IN :ids
            """
            deleted_result = cast(
                CursorResult[Any],
                session.execute(
                    sa.text(delete_sql).bindparams(sa.bindparam("ids", expanding=True)), {"ids": draft_var_ids}
                ),
            )
            batch_deleted: int = int(getattr(deleted_result, "rowcount", 0) or 0)
            total_deleted += batch_deleted

            logger.info(click.style(f"Deleted {batch_deleted} draft variables (batch) for app {app_id}", fg="green"))

    logger.info(
        click.style(
            f"Deleted {total_deleted} total draft variables for app {app_id}. "
            f"Cleaned up {total_files_deleted} total associated files.",
            fg="green",
        )
    )
    return total_deleted


def _delete_draft_variable_offload_data(file_ids: list[str]) -> int:
    """
    Delete Offload data associated with WorkflowDraftVariable file_ids.

    This function:
    1. Finds WorkflowDraftVariableFile records by file_ids
    2. Deletes associated files from object storage
    3. Deletes UploadFile records
    4. Deletes WorkflowDraftVariableFile records

    Object storage is external: the storage deletes below run outside any database
    transaction (see api/AGENTS.md).

    Args:
        file_ids: List of WorkflowDraftVariableFile IDs

    Returns:
        Number of files cleaned up
    """
    from extensions.ext_storage import storage

    if not file_ids:
        return 0

    files_deleted = 0

    try:
        # Get WorkflowDraftVariableFile records and their associated UploadFile keys
        query_sql = """
                    SELECT wdvf.id, uf.key, uf.id as upload_file_id
                    FROM workflow_draft_variable_files wdvf
                             JOIN upload_files uf ON wdvf.upload_file_id = uf.id
                    WHERE wdvf.id IN :file_ids \
                    """
        with session_factory.create_session() as session:
            # expanding bindparams: one bind per id, so the statement runs on every dialect (incl. SQLite tests)
            result = session.execute(
                sa.text(query_sql).bindparams(sa.bindparam("file_ids", expanding=True)),
                {"file_ids": file_ids},
            )
            file_records = [(row[0], row[1], row[2]) for row in result]

        # Delete from object storage and collect upload file IDs
        upload_file_ids = []
        for _, storage_key, upload_file_id in file_records:
            try:
                storage.delete(storage_key)
                upload_file_ids.append(upload_file_id)
                files_deleted += 1
            except Exception:
                logging.exception("Failed to delete storage object %s", storage_key)
                # Continue with database cleanup even if storage deletion fails
                upload_file_ids.append(upload_file_id)

        with session_factory.create_session() as session, session.begin():
            # Delete UploadFile records
            if upload_file_ids:
                delete_upload_files_sql = """
                                          DELETE \
                                          FROM upload_files
                                          WHERE id IN :upload_file_ids \
                                          """
                session.execute(
                    sa.text(delete_upload_files_sql).bindparams(sa.bindparam("upload_file_ids", expanding=True)),
                    {"upload_file_ids": upload_file_ids},
                )

            # Delete WorkflowDraftVariableFile records
            delete_variable_files_sql = """
                                        DELETE \
                                        FROM workflow_draft_variable_files
                                        WHERE id IN :file_ids \
                                        """
            session.execute(
                sa.text(delete_variable_files_sql).bindparams(sa.bindparam("file_ids", expanding=True)),
                {"file_ids": file_ids},
            )

    except Exception:
        logging.exception("Error deleting draft variable offload data:")
        # Don't raise, as we want to continue with the main deletion process

    return files_deleted


def _delete_app_triggers(tenant_id: str, app_id: str):
    def del_app_trigger(session: Session, trigger_id: str):
        session.execute(
            delete(AppTrigger).where(AppTrigger.id == trigger_id).execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from app_triggers where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_app_trigger,
        "app trigger",
    )


def _delete_workflow_plugin_triggers(tenant_id: str, app_id: str):
    def del_plugin_trigger(session: Session, trigger_id: str):
        session.execute(
            delete(WorkflowPluginTrigger)
            .where(WorkflowPluginTrigger.id == trigger_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_plugin_triggers where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_plugin_trigger,
        "workflow plugin trigger",
    )


def _delete_workflow_webhook_triggers(tenant_id: str, app_id: str):
    def del_webhook_trigger(session: Session, trigger_id: str):
        session.execute(
            delete(WorkflowWebhookTrigger)
            .where(WorkflowWebhookTrigger.id == trigger_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_webhook_triggers where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_webhook_trigger,
        "workflow webhook trigger",
    )


def _delete_workflow_schedule_plans(tenant_id: str, app_id: str):
    def del_schedule_plan(session: Session, plan_id: str):
        session.execute(
            delete(WorkflowSchedulePlan)
            .where(WorkflowSchedulePlan.id == plan_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_schedule_plans where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_schedule_plan,
        "workflow schedule plan",
    )


def _delete_workflow_trigger_logs(tenant_id: str, app_id: str):
    def del_trigger_log(session: Session, log_id: str):
        session.execute(
            delete(WorkflowTriggerLog)
            .where(WorkflowTriggerLog.id == log_id)
            .execution_options(synchronize_session=False)
        )

    _delete_records(
        """select id from workflow_trigger_logs where tenant_id=:tenant_id and app_id=:app_id limit 1000""",
        {"tenant_id": tenant_id, "app_id": app_id},
        del_trigger_log,
        "workflow trigger log",
    )


def _delete_records(
    query_sql: str, params: dict[str, Any], delete_func: Callable[[Session, str], None], name: str
) -> None:
    while True:
        with session_factory.create_session() as session:
            rs = session.execute(sa.text(query_sql), params)
            rows = rs.fetchall()
            if not rows:
                break

            success_count = 0
            for i in rows:
                record_id = str(i.id)
                try:
                    delete_func(session, record_id)
                    logger.info(click.style(f"Deleted {name} {record_id}", fg="green"))
                    session.commit()
                    success_count += 1
                except Exception:
                    logger.exception("Error occurred while deleting %s %s", name, record_id)
                    # continue with next record even if one deletion fails
                    session.rollback()
                    continue

            rs.close()

            # If we couldn't delete ANY records in this batch, we must break out of the while loop
            # to prevent an infinite loop where we keep fetching the same failing records.
            if success_count == 0:
                logger.warning(
                    click.style(
                        f"Failed to delete any {name} in the current batch. Stopping to prevent infinite loop.",
                        fg="yellow",
                    )
                )
                break
