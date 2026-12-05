"""Metadata operations persist through scoped, independently owned transactions."""

from datetime import datetime
from operator import itemgetter
from unittest.mock import create_autospec

import pytest
from pydantic import ValidationError
from sqlalchemy import event, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql import Select

from core.rag.index_processor.constant.built_in_field import BuiltInField
from fields.dataset_fields import MetadataValueType
from machinery.context import RequestContext
from models.dataset import Dataset, DatasetMetadataBinding, Document, build_built_in_field_values
from models.enums import DocumentCreatedFrom, IndexingStatus
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.metadata_repository import (
    SQLAlchemyMetadataRepository,
    lock_metadata_dataset,
    lock_metadata_document,
)
from services.errors.metadata import InvalidMetadataValueError, MetadataResourceNotFoundError
from services.knowledge.dataset_access import AccessibleDataset, DatasetAccess
from services.knowledge.entities.knowledge_entities import (
    DocumentMetadataOperation,
    MetadataArgs,
    MetadataDetail,
    MetadataOperationData,
)
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.metadata.application import MetadataService
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document

REF = DatasetRef("tenant-1", "dataset-1")
CONTEXT = RequestContext("request", None, "actor", REF.tenant_id)
DOCUMENT_ID = "11111111-1111-1111-1111-111111111111"
FOREIGN_ID = "22222222-2222-2222-2222-222222222222"


class _StatementRecordingSession:
    def __init__(self) -> None:
        self.statements: list[Select[tuple[object]]] = []

    def scalar(self, statement: Select[tuple[object]]) -> None:
        self.statements.append(statement)


def test_metadata_owner_lock_queries_refresh_for_update() -> None:
    recorder = _StatementRecordingSession()
    session = create_autospec(Session, instance=True, spec_set=True)
    session.scalar.side_effect = recorder.scalar

    lock_metadata_dataset(session, REF)
    lock_metadata_document(session, REF, DOCUMENT_ID)

    dataset_query, document_query = recorder.statements
    assert dataset_query._for_update_arg is not None
    assert document_query._for_update_arg is not None
    assert dataset_query.get_execution_options()["populate_existing"] is True
    assert document_query.get_execution_options()["populate_existing"] is True


@pytest.fixture
def metadata_service(sqlite_session_factory: sessionmaker[Session]) -> MetadataService:
    with sqlite_session_factory.begin() as session:
        account = make_account(account_id="actor", name="User", email="metadata@example.com")
        session.add(account)
        for ref, document_id in [(REF, DOCUMENT_ID), (DatasetRef("tenant-2", "dataset-2"), FOREIGN_ID)]:
            session.add(
                make_dataset(dataset_id=ref.dataset_id, tenant_id=ref.tenant_id, name="Dataset", created_by="actor")
            )
            document = make_document(
                document_id=document_id,
                tenant_id=ref.tenant_id,
                dataset_id=ref.dataset_id,
                batch="batch",
                created_from=DocumentCreatedFrom.API,
                created_by="actor",
                created_at=datetime(2026, 1, 1),
                updated_at=datetime(2026, 1, 2),
            )
            document.enabled = True
            document.archived = False
            document.indexing_status = IndexingStatus.COMPLETED
            session.add(document)
    access = create_autospec(DatasetAccess, instance=True)
    access.require_accessible.side_effect = lambda context, dataset_id: AccessibleDataset(
        dataset_id, context.active_workspace_id
    )
    return MetadataService(
        store=SQLAlchemyMetadataRepository(session_factory=sqlite_session_factory),
        dataset_access=access,
    )


