import pytest
from sqlalchemy.orm import Session

from models.dataset import DatasetCollectionBinding
from models.enums import CollectionBindingType
from repositories.knowledge.dataset_read_repository import require_annotation_collection_binding


def test_annotation_tasks_cannot_target_a_dataset_collection(sqlite_session: Session) -> None:
    def binding(kind: CollectionBindingType) -> DatasetCollectionBinding:
        return DatasetCollectionBinding(
            provider_name="provider", model_name="model", type=kind, collection_name=kind.value
        )

    annotation = binding(CollectionBindingType.ANNOTATION)
    dataset = binding(CollectionBindingType.DATASET)
    sqlite_session.add_all([annotation, dataset])
    sqlite_session.flush()

    assert require_annotation_collection_binding(sqlite_session, binding_id=annotation.id) is annotation
    for binding_id in (dataset.id, "missing"):
        with pytest.raises(ValueError, match="Dataset collection binding not found"):
            require_annotation_collection_binding(sqlite_session, binding_id=binding_id)
