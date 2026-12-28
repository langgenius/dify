"""In-memory stand-in for ``Vector`` from ``core.rag.datasource.vdb.vector_factory``."""

import json
from collections.abc import Callable, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.rag.models.document import AttachmentDocument
from core.rag.models.document import Document as IndexDocument
from models.dataset import Dataset, DatasetCollectionBinding
from repositories.knowledge.dataset_read_repository import resolve_dataset_vector_type


class InMemoryVectorStore:
    """Vector collections keyed by dataset id, in place of a vector database.

    ``Vector`` has no Protocol to implement, so a test puts ``store.vector`` in place of the
    ``Vector`` name that the code under test imports. Like pgvector, ``create`` inserts vectors
    under their node ids next to the ones already stored and rejects a node id the collection
    already holds, and ``delete`` drops the dataset's whole collection.

    ``on_slow_work`` runs wherever production can wait for the network: before a collection is
    opened, written or deleted. A test can use it to look at what the caller holds meanwhile.

    ``tests/unit_tests/tasks/test_deal_dataset_index_update_task.py`` depends on all of this and
    has the store's own tests.
    """

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, str]] = {}
        self.on_slow_work: Callable[[], None] = lambda: None

    def vector(self, dataset: Dataset, *, session: Session, vector_type: str | None = None) -> "InMemoryVector":
        """Open the dataset's collection as ``Vector(dataset, session=...)`` does with Qdrant.

        That resolves a missing ``vector_type`` and looks up the collection binding in ``session``,
        and sets a missing ``dataset.index_struct``, which the caller has to commit.
        """
        if vector_type is None:
            vector_type = resolve_dataset_vector_type(
                dataset, session=session, vector_store="in-memory", whitelist_enabled=True
            )
        if dataset.index_struct is None:
            dataset.index_struct = json.dumps({"type": vector_type, "vector_store": {"class_prefix": dataset.id}})
        self.on_slow_work()
        session.scalar(
            select(DatasetCollectionBinding.id).where(DatasetCollectionBinding.id == dataset.collection_binding_id)
        )
        return InMemoryVector(self, dataset.id)


class InMemoryVector:
    def __init__(self, store: InMemoryVectorStore, dataset_id: str) -> None:
        self._store = store
        self._dataset_id = dataset_id

    def create(self, texts: list[IndexDocument], **_kwargs: object) -> None:
        if not texts:
            return
        self._store.on_slow_work()
        collection = self._store.collections.setdefault(self._dataset_id, {})
        incoming = {str(text.metadata["doc_id"]): text.page_content for text in texts}
        duplicates = sorted(incoming.keys() & collection.keys())
        if duplicates:
            raise ValueError(f"duplicate node ids: {duplicates}")
        collection.update(incoming)

    def create_multimodal(
        self, file_documents: list[AttachmentDocument], *, upload_file_keys: Mapping[str, str]
    ) -> None:
        """Store each file's storage key under the file's id. A file without a key is skipped."""
        if not file_documents:
            return
        self._store.on_slow_work()
        file_ids = [str(file_document.metadata["doc_id"]) for file_document in file_documents]
        self._store.collections.setdefault(self._dataset_id, {}).update(
            {file_id: upload_file_keys[file_id] for file_id in file_ids if file_id in upload_file_keys}
        )

    def delete(self) -> None:
        self._store.on_slow_work()
        self._store.collections.pop(self._dataset_id, None)
