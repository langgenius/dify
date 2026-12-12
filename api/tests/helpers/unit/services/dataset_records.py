"""Dataset detail records for knowledge service tests."""

from datetime import UTC, datetime

from services.knowledge.entities.datasets import DatasetDetailRecord


def make_dataset_record(
    dataset_id: str,
    *,
    provider: str = "vendor",
    permission: str = "only_me",
    created_by: str = "account-1",
    maintainer: str | None = None,
) -> DatasetDetailRecord:
    """A complete dataset detail record with neutral values for the fields a test does not name."""
    return DatasetDetailRecord(
        id=dataset_id,
        name=dataset_id,
        description=None,
        provider=provider,
        permission=permission,
        data_source_type=None,
        indexing_technique="high_quality",
        keyword_number=None,
        app_count=0,
        document_count=0,
        word_count=0,
        created_by=created_by,
        author_name=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_by=None,
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        embedding_model=None,
        embedding_model_provider=None,
        embedding_available=True,
        retrieval_model_dict={},
        summary_index_setting=None,
        tags=[],
        doc_form=None,
        external_knowledge_info=None,
        external_retrieval_model=None,
        doc_metadata=[],
        built_in_field_enabled=False,
        pipeline_id=None,
        runtime_mode="general",
        chunk_structure=None,
        icon_info=None,
        is_published=False,
        total_documents=0,
        total_available_documents=0,
        enable_api=False,
        is_multimodal=False,
        permission_keys=[],
        maintainer=maintainer,
    )
