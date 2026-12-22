"""Composition of Console workflow dependencies."""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from dify_trace_sdk.emitter import TraceScope
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom
from core.callback_handler.agent_tool_callback_handler import DifyAgentCallbackHandler
from core.callback_handler.workflow_tool_callback_handler import DifyWorkflowCallbackHandler
from core.tools.__base.tool import Tool
from core.tools.entities.tool_entities import ToolInvokeMessage, ToolInvokeMeta
from extensions.ext_redis import RedisClientWrapper
from models.agent_runtime_contracts import WorkflowAgentRuntimeBindings
from models.annotation_reply import AnnotationReplies
from models.human_input_contracts import HumanInputFormFactory
from models.model import App, Message
from models.tool_runtime_contracts import WorkflowToolQueries
from services.agent.chat.ports import AgentDatasetTools, AgentToolInvoker
from services.app.generation.agent_config import AgentAppConfigurations
from services.app.generation.ports import MessageFileWriter
from services.human_input.ports import HumanInputFormReader
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rbac.members import MemberService
from services.tools.provider_queries import ToolProviders
from services.tools.tool_engine import ToolEngine
from services.trigger.debug_service import TriggerDebugService
from services.workflow.contracts import WorkflowSnapshot
from services.workflow.execution.chatflow_ports import ChatflowRecords, ConversationVariables
from services.workflow.execution.node_queries import ConversationHistory, DatasourceCredentials, RetrieverAttachments
from services.workflow.execution.ports import (
    ExecutionContexts,
    ExecutionWriterFactory,
    NodeExecutionWriterFactory,
    PauseReasonResolver,
    WorkflowExecutionLogs,
    WorkflowToolInvoker,
)
from services.workflow.variable_contracts import WorkflowExecutionVariables

if TYPE_CHECKING:
    from services.file_service import FileService
    from services.workflow.execution.contracts import WorkflowRunDriver


class _SessionBoundWorkflowToolInvoker(WorkflowToolInvoker):
    """Keep a transaction open until a workflow tool's lazy output is fully consumed."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    @override
    def __call__(
        self,
        *,
        tool: Tool,
        tool_parameters: dict[str, Any],
        user_id: str,
        workflow_tool_callback: DifyWorkflowCallbackHandler,
        workflow_call_depth: int,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
    ) -> Generator[ToolInvokeMessage]:
        with self._sessions.begin() as session:
            yield from ToolEngine.generic_invoke(
                session=session,
                tool=tool,
                tool_parameters=tool_parameters,
                user_id=user_id,
                workflow_tool_callback=workflow_tool_callback,
                workflow_call_depth=workflow_call_depth,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
            )


class _SessionBoundAgentToolInvoker(AgentToolInvoker):
    """Own one short-lived Session for each eager Agent tool invocation."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    @override
    def __call__(
        self,
        tool: Tool,
        tool_parameters: str | dict[str, Any],
        user_id: str,
        tenant_id: str,
        message: Message,
        invoke_from: InvokeFrom,
        agent_tool_callback: DifyAgentCallbackHandler,
        trace_scope: TraceScope | None,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
        *,
        records: MessageFileWriter,
    ) -> tuple[str, list[str], ToolInvokeMeta]:
        """Invoke the tool in an owned session and forward its optional trace scope.

        Message files commit through the supplied writer before trace emission;
        invocation failures preserve the ToolEngine error contract.
        """
        with self._sessions() as session:
            return ToolEngine.agent_invoke(
                session=session,
                tool=tool,
                tool_parameters=tool_parameters,
                user_id=user_id,
                tenant_id=tenant_id,
                message=message,
                invoke_from=invoke_from,
                agent_tool_callback=agent_tool_callback,
                trace_scope=trace_scope,
                conversation_id=conversation_id,
                app_id=app_id,
                message_id=message_id,
                records=records,
            )


