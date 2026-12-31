import datetime
import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import click
from flask import Flask, current_app
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from enums import CloudPlan
from extensions.ext_storage import Storage
from graphon.model_runtime.utils.encoders import jsonable_encoder
from models.account import Tenant
from models.model import (
    App,
    AppAnnotationHitHistory,
    Conversation,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageChain,
    MessageFeedback,
    MessageFile,
)
from models.web import SavedMessage
from models.workflow import WorkflowAppLog, WorkflowNodeExecutionModel
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.feature_service import FeatureService

logger = logging.getLogger(__name__)


type MessageRelatedRecord = (
    MessageFeedback
    | MessageFile
    | MessageAnnotation
    | MessageChain
    | MessageAgentThought
    | AppAnnotationHitHistory
    | SavedMessage
)
"""A row from any message-related table the cleanup service backs up and deletes.

These models share the same ``id`` primary key but have no common declarative
base declaring it, so the union states the row shape once instead of widening
every use site to ``object``.
"""


_MESSAGE_RELATED_TABLES: tuple[tuple[type[Any], str], ...] = (
    (MessageFeedback, "message_feedbacks"),
    (MessageFile, "message_files"),
    (MessageAnnotation, "message_annotations"),
    (MessageChain, "message_chains"),
    (MessageAgentThought, "message_agent_thoughts"),
    (AppAnnotationHitHistory, "app_annotation_hit_histories"),
    (SavedMessage, "saved_messages"),
)


@dataclass(slots=True)
class _RelatedTableBackup:
    model: type[Any]
    table_name: str
    record_ids: list[str]
    payload: bytes | None


