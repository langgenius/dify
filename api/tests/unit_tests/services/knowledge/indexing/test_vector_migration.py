"""Exercise migration sequencing without a network or a Flask application."""

from dataclasses import dataclass, field

import pytest

from core.rag.models.document import ChildDocument, Document
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.vector_migration import (
    MigrationDataset,
    MigrationIndex,
    VectorMigration,
)


@dataclass
class _Store:
    saved: dict[str, str] = field(default_factory=dict)

    def vector_migration_page(self, page: int) -> list[MigrationDataset]:
        if page > 1:
            return []
        return [
            MigrationDataset(DatasetRef("tenant", name), value)
            for name, value in (
                ("malformed", "{"),
                ("bad-type", '{"type":3}'),
                ("bad-prefix", '{"type":"target","vector_store":{"class_prefix":42}}'),
                ("skip", '{"type":"target"}'),
                ("broken", None),
                ("last", None),
            )
        ]

    def vector_documents(self, ref: DatasetRef) -> list[Document]:
        return [Document(page_content="text", metadata={"dataset_id": ref.dataset_id})]

    def save_vector_index(self, ref: DatasetRef, index_struct: str) -> None:
        self.saved[ref.dataset_id] = index_struct


@dataclass
class _Index:
    collection_name: str
    operations: list[str]

    def delete(self) -> None:
        self.operations.append(f"delete {self.collection_name}")
        if self.collection_name == "broken":
            raise OSError("offline")

    def create(self, segments: list[Document] | list[ChildDocument]) -> None:
        self.operations.append(f"create {self.collection_name} {segments[0].page_content}")


def test_only_successful_indexes_are_saved() -> None:
    store = _Store()
    operations: list[str] = []
    reports: list[str] = []

    def prepare(ref: DatasetRef) -> MigrationIndex:
        return MigrationIndex(ref.dataset_id, '{"type":"target"}', _Index(ref.dataset_id, operations))

    migration = VectorMigration(store, "target", prepare)

    migration.run(lambda message, _status: reports.append(message))

    assert operations == ["delete broken", "delete last", "create last text"]
    assert store.saved == {"last": '{"type":"target"}'}
    assert sum(line.startswith("Error creating dataset index: ValidationError") for line in reports) == 3
    assert "Error creating dataset index: OSError offline" in reports
    assert reports[-1] == "Migration complete. Created 1 dataset indexes. Skipped 1 datasets."


def test_keyboard_interrupt_stops_without_recording_a_failure() -> None:
    def interrupt(_ref: DatasetRef) -> MigrationIndex:
        raise KeyboardInterrupt

    store = _Store()
    with pytest.raises(KeyboardInterrupt):
        VectorMigration(store, "target", interrupt).run(lambda _message, _status: None)
    assert not store.saved