@dataclass(frozen=True)
class WorkflowExecutionDependencies:
    files: FileService
    execution_driver: WorkflowRunDriver
    history: ConversationHistory
    attachments: RetrieverAttachments
    datasource_credentials: DatasourceCredentials
    contexts: ExecutionContexts
    logs: WorkflowExecutionLogs
    tools: WorkflowToolQueries
    tool_file_mimetype: Callable[[str, str], str | None]
    tool_providers: ToolProviders
    agent_tool_invoker: AgentToolInvoker
    tool_invoker: WorkflowToolInvoker
    agent_bindings: WorkflowAgentRuntimeBindings
    chat_records: ChatflowRecords
    annotation_replies: AnnotationReplies
    human_forms: HumanInputFormFactory
    human_form_reader: HumanInputFormReader
    execution_writer: ExecutionWriterFactory
    node_writer: NodeExecutionWriterFactory
    conversation_variables: ConversationVariables
    resolve_pause: PauseReasonResolver
    notify_pause: Callable[[Sequence[object]], None]
    agent_configs: AgentAppConfigurations
    dataset_tools: AgentDatasetTools
    retrieval: KnowledgeRetriever


def build_workflow_execution_dependencies(
    database_client: sessionmaker[Session], *, retrieval: KnowledgeRetriever
) -> WorkflowExecutionDependencies:
    from functools import partial

    from core.tools.utils.dataset_retriever_tool import DatasetRetrieverTool
    from extensions.application_services.annotation import build_annotation_replies
    from extensions.application_services.data_sources import build_data_source_credentials
    from repositories.agent.app_execution_repository import AgentAppExecutionRepository
    from repositories.agent.runtime_repository import WorkflowAgentBindingResolver
    from repositories.app.generation_repository import AppGenerationRepository
    from repositories.human_input.form_repository import (
        HumanInputFormRepositoryImpl,
        HumanInputFormSubmissionRepository,
    )
    from repositories.knowledge.segment_repository import SQLAlchemySegmentRepository
    from repositories.tools.provider_repository import ToolProviderRepository
    from repositories.tools.workflow_repository import WorkflowToolRepository
    from repositories.workflow.app_log_repository import WorkflowAppLogRepository
    from repositories.workflow.conversation_variable_repository import WorkflowConversationVariableRepository
    from repositories.workflow.factory import WorkflowRepositoryFactory
    from repositories.workflow.runtime_context_repository import WorkflowRuntimeContextRepository
    from services.file_adapters import build_file_service
    from services.workflow.execution.adapters.events import enqueue_human_input_notifications
    from services.workflow.execution.adapters.human_input_events import enrich_graph_pause_reasons
    from services.workflow_run_agg import WorkflowRunAgg

    files = build_file_service(session_factory=database_client)
    records = AppGenerationRepository(database_client)
    human_form_reader = HumanInputFormSubmissionRepository(sessions=database_client)
    workflow_tools = WorkflowToolRepository(database_client)
    return WorkflowExecutionDependencies(
        files=files,
        execution_driver=WorkflowRunAgg.run,
        history=records,
        attachments=SQLAlchemySegmentRepository(session_factory=database_client),
        datasource_credentials=build_data_source_credentials(
            database_client=database_client
        ).providers.get_datasource_credentials,
        contexts=WorkflowRuntimeContextRepository(database_client),
        logs=WorkflowAppLogRepository(session_factory=database_client),
        agent_configs=AgentAppExecutionRepository(database_client),
        dataset_tools=partial(
            DatasetRetrieverTool.get_dataset_tools,
            knowledge_retrieval=retrieval,
        ),
        retrieval=retrieval,
        tools=workflow_tools,
        tool_file_mimetype=workflow_tools.tool_file_mimetype,
        tool_providers=ToolProviderRepository(database_client),
        agent_tool_invoker=_SessionBoundAgentToolInvoker(database_client),
        tool_invoker=_SessionBoundWorkflowToolInvoker(database_client),
        agent_bindings=WorkflowAgentBindingResolver(database_client),
        chat_records=records,
        annotation_replies=build_annotation_replies(database_client),
        human_forms=partial(HumanInputFormRepositoryImpl, sessions=database_client),
        human_form_reader=human_form_reader,
        conversation_variables=WorkflowConversationVariableRepository(database_client),
        resolve_pause=partial(enrich_graph_pause_reasons, form_repository=human_form_reader),
        notify_pause=enqueue_human_input_notifications,
        execution_writer=partial(
            WorkflowRepositoryFactory.create_workflow_execution_repository, session_factory=database_client
        ),
        node_writer=partial(
            WorkflowRepositoryFactory.create_workflow_node_execution_repository,
            session_factory=database_client,
            files=files,
        ),
    )


