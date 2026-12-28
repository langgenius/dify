"""Document detail use cases: which operation each asks for, and how a stored file is served."""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import pytest

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from machinery.context import RequestContext
from services.knowledge_fs.document_detail.application import MULTIMODAL_ASSET_MAX_BYTES, DocumentDetailService
from services.knowledge_fs.document_detail.contracts import (
    DocumentChunk,
    DocumentChunkPage,
    DocumentOutline,
    DocumentRevision,
    DocumentRevisionPage,
    KnowledgeFSDocumentChunkKind,
    KnowledgeFSMultimodalModality,
    MultimodalAsset,
    MultimodalAssetReference,
    MultimodalItem,
    MultimodalManifest,
    StoredAsset,
    StoredFileReference,
)
from services.knowledge_fs.document_detail.errors import (
    DocumentAssetStorageUnavailableError,
    DocumentMultimodalAssetNotFoundError,
    DocumentMultimodalAssetTooLargeError,
    DocumentMultimodalManifestNotFoundError,
)
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceGrant
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "space-1"
DOCUMENT = "doc-1"
CREATED = datetime(2026, 11, 1, tzinfo=UTC)
FULL = StoredFileReference(object_key="key/full.png", content_type=" Image/PNG ", sha256="sha-full")
THUMBNAIL = StoredFileReference(object_key="key/thumb.webp", content_type=None, sha256=None)
KEYLESS = StoredFileReference(object_key="", content_type="image/png", sha256=None)

OUTLINE = DocumentOutline(
    id="outline-1",
    knowledge_space_id="ks-1",
    document_asset_id="asset-1",
    parse_artifact_id="parse-1",
    artifact_hash="hash",
    outline_version="v1",
    version=1,
    metadata={},
    nodes=(),
    created_at=CREATED,
    updated_at=None,
)
REVISIONS = DocumentRevisionPage(
    data=(
        DocumentRevision(
            document_id=DOCUMENT,
            knowledge_space_id="ks-1",
            revision=3,
            state=KnowledgeFSDocumentRevisionState.ACTIVE,
            document_asset_id="asset-1",
            document_asset_version=1,
            content_hash="hash",
            mime_type="application/pdf",
            size_bytes=10,
            created_at=CREATED,
            activated_at=None,
        ),
    ),
    next_cursor="next-1",
)
CHUNK = DocumentChunk(
    id="chunk-1",
    knowledge_space_id="ks-1",
    document_id=DOCUMENT,
    document_revision=3,
    kind=KnowledgeFSDocumentChunkKind.CHUNK,
    ordinal=0,
    text="Refunds within 30 days.",
    token_count=5,
    enabled=True,
    parse_element_ids=(),
    section_path=(),
    user_metadata={},
    created_at=CREATED,
    parent_chunk_id=None,
    start_offset=None,
    end_offset=None,
)
CHUNKS = DocumentChunkPage(data=(CHUNK,), next_cursor=None)


def _item(item_id: str, asset_ref: MultimodalAssetReference | None) -> MultimodalItem:
    return MultimodalItem(
        id=item_id,
        modality=KnowledgeFSMultimodalModality.IMAGE,
        parse_element_id="element-1",
        section_path=(),
        asset_ref=asset_ref,
        caption=None,
        title=None,
        ocr_text=None,
        text_preview=None,
        page_number=None,
        start_offset=None,
        end_offset=None,
    )


FIGURE = _item(
    "figure:1",
    MultimodalAssetReference(
        object_key=FULL.object_key,
        content_type=FULL.content_type,
        sha256=FULL.sha256,
        variants={"thumbnail": THUMBNAIL, "keyless": KEYLESS},
    ),
)
TEXT_ONLY = _item("code-1", None)
MANIFEST = MultimodalManifest(
    id="manifest-1",
    knowledge_space_id="ks-1",
    document_asset_id=DOCUMENT,
    artifact_hash="hash",
    manifest_version="v1",
    version=1,
    items=(TEXT_ONLY, FIGURE),
    created_at=CREATED,
    updated_at=None,
)


@dataclass
class RecordingGateway:
    """Answers each Document detail operation with its prepared record and records the call."""

    manifest: MultimodalManifest = MANIFEST
    calls: list[tuple[KnowledgeFSOperation, dict[str, object]]] = field(default_factory=list)

    def get_outline(self, *, grant: SpaceGrant, document_id: str) -> DocumentOutline:
        self.calls.append((grant.operation, {"document_id": document_id}))
        return OUTLINE

    def get_multimodal_manifest(self, *, grant: SpaceGrant, document_id: str) -> MultimodalManifest:
        self.calls.append((grant.operation, {"document_id": document_id}))
        return self.manifest

    def list_revisions(self, *, grant: SpaceGrant, document_id: str, cursor: str | None) -> DocumentRevisionPage:
        self.calls.append((grant.operation, {"document_id": document_id, "cursor": cursor}))
        return REVISIONS

    def list_chunks(
        self, *, grant: SpaceGrant, document_id: str, revision: int, cursor: str | None, query_text: str | None
    ) -> DocumentChunkPage:
        self.calls.append(
            (
                grant.operation,
                {"document_id": document_id, "revision": revision, "cursor": cursor, "query_text": query_text},
            )
        )
        return CHUNKS

    def get_chunk(self, *, grant: SpaceGrant, document_id: str, revision: int, chunk_id: str) -> DocumentChunk:
        self.calls.append((grant.operation, {"document_id": document_id, "revision": revision, "chunk_id": chunk_id}))
        return CHUNK


