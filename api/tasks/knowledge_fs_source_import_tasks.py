"""Durable reconciliation for Add source imports submitted from preview."""

from __future__ import annotations

from celery import shared_task

from extensions.ext_application_services import application_services
from services.knowledge_fs.errors import KnowledgeFSProductRemoteError, KnowledgeFSProductRequestRejectedError
from services.knowledge_fs.source_imports.errors import SourceImportNotReadyError

_CONFLICT = 409


def finalize_source_import_once(
    *, tenant_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
) -> str:
    """Finish the import once through the assembled source import use cases.

    Precondition: an application context is active (the worker's ``FlaskTask`` provides it).
    Raises ``SourceImportNotReadyError`` while the import cannot be finished yet.
    """
    return application_services().knowledge_fs.source_imports.finish_import(
        workspace_id=tenant_id,
        account_id=account_id,
        control_space_id=control_space_id,
        source_id=source_id,
        workflow_id=workflow_id,
    )


@shared_task(bind=True, queue="knowledge_fs_lifecycle", max_retries=300, default_retry_delay=2)
def finalize_source_import(
    self, *, tenant_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
) -> str:
    try:
        return finalize_source_import_once(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            workflow_id=workflow_id,
        )
    except (SourceImportNotReadyError, KnowledgeFSProductRemoteError) as exc:
        raise self.retry(exc=exc) from exc
    except KnowledgeFSProductRequestRejectedError as exc:
        if exc.status_code != _CONFLICT:
            raise
        raise self.retry(exc=exc) from exc


__all__ = ["finalize_source_import", "finalize_source_import_once"]