def build_workflow_suggestions(database_client: sessionmaker[Session]):
    from core.workflow.generator.tool_catalogue import build_tool_catalogue, format_tool_catalogue
    from repositories.knowledge.dataset_repository import SuggestionDatasetRepository
    from services.workflow.generation.suggestions import WorkflowInstructionSuggestions

    return WorkflowInstructionSuggestions(
        datasets=SuggestionDatasetRepository(session_factory=database_client),
        tools=lambda tenant_id: format_tool_catalogue(build_tool_catalogue(tenant_id)),
    )


if TYPE_CHECKING:
    from services.agent.workflow_contracts import WorkflowAgentBindingStore
    from services.workflow.console_service import ConsoleWorkflowService
    from services.workflow.debug_reservation_service import WorkflowDebugReservationService
    from services.workflow.definition_gateway import (
        WorkflowDefinitionGateway,
        WorkflowDefinitionReader,
        WorkflowDraftReader,
    )
    from services.workflow.draft_service import DraftDefinitions, DraftLifecycle, WorkflowDraftService
    from services.workflow_service import WorkflowService


def _sync_publication_knowledge_spaces(*, session: Session, app: App, workflow: WorkflowSnapshot) -> None:
    """Run the existing KnowledgeFS publication handler in the caller's transaction."""
    from events.event_handlers.sync_knowledge_fs_bindings_when_app_published_workflow_updated import handle
    from repositories.workflow.definition_repository import workflow_from_snapshot

    handle(app, session=session, published_workflow=workflow_from_snapshot(workflow))


def build_console_workflow_service(
    *,
    database_client: sessionmaker[Session],
    redis: RedisClientWrapper,
    variables: WorkflowExecutionVariables,
    rbac_members: MemberService,
    runtime: WorkflowExecutionDependencies,
    trigger_debug: Callable[[], TriggerDebugService],
) -> ConsoleWorkflowService[WorkflowAgentBindingStore]:
    from core.app.file_access import DatabaseFileAccessController
    from core.helper.encrypter import decrypt_token
    from extensions.application_services.account import build_account_avatar_service
    from repositories.account.repository import SQLAlchemyAccountRepository
    from repositories.app.console_repository import ConsoleAppRepository
    from repositories.workflow.collaboration_repository import WorkflowCollaborationRepository
    from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
    from repositories.workflow.definition_repository import WorkflowDefinitionRepository
    from repositories.workflow.draft_repository import WorkflowDraftRepository
    from repositories.workflow.node_execution_repository import WorkflowNodeExecutionRepository
    from services.agent.workflow_binding_service import WorkflowAgentPublishService
    from services.app.console_gateway import EnterpriseConsoleAppAccess
    from services.app_generate_service import AppGenerateService
    from services.app_service import AppService
    from services.app_task_service import AppTaskControlService
    from services.workflow.access_gateway import WorkflowAccessGateway
    from services.workflow.console_service import ConsoleWorkflowService
    from services.workflow.conversion_service import WorkflowConversionService
    from services.workflow.runtime_gateway import WorkflowRuntimeGateway
    from services.workflow.snapshot_converter import WorkflowConverter
    from services.workflow_service import WorkflowService

    workflows = WorkflowService(session_maker=database_client)

    definitions = WorkflowDefinitionRepository(
        session_factory=database_client,
        publication_knowledge_spaces=_sync_publication_knowledge_spaces,
    )
    drafts = WorkflowDraftRepository(database_client)
    lifecycle = build_workflow_definition_gateway(database_client, definitions, workflows, drafts=drafts)
    apps = ConsoleAppRepository(session_factory=database_client)
    return ConsoleWorkflowService(
        conversion=WorkflowConversionService(
            apps,
            converter=WorkflowConverter(),
            decrypt_token=decrypt_token,
            notify_created=AppService.notify_created_app,
            inherit_access=EnterpriseConsoleAppAccess(members=rbac_members).inherit_access,
        ),
        agent_services=WorkflowAgentPublishService,
        definitions=definitions,
        drafts=build_workflow_draft_service(drafts, lifecycle, database_client),
        lifecycle=lifecycle,
        runtime=WorkflowRuntimeGateway(
            trigger_debug=trigger_debug,
            runtime=runtime,
            variables=variables,
            session_factory=database_client,
            workflows=workflows,
            definitions=definitions,
            reservations=WorkflowDebugReservationRepository(database_client),
            executions=WorkflowNodeExecutionRepository(database_client),
            generator=AppGenerateService,
            tasks=AppTaskControlService(redis_client=redis),
            file_access=DatabaseFileAccessController(),
        ),
        apps=apps,
        presence=WorkflowCollaborationRepository(redis=redis),
        access=WorkflowAccessGateway(
            avatars=build_account_avatar_service(SQLAlchemyAccountRepository(database_client)),
            apps=EnterpriseConsoleAppAccess(members=rbac_members),
            members=rbac_members,
        ),
    )