@dataclass
class RecordingAssetStore:
    """A store holding the files in ``stored``; ``foreign`` keys lie outside the document's place."""

    stored: dict[str, StoredAsset] = field(default_factory=dict)
    foreign: frozenset[str] = frozenset()
    describe_error: Exception | None = None
    open_error: Exception | None = None
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    def holds(self, *, workspace_id: str, knowledge_space_id: str, document_id: str, object_key: str) -> bool:
        self.calls.append(
            (
                "holds",
                {
                    "workspace_id": workspace_id,
                    "knowledge_space_id": knowledge_space_id,
                    "document_id": document_id,
                    "object_key": object_key,
                },
            )
        )
        return object_key not in self.foreign

    def describe(self, *, object_key: str) -> StoredAsset | None:
        self.calls.append(("describe", {"object_key": object_key}))
        if self.describe_error is not None:
            raise self.describe_error
        return self.stored.get(object_key)

    def open(self, *, object_key: str, size_bytes: int) -> Iterator[bytes]:
        self.calls.append(("open", {"object_key": object_key, "size_bytes": size_bytes}))
        if self.open_error is not None:
            raise self.open_error
        return iter((b"im", b"age"))


@dataclass
class Detail:
    service: DocumentDetailService
    access: RecordingSpaceAccess
    gateway: RecordingGateway
    assets: RecordingAssetStore

    def open(self, item_id: str = "figure:1", variant: str | None = None) -> MultimodalAsset:
        return self.service.open_multimodal_asset(
            context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT, item_id=item_id, variant=variant
        )

    def asked(self) -> list[tuple[object, object]]:
        return [(entry["operation"], entry["resource_id"]) for entry in self.access.asked]


@pytest.fixture
def detail() -> Detail:
    access, gateway = RecordingSpaceAccess(), RecordingGateway()
    assets = RecordingAssetStore(
        stored={
            "key/full.png": StoredAsset(size_bytes=5, content_type="image/gif", checksum="stored-full"),
            "key/thumb.webp": StoredAsset(size_bytes=3, content_type="Image/WebP", checksum="stored-thumb"),
        }
    )
    service = DocumentDetailService(space_access=access, gateway=gateway, assets=assets)
    return Detail(service=service, access=access, gateway=gateway, assets=assets)


def test_each_read_asks_for_its_operation_on_the_document_and_returns_the_gateway_record(detail: Detail) -> None:
    service = detail.service

    assert service.get_outline(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT) is OUTLINE
    assert service.get_multimodal_manifest(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT) is MANIFEST
    assert (
        service.list_revisions(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT, cursor="c-1") is REVISIONS
    )
    assert (
        service.list_chunks(
            context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT, revision=3, cursor="c-2", query_text="refund"
        )
        is CHUNKS
    )
    assert (
        service.get_chunk(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT, revision=3, chunk_id="chunk-1")
        is CHUNK
    )

    assert detail.asked() == [
        (KnowledgeFSOperation.GET_DOCUMENT_OUTLINE, DOCUMENT),
        (KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST, DOCUMENT),
        (KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS, DOCUMENT),
        (KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS, DOCUMENT),
        (KnowledgeFSOperation.GET_DOCUMENT_CHUNK, DOCUMENT),
    ]
    assert detail.access.asked[0] == {
        "workspace_id": "ws-1",
        "account_id": "account-1",
        "control_space_id": SPACE,
        "operation": KnowledgeFSOperation.GET_DOCUMENT_OUTLINE,
        "resource_id": DOCUMENT,
    }
    assert detail.gateway.calls == [
        (KnowledgeFSOperation.GET_DOCUMENT_OUTLINE, {"document_id": DOCUMENT}),
        (KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST, {"document_id": DOCUMENT}),
        (KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS, {"document_id": DOCUMENT, "cursor": "c-1"}),
        (
            KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS,
            {"document_id": DOCUMENT, "revision": 3, "cursor": "c-2", "query_text": "refund"},
        ),
        (KnowledgeFSOperation.GET_DOCUMENT_CHUNK, {"document_id": DOCUMENT, "revision": 3, "chunk_id": "chunk-1"}),
    ]


def test_a_refused_operation_reaches_neither_the_gateway_nor_the_storage(detail: Detail) -> None:
    detail.access.refusal = KnowledgeFSAccessDeniedError("no")

    with pytest.raises(KnowledgeFSAccessDeniedError):
        detail.service.get_outline(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT)
    with pytest.raises(KnowledgeFSAccessDeniedError):
        detail.open()

    assert detail.gateway.calls == []
    assert detail.assets.calls == []


