"""Lock the selected workflow and authorize its initiating actor."""

import json
from dataclasses import dataclass
from typing import Any

from dify_runner_core.constants import (
    CUSTOM_NOTE_NODE_TYPE,
    SINGLE_CONTAINER_EXECUTION_MODES,
    RuntimeExecutionMode,
)
from dify_runner_core.triggers import (
    is_trigger_node_type,
)
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from context.connection_execution import ConnectionExecutionContext
from core.app.entities.app_invoke_entities import (
    InvokeFrom,
    UserFrom,
)
from enums.creator import CreatorUserRole
from models.account import Account, TenantAccountJoin
from models.enums import (
    ConversationFromSource,
    EndUserType,
    WorkflowRunTriggeredFrom,
    WorkflowTriggerStatus,
)
from models.enums import InvokeFrom as ModelInvokeFrom
from models.model import EndUser
from models.trigger import WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowAppLogCreatedFrom,
)
from services.app_runtime import (
    MissingPublicationError,
    Run,
    RunConflictError,
    UnsupportedWorkflowError,
)

from .scope import (
    _TRIGGER_TYPE_MAP,
    _draft_publication,
    _evaluation_publication,
    _internal_end_user,
    _internal_publication,
    _publication,
    _require_account,
    _require_actor,
    _require_explore_account,
    _trigger_publication,
)


@dataclass(frozen=True)
class StartRequest:
    run: Run
    inputs: str
    conversation_id: str
    parent_message_id: str
    query: str
    execution_mode: str
    root_node_id: str
    trigger_delivery_id: str
    effective_invoke: str
    parsed_extras: dict[str, JsonValue]
    conn_ctx: ConnectionExecutionContext | None
    top_files: list[dict[str, Any]]
    parsed_inputs: dict[str, Any]

    @property
    def isolated(self) -> bool:
        return self.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES or self.single_step

    @property
    def single_step(self) -> bool:
        return self.execution_mode == RuntimeExecutionMode.SINGLE_STEP

    @property
    def is_draft(self) -> bool:
        return self.isolated or self.execution_mode == RuntimeExecutionMode.DRAFT


@dataclass(frozen=True)
class Admission:
    workflow: Workflow
    actor_user_id: str
    created_by_role: CreatorUserRole
    triggered_from: WorkflowRunTriggeredFrom
    invoke_from_enum: ModelInvokeFrom
    conv_from_source: ConversationFromSource
    from_end_user_id: str | None
    from_account_id: str | None
    app_log_created_from: WorkflowAppLogCreatedFrom | None = None
    web_passport_actor: EndUser | None = None
    pipeline_context: dict[str, Any] | None = None


def parse_start(
    run: Run,
    inputs: str,
    conversation_id: str,
    parent_message_id: str,
    query: str,
    execution_mode: str,
    root_node_id: str,
    invoke_from: str,
    trigger_delivery_id: str,
    files_json: str,
    connection_context_json: str,
    extras_json: str,
) -> StartRequest:
    """Validate untrusted invocation fields before acquiring database locks."""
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
    parsed_inputs = json.loads(inputs or "{}")
    if "__single_container_run__" in parsed_inputs:
        raise ValueError("Reserved workflow input")
    raw_top_files = json.loads(files_json or "[]")
    if not isinstance(raw_top_files, list) or len(raw_top_files) > 32:
        raise ValueError("Invalid workflow files_json")
    top_files: list[dict[str, Any]] = [item for item in raw_top_files if isinstance(item, dict)]

    return StartRequest(
        run,
        inputs,
        conversation_id,
        parent_message_id,
        query,
        execution_mode,
        root_node_id,
        trigger_delivery_id,
        effective_invoke,
        parsed_extras,
        conn_ctx,
        top_files,
        parsed_inputs,
    )


def _lock_trigger(session: Session, req: StartRequest) -> WorkflowTriggerLog:
    """Lock the original trigger delivery and reject changed owners or duplicate claims."""
    if not req.trigger_delivery_id or not req.root_node_id:
        raise UnsupportedWorkflowError("Trigger runs require trigger_delivery_id and root_node_id")
    trigger_log = session.scalar(
        select(WorkflowTriggerLog)
        .where(
            WorkflowTriggerLog.id == req.trigger_delivery_id,
            WorkflowTriggerLog.tenant_id == req.run.revision.tenant_id,
            WorkflowTriggerLog.app_id == req.run.revision.app_id,
            WorkflowTriggerLog.workflow_id == req.run.revision.revision_id,
        )
        .with_for_update()
    )
    if trigger_log is None:
        raise MissingPublicationError("Trigger delivery unavailable")
    if trigger_log.status != WorkflowTriggerStatus.RUNNING or (
        trigger_log.workflow_run_id is not None and trigger_log.workflow_run_id != req.run.run_id
    ):
        raise RunConflictError("Trigger delivery already consumed")
    if trigger_log.root_node_id and trigger_log.root_node_id != req.root_node_id:
        raise MissingPublicationError("Trigger root node mismatch")
    if trigger_log.created_by != req.run.end_user_id:
        raise MissingPublicationError("Trigger actor mismatch")

    return trigger_log


