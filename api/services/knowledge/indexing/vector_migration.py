"""Migrate knowledge indexes one dataset at a time, without sharing a transaction."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel

from core.rag.datasource.vdb.vector_base import VectorStoreDict
from core.rag.models.document import ChildDocument, Document
from services.knowledge.entities.resource_scope import DatasetRef


class IndexRoute(BaseModel, frozen=True, hide_input_in_errors=True):
    type: str
    vector_store: VectorStoreDict | None = None  # Legacy routes may contain only the backend type.


@dataclass(frozen=True)
class MigrationDataset:
    ref: DatasetRef
    index_struct: str | None


class MigrationStore(Protocol):
    """Each call owns its session. Only save_vector_index commits a change."""

    def vector_migration_page(self, page: int) -> list[MigrationDataset]: ...
    def vector_documents(self, ref: DatasetRef) -> list[Document]: ...
    def save_vector_index(self, ref: DatasetRef, index_struct: str) -> None: ...


class VectorWriter(Protocol):
    def delete(self) -> None: ...
    def create(self, texts: list[Document] | list[ChildDocument], /) -> None: ...


@dataclass(frozen=True)
class MigrationIndex:
    collection_name: str
    index_struct: str
    vector: VectorWriter


class Progress(StrEnum):
    INFO = "info"
    SUCCESS = "success"
    ERROR = "error"


type Reporter = Callable[[str, Progress], None]


@dataclass(frozen=True)
class VectorMigration:
    store: MigrationStore
    target: str | None
    prepare: Callable[[DatasetRef], MigrationIndex]

    def run(self, report: Reporter) -> None:
        """Isolate per-dataset errors, including malformed routes. Page errors and interrupts propagate."""
        report("Starting vector database migration.", Progress.SUCCESS)
        created = skipped = total = 0
        page = 1
        while datasets := self.store.vector_migration_page(page):
            for dataset in datasets:
                total += 1
                dataset_id = dataset.ref.dataset_id
                counts = f"{created} created, {skipped} skipped."
                report(f"Processing the {total} dataset {dataset_id}. {counts}", Progress.INFO)
                report(f"Creating dataset vector database index: {dataset_id}", Progress.INFO)
                try:
                    route = dataset.index_struct
                    if route and IndexRoute.model_validate_json(route).type == self.target:
                        skipped += 1
                    else:
                        self.store.save_vector_index(dataset.ref, self._rebuild(dataset.ref, report))
                        created += 1
                        report(f"Successfully migrated dataset {dataset_id}.", Progress.INFO)
                except Exception as exc:
                    report(f"Error creating dataset index: {type(exc).__name__} {exc}", Progress.ERROR)
            page += 1
        report(f"Migration complete. Created {created} dataset indexes. Skipped {skipped} datasets.", Progress.SUCCESS)

    def _rebuild(self, ref: DatasetRef, report: Reporter) -> str:
        """Release the client before saving. Failures preserve the old route but cannot undo external deletes."""
        index = self.prepare(ref)
        report(f"Migrating dataset {ref.dataset_id}.", Progress.INFO)
        label = f"vector index {index.collection_name} for dataset {ref.dataset_id}."
        try:
            index.vector.delete()
        except Exception:
            report(f"Failed to delete {label}", Progress.ERROR)
            raise
        report(f"Deleted {label}", Progress.SUCCESS)

        if documents := self.store.vector_documents(ref):
            count = len(documents)
            report(
                f"Creating vector index with {count} documents of {count} segments for dataset {ref.dataset_id}.",
                Progress.SUCCESS,
            )
            try:
                index.vector.create(documents)
                if children := [child for doc in documents for child in doc.children or ()]:
                    index.vector.create(children)
            except Exception:
                # Keep the existing CLI error text for operators parsing command output.
                report(f"Failed to created vector index for dataset {ref.dataset_id}.", Progress.ERROR)
                raise
            report(f"Created vector index for dataset {ref.dataset_id}.", Progress.SUCCESS)
        return index.index_struct