def test_the_manifest_of_another_document_is_not_found(detail: Detail) -> None:
    detail.gateway.manifest = replace(MANIFEST, document_asset_id="doc-2")

    with pytest.raises(DocumentMultimodalManifestNotFoundError):
        detail.service.get_multimodal_manifest(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT)
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open()

    assert detail.assets.calls == []


def test_a_manifest_naming_another_knowledge_base_than_the_authorized_one_is_not_found(detail: Detail) -> None:
    detail.gateway.manifest = replace(MANIFEST, knowledge_space_id="ks-9")

    with pytest.raises(DocumentMultimodalManifestNotFoundError):
        detail.service.get_multimodal_manifest(context=CONTEXT, control_space_id=SPACE, document_id=DOCUMENT)
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open()

    assert detail.assets.calls == []


def test_an_asset_is_opened_after_the_manifest_is_authorized_again(detail: Detail) -> None:
    asset = detail.open()

    assert isinstance(asset.body, Iterator)
    assert b"".join(asset.body) == b"image"
    # What KnowledgeFS recorded wins over what the storage recorded; the type is trimmed and lowercased.
    assert (asset.content_type, asset.size_bytes, asset.checksum) == ("image/png", 5, "sha-full")
    assert detail.asked() == [(KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST, DOCUMENT)]
    assert detail.assets.calls == [
        # The place is the authorized knowledge base, which the manifest must name, in the caller's workspace.
        (
            "holds",
            {
                "workspace_id": "ws-1",
                "knowledge_space_id": "ks-1",
                "document_id": DOCUMENT,
                "object_key": "key/full.png",
            },
        ),
        ("describe", {"object_key": "key/full.png"}),
        ("open", {"object_key": "key/full.png", "size_bytes": 5}),
    ]


def test_a_variant_falls_back_to_what_the_storage_recorded(detail: Detail) -> None:
    asset = detail.open(variant="thumbnail")

    assert (asset.content_type, asset.size_bytes, asset.checksum) == ("image/webp", 3, "stored-thumb")
    assert detail.assets.calls[-1] == ("open", {"object_key": "key/thumb.webp", "size_bytes": 3})


def test_a_file_without_any_recorded_type_has_an_empty_one(detail: Detail) -> None:
    detail.assets.stored["key/thumb.webp"] = StoredAsset(size_bytes=3, content_type=None, checksum="c")

    assert detail.open(variant="thumbnail").content_type == ""


@pytest.mark.parametrize(
    ("item_id", "variant"),
    [("figure:2", None), ("code-1", None), ("code-1", "thumbnail"), ("figure:1", "large"), ("figure:1", "keyless")],
)
def test_an_item_or_file_the_manifest_does_not_list_is_not_found_without_reading_storage(
    detail: Detail, item_id: str, variant: str | None
) -> None:
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open(item_id, variant)

    assert detail.assets.calls == []


def test_a_file_outside_the_documents_place_is_not_found_without_reading_it(detail: Detail) -> None:
    detail.assets.foreign = frozenset({"key/full.png"})

    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open()

    assert [name for name, _ in detail.assets.calls] == ["holds"]


def test_a_file_the_storage_does_not_have_is_not_found(detail: Detail) -> None:
    detail.assets.stored.clear()

    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open()

    assert [name for name, _ in detail.assets.calls] == ["holds", "describe"]


def test_a_file_over_the_limit_is_refused_before_it_is_opened(detail: Detail) -> None:
    detail.assets.stored["key/full.png"] = StoredAsset(
        size_bytes=MULTIMODAL_ASSET_MAX_BYTES + 1, content_type="image/png", checksum="c"
    )
    with pytest.raises(DocumentMultimodalAssetTooLargeError):
        detail.open()
    assert [name for name, _ in detail.assets.calls] == ["holds", "describe"]

    detail.assets.stored["key/full.png"] = StoredAsset(
        size_bytes=MULTIMODAL_ASSET_MAX_BYTES, content_type="image/png", checksum="c"
    )
    assert detail.open().size_bytes == MULTIMODAL_ASSET_MAX_BYTES


def test_storage_failures_pass_through(detail: Detail) -> None:
    detail.assets.describe_error = DocumentAssetStorageUnavailableError("down")
    with pytest.raises(DocumentAssetStorageUnavailableError):
        detail.open()

    detail.assets.describe_error = None
    detail.assets.open_error = DocumentMultimodalAssetNotFoundError("gone")
    with pytest.raises(DocumentMultimodalAssetNotFoundError):
        detail.open()


def test_an_item_names_its_file_or_a_rendition_only_when_it_has_a_key() -> None:
    assert FIGURE.stored_file(None) == FIGURE.asset_ref
    assert FIGURE.stored_file("thumbnail") == THUMBNAIL
    assert FIGURE.stored_file("keyless") is None
    assert FIGURE.stored_file("large") is None
    assert TEXT_ONLY.stored_file(None) is None
    assert TEXT_ONLY.stored_file("thumbnail") is None
    keyless_main = _item("x", MultimodalAssetReference(object_key=None, content_type=None, sha256=None, variants={}))
    assert keyless_main.stored_file(None) is None
