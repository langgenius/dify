"""Document detail adapters: the requests sent to KnowledgeFS, the replies read, and the stored files."""

import json
from base64 import b64encode
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256

import pytest
from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.contracts import (
    KnowledgeFSDocumentChunkKind,
    KnowledgeFSMultimodalModality,
    MultimodalAssetReference,
    StoredAsset,
    StoredFileReference,
)
from services.knowledge_fs.document_detail.errors import (
    DocumentAssetStorageUnavailableError,
    DocumentMultimodalAssetNotFoundError,
)
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from tests.helpers.unit.knowledge_fs_console import RecordingRemote, RecordingStorage
from tests.helpers.unit.knowledge_fs_space_access import space_grant
from tests.unit_tests.controllers.console.knowledge_fs.document_detail_cases import (
    CHUNK_MINIMAL,
    CHUNK_PAGE,
    CHUNK_REPLY,
    CHUNK_SNAKE,
    MANIFEST_BOTH_SPELLINGS,
    MANIFEST_MINIMAL,
    MANIFEST_REPLY,
    OUTLINE_BOTH_SPELLINGS,
    OUTLINE_MINIMAL,
    OUTLINE_REPLY,
    REVISION_PAGE,
    REVISION_PAGE_SNAKE,
)

DOCUMENT = "doc-1"
DOCUMENTS = "/knowledge-spaces/ks-1/documents/doc-1"

Read = Callable[[RemoteDocumentDetailGateway], object]


def _outline(gateway: RemoteDocumentDetailGateway) -> object:
    return gateway.get_outline(grant=space_grant(KnowledgeFSOperation.GET_DOCUMENT_OUTLINE), document_id=DOCUMENT)


def _manifest(gateway: RemoteDocumentDetailGateway) -> object:
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST)
    return gateway.get_multimodal_manifest(grant=grant, document_id=DOCUMENT)


def _revisions(gateway: RemoteDocumentDetailGateway) -> object:
    grant = space_grant(KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS)
    return gateway.list_revisions(grant=grant, document_id=DOCUMENT, cursor="c-1")


def _chunks(gateway: RemoteDocumentDetailGateway) -> object:
    grant = space_grant(KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS)
    return gateway.list_chunks(grant=grant, document_id=DOCUMENT, revision=3, cursor="c-2", query_text="refund policy")


def _chunk(gateway: RemoteDocumentDetailGateway) -> object:
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_CHUNK)
    return gateway.get_chunk(grant=grant, document_id=DOCUMENT, revision=3, chunk_id="chunk-1")


def _gateway(reply: JsonValue) -> tuple[RemoteDocumentDetailGateway, RecordingRemote]:
    remote = RecordingRemote(reply=reply)
    return RemoteDocumentDetailGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)), remote


@pytest.mark.parametrize(
    ("read", "reply", "operation", "path", "query"),
    [
        (_outline, OUTLINE_REPLY, "getDocumentOutline", f"{DOCUMENTS}/outline", []),
        (_manifest, MANIFEST_REPLY, "getDocumentMultimodalManifest", f"{DOCUMENTS}/multimodal", []),
        (_revisions, REVISION_PAGE, "listDocumentRevisions", f"{DOCUMENTS}/revisions", [["cursor", "c-1"]]),
        (
            _chunks,
            CHUNK_PAGE,
            "listDocumentChunks",
            f"{DOCUMENTS}/revisions/3/chunks",
            [["cursor", "c-2"], ["query", "refund policy"]],
        ),
        (_chunk, CHUNK_REPLY, "getDocumentChunk", f"{DOCUMENTS}/revisions/3/chunks/chunk-1", []),
    ],
)
def test_each_operation_is_one_get_under_the_document(
    read: Read, reply: JsonValue, operation: str, path: str, query: list[list[str]]
) -> None:
    gateway, remote = _gateway(reply)

    read(gateway)

    assert remote.requests == [
        {
            "operation_id": operation,
            "method": "GET",
            "path": path,
            "namespace_id": "ws-1",
            "knowledge_space_id": "ks-1",
            "capability_token": "capability-token",
            "trace_id": "trace-1",
            "payload": None,
            "query": query,
            "headers": [],
        }
    ]


def test_unset_and_empty_list_filters_are_left_out_of_the_query() -> None:
    gateway, remote = _gateway(CHUNK_PAGE)
    grant = space_grant(KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS)

    gateway.list_chunks(grant=grant, document_id=DOCUMENT, revision=1, cursor=None, query_text=None)
    gateway.list_chunks(grant=grant, document_id=DOCUMENT, revision=1, cursor="", query_text="")

    assert [request["query"] for request in remote.requests] == [[], []]


