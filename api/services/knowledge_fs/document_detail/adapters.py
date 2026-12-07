"""Document detail over the remote KnowledgeFS service and Dify's file storage."""

from collections.abc import Iterator
from datetime import datetime

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from services.knowledge_fs.document_detail.contracts import (
    DocumentChunk,
    DocumentChunkPage,
    DocumentOutline,
    DocumentRevisionPage,
    KnowledgeFSDocumentChunkKind,
    KnowledgeFSMultimodalModality,
    MultimodalManifest,
    StoredAsset,
)
from services.knowledge_fs.document_detail.errors import (
    DocumentAssetStorageUnavailableError,
    DocumentMultimodalAssetNotFoundError,
)
from services.knowledge_fs.download_service import (
    KnowledgeFSDownloadObjectNotFoundError,
    KnowledgeFSDownloadService,
    KnowledgeFSDownloadUnavailableError,
)
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageError, KnowledgeFSObjectStorageService
from services.knowledge_fs.product_dto import KnowledgeFSDocumentDownloadDescriptor
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _OutlineNodeReply(_Reply):
    child_node_ids: list[str] = Field(default_factory=list)
    children: list["_OutlineNodeReply"] = Field(default_factory=list)
    end_offset: int | None = Field(default=None, ge=0)
    end_page: int | None = Field(default=None, ge=1)
    id: str
    level: int = Field(ge=1)
    metadata: dict[str, object]
    section_path: list[str] = Field(default_factory=list)
    source_element_ids: list[str] = Field(default_factory=list)
    source_node_ids: list[str] = Field(default_factory=list)
    start_offset: int | None = Field(default=None, ge=0)
    start_page: int | None = Field(default=None, ge=1)
    summary: str | None = None
    title: str
    title_location: dict[str, object] | None = None
    toc_source: str


class _OutlineReply(_Reply):
    artifact_hash: str
    created_at: datetime
    document_asset_id: str
    id: str
    knowledge_space_id: str
    metadata: dict[str, object]
    nodes: list[_OutlineNodeReply]
    outline_version: str
    parse_artifact_id: str
    updated_at: datetime | None = None
    version: int = Field(ge=1)


class _StoredFileReply(_Reply):
    content_type: str | None = None
    object_key: str | None = None
    sha256: str | None = None


class _AssetReferenceReply(_StoredFileReply):
    variants: dict[str, _StoredFileReply] = Field(default_factory=dict)


class _MultimodalItemReply(_Reply):
    asset_ref: _AssetReferenceReply | None = None
    caption: str | None = None
    end_offset: int | None = Field(default=None, ge=0)
    id: str
    modality: KnowledgeFSMultimodalModality
    ocr_text: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    parse_element_id: str = Field(min_length=1, max_length=512)
    section_path: list[str] = Field(default_factory=list)
    start_offset: int | None = Field(default=None, ge=0)
    text_preview: str | None = None
    title: str | None = None


class _MultimodalManifestReply(_Reply):
    artifact_hash: str
    created_at: datetime
    document_asset_id: str
    id: str
    items: list[_MultimodalItemReply]
    knowledge_space_id: str
    manifest_version: str
    updated_at: datetime | None = None
    version: int = Field(ge=1)


class _RevisionReply(_Reply):
    activated_at: datetime | None = None
    content_hash: str
    created_at: datetime
    document_asset_id: str
    document_asset_version: int = Field(ge=1)
    document_id: str
    knowledge_space_id: str
    mime_type: str
    revision: int = Field(ge=1)
    size_bytes: int = Field(ge=0)
    state: KnowledgeFSDocumentRevisionState


