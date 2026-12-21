from unittest.mock import patch

from services.knowledge.datasets.task_gateway import (
    dispatch_dataset_cleanup,
)
from services.knowledge.entities.datasets import DatasetCleanupRecord


def test_dataset_cleanup_preserves_legacy_task_arguments() -> None:
    cleanup = DatasetCleanupRecord(
        "dataset-1",
        "tenant-1",
        "high_quality",
        "index-struct",
        "binding-1",
        "hierarchical_model",
        "pipeline-1",
    )

    with patch("tasks.clean_dataset_task.clean_dataset_task.delay") as task:
        dispatch_dataset_cleanup(cleanup)

    task.assert_called_once_with(
        "dataset-1",
        "tenant-1",
        "high_quality",
        "index-struct",
        "binding-1",
        "hierarchical_model",
        "pipeline-1",
    )