def test_an_outline_is_read_as_a_tree_of_sections() -> None:
    gateway, _ = _gateway(OUTLINE_REPLY)

    outline = gateway.get_outline(grant=space_grant(KnowledgeFSOperation.GET_DOCUMENT_OUTLINE), document_id=DOCUMENT)

    assert (outline.id, outline.version, outline.metadata) == ("outline-1", 4, {"pages": 3})
    assert outline.created_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert outline.updated_at == datetime(2026, 1, 2, 0, 0, 0, 500000, tzinfo=UTC)
    (root,) = outline.nodes
    (leaf,) = root.children
    assert (root.title, root.level, root.child_node_ids, root.summary, root.title_location) == (
        "Refunds",
        1,
        ("node-2",),
        None,
        None,
    )
    assert (leaf.title, leaf.section_path, leaf.start_page, leaf.end_page, leaf.toc_source) == (
        "Exceptions",
        ("Refunds", "Exceptions"),
        2,
        3,
        "heading",
    )
    assert leaf.metadata == {"source": "toc", "nested": {"a": [1, None]}}
    assert leaf.title_location == {"page": 2, "bbox": [0, 1.5, 2, 3]}
    assert leaf.children == ()


def test_optional_outline_fields_have_their_defaults() -> None:
    gateway, _ = _gateway(OUTLINE_MINIMAL)

    outline = gateway.get_outline(grant=space_grant(KnowledgeFSOperation.GET_DOCUMENT_OUTLINE), document_id=DOCUMENT)

    (node,) = outline.nodes
    assert outline.updated_at is None
    assert (node.children, node.child_node_ids, node.section_path, node.source_element_ids, node.source_node_ids) == (
        (),
        (),
        (),
        (),
        (),
    )
    assert (node.start_offset, node.end_offset, node.start_page, node.end_page) == (None, None, None, None)


def test_a_manifest_keeps_where_each_file_is_stored() -> None:
    gateway, _ = _gateway(MANIFEST_REPLY)
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST)

    manifest = gateway.get_multimodal_manifest(grant=grant, document_id=DOCUMENT)

    items = {item.id: item for item in manifest.items}
    figure = items["figure:1"]
    assert (manifest.document_asset_id, manifest.knowledge_space_id, manifest.version) == (DOCUMENT, "ks-1", 3)
    assert (figure.modality, figure.parse_element_id, figure.page_number) == (
        KnowledgeFSMultimodalModality.IMAGE,
        "parse-element-1",
        2,
    )
    assert isinstance(figure.asset_ref, MultimodalAssetReference)
    assert figure.asset_ref.object_key == "workspace-1/spaces/ks-1/documents/doc-1/assets/figure-1-full.png"
    assert figure.asset_ref.variants["thumbnail"] == StoredFileReference(
        object_key="workspace-1/spaces/ks-1/documents/doc-1/assets/figure-1-thumbnail.webp",
        content_type="image/webp",
        sha256="b" * 64,
    )
    assert figure.asset_ref.variants["keyless"] == StoredFileReference(
        object_key=None, content_type="image/png", sha256=None
    )
    assert items["code-1"].asset_ref is None
    assert items["code-1"].modality is KnowledgeFSMultimodalModality.CODE
    assert items["table/1"].modality is KnowledgeFSMultimodalModality.TABLE
    assert items["page 1"].modality is KnowledgeFSMultimodalModality.PAGE


def test_optional_manifest_fields_have_their_defaults() -> None:
    gateway, _ = _gateway(MANIFEST_MINIMAL)
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST)

    (item,) = gateway.get_multimodal_manifest(grant=grant, document_id=DOCUMENT).items

    assert (item.asset_ref, item.caption, item.title, item.ocr_text, item.text_preview) == (
        None,
        None,
        None,
        None,
        None,
    )
    assert (item.section_path, item.page_number, item.start_offset, item.end_offset) == ((), None, None, None)