def admit(session: Session, req: StartRequest) -> Admission:
    """Lock one permitted revision and derive both workflow and conversation identities."""
    if req.run.internal_source == "pipeline":
        return _pipeline(session, req)
    if req.run.internal_source and req.run.internal_source != "preview":
        return _internal(session, req)
    if req.run.evaluation_task_id:
        return _evaluation(session, req)
    if req.is_draft:
        return _draft(session, req)
    if req.effective_invoke == InvokeFrom.TRIGGER:
        return _trigger(session, req)
    if req.effective_invoke == InvokeFrom.WEB_APP:
        return _web(session, req)
    if req.effective_invoke == InvokeFrom.EXPLORE:
        return _explore(session, req)
    if req.effective_invoke == InvokeFrom.OPENAPI:
        return _openapi(session, req)
    if req.effective_invoke == InvokeFrom.SERVICE_API:
        return _service(session, req)
    raise UnsupportedWorkflowError("Unsupported invoke_from")


def _pipeline(session: Session, req: StartRequest) -> Admission:
    from repositories.pipeline_runtime import pipeline_inputs

    workflow = _internal_publication(session, req.run.revision, req.run.internal_source, lock=True)
    if (workflow.version == Workflow.VERSION_DRAFT) != req.is_draft or req.run.internal_actor_role != "account":
        raise UnsupportedWorkflowError("Incorrect pipeline invocation")
    account = _require_account(session, req.run.revision, req.run.end_user_id)
    pipeline_context = pipeline_inputs(
        session,
        workflow,
        req.root_node_id,
        req.parsed_extras,
        req.single_step or (req.execution_mode in SINGLE_CONTAINER_EXECUTION_MODES),
    )
    actor_user_id = account.id
    created_by_role = CreatorUserRole.ACCOUNT
    triggered_from = (
        WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING
        if pipeline_context["invoke_from"] == "debugger"
        else WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN
    )
    invoke_from_enum = ModelInvokeFrom.DEBUGGER if req.is_draft else ModelInvokeFrom.SERVICE_API
    conv_from_source = ConversationFromSource.CONSOLE
    from_end_user_id = None
    from_account_id = account.id
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        pipeline_context=pipeline_context,
    )


def _internal(session: Session, req: StartRequest) -> Admission:
    if req.is_draft or req.effective_invoke != req.run.internal_source or req.root_node_id or req.conn_ctx is not None:
        raise UnsupportedWorkflowError("Invalid internal workflow invocation")
    workflow = _internal_publication(session, req.run.revision, req.run.internal_source, lock=True)
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.SERVICE_API
    if req.run.internal_actor_role == UserFrom.ACCOUNT:
        account = _require_account(session, req.run.revision, req.run.end_user_id)
        actor_user_id = account.id
        created_by_role = CreatorUserRole.ACCOUNT
        conv_from_source = ConversationFromSource.CONSOLE
        from_end_user_id = None
        from_account_id = account.id
    else:
        internal_actor = _internal_end_user(session, req.run.revision, req.run.end_user_id, req.run.internal_source)
        actor_user_id = internal_actor.session_id
        created_by_role = CreatorUserRole.END_USER
        conv_from_source = ConversationFromSource.API
        from_end_user_id = req.run.end_user_id
        from_account_id = None
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
    )


def _evaluation(session: Session, req: StartRequest) -> Admission:
    if req.is_draft or req.effective_invoke != InvokeFrom.SERVICE_API or req.root_node_id or req.conn_ctx is not None:
        raise UnsupportedWorkflowError("Invalid evaluation scope")
    workflow = _evaluation_publication(session, req.run.revision, req.run.end_user_id, lock=True)
    actor_user_id = req.run.end_user_id
    created_by_role = CreatorUserRole.ACCOUNT
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.SERVICE_API
    conv_from_source = ConversationFromSource.CONSOLE
    from_end_user_id = None
    from_account_id = req.run.end_user_id
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
    )


def _draft(session: Session, req: StartRequest) -> Admission:
    workflow = _draft_publication(session, req.run.revision, lock=True)
    if req.run.internal_source == "preview":
        from repositories.preview_runtime import preview_owner

        preview_owner(session, req.run, req.root_node_id)
    account = _require_account(session, req.run.revision, req.run.end_user_id)
    actor_user_id = account.id
    created_by_role = CreatorUserRole.ACCOUNT
    triggered_from = WorkflowRunTriggeredFrom.DEBUGGING
    invoke_from_enum = ModelInvokeFrom.DEBUGGER
    conv_from_source = ConversationFromSource.CONSOLE
    from_end_user_id = None
    from_account_id = account.id
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
    )


