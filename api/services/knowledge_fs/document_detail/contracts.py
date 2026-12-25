"""Detail of one document of an Agent Knowledge Base: outline, pictures and tables, versions and chunks.

The outline is the document's table of contents. The multimodal manifest lists what parsing found
besides running text: images, tables, code blocks and page renderings, each optionally with a
stored file (the asset) and smaller renditions of it (variants). A revision is one uploaded
version of the document; a chunk is one passage of a revision as retrieval indexes it.

Records hold what KnowledgeFS reported, already validated. ``DocumentDetailGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from services.knowledge_fs.space_access.contracts import SpaceGrant

type DocumentMetadata = dict[str, object]


class KnowledgeFSMultimodalModality(StrEnum):
    """What kind of non-text content a manifest item is."""

    CODE = "code"
    IMAGE = "image"
    PAGE = "page"
    TABLE = "table"


class KnowledgeFSDocumentChunkKind(StrEnum):
    """What a chunk holds."""

    CHUNK = "chunk"
    SECTION = "section"
    TABLE = "table"
    IMAGE = "image"
    SUMMARY = "summary"


@dataclass(frozen=True, slots=True)
class OutlineNode:
    id: str
    level: int
    title: str
    toc_source: str
    metadata: DocumentMetadata
    children: tuple["OutlineNode", ...]
    child_node_ids: tuple[str, ...]
    section_path: tuple[str, ...]
    source_element_ids: tuple[str, ...]
    source_node_ids: tuple[str, ...]
    start_offset: int | None
    end_offset: int | None
    start_page: int | None
    end_page: int | None
    # ``None`` when no summary was written for the section.
    summary: str | None
    # Where the title sits on its page; ``None`` when parsing did not locate it.
    title_location: DocumentMetadata | None


@dataclass(frozen=True, slots=True)
class DocumentOutline:
    id: str
    knowledge_space_id: str
    document_asset_id: str
    parse_artifact_id: str
    artifact_hash: str
    outline_version: str
    version: int
    metadata: DocumentMetadata
    nodes: tuple[OutlineNode, ...]
    created_at: datetime
    # ``None`` until the outline is rebuilt for the first time.
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class StoredFileReference:
    """Where KnowledgeFS stored one file of an item; every part is optional in what it reports."""

    object_key: str | None
    content_type: str | None
    sha256: str | None


@dataclass(frozen=True, slots=True)
class MultimodalAssetReference(StoredFileReference):
    """The file of an item, with its renditions by variant name."""

    variants: Mapping[str, StoredFileReference]


@dataclass(frozen=True, slots=True)
class MultimodalItem:
    id: str
    modality: KnowledgeFSMultimodalModality
    parse_element_id: str
    section_path: tuple[str, ...]
    # ``None`` when the item has no stored file at all.
    asset_ref: MultimodalAssetReference | None
    caption: str | None
    title: str | None
    ocr_text: str | None
    text_preview: str | None
    page_number: int | None
    start_offset: int | None
    end_offset: int | None

    def stored_file(self, variant: str | None) -> StoredFileReference | None:
        """The item's file, or its rendition named ``variant``; ``None`` when there is none or it has no key."""
        selected: StoredFileReference | None = self.asset_ref
        if self.asset_ref is not None and variant is not None:
            selected = self.asset_ref.variants.get(variant)
        return selected if selected is not None and selected.object_key else None


@dataclass(frozen=True, slots=True)
class MultimodalManifest:
    id: str
    knowledge_space_id: str
    document_asset_id: str
    artifact_hash: str
    manifest_version: str
    version: int
    items: tuple[MultimodalItem, ...]
    created_at: datetime
    # ``None`` until the manifest is rebuilt for the first time.
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class MultimodalAsset:
    """One stored file of a document, opened for reading.

    ``content_type`` is lowercase and empty when neither KnowledgeFS nor the storage recorded one.
    ``checksum`` is the SHA-256 KnowledgeFS recorded, else the one the storage computed on write.
    """

    body: Iterator[bytes]
    content_type: str
    size_bytes: int
    checksum: str


@dataclass(frozen=True, slots=True)
class DocumentRevision:
    document_id: str
    knowledge_space_id: str
    revision: int
    state: KnowledgeFSDocumentRevisionState
    document_asset_id: str
    document_asset_version: int
    content_hash: str
    mime_type: str
    size_bytes: int
    created_at: datetime
    # ``None`` for a revision that never became the searched one.
    activated_at: datetime | None


@dataclass(frozen=True, slots=True)
class DocumentRevisionPage:
    data: tuple[DocumentRevision, ...]
    # ``None`` on the last page.
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    id: str
    knowledge_space_id: str
    document_id: str
    document_revision: int
    kind: KnowledgeFSDocumentChunkKind
    ordinal: int
    text: str
    token_count: int
    enabled: bool
    parse_element_ids: tuple[str, ...]
    section_path: tuple[str, ...]
    user_metadata: DocumentMetadata
    created_at: datetime
    # ``None`` for a top-level chunk.
    parent_chunk_id: str | None
    start_offset: int | None
    end_offset: int | None


@dataclass(frozen=True, slots=True)
class DocumentChunkPage:
    data: tuple[DocumentChunk, ...]
    # ``None`` on the last page.
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class StoredAsset:
    """What the file storage recorded for one stored file."""

    size_bytes: int
    # ``None`` when the file was stored without a content type.
    content_type: str | None
    checksum: str


class DocumentDetailGateway(Protocol):
    """Document detail operations of KnowledgeFS, each run under the grant issued for it."""

    def get_outline(self, *, grant: SpaceGrant, document_id: str) -> DocumentOutline: ...

    def get_multimodal_manifest(self, *, grant: SpaceGrant, document_id: str) -> MultimodalManifest: ...

    def list_revisions(self, *, grant: SpaceGrant, document_id: str, cursor: str | None) -> DocumentRevisionPage: ...

    def list_chunks(
        self, *, grant: SpaceGrant, document_id: str, revision: int, cursor: str | None, query_text: str | None
    ) -> DocumentChunkPage:
        """List the chunks of one revision, only those matching ``query_text`` when it is given."""
        ...

    def get_chunk(self, *, grant: SpaceGrant, document_id: str, revision: int, chunk_id: str) -> DocumentChunk: ...


class DocumentAssetStore(Protocol):
    """The files KnowledgeFS stored for documents, read from Dify's file storage."""

    def holds(self, *, workspace_id: str, knowledge_space_id: str, document_id: str, object_key: str) -> bool:
        """Whether the key lies in the place the document's files are stored in. Reads nothing."""
        ...

    def describe(self, *, object_key: str) -> StoredAsset | None:
        """Read what was recorded for the file; ``None`` when there is no such file.

        Raises ``DocumentAssetStorageUnavailableError`` when the key is malformed, the record is
        damaged or the storage refuses.
        """
        ...

    def open(self, *, object_key: str, size_bytes: int) -> Iterator[bytes]:
        """Open the file for reading, provided it still has ``size_bytes`` bytes.

        Raises ``DocumentMultimodalAssetNotFoundError`` when the file is gone, changed size or is
        damaged, and ``DocumentAssetStorageUnavailableError`` when the storage refuses.
        """
        ...
