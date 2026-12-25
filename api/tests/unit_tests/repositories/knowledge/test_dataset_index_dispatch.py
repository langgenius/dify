from unittest.mock import patch

from sqlalchemy.orm import Session, sessionmaker

from repositories.knowledge.datasets.dataset_repository import publish_index_update_after_commit
from services.knowledge.datasets.contracts import DatasetIndexAction
from services.knowledge.datasets.task_gateway import dispatch_dataset_index_update


def test_dataset_index_tasks_publish_only_after_commit(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with (
        patch("tasks.deal_dataset_vector_index_task.deal_dataset_vector_index_task.delay") as vector,
        patch("tasks.regenerate_summary_index_task.regenerate_summary_index_task.delay") as summary,
    ):
        with sqlite_session_factory.begin() as session:
            publish_index_update_after_commit(
                session,
                dispatch=dispatch_dataset_index_update,
                dataset_id="dataset-1",
                action=DatasetIndexAction.UPDATE,
                from_rag_pipeline=False,
            )
            vector.assert_not_called()
            summary.assert_not_called()

        vector.assert_called_once_with("dataset-1", DatasetIndexAction.UPDATE.value)
        summary.assert_called_once_with(
            "dataset-1",
            regenerate_reason="embedding_model_changed",
            regenerate_vectors_only=True,
        )


def test_rag_pipeline_index_task_uses_pipeline_task_owner(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with patch("tasks.deal_dataset_index_update_task.deal_dataset_index_update_task.delay") as task:
        with sqlite_session_factory.begin() as session:
            publish_index_update_after_commit(
                session,
                dispatch=dispatch_dataset_index_update,
                dataset_id="dataset-1",
                action=DatasetIndexAction.REMOVE,
                from_rag_pipeline=True,
            )
        task.assert_called_once_with("dataset-1", DatasetIndexAction.REMOVE.value)


def test_rollback_does_not_publish(sqlite_session_factory: sessionmaker[Session]) -> None:
    with patch("tasks.deal_dataset_vector_index_task.deal_dataset_vector_index_task.delay") as task:
        with sqlite_session_factory() as session:
            session.begin()
            publish_index_update_after_commit(
                session,
                dispatch=dispatch_dataset_index_update,
                dataset_id="dataset",
                action=DatasetIndexAction.UPDATE,
                from_rag_pipeline=False,
            )
            session.rollback()
        task.assert_not_called()