def _trigger(session: Session, req: StartRequest) -> Admission:
    trigger_log = _lock_trigger(session, req)
    workflow = _trigger_publication(session, req.run.revision, lock=True)
    trigger_nodes = {
        n.get("id"): n.get("data", {}).get("type")
        for n in json.loads(workflow.graph).get("nodes", [])
        if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE and isinstance(n.get("data"), dict)
    }
    root_type = trigger_nodes.get(req.root_node_id)
    if not isinstance(root_type, str) or not is_trigger_node_type(root_type):
        raise MissingPublicationError("Trigger root node unavailable")
    if trigger_log.created_by_role == CreatorUserRole.ACCOUNT:
        account = _require_account(session, req.run.revision, req.run.end_user_id)
        actor_user_id = account.id
        created_by_role = CreatorUserRole.ACCOUNT
        from_end_user_id = None
        from_account_id = account.id
    else:
        actor = _require_actor(
            session,
            req.run.revision,
            req.run.end_user_id,
            allowed_types=(EndUserType.TRIGGER, EndUserType.SERVICE_API, EndUserType.BROWSER),
        )
        actor_user_id = actor.session_id
        created_by_role = CreatorUserRole.END_USER
        from_end_user_id = req.run.end_user_id
        from_account_id = None
    triggered_from = _TRIGGER_TYPE_MAP.get(str(trigger_log.trigger_type), WorkflowRunTriggeredFrom.WEBHOOK)
    invoke_from_enum = ModelInvokeFrom.TRIGGER
    conv_from_source = ConversationFromSource.API
    app_log_created_from = WorkflowAppLogCreatedFrom.SERVICE_API
    trigger_log.workflow_run_id = req.run.run_id
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        app_log_created_from,
    )


def _web(session: Session, req: StartRequest) -> Admission:
    web_passport_actor = None
    workflow = _publication(session, req.run.revision, lock=True, invoke_from=InvokeFrom.WEB_APP)
    if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED:
        from models.account import AccountStatus
        from repositories.end_user_execution_lock import lock_end_user

        locked_actor = lock_end_user(
            session,
            tenant_id=req.run.revision.tenant_id,
            app_id=req.run.revision.app_id,
            end_user_id=req.run.end_user_id,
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
        actor = _require_actor(session, req.run.revision, req.run.end_user_id, allowed_types=(EndUserType.BROWSER,))
    actor_user_id = actor.session_id
    created_by_role = CreatorUserRole.END_USER
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.WEB_APP
    conv_from_source = ConversationFromSource.API
    from_end_user_id = req.run.end_user_id
    from_account_id = None
    app_log_created_from = WorkflowAppLogCreatedFrom.WEB_APP
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        app_log_created_from,
        web_passport_actor,
    )


def _explore(session: Session, req: StartRequest) -> Admission:
    workflow = _publication(session, req.run.revision, lock=True, invoke_from=InvokeFrom.EXPLORE)
    account = _require_explore_account(session, req.run.revision, req.run.end_user_id)
    actor_user_id = account.id
    created_by_role = CreatorUserRole.ACCOUNT
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.EXPLORE
    conv_from_source = ConversationFromSource.CONSOLE
    from_end_user_id = None
    from_account_id = account.id
    app_log_created_from = WorkflowAppLogCreatedFrom.INSTALLED_APP
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        app_log_created_from,
    )


def _openapi(session: Session, req: StartRequest) -> Admission:
    workflow = _publication(session, req.run.revision, lock=True, invoke_from=InvokeFrom.OPENAPI)
    maybe_account = session.scalar(
        select(Account)
        .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
        .where(TenantAccountJoin.tenant_id == req.run.revision.tenant_id, Account.id == req.run.end_user_id)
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
            req.run.revision,
            req.run.end_user_id,
            allowed_types=(EndUserType.OPENAPI, EndUserType.SERVICE_API, EndUserType.BROWSER),
        )
        actor_user_id = actor.session_id
        created_by_role = CreatorUserRole.END_USER
        conv_from_source = ConversationFromSource.API
        from_end_user_id = req.run.end_user_id
        from_account_id = None
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.OPENAPI
    app_log_created_from = WorkflowAppLogCreatedFrom.OPENAPI
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        app_log_created_from,
    )


def _service(session: Session, req: StartRequest) -> Admission:
    workflow = _publication(session, req.run.revision, lock=True, invoke_from=InvokeFrom.SERVICE_API)
    actor = _require_actor(
        session,
        req.run.revision,
        req.run.end_user_id,
        allowed_types=(EndUserType.SERVICE_API, EndUserType.MCP),
    )
    actor_user_id = actor.session_id
    created_by_role = CreatorUserRole.END_USER
    triggered_from = WorkflowRunTriggeredFrom.APP_RUN
    invoke_from_enum = ModelInvokeFrom.SERVICE_API
    conv_from_source = ConversationFromSource.API
    from_end_user_id = req.run.end_user_id
    from_account_id = None
    app_log_created_from = WorkflowAppLogCreatedFrom.SERVICE_API
    return Admission(
        workflow,
        actor_user_id,
        created_by_role,
        triggered_from,
        invoke_from_enum,
        conv_from_source,
        from_end_user_id,
        from_account_id,
        app_log_created_from,
    )
