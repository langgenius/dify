"""Shared actor, revision and workflow run predicates for a caller-owned SQL session."""

from datetime import timedelta

from dify_runner_core.constants import (
    ToolProviderKind,
)
from dify_runner_core.triggers import (
    TRIGGER_PLUGIN_NODE_TYPE,
    TRIGGER_SCHEDULE_NODE_TYPE,
    TRIGGER_WEBHOOK_NODE_TYPE,
)
from sqlalchemy import ColumnElement, exists, or_, select, update
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import (
    InvokeFrom,
)
from enums import WorkflowKind
from enums.creator import CreatorUserRole
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.account import Account, TenantAccountJoin
from models.enums import (
    AppStatus,
    EndUserType,
    WorkflowRunTriggeredFrom,
)
from models.model import App, AppMode, EndUser, InstalledApp, Message
from models.trigger import AppTrigger, WorkflowTriggerLog
from models.workflow import (
    Workflow,
    WorkflowDraftVariable,
    WorkflowRun,
    WorkflowRunRoute,
    WorkflowType,
)
from repositories.app_definition_query_repository import load_published_workflow
from repositories.conversation_access import conversation_messages
from services.app_runtime import (
    MissingPublicationError,
    Revision,
    Run,
    RunConflictError,
    RunnerOwner,
    UnsupportedWorkflowError,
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


def run_owner(run: Run):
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


def run_message_scope(run: Run) -> tuple[ColumnElement[bool], ...]:
    """Messages inherit their tenant from the current application."""
    return (
        Message.workflow_run_id == run.run_id,
        Message.app_id == run.revision.app_id,
        Message.app_id.in_(select(App.id).where(App.tenant_id == run.revision.tenant_id)),
    )


def require_run_message(session: Session, run: Run, conversation_id: str) -> str:
    """Check the live attempt and its conversation in the caller's transaction."""
    active_snapshot(session, run)
    linked = session.scalar(
        conversation_messages(
            tenant_id=run.revision.tenant_id, app_id=run.revision.app_id, conversation_id=conversation_id
        )
        .with_only_columns(Message.id)
        .where(Message.workflow_run_id == run.run_id)
    )
    if linked is None:
        raise MissingPublicationError("Conversation unavailable")
    return linked


def active_snapshot(session: Session, run: Run):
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
            *run_owner(run),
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


def attempt_route(run: Run):
    """Scope mutable route data to the current attempt, including after resume."""
    return (
        WorkflowRunRoute.workflow_run_id == run.run_id,
        WorkflowRunRoute.tenant_id == run.revision.tenant_id,
        WorkflowRunRoute.app_id == run.revision.app_id,
        WorkflowRunRoute.task_id == run.task_id,
    )


def upsert_route(session: Session, run: Run, owner: RunnerOwner | None, *, trace_context: str | None = None) -> None:
    """Persist current standalone attempt ownership atomically with the run state transition."""

    from dify_app_proto.routing.v1 import routing_pb2 as routing

    from repositories.workflow_run_route_repository import upsert_route_in_session

    route = routing.RunRoute(
        run_id=run.run_id,
        tenant_id=run.revision.tenant_id,
        app_id=run.revision.app_id,
        revision_id=run.revision.revision_id,
        generation=run.revision.generation,
        task_id=run.task_id,
        attempt_id=run.attempt_id,
        target=routing.RunnerEndpoint(
            endpoint=owner.endpoint, runner_id=owner.runner_id, runner_epoch=owner.runner_epoch
        )
        if owner
        else None,
    )
    if not upsert_route_in_session(
        session, route=route, backend_name="standalone", expected_runner_epoch=0, previous_task_id=""
    ):
        raise RunConflictError("Run route scope mismatch")
    # The runner enforces a hard timeout even if disconnected. Allow an extra
    # minute for final delivery. Legacy runners have no known upper bound.
    deadline = (
        naive_utc_now() + timedelta(seconds=owner.timeout_seconds + 60) if owner and owner.timeout_seconds else None
    )
    stmt = update(WorkflowRunRoute).where(*attempt_route(run)).values(execution_deadline=deadline)
    if not run.attempt_id:
        stmt = stmt.values(trace_context=trace_context)
    session.execute(stmt)
