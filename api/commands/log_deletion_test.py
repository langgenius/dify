"""Operator-only commands shipped on build/test-log-del."""

import json
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import click
from sqlalchemy import func, inspect, select

from core.db.session_factory import create_session, get_session_maker
from domain.log_deletion import (
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionActorType,
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    WorkflowLogDeletionFilters,
    log_deletion_kind_for_app_mode,
)
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from libs.datetime_utils import naive_utc_now
from models import AppLogDeletionTask, AppMode, UploadFile
from repositories.log_deletion.gray_schema import external_agent_tables_available, find_gray_app
from repositories.log_deletion.gray_scope import init_gray_table, resolve_seed_user_id
from repositories.log_deletion.gray_seed import (
    MAX_MESSAGES_PER_CONVERSATION,
    MAX_NODES_PER_RUN,
    MAX_SEED_COUNT,
    MAX_SPREAD_HOURS,
    seed_gray_logs,
    validate_gray_seed,
)
from services.log_deletion.contracts import CreateLogDeletionTaskCommand, LogDeletionTaskRecord
from services.log_deletion.errors import LogDeletionError


@click.group("log-deletion-test")
@click.option("--tenant-id", type=click.UUID, envvar="LOG_DEL_TEST_TENANT_ID")
@click.option("--app-id", type=click.UUID, envvar="LOG_DEL_TEST_APP_ID")
@click.pass_context
def log_deletion_test(ctx: click.Context, tenant_id: UUID | None, app_id: UUID | None) -> None:
    """Exercise log deletion against synthetic data in a dedicated test app."""
    if ctx.invoked_subcommand != "init-db":
        if not tenant_id or not app_id:
            raise click.UsageError("Specify --tenant-id and --app-id before the subcommand.")
        ctx.obj = (str(tenant_id), str(app_id))


@log_deletion_test.command("init-db")
@click.option("--apply", is_flag=True, help="Create only the gray task table and its indexes.")
def init_db(apply: bool) -> None:
    """Check schema compatibility without advancing Alembic or changing existing tables."""
    with get_session_maker().begin() as session:
        external_agents = external_agent_tables_available(session)
        connection = session.connection()
        if apply:
            init_gray_table(connection)
        table = AppLogDeletionTask.__tablename__
        click.echo(f"table={table} exists={inspect(connection).has_table(table)} external_agents={external_agents}")


def _mode(tenant_id: str, app_id: str) -> AppMode:
    """Read only the app mode. Reject unknown or cross-workspace targets before any write."""
    with create_session() as session:
        if not inspect(session.connection()).has_table(AppLogDeletionTask.__tablename__):
            raise click.ClickException("Run log-deletion-test init-db --apply first.")
        app = find_gray_app(session, workspace_id=tenant_id, app_id=app_id)
        mode = app.mode if app is not None else None
    if mode is None:
        raise click.ClickException("Unknown app in this workspace.")
    return mode