def build_workflow_definition_gateway(
    database_client: sessionmaker[Session],
    definitions: WorkflowDefinitionReader,
    workflows: WorkflowService,
    *,
    drafts: WorkflowDraftReader,
) -> WorkflowDefinitionGateway:
    from services.agent.workflow_resources_gateway import WorkflowAgentSkillReader
    from services.skill_management_service import SkillManagementService
    from services.workflow.definition_gateway import WorkflowDefinitionGateway

    return WorkflowDefinitionGateway(
        session_factory=database_client,
        definitions=definitions,
        drafts=drafts,
        workflows=workflows,
        skills=WorkflowAgentSkillReader(SkillManagementService(session_maker=database_client)),
    )


def build_workflow_draft_service(
    definitions: DraftDefinitions[WorkflowAgentBindingStore], lifecycle: DraftLifecycle, sessions: sessionmaker[Session]
) -> WorkflowDraftService[WorkflowAgentBindingStore]:
    from extensions.application_services.agent_retirement import build_workflow_agent_retirement_service
    from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
    from services.agent.workflow_binding_service import WorkflowAgentPublishService
    from services.workflow.draft_creation_lock import lock_draft_creation
    from services.workflow.draft_service import WorkflowDraftService

    return WorkflowDraftService(
        creation_lock=lock_draft_creation,
        agent_services=WorkflowAgentPublishService,
        definitions=definitions,
        lifecycle=lifecycle,
        retirement=build_workflow_agent_retirement_service(
            store=AgentResourceCollectionRepository(session_factory=sessions)
        ),
    )


def build_workflow_debug_recovery_service(database_client: sessionmaker[Session]) -> WorkflowDebugReservationService:
    from extensions.application_services.agent_retirement import build_workflow_agent_retirement_service
    from repositories.agent.agent_workspace_repository import AgentResourceCollectionRepository
    from repositories.agent.runtime_repository import WorkflowAgentExecutionRepository
    from repositories.workflow.debug_reservation_repository import WorkflowDebugReservationRepository
    from services.workflow.debug_reservation_service import WorkflowDebugReservationService

    return WorkflowDebugReservationService(
        WorkflowDebugReservationRepository(database_client),
        WorkflowAgentExecutionRepository(database_client),
        build_workflow_agent_retirement_service(
            store=AgentResourceCollectionRepository(session_factory=database_client)
        ),
    )


def build_workflow_drafts(
    database_client: sessionmaker[Session], *, import_session: Session | None = None
) -> WorkflowDraftService[WorkflowAgentBindingStore]:
    from repositories.workflow.definition_repository import WorkflowDefinitionRepository
    from repositories.workflow.draft_repository import WorkflowDraftRepository
    from services.workflow_service import WorkflowService

    definitions = WorkflowDefinitionRepository(
        session_factory=database_client,
        import_session=import_session,
        publication_knowledge_spaces=_sync_publication_knowledge_spaces,
    )
    drafts = WorkflowDraftRepository(database_client, import_session=import_session)
    lifecycle = build_workflow_definition_gateway(
        database_client,
        definitions,
        WorkflowService(database_client),
        drafts=drafts,
    )
    return build_workflow_draft_service(drafts, lifecycle, database_client)
