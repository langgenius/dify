"""Delete document indexes between bounded database transactions."""

from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from typing import Protocol

from enums import CloudPlan
from enums.knowledge import IndexTechniqueType
from extensions.ext_redis import redis_client
from services.feature_service import FeatureService
from services.knowledge.embedding.vector import Vector
from services.knowledge.entities.document import Document
from services.knowledge.indexing.adapters.redis_lock import RedisKnowledgeIndexingLock
from services.knowledge.indexing.contracts import IndexCleanup, IndexDataset
from services.knowledge.indexing.locks import KnowledgeIndexingLease, document_index_lock_name
from services.knowledge.keyword.jieba import HasKeywordStore, Jieba


def cleanup_workspace_plan(tenant_id: str) -> str:
    """Cache the cleanup plan for ten minutes, retaining the Sandbox window outside Cloud."""
    key = f"features:{tenant_id}"
    cached = redis_client.get(key)
    if cached is not None:
        return cached.decode()
    plan = FeatureService.get_workspace_plan(tenant_id) or CloudPlan.SANDBOX
    redis_client.setex(key, 600, plan)
    return plan


def delete_dataset_keywords(dataset: IndexDataset, commit_deletion: Callable[[], bool]) -> None:
    """Keep the keyword lock across the disable transaction and any subsequent file removal."""
    Jieba(dataset).delete(commit_deletion=commit_deletion)


class IndexCleanupStore(HasKeywordStore, Protocol):
    """Keep SQL reads and confirmations separate from lock checks and provider I/O."""

    def index_cleanup(
        self, dataset_id: str, document_ids: Sequence[str], doc_form: str | None
    ) -> IndexCleanup | None: ...
    def confirm_index_cleanup(
        self, dataset_id: str, document_ids: Sequence[str], summary_ids: Sequence[str]
    ) -> None: ...


_DOCUMENT_CLEANUP_BATCH_SIZE = 16


def document_cleanup_batches(document_ids: Sequence[str]) -> Generator[tuple[str, ...]]:
    unique_ids = sorted(set(document_ids))
    for offset in range(0, len(unique_ids), _DOCUMENT_CLEANUP_BATCH_SIZE):
        yield tuple(unique_ids[offset : offset + _DOCUMENT_CLEANUP_BATCH_SIZE])


@contextmanager
def hold_document_cleanup_locks(document_ids: Sequence[str]) -> Generator[dict[str, KnowledgeIndexingLease]]:
    if len(document_ids) > _DOCUMENT_CLEANUP_BATCH_SIZE:
        raise ValueError("Document cleanup lease batch exceeds the bounded size")
    locks = RedisKnowledgeIndexingLock(redis=redis_client)
    with ExitStack() as stack:
        leases = {
            document_id: stack.enter_context(
                locks.hold(document_index_lock_name(document_id), timeout=600, blocking_timeout=5)
            )
            for document_id in sorted(set(document_ids))
        }
        yield leases
        for lease in leases.values():
            lease.assert_owned()


def update_index_keywords(
    dataset: IndexDataset,
    chunks: list[Document],
    store: HasKeywordStore,
    *,
    deleted_ids: Sequence[str] = (),
) -> None:
    Jieba(dataset).update_texts(chunks, store.keywords, deleted_ids=deleted_ids)


def delete_index_entries(
    dataset: IndexDataset,
    *,
    vector_node_ids: Sequence[str],
    vector_type: str | None,
    keyword_node_ids: Sequence[str],
    store: HasKeywordStore,
) -> None:
    """Delete index entries by node id; the single owner of how each index type is removed.

    High-quality datasets delete ``vector_node_ids`` from the vector store; other datasets
    delete ``keyword_node_ids`` from the keyword table under the dataset keyword lock.
    """
    if dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
        if vector_node_ids:
            Vector(dataset, vector_type=vector_type).delete_by_ids(list(vector_node_ids))
        return
    if not keyword_node_ids:
        return

    update_index_keywords(dataset, [], store, deleted_ids=keyword_node_ids)


def clean_document_indexes(
    *,
    dataset_id: str,
    document_ids: Sequence[str],
    doc_form: str | None,
    store: IndexCleanupStore,
    owned_leases: Mapping[str, KnowledgeIndexingLease] | None = None,
) -> str | None:
    """Clean indexes even when the owning document rows have already been deleted.

    Snapshot the dataset-owned rows, close the read session, remove external
    indexes, then delete the selected summary rows. Child rows retain their
    content until relational cleanup can reclaim their files in the same
    transaction. A failed vector deletion leaves every row available for retry.
    Empty document selections never mean deleting the entire dataset index.
    """
    if not document_ids:
        return None
    if owned_leases is None:
        tenant_id = None
        for batch in document_cleanup_batches(document_ids):
            with hold_document_cleanup_locks(batch) as leases:
                result = clean_document_indexes(
                    dataset_id=dataset_id,
                    document_ids=batch,
                    doc_form=doc_form,
                    store=store,
                    owned_leases=leases,
                )
                tenant_id = result or tenant_id
        return tenant_id
    for document_id in document_ids:
        owned_leases[document_id].assert_owned()
    snapshot = store.index_cleanup(dataset_id, document_ids, doc_form)
    if snapshot is None:
        return None
    for lease in owned_leases.values():
        lease.assert_owned()
    delete_index_entries(
        snapshot.dataset,
        vector_node_ids=snapshot.node_ids,
        vector_type=snapshot.vector_type,
        keyword_node_ids=snapshot.body_node_ids,
        store=store,
    )
    for lease in owned_leases.values():
        lease.assert_owned()
    if snapshot.summary_ids:
        store.confirm_index_cleanup(dataset_id, document_ids, snapshot.summary_ids)
    return snapshot.dataset.tenant_id
