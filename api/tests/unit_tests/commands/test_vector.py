"""CLI contracts for vector database migration."""

import json
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner
from flask import Flask
from sqlalchemy import Engine, event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from commands import vector
from core.rag.datasource.vdb import vector_factory
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory, Vector
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.entities import ParentMode
from core.rag.index_processor.constant.index_type import IndexStructureType
from core.rag.models.document import ChildDocument
from core.rag.models.document import Document as VectorDocument
from extensions.ext_database import db
from models.dataset import ChildChunk, Dataset, DatasetCollectionBinding, DatasetProcessRule, Document, DocumentSegment
from models.enums import (
    CollectionBindingType,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    ProcessRuleMode,
    SegmentStatus,
)

_KNOWLEDGE_DONE = "Migration complete. Created 0 dataset indexes. Skipped 0 datasets."
_ANNOTATION_DONE = "Migration complete. Created 0 app annotation indexes. Skipped 0 apps."


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ([], [_KNOWLEDGE_DONE, _ANNOTATION_DONE]),
        (["--scope", "knowledge"], [_KNOWLEDGE_DONE]),
        (["--scope", "annotation"], [_ANNOTATION_DONE]),
    ],
)
def test_vdb_migrate_dispatch(sqlite_engine: Engine, args: list[str], expected: list[str]) -> None:
    """Run both real migration paths on an empty database and check scope and order."""
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = sqlite_engine.url
    db.init_app(app)
    with app.app_context():
        try:
            result = CliRunner().invoke(vector.vdb_migrate, args, catch_exceptions=False)
        finally:
            db.engine.dispose()

    assert result.exit_code == 0
    assert [line for line in result.output.splitlines() if line.startswith("Migration complete.")] == expected


def test_empty_database() -> None:
    result = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)

    assert result.exit_code == 0
    assert result.output.splitlines() == [
        "Starting vector database migration.",
        _KNOWLEDGE_DONE,
    ]


def test_skip_and_missing_binding(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(VECTOR_STORE="qdrant")
    with sqlite_session_factory.begin() as session:
        for name, index in (("done", '{"type": "qdrant"}'), ("broken", None)):
            session.add(
                Dataset(
                    id=name,
                    tenant_id="tenant",
                    name=name,
                    provider="vendor",
                    created_by="owner",
                    indexing_technique="high_quality",
                    collection_binding_id="missing",
                    index_struct=index,
                )
            )

    result = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)

    assert result.exit_code == 0
    assert result.output.count("Error creating dataset index: ValueError Dataset Collection Binding not found") == 1
    assert result.output.endswith("Migration complete. Created 0 dataset indexes. Skipped 1 datasets.\n")


def _dataset(number: int) -> Dataset:
    row = Dataset(
        id=str(number),
        tenant_id="tenant",
        name=f"docs-{number}",
        provider="vendor",
        created_by="owner",
        indexing_technique="high_quality",
    )
    row.created_at = datetime(2025, 1, 1) - timedelta(seconds=number)
    return row


@pytest.fixture
def local_qdrant(tmp_path: Path, config_overrides: Callable[..., None]) -> str:
    """Route migrations to a private on-disk Qdrant collection seeded with one point per dataset."""
    pytest.importorskip("dify_vdb_qdrant.qdrant_vector")
    from qdrant_client import QdrantClient, models

    path = str(tmp_path / "qdrant")
    config_overrides(VECTOR_STORE="qdrant", QDRANT_URL=f"path:{path}")
    with closing(QdrantClient(path=path)) as client:
        client.create_collection("shared", vectors_config=models.VectorParams(size=1, distance=models.Distance.COSINE))
    return path


def _seed_points(path: str, ids: range) -> None:
    """Insert points in separate dataset groups and release the local storage lock before the CLI runs."""
    from qdrant_client import QdrantClient, models

    with closing(QdrantClient(path=path)) as client:
        client.upsert(
            "shared", points=[models.PointStruct(id=i, vector=[1.0], payload={"group_id": str(i)}) for i in ids]
        )


def _remaining_points(path: str) -> set[int | str]:
    """Read all surviving points from the small shared collection after migration."""
    from qdrant_client import QdrantClient

    with closing(QdrantClient(path=path)) as client:
        points, cursor = client.scroll("shared", limit=100)
        assert cursor is None
        return {point.id for point in points}


