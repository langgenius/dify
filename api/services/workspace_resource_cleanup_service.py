"""Schedule deletion of application and knowledge resources in an enterprise workspace."""

import logging

from sqlalchemy import select

from extensions.ext_database import db
from models import App, Dataset
from services.app_service import AppService
from tasks.clean_dataset_task import clean_dataset_task

logger = logging.getLogger(__name__)


def cleanup_workspace_resources(workspace_id: str) -> None:
    """Retain the tenant and memberships. Report partial failures after trying every resource."""
    # Each commit expires ORM instances. A concurrent retry may have removed the next row.
    app_ids = db.session.scalars(select(App.id).where(App.tenant_id == workspace_id)).all()
    dataset_ids = db.session.scalars(select(Dataset.id).where(Dataset.tenant_id == workspace_id)).all()
    failures: list[str] = []

    for app_id in app_ids:
        try:
            app = db.session.scalar(select(App).where(App.tenant_id == workspace_id, App.id == app_id))
            if app is not None:
                AppService().delete_app(app, workspace_cleanup=True)
        except Exception:
            db.session.rollback()
            logger.exception("Failed to delete app %s in workspace %s", app_id, workspace_id)
            failures.append(f"app:{app_id}")

    for dataset_id in dataset_ids:
        try:
            _delete_dataset(workspace_id, dataset_id)
        except Exception:
            db.session.rollback()
            logger.exception("Failed to delete dataset %s in workspace %s", dataset_id, workspace_id)
            failures.append(f"dataset:{dataset_id}")

    if failures:
        # Enterprise retries server errors. A raw ValueError would be treated as a bad request.
        raise RuntimeError(f"Workspace resource deletion failed for {workspace_id}: {', '.join(failures)}")


def _delete_dataset(workspace_id: str, dataset_id: str) -> None:
    dataset = db.session.scalar(select(Dataset).where(Dataset.tenant_id == workspace_id, Dataset.id == dataset_id))
    if dataset is None:
        return

    # Include empty and incomplete datasets, which the member deletion signal skips.
    clean_dataset_task.delay(
        dataset.id,
        workspace_id,
        dataset.indexing_technique,
        dataset.index_struct,
        str(dataset.collection_binding_id) if dataset.collection_binding_id is not None else None,
        dataset.doc_form or "text_model",
        str(dataset.pipeline_id) if dataset.pipeline_id is not None else None,
    )
    db.session.delete(dataset)
    db.session.commit()