def test_revision_pages_are_read_in_either_spelling() -> None:
    camel, _ = _gateway(REVISION_PAGE)
    snake, _ = _gateway(REVISION_PAGE_SNAKE)
    grant = space_grant(KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS)

    page = camel.list_revisions(grant=grant, document_id=DOCUMENT, cursor=None)
    last = snake.list_revisions(grant=grant, document_id=DOCUMENT, cursor=None)

    assert [(revision.revision, revision.state) for revision in page.data] == [
        (3, KnowledgeFSDocumentRevisionState.ACTIVE),
        (4, KnowledgeFSDocumentRevisionState.CANDIDATE),
        (1, KnowledgeFSDocumentRevisionState.FAILED),
    ]
    assert page.next_cursor == "next-1"
    assert (page.data[0].size_bytes, page.data[0].mime_type, page.data[0].document_asset_version) == (
        2048,
        "application/pdf",
        2,
    )
    (revision,) = last.data
    assert (revision.state, revision.activated_at, last.next_cursor) == (
        KnowledgeFSDocumentRevisionState.SUPERSEDED,
        None,
        None,
    )
    assert revision.created_at == datetime(2026, 1, 1, 8, tzinfo=timezone(timedelta(hours=8)))


def test_chunks_are_read_in_either_spelling_with_their_defaults() -> None:
    grant = space_grant(KnowledgeFSOperation.GET_DOCUMENT_CHUNK)
    full = _gateway(CHUNK_REPLY)[0].get_chunk(grant=grant, document_id=DOCUMENT, revision=3, chunk_id="c")
    snake = _gateway(CHUNK_SNAKE)[0].get_chunk(grant=grant, document_id=DOCUMENT, revision=3, chunk_id="c")
    minimal = _gateway(CHUNK_MINIMAL)[0].get_chunk(grant=grant, document_id=DOCUMENT, revision=3, chunk_id="c")

    assert (full.kind, full.parent_chunk_id, full.parse_element_ids, full.section_path, full.token_count) == (
        KnowledgeFSDocumentChunkKind.SECTION,
        "chunk-0",
        ("el-1", "el-2"),
        ("Refunds",),
        8,
    )
    assert full.user_metadata == {"lang": "en", "nested": {"a": [1, None]}}
    assert (snake.kind, snake.enabled, snake.ordinal, snake.text) == (KnowledgeFSDocumentChunkKind.TABLE, False, 7, "")
    assert (minimal.kind, minimal.parent_chunk_id, minimal.section_path, minimal.start_offset, minimal.end_offset) == (
        KnowledgeFSDocumentChunkKind.CHUNK,
        None,
        (),
        None,
        None,
    )


def test_when_a_reply_carries_both_spellings_the_snake_case_one_counts() -> None:
    outline = _gateway(OUTLINE_BOTH_SPELLINGS)[0].get_outline(
        grant=space_grant(KnowledgeFSOperation.GET_DOCUMENT_OUTLINE), document_id=DOCUMENT
    )
    manifest = _gateway(MANIFEST_BOTH_SPELLINGS)[0].get_multimodal_manifest(
        grant=space_grant(KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST), document_id=DOCUMENT
    )

    assert (outline.artifact_hash, outline.nodes[0].toc_source, outline.nodes[0].section_path) == (
        "snake",
        "snake",
        ("snake",),
    )
    (item,) = manifest.items
    assert manifest.document_asset_id == DOCUMENT
    assert item.parse_element_id == "snake"
    assert item.asset_ref is not None
    assert item.asset_ref.content_type == "image/png"
    assert item.asset_ref.object_key is not None
    assert item.asset_ref.object_key.endswith("figure-1-full.png")


def _changed(reply: JsonValue, **changes: JsonValue) -> JsonValue:
    assert isinstance(reply, dict)
    return {**reply, **changes}


@pytest.mark.parametrize(
    ("read", "reply"),
    [
        (_outline, None),
        (_outline, [OUTLINE_REPLY]),
        (_outline, _changed(OUTLINE_MINIMAL, version=0)),
        (_outline, _changed(OUTLINE_MINIMAL, metadata=None)),
        (_outline, _changed(OUTLINE_MINIMAL, nodes=[{"id": "n", "level": 0, "metadata": {}, "title": "T"}])),
        (_manifest, None),
        (_manifest, _changed(MANIFEST_MINIMAL, items=[{"id": "i", "modality": "audio", "parseElementId": "p"}])),
        (_manifest, _changed(MANIFEST_MINIMAL, items=[{"id": "i", "modality": "code", "parseElementId": ""}])),
        (_manifest, _changed(MANIFEST_MINIMAL, items=[{"id": "i", "modality": "code", "parseElementId": "p" * 513}])),
        (_revisions, {}),
        (_revisions, {"items": [{"revision": 1, "state": "draft"}]}),
        (_chunks, {"items": [_changed(CHUNK_REPLY, kind="audio")]}),
        (_chunks, {"items": [_changed(CHUNK_REPLY, ordinal=-1)]}),
        (_chunk, _changed(CHUNK_REPLY, documentRevision=0)),
        (_chunk, "chunk"),
    ],
)
def test_a_reply_that_does_not_match_the_operation_is_reported_as_invalid(read: Read, reply: JsonValue) -> None:
    gateway, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError, match="invalid document detail reply"):
        read(gateway)