def _bind_datasets(session: Session, datasets: list[Dataset]) -> None:
    """Bind the supplied datasets to a single collection in the caller's transaction."""
    binding = DatasetCollectionBinding(
        provider_name="test", model_name="model", type=CollectionBindingType.DATASET, collection_name="shared"
    )
    session.add(binding)
    for dataset in datasets:
        dataset.collection_binding_id = binding.id
    session.add_all(datasets)


def test_retry_only_failed_dataset_across_pages(
    sqlite_session_factory: sessionmaker[Session], local_qdrant: str
) -> None:
    """Reject dataset 50's route after deletion, then verify the retry affects only its group."""
    ids = range(1, 52)
    _seed_points(local_qdrant, ids)
    route = AbstractVectorFactory.gen_index_struct_dict(VectorType.QDRANT, "shared")
    with sqlite_session_factory.begin() as session:
        rows = [_dataset(i) for i in ids]
        rows[0].index_struct = json.dumps(route)
        _bind_datasets(session, rows)
        session.connection().exec_driver_sql(
            """CREATE TRIGGER reject_index BEFORE UPDATE OF index_struct ON datasets
            WHEN NEW.id = '50' BEGIN SELECT RAISE(ABORT, 'write rejected'); END"""
        )

    first = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)
    assert first.exit_code == 0
    assert first.output.count("Error creating dataset index: IntegrityError") == 1
    assert first.output.endswith("Migration complete. Created 49 dataset indexes. Skipped 1 datasets.\n")
    assert [line for line in first.output.splitlines() if line.startswith("Deleted vector index")] == [
        f"Deleted vector index shared for dataset {i}." for i in range(2, 52)
    ]
    assert _remaining_points(local_qdrant) == {1}
    with sqlite_session_factory.begin() as session:
        assert list(session.scalars(select(Dataset.id).where(Dataset.index_struct.is_(None)))) == ["50"]
        session.connection().exec_driver_sql("DROP TRIGGER reject_index")

    _seed_points(local_qdrant, ids)
    retry = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)
    assert retry.exit_code == 0
    assert retry.output.endswith("Migration complete. Created 1 dataset indexes. Skipped 50 datasets.\n")
    assert _remaining_points(local_qdrant) == set(ids) - {50}
    with sqlite_session_factory() as session:
        assert all(row.index_struct_dict == route for row in session.scalars(select(Dataset)))


