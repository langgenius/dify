from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.app import annotation as annotation_module
from extensions.application_services import knowledge
from models.dataset import DatasetCollectionBinding
from models.enums import CollectionBindingType
from models.model import App, AppAnnotationSetting, AppMode, MessageAnnotation
from tasks.annotation import batch_import_annotations_task as batch_module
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


def test_failed_annotation_indexing_releases_reader_and_leaves_no_rows(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    binding = DatasetCollectionBinding(
        provider_name="provider",
        model_name="model",
        type=CollectionBindingType.ANNOTATION,
        collection_name="collection",
    )
    app = App(id="app", tenant_id="tenant", name="Test", mode=AppMode.CHAT, enable_site=False, enable_api=False)
    setting = AppAnnotationSetting(
        app_id="app",
        collection_binding_id=binding.id,
        score_threshold=0.8,
        created_user_id="actor",
        updated_user_id="actor",
    )
    with sqlite_session_factory.begin() as writer:
        writer.add_all([binding, app, setting])
    reader = sqlite_session_factory()
    monkeypatch.setattr(batch_module.session_factory, "create_session", lambda: reader)
    monkeypatch.setattr(batch_module, "redis_client", Mock())
    monkeypatch.setattr(knowledge.dify_config, "VECTOR_STORE", "qdrant")
    states: list[bool] = []

    def offline_provider(*_args: object, **_kwargs: object) -> None:
        states.append(reader.in_transaction())
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(knowledge, "Vector", offline_provider)
    batch_import_annotations_task.run("job", [{"question": "q", "answer": "a"}], "app", "tenant", "actor")
    assert states == [False]
    with sqlite_session_factory() as check:
        assert check.scalar(select(MessageAnnotation)) is None
