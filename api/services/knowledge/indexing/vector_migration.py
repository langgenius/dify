"""Migrate knowledge indexes one dataset at a time, without sharing a transaction."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple, Protocol

from services.knowledge.entities.resource_scope import DatasetRef


class MigrationDataset(NamedTuple):
    ref: DatasetRef
    index_struct: str | None


class MigrationChild(NamedTuple):
    content: str
    node_id: str | None
    node_hash: str | None


class MigrationSegment(NamedTuple):
    document_id: str
    content: str
    node_id: str | None
    node_hash: str | None
    children: tuple[MigrationChild, ...]


class MigrationStore(Protocol):
    """Each call owns its session. Only save_vector_index commits a change."""

    def vector_migration_page(self, page: int) -> list[MigrationDataset]: ...
    def vector_segments(self, ref: DatasetRef) -> list[MigrationSegment]: ...
    def save_vector_index(self, ref: DatasetRef, index_struct: str) -> None: ...


class MigrationIndex(Protocol):
    """A prepared destination whose external writes cannot be rolled back by the store."""

    @property
    def collection_name(self) -> str: ...

    @property
    def index_struct(self) -> str: ...

    def delete(self) -> None: ...
    def create(self, segments: Sequence[MigrationSegment]) -> None: ...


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
        """Report each attempted dataset. Page errors and process interrupts stop the run.

        A dataset error leaves earlier commits intact and never counts as a skip or success.
        Parse stored routes inside this boundary so malformed JSON affects just one dataset.
        """
        report("Starting vector database migration.", Progress.SUCCESS)
        created = skipped = total = 0
        page = 1
        while datasets := self.store.vector_migration_page(page):
            for dataset in datasets:
                total += 1
                dataset_id = dataset.ref.dataset_id
                report(
                    f"Processing the {total} dataset {dataset_id}. {created} created, {skipped} skipped.", Progress.INFO
                )
                report(f"Creating dataset vector database index: {dataset_id}", Progress.INFO)
                try:
                    route = json.loads(dataset.index_struct) if dataset.index_struct else None
                    if route and route["type"] == self.target:
                        skipped += 1
                    else:
                        self._rebuild(dataset.ref, report)
                        created += 1
                        report(f"Successfully migrated dataset {dataset_id}.", Progress.INFO)
                except Exception as exc:
                    report(f"Error creating dataset index: {type(exc).__name__} {exc}", Progress.ERROR)
            page += 1
        report(f"Migration complete. Created {created} dataset indexes. Skipped {skipped} datasets.", Progress.SUCCESS)

    def _rebuild(self, ref: DatasetRef, report: Reporter) -> None:
        """Publish the target route only after all external operations succeed.

        Deleting the previous target is irreversible. On failure the database keeps
        the original route so a later run can retry the dataset.
        """
        index = self.prepare(ref)
        report(f"Migrating dataset {ref.dataset_id}.", Progress.INFO)
        label = f"vector index {index.collection_name} for dataset {ref.dataset_id}."
        try:
            index.delete()
        except Exception:
            report(f"Failed to delete {label}", Progress.ERROR)
            raise
        report(f"Deleted {label}", Progress.SUCCESS)

        segments = self.store.vector_segments(ref)
        if segments:
            count = len(segments)
            report(
                f"Creating vector index with {count} documents of {count} segments for dataset {ref.dataset_id}.",
                Progress.SUCCESS,
            )
            try:
                index.create(segments)
            except Exception:
                # Keep the existing CLI error text for operators parsing command output.
                report(f"Failed to created vector index for dataset {ref.dataset_id}.", Progress.ERROR)
                raise
            report(f"Created vector index for dataset {ref.dataset_id}.", Progress.SUCCESS)
        self.store.save_vector_index(ref, index.index_struct)