@log_deletion_test.command("seed")
@click.option("--count", type=click.IntRange(1, MAX_SEED_COUNT), default=101, show_default=True)
@click.option("--days-ago", type=click.IntRange(1, 365), default=2, show_default=True)
@click.option(
    "--messages-per-conversation", type=click.IntRange(1, MAX_MESSAGES_PER_CONVERSATION), default=1, show_default=True
)
@click.option("--nodes-per-run", type=click.IntRange(1, MAX_NODES_PER_RUN), default=1, show_default=True)
@click.option(
    "--spread-hours",
    type=click.IntRange(0, MAX_SPREAD_HOURS),
    default=0,
    show_default=True,
    help="Spread timestamps backwards from --days-ago.",
)
@click.option("--with-details", is_flag=True, help="Include feedback, annotations and agent thoughts where applicable.")
@click.option("--with-files", is_flag=True, help="Add fake upload metadata without writing any blobs.")
@click.option("--apply", is_flag=True)
@click.pass_obj
def seed(
    target: tuple[str, str],
    count: int,
    days_ago: int,
    messages_per_conversation: int,
    nodes_per_run: int,
    spread_hours: int,
    with_details: bool,
    with_files: bool,
    apply: bool,
) -> None:
    """Validate the plan before any insert. With --apply, write one group in a single transaction."""
    tenant_id, app_id = target
    mode = _mode(tenant_id, app_id)
    try:
        rows = validate_gray_seed(
            mode,
            count=count,
            with_files=with_files,
            messages_per_conversation=messages_per_conversation,
            nodes_per_run=nodes_per_run,
            spread_hours=spread_hours,
            with_details=with_details,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    created_at = (naive_utc_now() - timedelta(days=days_ago)).replace(microsecond=0)
    earliest = created_at - timedelta(hours=spread_hours if count > 1 else 0)
    click.echo(
        f"tenant={tenant_id} app={app_id} mode={mode} count={count} rows={rows} "
        f"start={earliest.isoformat()}Z end={created_at.isoformat()}Z files={with_files} details={with_details} "
        f"messages_per_conversation={messages_per_conversation} nodes_per_run={nodes_per_run}"
    )
    if not apply:
        click.echo("Dry run. Use --apply to insert synthetic rows.")
        return
    session_id = f"logdel-test-{uuid4().hex}"
    end_user_id = seed_gray_logs(
        get_session_maker(),
        tenant_id=tenant_id,
        app_id=app_id,
        count=count,
        session_id=session_id,
        created_at=created_at,
        with_files=with_files,
        messages_per_conversation=messages_per_conversation,
        nodes_per_run=nodes_per_run,
        spread_hours=spread_hours,
        with_details=with_details,
    )
    click.echo(f"session_id={session_id} end_user_id={end_user_id}")


def _filters(kind: LogDeletionKind, user_id: str) -> LogDeletionFilters:
    """Select all timestamps of a single CLI-generated user, including spread-out logs."""
    start = datetime(2000, 1, 1)
    end = naive_utc_now()
    if kind == LogDeletionKind.WORKFLOW:
        return WorkflowLogDeletionFilters(start, end, status=None, end_user_ids=(user_id,))
    if kind == LogDeletionKind.AGENT:
        return AgentLogDeletionFilters(start, end, end_user_ids=(user_id,))
    return ConversationLogDeletionFilters(start, end, ConversationAnnotationFilter.ALL, end_user_ids=(user_id,))


def _report(task: LogDeletionTaskRecord) -> None:
    """Print only non-sensitive progress, including the audit ID needed to resume a lost worker."""
    with create_session() as session:
        expiry = session.scalar(
            select(AppLogDeletionTask.lease_expires_at).where(AppLogDeletionTask.id == task.task_id)
        )
        remaining = (
            session.scalar(
                select(func.count())
                .select_from(UploadFile)
                .where(
                    UploadFile.tenant_id == task.tenant_id,
                    UploadFile.created_by_role == CreatorUserRole.END_USER,
                    UploadFile.created_by.in_(task.filters.end_user_ids),
                    UploadFile.key.startswith("gray-log-deletion/"),
                )
            )
            if task.actor_type == LogDeletionActorType.GRAY_CLI
            else None
        )
    click.echo(
        json.dumps(
            {
                "task_id": task.task_id,
                "status": task.status,
                "attempt": task.attempt,
                "estimated": task.estimated_count,
                "deleted": task.deleted_log_count,
                "rows": task.deleted_row_count,
                "skipped": task.skipped_count,
                "remaining_test_uploads": remaining,
                "lease_expires_at": expiry.isoformat() + "Z" if expiry else None,
                "error_code": task.error_code,
                "cancel_requested": task.cancel_requested,
                "updated_at": task.updated_at.isoformat() + "Z",
            }
        )
    )


@log_deletion_test.command("run")
@click.option("--session-id", required=True, help="Exact session_id printed by seed.")
@click.option("--apply", is_flag=True, help="After preview, create and execute a scoped task.")
@click.option("--enqueue", is_flag=True, help="Use the log_deletion_gray Celery worker instead of this process.")
@click.pass_obj
def run(target: tuple[str, str], session_id: str, apply: bool, enqueue: bool) -> None:
    """Preview one synthetic batch. Writes require --apply and a positive preview count."""
    tenant_id, app_id = target
    mode = _mode(tenant_id, app_id)
    kind = log_deletion_kind_for_app_mode(mode)
    tasks = application_services().log_deletion_tasks
    try:
        user_id = resolve_seed_user_id(get_session_maker(), tenant_id=tenant_id, app_id=app_id, session_id=session_id)
        filters = _filters(kind, user_id)
        preview = tasks.preview_logs(tenant_id=tenant_id, app_id=app_id, app_mode=mode, log_kind=kind, filters=filters)
        click.echo(
            f"tenant={tenant_id} app={app_id} kind={kind} log_count={preview.log_count} row_count={preview.row_count}"
        )
        if not apply:
            return
        if not preview.log_count:
            raise click.ClickException("Empty or timed-out preview. No task created.")
        task = tasks.create_task(
            CreateLogDeletionTaskCommand(
                tenant_id=tenant_id,
                app_id=app_id,
                app_mode=mode,
                log_kind=kind,
                filters=filters,
                actor_type=LogDeletionActorType.GRAY_CLI,
                requested_by=user_id,
                estimated_count=preview.log_count,
            ),
            dispatch=enqueue,
        )
        _report(task)
        if not enqueue:
            task = tasks.run_gray_task(tenant_id=tenant_id, app_id=app_id, task_id=task.task_id)
            _report(task)
            if task.status != LogDeletionStatus.COMPLETED:
                raise click.ClickException("Task did not complete. Inspect its status before resuming.")
    except LogDeletionError as exc:
        raise click.ClickException(str(exc)) from exc


@log_deletion_test.command("task")
@click.argument("task_id", type=click.UUID)
@click.option("--action", type=click.Choice(["status", "resume", "cancel"]), default="status")
@click.option("--apply", is_flag=True)
@click.pass_obj
def inspect_task(
    target: tuple[str, str], task_id: UUID, action: Literal["status", "resume", "cancel"], apply: bool
) -> None:
    """Inspect a task or explicitly resume the FIFO head or request cancellation."""
    tenant_id, app_id = target
    tasks = application_services().log_deletion_tasks
    if action != "status" and not apply:
        raise click.UsageError("Use --apply to resume or cancel.")
    operation = {"status": tasks.get_task, "resume": tasks.run_gray_task, "cancel": tasks.cancel_task}[action]
    try:
        _report(operation(tenant_id=tenant_id, app_id=app_id, task_id=str(task_id)))
    except LogDeletionError as exc:
        raise click.ClickException(str(exc)) from exc
