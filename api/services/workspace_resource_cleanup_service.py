"""Schedule deletion of application and knowledge resources in an enterprise workspace."""

from sqlalchemy import select

from extensions.ext_database import db
from models import App, Dataset
from services.app_service import AppService
from tasks.clean_dataset_task import clean_dataset_task


def cleanup_workspace_resources(workspace_id: str) -> None:
    """Retain the tenant and memberships. Propagate failures so Enterprise can retry."""
    apps = db.session.scalars(select(App).where(App.tenant_id == workspace_id)).all()
    for app in apps:
        AppService().delete_app(app, workspace_cleanup=True)

    datasets = db.session.scalars(select(Dataset).where(Dataset.tenant_id == workspace_id)).all()
    for dataset in datasets:
        # Include empty and incomplete datasets, which the member deletion signal skips.
        clean_dataset_task.delay(
            dataset.id,
            workspace_id,
            dataset.indexing_technique,
            dataset.index_struct,
            dataset.collection_binding_id,
            dataset.doc_form or "text_model",
            dataset.pipeline_id,
        )
        db.session.delete(dataset)
        db.session.commit()
