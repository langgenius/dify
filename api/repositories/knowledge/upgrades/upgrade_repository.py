"""Knowledge upgrade snapshots and delivery claims. Every operation owns a short transaction."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections import defaultdict
from enum import Enum
from typing import Any, cast

import sqlalchemy as sa
from psycopg2.errors import UniqueViolation
from pymysql.err import IntegrityError as MySQLIntegrityError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus
from libs.datetime_utils import naive_utc_now
from models import Account
from models.dataset import AppDatasetJoin, Dataset, DatasetMetadata, DatasetPermission, Document
from models.knowledge_fs import (
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSUpgradeDocument,
    KnowledgeFSUpgradeFileLease,
    KnowledgeFSUpgradeFileLeaseStatus,
    KnowledgeFSUpgradeItemStatus,
    KnowledgeFSUpgradeJob,
    KnowledgeFSUpgradeSource,
)
from models.model import App, AppMode, Tag, TagBinding
from repositories.knowledge.datasets.dataset_read_repository import active_dataset_grant, dataset_for_tenant_query
from repositories.knowledge.upgrades.checkpoints import UpgradeCheckpoints, active_workspace_accounts
from services.knowledge.upgrades.configuration import build_resolved_configuration, model_intent
from services.knowledge.upgrades.contracts import (
    ACTIVE_JOB_STATUSES,
    FILE_LEASE_TTL,
    UPGRADE_DELIVERY_TIMEOUT,
    AppBindingSnapshot,
    KnowledgeFSUpgradeModelsPayload,
    KnowledgeFSUpgradeResolvedModels,
    ResolvedConfiguration,
    UpgradeConfigSnapshot,
    UpgradeJob,
    upgrade_config_adapter,
)
from services.knowledge.upgrades.errors import (
    KnowledgeFSUpgradeConflictError,
    KnowledgeFSUpgradeNotFoundError,
)

_SOURCE_SELECTION_LIMIT = 200


def _idempotency_collision(error: IntegrityError) -> bool:
    """Identify only the tenant/key unique constraint so unrelated persistence failures propagate."""
    original = error.orig
    constraint = "kfs_upgrade_job_idempotency_uq"
    if isinstance(original, UniqueViolation):
        return original.diag.constraint_name == constraint
    if isinstance(original, MySQLIntegrityError) and original.args[:1] == (1062,):
        key = str(original.args[-1]).rsplit(" for key ", 1)[-1].strip("'`")
        return key.rsplit(".", 1)[-1] == constraint
    return isinstance(original, sqlite3.IntegrityError) and str(original) == (
        "UNIQUE constraint failed: knowledge_fs_upgrade_jobs.tenant_id, knowledge_fs_upgrade_jobs.idempotency_key"
    )


def upgrade_job_matches_models(job: KnowledgeFSUpgradeJob, models: KnowledgeFSUpgradeResolvedModels) -> bool:
    """A replay may reuse a job only when its persisted model identities match."""
    if job.resolved_configuration is None:
        return False
    try:
        resolved = ResolvedConfiguration.model_validate(job.resolved_configuration)
        embedding = resolved.embedding
        retrieval = resolved.retrieval
    except (KeyError, TypeError, ValueError):
        return False
    return (
        embedding == models.embedding
        and retrieval.rerank.model == models.rerank
        and retrieval.reasoning_model == models.reasoning
    )


def latest_jobs_from_session(session: Session, *, tenant_id: str, dataset_ids: list[str]) -> dict[str, UpgradeJob]:
    """Batch the latest visible progress inside a dataset-list read, prioritizing active work."""
    if not dataset_ids:
        return {}
    jobs = session.scalars(
        sa.select(KnowledgeFSUpgradeJob)
        .where(
            KnowledgeFSUpgradeJob.tenant_id == tenant_id,
            KnowledgeFSUpgradeJob.old_dataset_id.in_(dataset_ids),
        )
        .order_by(
            KnowledgeFSUpgradeJob.old_dataset_id,
            sa.case((KnowledgeFSUpgradeJob.status.in_(ACTIVE_JOB_STATUSES), 0), else_=1),
            KnowledgeFSUpgradeJob.created_at.desc(),
            KnowledgeFSUpgradeJob.id.desc(),
        )
    )
    latest: dict[str, UpgradeJob] = {}
    for job in jobs:
        if job.old_dataset_id not in latest:
            latest[job.old_dataset_id] = UpgradeJob.model_validate(job, from_attributes=True)
    return latest


class SQLAlchemyUpgradeRepository(UpgradeCheckpoints):
    """Persist the exact click-time Dataset manifest without external I/O."""

    @staticmethod
    def _lock_dataset(session: Session, tenant_id: str, dataset_id: str) -> Dataset | None:
        return session.scalar(dataset_for_tenant_query(tenant_id=tenant_id, dataset_id=dataset_id).with_for_update())

    @staticmethod
    def _active_job(session: Session, tenant_id: str, dataset_id: str) -> KnowledgeFSUpgradeJob | None:
        return session.scalar(
            sa.select(KnowledgeFSUpgradeJob)
            .where(
                KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                KnowledgeFSUpgradeJob.old_dataset_id == dataset_id,
                KnowledgeFSUpgradeJob.status.in_(ACTIVE_JOB_STATUSES),
            )
            .order_by(KnowledgeFSUpgradeJob.created_at.desc())
            .limit(1)
        )

    def create(
        self,
        *,
        tenant_id: str,
        dataset_id: str,
        requested_by_account_id: str,
        idempotency_key: str | None = None,
        models: KnowledgeFSUpgradeResolvedModels | None = None,
    ) -> UpgradeJob:
        """Create or replay one authorized upgrade, resolving cross-dataset key races after rollback.

        Only a matching tenant, dataset and model selection may replay the committed winner.
        """
        try:
            return self._create_once(tenant_id, dataset_id, requested_by_account_id, idempotency_key, models)
        except IntegrityError as error:
            if not idempotency_key or not _idempotency_collision(error):
                raise
            with self._session_maker() as session:
                winner = self._replay(session, tenant_id, dataset_id, idempotency_key, models)
                if winner is None:
                    raise
                return UpgradeJob.model_validate(winner, from_attributes=True)

    def _create_once(
        self,
        tenant_id: str,
        dataset_id: str,
        requested_by_account_id: str,
        idempotency_key: str | None,
        models: KnowledgeFSUpgradeResolvedModels | None,
    ) -> UpgradeJob:
        """Serialize starts for a dataset and roll back the entire manifest on any insertion failure."""
        snapshot_at = naive_utc_now()
        with self._session_maker(expire_on_commit=False) as session, session.begin():
            dataset = self._lock_dataset(session, tenant_id, dataset_id)
            if dataset is None:
                raise KnowledgeFSUpgradeNotFoundError("Dataset was not found")
            if dataset.provider == "external":
                raise KnowledgeFSUpgradeConflictError("External-provider Datasets cannot be upgraded")

            if idempotency_key:
                idempotent = self._replay(session, tenant_id, dataset_id, idempotency_key, models)
                if idempotent is not None:
                    return UpgradeJob.model_validate(idempotent, from_attributes=True)

            existing = self._active_job(session, tenant_id, dataset_id)
            if existing is not None:
                if models is not None and not upgrade_job_matches_models(existing, models):
                    raise KnowledgeFSUpgradeConflictError("Another Dataset upgrade is already in progress")
                return UpgradeJob.model_validate(existing, from_attributes=True)

            owner_account_id = str(dataset.maintainer or dataset.created_by)
            active = active_workspace_accounts(tenant_id)
            if session.scalar(active.where(Account.id == owner_account_id)) is None:
                raise KnowledgeFSUpgradeConflictError("Dataset maintainer is not an active account")
            permission_members = list(
                session.scalars(
                    sa.select(DatasetPermission.account_id)
                    .distinct()
                    .where(
                        active_dataset_grant(tenant_id),
                        DatasetPermission.dataset_id == dataset_id,
                        DatasetPermission.account_id.in_(active),
                    )
                )
            )
            app_bindings = _app_binding_snapshot(session, tenant_id=tenant_id, dataset_id=dataset_id)
            tag_ids = list(
                session.scalars(
                    sa.select(TagBinding.tag_id)
                    .join(Tag, Tag.id == TagBinding.tag_id)
                    .where(
                        TagBinding.tenant_id == tenant_id,
                        TagBinding.target_id == dataset_id,
                        Tag.type == "knowledge",
                    )
                )
            )
            config_snapshot = _config_snapshot(session, dataset)
            try:
                resolved_configuration = build_resolved_configuration(config_snapshot, models) if models else None
            except (ValueError, TypeError) as error:
                raise KnowledgeFSUpgradeConflictError("Legacy retrieval settings cannot be upgraded") from error
            job = KnowledgeFSUpgradeJob(
                tenant_id=tenant_id,
                old_dataset_id=dataset_id,
                requested_by_account_id=requested_by_account_id,
                owner_account_id=owner_account_id,
                idempotency_key=idempotency_key or str(uuid.uuid4()),
                snapshot_at=snapshot_at,
                config_snapshot=dict(config_snapshot),
                permission_snapshot={
                    "visibility": _enum_value(dataset.permission),
                    "member_account_ids": permission_members,
                },
                app_binding_snapshot=[dict(binding) for binding in app_bindings],
                tag_ids_snapshot=[str(tag_id) for tag_id in tag_ids if tag_id is not None],
                resolved_configuration=resolved_configuration.model_dump(mode="json", by_alias=True)
                if resolved_configuration
                else None,
            )
            session.add(job)
            session.flush()
            source_groups: dict[str, list[tuple[Document, dict[str, Any]]]] = defaultdict(list)
            document_snapshots: dict[str, KnowledgeFSUpgradeDocument] = {}
            upload_file_ids: set[str] = set()
            documents = list(
                session.scalars(
                    sa.select(Document)
                    .where(Document.tenant_id == tenant_id, Document.dataset_id == dataset_id)
                    .order_by(Document.position, Document.id)
                )
            )
            for document in documents:
                data_source_type = _enum_value(document.data_source_type)
                data_source_info = document.data_source_info_dict
                old_upload_file_id = None
                source_key = None
                if data_source_type == "upload_file":
                    raw_upload_file_id = data_source_info.get("upload_file_id")
                    if raw_upload_file_id:
                        old_upload_file_id = str(raw_upload_file_id)
                        upload_file_ids.add(old_upload_file_id)
                elif data_source_type == "notion_import":
                    source_key = _notion_source_group_key(data_source_info)
                    source_groups[source_key].append((document, data_source_info))
                elif data_source_type == "website_crawl":
                    source_key = _website_source_group_key(data_source_info)
                    source_groups[source_key].append((document, data_source_info))
                else:
                    raise KnowledgeFSUpgradeConflictError(
                        f"Unsupported legacy document source type: {data_source_type}"
                    )
                document_snapshot = KnowledgeFSUpgradeDocument(
                    job_id=job.id,
                    tenant_id=tenant_id,
                    old_document_id=str(document.id),
                    name=document.name,
                    data_source_type=data_source_type,
                    data_source_info=cast(dict[str, object], data_source_info),
                    metadata_snapshot=cast(dict[str, object], document.doc_metadata or {}),
                    desired_enabled=bool(document.enabled and not document.archived),
                    legacy_archived=bool(document.archived),
                    legacy_indexing_status=_enum_value(document.indexing_status),
                    legacy_display_status=document.display_status,
                    old_upload_file_id=old_upload_file_id,
                    source_key=source_key,
                )
                session.add(document_snapshot)
                document_snapshots[str(document.id)] = document_snapshot

            source_count = 0
            for base_source_key, group in source_groups.items():
                for chunk_number, chunk in enumerate(_chunks(group, _SOURCE_SELECTION_LIMIT), start=1):
                    source_key = f"{base_source_key}:{chunk_number}"
                    payload = _source_payload_snapshot(dataset.name, chunk)
                    session.add(
                        KnowledgeFSUpgradeSource(
                            job_id=job.id,
                            tenant_id=tenant_id,
                            source_key=source_key,
                            payload_snapshot=payload,
                        )
                    )
                    for document, _ in chunk:
                        document_snapshots[str(document.id)].source_key = source_key
                    source_count += 1

            for upload_file_id in sorted(upload_file_ids):
                session.add(
                    KnowledgeFSUpgradeFileLease(
                        job_id=job.id,
                        old_upload_file_id=upload_file_id,
                        expires_at=snapshot_at + FILE_LEASE_TTL,
                    )
                )
            job.total_documents = len(documents)
            job.total_sources = source_count
            session.flush()
            return UpgradeJob.model_validate(job, from_attributes=True)

    def get_by_idempotency_key(
        self, *, tenant_id: str, dataset_id: str, idempotency_key: str, models: KnowledgeFSUpgradeModelsPayload | None
    ) -> UpgradeJob | None:
        """Return the existing intent only for the same workspace, dataset and chosen models."""
        with self._session_maker.begin() as session:
            job = self._replay(session, tenant_id, dataset_id, idempotency_key, models)
            return UpgradeJob.model_validate(job, from_attributes=True) if job is not None else None

    @staticmethod
    def _replay(
        session: Session,
        tenant_id: str,
        dataset_id: str,
        idempotency_key: str,
        models: KnowledgeFSUpgradeResolvedModels | KnowledgeFSUpgradeModelsPayload | None,
    ) -> KnowledgeFSUpgradeJob | None:
        job = session.scalar(
            sa.select(KnowledgeFSUpgradeJob).where(
                KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                KnowledgeFSUpgradeJob.idempotency_key == idempotency_key,
            )
        )
        if job is None:
            return None
        if job.old_dataset_id != dataset_id:
            raise KnowledgeFSUpgradeConflictError("Idempotency key belongs to another Dataset upgrade")
        if isinstance(models, KnowledgeFSUpgradeModelsPayload):
            matches = upgrade_job_matches_model_choices(job, models)
        else:
            matches = models is None or upgrade_job_matches_models(job, models)
        if not matches:
            raise KnowledgeFSUpgradeConflictError("Idempotency key belongs to another model selection")
        return job

    def get(self, *, tenant_id: str, dataset_id: str, job_id: str) -> UpgradeJob:
        """Read within the complete owner chain or report the job missing."""
        with self._session_maker() as session:
            job = session.scalar(
                sa.select(KnowledgeFSUpgradeJob).where(
                    KnowledgeFSUpgradeJob.id == job_id,
                    KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                    KnowledgeFSUpgradeJob.old_dataset_id == dataset_id,
                )
            )
            if job is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
            return UpgradeJob.model_validate(job, from_attributes=True)

    def get_latest(self, *, tenant_id: str, dataset_id: str) -> UpgradeJob | None:
        jobs = self.get_latest_by_dataset_ids(tenant_id=tenant_id, dataset_ids=[dataset_id])
        return jobs.get(dataset_id)

    def list_by_statuses(
        self,
        *,
        tenant_id: str,
        statuses: tuple[KnowledgeFSUpgradeJobStatus, ...],
    ) -> list[UpgradeJob]:
        with self._session_maker() as session:
            jobs = list(
                session.scalars(
                    sa.select(KnowledgeFSUpgradeJob)
                    .where(
                        KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                        KnowledgeFSUpgradeJob.status.in_(statuses),
                    )
                    .order_by(KnowledgeFSUpgradeJob.created_at.desc(), KnowledgeFSUpgradeJob.id.desc())
                )
            )
            return [UpgradeJob.model_validate(job, from_attributes=True) for job in jobs]

    def get_latest_by_dataset_ids(
        self,
        *,
        tenant_id: str,
        dataset_ids: list[str],
    ) -> dict[str, UpgradeJob]:
        with self._session_maker() as session:
            return latest_jobs_from_session(session, tenant_id=tenant_id, dataset_ids=dataset_ids)

    def retry(self, *, tenant_id: str, dataset_id: str, job_id: str) -> UpgradeJob:
        lease_expires_at = naive_utc_now() + FILE_LEASE_TTL
        with self._session_maker(expire_on_commit=False) as session, session.begin():
            if self._lock_dataset(session, tenant_id, dataset_id) is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
            job = session.scalar(
                sa.select(KnowledgeFSUpgradeJob)
                .where(
                    KnowledgeFSUpgradeJob.id == job_id,
                    KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                    KnowledgeFSUpgradeJob.old_dataset_id == dataset_id,
                )
                .with_for_update()
            )
            if job is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
            if job.status is KnowledgeFSUpgradeJobStatus.SUCCEEDED:
                raise KnowledgeFSUpgradeConflictError("Successful upgrades cannot be retried")
            if job.status in ACTIVE_JOB_STATUSES and job.updated_at > naive_utc_now() - UPGRADE_DELIVERY_TIMEOUT:
                return UpgradeJob.model_validate(job, from_attributes=True)
            active_job = self._active_job(session, tenant_id, dataset_id)
            if active_job is not None and active_job.id != job.id:
                raise KnowledgeFSUpgradeConflictError("Another Dataset upgrade is already in progress")
            job.status = KnowledgeFSUpgradeJobStatus.QUEUED
            job.last_error_code = None
            job.last_error_message = None
            job.completed_at = None
            job.celery_task_id = None
            job.updated_at = naive_utc_now()
            session.execute(
                sa.update(KnowledgeFSUpgradeDocument)
                .where(
                    KnowledgeFSUpgradeDocument.job_id == job.id,
                    KnowledgeFSUpgradeDocument.status == KnowledgeFSUpgradeItemStatus.FAILED,
                )
                .values(status=KnowledgeFSUpgradeItemStatus.PENDING, last_error_code=None, last_error_message=None)
            )
            session.execute(
                sa.update(KnowledgeFSUpgradeSource)
                .where(
                    KnowledgeFSUpgradeSource.job_id == job.id,
                    KnowledgeFSUpgradeSource.status == KnowledgeFSUpgradeItemStatus.FAILED,
                )
                .values(status=KnowledgeFSUpgradeItemStatus.PENDING, last_error_code=None, last_error_message=None)
            )
            session.execute(
                sa.update(KnowledgeFSUpgradeFileLease)
                .where(
                    KnowledgeFSUpgradeFileLease.job_id == job.id,
                    KnowledgeFSUpgradeFileLease.released_at.is_(None),
                )
                .values(
                    status=KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                    expires_at=lease_expires_at,
                )
            )
            return UpgradeJob.model_validate(job, from_attributes=True)

    def recover_stalled_jobs(self, *, limit: int = 100) -> list[tuple[str, str]]:
        """Release abandoned execution and publication claims for bounded redispatch.

        updated_at is refreshed on claim and checkpoint progress. Prefork's hard
        task limit is shorter than this window, so a live child cannot overlap a
        recovered delivery. This also covers a publisher dying before apply_async.
        """
        now = naive_utc_now()
        with self._session_maker.begin() as session:
            jobs = session.scalars(
                sa.select(KnowledgeFSUpgradeJob)
                .where(
                    KnowledgeFSUpgradeJob.status.in_(ACTIVE_JOB_STATUSES),
                    KnowledgeFSUpgradeJob.updated_at <= now - UPGRADE_DELIVERY_TIMEOUT,
                )
                .order_by(KnowledgeFSUpgradeJob.updated_at, KnowledgeFSUpgradeJob.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            recovered = []
            for job in jobs:
                job.status = KnowledgeFSUpgradeJobStatus.QUEUED
                job.celery_task_id = None
                job.updated_at = now
                recovered.append((job.tenant_id, job.id))
            return recovered

    def claim_enqueue(self, *, tenant_id: str, job_id: str, task_id: str) -> bool:
        with self._session_maker.begin() as session:
            job = session.scalar(
                sa.select(KnowledgeFSUpgradeJob)
                .where(KnowledgeFSUpgradeJob.id == job_id, KnowledgeFSUpgradeJob.tenant_id == tenant_id)
                .with_for_update()
            )
            if job is None:
                raise KnowledgeFSUpgradeNotFoundError("Upgrade job was not found")
            if job.status is not KnowledgeFSUpgradeJobStatus.QUEUED or job.celery_task_id is not None:
                return False
            job.celery_task_id = task_id
            job.updated_at = naive_utc_now()
            return True

    def release_enqueue_claim(self, *, tenant_id: str, job_id: str, task_id: str) -> None:
        with self._session_maker.begin() as session:
            job = session.scalar(
                sa.select(KnowledgeFSUpgradeJob)
                .where(KnowledgeFSUpgradeJob.id == job_id, KnowledgeFSUpgradeJob.tenant_id == tenant_id)
                .with_for_update()
            )
            if job is not None and job.status is KnowledgeFSUpgradeJobStatus.QUEUED and job.celery_task_id == task_id:
                job.celery_task_id = None


def _config_snapshot(session: Session, dataset: Dataset) -> UpgradeConfigSnapshot:
    icon = None
    if isinstance(dataset.icon_info, dict):
        candidate = dataset.icon_info.get("icon")
        if isinstance(candidate, str) and re.fullmatch(r"(?:builtin:)?[+a-z0-9_-]{1,64}", candidate):
            icon = candidate
    return upgrade_config_adapter.validate_python(
        {
            "name": dataset.name,
            "description": dataset.description,
            "icon": icon,
            "indexing_technique": _enum_value(dataset.indexing_technique) if dataset.indexing_technique else None,
            "embedding_model": dataset.embedding_model,
            "embedding_model_provider": dataset.embedding_model_provider,
            "retrieval_model": dataset.retrieval_model or {},
            "summary_index_setting": dataset.summary_index_setting or {},
            "built_in_field_enabled": dataset.built_in_field_enabled,
            "enable_api": dataset.enable_api,
            "metadata_fields": [
                {"name": metadata.name, "type": _enum_value(metadata.type)}
                for metadata in session.scalars(
                    sa.select(DatasetMetadata)
                    .where(
                        DatasetMetadata.tenant_id == dataset.tenant_id,
                        DatasetMetadata.dataset_id == dataset.id,
                    )
                    .order_by(DatasetMetadata.created_at, DatasetMetadata.id)
                )
            ],
        }
    )


def _app_binding_snapshot(session: Session, *, tenant_id: str, dataset_id: str) -> list[AppBindingSnapshot]:
    result: list[AppBindingSnapshot] = []
    rows = session.execute(
        sa.select(AppDatasetJoin.app_id, App.mode)
        .join(App, App.id == AppDatasetJoin.app_id)
        .where(AppDatasetJoin.dataset_id == dataset_id, App.tenant_id == tenant_id)
        .order_by(AppDatasetJoin.app_id)
    )
    for app_id, mode in rows:
        if mode in {AppMode.AGENT, AppMode.AGENT_CHAT}:
            caller_kind = KnowledgeFSAppSpaceJoinType.AGENT
        elif mode in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
            caller_kind = KnowledgeFSAppSpaceJoinType.WORKFLOW
        else:
            continue
        result.append({"app_id": str(app_id), "caller_kind": caller_kind.value})
    return result


def _notion_source_group_key(info: dict[str, Any]) -> str:
    workspace_id = str(info.get("notion_workspace_id") or info.get("workspace_id") or "")
    credential_id = str(info.get("credential_id") or "")
    if not workspace_id:
        raise KnowledgeFSUpgradeConflictError("Notion document has no workspace identity")
    return f"notion:{workspace_id}:{credential_id}"


def _website_source_group_key(info: dict[str, Any]) -> str:
    provider = str(info.get("provider") or "").strip().lower()
    job_id = str(info.get("job_id") or "")
    if not provider or not info.get("url"):
        raise KnowledgeFSUpgradeConflictError("Website document has incomplete source identity")
    return f"website:{provider}:{job_id}"


def _source_payload_snapshot(dataset_name: str, group: list[tuple[Document, dict[str, Any]]]) -> dict[str, object]:
    first_document, first_info = group[0]
    if _enum_value(first_document.data_source_type) == "notion_import":
        workspace_id = str(first_info.get("notion_workspace_id") or first_info.get("workspace_id") or "")
        return {
            "kind": "online_document",
            "name": f"{dataset_name} Notion"[:200],
            "plugin_id": "langgenius/notion_datasource",
            "provider": "notion_datasource",
            "datasource": "notion_datasource",
            "parameters": {},
            "sync_policy": "manual",
            "legacy_credential_id": str(first_info.get("credential_id") or ""),
            "legacy_workspace_id": workspace_id,
            "selection": [
                {
                    "name": document.name,
                    "page_id": str(info.get("notion_page_id") or ""),
                    "provider_item_id": json.dumps(
                        [workspace_id, str(info.get("notion_page_id") or "")], separators=(",", ":")
                    ),
                    "type": str(info.get("type") or "page"),
                    "workspace_id": workspace_id,
                }
                for document, info in group
            ],
        }
    provider = str(first_info.get("provider") or "")
    return {
        "kind": "website_crawl",
        "name": f"{dataset_name} Web"[:200],
        "provider": provider,
        "datasource": "crawl",
        "parameters": {"only_main_content": bool(first_info.get("only_main_content", True))},
        "root_url": str(first_info.get("url")),
        "crawl_options": {"include_subpages": False, "limit": min(200, len(group))},
        "selection": [{"source_url": str(info.get("url")), "title": document.name} for document, info in group],
        "sync_policy": "manual",
    }


def _chunks[T](items: list[T], size: int) -> list[list[T]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def _enum_value(value: object) -> str:
    return str(value.value if isinstance(value, Enum) else value)


def upgrade_job_matches_model_choices(job: KnowledgeFSUpgradeJob, choices: KnowledgeFSUpgradeModelsPayload) -> bool:
    """Compare an idempotent replay without querying provider status again."""
    try:
        models = KnowledgeFSUpgradeResolvedModels(
            embedding=model_intent(choices.embedding.provider, choices.embedding.model),
            rerank=model_intent(choices.rerank.provider, choices.rerank.model),
            reasoning=model_intent(choices.reasoning.provider, choices.reasoning.model),
        )
    except ValueError:
        return False
    return upgrade_job_matches_models(job, models)
