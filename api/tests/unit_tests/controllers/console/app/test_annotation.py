from controllers.console.app import annotation as annotation_module
from tasks.annotation.batch_import_annotations_task import batch_import_annotations_task


def test_annotation_list_query_defaults() -> None:
    """Test AnnotationListQuery with default parameters."""
    query = annotation_module.AnnotationListQuery()
    assert query.page == 1
    assert query.limit == 20
    assert query.keyword == ""


class TestAnnotationImportTaskOptimization:
    """Test optimizations in batch import task."""

    def test_task_is_registered_with_queue(self) -> None:
        """Test that task is registered with the correct queue."""
        # Celery sets `queue` on the registered task at runtime; the Task type does not declare it.
        assert batch_import_annotations_task.queue == "dataset"  # pyrefly: ignore[missing-attribute]