class _RevisionPageReply(_Reply):
    data: list[_RevisionReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


class _ChunkReply(_Reply):
    created_at: datetime
    document_id: str
    document_revision: int = Field(ge=1)
    end_offset: int | None = Field(default=None, ge=0)
    enabled: bool
    id: str
    kind: KnowledgeFSDocumentChunkKind = KnowledgeFSDocumentChunkKind.CHUNK
    knowledge_space_id: str
    ordinal: int = Field(ge=0)
    parent_chunk_id: str | None = None
    parse_element_ids: list[str]
    section_path: list[str] = Field(default_factory=list)
    start_offset: int | None = Field(default=None, ge=0)
    text: str
    token_count: int = Field(ge=0)
    user_metadata: dict[str, object]


class _ChunkPageReply(_Reply):
    data: list[_ChunkReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


_OUTLINE = TypeAdapter(DocumentOutline)
_MANIFEST = TypeAdapter(MultimodalManifest)
_REVISION_PAGE = TypeAdapter(DocumentRevisionPage)
_CHUNK = TypeAdapter(DocumentChunk)
_CHUNK_PAGE = TypeAdapter(DocumentChunkPage)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: object) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump())
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid document detail reply") from error


def _query(*items: tuple[str, str | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters without the ones the caller left unset or empty."""
    return tuple((name, value) for name, value in items if value)


class RemoteDocumentDetailGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def get_outline(self, *, grant: SpaceGrant, document_id: str) -> DocumentOutline:
        reply = self._remote.json(grant=grant, path_parameters=(("documentId", document_id),))
        return _read(_OutlineReply, _OUTLINE, reply)

    def get_multimodal_manifest(self, *, grant: SpaceGrant, document_id: str) -> MultimodalManifest:
        reply = self._remote.json(grant=grant, path_parameters=(("documentId", document_id),))
        return _read(_MultimodalManifestReply, _MANIFEST, reply)

    def list_revisions(self, *, grant: SpaceGrant, document_id: str, cursor: str | None) -> DocumentRevisionPage:
        reply = self._remote.json(
            grant=grant, path_parameters=(("documentId", document_id),), query=_query(("cursor", cursor))
        )
        return _read(_RevisionPageReply, _REVISION_PAGE, reply)

    def list_chunks(
        self, *, grant: SpaceGrant, document_id: str, revision: int, cursor: str | None, query_text: str | None
    ) -> DocumentChunkPage:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("documentId", document_id), ("revision", str(revision))),
            query=_query(("cursor", cursor), ("query", query_text)),
        )
        return _read(_ChunkPageReply, _CHUNK_PAGE, reply)

    def get_chunk(self, *, grant: SpaceGrant, document_id: str, revision: int, chunk_id: str) -> DocumentChunk:
        reply = self._remote.json(
            grant=grant,
            path_parameters=(("documentId", document_id), ("revision", str(revision)), ("chunkId", chunk_id)),
        )
        return _read(_ChunkReply, _CHUNK, reply)


class ObjectStorageDocumentAssetStore:
    """Document files in the KnowledgeFS namespace of Dify's file storage."""

    def __init__(self, *, object_storage: KnowledgeFSObjectStorageService) -> None:
        self._object_storage = object_storage

    def holds(self, *, workspace_id: str, knowledge_space_id: str, document_id: str, object_key: str) -> bool:
        return object_key.startswith(f"{workspace_id}/spaces/{knowledge_space_id}/documents/{document_id}/assets/")

    def describe(self, *, object_key: str) -> StoredAsset | None:
        try:
            metadata = self._object_storage.head_object(key=object_key)
        except KnowledgeFSObjectStorageError as error:
            raise DocumentAssetStorageUnavailableError(object_key) from error
        if metadata is None:
            return None
        return StoredAsset(
            size_bytes=metadata.size_bytes,
            content_type=metadata.content_type,
            checksum=metadata.checksum_sha256_base64,
        )

    def open(self, *, object_key: str, size_bytes: int) -> Iterator[bytes]:
        # Only the key and the size decide what is read; the other descriptor fields are for downloads by name.
        descriptor = KnowledgeFSDocumentDownloadDescriptor(
            document_id=object_key,
            filename=object_key,
            mime_type="application/octet-stream",
            object_key=object_key,
            sha256="",
            size_bytes=size_bytes,
        )
        try:
            return KnowledgeFSDownloadService(object_storage=self._object_storage).load_stream(descriptor)
        except KnowledgeFSDownloadObjectNotFoundError as error:
            raise DocumentMultimodalAssetNotFoundError(object_key) from error
        except KnowledgeFSDownloadUnavailableError as error:
            raise DocumentAssetStorageUnavailableError(object_key) from error