class ClearFreePlanTenantExpiredLogs:
    @staticmethod
    def _serialize_record(record: MessageRelatedRecord | WorkflowNodeExecutionModel) -> dict[str, object]:
        if hasattr(record, "to_dict"):
            return record.to_dict()  # type: ignore[no-any-return]

        table = getattr(record, "__table__", None)
        columns = getattr(table, "columns", None)
        if columns is None:
            raise TypeError(f"Unsupported record type for serialization: {type(record)!r}")

        record_dict: dict[str, object] = {}
        for column in columns:
            record_dict[column.name] = getattr(record, column.name)
        return record_dict

    @classmethod
    def _serialize_related_record(cls, record: MessageRelatedRecord) -> bytes:
        return json.dumps(jsonable_encoder(cls._serialize_record(record))).encode("utf-8")

    @classmethod
    def _collect_message_related_backups(
        cls,
        session: Session,
        batch_message_ids: list[str],
        *,
        serialize_record: Callable[[MessageRelatedRecord], bytes] | None = None,
    ) -> list[_RelatedTableBackup]:
        if not batch_message_ids:
            return []

        serializer = serialize_record if serialize_record is not None else cls._serialize_related_record
        backups: list[_RelatedTableBackup] = []
        for model, table_name in _MESSAGE_RELATED_TABLES:
            records = session.scalars(
                select(model).where(
                    model.message_id.in_(batch_message_ids),  # type: ignore
                )
            ).all()
            if len(records) == 0:
                continue

            record_ids = [record.id for record in records]
            record_payloads: list[bytes] = []
            for record in records:
                try:
                    record_payloads.append(serializer(record))
                except Exception:
                    logger.exception("Failed to transform %s record: %s", table_name, record.id)
                    continue
            payload = b"[" + b",".join(record_payloads) + b"]" if record_payloads else None
            backups.append(
                _RelatedTableBackup(model=model, table_name=table_name, record_ids=record_ids, payload=payload)
            )
        return backups

    @staticmethod
    def _has_remaining_message_related_records(session: Session, batch_message_ids: list[str]) -> bool:
        for model, _table_name in _MESSAGE_RELATED_TABLES:
            record = session.scalars(
                select(model)
                .where(
                    model.message_id.in_(batch_message_ids),  # type: ignore
                )
                .limit(1)
            ).first()
            if record is not None:
                return True
        return False

    @staticmethod
    def _save_message_related_backups(
        tenant_id: str, backups: list[_RelatedTableBackup], storage_service: Storage
    ) -> None:
        for backup in backups:
            if backup.payload is None:
                continue
            try:
                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/{backup.table_name}/{datetime.datetime.now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    backup.payload,
                )
            except Exception:
                logger.exception("Failed to save %s records", backup.table_name)

    @staticmethod
    def _delete_message_related_backups(session: Session, tenant_id: str, backups: list[_RelatedTableBackup]) -> None:
        for backup in backups:
            session.execute(
                delete(backup.model)
                .where(
                    backup.model.id.in_(backup.record_ids),  # type: ignore
                )
                .execution_options(synchronize_session=False)
            )
            click.echo(
                click.style(
                    f"[{datetime.datetime.now()}] Processed {len(backup.record_ids)} "
                    f"{backup.table_name} records for tenant {tenant_id}"
                )
            )

    @classmethod
    def process_tenant(
        cls,
        flask_app: Flask,
        tenant_id: str,
        days: int,
        batch: int,
        *,
        session_factory: sessionmaker[Session],
        storage_service: Storage,
        now: Callable[[], datetime.datetime] = datetime.datetime.now,
    ):
        with flask_app.app_context():
            with session_factory() as session:
                app_ids = list(session.scalars(select(App.id).where(App.tenant_id == tenant_id)).all())

            while True:
                cutoff = now() - datetime.timedelta(days=days)
                with session_factory() as session:
                    messages = session.scalars(
                        select(Message)
                        .where(
                            Message.app_id.in_(app_ids),
                            Message.created_at < cutoff,
                        )
                        .limit(batch)
                    ).all()
                    if len(messages) == 0:
                        break
                    message_payload = json.dumps(
                        jsonable_encoder(
                            [message.to_dict(session=session) for message in messages],
                        ),
                    ).encode("utf-8")
                    message_ids = [message.id for message in messages]

                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/messages/{now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    message_payload,
                )

                while True:
                    with session_factory() as session:
                        related_backups = cls._collect_message_related_backups(session, message_ids)
                    cls._save_message_related_backups(tenant_id, related_backups, storage_service)

                    with session_factory() as session, session.begin():
                        session.autoflush = False
                        cls._delete_message_related_backups(session, tenant_id, related_backups)
                        if cls._has_remaining_message_related_records(session, message_ids):
                            continue
                        session.execute(
                            delete(Message)
                            .where(Message.id.in_(message_ids))
                            .execution_options(synchronize_session=False)
                        )

                    break

                click.echo(click.style(f"[{now()}] Processed {len(message_ids)} messages for tenant {tenant_id} "))

            while True:
                cutoff = now() - datetime.timedelta(days=days)
                with session_factory() as session:
                    conversations = session.scalars(
                        select(Conversation)
                        .where(
                            Conversation.app_id.in_(app_ids),
                            Conversation.updated_at < cutoff,
                        )
                        .limit(batch)
                    ).all()
                    if len(conversations) == 0:
                        break
                    conversation_payload = json.dumps(
                        jsonable_encoder(
                            [conversation.to_dict(session=session) for conversation in conversations],
                        ),
                    ).encode("utf-8")
                    conversation_ids = [conversation.id for conversation in conversations]

                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/conversations/{now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    conversation_payload,
                )

                with session_factory() as session, session.begin():
                    session.autoflush = False
                    session.execute(
                        delete(Conversation)
                        .where(Conversation.id.in_(conversation_ids))
                        .execution_options(synchronize_session=False)
                    )

                click.echo(
                    click.style(f"[{now()}] Processed {len(conversation_ids)} conversations for tenant {tenant_id}")
                )

            # Process expired workflow node executions with backup
            node_execution_repo = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
                session_factory
            )
            before_date = now() - datetime.timedelta(days=days)
            total_deleted = 0

            while True:
                # Get a batch of expired executions for backup
                workflow_node_executions = node_execution_repo.get_expired_executions_batch(
                    tenant_id=tenant_id,
                    before_date=before_date,
                    batch_size=batch,
                )

                if len(workflow_node_executions) == 0:
                    break

                # Save workflow node executions to storage
                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/workflow_node_executions/{now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    json.dumps(
                        jsonable_encoder(
                            [
                                cls._serialize_record(workflow_node_execution)
                                for workflow_node_execution in workflow_node_executions
                            ]
                        ),
                    ).encode("utf-8"),
                )

                # Extract IDs for deletion
                workflow_node_execution_ids = [
                    workflow_node_execution.id for workflow_node_execution in workflow_node_executions
                ]

                # Delete the backed up executions
                deleted_count = node_execution_repo.delete_executions_by_ids(workflow_node_execution_ids)
                total_deleted += deleted_count

                click.echo(
                    click.style(
                        f"[{now()}] Processed {len(workflow_node_execution_ids)}"
                        f" workflow node executions for tenant {tenant_id}"
                    )
                )

                # If we got fewer than the batch size, we're done
                if len(workflow_node_executions) < batch:
                    break

            # Process expired workflow runs with backup
            workflow_run_repo = WorkflowRepositoryFactory.create_api_workflow_run_repository(session_factory)
            before_date = now() - datetime.timedelta(days=days)
            total_deleted = 0

            while True:
                # Get a batch of expired workflow runs for backup
                workflow_runs = workflow_run_repo.get_expired_runs_batch(
                    tenant_id=tenant_id,
                    before_date=before_date,
                    batch_size=batch,
                )

                if len(workflow_runs) == 0:
                    break

                # Save workflow runs to storage
                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/workflow_runs/{now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    json.dumps(
                        jsonable_encoder(
                            [workflow_run.to_dict() for workflow_run in workflow_runs],
                        ),
                    ).encode("utf-8"),
                )

                # Extract IDs for deletion
                workflow_run_ids = [workflow_run.id for workflow_run in workflow_runs]

                # Delete the backed up workflow runs
                deleted_count = workflow_run_repo.delete_runs_by_ids(workflow_run_ids)
                total_deleted += deleted_count

                click.echo(
                    click.style(f"[{now()}] Processed {len(workflow_run_ids)} workflow runs for tenant {tenant_id}")
                )

                # If we got fewer than the batch size, we're done
                if len(workflow_runs) < batch:
                    break

            while True:
                cutoff = now() - datetime.timedelta(days=days)
                with session_factory() as session:
                    workflow_app_logs = session.scalars(
                        select(WorkflowAppLog)
                        .where(
                            WorkflowAppLog.tenant_id == tenant_id,
                            WorkflowAppLog.created_at < cutoff,
                        )
                        .limit(batch)
                    ).all()
                    if len(workflow_app_logs) == 0:
                        break
                    workflow_app_log_payload = json.dumps(
                        jsonable_encoder(
                            [workflow_app_log.to_dict() for workflow_app_log in workflow_app_logs],
                        ),
                    ).encode("utf-8")
                    workflow_app_log_ids = [workflow_app_log.id for workflow_app_log in workflow_app_logs]

                storage_service.save(
                    f"free_plan_tenant_expired_logs/"
                    f"{tenant_id}/workflow_app_logs/{now().strftime('%Y-%m-%d')}"
                    f"-{time.time()}.json",
                    workflow_app_log_payload,
                )

                with session_factory() as session, session.begin():
                    session.autoflush = False
                    session.execute(
                        delete(WorkflowAppLog)
                        .where(WorkflowAppLog.id.in_(workflow_app_log_ids))
                        .execution_options(synchronize_session=False)
                    )

                click.echo(
                    click.style(
                        f"[{now()}] Processed {len(workflow_app_log_ids)} workflow app logs for tenant {tenant_id}"
                    )
                )

    @classmethod
    def process(
        cls,
        days: int,
        batch: int,
        tenant_ids: list[str],
        *,
        session_factory: sessionmaker[Session],
        storage_service: Storage,
        flask_app: Flask | None = None,
        executor: ThreadPoolExecutor | None = None,
        plan_lookup: Callable[[str], CloudPlan | None] | None = None,
        now: Callable[[], datetime.datetime] | None = None,
    ):
        """
        Clear free plan tenant expired logs.
        """
        resolved_flask_app = flask_app or current_app._get_current_object()  # type: ignore[attr-defined]
        resolved_now = now if now is not None else datetime.datetime.now
        resolved_plan_lookup = plan_lookup if plan_lookup is not None else FeatureService.get_workspace_plan

        click.echo(click.style("Clearing free plan tenant expired logs", fg="white"))
        ended_at = resolved_now()
        started_at = datetime.datetime(2023, 4, 3, 8, 59, 24)
        current_time = started_at

        with session_factory() as session, session.begin():
            total_tenant_count = session.scalar(select(func.count(Tenant.id))) or 0

        click.echo(click.style(f"Total tenant count: {total_tenant_count}", fg="white"))

        handled_tenant_count = 0

        thread_pool = executor if executor is not None else ThreadPoolExecutor(max_workers=10)

        def process_tenant(flask_app: Flask, tenant_id: str):
            try:
                plan = resolved_plan_lookup(tenant_id)
                if plan is None or plan == CloudPlan.SANDBOX:
                    # only process sandbox tenant
                    cls.process_tenant(
                        flask_app,
                        tenant_id,
                        days,
                        batch,
                        session_factory=session_factory,
                        storage_service=storage_service,
                        now=resolved_now,
                    )
            except Exception:
                logger.exception("Failed to process tenant %s", tenant_id)
            finally:
                nonlocal handled_tenant_count
                handled_tenant_count += 1
                if handled_tenant_count % 100 == 0:
                    click.echo(
                        click.style(
                            f"[{resolved_now()}] "
                            f"Processed {handled_tenant_count} tenants "
                            f"({(handled_tenant_count / total_tenant_count) * 100:.1f}%), "
                            f"{handled_tenant_count}/{total_tenant_count}",
                            fg="green",
                        )
                    )

        futures = []

        if tenant_ids:
            for tenant_id in tenant_ids:
                futures.append(thread_pool.submit(process_tenant, resolved_flask_app, tenant_id))
        else:
            while current_time < ended_at:
                click.echo(click.style(f"Current time: {current_time}, Started at: {resolved_now()}", fg="white"))
                # Initial interval of 1 day, will be dynamically adjusted based on tenant count
                interval = datetime.timedelta(days=1)
                # Process tenants in this batch
                with session_factory() as session, session.begin():
                    # Calculate tenant count in next batch with current interval
                    # Try different intervals until we find one with a reasonable tenant count
                    test_intervals = [
                        datetime.timedelta(days=1),
                        datetime.timedelta(hours=12),
                        datetime.timedelta(hours=6),
                        datetime.timedelta(hours=3),
                        datetime.timedelta(hours=1),
                    ]

                    tenant_count = 0
                    for test_interval in test_intervals:
                        tenant_count = (
                            session.scalar(
                                select(func.count(Tenant.id)).where(
                                    Tenant.created_at.between(current_time, current_time + test_interval)
                                )
                            )
                            or 0
                        )
                        if tenant_count <= 100:
                            interval = test_interval
                            break
                    else:
                        # If all intervals have too many tenants, use minimum interval
                        interval = datetime.timedelta(hours=1)

                    # Adjust interval to target ~100 tenants per batch
                    if tenant_count > 0:
                        # Scale interval based on ratio to target count
                        interval = min(
                            datetime.timedelta(days=1),  # Max 1 day
                            max(
                                datetime.timedelta(hours=1),  # Min 1 hour
                                interval * (100 / tenant_count),  # Scale to target 100
                            ),
                        )

                    batch_end = min(current_time + interval, ended_at)

                    rs = session.execute(
                        select(Tenant.id)
                        .where(Tenant.created_at.between(current_time, batch_end))
                        .order_by(Tenant.created_at)
                    )

                    batch_tenant_ids = [str(row.id) for row in rs]

                for tenant_id in batch_tenant_ids:
                    futures.append(thread_pool.submit(process_tenant, resolved_flask_app, tenant_id))

                current_time = batch_end

        # wait for all threads to finish
        for future in futures:
            future.result()