KEY = "ws-1/spaces/ks-1/documents/doc-1/assets/figure.png"


@pytest.fixture
def storage() -> RecordingStorage:
    return RecordingStorage()


@pytest.fixture
def objects(storage: RecordingStorage) -> KnowledgeFSObjectStorageService:
    service = KnowledgeFSObjectStorageService(backend=storage)
    service.put_object(key=KEY, body=b"image", metadata={}, content_type="image/png")
    storage.reads.clear()
    return service


@pytest.fixture
def store(objects: KnowledgeFSObjectStorageService) -> ObjectStorageDocumentAssetStore:
    return ObjectStorageDocumentAssetStore(object_storage=objects)


def _sidecar(storage: RecordingStorage) -> str:
    (name,) = [name for name in storage.files if name.endswith(".json")]
    return name


@pytest.mark.parametrize(
    ("object_key", "held"),
    [
        (KEY, True),
        ("ws-1/spaces/ks-1/documents/doc-1/assets/", True),
        ("ws-1/spaces/ks-1/documents/doc-1/assets", False),
        ("ws-1/spaces/ks-1/documents/doc-2/assets/figure.png", False),
        ("ws-1/spaces/ks-2/documents/doc-1/assets/figure.png", False),
        ("ws-2/spaces/ks-1/documents/doc-1/assets/figure.png", False),
        ("ws-1/spaces/ks-1/documents/doc-1/source/figure.png", False),
        (f"x/{KEY}", False),
        ("", False),
    ],
)
def test_a_document_holds_only_the_files_under_its_own_assets(
    store: ObjectStorageDocumentAssetStore, storage: RecordingStorage, object_key: str, held: bool
) -> None:
    result = store.holds(workspace_id="ws-1", knowledge_space_id="ks-1", document_id="doc-1", object_key=object_key)

    assert result is held
    assert storage.reads == []


def test_a_stored_file_is_described_by_what_was_recorded_on_write(store: ObjectStorageDocumentAssetStore) -> None:
    assert store.describe(object_key=KEY) == StoredAsset(
        size_bytes=5, content_type="image/png", checksum=b64encode(sha256(b"image").digest()).decode()
    )
    assert store.describe(object_key=f"{KEY}.missing") is None


def test_a_malformed_key_or_a_damaged_record_makes_the_storage_unavailable(
    store: ObjectStorageDocumentAssetStore, storage: RecordingStorage
) -> None:
    with pytest.raises(DocumentAssetStorageUnavailableError):
        store.describe(object_key="ws-1//figure.png")

    storage.files[_sidecar(storage)] = b"not json"
    with pytest.raises(DocumentAssetStorageUnavailableError):
        store.describe(object_key=KEY)

    del storage.files[_sidecar(storage)]
    with pytest.raises(DocumentAssetStorageUnavailableError):
        store.describe(object_key=KEY)


def test_a_backend_failure_is_not_translated(store: ObjectStorageDocumentAssetStore, storage: RecordingStorage) -> None:
    storage.error = OSError("disk")

    with pytest.raises(OSError, match="disk"):
        store.describe(object_key=KEY)
    with pytest.raises(OSError, match="disk"):
        store.open(object_key=KEY, size_bytes=5)


def test_a_file_is_opened_as_a_stream_of_its_bytes(store: ObjectStorageDocumentAssetStore) -> None:
    assert b"".join(store.open(object_key=KEY, size_bytes=5)) == b"image"


def test_a_file_that_is_gone_changed_size_or_is_damaged_is_not_found(
    store: ObjectStorageDocumentAssetStore, storage: RecordingStorage
) -> None:
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        store.open(object_key=f"{KEY}.missing", size_bytes=5)
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        store.open(object_key=KEY, size_bytes=6)

    sidecar = _sidecar(storage)
    payload = json.loads(storage.files[sidecar])
    storage.files[sidecar] = json.dumps({**payload, "key": "another/key"}).encode()
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        store.open(object_key=KEY, size_bytes=5)


def test_a_malformed_key_makes_opening_unavailable(store: ObjectStorageDocumentAssetStore) -> None:
    with pytest.raises(DocumentAssetStorageUnavailableError):
        store.open(object_key="ws-1//figure.png", size_bytes=5)
