from core.entities.knowledge_entities import PipelineDataset


def test_pipeline_dataset_normalizes_none_description() -> None:
    # Arrange / Act
    dataset = PipelineDataset(
        id="dataset-1",
        name="Dataset",
        description=None,
        chunk_structure="parent-child",
    )

    # Assert
    assert dataset.description == ""
