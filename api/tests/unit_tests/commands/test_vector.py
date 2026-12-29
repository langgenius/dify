"""CLI contracts for vector database migration."""

import json
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import FrameType

import pytest
from click.testing import CliRunner
from flask import Flask
from sqlalchemy import Engine, event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from commands import vector
from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.cached_embedding import CacheEmbedding
from core.rag.entities import ParentMode
from core.rag.index_processor.constant.index_type import IndexStructureType
from extensions.application_services.knowledge import build_vector_migration
from extensions.ext_database import db
from libs.helper import generate_text_hash
from models.base import TypeBase
from models.dataset import (
    ChildChunk,
    Dataset,
    DatasetCollectionBinding,
    DatasetProcessRule,
    Document,
    DocumentSegment,
    Embedding,
)
from models.enums import (
    CollectionBindingType,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    ProcessRuleMode,
    SegmentStatus,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters.vector_migration import prepare_index
from services.knowledge.indexing.vector_migration import MigrationIndex
from tests.helpers.unit.core.model_fixtures import make_model_instance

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


def test_migration_page_error_propagates(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Page failures must abort the command without reporting a successful migration."""
    with sqlite_session_factory.begin() as session:
        session.connection().exec_driver_sql("ALTER TABLE datasets RENAME TO unavailable_datasets")
    result = CliRunner().invoke(vector.vdb_migrate, ["--scope", "knowledge"])
    assert result.exit_code != 0
    assert isinstance(result.exception, OperationalError)
    assert "no such table" in str(result.exception)
    assert "Migration complete." not in result.output
    assert "Error creating dataset index:" not in result.output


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
    capsys: pytest.CaptureFixture[str],
    failure: str | None,
    doc_form: IndexStructureType,
    with_children: bool,
) -> None:
    """Observe pool leases at entry to real Qdrant initialization, deletes and writes."""
    from dify_vdb_qdrant.qdrant_vector import QdrantVector, QdrantVectorFactory
    from qdrant_client import QdrantClient

    _seed_points(local_qdrant, range(1, 3))
    model = make_model_instance(provider="test", model="embedding")
    with sqlite_session_factory.begin() as session:
        _seed_documents(session, doc_form=doc_form, with_children=with_children)
        if failure == "delete":
            missing = DatasetCollectionBinding(
                provider_name="test", model_name="other", type=CollectionBindingType.DATASET, collection_name="missing"
            )
            session.add(missing)
            session.get_one(Dataset, "1").collection_binding_id = missing.id
        for text in ("active", "1", "2"):
            row = Embedding(
                model_name=model.model_name, provider_name=model.provider, hash=generate_text_hash(text), embedding=b""
            )
            # The shared collection accepts only one-dimensional vectors.
            stage = "parents" if text == "active" else "children"
            row.set_embedding([1.0, 0.0] if stage == failure else [1.0])
            session.add(row)

    leases: set[ConnectionPoolEntry] = set()

    @event.listens_for(sqlite_engine, "checkout")
    def checkout(_connection: DBAPIConnection, record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
        leases.add(record)

    @event.listens_for(sqlite_engine, "checkin")
    def checkin(_connection: DBAPIConnection | None, record: ConnectionPoolEntry) -> None:
        leases.remove(record)

    embedded: list[str] = []

    @event.listens_for(sqlite_session_factory, "loaded_as_persistent")
    def track_embedding(_session: Session, row: TypeBase) -> None:
        if isinstance(row, Embedding):
            # Only the cache read may hold a connection while embedding a batch.
            assert len(leases) == 1
            embedded.append(row.hash)

    def prepare(ref: DatasetRef) -> MigrationIndex:
        return prepare_index(
            ref, session_factory=sqlite_session_factory, target=VectorType.QDRANT, embeddings=CacheEmbedding(model)
        )

    # Observe the real provider without replacing its methods or retaining frames that own the storage lock.
    boundaries = {QdrantVectorFactory.init_vector.__code__, QdrantVector.delete.__code__, QdrantVector.create.__code__}
    calls: list[tuple[str, int]] = []

    def observe(frame: FrameType, event_name: str, _arg: object) -> None:
        if event_name == "call" and frame.f_code in boundaries:
            calls.append((frame.f_code.co_name, len(leases)))

    migration = replace(build_vector_migration(), prepare=prepare)
    previous = sys.getprofile()
    try:
        sys.setprofile(observe)
        vector.migrate_knowledge_vector_database(migration=migration)
    finally:
        sys.setprofile(previous)
    writes = 0 if failure == "delete" else 1
    if with_children and failure not in ("delete", "parents"):
        writes += 1
    pair = [("init_vector", 0), ("delete", 0)]
    assert calls == pair + [("create", 0)] * writes + pair
    output = capsys.readouterr().out
    assert not leases
    assert output.count("Error creating dataset index:") == int(failure is not None)
    assert "Successfully migrated dataset 2." in output
    expected_texts = [] if failure == "delete" else ["active"]
    if with_children and failure not in ("delete", "parents"):
        expected_texts.extend(["1", "2"])
    assert embedded == [generate_text_hash(text) for text in expected_texts]
    if failure in ("parents", "children"):
        assert "Failed to created vector index for dataset 1." in output
    with sqlite_session_factory() as session:
        for dataset_id in ("1", "2"):
            dataset = session.get_one(Dataset, dataset_id)
            if failure and dataset_id == "1":
                expected = AbstractVectorFactory.gen_index_struct_dict(VectorType.MILVUS, "previous")
            else:
                expected = AbstractVectorFactory.gen_index_struct_dict(VectorType.QDRANT, "shared")
            assert dataset.index_struct_dict == expected

    with closing(QdrantClient(path=local_qdrant)) as client:
        points, _ = client.scroll("shared")
    if failure == "delete":
        assert "Failed to delete vector index missing for dataset 1." in output
        assert [point.id for point in points] == [1]
    elif failure == "parents":
        assert not points
    else:
        expected = [("parent", "active", "hash")]
        if with_children and not failure:
            expected.extend([("child-1", "1", "hash-1"), ("child-2", "2", "hash-2")])
        payloads = [point.payload for point in points]
        assert len(payloads) == len(expected)
        for doc_id, text, doc_hash in expected:
            assert {
                "group_id": "1",
                "page_content": text,
                "metadata": {"doc_id": doc_id, "doc_hash": doc_hash, "dataset_id": "1", "document_id": "active"},
            } in payloads
