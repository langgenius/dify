"""Dataset ports for tests of use cases that only look knowledge bases up."""

from collections.abc import Collection
from datetime import datetime

from machinery.context import RequestContext
from services.knowledge.datasets.contracts import DatasetListFilter
from services.knowledge.entities.datasets import DatasetDetailRecord, DatasetPage


def _record(dataset_id: str) -> DatasetDetailRecord:
    now = datetime(2026, 1, 1)
    return DatasetDetailRecord(
        id=dataset_id,
        name=dataset_id,
        description=None,
        provider="vendor",
        permission="all_team_members",
        data_source_type=None,
        indexing_technique=None,
        keyword_number=None,
        app_count=0,
        document_count=0,
        word_count=0,
        created_by="account-1",
        author_name=None,
        created_at=now,
        updated_by=None,
        updated_at=now,
        embedding_model=None,
        embedding_model_provider=None,
        embedding_available=None,
        retrieval_model_dict={},
        summary_index_setting=None,
        tags=[],
        doc_form=None,
        external_knowledge_info=None,
        external_retrieval_model=None,
        doc_metadata=[],
        built_in_field_enabled=False,
        pipeline_id=None,
        runtime_mode=None,
        chunk_structure=None,
        icon_info=None,
        is_published=False,
        total_documents=0,
        total_available_documents=0,
        enable_api=False,
        is_multimodal=False,
        permission_keys=[],
        maintainer=None,
    )


class ListedDatasets:
    """Lists those of ``accessible`` a query asks for by id, without model lookups; none by default."""

    def __init__(self, accessible: Collection[str] = ()) -> None:
        self._accessible = accessible

    def list_accessible_datasets(self, context: RequestContext, query: DatasetListFilter) -> DatasetPage:
        assert query.for_selection
        found = [_record(dataset_id) for dataset_id in query.ids if dataset_id in self._accessible]
        page = found[: query.limit]
        return DatasetPage(data=page, has_more=len(found) > len(page), total=len(found), page=1, limit=query.limit)