def test_empty_dataset_clears_only_its_own_local_qdrant_points(
    local_qdrant: str, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Migrating an empty dataset must leave other groups in its collection intact."""
    _seed_points(local_qdrant, range(1, 3))
    with sqlite_session_factory.begin() as session:
        _bind_datasets(session, [_dataset(1)])

    result = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)
    assert result.exit_code == 0
    assert "Successfully migrated dataset 1." in result.output
    assert _remaining_points(local_qdrant) == {2}


def _seed_documents(session: Session, *, doc_form: IndexStructureType, with_children: bool) -> None:
    previous = _dataset(1)
    previous.index_struct = json.dumps(AbstractVectorFactory.gen_index_struct_dict(VectorType.MILVUS, "previous"))
    _bind_datasets(session, [previous, _dataset(2)])
    rule = DatasetProcessRule(
        dataset_id="1",
        mode=ProcessRuleMode.HIERARCHICAL,
        rules=f'{{"parent_mode": "{ParentMode.FULL_DOC}"}}',
        created_by="owner",
    )
    session.add(rule)
    session.flush()
    for name in ("active", "disabled", "archived", "incomplete"):
        doc = Document(
            id=name,
            tenant_id="tenant",
            dataset_id="1",
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            data_source_info="{}",
            batch="batch",
            name=name,
            created_from=DocumentCreatedFrom.WEB,
            created_by="owner",
            indexing_status=IndexingStatus.WAITING if name == "incomplete" else IndexingStatus.COMPLETED,
            enabled=name != "disabled",
            archived=name == "archived",
            doc_form=doc_form,
        )
        doc.dataset_process_rule_id = rule.id
        session.add(doc)
        for position in (1, 2, 3):
            segment = DocumentSegment(
                tenant_id="tenant",
                dataset_id="1",
                document_id=name,
                position=position,
                content=name,
                word_count=1,
                tokens=1,
                created_by="owner",
                enabled=position != 2,
                status=SegmentStatus.WAITING if position == 3 else SegmentStatus.COMPLETED,
                index_node_id="parent",
                index_node_hash="hash",
            )
            session.add(segment)
            if with_children and name == "active" and position == 1:
                session.flush()
                for child in (2, 1):
                    session.add(
                        ChildChunk(
                            tenant_id="tenant",
                            dataset_id="1",
                            document_id=name,
                            segment_id=segment.id,
                            position=child,
                            content=str(child),
                            word_count=1,
                            created_by="owner",
                            index_node_id=f"child-{child}",
                            index_node_hash=f"hash-{child}",
                        )
                    )


@pytest.mark.parametrize(
    ("failure", "doc_form", "with_children"),
    [
        (None, IndexStructureType.PARAGRAPH_INDEX, False),
        (None, IndexStructureType.PARENT_CHILD_INDEX, False),
        (None, IndexStructureType.PARENT_CHILD_INDEX, True),
        ("delete", IndexStructureType.PARENT_CHILD_INDEX, True),
        ("parents", IndexStructureType.PARENT_CHILD_INDEX, True),
        ("children", IndexStructureType.PARENT_CHILD_INDEX, True),
    ],
)
def test_rebuild_releases_connections(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    local_qdrant: str,
    monkeypatch: pytest.MonkeyPatch,
    failure: str | None,
    doc_form: IndexStructureType,
    with_children: bool,
) -> None:
    """Rebuild through the real vector client, observing connection leases and injecting one failure."""
    _seed_points(local_qdrant, range(1, 3))
    with sqlite_session_factory.begin() as session:
        _seed_documents(session, doc_form=doc_form, with_children=with_children)

    calls: list[str] = []
    batches: list[list[VectorDocument | ChildDocument]] = []
    leases: set[ConnectionPoolEntry] = set()

    @event.listens_for(sqlite_engine, "checkout")
    def checkout(_connection: DBAPIConnection, record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
        leases.add(record)

    @event.listens_for(sqlite_engine, "checkin")
    def checkin(_connection: DBAPIConnection | None, record: ConnectionPoolEntry) -> None:
        leases.remove(record)

    def record(client: Vector, operation: str) -> None:
        assert not leases
        assert client._session is not None
        assert not client._session.in_transaction()
        calls.append(f"{client._dataset.id}:{operation}")
        if client._dataset.id == "1" and operation == failure:
            raise OSError("offline")

    delete = Vector.delete
    create = Vector.create

    def checked_delete(client: Vector) -> None:
        record(client, "delete")
        delete(client)

    def checked_create(client: Vector, documents: list[VectorDocument | ChildDocument]) -> None:
        batches.append(documents)
        record(client, "parents" if isinstance(documents[0], VectorDocument) else "children")
        create(client, documents)

    def embed(_model: vector_factory._LazyEmbeddings, texts: list[str]) -> list[list[float]]:
        return [[1.0] for _ in texts]

    monkeypatch.setattr(vector_factory._LazyEmbeddings, "embed_documents", embed)
    monkeypatch.setattr(Vector, "delete", checked_delete)
    monkeypatch.setattr(Vector, "create", checked_create)
    result = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"], catch_exceptions=False)
    assert result.exit_code == 0
    assert not leases
    remaining = _remaining_points(local_qdrant)
    assert 2 not in remaining
    if failure == "delete":
        assert remaining == {1}
    elif failure == "parents":
        assert remaining == set()
    else:
        assert 1 not in remaining
        assert len(remaining) == (3 if with_children and not failure else 1)
    steps = ["1:delete", "1:parents"]
    if with_children:
        steps.append("1:children")
    stop = steps.index(f"1:{failure}") + 1 if failure else len(steps)
    assert calls == steps[:stop] + ["2:delete"]
    assert result.output.count("Error creating dataset index: OSError offline") == int(failure is not None)
    with sqlite_session_factory() as session:
        for dataset_id in ("1", "2"):
            dataset = session.get_one(Dataset, dataset_id)
            if failure and dataset_id == "1":
                expected = AbstractVectorFactory.gen_index_struct_dict(VectorType.MILVUS, "previous")
            else:
                expected = AbstractVectorFactory.gen_index_struct_dict(VectorType.QDRANT, "shared")
            assert dataset.index_struct_dict == expected
    if not with_children:
        assert len(batches) == 1
        assert len(batches[0]) == 1
        assert batches[0][0].page_content == "active"
    elif not failure:
        parents, children = batches
        assert len(parents) == 1
        parent = parents[0]
        assert isinstance(parent, VectorDocument)
        assert parent.metadata == {"doc_id": "parent", "doc_hash": "hash", "dataset_id": "1", "document_id": "active"}
        assert parent.children == children
        assert [child.page_content for child in children] == ["1", "2"]
        assert children[0].metadata == {
            "doc_id": "child-1",
            "doc_hash": "hash-1",
            "dataset_id": "1",
            "document_id": "active",
        }
