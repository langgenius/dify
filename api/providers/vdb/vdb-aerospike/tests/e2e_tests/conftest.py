import os
import uuid

import pytest
from dify_vdb_aerospike import AerospikeVector, load_config
from dify_vdb_aerospike.connection import close_all

from core.rag.models.document import Document

CONCURRENCY_WORKERS = 8
CONCURRENCY_TIMEOUT_S = 60.0


@pytest.fixture
def aerospike_config():
    """Config for the disposable endpoint.

    Live tests SKIP (not fail) when ``AEROSPIKE_TEST_DISPOSABLE != "1"`` so
    default CI without an Aerospike image stays green — this deliberately
    replaces the standalone suite's fail-on-missing-infrastructure rule.
    """
    if os.environ.get("AEROSPIKE_TEST_DISPOSABLE") != "1":
        pytest.skip("Set AEROSPIKE_TEST_DISPOSABLE=1 and AEROSPIKE_TEST_* for a disposable Aerospike server")
    return load_config(
        {
            "AEROSPIKE_HOST": os.environ.get("AEROSPIKE_TEST_HOST", "localhost"),
            "AEROSPIKE_PORT": os.environ.get("AEROSPIKE_TEST_PORT", "3000"),
            "AEROSPIKE_NAMESPACE": os.environ.get("AEROSPIKE_TEST_NAMESPACE", "test"),
            "AEROSPIKE_SET": os.environ.get("AEROSPIKE_TEST_SET", "dify_vdb_test"),
        }
    )


@pytest.fixture
def adapter_factory(aerospike_config):
    """Require an explicit disposable endpoint; delete only this test's unique collections."""
    created = []

    def make(dataset_id=None, collection_name=None):
        adapter = AerospikeVector(
            collection_name or f"test_{uuid.uuid4().hex}",
            dataset_id=dataset_id or f"ds_{uuid.uuid4().hex}",
            config=aerospike_config,
        )
        created.append(adapter)
        return adapter

    yield make
    errors = []
    for adapter in created:
        try:
            adapter.delete()
        except Exception as exc:
            errors.append(f"{adapter.collection_name}: {exc}")
    close_all()
    if errors:
        pytest.fail("Test-owned records may remain: " + "; ".join(errors))


@pytest.fixture
def make_document():
    def _make(doc_id: str, content: str = "text", **metadata):
        return Document(page_content=content, metadata={"doc_id": doc_id, **metadata})

    return _make


@pytest.fixture
def colliding_adapters(adapter_factory):
    """Two adapters sharing one ``collection_name`` with distinct dataset ids —
    the real production collision (Dify shares a collection name across
    datasets via DatasetCollectionBinding)."""
    shared = f"test_{uuid.uuid4().hex}"
    return adapter_factory(collection_name=shared), adapter_factory(collection_name=shared)
