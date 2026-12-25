"""Runs website datasource preview jobs outside Console request workers."""

from __future__ import annotations

import logging

from celery import shared_task

from services.knowledge_fs.initial_source_preview import (
    KnowledgeFSInitialSourcePreviewCanceledError,
)
from services.knowledge_fs.initial_source_preview_job import (
    KnowledgeFSInitialSourcePreviewJobNotFoundError,
    KnowledgeFSInitialSourcePreviewJobService,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSInitialWebsiteSourcePreviewPayload,
    knowledge_fs_initial_preview_configuration_fingerprint,
)

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def run_knowledge_fs_initial_source_preview(
    *,
    tenant_id: str,
    account_id: str,
    job_id: str,
    payload: dict[str, object],
) -> None:
    from extensions.ext_application_services import application_services

    job_service = application_services().knowledge_fs.preview_jobs
    try:
        if not job_service.transition_status(
            tenant_id=tenant_id,
            account_id=account_id,
            job_id=job_id,
            status="running",
            allowed_from=("pending",),
        ):
            return
        preview_payload = KnowledgeFSInitialWebsiteSourcePreviewPayload.model_validate(payload)
        result = job_service.preview(
            tenant_id=tenant_id,
            account_id=account_id,
            payload=preview_payload,
            is_canceled=lambda: _preview_was_canceled(
                job_service=job_service,
                tenant_id=tenant_id,
                account_id=account_id,
                job_id=job_id,
            ),
        )
        result.configuration_fingerprint = knowledge_fs_initial_preview_configuration_fingerprint(preview_payload)
        job_service.store_content(tenant_id=tenant_id, account_id=account_id, job_id=job_id, result=result)
        completed = job_service.transition_status(
            tenant_id=tenant_id,
            account_id=account_id,
            job_id=job_id,
            status="completed",
            allowed_from=("running",),
            result=result,
        )
        if completed:
            cleanup_knowledge_fs_initial_source_preview.apply_async(
                kwargs={"account_id": account_id, "job_id": job_id, "tenant_id": tenant_id},
                countdown=60 * 60,
            )
    except KnowledgeFSInitialSourcePreviewCanceledError:
        logger.info(
            "KnowledgeFS initial source preview canceled",
            extra={"account_id": account_id, "job_id": job_id, "tenant_id": tenant_id},
        )
    except Exception:
        logger.exception(
            "KnowledgeFS initial source preview failed",
            extra={"account_id": account_id, "job_id": job_id, "tenant_id": tenant_id},
        )
        job_service.transition_status(
            tenant_id=tenant_id,
            account_id=account_id,
            job_id=job_id,
            status="failed",
            allowed_from=("pending", "running"),
        )
    finally:
        job_service.release_active_job(
            tenant_id=tenant_id,
            account_id=account_id,
            job_id=job_id,
        )


def _preview_was_canceled(
    *,
    job_service: KnowledgeFSInitialSourcePreviewJobService,
    tenant_id: str,
    account_id: str,
    job_id: str,
) -> bool:
    try:
        return job_service.get(tenant_id=tenant_id, account_id=account_id, job_id=job_id).status == "canceled"
    except KnowledgeFSInitialSourcePreviewJobNotFoundError:
        return True


@shared_task(queue="dataset")
def cleanup_knowledge_fs_initial_source_preview(*, tenant_id: str, account_id: str, job_id: str) -> None:
    KnowledgeFSInitialSourcePreviewJobService.cleanup_content(tenant_id=tenant_id, account_id=account_id, job_id=job_id)


__all__ = ["cleanup_knowledge_fs_initial_source_preview", "run_knowledge_fs_initial_source_preview"]
