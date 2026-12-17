"""In-memory stand-in for ``Vector`` from ``core.rag.datasource.vdb.vector_factory``."""

from core.rag.models.document import Document as IndexDocument
from models.dataset import Dataset


class InMemoryVectorStore:
    """Vector collections keyed by dataset id, in place of a vector database.

    ``Vector`` has no Protocol to implement, so a test puts ``store.vector`` in place of the
    ``Vector`` name that the code under test imports. Like pgvector, ``create`` inserts vectors
    under their node ids next to the ones already stored and rejects a node id the collection
    already holds, and ``delete`` drops the dataset's whole collection.
    ``tests/unit_tests/tasks/test_deal_dataset_index_update_task.py`` depends on all three and
    has the store's own test.
    """

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, str]] = {}

    def vector(self, dataset: Dataset, **_kwargs: object) -> "InMemoryVector":
        """Stand in for ``Vector(dataset, session=...)``; the store needs no session."""
        return InMemoryVector(self, dataset.id)


class InMemoryVector:
    def __init__(self, store: InMemoryVectorStore, dataset_id: str) -> None:
        self._store = store
        self._dataset_id = dataset_id

    def create(self, texts: list[IndexDocument], **_kwargs: object) -> None:
        collection = self._store.collections.setdefault(self._dataset_id, {})
        incoming = {str(text.metadata["doc_id"]): text.page_content for text in texts}
        duplicates = sorted(incoming.keys() & collection.keys())
        if duplicates:
            raise ValueError(f"duplicate node ids: {duplicates}")
        collection.update(incoming)

    def delete(self) -> None:
        self._store.collections.pop(self._dataset_id, None)