def test_create_commits_through_owned_session(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    result = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    fields = metadata_service.list_dataset_metadata(CONTEXT, REF.dataset_id)
    assert fields["doc_metadata"] == [{"id": result.id, "type": "string", "name": "author", "count": 0}]
    with sqlite_session_factory() as session:
        assert session.scalar(select(DatasetMetadataBinding)) is None


@pytest.mark.parametrize("invalid", ["", "two words", "Upper", "_first", "1first"])
def test_create_and_rename_enforce_console_field_names(metadata_service: MetadataService, invalid: str) -> None:
    args = MetadataArgs(type="string", name="field_2")
    field = metadata_service.create_dataset_metadata(CONTEXT, REF.dataset_id, args)
    with pytest.raises(ValueError, match="Metadata names must start"):
        metadata_service.create_dataset_metadata(CONTEXT, REF.dataset_id, args.model_copy(update={"name": invalid}))
    with pytest.raises(ValueError, match="Metadata names must start"):
        metadata_service.rename_dataset_metadata(CONTEXT, REF.dataset_id, field.id, name=invalid)
    assert [row["name"] for row in metadata_service.list_dataset_metadata(CONTEXT, REF.dataset_id)["doc_metadata"]] == [
        "field_2"
    ]


@pytest.mark.parametrize("name", ["x" * 256, "document_name", "uploader", "upload_date", "last_update_date", "source"])
def test_invalid_name_is_rejected(metadata_service: MetadataService, name: str) -> None:
    args = MetadataArgs(type="string", name="valid").model_copy(update={"name": name})
    with pytest.raises(
        ValueError,
        match=(
            "(?:Metadata name already exists in Built\\-in fields\\.|Metadata name cannot exceed 255 characters\\.)"
        ),
    ):
        metadata_service.create_dataset_metadata(CONTEXT, REF.dataset_id, args)
    assert metadata_service.list_dataset_metadata(CONTEXT, REF.dataset_id)["doc_metadata"] == []


def test_duplicate_name_is_rejected(metadata_service: MetadataService) -> None:
    metadata_service.create_dataset_metadata(CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author"))
    with pytest.raises(ValueError, match="already exists"):
        metadata_service.create_dataset_metadata(CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author"))


def _operation(
    document_id: str,
    metadata_id: str,
    *,
    value: str | int | float | None = "Alice",
    partial: bool = False,
    bypass_input_validation: bool = False,
) -> MetadataOperationData:
    detail = (
        MetadataDetail.model_construct(id=metadata_id, name="spoofed", value=value)
        if bypass_input_validation
        else MetadataDetail(id=metadata_id, name="spoofed", value=value)
    )
    return MetadataOperationData(
        operation_data=[
            DocumentMetadataOperation(
                document_id=document_id,
                metadata_list=[detail],
                partial_update=partial,
            )
        ]
    )


@pytest.mark.parametrize("partial", [True, False])
def test_update_uses_canonical_names_and_preserves_partial_values(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session], partial: bool
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    with sqlite_session_factory.begin() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        document.doc_metadata = {"existing": "kept"}
    metadata_service.update_dataset_documents_metadata(
        CONTEXT, REF.dataset_id, _operation(DOCUMENT_ID, field.id, partial=partial)
    )
    metadata_service.update_dataset_documents_metadata(
        CONTEXT, REF.dataset_id, _operation(DOCUMENT_ID, field.id, partial=partial)
    )
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        assert document.doc_metadata == ({"existing": "kept", "author": "Alice"} if partial else {"author": "Alice"})
        assert len(session.scalars(select(DatasetMetadataBinding)).all()) == 1


@pytest.mark.parametrize(
    ("field_type", "value"),
    [
        ("string", ""),
        ("string", "NaN is still ordinary text"),
        ("number", 0),
        ("number", -1.25),
        ("time", 0),
        ("time", 1792137600.5),
        ("string", None),
        ("number", None),
        ("time", None),
    ],
)
def test_update_accepts_values_matching_the_persisted_field_type(
    metadata_service: MetadataService,
    sqlite_session_factory: sessionmaker[Session],
    field_type: MetadataValueType,
    value: str | int | float | None,
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type=field_type, name=f"field_{field_type}")
    )

    metadata_service.update_dataset_documents_metadata(
        CONTEXT, REF.dataset_id, _operation(DOCUMENT_ID, field.id, value=value)
    )

    with sqlite_session_factory() as session:
        document = session.get_one(Document, DOCUMENT_ID)
        assert document.doc_metadata == {f"field_{field_type}": value}


@pytest.mark.parametrize(
    ("field_type", "value", "bypass_input_validation"),
    [
        ("string", 1, False),
        ("number", "1", False),
        ("number", "not-a-number", False),
        ("number", float("nan"), False),
        ("number", float("inf"), False),
        ("number", float("-inf"), False),
        ("number", True, True),
        ("time", "1792137600", False),
        ("time", False, True),
    ],
)
def test_update_rejects_values_that_do_not_match_the_persisted_field_type(
    metadata_service: MetadataService,
    sqlite_session_factory: sessionmaker[Session],
    field_type: MetadataValueType,
    value: str | int | float,
    bypass_input_validation: bool,
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type=field_type, name=f"field_{field_type}")
    )

    with pytest.raises(InvalidMetadataValueError, match=f"requires a {field_type} value or null"):
        metadata_service.update_dataset_documents_metadata(
            CONTEXT,
            REF.dataset_id,
            _operation(
                DOCUMENT_ID,
                field.id,
                value=value,
                bypass_input_validation=bypass_input_validation,
            ),
        )

    with sqlite_session_factory() as session:
        document = session.get_one(Document, DOCUMENT_ID)
        assert document.doc_metadata is None
        assert session.scalar(select(DatasetMetadataBinding)) is None


def test_metadata_detail_rejects_boolean_before_it_can_be_coerced_to_an_integer() -> None:
    with pytest.raises(ValidationError):
        MetadataDetail(id="11111111-1111-1111-1111-111111111111", name="field", value=True)


def test_invalid_later_operation_is_rejected_before_any_batch_write(
    metadata_service: MetadataService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    string_field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    number_field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="number", name="rating")
    )
    args = _operation(DOCUMENT_ID, string_field.id, value="Alice")
    args.operation_data.extend(_operation(DOCUMENT_ID, number_field.id, value="not-a-number").operation_data)
    engine = sqlite_session_factory.kw["bind"]
    assert isinstance(engine, Engine)
    writes: list[str] = []

    def record_writes(
        _connection: Connection,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", record_writes)
    try:
        with pytest.raises(InvalidMetadataValueError, match="requires a number value or null"):
            metadata_service.update_dataset_documents_metadata(CONTEXT, REF.dataset_id, args)
    finally:
        event.remove(engine, "before_cursor_execute", record_writes)

    assert writes == []
    with sqlite_session_factory() as session:
        document = session.get_one(Document, DOCUMENT_ID)
        assert document.doc_metadata is None
        assert session.scalar(select(DatasetMetadataBinding)) is None


@pytest.mark.parametrize("foreign", ["dataset", "document", "metadata"])
def test_owner_chain_is_validated_before_any_batch_write(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session], foreign: str
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    other = metadata_service.create_dataset_metadata(
        CONTEXT._replace(active_workspace_id="tenant-2"), "dataset-2", MetadataArgs(type="string", name="foreign")
    )
    args = _operation(DOCUMENT_ID, field.id)
    args.operation_data.extend(
        _operation(
            FOREIGN_ID if foreign == "document" else DOCUMENT_ID, other.id if foreign == "metadata" else field.id
        ).operation_data
    )
    ref = DatasetRef("tenant-2", REF.dataset_id) if foreign == "dataset" else REF
    with pytest.raises(MetadataResourceNotFoundError):
        metadata_service.update_dataset_documents_metadata(
            CONTEXT._replace(active_workspace_id=ref.tenant_id), ref.dataset_id, args
        )
    with sqlite_session_factory() as session:
        assert all(document.doc_metadata is None for document in session.scalars(select(Document)))
        assert not session.scalars(select(DatasetMetadataBinding)).all()


def test_rename_delete_and_counts_share_scoped_bindings(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    metadata_service.update_dataset_documents_metadata(CONTEXT, REF.dataset_id, _operation(DOCUMENT_ID, field.id))
    renamed = metadata_service.rename_dataset_metadata(CONTEXT, REF.dataset_id, field.id, name="writer")
    assert renamed.name == "writer"
    assert metadata_service.list_dataset_metadata(CONTEXT, REF.dataset_id)["doc_metadata"] == [
        {"id": field.id, "name": "writer", "type": "string", "count": 1}
    ]
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        assert document.doc_metadata == {"writer": "Alice"}
    metadata_service.delete_dataset_metadata(CONTEXT, REF.dataset_id, field.id)
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        assert document.doc_metadata == {}
        assert not session.scalars(select(DatasetMetadataBinding)).all()


def test_builtin_fields_use_owned_document_uploader(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="enable")
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        foreign = session.get(Document, FOREIGN_ID)
        assert document is not None
        assert foreign is not None
        assert document.doc_metadata is not None
        assert document.doc_metadata["uploader"] == "User"
        assert foreign.doc_metadata is None
    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="disable")
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        assert document.doc_metadata == {}


def test_builtin_fields_batch_uploader_lookup_and_skip_unchanged_documents(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    ref = DatasetRef("tenant-1", "batch-metadata-dataset")
    actor_id = "batch-metadata-actor"
    with sqlite_session_factory.begin() as session:
        session.add(make_account(account_id=actor_id, name="User", email="batch-metadata@example.com"))
        session.add(
            make_dataset(
                dataset_id=ref.dataset_id,
                tenant_id=ref.tenant_id,
                name="Batch metadata dataset",
                created_by=actor_id,
                built_in_field_enabled=True,
            )
        )
        for position in range(1, 4):
            document = make_document(
                document_id=f"77777777-7777-7777-7777-77777777777{position}",
                tenant_id=ref.tenant_id,
                dataset_id=ref.dataset_id,
                position=position,
                batch="batch",
                created_from=DocumentCreatedFrom.API,
                created_by=actor_id,
                created_at=datetime(2026, 1, position),
                updated_at=datetime(2026, 2, position),
            )
            document.doc_metadata = build_built_in_field_values(
                document_name=document.name,
                uploader="User",
                upload_date=document.upload_date,
                last_update_date=document.last_update_date,
                data_source_type=document.data_source_type,
            )
            session.add(document)

    engine = sqlite_session_factory.kw["bind"]
    assert isinstance(engine, Engine)
    statements: list[str] = []

    def record_statement(
        _connection: Connection,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", record_statement)
    try:
        SQLAlchemyMetadataRepository(session_factory=sqlite_session_factory).set_built_in(ref, enabled=True)
    finally:
        event.remove(engine, "before_cursor_execute", record_statement)

    assert len([statement for statement in statements if "select" in statement and "from accounts" in statement]) == 1
    assert not [statement for statement in statements if statement.lstrip().startswith("update documents")]


def test_builtin_fields_reconcile_every_owned_document_and_restore_metadata_filtering(
    metadata_service: MetadataService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document_states = {
        "33333333-3333-3333-3333-333333333333": (False, False, IndexingStatus.COMPLETED),
        "44444444-4444-4444-4444-444444444444": (True, True, IndexingStatus.COMPLETED),
        "55555555-5555-5555-5555-555555555555": (True, False, IndexingStatus.WAITING),
        "66666666-6666-6666-6666-666666666666": (True, False, IndexingStatus.ERROR),
    }
    with sqlite_session_factory.begin() as session:
        for position, (document_id, (enabled, archived, status)) in enumerate(document_states.items(), start=2):
            document = make_document(
                document_id=document_id,
                tenant_id=REF.tenant_id,
                dataset_id=REF.dataset_id,
                position=position,
                name=f"Document {position}",
                batch="batch",
                created_from=DocumentCreatedFrom.API,
                created_by="actor",
                created_at=datetime(2026, 1, position),
                updated_at=datetime(2026, 2, position),
                doc_metadata={
                    "custom": document_id,
                    BuiltInField.document_name: "stale name",
                    BuiltInField.source: "stale source",
                },
            )
            document.enabled = enabled
            document.archived = archived
            document.indexing_status = status
            session.add(document)
        foreign = session.get_one(Document, FOREIGN_ID)
        foreign.doc_metadata = {"foreign": "kept", BuiltInField.document_name: "foreign name"}

    # Repeating the current disabled state must repair fields left by older
    # partial synchronization, including documents outside retrieval eligibility.
    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="disable")
    last_updates: dict[str, datetime] = {}
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, REF.dataset_id)
        assert dataset.built_in_field_enabled is False
        for document_id in document_states:
            document = session.get_one(Document, document_id)
            assert document.doc_metadata == {"custom": document_id}
            last_updates[document_id] = document.updated_at
        foreign = session.get_one(Document, FOREIGN_ID)
        assert foreign.doc_metadata == {"foreign": "kept", BuiltInField.document_name: "foreign name"}

    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="enable")
    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, REF.dataset_id)
        assert dataset.built_in_field_enabled is True
        for document_id in document_states:
            document = session.get_one(Document, document_id)
            assert document.doc_metadata == {
                "custom": document_id,
                **build_built_in_field_values(
                    document_name=document.name,
                    uploader="User",
                    upload_date=document.created_at,
                    last_update_date=last_updates[document_id],
                    data_source_type=document.data_source_type,
                ),
            }

    document_repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    source_filter = MetadataFilteringCondition.model_validate(
        {"conditions": [{"name": BuiltInField.source, "comparison_operator": "is", "value": "file_upload"}]}
    )
    assert document_repository.get_hit_testing_document_filter(
        REF,
        source_filter.model_dump(),
    ) == [DOCUMENT_ID]

    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="disable")
    assert (
        document_repository.get_hit_testing_document_filter(
            REF,
            source_filter.model_dump(),
        )
        == []
    )

    metadata_service.apply_dataset_built_in_field_action(CONTEXT, REF.dataset_id, action="enable")
    assert document_repository.get_hit_testing_document_filter(
        REF,
        source_filter.model_dump(),
    ) == [DOCUMENT_ID]


