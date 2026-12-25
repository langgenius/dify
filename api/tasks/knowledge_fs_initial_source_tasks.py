"""Durable follow-up that imports the first Source after Space provisioning."""

from __future__ import annotations

from celery import shared_task
from pydantic import TypeAdapter

from extensions.ext_application_services import application_services
from services.knowledge_fs.product_dto import (
    KnowledgeFSInitialSourcePayload,
    KnowledgeFSInitialWebsiteSourcePayload,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
)
from services.knowledge_fs.spaces.errors import KnowledgeFSInitialSourceNotReadyError

_INITIAL_SOURCE_ADAPTER: TypeAdapter[KnowledgeFSInitialSourcePayload] = TypeAdapter(KnowledgeFSInitialSourcePayload)


def _run_initial_source_task(
    task,
    *,
    tenant_id: str,
    account_id: str,
    control_space_id: str,
    operation_id: str,
    payload: dict[str, object],
    workflow_id: str | None,
    legacy_website: bool,
) -> str:
    """Validate the queued payload once. Only the general source task retries rate-limit rejections."""
    source = (
        KnowledgeFSInitialWebsiteSourcePayload.model_validate(payload)
        if legacy_website
        else _INITIAL_SOURCE_ADAPTER.validate_python(payload)
    )
    try:
        return application_services().knowledge_fs.initial_sources.start(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            payload=source,
            workflow_id=workflow_id,
        )
    except KnowledgeFSInitialSourceNotReadyError as exc:
        if exc.workflow_id is not None:
            raise task.retry(
                exc=exc,
                kwargs={
                    "tenant_id": tenant_id,
                    "account_id": account_id,
                    "control_space_id": control_space_id,
                    "operation_id": operation_id,
                    "payload": payload,
                    "workflow_id": exc.workflow_id,
                },
            ) from exc
        raise task.retry(exc=exc) from exc
    except KnowledgeFSProductResourceNotFoundError:
        raise
    except KnowledgeFSProductRequestRejectedError as exc:
        if not legacy_website and exc.status_code == 429:
            raise task.retry(exc=exc) from exc
        raise
    except KnowledgeFSProductRemoteError as exc:
        raise task.retry(exc=exc) from exc


@shared_task(bind=True, queue="knowledge_fs_lifecycle", max_retries=180, default_retry_delay=2)
def import_initial_source(
    self,
    *,
    tenant_id: str,
    account_id: str,
    control_space_id: str,
    operation_id: str,
    payload: dict[str, object],
    workflow_id: str | None = None,
) -> str:
    return _run_initial_source_task(
        self,
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
        operation_id=operation_id,
        payload=payload,
        workflow_id=workflow_id,
        legacy_website=False,
    )


@shared_task(bind=True, queue="knowledge_fs_lifecycle", max_retries=180, default_retry_delay=2)
def import_initial_website_source(
    self,
    *,
    tenant_id: str,
    account_id: str,
    control_space_id: str,
    operation_id: str,
    payload: dict[str, object],
    workflow_id: str | None = None,
) -> str:
    """Compatibility task for already-enqueued website-only messages."""

    return _run_initial_source_task(
        self,
        tenant_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
        operation_id=operation_id,
        payload=payload,
        workflow_id=workflow_id,
        legacy_website=True,
    )


__all__ = [
    "import_initial_source",
    "import_initial_website_source",
]
