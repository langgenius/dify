"""Owner-scoped database adapter for the local published workflow runtime."""

import base64
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.parse
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    FILE_START_VARIABLE_TYPES,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    SINGLE_CONTAINER_EXECUTION_MODES,
    PauseType,
    RuntimeExecutionMode,
    ToolProviderKind,
)
from dify_runner_core.file_reference import resolve_local_file_record_id
from dify_runner_core.node_factory import is_start_node_type, prune_single_container_graph, single_step_graph
from dify_runner_core.tool_files import MAX_TEXT_BYTES
from dify_runner_core.triggers import (
    TRIGGER_PLUGIN_NODE_TYPE,
    TRIGGER_SCHEDULE_NODE_TYPE,
    TRIGGER_WEBHOOK_NODE_TYPE,
    is_trigger_node_type,
)
from pydantic import JsonValue
from sqlalchemy import ColumnElement, CursorResult, desc, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants import UUID_NIL
from context.connection_execution import ConnectionExecutionContext
from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.layers.pause_state_persist_layer import (
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from core.workflow.environment_variables import load_environment_variables
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from core.workflow.node_execution_process_data import WORKFLOW_TOOL_INVOCATION_ID_KEY, WORKFLOW_TOOL_ROOT_APP_ID_KEY
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.nodes.human_input.session_binding import default_session_binding
from enums import WorkflowKind
from enums.creator import CreatorUserRole
from extensions.ext_storage import storage
from graphon.entities.pause_reason import (
    ExternalWait,
    HitlRequired,  # pyrefly: ignore[deprecated]
    SchedulingPause,
)
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.runtime import RuntimeState
from graphon.variables import SecretSegment, SecretVariable, SegmentType, StringSegment, build_segment
from libs.datetime_utils import naive_utc_now
from models.account import Account, TenantAccountJoin
from models.dataset import AppDatasetJoin, Dataset, SegmentAttachmentBinding
from models.enums import (
    AppStatus,
    ConversationFromSource,
    ConversationStatus,
    EndUserType,
    MessageFileBelongsTo,
    MessageStatus,
    WorkflowRunTriggeredFrom,
    WorkflowTriggerStatus,
)
from models.enums import InvokeFrom as ModelInvokeFrom
from models.execution_extra_content import HumanInputContent
from models.human_input_v2 import HumanInputForm as HumanInputV2Form
from models.model import App, AppMode, Conversation, EndUser, InstalledApp, Message, MessageFile, UploadFile
from models.tools import ToolFile
from models.trigger import AppTrigger, WorkflowTriggerLog
from models.workflow import (
    ConversationVariable,
    Workflow,
    WorkflowAppLog,
    WorkflowAppLogCreatedFrom,
    WorkflowDraftVariable,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from models.workflow import (
    WorkflowNodeExecutionModel as NodeRow,
)
from repositories.app_definition_query_repository import load_published_workflow
from repositories.entities.standalone_checkpoint import StandaloneCheckpoint
from repositories.workflow.runtime_forms import (
    CreateApproval,
    approval_execution,
    approval_graph,
    human_input_node_data,
    settled_approval,
)
from repositories.workflow.runtime_pins import (
    extractor_upload,
    load_publication,
    named_uploads,
    resolve_text_inputs,
    resolve_tool_graph,
    workflow_sources_for_root,
)
from services.app_runtime import (
    STANDALONE_PAUSE_KEY_PREFIX,
    ApprovalOutcome,
    ChatTurn,
    KnowledgeSearch,
    MissingPublicationError,
    NodeResult,
    Publication,
    Result,
    Revision,
    Run,
    RunConflictError,
    RunEnvData,
    RunnerOwner,
    RuntimePolicy,
    SecretHandleFn,
    StandaloneResume,
    StartRunData,
    TextTool,
    ToolAllowlist,
    UnsupportedWorkflowError,
    Upload,
    is_standalone_pausable_graph,
    is_standalone_pause_key,
    knowledge_graph,
    knowledge_node_spec,
    parse_llm_env_vars,
    published_dsl,
    text_tool,
    tool_node_spec,
)


def _draft_secret_key(variable: WorkflowDraftVariable) -> str:
    """Separate persisted draft secrets from environment names and invalidate handles after an edit."""
    return f"\x00draft:{variable.id}:{variable.updated_at.isoformat()}"


def _reject_secret(*, tenant_id: str, token: str) -> str:
    """Do not decrypt secrets in the local development host."""
    raise UnsupportedWorkflowError("Secret variables are unsupported")


_TRIGGER_RUN_SOURCES = frozenset(
    {
        WorkflowRunTriggeredFrom.WEBHOOK,
        WorkflowRunTriggeredFrom.SCHEDULE,
        WorkflowRunTriggeredFrom.PLUGIN,
    }
)

_TRIGGER_TYPE_MAP: dict[str, WorkflowRunTriggeredFrom] = {
    "webhook": WorkflowRunTriggeredFrom.WEBHOOK,
    TRIGGER_WEBHOOK_NODE_TYPE: WorkflowRunTriggeredFrom.WEBHOOK,
    "schedule": WorkflowRunTriggeredFrom.SCHEDULE,
    TRIGGER_SCHEDULE_NODE_TYPE: WorkflowRunTriggeredFrom.SCHEDULE,
    ToolProviderKind.PLUGIN: WorkflowRunTriggeredFrom.PLUGIN,
    TRIGGER_PLUGIN_NODE_TYPE: WorkflowRunTriggeredFrom.PLUGIN,
}


def _publication(session: Session, revision: Revision, *, lock: bool, invoke_from: str = "") -> Workflow:
    """Return the selected published workflow or chatflow; lock the app pointer on admission."""
    surface_filters: list[ColumnElement[bool]] = []
    if invoke_from in (InvokeFrom.SERVICE_API, InvokeFrom.OPENAPI):
        surface_filters.append(App.enable_api.is_(True))
    elif invoke_from == InvokeFrom.WEB_APP:
        surface_filters.append(App.enable_site.is_(True))
    elif invoke_from == InvokeFrom.EXPLORE:
        pass
    else:
        surface_filters.append(
            or_(
                App.enable_api.is_(True),
                App.enable_site.is_(True),
                exists(
                    select(InstalledApp.id).where(
                        InstalledApp.app_id == App.id,
                        InstalledApp.app_owner_tenant_id == App.tenant_id,
                    )
                ),
                exists(
                    select(AppTrigger.id).where(
                        AppTrigger.app_id == App.id,
                        AppTrigger.tenant_id == App.tenant_id,
                    )
                ),
                exists(
                    select(WorkflowTriggerLog.id).where(
                        WorkflowTriggerLog.app_id == App.id,
                        WorkflowTriggerLog.tenant_id == App.tenant_id,
                        WorkflowTriggerLog.workflow_id == revision.revision_id,
                    )
                ),
            )
        )
    query = select(App).where(
        App.tenant_id == revision.tenant_id,
        App.id == revision.app_id,
        App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
        App.status == AppStatus.NORMAL,
        App.workflow_id.is_not(None),
        *surface_filters,
    )
    # Use FOR SHARE (read=True) so concurrent runs of the same app do not serialize
    # behind Postgres exclusive row locks while still blocking concurrent updates/deletes.
    app = session.scalar(query.with_for_update(read=True) if lock else query)
    if app is None:
        raise MissingPublicationError("Publication unavailable")
    if app.workflow_id == revision.revision_id:
        workflow = load_published_workflow(app, session=session)
    elif invoke_from not in (InvokeFrom.WEB_APP, InvokeFrom.EXPLORE):
        wf_query = select(Workflow).where(
            Workflow.id == revision.revision_id,
            Workflow.app_id == revision.app_id,
            Workflow.tenant_id == revision.tenant_id,
            Workflow.version != Workflow.VERSION_DRAFT,
        )
        workflow = session.scalar(wf_query.with_for_update(read=True) if lock else wf_query)
    else:
        workflow = None
    if workflow is None:
        raise MissingPublicationError("Publication unavailable")
    expected_type = WorkflowType.CHAT if app.mode == AppMode.ADVANCED_CHAT else WorkflowType.WORKFLOW
    if workflow.type != expected_type:
        raise MissingPublicationError("Publication unavailable")
    return workflow


def _trigger_publication(session: Session, revision: Revision, *, lock: bool) -> Workflow:
    """Return a published workflow referenced by an active trigger delivery, even after republishing."""
    query = (
        select(Workflow)
        .join(App, App.id == Workflow.app_id)
        .where(
            App.tenant_id == revision.tenant_id,
            App.id == revision.app_id,
            App.mode == AppMode.WORKFLOW,
            App.status == AppStatus.NORMAL,
            Workflow.id == revision.revision_id,
            Workflow.tenant_id == revision.tenant_id,
            Workflow.app_id == revision.app_id,
            Workflow.type == WorkflowType.WORKFLOW,
            Workflow.version != Workflow.VERSION_DRAFT,
            exists(
                select(WorkflowTriggerLog.id).where(
                    WorkflowTriggerLog.tenant_id == revision.tenant_id,
                    WorkflowTriggerLog.app_id == revision.app_id,
                    WorkflowTriggerLog.workflow_id == revision.revision_id,
                )
            ),
        )
    )
    workflow = session.scalar(query.with_for_update(read=True) if lock else query)
    if workflow is None:
        raise MissingPublicationError("Trigger publication unavailable")
    return workflow


def _snippet_publication(session: Session, revision: Revision, *, lock: bool, creator: str = "") -> Workflow | None:
    """Load a draft or a creator-owned published snapshot. Inject Start only on a detached workflow."""
    from models.snippet import CustomizedSnippet

    snippet_query = (
        select(Workflow, CustomizedSnippet)
        .join(CustomizedSnippet, CustomizedSnippet.id == Workflow.app_id)
        .where(
            CustomizedSnippet.tenant_id == revision.tenant_id,
            Workflow.tenant_id == revision.tenant_id,
            Workflow.app_id == revision.app_id,
            Workflow.id == revision.revision_id,
            Workflow.kind == WorkflowKind.SNIPPET,
            Workflow.type == WorkflowType.WORKFLOW,
            Workflow.version != Workflow.VERSION_DRAFT if creator else Workflow.version == Workflow.VERSION_DRAFT,
        )
    )
    if creator:
        snippet_query = snippet_query.where(CustomizedSnippet.created_by == creator)
    row = session.execute(snippet_query.with_for_update(read=True) if lock else snippet_query).one_or_none()
    if row is not None:
        from services.snippet_generate_service import SnippetGenerateService

        return SnippetGenerateService.ensure_start_node_for_worker(row[0], row[1])
    return None


def _evaluation_publication(session: Session, revision: Revision, account_id: str, *, lock: bool) -> Workflow:
    """Require the current workspace creator and exact pinned version; never fall back to latest."""
    _require_account(session, revision, account_id)
    snippet = _snippet_publication(session, revision, lock=lock, creator=account_id)
    if snippet is not None:
        workflow = snippet
    else:
        query = (
            select(Workflow)
            .join(App, App.id == Workflow.app_id)
            .where(
                App.tenant_id == revision.tenant_id,
                App.created_by == account_id,
                App.status == AppStatus.NORMAL,
                App.mode == AppMode.WORKFLOW,
                Workflow.id == revision.revision_id,
                Workflow.app_id == revision.app_id,
                Workflow.tenant_id == revision.tenant_id,
                Workflow.type == WorkflowType.WORKFLOW,
                Workflow.version != Workflow.VERSION_DRAFT,
                or_(Workflow.kind.is_(None), Workflow.kind.in_((WorkflowKind.STANDARD, WorkflowKind.EVALUATION))),
            )
        )
        found = session.scalar(query.with_for_update(read=True) if lock else query)
        if found is None:
            raise MissingPublicationError("Pinned evaluation workflow unavailable")
        workflow = found
    if workflow.has_trigger_node():
        raise UnsupportedWorkflowError("Evaluation cannot run trigger entries")
    if any(n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT for n in workflow.graph_dict["nodes"]):
        raise UnsupportedWorkflowError("Evaluation cannot wait for human input")
    return workflow


def _internal_publication(session: Session, revision: Revision, source: str, *, lock: bool) -> Workflow:
    """Allow plugin calls to the current publication and tool calls to the tenant's registered workflow."""
    from models.tools import WorkflowToolProvider

    if source == "pipeline":
        from models.dataset import Pipeline

        stmt = (
            select(Workflow)
            .join(Pipeline, Pipeline.id == Workflow.app_id)
            .where(
                Pipeline.id == revision.app_id,
                Pipeline.tenant_id == revision.tenant_id,
                Workflow.id == revision.revision_id,
                Workflow.tenant_id == revision.tenant_id,
                Workflow.type == WorkflowType.RAG_PIPELINE,
                or_(Workflow.version == Workflow.VERSION_DRAFT, Pipeline.workflow_id == Workflow.id),
            )
        )
        pipeline_workflow = session.scalar(stmt.with_for_update(read=True) if lock else stmt)
        if pipeline_workflow is None:
            raise MissingPublicationError("Pipeline workflow unavailable")
        return pipeline_workflow
    query = (
        select(Workflow)
        .join(App, App.id == Workflow.app_id)
        .where(
            App.tenant_id == revision.tenant_id,
            App.status == AppStatus.NORMAL,
            Workflow.id == revision.revision_id,
            Workflow.tenant_id == revision.tenant_id,
            Workflow.app_id == revision.app_id,
            Workflow.version != Workflow.VERSION_DRAFT,
            or_(Workflow.kind.is_(None), Workflow.kind == WorkflowKind.STANDARD),
        )
    )
    if source == "plugin":
        query = query.where(
            App.workflow_id == Workflow.id,
            or_(
                (App.mode == AppMode.WORKFLOW) & (Workflow.type == WorkflowType.WORKFLOW),
                (App.mode == AppMode.ADVANCED_CHAT) & (Workflow.type == WorkflowType.CHAT),
            ),
        )
    elif source == "workflow-tool":
        query = query.join(WorkflowToolProvider, WorkflowToolProvider.app_id == App.id).where(
            WorkflowToolProvider.tenant_id == revision.tenant_id,
            or_(
                WorkflowToolProvider.version == Workflow.version,
                (WorkflowToolProvider.version == "") & (App.workflow_id == Workflow.id),
            ),
            App.mode == AppMode.WORKFLOW,
            Workflow.type == WorkflowType.WORKFLOW,
        )
    else:
        raise UnsupportedWorkflowError("Unknown internal source")
    workflow = session.scalar(query.with_for_update(read=True) if lock else query)
    if workflow is None or workflow.has_trigger_node():
        raise MissingPublicationError("Internal workflow unavailable")
    if source == "workflow-tool" and any(
        n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT for n in workflow.graph_dict["nodes"]
    ):
        raise UnsupportedWorkflowError("Direct workflow tool calls cannot pause")
    return workflow


def _draft_publication(session: Session, revision: Revision, *, lock: bool) -> Workflow:
    """Resolve a tenant-owned Studio draft. Snippets have an independent owner and no App row."""
    query = (
        select(Workflow)
        .join(App, App.id == Workflow.app_id)
        .where(
            App.tenant_id == revision.tenant_id,
            App.id == revision.app_id,
            App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
            App.status == AppStatus.NORMAL,
            or_(Workflow.kind.is_(None), Workflow.kind.in_((WorkflowKind.STANDARD, WorkflowKind.EVALUATION))),
            Workflow.id == revision.revision_id,
            Workflow.tenant_id == revision.tenant_id,
            Workflow.app_id == revision.app_id,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
    )
    workflow = session.scalar(query.with_for_update(read=True) if lock else query)
    if workflow is None:
        workflow = _snippet_publication(session, revision, lock=lock)
    if workflow is None:
        raise MissingPublicationError("Draft workflow unavailable")
    return workflow


def _require_account(session: Session, revision: Revision, account_id: str) -> Account:
    """Verify an Account belongs to revision.tenant_id for Studio draft debugging."""
    account = session.scalar(
        select(Account)
        .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
        .where(
            TenantAccountJoin.tenant_id == revision.tenant_id,
            Account.id == account_id,
        )
    )
    if account is None:
        raise MissingPublicationError("Account unavailable")
    return account


def _require_explore_account(session: Session, revision: Revision, account_id: str) -> Account:
    """Verify an Account has workspace or InstalledApp access for Explore execution."""
    account = session.scalar(
        select(Account).where(
            Account.id == account_id,
            or_(
                exists(
                    select(TenantAccountJoin.id).where(
                        TenantAccountJoin.tenant_id == revision.tenant_id,
                        TenantAccountJoin.account_id == Account.id,
                    )
                ),
                exists(
                    select(InstalledApp.id)
                    .join(TenantAccountJoin, TenantAccountJoin.tenant_id == InstalledApp.tenant_id)
                    .where(
                        InstalledApp.app_id == revision.app_id,
                        InstalledApp.app_owner_tenant_id == revision.tenant_id,
                        TenantAccountJoin.account_id == Account.id,
                    )
                ),
            ),
        )
    )
    if account is None:
        raise MissingPublicationError("Account unavailable")
    return account


def _require_actor(
    session: Session,
    revision: Revision,
    end_user_id: str,
    *,
    allowed_types: tuple[EndUserType, ...] = (EndUserType.SERVICE_API,),
) -> EndUser:
    """Reject a missing or foreign end user in the caller's transaction."""
    actor = session.scalar(
        select(EndUser).where(
            EndUser.tenant_id == revision.tenant_id,
            EndUser.app_id == revision.app_id,
            EndUser.id == end_user_id,
            EndUser.type.in_(allowed_types),
        )
    )
    if actor is None:
        raise MissingPublicationError("Actor unavailable")
    return actor


def _require_run_actor(
    session: Session,
    revision: Revision,
    user_id: str,
    *,
    created_by_role: CreatorUserRole,
    version: str,
    triggered_from: WorkflowRunTriggeredFrom,
    internal_source: str = "",
) -> Account | EndUser:
    """Verify the persisted run's actor against its recorded role and surface."""
    if internal_source:
        if created_by_role == CreatorUserRole.ACCOUNT:
            return _require_account(session, revision, user_id)
        return _internal_end_user(session, revision, user_id, internal_source)
    if created_by_role == CreatorUserRole.ACCOUNT:
        if version == Workflow.VERSION_DRAFT and triggered_from == WorkflowRunTriggeredFrom.DEBUGGING:
            return _require_account(session, revision, user_id)
        if triggered_from in _TRIGGER_RUN_SOURCES:
            return _require_account(session, revision, user_id)
        return _require_explore_account(session, revision, user_id)
    allowed = (
        (
            EndUserType.TRIGGER,
            EndUserType.SERVICE_API,
            EndUserType.BROWSER,
            EndUserType.MCP,
            EndUserType.OPENAPI,
        )
        if triggered_from in _TRIGGER_RUN_SOURCES
        else (
            EndUserType.SERVICE_API,
            EndUserType.BROWSER,
            EndUserType.MCP,
            EndUserType.OPENAPI,
        )
    )
    return _require_actor(session, revision, user_id, allowed_types=allowed)


def _internal_end_user(session: Session, revision: Revision, user_id: str, source: str) -> EndUser:
    query = select(EndUser).where(EndUser.id == user_id, EndUser.tenant_id == revision.tenant_id)
    if source != "workflow-tool":
        query = query.where(EndUser.app_id == revision.app_id)
    actor = session.scalar(query)
    if actor is None:
        raise MissingPublicationError("Internal actor unavailable")
    return actor


def _node_result(row: NodeRow) -> NodeResult:
    """Project a stored terminal execution without exporting node inputs or provider details."""
    child = row.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
    return NodeResult.model_validate(
        {
            "execution_id": row.node_execution_id,
            "node_id": row.node_id,
            "status": row.status.value,
            "index": row.index,
            "parent_execution_id": row.triggered_from_node_execution_id if child else "",
            "workflow_tool_invocation_id": json.loads(row.process_data or "{}")[WORKFLOW_TOOL_INVOCATION_ID_KEY]
            if child
            else "",
            "source_workflow_id": row.workflow_id if child else "",
        }
    )


def _chat_message(session: Session, run: Run) -> Message:
    """Load the original message of an already owner-checked Chatflow; reject missing or ambiguous turns."""
    message = session.scalars(
        select(Message).where(
            Message.app_id == run.revision.app_id,
            Message.workflow_run_id == run.run_id,
            or_(Message.from_end_user_id == run.end_user_id, Message.from_account_id == run.end_user_id),
        )
    ).one_or_none()
    if message is None:
        raise MissingPublicationError("Chat message unavailable")
    return message


def _encode_pause(
    run: Run,
    checkpoint: bytes,
    last_seq: int,
    *,
    created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    message: Message | None = None,
    allow_containers: bool = False,
    is_draft: bool = False,
) -> StandaloneCheckpoint:
    """Validate a root or HITL pause and wrap its bytes with the authenticated run identity or reject it."""
    state = RuntimeState.from_snapshot(checkpoint.decode())
    graph = state.graph_execution
    owner = state.variable_pool.get(("sys", "workflow_run_id"))
    external = _external_waits(state)
    valid_reasons = bool(graph.pause_reasons) and all(
        isinstance(r, ExternalWait)
        or (
            isinstance(r, SchedulingPause)
            and (
                (allow_containers and r.message == "human-input")
                if external
                else (allow_containers or len(graph.pause_reasons) == 1)
            )
        )
        for r in graph.pause_reasons
    )
    if (
        graph.workflow_id != run.revision.revision_id
        or not isinstance(owner, StringSegment)
        or owner.value != run.run_id
        or not graph.started
        or not graph.paused
        or graph.completed
        or graph.aborted
        or not valid_reasons
        or (not external and not allow_containers and (state.container_frames() or state.container_runs()))
    ):
        raise UnsupportedWorkflowError("Invalid scheduling checkpoint")
    is_account = created_by_role == CreatorUserRole.ACCOUNT
    if message is not None:
        return StandaloneCheckpoint(
            generate_entity=_AdvancedChatAppGenerateEntityWrapper(
                entity=AdvancedChatAppGenerateEntity(
                    app_config=WorkflowUIBasedAppConfig(
                        tenant_id=run.revision.tenant_id,
                        app_id=run.revision.app_id,
                        app_mode=AppMode.ADVANCED_CHAT,
                        workflow_id=run.revision.revision_id,
                    ),
                    invoke_from=InvokeFrom(message.invoke_from),
                    user_id=run.end_user_id,
                    task_id=run.task_id,
                    workflow_run_id=run.run_id,
                    conversation_id=message.conversation_id,
                    parent_message_id=message.parent_message_id or UUID_NIL,
                    query=message.query,
                    inputs={},
                    files=[],
                    stream=True,
                )
            ),
            serialized_graph_runtime_state=checkpoint.decode(),
            last_seq=last_seq,
            generation=run.revision.generation,
            attempt_id=run.attempt_id,
        )
    entity = WorkflowAppGenerateEntity(
        app_config=WorkflowUIBasedAppConfig(
            tenant_id=run.revision.tenant_id,
            app_id=run.revision.app_id,
            app_mode=AppMode.WORKFLOW,
            workflow_id=run.revision.revision_id,
        ),
        invoke_from=InvokeFrom.DEBUGGER if is_draft else (InvokeFrom.EXPLORE if is_account else InvokeFrom.SERVICE_API),
        user_from=UserFrom.ACCOUNT if is_account else UserFrom.END_USER,
        user_id=run.end_user_id,
        task_id=run.task_id,
        workflow_execution_id=run.run_id,
        inputs={},
        files=[],
        stream=True,
    )
    return StandaloneCheckpoint(
        generate_entity=_WorkflowGenerateEntityWrapper(entity=entity),
        serialized_graph_runtime_state=checkpoint.decode(),
        last_seq=last_seq,
        generation=run.revision.generation,
        attempt_id=run.attempt_id,
    )


def _external_waits(state: RuntimeState) -> tuple[ExternalWait, ...]:
    """Extract only external reasons; reject duplicate or unbound executions before any delivery."""
    from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE

    graph = state.graph_execution
    waits = tuple(r for r in graph.pause_reasons if isinstance(r, ExternalWait))
    if (
        len(graph.pause_reasons) > 32
        or len({r.wait_id for r in waits}) != len(waits)
        or len({r.node_execution_id for r in waits}) != len(waits)
        or not all(
            reason.wait_type == EXTERNAL_AGENT_WAIT_TYPE
            and reason.wait_id
            and (execution := graph.node_executions.get((reason.frame_id, reason.node_id))) is not None
            and execution.execution_id == reason.node_execution_id
            for reason in waits
        )
    ):
        raise UnsupportedWorkflowError("Invalid external wait")
    return waits


def external_waits_ready(
    session: Session, waits: tuple[ExternalWait, ...], *, tenant_id: str, app_id: str, run_id: str, user_id: str
) -> bool:
    """Given checked graph executions, reject foreign invocations and report whether all results are terminal."""
    from models.external_agent import ExternalAgentInvocation as Invocation
    from services.external_agents.runtime_contracts import LocalState

    if not waits:
        return True
    rows = session.execute(
        select(
            Invocation.id,
            Invocation.node_id,
            Invocation.frame_id,
            Invocation.runtime_snapshot["identity"]["execution_id"].as_string(),
            Invocation.local_state,
        ).where(
            Invocation.tenant_id == tenant_id,
            Invocation.app_id == app_id,
            Invocation.workflow_run_id == run_id,
            Invocation.initiator_id == user_id,
            Invocation.deleted_at.is_(None),
            Invocation.id.in_([r.wait_id for r in waits]),
        )
    ).all()
    if {(i, n, f, e) for i, n, f, e, _ in rows} != {
        (r.wait_id, r.node_id, r.frame_id, r.node_execution_id) for r in waits
    }:
        raise UnsupportedWorkflowError("External invocation does not belong to checkpoint")
    return all(
        row.local_state in (LocalState.SUCCEEDED, LocalState.FAILED, LocalState.ENDED, LocalState.STOPPED)
        for row in rows
    )


def _checkpoint_key(pause_id: str, data: bytes) -> str:
    """Bind the stored envelope to its pause row and exact bytes."""
    return f"{STANDALONE_PAUSE_KEY_PREFIX}{pause_id}/{hashlib.sha256(data).hexdigest()}.json"


class SQLRuntimeStore:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        policy: RuntimePolicy | None = None,
        allow_tools: bool = False,
        allow_uploads: bool = False,
        read_only_tools: ToolAllowlist = frozenset(),
        allow_knowledge: bool = False,
        create_approval: CreateApproval | None = None,
        query_annotation_reply: Callable[[Session, str, Message, str, str, str], dict[str, JsonValue] | None]
        | None = None,
        allow_sandbox: bool = False,
        allow_http: bool = False,
    ) -> None:
        """Bind an independent session factory; each RPC owns its transaction."""
        self._sessions = sessions
        self._policy = (
            policy
            if policy is not None
            else RuntimePolicy(
                allow_tools=allow_tools,
                allow_uploads=allow_uploads,
                read_only_tools=read_only_tools,
                allow_knowledge=allow_knowledge,
                allow_human_input=create_approval is not None,
                allow_sandbox=allow_sandbox,
                allow_http=allow_http,
            )
        )
        self._allow_tools = self._policy.allow_tools
        self._allow_uploads = self._policy.allow_uploads
        self._read_only_tools = self._policy.read_only_tools
        self._allow_knowledge = self._policy.allow_knowledge
        self._create_approval = create_approval
        self._query_annotation_reply = query_annotation_reply
        self._allow_sandbox = self._policy.allow_sandbox
        self._allow_http = self._policy.allow_http
        self._pause_forms: dict[str, tuple[str, ...]] = {}

    def pause_form_ids(self, pause_id: str) -> tuple[str, ...]:
        """Return and clear the ordered form IDs created during a multi- or single-HITL pause."""
        return self._pause_forms.pop(pause_id, ())

    def _verify_datasets(self, session: Session, tenant: str, app_id: str, dataset_ids: set[str]) -> None:
        if not dataset_ids:
            return
        bound = session.scalars(
            select(Dataset.id)
            .join(AppDatasetJoin, AppDatasetJoin.dataset_id == Dataset.id)
            .join(App, App.id == AppDatasetJoin.app_id)
            .where(
                App.id == app_id,
                App.tenant_id == tenant,
                App.mode.in_((AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)),
                App.status == AppStatus.NORMAL,
                Dataset.tenant_id == tenant,
                Dataset.provider == "vendor",
                Dataset.id.in_(dataset_ids),
            )
        )
        if set(bound) != dataset_ids:
            raise MissingPublicationError("Knowledge binding unavailable")

    def _check_search(self, session: Session, tenant: str, app_id: str, graph: str) -> tuple[KnowledgeSearch, bytes]:
        """Require every published dataset to remain internal, tenant-owned and bound to the application."""
        if not self._allow_knowledge:
            raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        spec, dsl = knowledge_graph(graph)
        self._verify_datasets(session, tenant, app_id, {str(uid) for uid in spec.dataset_ids})
        return spec, dsl

    def _check_knowledge_node(
        self, session: Session, tenant: str, app_id: str, graph: str, node_id: str
    ) -> KnowledgeSearch:
        if not self._allow_knowledge:
            raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        spec = knowledge_node_spec(graph, node_id)
        self._verify_datasets(session, tenant, app_id, {str(uid) for uid in spec.dataset_ids})
        return spec

    def verify_dataset_binding(self, run: Run, dataset_id: str) -> None:
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            if not self._allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
            self._verify_datasets(session, row.tenant_id, row.app_id, {dataset_id})

    def _publication_data(self, session: Session, workflow: Workflow, inputs: str | None = None) -> Publication:
        """Project an owned publication under the same policy at fetch and admission."""
        llm_env_vars = parse_llm_env_vars(workflow._environment_variables)
        nodes = [
            n
            for n in json.loads(workflow.graph).get("nodes", [])
            if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        ]
        hi_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT]
        if workflow.type == WorkflowType.RAG_PIPELINE:
            if hi_nodes:
                raise UnsupportedWorkflowError("Pipeline runs cannot pause")
            if any(
                n["data"].get("type") == BuiltinNodeTypes.TOOL
                and n["data"].get("provider_type") == ToolProviderKind.WORKFLOW
                for n in nodes
            ):
                return load_publication(session, workflow, policy=self._policy)
            return Publication(
                published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars, pipeline=True), {}
            )
        if hi_nodes:
            if (
                not self._create_approval
                or workflow.type not in (WorkflowType.WORKFLOW, WorkflowType.CHAT)
                or workflow.resolved_kind != WorkflowKind.STANDARD
                or not is_standalone_pausable_graph(
                    workflow.graph,
                    env_vars_json=workflow._environment_variables or "",
                    allow_human_input=True,
                )
            ):
                raise UnsupportedWorkflowError("Human input unsupported for standalone publication")
            if workflow.version != Workflow.VERSION_DRAFT:
                try:
                    if not json.loads(inputs or "{}"):
                        return approval_graph(workflow.graph)[0]
                except UnsupportedWorkflowError:
                    pass
            for hi in hi_nodes:
                human_input_node_data(workflow.graph, str(hi["id"]))
        if any(n.get("data", {}).get("type") == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE for n in nodes):
            if not self._allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
        kr_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL]
        if kr_nodes:
            if not self._allow_knowledge:
                raise UnsupportedWorkflowError("Knowledge retrieval disabled")
            if len(nodes) == 3 and len(kr_nodes) == 1 and workflow.type == WorkflowType.WORKFLOW:
                try:
                    if workflow.resolved_kind != WorkflowKind.STANDARD or json.loads(
                        workflow._environment_variables or "{}"
                    ):
                        raise UnsupportedWorkflowError("Knowledge environment unsupported")
                    spec, dsl = self._check_search(session, workflow.tenant_id, workflow.app_id, workflow.graph)
                    if inputs is not None:
                        spec.query(inputs)
                    return Publication(dsl, {})
                except UnsupportedWorkflowError:
                    pass
            for kr in kr_nodes:
                self._check_knowledge_node(session, workflow.tenant_id, workflow.app_id, workflow.graph, str(kr["id"]))
        tool_nodes = [n for n in nodes if n.get("data", {}).get("type") == BuiltinNodeTypes.TOOL]
        if tool_nodes:
            if any(n.get("data", {}).get("provider_type") == ToolProviderKind.WORKFLOW for n in tool_nodes):
                return load_publication(session, workflow, policy=self._policy)
            if not self._allow_tools:
                return load_publication(session, workflow, policy=self._policy)
            return Publication(published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars), {})
        return Publication(published_dsl(workflow.graph, policy=self._policy, llm_env_vars=llm_env_vars), {})

    def _scheduling_graph(self, session: Session, run: Run) -> Publication:
        """Require the original enabled owner and a self-contained root graph, even after republishing."""
        row = session.execute(
            select(
                Workflow,
                WorkflowRun.graph,
                WorkflowRun.created_by_role,
                WorkflowRun.version,
                WorkflowRun.triggered_from,
                App.enable_api,
                App.enable_site,
            )
            .select_from(Workflow)
            .join(App, App.id == Workflow.app_id)
            .join(WorkflowRun, WorkflowRun.workflow_id == Workflow.id)
            .where(
                *self._owner(run),
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowRun.version == Workflow.version,
                WorkflowRun.type == Workflow.type,
                Workflow.tenant_id == WorkflowRun.tenant_id,
                Workflow.app_id == WorkflowRun.app_id,
                or_(
                    Workflow.version != Workflow.VERSION_DRAFT,
                    WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING,
                ),
                or_(
                    (Workflow.type == WorkflowType.WORKFLOW) & (App.mode == AppMode.WORKFLOW),
                    (Workflow.type == WorkflowType.CHAT) & (App.mode == AppMode.ADVANCED_CHAT),
                ),
                App.tenant_id == WorkflowRun.tenant_id,
                App.status == AppStatus.NORMAL,
            )
        ).one_or_none()
        if row is None:
            raise MissingPublicationError("Scheduling run unavailable")
        workflow, graph, created_by_role, version, triggered_from, enable_api, enable_site = row
        actor = _require_run_actor(
            session,
            run.revision,
            run.end_user_id,
            internal_source=run.internal_source,
            created_by_role=created_by_role,
            version=version,
            triggered_from=triggered_from,
        )
        if isinstance(actor, EndUser):
            if actor.type == EndUserType.SERVICE_API and not enable_api:
                raise MissingPublicationError("Scheduling run unavailable")
            if actor.type == EndUserType.BROWSER and not enable_site:
                raise MissingPublicationError("Scheduling run unavailable")
        if not graph or graph != workflow.graph:
            raise RunConflictError("Published graph changed")
        if workflow.resolved_kind != WorkflowKind.STANDARD:
            raise UnsupportedWorkflowError("Unsupported scheduling context")
        nodes = [
            n
            for n in json.loads(graph).get("nodes", [])
            if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
        ]
        if any(
            n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT
            or n.get("data", {}).get("agent_node_kind") == "external_a2a"
            for n in nodes
        ):
            return self._publication_data(session, workflow)
        if workflow.version == Workflow.VERSION_DRAFT or json.loads(workflow._environment_variables or "{}"):
            raise UnsupportedWorkflowError("Unsupported scheduling context")
        if workflow.type == WorkflowType.CHAT:
            raise UnsupportedWorkflowError("Chatflow requires an approval checkpoint")
        dsl = published_dsl(graph, policy=self._policy)
        if len(dsl) > 1 << 20 or any(
            n["data"]["type"] == BuiltinNodeTypes.LLM for n in json.loads(dsl)["graph"]["nodes"]
        ):
            raise UnsupportedWorkflowError("Unsupported scheduling graph")
        return Publication(dsl, {})

    def _remove_unreferenced(self, key: str) -> None:
        """After replacement or an ambiguous commit, delete only objects proven to be unreferenced."""
        try:
            with self._sessions() as session:
                referenced = session.scalar(select(WorkflowPause.id).where(WorkflowPause.state_object_key == key))
            if not referenced:
                storage.delete(key)
        except Exception:
            logging.getLogger(__name__).exception("Could not clean standalone pause storage")

    def _expire_orphaned_form(self, run: Run, form_id: str, execution_id: str) -> None:
        """Mark an uncommitted pause's WAITING HITL v2 form as EXPIRED so it cannot be submitted."""
        if not execution_id:
            return
        try:
            with self._sessions.begin() as session:
                session.execute(
                    update(HumanInputV2Form)
                    .where(
                        HumanInputV2Form.node_execution_id == execution_id,
                        *([HumanInputV2Form.id == form_id] if form_id else []),
                        ~select(WorkflowPause.id)
                        .where(WorkflowPause.workflow_run_id == run.run_id, WorkflowPause.resumed_at.is_(None))
                        .exists(),
                        HumanInputV2Form.tenant_id == run.revision.tenant_id,
                        HumanInputV2Form.app_id == run.revision.app_id,
                        HumanInputV2Form.workflow_run_id == run.run_id,
                        HumanInputV2Form.status == HumanInputFormStatus.WAITING,
                    )
                    .values(status=HumanInputFormStatus.EXPIRED)
                )
        except Exception:
            logging.getLogger(__name__).exception("Could not expire orphaned approval form")

    def pause(
        self,
        run: Run,
        checkpoint: bytes,
        last_seq: int,
        node_id: str,
        *,
        paused_node_ids: Sequence[str] = (),
        trigger_delivery_id: str = "",
        partial_answer: str = "",
        response_stream_filter_state: str = "",
    ) -> tuple[str, str]:
        """Validate the running owner before delivery. Only a committed pause enables submission or claim.

        Storage and form creation precede the atomic transition; a failed transition leaves no claimable snapshot.
        External dispatch requires a persisted caller, committed together with its owning checkpoint.
        """
        target_nids = list(dict.fromkeys([*(paused_node_ids or ()), *([node_id] if node_id else ())]))
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            message = _chat_message(session, run) if row.type == WorkflowType.CHAT else None
            state = _encode_pause(
                run,
                checkpoint,
                last_seq,
                created_by_role=row.created_by_role,
                message=message,
                allow_containers=bool(target_nids),
                is_draft=row.version == Workflow.VERSION_DRAFT,
            )
            if message is not None:
                state.serialized_response_stream_filter_state = response_stream_filter_state or None
            self._scheduling_graph(session, run)
            has_form = any(
                isinstance(n, dict)
                and n.get("type") != CUSTOM_NOTE_NODE_TYPE
                and n.get("data", {}).get("type") == BuiltinNodeTypes.HUMAN_INPUT
                for n in json.loads(row.graph).get("nodes", [])
            )
            snapshot = RuntimeState.from_snapshot(state.serialized_graph_runtime_state)
            external = _external_waits(snapshot)
            external_titles: dict[str, str] = {}
            if external:
                external_titles = {
                    n["id"]: n["data"].get("title") or n["id"]
                    for n in json.loads(row.graph)["nodes"]
                    if n.get("data", {}).get("agent_node_kind") == "external_a2a"
                }
                if len(target_nids) + len(external) != len(snapshot.graph_execution.pause_reasons) or any(
                    reason.node_id not in external_titles for reason in external
                ):
                    raise UnsupportedWorkflowError("Invalid external wait")
                external_waits_ready(
                    session,
                    external,
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    run_id=run.run_id,
                    user_id=run.end_user_id,
                )
            elif has_form != bool(target_nids):
                raise UnsupportedWorkflowError("Mismatched pause type")
            created = session.scalar(select(WorkflowRun.created_at).where(*self._owner(run)))
            is_trigger_run = bool(trigger_delivery_id) or row.triggered_from in _TRIGGER_RUN_SOURCES
        pause_id = str(uuid4())
        key: str | None = None
        created_forms: list[tuple[str, str, str, Any]] = []
        paused_nodes: list[NodeRow] = []
        previous_key = None
        try:
            if target_nids:
                if not self._create_approval or not created or len(target_nids) > 32:
                    raise UnsupportedWorkflowError("Invalid approval pause")
                base_idx = max(1, snapshot.node_run_steps - len(target_nids) + 1)
                for offset, nid in enumerate(target_nids):
                    if len(target_nids) == 1:
                        try:
                            _, expected, definition = approval_graph(row.graph)
                            if nid != expected or last_seq != 5:
                                raise UnsupportedWorkflowError("Invalid approval pause")
                        except UnsupportedWorkflowError:
                            definition = human_input_node_data(row.graph, nid)
                    else:
                        definition = human_input_node_data(row.graph, nid)
                    exec_id = approval_execution(snapshot, nid)
                    fid = self._create_approval(run, created, exec_id, definition, snapshot.variable_pool)
                    created_forms.append((fid, exec_id, nid, definition))
                    if message is not None:
                        paused_nodes.append(
                            NodeRow(
                                id=exec_id,
                                node_execution_id=exec_id,
                                node_id=nid,
                                tenant_id=run.revision.tenant_id,
                                app_id=run.revision.app_id,
                                workflow_id=run.revision.revision_id,
                                workflow_run_id=run.run_id,
                                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                                index=base_idx + offset,
                                node_type=BuiltinNodeTypes.HUMAN_INPUT,
                                title=definition.title,
                                created_by=run.end_user_id,
                                created_by_role=row.created_by_role,
                                status=WorkflowNodeExecutionStatus.PAUSED,
                            )
                        )
                created_fids = [fid for fid, _, _, _ in created_forms]
                # Reconnect uses the same run-scoped v2 lookup as Celery. Never save a delivery token.
                snapshot.graph_execution.pause_reasons[:] = [
                    HitlRequired(  # pyrefly: ignore[deprecated]
                        session_id=default_session_binding.issue_session_id_for_form("2", fid),
                        node_id=nid,
                        node_title=defn.title,
                    )
                    for fid, _, nid, defn in created_forms
                ]
                snapshot.graph_execution.pause_reasons.extend(external)
                state = state.model_copy(
                    update={
                        "node_id": target_nids[0],
                        "form_id": created_fids[0],
                        "node_ids": target_nids,
                        "form_ids": created_fids,
                        "paused_node_index": snapshot.node_run_steps,
                        "serialized_graph_runtime_state": snapshot.dumps(),
                    }
                )
            data = state.dumps().encode()
            key = _checkpoint_key(pause_id, data)
            storage.save(key, data)
            with self._sessions.begin() as session:
                self._scheduling_graph(session, run)
                self._transition(
                    session,
                    run,
                    WorkflowExecutionStatus.RUNNING,
                    WorkflowExecutionStatus.PAUSED,
                    elapsed_time=max(0.0, (naive_utc_now() - created).total_seconds()) if created else None,
                )
                previous = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == run.run_id))
                if previous:
                    if not is_standalone_pause_key(previous.state_object_key) or previous.resumed_at is None:
                        raise RunConflictError("Previous pause remains active")
                    previous_key = previous.state_object_key
                    session.delete(previous)
                    session.flush()
                pause = WorkflowPause(
                    workflow_id=run.revision.revision_id, workflow_run_id=run.run_id, state_object_key=key
                )
                pause.id = pause_id
                session.add(pause)
                callers = (
                    {
                        caller.id: caller
                        for caller in session.scalars(
                            select(NodeRow).where(
                                NodeRow.tenant_id == run.revision.tenant_id,
                                NodeRow.workflow_run_id == run.run_id,
                                NodeRow.id.in_([wait.node_execution_id for wait in external]),
                            )
                        )
                    }
                    if external
                    else {}
                )
                for offset, wait in enumerate(external):
                    # Re-entry after another wait must retain the original caller and its dispatch fence.
                    caller = callers.get(wait.node_execution_id)
                    if caller is None:
                        session.add(
                            NodeRow(
                                id=wait.node_execution_id,
                                node_execution_id=wait.node_execution_id,
                                node_id=wait.node_id,
                                tenant_id=run.revision.tenant_id,
                                app_id=run.revision.app_id,
                                workflow_id=run.revision.revision_id,
                                workflow_run_id=run.run_id,
                                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                                index=max(1, snapshot.node_run_steps - len(external) - len(target_nids) + 1) + offset,
                                node_type=BuiltinNodeTypes.AGENT,
                                title=external_titles[wait.node_id],
                                created_by=run.end_user_id,
                                created_by_role=row.created_by_role,
                                status=WorkflowNodeExecutionStatus.PAUSED,
                            )
                        )
                    elif (
                        caller.app_id != run.revision.app_id
                        or caller.created_by != run.end_user_id
                        or caller.created_by_role != row.created_by_role
                        or caller.node_type != BuiltinNodeTypes.AGENT
                        or caller.workflow_id != run.revision.revision_id
                        or caller.node_id != wait.node_id
                        or caller.node_execution_id != wait.node_execution_id
                        or caller.status != WorkflowNodeExecutionStatus.PAUSED
                    ):
                        raise RunConflictError("Mismatched external execution")
                if message is not None:
                    turn = _chat_message(session, run)
                    if turn.id != message.id or (not external and (not created_forms or not paused_nodes)):
                        raise RunConflictError("Chat approval owner changed")
                    turn.answer = partial_answer
                    turn.status = MessageStatus.PAUSED
                    turn.updated_at = naive_utc_now()
                    for fid, _, _, _ in created_forms:
                        session.add(HumanInputContent.new(workflow_run_id=run.run_id, message_id=turn.id, form_id=fid))
                    # History resolves v2 grants through the node row's primary key.
                    session.add_all(paused_nodes)
                if is_trigger_run:
                    log_filter = (
                        WorkflowTriggerLog.id == trigger_delivery_id
                        if trigger_delivery_id
                        else WorkflowTriggerLog.workflow_run_id == run.run_id
                    )
                    session.execute(
                        update(WorkflowTriggerLog)
                        .where(
                            log_filter,
                            WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                            WorkflowTriggerLog.app_id == run.revision.app_id,
                            WorkflowTriggerLog.status == WorkflowTriggerStatus.RUNNING,
                        )
                        .values(status=WorkflowTriggerStatus.PAUSED, workflow_run_id=run.run_id)
                    )
        except Exception:
            if key is not None:
                self._remove_unreferenced(key)
            for fid, exec_id, _, _ in created_forms:
                self._expire_orphaned_form(run, fid, exec_id)
            raise
        if previous_key:
            self._remove_unreferenced(previous_key)
        if created_forms:
            if len(self._pause_forms) >= 4096:
                self._pause_forms.pop(next(iter(self._pause_forms)), None)
            self._pause_forms[pause_id] = tuple(fid for fid, _, _, _ in created_forms)
        return pause_id, state.form_id

    def _transition(
        self,
        session: Session,
        run: Run,
        expected: WorkflowExecutionStatus,
        target: WorkflowExecutionStatus,
        *,
        successor: Run | None = None,
        elapsed_time: float | None = None,
    ) -> None:
        """Compare status, task and stop intent in the write itself. A losing transaction cannot update the pause."""
        changed = session.execute(
            update(WorkflowRun)
            .where(*self._owner(run), WorkflowRun.status == expected, WorkflowRun.stop_requested_at.is_(None))
            .values(
                status=target,
                elapsed_time=elapsed_time if elapsed_time is not None else WorkflowRun.elapsed_time,
                task_id=(successor or run).task_id,
                finished_at=naive_utc_now() if target == WorkflowExecutionStatus.STOPPED else None,
            )
        )
        if not isinstance(changed, CursorResult) or changed.rowcount != 1:
            raise RunConflictError("Scheduling attempt no longer active")

    def _pending(self, session: Session, run: Run, pause_id: str) -> WorkflowPause:
        """Return only the exact unclaimed standalone pause for this attempt; never resolve a Celery object."""
        pause = session.scalar(
            select(WorkflowPause)
            .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
            .where(
                *self._owner(run),
                WorkflowRun.status == WorkflowExecutionStatus.PAUSED,
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowPause.id == pause_id,
                WorkflowPause.workflow_id == run.revision.revision_id,
                WorkflowPause.resumed_at.is_(None),
            )
        )
        if not pause or not is_standalone_pause_key(pause.state_object_key):
            raise MissingPublicationError("Scheduling pause unavailable")
        return pause

    def claim_pause(
        self,
        run: Run,
        pause_id: str,
        pause_type: str,
        owner: RunnerOwner | None = None,
        *,
        secret_handle_fn: SecretHandleFn | None = None,
    ) -> StandaloneResume:
        """Verify stored bytes before claiming. Only one caller can rotate the attempt and resume the old revision."""
        with self._sessions() as session:
            self._scheduling_graph(session, run)
            key = self._pending(session, run, pause_id).state_object_key
        data = storage.load(key)
        if key != _checkpoint_key(pause_id, data):
            raise RunConflictError("Corrupt scheduling checkpoint")
        state = StandaloneCheckpoint.model_validate_json(data)
        nids = list(state.node_ids) if state.node_ids else ([state.node_id] if state.node_id else [])
        fids = list(state.form_ids) if state.form_ids else ([state.form_id] if state.form_id else [])
        if len(nids) != len(fids):
            raise RunConflictError("Corrupt approval checkpoint")
        if pause_type != (PauseType.HITL_REQUIRED if nids else PauseType.SCHEDULED_PAUSE):
            raise UnsupportedWorkflowError("Mismatched pause type")
        approvals_list: list[ApprovalOutcome] = []
        successor = replace(run, attempt_id=str(uuid4()))
        with self._sessions.begin() as session:
            publication = self._scheduling_graph(session, run)
            pause = self._pending(session, run, pause_id)
            if pause.state_object_key != key:
                raise RunConflictError("Scheduling checkpoint replaced")
            snap = RuntimeState.from_snapshot(state.serialized_graph_runtime_state)
            if not external_waits_ready(
                session,
                _external_waits(snap),
                tenant_id=run.revision.tenant_id,
                app_id=run.revision.app_id,
                run_id=run.run_id,
                user_id=run.end_user_id,
            ):
                raise RunConflictError("External invocation still pending")
            if nids:
                for nid, fid in zip(nids, fids, strict=True):
                    exec_id = approval_execution(snap, nid)
                    approvals_list.append(settled_approval(session, run, nid, exec_id, fid))
            workflow = session.get(Workflow, run.revision.revision_id)
            env_payload: dict[str, JsonValue] = {}
            if workflow is not None and workflow._environment_variables:
                for variable in load_environment_variables(
                    tenant_id=run.revision.tenant_id,
                    serialized_variables=workflow._environment_variables,
                    decrypt_token=None if secret_handle_fn is not None else _reject_secret,
                ):
                    if isinstance(variable, LLMEnvironmentVariable):
                        continue
                    if isinstance(variable, SecretVariable):
                        if secret_handle_fn is None:
                            raise UnsupportedWorkflowError("Secret variables require opaque handle issuance")
                        env_payload[variable.name] = secret_handle_fn(variable.name)
                    else:
                        env_payload[variable.name] = variable.value
            environment = json.dumps(env_payload, allow_nan=False).encode()
            self._transition(
                session, run, WorkflowExecutionStatus.PAUSED, WorkflowExecutionStatus.RUNNING, successor=successor
            )
            pause.resumed_at = naive_utc_now()
            session.execute(
                update(WorkflowTriggerLog)
                .where(
                    WorkflowTriggerLog.workflow_run_id == run.run_id,
                    WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                    WorkflowTriggerLog.app_id == run.revision.app_id,
                    WorkflowTriggerLog.status == WorkflowTriggerStatus.PAUSED,
                )
                .values(status=WorkflowTriggerStatus.RUNNING)
            )
            self._upsert_route(session, successor, owner)
            entity = state.get_generate_entity()
            turn = None
            if isinstance(entity, AdvancedChatAppGenerateEntity):
                turn = _chat_message(session, run)
                if turn.conversation_id != entity.conversation_id:
                    raise RunConflictError("Chat approval conversation changed")
                turn.status = MessageStatus.NORMAL
            approval = approvals_list[0] if approvals_list else None
            return StandaloneResume(
                successor,
                state.serialized_graph_runtime_state.encode(),
                state.last_seq,
                publication,
                approval,
                approvals=tuple(approvals_list),
                conversation_id=turn.conversation_id if turn else "",
                message_id=turn.id if turn else "",
                previous_answer=turn.answer if turn else "",
                response_stream_filter_state=state.serialized_response_stream_filter_state or "",
                environment=environment,
            )

    def cancel_pause(self, run: Run, pause_id: str) -> None:
        """Stop a pending standalone pause once. Retain the consumed snapshot for normal pruning."""
        with self._sessions.begin() as session:
            meta = session.execute(
                select(
                    WorkflowRun.created_by_role, WorkflowRun.version, WorkflowRun.triggered_from, WorkflowRun.status
                ).where(*self._owner(run))
            ).one_or_none()
            if meta is None:
                raise MissingPublicationError("Scheduling pause unavailable")
            # The API may have already committed the owner-scoped stop and pruned its pause.
            if meta.status == WorkflowExecutionStatus.STOPPED:
                return
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=meta.created_by_role,
                version=meta.version,
                triggered_from=meta.triggered_from,
            )
            pause = self._pending(session, run, pause_id)
            self._transition(session, run, WorkflowExecutionStatus.PAUSED, WorkflowExecutionStatus.STOPPED)
            pause.resumed_at = naive_utc_now()

    def active_search(self, run: Run, node_id: str = "") -> tuple[KnowledgeSearch, str | None]:
        """An active standalone root may search only against still-bound datasets."""
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            if node_id:
                spec = self._check_knowledge_node(session, row.tenant_id, row.app_id, row.graph, node_id)
                return spec, spec.query(row.inputs) if spec.strict_start_query else None
            spec, _ = self._check_search(session, row.tenant_id, row.app_id, row.graph)
            return spec, spec.query(row.inputs)

    def _active_snapshot(self, session: Session, run: Run):
        """Read the actor-owned running publication/draft and its saved inputs; fail on stop or missing snapshot."""
        row = session.execute(
            select(
                WorkflowRun.graph,
                WorkflowRun.inputs,
                WorkflowRun.type,
                WorkflowRun.app_id,
                WorkflowRun.tenant_id,
                WorkflowRun.version,
                WorkflowRun.triggered_from,
                WorkflowRun.created_by_role,
            ).where(
                *self._owner(run),
                WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                WorkflowRun.stop_requested_at.is_(None),
                WorkflowRun.type.in_((WorkflowType.WORKFLOW, WorkflowType.CHAT, WorkflowType.RAG_PIPELINE)),
            )
        ).one_or_none()
        if not row or not row.graph or not row.inputs:
            raise MissingPublicationError("Active run unavailable")
        _require_run_actor(
            session,
            run.revision,
            run.end_user_id,
            internal_source=run.internal_source,
            created_by_role=row.created_by_role,
            version=row.version,
            triggered_from=row.triggered_from,
        )
        return row

    def active_tool(self, run: Run, path: tuple[str, ...], node_id: str = "") -> tuple[TextTool, dict[str, str] | None]:
        """Recheck actor and running task before resolving tool metadata from its immutable snapshot."""
        with self._sessions() as session:
            row = self._active_snapshot(session, run)
            graph, app_id, inputs = row.graph, row.app_id, row.inputs
            if path:
                if not (self._allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Workflow Tool unavailable")
                try:
                    graph, app_id, inputs = resolve_text_inputs(session, run.revision, graph, inputs, path)
                except MissingPublicationError:
                    if not node_id:
                        raise
                    child_graph = resolve_tool_graph(session, run.revision, graph, path)
                    return tool_node_spec(child_graph, node_id, app_id), None
                if node_id:
                    try:
                        spec, _ = text_tool(graph, self._read_only_tools, app_id)
                        return spec, spec.arguments(inputs)
                    except (UnsupportedWorkflowError, ValueError):
                        return tool_node_spec(graph, node_id, app_id), None
            elif self._allow_tools and node_id:
                return tool_node_spec(graph, node_id, app_id), None
            spec, _ = text_tool(graph, self._read_only_tools, app_id)
            return spec, spec.arguments(inputs)

    @staticmethod
    def _collect_input_file_ids(graph: str, inputs: str) -> set[str]:
        """Collect local upload_file_ids from declared Start file/file-list inputs and sys.files."""
        parsed = json.loads(inputs or "{}")
        if not isinstance(parsed, dict):
            return set()
        file_ids: set[str] = set()
        start_file_vars: set[str] = set()
        for node in json.loads(graph).get("nodes", []):
            if isinstance(node, dict) and node.get("data", {}).get("type") == "start":
                for var in node["data"].get("variables", []):
                    if isinstance(var, dict) and var.get("type") in FILE_START_VARIABLE_TYPES:
                        name = var.get("variable")
                        if isinstance(name, str):
                            start_file_vars.add(name)

        def _extract_id(item: object) -> None:
            if not isinstance(item, dict):
                return
            if item.get("transfer_method") == "local_file":
                fid = item.get("upload_file_id") or resolve_local_file_record_id(item)
                if isinstance(fid, str) and fid:
                    file_ids.add(fid)

        for key in (*start_file_vars, "sys.files"):
            val = parsed.get(key)
            if isinstance(val, dict):
                _extract_id(val)
            elif isinstance(val, list):
                for entry in val:
                    _extract_id(entry)
        return file_ids

    @staticmethod
    def _sign_upload_file_url(upload_file_id: str) -> str:
        timestamp = str(int(time.time()))
        nonce = os.urandom(16).hex()
        payload = f"file-preview|{upload_file_id}|{timestamp}|{nonce}"
        secret = (dify_config.SECRET_KEY or "").encode()
        sign = base64.urlsafe_b64encode(hmac.new(secret, payload.encode(), hashlib.sha256).digest()).decode()
        query = urllib.parse.urlencode({"timestamp": timestamp, "nonce": nonce, "sign": sign})
        base = (dify_config.FILES_URL or "").rstrip("/")
        return f"{base}/files/{upload_file_id}/file-preview?{query}"

    @classmethod
    def _walk_file_dicts(cls, raw: object) -> Iterator[dict[str, Any]]:
        if isinstance(raw, dict):
            if raw.get("transfer_method") in {"local_file", "remote_url", "tool_file"}:
                yield raw
                return
            for val in raw.values():
                yield from cls._walk_file_dicts(val)
        elif isinstance(raw, list):
            for item in raw:
                yield from cls._walk_file_dicts(item)

    @classmethod
    def _collect_all_local_file_ids(cls, raw_json: str) -> set[str]:
        try:
            parsed = json.loads(raw_json or "{}")
        except (TypeError, ValueError):
            return set()
        ids: set[str] = set()
        for item in cls._walk_file_dicts(parsed):
            if item.get("transfer_method") == "local_file":
                fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
                if isinstance(fid, str) and fid:
                    ids.add(fid)
        return ids

    @classmethod
    def _collect_all_remote_urls(cls, raw_json: str) -> set[str]:
        try:
            parsed = json.loads(raw_json or "{}")
        except (TypeError, ValueError):
            return set()
        urls: set[str] = set()
        for item in cls._walk_file_dicts(parsed):
            if item.get("transfer_method") == "remote_url":
                u = item.get("url") or item.get("remote_url")
                if isinstance(u, str) and u.startswith(("http://", "https://")):
                    urls.add(u)
        return urls

    def _run_uploads(
        self,
        session: Session,
        run: Run,
        ids: set[str],
        *,
        created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
        sign_urls: bool = False,
    ) -> list[Upload]:
        """Return bounded, tenant- and actor-owned uploads of any allowed format."""
        if not ids:
            return []
        if not self._allow_uploads or len(ids) > 32:
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        stmt = select(UploadFile).where(
            UploadFile.tenant_id == run.revision.tenant_id,
            UploadFile.id.in_(ids),
            UploadFile.size.between(0, 32 << 20),
        )
        if created_by_role == CreatorUserRole.END_USER:
            owner_clauses = [
                (UploadFile.created_by_role == CreatorUserRole.END_USER) & (UploadFile.created_by == run.end_user_id)
            ]
            if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED:
                linked_acc = session.scalar(
                    select(EndUser.account_id).where(
                        EndUser.id == run.end_user_id,
                        EndUser.tenant_id == run.revision.tenant_id,
                    )
                )
                if linked_acc is not None:
                    sibling_eu_ids = select(EndUser.id).where(
                        EndUser.tenant_id == run.revision.tenant_id,
                        EndUser.account_id == linked_acc,
                    )
                    owner_clauses.extend(
                        [
                            (UploadFile.created_by_role == CreatorUserRole.END_USER)
                            & UploadFile.created_by.in_(sibling_eu_ids),
                            (UploadFile.created_by_role == CreatorUserRole.ACCOUNT)
                            & (UploadFile.created_by == linked_acc),
                        ]
                    )
            stmt = stmt.where(or_(*owner_clauses))
        rows = session.scalars(stmt)
        uploads = [
            Upload(
                f.id,
                f.key,
                f.size,
                f.name or "",
                f.mime_type or "",
                f.extension or "",
                signed_url=self._sign_upload_file_url(f.id) if sign_urls else "",
                transfer_method="local_file" if sign_urls else "",
            )
            for f in rows
        ]
        if len(uploads) != len(ids):
            raise MissingPublicationError("Upload unavailable")
        return uploads

    def _text_uploads(
        self,
        session: Session,
        run: Run,
        ids: set[str],
        *,
        created_by_role: CreatorUserRole = CreatorUserRole.END_USER,
    ) -> list[Upload]:
        """Return bounded, tenant- and actor-owned text uploads or reject the entire set."""
        if not ids:
            return []
        if not self._allow_uploads or not (self._allow_tools or self._policy.allow_workflow_tools) or len(ids) > 32:
            raise UnsupportedWorkflowError("Standalone uploads unavailable")
        rows = session.scalars(
            select(UploadFile).where(
                UploadFile.tenant_id == run.revision.tenant_id,
                UploadFile.created_by_role == created_by_role,
                UploadFile.created_by == run.end_user_id,
                UploadFile.id.in_(ids),
                UploadFile.mime_type == "text/plain",
                UploadFile.extension == "txt",
                UploadFile.size.between(0, MAX_TEXT_BYTES),
            )
        )
        uploads = [Upload(f.id, f.key, f.size) for f in rows]
        if len(uploads) != len(ids):
            raise MissingPublicationError("Upload unavailable")
        return uploads

    def extractor_file(self, run: Run, path: tuple[str, ...], node_id: str, file_id: str) -> Upload:
        """Recheck live standalone ownership and exact variable forwarding before opening storage."""
        with self._sessions() as session:
            record = session.scalar(
                select(WorkflowRun).where(
                    *self._owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not record or not record.graph or not record.inputs or not self._allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=record.created_by_role,
                version=record.version,
                triggered_from=record.triggered_from,
            )
            if path:
                if not (self._allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Upload unavailable")
                if extractor_upload(session, run.revision, record.graph, record.inputs, path, node_id) != file_id:
                    raise MissingPublicationError("Upload unavailable")
                return self._text_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]
            # Direct root graph access (document-extractor, http-request, llm vision):
            nodes = {
                n.get("id"): n.get("data", {}) for n in json.loads(record.graph).get("nodes", []) if isinstance(n, dict)
            }
            node_data = nodes.get(node_id)
            if not isinstance(node_data, dict) or node_data.get("type") not in {
                BuiltinNodeTypes.DOCUMENT_EXTRACTOR,
                BuiltinNodeTypes.HTTP_REQUEST,
                BuiltinNodeTypes.LLM,
                BuiltinNodeTypes.QUESTION_CLASSIFIER,
                BuiltinNodeTypes.PARAMETER_EXTRACTOR,
            }:
                raise MissingPublicationError("Upload node unavailable")
            allowed_ids = self._collect_input_file_ids(record.graph, record.inputs) | self._collect_all_local_file_ids(
                record.inputs
            )
            if file_id not in allowed_ids:
                raise MissingPublicationError("Upload unavailable")
            return self._run_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]

    def runtime_file(
        self,
        run: Run,
        file_id: str,
        transfer_method: str = "local_file",
        remote_url: str = "",
    ) -> Upload:
        """Authorize a local_file, tool_file, or admitted remote_url for an active run's file runtime."""
        with self._sessions() as session:
            record = session.scalar(
                select(WorkflowRun).where(
                    *self._owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not record or not record.graph or not record.inputs or not self._allow_uploads:
                raise MissingPublicationError("Upload unavailable")
            _require_run_actor(
                session,
                run.revision,
                run.end_user_id,
                internal_source=run.internal_source,
                created_by_role=record.created_by_role,
                version=record.version,
                triggered_from=record.triggered_from,
            )
            if transfer_method == "remote_url":
                if not remote_url.startswith(("http://", "https://")):
                    raise MissingPublicationError("Remote file unavailable")
                allowed_urls = self._collect_all_remote_urls(record.inputs)
                if remote_url not in allowed_urls and record.version == Workflow.VERSION_DRAFT:
                    for dv in session.scalars(
                        select(WorkflowDraftVariable).where(
                            WorkflowDraftVariable.app_id == record.app_id,
                            WorkflowDraftVariable.user_id == run.end_user_id,
                        )
                    ).all():
                        allowed_urls |= self._collect_all_remote_urls(
                            json.dumps(dv.get_value(session=session).to_object())
                        )
                if remote_url not in allowed_urls:
                    raise MissingPublicationError("Remote file unavailable")
                return Upload(file_id="", key="", size=-1, transfer_method="remote_url", remote_url=remote_url)

            if transfer_method == "tool_file":
                tf_stmt = select(ToolFile).where(
                    ToolFile.id == file_id,
                    ToolFile.tenant_id == record.tenant_id,
                    ToolFile.agent_run_id.is_(None),
                )
                if record.created_by_role == CreatorUserRole.END_USER:
                    tf_stmt = tf_stmt.where(ToolFile.user_id == run.end_user_id)
                tf = session.scalar(tf_stmt)
                if tf is None:
                    raise MissingPublicationError("Tool file unavailable")
                tf_size = int(tf.size) if tf.size is not None and 0 <= tf.size <= 32 << 20 else -1
                if tf.size is not None and tf.size > 32 << 20:
                    raise UnsupportedWorkflowError("Tool file too large")
                return Upload(
                    tf.id,
                    tf.file_key,
                    tf_size,
                    tf.name or "",
                    tf.mimetype or "",
                    "",
                    transfer_method="tool_file",
                )

            if transfer_method != "local_file":
                raise MissingPublicationError("Upload unavailable")
            allowed_local = self._collect_input_file_ids(
                record.graph, record.inputs
            ) | self._collect_all_local_file_ids(record.inputs)
            if file_id not in allowed_local and record.version == Workflow.VERSION_DRAFT:
                for dv in session.scalars(
                    select(WorkflowDraftVariable).where(
                        WorkflowDraftVariable.app_id == record.app_id,
                        WorkflowDraftVariable.user_id == run.end_user_id,
                    )
                ).all():
                    allowed_local |= self._collect_all_local_file_ids(
                        json.dumps(dv.get_value(session=session).to_object())
                    )
            if file_id in allowed_local:
                return self._run_uploads(session, run, {file_id}, created_by_role=record.created_by_role)[0]
            # Check authorized retriever segment image attachment in the run's tenant.
            bound_uf = session.scalar(
                select(UploadFile)
                .join(SegmentAttachmentBinding, SegmentAttachmentBinding.attachment_id == UploadFile.id)
                .where(
                    UploadFile.id == file_id,
                    UploadFile.tenant_id == record.tenant_id,
                    UploadFile.size.between(0, 32 << 20),
                )
            )
            if bound_uf is not None:
                return Upload(
                    bound_uf.id,
                    bound_uf.key,
                    bound_uf.size,
                    bound_uf.name or "",
                    bound_uf.mime_type or "",
                    bound_uf.extension or "",
                    transfer_method="local_file",
                )
            raise MissingPublicationError("Upload unavailable")

    def publication(
        self, revision: Revision, *, evaluation_account_id: str = "", internal_source: str = ""
    ) -> Publication:
        """Return a scoped cacheable graph (published, trigger-pinned, or Studio draft) with validated children."""
        with self._sessions() as session:
            if internal_source == "free-node":
                from repositories.preview_runtime import free_graph

                return Publication(published_dsl(free_graph(revision), policy=self._policy), {})
            if internal_source == "preview":
                return self._publication_data(session, _draft_publication(session, revision, lock=False))
            if internal_source:
                workflow = _internal_publication(session, revision, internal_source, lock=False)
                return self._publication_data(session, workflow)
            if evaluation_account_id:
                workflow = _evaluation_publication(session, revision, evaluation_account_id, lock=False)
                return self._publication_data(session, workflow)
            try:
                workflow = _publication(session, revision, lock=False)
            except MissingPublicationError:
                try:
                    workflow = _trigger_publication(session, revision, lock=False)
                except MissingPublicationError:
                    workflow = _draft_publication(session, revision, lock=False)
            return self._publication_data(session, workflow)

    def save_nodes(self, run: Run, nodes: list[NodeResult]) -> None:
        """Serialize batches against FinishRun. Repeated identical results are safe; conflicts roll back the batch."""
        from services.workflow.inspector_events import publish_node_changed

        changed = []
        with self._sessions.begin() as session:
            record = session.scalar(select(WorkflowRun).where(*self._owner(run)).with_for_update())
            if not record or not record.graph or record.status != WorkflowExecutionStatus.RUNNING:
                raise MissingPublicationError("Active run unavailable")
            is_single_step_run = False
            try:
                is_single_step_run = bool(json.loads(record.inputs or "{}").get("__single_container_run__"))
            except (TypeError, ValueError):
                is_single_step_run = False
            parents = {n.parent_execution_id for n in nodes if n.parent_execution_id}
            if parents and not (self._allow_tools or self._policy.allow_workflow_tools):
                raise UnsupportedWorkflowError("Workflow Tool persistence disabled")
            sources = (
                workflow_sources_for_root(
                    session,
                    record.tenant_id,
                    record.workflow_id,
                    record.graph,
                    policy=self._policy,
                )
                if parents
                else {}
            )
            graphs = {
                source.id: {n["id"]: n["data"] for n in json.loads(source.graph)["nodes"]}
                for source in sources.values()
            }
            graphs[record.workflow_id] = {n["id"]: n["data"] for n in json.loads(record.graph)["nodes"]}
            rows = session.scalars(
                select(NodeRow).where(
                    NodeRow.workflow_run_id == run.run_id,
                    NodeRow.tenant_id == record.tenant_id,
                    or_(
                        NodeRow.index.in_([n.index for n in nodes]),
                        NodeRow.node_execution_id.in_(parents | {n.execution_id for n in nodes}),
                        NodeRow.triggered_from_node_execution_id.in_(parents),
                    ),
                )
            )
            paused: dict[str, NodeRow] = {}
            existing: dict[str, NodeResult] = {}
            for row in rows:
                if row.status == WorkflowNodeExecutionStatus.PAUSED:
                    paused[row.id] = row
                else:
                    entry = _node_result(row)
                    existing[entry.execution_id] = entry
            indices = {entry.index for entry in existing.values()}
            invocations = {
                entry.parent_execution_id: entry.workflow_tool_invocation_id
                for entry in existing.values()
                if entry.parent_execution_id
            }
            for item in sorted(nodes, key=lambda n: n.index):
                app_id, workflow_id = record.app_id, record.workflow_id
                caller_id = process_data = None
                if item.parent_execution_id:
                    parent = existing.get(item.parent_execution_id)
                    if not parent or parent.index >= item.index:
                        raise MissingPublicationError("Invalid parent execution")
                    caller_id = parent.source_workflow_id or record.workflow_id
                    tool = graphs.get(caller_id, {}).get(parent.node_id, {})
                    source = sources.get(tool.get("provider_id"))
                    if (
                        tool.get("type") != "tool"
                        or tool.get("provider_type") != ToolProviderKind.WORKFLOW
                        or not source
                        or source.id != item.source_workflow_id
                    ):
                        raise MissingPublicationError("Invalid child source")
                    if (
                        invocations.setdefault(parent.execution_id, item.workflow_tool_invocation_id)
                        != item.workflow_tool_invocation_id
                    ):
                        raise RunConflictError("Conflicting child invocation")
                    app_id, workflow_id = source.app_id, source.id
                    process_data = json.dumps(
                        {
                            WORKFLOW_TOOL_ROOT_APP_ID_KEY: record.app_id,
                            WORKFLOW_TOOL_INVOCATION_ID_KEY: item.workflow_tool_invocation_id,
                        }
                    )
                data = graphs[workflow_id].get(item.node_id)
                if not data:
                    raise MissingPublicationError("Unknown workflow node")
                if existing.get(item.execution_id) != item:
                    if item.index in indices or item.execution_id in existing:
                        raise RunConflictError("Conflicting node execution")
                    detail = item.detail or {}
                    node_inputs = (
                        json.dumps(detail["inputs"], ensure_ascii=False, allow_nan=False)
                        if "inputs" in detail
                        else None
                    )
                    node_outputs = (
                        json.dumps(detail["outputs"], ensure_ascii=False, allow_nan=False)
                        if "outputs" in detail
                        else None
                    )
                    node_process_data = process_data
                    if node_process_data is None and "process_data" in detail:
                        node_process_data = json.dumps(detail["process_data"], ensure_ascii=False, allow_nan=False)
                    node_metadata = (
                        json.dumps(detail["execution_metadata"], ensure_ascii=False, allow_nan=False)
                        if "execution_metadata" in detail
                        else None
                    )
                    raw_elapsed = detail.get("elapsed_time")
                    node_elapsed = float(raw_elapsed) if isinstance(raw_elapsed, (int, float)) else 0.0
                    raw_err = detail.get("error")
                    node_error = str(raw_err) if isinstance(raw_err, str) and raw_err else None
                    execution = paused.pop(item.execution_id, None)
                    if execution is not None:
                        if execution.node_id != item.node_id or caller_id:
                            raise RunConflictError("Mismatched approval execution")
                        execution.index = item.index
                    else:
                        execution = NodeRow(
                            tenant_id=record.tenant_id,
                            app_id=app_id,
                            workflow_id=workflow_id,
                            workflow_run_id=run.run_id,
                            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
                            if caller_id
                            else (
                                WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
                                if is_single_step_run
                                else WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN
                                if record.type == WorkflowType.RAG_PIPELINE
                                else WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN
                            ),
                            triggered_from_workflow_id=caller_id,
                            triggered_from_node_execution_id=item.parent_execution_id or None,
                            node_execution_id=item.execution_id,
                            node_id=item.node_id,
                            index=item.index,
                            node_type=data["type"],
                            title=data.get("title") or item.node_id,
                            created_by=record.created_by,
                            created_by_role=record.created_by_role,
                        )
                        session.add(execution)
                    execution.status = WorkflowNodeExecutionStatus(item.status)
                    execution.finished_at = naive_utc_now()
                    execution.inputs = node_inputs
                    execution.outputs = node_outputs
                    execution.process_data = node_process_data
                    execution.execution_metadata = node_metadata
                    execution.elapsed_time = node_elapsed
                    execution.error = node_error
                    existing[item.execution_id] = item
                    indices.add(item.index)
                    record.total_steps = (record.total_steps or 0) + 1
                    changed.append(item)

        for item in changed:
            publish_node_changed(workflow_run_id=run.run_id, node_id=item.node_id, status=item.status.value)

    def load_nodes(self, run: Run, after: int, limit: int) -> list[NodeResult]:
        """Read one page of standalone execution metadata after an exclusive start index."""
        with self._sessions() as session:
            if not session.scalar(select(WorkflowRun.id).where(*self._owner(run))):
                raise MissingPublicationError("Run unavailable")
            rows = session.scalars(
                select(NodeRow)
                .where(
                    NodeRow.workflow_run_id == run.run_id,
                    NodeRow.tenant_id == run.revision.tenant_id,
                    NodeRow.status != WorkflowNodeExecutionStatus.PAUSED,
                    or_(
                        (NodeRow.app_id == run.revision.app_id) & (NodeRow.workflow_id == run.revision.revision_id),
                        NodeRow.workflow_tool_owned_by_app(
                            tenant_id=run.revision.tenant_id, app_id=run.revision.app_id
                        ),
                    ),
                    NodeRow.index > after,
                )
                .order_by(NodeRow.index)
                .limit(limit)
            )
            return [_node_result(row) for row in rows]

    def graph(self, revision: Revision, end_user_id: str | None) -> str:
        """Read the owner's enabled publication for warmup or execution."""
        with self._sessions() as session:
            if end_user_id is not None:
                _require_actor(session, revision, end_user_id)
            return _publication(session, revision, lock=False, invoke_from=InvokeFrom.SERVICE_API).graph

    @staticmethod
    def _upsert_route(session: Session, run: Run, owner: RunnerOwner | None) -> None:
        """Persist current standalone attempt ownership atomically with the run state transition."""
        rev = run.revision
        now = naive_utc_now()
        existing = session.scalar(
            select(WorkflowRunRoute).where(WorkflowRunRoute.workflow_run_id == run.run_id).with_for_update()
        )
        if existing is None:
            session.add(
                WorkflowRunRoute(
                    workflow_run_id=run.run_id,
                    tenant_id=rev.tenant_id,
                    app_id=rev.app_id,
                    workflow_id=rev.revision_id,
                    generation=rev.generation,
                    task_id=run.task_id,
                    attempt_id=run.attempt_id,
                    backend="standalone",
                    runner_endpoint=owner.endpoint if owner else "",
                    runner_id=owner.runner_id if owner else "",
                    runner_epoch=owner.runner_epoch if owner else 0,
                    updated_at=now,
                )
            )
            return
        if existing.tenant_id != rev.tenant_id or existing.app_id != rev.app_id:
            raise RunConflictError("Run route scope mismatch")
        existing.workflow_id = rev.revision_id
        existing.generation = rev.generation
        existing.task_id = run.task_id
        existing.attempt_id = run.attempt_id
        existing.backend = "standalone"
        existing.runner_endpoint = owner.endpoint if owner else ""
        existing.runner_id = owner.runner_id if owner else ""
        existing.runner_epoch = owner.runner_epoch if owner else 0
        existing.updated_at = now

    def _resolve_debug_variables(
        self,
        session: Session,
        workflow: Workflow,
        user_id: str,
        container_node_id: str,
        user_inputs: dict[str, Any],
        *,
        single_step: bool,
        reject_unread_inputs: bool,
        issue_handle: SecretHandleFn | None,
    ) -> tuple[bytes, set[str]]:
        """Resolve debug inputs for an authorized draft node; reject unknown keys before execution when requested."""
        from core.workflow.system_variables import (
            build_bootstrap_variables,
            default_system_variables,
            inject_default_system_variable_mappings,
        )
        from core.workflow.variable_pool_initializer import add_variables_to_pool
        from graphon.file import File
        from graphon.runtime import VariablePool
        from graphon.variable_loader import DUMMY_VARIABLE_LOADER
        from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter
        from services.workflow.node_schemas import resolve_workflow_node_class
        from services.workflow_debug_graph import (
            _WorkflowGraphConfig,
            _WorkflowGraphNodeConfig,
        )
        from services.workflow_draft_variable_service import WorkflowDraftVariableService
        from services.workflow_node_variables import load_additional_node_variables, map_debug_inputs
        from services.workflow_node_variables import reject_unread_inputs as validate_inputs

        WorkflowDraftVariableService(session).prefill_conversation_variable_default_values(workflow, user_id=user_id)
        if single_step:
            pruned_raw = single_step_graph(workflow.graph_dict, container_node_id)
        else:
            pruned_raw, _ = prune_single_container_graph(workflow.graph_dict, container_node_id)
        source_graph = _WorkflowGraphConfig.model_validate(pruned_raw)
        selected_nodes = [_WorkflowGraphNodeConfig.model_validate(n) for n in pruned_raw["nodes"]]
        graph_config = {
            **source_graph.to_graph_config(),
            "nodes": [n.to_graph_node_config() for n in selected_nodes],
            "edges": [e.model_dump(mode="python", exclude_unset=True) for e in source_graph.edges],
        }
        target_node = next((n for n in selected_nodes if n.id == container_node_id), None)
        if target_node is None:
            raise UnsupportedWorkflowError("Container node unavailable")
        node_type = target_node.data.type
        if single_step and is_start_node_type(node_type):
            return b"", set()
        node_cls = resolve_workflow_node_class(
            node_type=node_type, node_version=str(target_node.data.version), node_data=target_node.data
        )
        variable_pool = VariablePool()
        add_variables_to_pool(
            variable_pool,
            build_bootstrap_variables(
                system_variables=default_system_variables(),
                environment_variables=workflow.environment_variables,
            ),
        )
        # Load any persisted draft variables directly from the caller's session so no
        # nested SQLAlchemy connection is opened inside the active StartRun transaction.
        draft_rows = session.scalars(
            select(WorkflowDraftVariable).where(
                WorkflowDraftVariable.app_id == workflow.app_id,
                WorkflowDraftVariable.user_id == user_id,
            )
        ).all()
        for dv in draft_rows:
            value = dv.get_value(session=session)
            if isinstance(value, SecretSegment):
                if issue_handle is None:
                    raise UnsupportedWorkflowError("Draft secrets require opaque handle issuance")
                value = SecretSegment(value=issue_handle(_draft_secret_key(dv)))
            variable_pool.add((dv.node_id, dv.name), value)

        try:
            variable_mapping: dict[str, Sequence[str]] = dict(
                node_cls.extract_variable_selector_to_variable_mapping(
                    graph_config=graph_config,
                    config=target_node.to_typed_node_config(),
                )
            )
        except NotImplementedError:
            variable_mapping = {}
        variable_mapping = dict(
            inject_default_system_variable_mappings(
                node_id=target_node.id,
                node_type=node_type,
                node_data=target_node.data,
                variable_mapping=variable_mapping,
            )
        )
        node_user_inputs = dict(user_inputs)
        variable_mapping = dict(
            load_additional_node_variables(
                node_config=target_node.to_typed_node_config(),
                graph_config=graph_config,
                variable_mapping=variable_mapping,
                variable_loader=DUMMY_VARIABLE_LOADER,
                variable_pool=variable_pool,
                user_inputs=node_user_inputs,
            )
        )
        if reject_unread_inputs:
            validate_inputs(variable_mapping, node_user_inputs)
        map_debug_inputs(
            variable_mapping=variable_mapping,
            user_inputs=node_user_inputs,
            variable_pool=variable_pool,
            tenant_id=workflow.tenant_id,
        )
        file_ids: set[str] = set()
        converter = WorkflowRuntimeTypeConverter()

        def _encode_pool_val(val: Any) -> Any:
            if isinstance(val, File):
                ftype = val.type.value if hasattr(val.type, "value") else str(val.type)
                tm = val.transfer_method.value if hasattr(val.transfer_method, "value") else str(val.transfer_method)
                out: dict[str, Any] = {"type": ftype, "transfer_method": tm}
                if val.related_id:
                    out["upload_file_id"] = val.related_id
                    if tm == "local_file":
                        file_ids.add(val.related_id)
                if val.remote_url and tm == "remote_url":
                    out["url"] = val.remote_url
                return out
            if isinstance(val, list):
                return [_encode_pool_val(item) for item in val]
            if isinstance(val, dict):
                return {str(k): _encode_pool_val(v) for k, v in val.items()}
            encoded = converter.to_json_encodable({"v": val})
            return encoded.get("v", val) if isinstance(encoded, dict) else val

        entries: list[list[Any]] = []
        seen_selectors: set[tuple[str, ...]] = set()
        for raw_sel in variable_mapping.values():
            if len(raw_sel) < 2 or raw_sel[0] in ("sys", "env"):
                continue
            base_sel = (str(raw_sel[0]), str(raw_sel[1]))
            if base_sel in seen_selectors:
                continue
            seg = variable_pool.get(base_sel)
            if isinstance(seg, SecretSegment) and not seg.value.startswith("__DIFY_SECRET_HANDLE__:"):
                raise UnsupportedWorkflowError("A secret draft input requires an opaque handle")
            if seg is not None:
                seen_selectors.add(base_sel)
                entries.append([list(base_sel), _encode_pool_val(seg.value)])
        return json.dumps({"entries": entries}, ensure_ascii=False, allow_nan=False).encode(), file_ids

    def start(
        self,
        run: Run,
        inputs: str,
        owner: RunnerOwner | None = None,
        *,
        conversation_id: str = "",
        parent_message_id: str = "",
        query: str = "",
        execution_mode: str = "",
        root_node_id: str = "",
        invoke_from: str = "",
        trigger_delivery_id: str = "",
        secret_handle_fn: SecretHandleFn | None = None,
        files_json: str = "[]",
        connection_context_json: str = "",
        extras_json: str = "{}",
    ) -> StartRunData:
        """Insert RUNNING once after scoped publication/draft/trigger and actor checks; failures roll back."""
        rev = run.revision
        is_single_container = execution_mode in SINGLE_CONTAINER_EXECUTION_MODES
        single_step = execution_mode == RuntimeExecutionMode.SINGLE_STEP
        is_draft = execution_mode == RuntimeExecutionMode.DRAFT or is_single_container or single_step
        effective_invoke = (
            InvokeFrom.DEBUGGER
            if is_draft
            else (InvokeFrom.TRIGGER if trigger_delivery_id else (invoke_from or InvokeFrom.SERVICE_API))
        )
        parsed_extras: dict[str, JsonValue] = {}
        if extras_json:
            raw_ext = json.loads(extras_json)
            if isinstance(raw_ext, dict):
                parsed_extras = raw_ext
        conn_ctx: ConnectionExecutionContext | None = None
        if connection_context_json:
            conn_ctx = ConnectionExecutionContext.model_validate_json(connection_context_json)
            if (conn_ctx.tenant_id, conn_ctx.app_id, conn_ctx.workflow_id) != (
                rev.tenant_id,
                rev.app_id,
                rev.revision_id,
            ):
                raise MissingPublicationError("Connection context scope mismatch")
        with self._sessions.begin() as session:
            app_log_created_from: WorkflowAppLogCreatedFrom | None = None
            web_passport_actor: EndUser | None = None
            pipeline_context = None
            if run.internal_source == "free-node":
                from repositories.preview_runtime import free_graph

                graph = free_graph(rev, run)
                if not single_step or json.loads(graph)["nodes"][0]["id"] != root_node_id:
                    raise UnsupportedWorkflowError("Unexpected free node target")
                query_value = json.loads(inputs).get(f"{root_node_id}.query")
                if not isinstance(query_value, str):
                    raise UnsupportedWorkflowError("Missing node query")
                return StartRunData(
                    environment=b"{}",
                    publication=Publication(published_dsl(graph, policy=self._policy), {}),
                    uploads=[],
                    prepopulated_variables=json.dumps({"entries": [[[root_node_id, "query"], query_value]]}).encode(),
                )
            if run.internal_source == "pipeline":
                from repositories.pipeline_runtime import pipeline_inputs

                workflow = _internal_publication(session, rev, run.internal_source, lock=True)
                if (workflow.version == Workflow.VERSION_DRAFT) != is_draft or run.internal_actor_role != "account":
                    raise UnsupportedWorkflowError("Incorrect pipeline invocation")
                account = _require_account(session, rev, run.end_user_id)
                pipeline_context = pipeline_inputs(
                    session, workflow, root_node_id, parsed_extras, single_step or is_single_container
                )
                actor_user_id = account.id
                created_by_role = CreatorUserRole.ACCOUNT
                triggered_from = (
                    WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING
                    if pipeline_context["invoke_from"] == "debugger"
                    else WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN
                )
                invoke_from_enum = ModelInvokeFrom.DEBUGGER if is_draft else ModelInvokeFrom.SERVICE_API
                conv_from_source = ConversationFromSource.CONSOLE
                from_end_user_id = None
                from_account_id = account.id
            elif run.internal_source and run.internal_source != "preview":
                if is_draft or effective_invoke != run.internal_source or root_node_id or conn_ctx is not None:
                    raise UnsupportedWorkflowError("Invalid internal workflow invocation")
                workflow = _internal_publication(session, rev, run.internal_source, lock=True)
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.SERVICE_API
                if run.internal_actor_role == UserFrom.ACCOUNT:
                    account = _require_account(session, rev, run.end_user_id)
                    actor_user_id = account.id
                    created_by_role = CreatorUserRole.ACCOUNT
                    conv_from_source = ConversationFromSource.CONSOLE
                    from_end_user_id = None
                    from_account_id = account.id
                else:
                    internal_actor = _internal_end_user(session, rev, run.end_user_id, run.internal_source)
                    actor_user_id = internal_actor.session_id
                    created_by_role = CreatorUserRole.END_USER
                    conv_from_source = ConversationFromSource.API
                    from_end_user_id = run.end_user_id
                    from_account_id = None
            elif run.evaluation_task_id:
                if is_draft or effective_invoke != InvokeFrom.SERVICE_API or root_node_id or conn_ctx is not None:
                    raise UnsupportedWorkflowError("Invalid evaluation scope")
                workflow = _evaluation_publication(session, rev, run.end_user_id, lock=True)
                actor_user_id = run.end_user_id
                created_by_role = CreatorUserRole.ACCOUNT
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.SERVICE_API
                conv_from_source = ConversationFromSource.CONSOLE
                from_end_user_id = None
                from_account_id = run.end_user_id
            elif is_draft:
                workflow = _draft_publication(session, rev, lock=True)
                if run.internal_source == "preview":
                    from repositories.preview_runtime import preview_owner

                    preview_owner(session, run, root_node_id)
                account = _require_account(session, rev, run.end_user_id)
                actor_user_id = account.id
                created_by_role = CreatorUserRole.ACCOUNT
                triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
                invoke_from_enum = ModelInvokeFrom.DEBUGGER
                conv_from_source = ConversationFromSource.CONSOLE
                from_end_user_id = None
                from_account_id = account.id
            elif effective_invoke == InvokeFrom.TRIGGER:
                if not trigger_delivery_id or not root_node_id:
                    raise UnsupportedWorkflowError("Trigger runs require trigger_delivery_id and root_node_id")
                trigger_log = session.scalar(
                    select(WorkflowTriggerLog)
                    .where(
                        WorkflowTriggerLog.id == trigger_delivery_id,
                        WorkflowTriggerLog.tenant_id == rev.tenant_id,
                        WorkflowTriggerLog.app_id == rev.app_id,
                        WorkflowTriggerLog.workflow_id == rev.revision_id,
                    )
                    .with_for_update()
                )
                if trigger_log is None:
                    raise MissingPublicationError("Trigger delivery unavailable")
                if trigger_log.status != WorkflowTriggerStatus.RUNNING or (
                    trigger_log.workflow_run_id is not None and trigger_log.workflow_run_id != run.run_id
                ):
                    raise RunConflictError("Trigger delivery already consumed")
                if trigger_log.root_node_id and trigger_log.root_node_id != root_node_id:
                    raise MissingPublicationError("Trigger root node mismatch")
                if trigger_log.created_by != run.end_user_id:
                    raise MissingPublicationError("Trigger actor mismatch")
                workflow = _trigger_publication(session, rev, lock=True)
                trigger_nodes = {
                    n.get("id"): n.get("data", {}).get("type")
                    for n in json.loads(workflow.graph).get("nodes", [])
                    if isinstance(n, dict)
                    and n.get("type") != CUSTOM_NOTE_NODE_TYPE
                    and isinstance(n.get("data"), dict)
                }
                root_type = trigger_nodes.get(root_node_id)
                if not isinstance(root_type, str) or not is_trigger_node_type(root_type):
                    raise MissingPublicationError("Trigger root node unavailable")
                if trigger_log.created_by_role == CreatorUserRole.ACCOUNT:
                    account = _require_account(session, rev, run.end_user_id)
                    actor_user_id = account.id
                    created_by_role = CreatorUserRole.ACCOUNT
                    from_end_user_id = None
                    from_account_id = account.id
                else:
                    actor = _require_actor(
                        session,
                        rev,
                        run.end_user_id,
                        allowed_types=(EndUserType.TRIGGER, EndUserType.SERVICE_API, EndUserType.BROWSER),
                    )
                    actor_user_id = actor.session_id
                    created_by_role = CreatorUserRole.END_USER
                    from_end_user_id = run.end_user_id
                    from_account_id = None
                triggered_from = _TRIGGER_TYPE_MAP.get(str(trigger_log.trigger_type), WorkflowRunTriggeredFrom.WEBHOOK)
                invoke_from_enum = ModelInvokeFrom.TRIGGER
                conv_from_source = ConversationFromSource.API
                app_log_created_from = WorkflowAppLogCreatedFrom.SERVICE_API
                trigger_log.workflow_run_id = run.run_id
            elif effective_invoke == InvokeFrom.WEB_APP:
                workflow = _publication(session, rev, lock=True, invoke_from=InvokeFrom.WEB_APP)
                if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED:
                    from models.account import AccountStatus
                    from repositories.end_user_execution_lock import lock_end_user

                    locked_actor = lock_end_user(
                        session,
                        tenant_id=rev.tenant_id,
                        app_id=rev.app_id,
                        end_user_id=run.end_user_id,
                        exclusive=False,
                    )
                    if locked_actor is None or locked_actor.type != EndUserType.BROWSER:
                        raise MissingPublicationError("Actor unavailable")
                    if locked_actor.account_id is not None:
                        active_acc = session.scalar(
                            select(Account.id).where(
                                Account.id == locked_actor.account_id,
                                Account.status.in_((AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED)),
                            )
                        )
                        if active_acc is None:
                            raise MissingPublicationError("Account unavailable")
                    actor = locked_actor
                    web_passport_actor = locked_actor
                else:
                    actor = _require_actor(session, rev, run.end_user_id, allowed_types=(EndUserType.BROWSER,))
                actor_user_id = actor.session_id
                created_by_role = CreatorUserRole.END_USER
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.WEB_APP
                conv_from_source = ConversationFromSource.API
                from_end_user_id = run.end_user_id
                from_account_id = None
                app_log_created_from = WorkflowAppLogCreatedFrom.WEB_APP
            elif effective_invoke == InvokeFrom.EXPLORE:
                workflow = _publication(session, rev, lock=True, invoke_from=InvokeFrom.EXPLORE)
                account = _require_explore_account(session, rev, run.end_user_id)
                actor_user_id = account.id
                created_by_role = CreatorUserRole.ACCOUNT
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.EXPLORE
                conv_from_source = ConversationFromSource.CONSOLE
                from_end_user_id = None
                from_account_id = account.id
                app_log_created_from = WorkflowAppLogCreatedFrom.INSTALLED_APP
            elif effective_invoke == InvokeFrom.OPENAPI:
                workflow = _publication(session, rev, lock=True, invoke_from=InvokeFrom.OPENAPI)
                maybe_account = session.scalar(
                    select(Account)
                    .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
                    .where(TenantAccountJoin.tenant_id == rev.tenant_id, Account.id == run.end_user_id)
                )
                if maybe_account is not None:
                    actor_user_id = maybe_account.id
                    created_by_role = CreatorUserRole.ACCOUNT
                    conv_from_source = ConversationFromSource.CONSOLE
                    from_end_user_id = None
                    from_account_id = maybe_account.id
                else:
                    actor = _require_actor(
                        session,
                        rev,
                        run.end_user_id,
                        allowed_types=(EndUserType.OPENAPI, EndUserType.SERVICE_API, EndUserType.BROWSER),
                    )
                    actor_user_id = actor.session_id
                    created_by_role = CreatorUserRole.END_USER
                    conv_from_source = ConversationFromSource.API
                    from_end_user_id = run.end_user_id
                    from_account_id = None
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.OPENAPI
                app_log_created_from = WorkflowAppLogCreatedFrom.OPENAPI
            elif effective_invoke == InvokeFrom.SERVICE_API:
                workflow = _publication(session, rev, lock=True, invoke_from=InvokeFrom.SERVICE_API)
                actor = _require_actor(
                    session,
                    rev,
                    run.end_user_id,
                    allowed_types=(EndUserType.SERVICE_API, EndUserType.MCP),
                )
                actor_user_id = actor.session_id
                created_by_role = CreatorUserRole.END_USER
                triggered_from = WorkflowRunTriggeredFrom.APP_RUN
                invoke_from_enum = ModelInvokeFrom.SERVICE_API
                conv_from_source = ConversationFromSource.API
                from_end_user_id = run.end_user_id
                from_account_id = None
                app_log_created_from = WorkflowAppLogCreatedFrom.SERVICE_API
            else:
                raise UnsupportedWorkflowError("Unsupported invoke_from")
            if root_node_id:
                node_ids = {
                    n.get("id")
                    for n in json.loads(workflow.graph).get("nodes", [])
                    if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE
                }
                if root_node_id not in node_ids:
                    raise MissingPublicationError("Root node unavailable")
            parsed_inputs = json.loads(inputs or "{}")
            if "__single_container_run__" in parsed_inputs:
                raise ValueError("Reserved workflow input")
            raw_top_files = json.loads(files_json or "[]")
            if not isinstance(raw_top_files, list) or len(raw_top_files) > 32:
                raise ValueError("Invalid workflow files_json")
            top_files: list[dict[str, Any]] = [item for item in raw_top_files if isinstance(item, dict)]
            top_local_file_ids: set[str] = set()
            for item in top_files:
                if item.get("transfer_method") == "local_file":
                    fid = item.get("upload_file_id") or item.get("related_id") or resolve_local_file_record_id(item)
                    if isinstance(fid, str) and fid:
                        top_local_file_ids.add(fid)
            prepopulated_variables = b""
            extra_file_ids: set[str] = set()
            if is_single_container or single_step:
                if not root_node_id:
                    raise UnsupportedWorkflowError("Missing debug node")
                if is_single_container:
                    pruned_graph_dict, _ = prune_single_container_graph(workflow.graph_dict, root_node_id)
                    llm_env_vars = parse_llm_env_vars(workflow._environment_variables)
                    published_dsl(
                        json.dumps(pruned_graph_dict),
                        policy=self._policy,
                        llm_env_vars=llm_env_vars,
                        pipeline=pipeline_context is not None,
                    )
                publication = self._publication_data(session, workflow, None)
                prepopulated_variables, extra_file_ids = self._resolve_debug_variables(
                    session,
                    workflow,
                    run.end_user_id,
                    root_node_id,
                    parsed_inputs,
                    single_step=single_step,
                    reject_unread_inputs=single_step and parsed_extras.get("reject_unread_inputs") is True,
                    issue_handle=secret_handle_fn,
                )
            else:
                publication = self._publication_data(session, workflow, inputs)
                if workflow.resolved_kind == WorkflowKind.SNIPPET:
                    from core.workflow.snippet_start import get_compatible_start_aliases

                    start_id = next(
                        (n["id"] for n in workflow.graph_dict["nodes"] if n.get("data", {}).get("type") == "start"),
                        None,
                    )
                    aliases = get_compatible_start_aliases(workflow_kind=workflow.resolved_kind, root_node_id=start_id)
                    if aliases:
                        prepopulated_variables = json.dumps(
                            {"entries": [[[alias, k], v] for alias in aliases for k, v in parsed_inputs.items()]}
                        ).encode()
            if publication.tools and not self._allow_tools:
                uploads = self._text_uploads(
                    session, run, set(named_uploads(workflow.graph, inputs).values()), created_by_role=created_by_role
                )
            else:
                input_file_ids = (
                    self._collect_input_file_ids(workflow.graph, inputs)
                    | self._collect_all_local_file_ids(inputs)
                    | top_local_file_ids
                    | extra_file_ids
                )
                uploads = (
                    self._run_uploads(
                        session,
                        run,
                        input_file_ids,
                        created_by_role=created_by_role,
                        sign_urls=True,
                    )
                    if input_file_ids
                    else []
                )
            variables = load_environment_variables(
                tenant_id=rev.tenant_id,
                serialized_variables=workflow._environment_variables,
                decrypt_token=None if secret_handle_fn is not None else _reject_secret,
            )
            env_payload: dict[str, JsonValue] = {}
            for variable in variables:
                if isinstance(variable, LLMEnvironmentVariable):
                    continue
                if isinstance(variable, SecretVariable):
                    if secret_handle_fn is None:
                        raise UnsupportedWorkflowError("Secret variables require opaque handle issuance")
                    env_payload[variable.name] = secret_handle_fn(variable.name)
                else:
                    env_payload[variable.name] = variable.value
            environment = json.dumps(env_payload, allow_nan=False).encode()
            sys_vars: dict[str, JsonValue] = {"user_id": actor_user_id}
            if top_files:
                sys_vars["files"] = cast(JsonValue, top_files)
            started_at = naive_utc_now()
            is_chat = workflow.type == WorkflowType.CHAT and not (is_single_container or single_step)
            conv_id = ""
            msg_id = ""
            conv_vars_json = b"{}"
            history: list[ChatTurn] = []
            is_new_conversation = False
            auto_generate_name = bool(parsed_extras.get("auto_generate_name", True)) and not is_draft
            short_circuit_response = b""
            moderation_policy = b""

            if is_chat:
                clean_query = query.replace("\x00", "")
                if not clean_query and not root_node_id:
                    raise ValueError("query is required for chatflow")
                conversation: Conversation | None = None
                if conversation_id:
                    if web_passport_actor is not None:
                        from repositories.conversation_access import conversation_owner_scope

                        conversation = session.scalar(
                            select(Conversation).where(
                                Conversation.id == conversation_id,
                                *conversation_owner_scope(rev.app_id, web_passport_actor),
                                Conversation.is_deleted.is_(False),
                            )
                        )
                    else:
                        conv_filter = (
                            Conversation.from_account_id == run.end_user_id
                            if created_by_role == CreatorUserRole.ACCOUNT
                            else Conversation.from_end_user_id == run.end_user_id
                        )
                        conversation = session.scalar(
                            select(Conversation).where(
                                Conversation.id == conversation_id,
                                Conversation.app_id == rev.app_id,
                                conv_filter,
                                Conversation.is_deleted.is_(False),
                            )
                        )
                    if conversation is None and effective_invoke != InvokeFrom.SERVICE_API:
                        raise MissingPublicationError("Conversation unavailable")
                if conversation is None:
                    is_new_conversation = True
                    conv_name = (clean_query[:20] + "…") if len(clean_query) > 20 else (clean_query or "Draft")
                    conversation = Conversation(
                        app_id=rev.app_id,
                        app_model_config_id=None,
                        model_provider=None,
                        model_id=None,
                        override_model_configs=None,
                        mode=AppMode.ADVANCED_CHAT,
                        name=conv_name,
                        _inputs=dict(parsed_inputs),
                        introduction="",
                        system_instruction="",
                        system_instruction_tokens=0,
                        status=ConversationStatus.NORMAL,
                        invoke_from=invoke_from_enum,
                        from_source=conv_from_source,
                        from_end_user_id=from_end_user_id,
                        from_account_id=from_account_id,
                    )
                    session.add(conversation)
                    session.flush()
                    if conn_ctx is not None and effective_invoke in (InvokeFrom.WEB_APP, InvokeFrom.EXPLORE):
                        from services.end_user_connection_execution_adapters import (
                            initialize_conversation_connections,
                        )

                        initialize_conversation_connections(
                            session=session,
                            context=conn_ctx,
                            conversation=conversation,
                        )
                else:
                    conversation.updated_at = started_at
                conv_id = conversation.id

                # Initialize / sync conversation variables from the chatflow definition.
                existing_cv = list(
                    session.scalars(
                        select(ConversationVariable).where(
                            ConversationVariable.app_id == rev.app_id,
                            ConversationVariable.conversation_id == conv_id,
                        )
                    ).all()
                )
                existing_ids = {cv.id for cv in existing_cv}
                for wf_var in workflow.conversation_variables:
                    storage_id = ConversationVariable.storage_id(wf_var)
                    if storage_id not in existing_ids:
                        created_cv = ConversationVariable.from_variable(
                            app_id=rev.app_id, conversation_id=conv_id, variable=wf_var
                        )
                        session.add(created_cv)
                        existing_cv.append(created_cv)
                        existing_ids.add(storage_id)
                session.flush()
                conv_vars_map = {cv.to_variable().name: cv.to_variable().value for cv in existing_cv}
                conv_vars_json = json.dumps(conv_vars_map, ensure_ascii=False, allow_nan=False).encode()

                dialogue_count = int(
                    session.scalar(select(func.count(Message.id)).where(Message.conversation_id == conv_id)) or 0
                )
                recent_rows = list(
                    session.scalars(
                        select(Message)
                        .where(Message.conversation_id == conv_id, Message.status == MessageStatus.NORMAL)
                        .order_by(desc(Message.created_at))
                        .limit(20)
                    ).all()
                )
                history = [
                    ChatTurn(
                        message_id=m.id,
                        query=m.query or "",
                        answer=m.answer or "",
                        metadata=m.message_metadata or "{}",
                    )
                    for m in reversed(recent_rows)
                ]

                message = Message(
                    app_id=rev.app_id,
                    model_provider=None,
                    model_id=None,
                    override_model_configs=None,
                    conversation_id=conv_id,
                    workflow_run_id=run.run_id,
                    _inputs=dict(parsed_inputs),
                    query=clean_query,
                    message="",
                    message_tokens=0,
                    message_unit_price=Decimal(0),
                    message_price_unit=Decimal(0),
                    answer="",
                    answer_tokens=0,
                    answer_unit_price=Decimal(0),
                    answer_price_unit=Decimal(0),
                    parent_message_id=parent_message_id or UUID_NIL,
                    provider_response_latency=0,
                    total_price=Decimal(0),
                    currency="USD",
                    invoke_from=invoke_from_enum,
                    from_source=conv_from_source,
                    from_end_user_id=from_end_user_id,
                    from_account_id=from_account_id,
                    app_mode=AppMode.ADVANCED_CHAT,
                )
                message.created_at = started_at
                session.add(message)
                session.flush()
                msg_id = message.id
                if top_files:
                    user_msg_files: list[MessageFile] = []
                    for tf_item in top_files:
                        tf_tm = str(tf_item.get("transfer_method") or "local_file")
                        tf_type = str(tf_item.get("type") or "document")
                        tf_uid = (
                            tf_item.get("upload_file_id")
                            or tf_item.get("tool_file_id")
                            or tf_item.get("related_id")
                            or resolve_local_file_record_id(tf_item)
                        )
                        tf_url = tf_item.get("url") or tf_item.get("remote_url")
                        user_msg_files.append(
                            MessageFile(
                                message_id=msg_id,
                                type=tf_type,
                                transfer_method=tf_tm,
                                url=str(tf_url) if isinstance(tf_url, str) else None,
                                belongs_to=MessageFileBelongsTo.USER,
                                upload_file_id=str(tf_uid) if isinstance(tf_uid, str) and tf_uid else None,
                                created_by_role=created_by_role,
                                created_by=run.end_user_id,
                            )
                        )
                    session.add_all(user_msg_files)

                mod_cfg = workflow.features_dict.get("sensitive_word_avoidance")
                if isinstance(mod_cfg, Mapping) and mod_cfg.get("enabled") and mod_cfg.get("type"):
                    moderation_policy = json.dumps(
                        {
                            "enabled": True,
                            "buffer_size": dify_config.MODERATION_BUFFER_SIZE,
                            "non_stream_segment_size": dify_config.MODERATION_NON_STREAM_SEGMENT_SIZE,
                        }
                    ).encode()

                ann_cfg = workflow.features_dict.get("annotation_reply")
                if (
                    not is_draft
                    and self._query_annotation_reply is not None
                    and isinstance(ann_cfg, Mapping)
                    and ann_cfg.get("enabled")
                ):
                    hit = self._query_annotation_reply(
                        session, rev.app_id, message, clean_query, run.end_user_id, str(effective_invoke)
                    )
                    if hit is not None:
                        ann_answer = str(hit.get("answer") or "")
                        ann_meta = hit.get("chat_metadata") if isinstance(hit.get("chat_metadata"), dict) else {}
                        message.answer = ann_answer
                        message.message_metadata = json.dumps(ann_meta, ensure_ascii=False, allow_nan=False)
                        short_circuit_response = json.dumps(
                            {
                                "kind": "annotation_reply",
                                "answer": ann_answer,
                                "chat_metadata": ann_meta,
                            },
                            ensure_ascii=False,
                            allow_nan=False,
                        ).encode()

                sys_vars.update(
                    {
                        "query": clean_query,
                        "dialogue_count": dialogue_count,
                        "conversation_id": conv_id,
                    }
                )
                chat_run_inputs: dict[str, Any] = {
                    **parsed_inputs,
                    "sys.query": clean_query,
                    "sys.conversation_id": conv_id,
                    "sys.user_id": actor_user_id,
                    "sys.dialogue_count": dialogue_count,
                    "sys.app_id": rev.app_id,
                    "sys.workflow_id": rev.revision_id,
                    "sys.workflow_run_id": run.run_id,
                }
                if top_files:
                    chat_run_inputs["sys.files"] = top_files
                run_inputs_json = json.dumps(
                    chat_run_inputs,
                    sort_keys=True,
                    allow_nan=False,
                )
            else:
                if single_step:
                    sys_vars["query"] = query
                    if workflow.type == WorkflowType.CHAT and any(
                        n.get("id") == root_node_id and is_start_node_type(n.get("data", {}).get("type", ""))
                        for n in workflow.graph_dict["nodes"]
                    ):
                        from services.workflow_draft_variable_service import WorkflowDraftVariableService

                        chat_app = session.get_one(App, rev.app_id)
                        sys_vars["conversation_id"] = WorkflowDraftVariableService(session).get_or_create_conversation(
                            account_id=run.end_user_id, app=chat_app, workflow=workflow
                        )
                        sys_vars["dialogue_count"] = 1
                if conversation_id or parent_message_id or (query and not single_step):
                    raise UnsupportedWorkflowError("Only chatflow runs accept conversation fields")
                if is_single_container or single_step:
                    run_inputs_json = json.dumps(
                        {**parsed_inputs, "__single_container_run__": True},
                        sort_keys=True,
                        allow_nan=False,
                    )
                elif top_files:
                    run_inputs_json = json.dumps(
                        {**parsed_inputs, "sys.files": top_files},
                        sort_keys=True,
                        allow_nan=False,
                    )
                else:
                    run_inputs_json = inputs

            if pipeline_context is not None:
                sys_vars.update({k: v for k, v in pipeline_context.items() if k not in {"credential_actor", "root"}})
                run_inputs_json = json.dumps({**json.loads(run_inputs_json), "__pipeline__": pipeline_context})
                if not (is_single_container or single_step):
                    scoped = {}
                    for variable in workflow.rag_pipeline_variables or []:
                        owner = variable["belong_to_node_id"]
                        name = variable["variable"]
                        if owner in (root_node_id, "shared") and name in parsed_inputs:
                            scoped.setdefault(owner, {})[name] = parsed_inputs[name]
                    prepopulated_variables = json.dumps(
                        {"entries": [[["rag", key], value] for key, value in scoped.items()]}
                    ).encode()
            system_variables = json.dumps(sys_vars, allow_nan=False).encode()
            if run.internal_source == "preview":
                return StartRunData(
                    environment=environment,
                    publication=publication,
                    uploads=uploads,
                    system_variables=system_variables,
                    prepopulated_variables=prepopulated_variables,
                )
            serialized_conn_ctx: str | None = None
            if conn_ctx is not None:
                from repositories.entities.workflow_execution import serialize_connection_context

                serialized_conn_ctx = serialize_connection_context(conn_ctx)
            record = WorkflowRun(
                id=run.run_id,
                task_id=run.task_id,
                tenant_id=rev.tenant_id,
                app_id=rev.app_id,
                workflow_id=rev.revision_id,
                type=workflow.type,
                version=workflow.version,
                graph=workflow.graph,
                inputs=run_inputs_json,
                connection_context=serialized_conn_ctx,
                triggered_from=triggered_from,
                created_by_role=created_by_role,
                created_by=run.end_user_id,
                status=WorkflowExecutionStatus.RUNNING,
            )
            record.created_at = started_at
            session.add(record)
            try:
                session.flush()
            except IntegrityError:
                raise RunConflictError("Run already exists") from None
            if app_log_created_from is not None:
                app_log = WorkflowAppLog(
                    tenant_id=rev.tenant_id,
                    app_id=rev.app_id,
                    workflow_id=rev.revision_id,
                    workflow_run_id=run.run_id,
                    created_from=app_log_created_from,
                    created_by_role=created_by_role,
                    created_by=run.end_user_id,
                )
                app_log.created_at = started_at
                session.add(app_log)
            self._upsert_route(session, run, owner)
            return StartRunData(
                environment=environment,
                publication=publication,
                uploads=uploads,
                system_variables=system_variables,
                conversation_id=conv_id,
                message_id=msg_id,
                conversation_variables=conv_vars_json,
                history=tuple(history),
                prepopulated_variables=prepopulated_variables,
                short_circuit_response=short_circuit_response,
                moderation_policy=moderation_policy,
                is_new_conversation=is_new_conversation,
                auto_generate_name=auto_generate_name,
                extras=parsed_extras,
            )

    def load_draft_variables(
        self, run: Run, node_ids: list[str], *, issue_handle: SecretHandleFn
    ) -> dict[str, dict[str, JsonValue]]:
        """Load an active draft actor's variables; only opaque references may cross the Host for secrets."""
        with self._sessions() as session:
            if run.internal_source == "preview":
                from repositories.preview_runtime import preview_owner

                preview_owner(session, run)
            elif self._active_snapshot(session, run).version != Workflow.VERSION_DRAFT:
                raise UnsupportedWorkflowError("Draft variables require a draft run")
            stmt = select(WorkflowDraftVariable).where(
                WorkflowDraftVariable.app_id == run.revision.app_id,
                WorkflowDraftVariable.user_id == run.end_user_id,
            )
            if node_ids:
                stmt = stmt.where(WorkflowDraftVariable.node_id.in_(node_ids))
            result: dict[str, dict[str, JsonValue]] = {}
            for draft_var in session.scalars(stmt).all():
                seg = draft_var.get_value(session=session)
                result.setdefault(draft_var.node_id, {})[draft_var.name] = (
                    issue_handle(_draft_secret_key(draft_var))
                    if isinstance(seg, SecretSegment)
                    else cast(JsonValue, seg.to_object())
                )
            return result

    def save_draft_variables(
        self, run: Run, variables_by_node: dict[str, dict[str, JsonValue]], *, secrets: Mapping[str, str]
    ) -> None:
        """Store exact active handles as typed secrets; never expand embedded references into plain outputs."""
        with self._sessions.begin() as session:
            row = self._active_snapshot(session, run)
            if row.version != Workflow.VERSION_DRAFT:
                raise UnsupportedWorkflowError("Draft variables require a draft run")
            executions = dict(
                session.execute(
                    select(NodeRow.node_id, NodeRow.id)
                    .where(
                        NodeRow.workflow_run_id == run.run_id,
                        NodeRow.tenant_id == run.revision.tenant_id,
                        NodeRow.workflow_id == run.revision.revision_id,
                        NodeRow.app_id == run.revision.app_id,
                        NodeRow.node_id.in_(variables_by_node),
                    )
                    .order_by(NodeRow.index)
                )
                .tuples()
                .all()
            )
            for node_id, values in variables_by_node.items():
                if node_id not in executions:
                    raise MissingPublicationError("Draft node execution unavailable")
                for name, raw_value in values.items():
                    if isinstance(raw_value, str) and raw_value in secrets:
                        segment = SecretSegment(value=secrets[raw_value])
                    else:
                        encoded = json.dumps(raw_value, ensure_ascii=False, allow_nan=False)
                        if "__DIFY_SECRET_HANDLE__:" in encoded:
                            for handle in secrets:
                                encoded = encoded.replace(handle, "*" * 20)
                            if "__DIFY_SECRET_HANDLE__:" in encoded:
                                raise ValueError("Unknown draft secret handle")
                            raw_value = json.loads(encoded)
                        segment = build_segment(raw_value)
                    existing = session.scalar(
                        select(WorkflowDraftVariable).where(
                            WorkflowDraftVariable.app_id == run.revision.app_id,
                            WorkflowDraftVariable.user_id == run.end_user_id,
                            WorkflowDraftVariable.node_id == node_id,
                            WorkflowDraftVariable.name == name,
                        )
                    )
                    if existing is not None:
                        existing.set_value(segment)
                        existing.node_execution_id = executions[node_id]
                        existing.last_edited_at = None
                        existing.updated_at = naive_utc_now()
                    else:
                        session.add(
                            WorkflowDraftVariable.new_node_variable(
                                app_id=run.revision.app_id,
                                user_id=run.end_user_id,
                                node_id=node_id,
                                name=name,
                                value=segment,
                                node_execution_id=executions[node_id],
                            )
                        )

    def update_conversation_variable(
        self, run: Run, conversation_id: str, variable_name: str, value: JsonValue
    ) -> None:
        """Persist a conversation variable mutation for an active chatflow run."""
        with self._sessions.begin() as session:
            self._active_snapshot(session, run)
            linked = session.scalar(
                select(Message.id).where(
                    Message.workflow_run_id == run.run_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                )
            )
            if linked is None:
                raise MissingPublicationError("Conversation unavailable")
            rows = list(
                session.scalars(
                    select(ConversationVariable)
                    .where(
                        ConversationVariable.app_id == run.revision.app_id,
                        ConversationVariable.conversation_id == conversation_id,
                    )
                    .with_for_update()
                ).all()
            )
            for row in rows:
                var = row.to_variable()
                if variable_name in {var.name, row.id}:
                    updated = var.model_copy(update={"value": value})
                    row.data = updated.model_dump_json()
                    row.updated_at = naive_utc_now()
                    return
            raise MissingPublicationError("Conversation variable unavailable")

    def save_chat_message(
        self, run: Run, conversation_id: str, message_id: str, answer: str, metadata: str = "{}"
    ) -> None:
        """Persist the final assistant answer and metadata for an active chatflow run."""
        with self._sessions.begin() as session:
            self._active_snapshot(session, run)
            msg = session.scalar(
                select(Message)
                .where(
                    Message.id == message_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                    Message.workflow_run_id == run.run_id,
                )
                .with_for_update()
            )
            if msg is None:
                raise MissingPublicationError("Chat message unavailable")
            now = naive_utc_now()
            parsed_meta = json.loads(metadata or "{}")
            assistant_files = parsed_meta.pop("__assistant_files__", None) if isinstance(parsed_meta, dict) else None
            clean_metadata = json.dumps(parsed_meta, ensure_ascii=False, allow_nan=False)
            msg.answer = answer
            msg.message_metadata = clean_metadata
            msg.updated_at = now
            if isinstance(assistant_files, list) and assistant_files:
                existing_af = session.scalar(
                    select(MessageFile.id)
                    .where(
                        MessageFile.message_id == msg.id,
                        MessageFile.belongs_to == MessageFileBelongsTo.ASSISTANT,
                    )
                    .limit(1)
                )
                if existing_af is None:
                    msg_role = CreatorUserRole.ACCOUNT if msg.from_account_id is not None else CreatorUserRole.END_USER
                    msg_actor = msg.from_account_id or msg.from_end_user_id or run.end_user_id
                    new_af_rows: list[MessageFile] = []
                    for af in assistant_files:
                        if not isinstance(af, dict):
                            continue
                        af_type = str(af.get("type") or "document")
                        af_tm = str(af.get("transfer_method") or "tool_file")
                        af_rel = af.get("related_id")
                        af_remote = af.get("remote_url") or (af.get("url") if af_tm == "remote_url" else None)
                        new_af_rows.append(
                            MessageFile(
                                message_id=msg.id,
                                type=af_type,
                                transfer_method=af_tm,
                                url=str(af_remote) if isinstance(af_remote, str) else None,
                                belongs_to=MessageFileBelongsTo.ASSISTANT,
                                upload_file_id=str(af_rel) if isinstance(af_rel, str) and af_rel else None,
                                created_by_role=msg_role,
                                created_by=msg_actor,
                            )
                        )
                    if new_af_rows:
                        session.add_all(new_af_rows)
            conv = session.get(Conversation, conversation_id)
            if conv is not None:
                conv.updated_at = now

    def load_conversation_history(
        self, run: Run, conversation_id: str, before_message_id: str = "", limit: int = 20
    ) -> list[ChatTurn]:
        """Load recent chronological conversation turns for an active chatflow run."""
        bounded = max(1, min(limit or 20, 100))
        with self._sessions() as session:
            self._active_snapshot(session, run)
            linked = session.scalar(
                select(Message.id).where(
                    Message.workflow_run_id == run.run_id,
                    Message.app_id == run.revision.app_id,
                    Message.conversation_id == conversation_id,
                )
            )
            if linked is None:
                raise MissingPublicationError("Conversation unavailable")
            stmt = select(Message).where(
                Message.conversation_id == conversation_id,
                Message.app_id == run.revision.app_id,
                Message.status == MessageStatus.NORMAL,
                Message.id != linked,
            )
            if before_message_id:
                anchor = session.get(Message, before_message_id)
                if anchor is not None and anchor.conversation_id == conversation_id:
                    stmt = stmt.where(Message.created_at < anchor.created_at)
            rows = list(session.scalars(stmt.order_by(desc(Message.created_at)).limit(bounded)).all())
            return [
                ChatTurn(
                    message_id=m.id,
                    query=m.query or "",
                    answer=m.answer or "",
                    metadata=m.message_metadata or "{}",
                )
                for m in reversed(rows)
            ]

    def active_run_env(self, run: Run) -> RunEnvData:
        """Load host-only LLM, plain, and decrypted secret env vars for an active run."""
        with self._sessions() as session:
            if run.internal_source == "free-node":
                return RunEnvData()
            exists_run = session.scalar(
                select(WorkflowRun.id).where(
                    *self._owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.type.in_((WorkflowType.WORKFLOW, WorkflowType.CHAT, WorkflowType.RAG_PIPELINE)),
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if run.internal_source == "preview":
                from repositories.preview_runtime import preview_owner

                preview_owner(session, run)
            elif not exists_run:
                raise MissingPublicationError("Active run unavailable")
            workflow = session.scalar(
                select(Workflow).where(
                    Workflow.id == run.revision.revision_id,
                    Workflow.tenant_id == run.revision.tenant_id,
                    Workflow.app_id == run.revision.app_id,
                )
            )
            if workflow is None:
                return RunEnvData()
            llm_vars = parse_llm_env_vars(workflow._environment_variables or "{}")
            variables = load_environment_variables(
                tenant_id=run.revision.tenant_id,
                serialized_variables=workflow._environment_variables or "{}",
            )
            plain_env: dict[str, str] = {}
            secret_env: dict[str, str] = {}
            if workflow.version == Workflow.VERSION_DRAFT:
                draft_secrets = session.scalars(
                    select(WorkflowDraftVariable).where(
                        WorkflowDraftVariable.app_id == run.revision.app_id,
                        WorkflowDraftVariable.user_id == run.end_user_id,
                        WorkflowDraftVariable.value_type == SegmentType.SECRET,
                    )
                )
                for draft_secret in draft_secrets:
                    secret_env[_draft_secret_key(draft_secret)] = str(draft_secret.get_value(session=session).value)
            for variable in variables:
                if isinstance(variable, LLMEnvironmentVariable):
                    continue
                if isinstance(variable, SecretVariable):
                    secret_env[variable.name] = str(variable.value)
                else:
                    plain_env[variable.name] = str(variable.value)
            return RunEnvData(llm_vars=llm_vars, plain_env=plain_env, secret_env=secret_env)

    def active_graph(self, run: Run, *, tool_path: tuple[str, ...]) -> str:
        """Check live ownership before resolving child edges. Local tasks can only access the root."""
        with self._sessions() as session:
            if run.internal_source in ("preview", "free-node"):
                from repositories.preview_runtime import free_graph, preview_owner

                if tool_path or run.internal_actor_role != "account":
                    raise MissingPublicationError("Invalid preview scope")
                return (
                    free_graph(run.revision, run)
                    if run.internal_source == "free-node"
                    else preview_owner(session, run)[1]
                )
            graph = session.scalar(
                select(WorkflowRun.graph).where(
                    *self._owner(run),
                    WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
                    WorkflowRun.type.in_((WorkflowType.WORKFLOW, WorkflowType.CHAT, WorkflowType.RAG_PIPELINE)),
                    WorkflowRun.stop_requested_at.is_(None),
                )
            )
            if not graph:
                raise MissingPublicationError("Active run unavailable")
            if tool_path:
                if not (self._allow_tools or self._policy.allow_workflow_tools):
                    raise MissingPublicationError("Workflow Tool unavailable")
                return resolve_tool_graph(session, run.revision, graph, tool_path)
            return graph

    @staticmethod
    def _owner(run: Run):
        """Bind callbacks to the same persisted workflow and actor across published and draft surfaces."""
        rev = run.revision
        if run.internal_source == "pipeline":
            actor_match = (
                (WorkflowRun.type == WorkflowType.RAG_PIPELINE)
                & (WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT)
                & WorkflowRun.triggered_from.in_(
                    (WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING, WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN)
                )
            )
        else:
            published_sources = (
                WorkflowRunTriggeredFrom.APP_RUN,
                WorkflowRunTriggeredFrom.WEBHOOK,
                WorkflowRunTriggeredFrom.SCHEDULE,
                WorkflowRunTriggeredFrom.PLUGIN,
            )
            actor_match = or_(
                (WorkflowRun.created_by_role == CreatorUserRole.END_USER)
                & WorkflowRun.triggered_from.in_(published_sources)
                & (WorkflowRun.version != Workflow.VERSION_DRAFT),
                (WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT)
                & WorkflowRun.triggered_from.in_(published_sources)
                & (WorkflowRun.version != Workflow.VERSION_DRAFT),
                (WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT)
                & (WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING)
                & (WorkflowRun.version == Workflow.VERSION_DRAFT),
            )
        return (
            WorkflowRun.id == run.run_id,
            WorkflowRun.task_id == run.task_id,
            WorkflowRun.tenant_id == rev.tenant_id,
            WorkflowRun.app_id == rev.app_id,
            WorkflowRun.workflow_id == rev.revision_id,
            WorkflowRun.created_by == run.end_user_id,
            actor_match,
        )

    def finish(self, run: Run, result: Result, *, trigger_delivery_id: str = "") -> None:
        """Settle only a matching running record, even if the publication has since changed."""
        if run.internal_source in ("preview", "free-node"):
            # The synchronous preview caller owns its terminal node row. There is no WorkflowRun.
            return
        owner = self._owner(run)
        terminal = WorkflowExecutionStatus[result.status.value]
        with self._sessions.begin() as session:
            row = session.scalar(select(WorkflowRun).where(*owner).with_for_update())
            if row is None:
                raise MissingPublicationError("Run unavailable")
            if row.status == terminal and row.outputs == result.outputs and (row.error or "") == result.error:
                return
            now = naive_utc_now()
            finished_at = max(now, row.created_at)
            elapsed_time = max(0.0, (finished_at - row.created_at).total_seconds())
            if row.elapsed_time:
                resumed_at = session.scalar(
                    select(WorkflowPause.resumed_at).where(WorkflowPause.workflow_run_id == run.run_id)
                )
                if resumed_at is not None:
                    # A human's wait is not execution or provider latency.
                    elapsed_time = row.elapsed_time + max(0.0, (finished_at - resumed_at).total_seconds())
            total_tokens = result.usage.total_tokens if result.usage is not None else (row.total_tokens or 0)
            exceptions_count = (
                result.exceptions_count if result.exceptions_count > 0 else int(row.exceptions_count or 0)
            )
            changed = session.execute(
                update(WorkflowRun)
                .where(*owner, WorkflowRun.status == WorkflowExecutionStatus.RUNNING)
                .values(
                    status=terminal,
                    outputs=result.outputs,
                    error=result.error or None,
                    finished_at=finished_at,
                    elapsed_time=elapsed_time,
                    total_tokens=total_tokens,
                    exceptions_count=exceptions_count,
                )
            )
            if not isinstance(changed, CursorResult) or changed.rowcount != 1:
                raise RunConflictError("Run already settled")
            if trigger_delivery_id or row.triggered_from in _TRIGGER_RUN_SOURCES:
                trigger_status = (
                    WorkflowTriggerStatus.SUCCEEDED
                    if terminal in {WorkflowExecutionStatus.SUCCEEDED, WorkflowExecutionStatus.PARTIAL_SUCCEEDED}
                    else WorkflowTriggerStatus.FAILED
                )
                log_filter = (
                    WorkflowTriggerLog.id == trigger_delivery_id
                    if trigger_delivery_id
                    else WorkflowTriggerLog.workflow_run_id == run.run_id
                )
                session.execute(
                    update(WorkflowTriggerLog)
                    .where(
                        log_filter,
                        WorkflowTriggerLog.tenant_id == run.revision.tenant_id,
                        WorkflowTriggerLog.app_id == run.revision.app_id,
                        WorkflowTriggerLog.status.in_((WorkflowTriggerStatus.RUNNING, WorkflowTriggerStatus.PAUSED)),
                    )
                    .values(
                        status=trigger_status,
                        workflow_run_id=run.run_id,
                        outputs=result.outputs,
                        error=result.error or None,
                        total_tokens=total_tokens,
                        finished_at=finished_at,
                        elapsed_time=func.coalesce(WorkflowTriggerLog.elapsed_time, 0) + elapsed_time,
                    )
                )
            if row.type == WorkflowType.CHAT:
                latency = (
                    result.usage.latency
                    if (result.usage is not None and result.usage.latency > 0)
                    else max(elapsed_time, 0.001)
                )
                msg_values: dict[str, object] = {"provider_response_latency": latency}
                if result.usage is not None:
                    msg_values.update(
                        message_tokens=result.usage.prompt_tokens,
                        answer_tokens=result.usage.completion_tokens,
                        total_price=Decimal(result.usage.total_price),
                        currency=result.usage.currency,
                    )
                if terminal == WorkflowExecutionStatus.FAILED:
                    msg_values["status"] = MessageStatus.ERROR
                    msg_values["error"] = result.error or "Chatflow execution failed"
                session.execute(
                    update(Message)
                    .where(Message.workflow_run_id == run.run_id, Message.app_id == run.revision.app_id)
                    .values(**msg_values)
                )
        from services.workflow.inspector_events import publish_workflow_completed

        publish_workflow_completed(workflow_run_id=run.run_id, status=terminal.value)
