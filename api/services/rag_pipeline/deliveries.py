"""Recovery of published document runs after an interrupted broker delivery or worker."""

import logging
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.locks import (
    KnowledgeIndexingLock,
    KnowledgeIndexingLockBusyError,
    document_index_lock_name,
)

logger = logging.getLogger(__name__)


class PipelineDeliveryStore(Protocol):
    def due_pipeline_deliveries(self) -> list[tuple[str, dict]]: ...
    def recover_pipeline_delivery(self, ref: DocumentRef, log_id: str) -> bool: ...


class PipelineDeliveries:
    def __init__(
        self,
        store: PipelineDeliveryStore,
        locks: KnowledgeIndexingLock,
        dispatch: Callable[[Sequence[RagPipelineInvokeEntity]], None],
    ) -> None:
        self._store = store
        self._locks = locks
        self._dispatch = dispatch

    def hold(self, document_id: str):
        return self._locks.hold(document_index_lock_name(document_id), timeout=600)

    def recover(self) -> None:
        for log_id, payload in self._store.due_pipeline_deliveries():
            try:
                job = RagPipelineInvokeEntity.model_validate(payload)
                entity: dict[str, Any] = job.application_generate_entity
                ref = DatasetRef(job.tenant_id, entity["dataset_id"]).document(entity["document_id"])
                with self.hold(ref.document_id) as lease:
                    lease.assert_owned()
                    waiting = self._store.recover_pipeline_delivery(ref, log_id)
                if waiting:
                    self._dispatch([job])
            except KnowledgeIndexingLockBusyError:
                continue
            except Exception:
                logger.exception("Unable to recover pipeline execution %s", log_id)
