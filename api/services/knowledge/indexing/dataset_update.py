"""Execute the existing dataset index actions for both Celery entry points."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from enums.knowledge import IndexStructureType
from services.knowledge.datasets.contracts import DatasetIndexAction
from services.knowledge.embedding.contracts import read_vector_index
from services.knowledge.entities.document import Document
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.contracts import DatasetIndex, IndexDataset

logger = logging.getLogger(__name__)


class DatasetIndexBusyError(Exception):
    """Defer the entire batch until the collection has no active writers."""


class DatasetIndexStore(Protocol):
    """Claim enabled completed documents under row locks before provider I/O.

    Resolve ownership from the persisted dataset. Each outcome commits separately,
    and failure of a collection reset affects only still-indexing members of this claim.
    """

    def target(self, dataset_id: str) -> tuple[IndexDataset, str | None] | None: ...
    def start_documents(self, ref: DatasetRef, *, action: str) -> tuple[str, ...] | None:
        """Return claimed IDs, an empty tuple for an idle index, or None when another batch owns the work."""
        ...

    def fail_batch(self, ref: DatasetRef, document_ids: tuple[str, ...], *, error: str) -> None: ...
    def chunks(
        self, ref: DocumentRef, *, include_children: bool, multimodal: bool
    ) -> tuple[list[Document], dict[str, str]]: ...
    def finish_document(self, ref: DocumentRef, *, error: str | None, initial_index_struct: str | None) -> None: ...


@dataclass(frozen=True, slots=True)
class DatasetIndexUpdateService:
    store: DatasetIndexStore
    open_index: Callable[[str], DatasetIndex]

    def execute(self, dataset_id: str, action: str) -> None:
        """Run an admitted action. Record reset failures for manual retry and isolate individual load failures."""
        inputs = self.store.target(dataset_id)
        if inputs is None:
            logger.error("Dataset %s not found", dataset_id)
            return
        dataset, form = inputs
        index = self.open_index(form or IndexStructureType.PARAGRAPH_INDEX)
        scope = DatasetRef(dataset.tenant_id, dataset.id)
        removing = action == DatasetIndexAction.REMOVE
        document_ids = self.store.start_documents(scope, action=action)
        if document_ids is None:
            raise DatasetIndexBusyError(dataset_id)
        if removing:
            index.clean(dataset, with_keywords=False)
            return
        updating = action == DatasetIndexAction.UPDATE
        # Even an idle collection can retain the previous embedding dimension.
        if updating:
            try:
                index.clean(dataset, with_keywords=False)
            except Exception as exc:
                if document_ids:
                    self.store.fail_batch(scope, document_ids, error=str(exc))
                raise

        clean_before_load = action == "upgrade"
        for document_id in document_ids:
            ref = scope.document(document_id)
            try:
                chunks, upload_keys = self.store.chunks(
                    ref, include_children=updating, multimodal=updating and dataset.is_multimodal
                )
                initialized = None
                if chunks:
                    # An upgrade cleans the collection once, before the first nonempty document.
                    if clean_before_load:
                        index.clean(dataset, with_keywords=True)
                        clean_before_load = False
                    initialized = index.load(dataset, chunks, upload_keys=upload_keys, include_attachments=updating)
                self.store.finish_document(ref, error=None, initial_index_struct=initialized)
                if initialized and not dataset.index_struct:
                    dataset = dataset.model_copy(update={"index_struct": read_vector_index(initialized)})
            except Exception as exc:
                logger.exception("Failed to index document %s in dataset %s", document_id, dataset_id)
                self.store.finish_document(ref, error=str(exc), initial_index_struct=None)
