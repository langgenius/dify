import uuid
from typing import override

from dify_vdb_pgvector.pgvector import PGVector, PGVectorConfig

from core.rag.datasource.vdb.vector_integration_test_support import (
    AbstractVectorTest,
)
from core.rag.models.document import Document


class PGVectorTest(AbstractVectorTest):
    def __init__(self):
        super().__init__()
        self.vector = PGVector(
            collection_name=self.collection_name,
            config=PGVectorConfig(
                host="localhost",
                port=5433,
                user="postgres",
                password="difyai123456",
                database="dify",
                min_connection=1,
                max_connection=5,
            ),
        )

    def search_by_full_text_matches_any_query_word(self):
        """A question matches chunks that contain some of its words, best match first."""
        refund_id = str(uuid.uuid4())
        shipping_id = str(uuid.uuid4())
        self.vector.add_texts(
            documents=[
                Document(
                    page_content="You can get a refund within 30 days of purchase.",
                    metadata={"doc_id": refund_id, "document_id": refund_id, "dataset_id": self.dataset_id},
                ),
                Document(
                    page_content="Shipping takes 5 days.",
                    metadata={"doc_id": shipping_id, "document_id": shipping_id, "dataset_id": self.dataset_id},
                ),
            ],
            embeddings=[self.example_embedding] * 2,
        )

        hits = self.vector.search_by_full_text(query="How many days do I have to get a refund?", top_k=10)
        assert [doc.metadata["doc_id"] for doc in hits] == [refund_id, shipping_id]

        assert self.vector.search_by_full_text(query="the", top_k=10) == []

    @override
    def run_all_tests(self):
        super().run_all_tests()
        self.create_vector()
        self.search_by_full_text_matches_any_query_word()
        self.delete_vector()


def test_pgvector(setup_mock_redis):
    PGVectorTest().run_all_tests()