def test_commit_failure_rolls_back_document_and_bindings(
    metadata_service: MetadataService, sqlite_session_factory: sessionmaker[Session]
) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )

    def fail(_session: Session) -> None:
        raise RuntimeError("commit failed")

    event.listen(sqlite_session_factory.class_, "before_commit", fail)
    try:
        with pytest.raises(RuntimeError, match="commit failed"):
            metadata_service.update_dataset_documents_metadata(
                CONTEXT, REF.dataset_id, _operation(DOCUMENT_ID, field.id)
            )
    finally:
        event.remove(sqlite_session_factory.class_, "before_commit", fail)
    with sqlite_session_factory() as session:
        document = session.get(Document, DOCUMENT_ID)
        assert document is not None
        assert document.doc_metadata is None
        assert not session.scalars(select(DatasetMetadataBinding)).all()


def test_rename_to_same_name_succeeds(metadata_service: MetadataService) -> None:
    field = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    result = metadata_service.rename_dataset_metadata(CONTEXT, REF.dataset_id, field.id, name="author")
    assert result.name == "author"


def test_rename_to_existing_name_fails(metadata_service: MetadataService) -> None:
    field1 = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="author")
    )
    field2 = metadata_service.create_dataset_metadata(
        CONTEXT, REF.dataset_id, MetadataArgs(type="string", name="writer")
    )
    with pytest.raises(ValueError, match="already exists"):
        metadata_service.rename_dataset_metadata(CONTEXT, REF.dataset_id, field2.id, name="author")
    fields = metadata_service.list_dataset_metadata(CONTEXT, REF.dataset_id)
    assert sorted(fields["doc_metadata"], key=itemgetter("name")) == [
        {"id": field1.id, "type": "string", "name": "author", "count": 0},
        {"id": field2.id, "type": "string", "name": "writer", "count": 0},
    ]
