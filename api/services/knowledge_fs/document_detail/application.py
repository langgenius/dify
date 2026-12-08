"""Document detail use cases: authorize each operation on the knowledge base, then forward it."""

from machinery.context import RequestContext
from services.knowledge_fs.document_detail.contracts import (
    DocumentAssetStore,
    DocumentChunk,
    DocumentChunkPage,
    DocumentDetailGateway,
    DocumentOutline,
    DocumentRevisionPage,
    MultimodalAsset,
    MultimodalManifest,
)
from services.knowledge_fs.document_detail.errors import (
    DocumentMultimodalAssetNotFoundError,
    DocumentMultimodalAssetTooLargeError,
    DocumentMultimodalManifestNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, authorize_request

# The largest stored file the console serves for a document item.
MULTIMODAL_ASSET_MAX_BYTES = 25 * 1024 * 1024


class DocumentDetailService:
    def __init__(
        self, *, space_access: SpaceAccess, gateway: DocumentDetailGateway, assets: DocumentAssetStore
    ) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._assets = assets

    def get_outline(self, *, context: RequestContext, control_space_id: str, document_id: str) -> DocumentOutline:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_DOCUMENT_OUTLINE,
            resource_id=document_id,
        )
        return self._gateway.get_outline(grant=grant, document_id=document_id)

    def get_multimodal_manifest(
        self, *, context: RequestContext, control_space_id: str, document_id: str
    ) -> MultimodalManifest:
        """Read what parsing found in the document besides running text.

        Raises ``DocumentMultimodalManifestNotFoundError`` when KnowledgeFS answers with the
        manifest of another document or of another knowledge base than the one authorized.
        """
        manifest = self._document_manifest(context, control_space_id, document_id)
        if manifest is None:
            raise DocumentMultimodalManifestNotFoundError(document_id)
        return manifest

    def open_multimodal_asset(
        self, *, context: RequestContext, control_space_id: str, document_id: str, item_id: str, variant: str | None
    ) -> MultimodalAsset:
        """Open the stored file of one manifest item, or its rendition named ``variant``.

        The caller is authorized for the manifest again, so a file is only served while the
        caller may still read the document. The file must be listed in the document's own
        manifest and stored in the document's own place.

        Raises ``DocumentMultimodalAssetNotFoundError`` when the item, the file or the rendition
        does not exist or is not the document's, ``DocumentMultimodalAssetTooLargeError`` when the
        file is over ``MULTIMODAL_ASSET_MAX_BYTES``, and ``DocumentAssetStorageUnavailableError``
        when the file storage cannot answer.
        """
        manifest = self._document_manifest(context, control_space_id, document_id)
        if manifest is None:
            raise DocumentMultimodalAssetNotFoundError(item_id)
        item = next((candidate for candidate in manifest.items if candidate.id == item_id), None)
        reference = item.stored_file(variant) if item else None
        if reference is None or not reference.object_key:
            raise DocumentMultimodalAssetNotFoundError(item_id)
        object_key = reference.object_key
        if not self._assets.holds(
            workspace_id=context.active_workspace_id,
            knowledge_space_id=manifest.knowledge_space_id,
            document_id=document_id,
            object_key=object_key,
        ):
            raise DocumentMultimodalAssetNotFoundError(item_id)
        stored = self._assets.describe(object_key=object_key)
        if stored is None:
            raise DocumentMultimodalAssetNotFoundError(item_id)
        if stored.size_bytes > MULTIMODAL_ASSET_MAX_BYTES:
            raise DocumentMultimodalAssetTooLargeError(item_id)
        return MultimodalAsset(
            body=self._assets.open(object_key=object_key, size_bytes=stored.size_bytes),
            content_type=(reference.content_type or stored.content_type or "").strip().lower(),
            size_bytes=stored.size_bytes,
            checksum=reference.sha256 or stored.checksum,
        )

    def list_revisions(
        self, *, context: RequestContext, control_space_id: str, document_id: str, cursor: str | None
    ) -> DocumentRevisionPage:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.LIST_DOCUMENT_REVISIONS,
            resource_id=document_id,
        )
        return self._gateway.list_revisions(grant=grant, document_id=document_id, cursor=cursor)

    def list_chunks(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        document_id: str,
        revision: int,
        cursor: str | None,
        query_text: str | None,
    ) -> DocumentChunkPage:
        """List the chunks of one revision, only those matching ``query_text`` when it is given."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.LIST_DOCUMENT_CHUNKS,
            resource_id=document_id,
        )
        return self._gateway.list_chunks(
            grant=grant, document_id=document_id, revision=revision, cursor=cursor, query_text=query_text
        )

    def get_chunk(
        self, *, context: RequestContext, control_space_id: str, document_id: str, revision: int, chunk_id: str
    ) -> DocumentChunk:
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_DOCUMENT_CHUNK,
            resource_id=document_id,
        )
        return self._gateway.get_chunk(grant=grant, document_id=document_id, revision=revision, chunk_id=chunk_id)

    def _document_manifest(
        self, context: RequestContext, control_space_id: str, document_id: str
    ) -> MultimodalManifest | None:
        """The document's manifest, or ``None`` when KnowledgeFS answered for another document or knowledge base."""
        grant = authorize_request(
            self._space_access,
            context,
            control_space_id,
            KnowledgeFSOperation.GET_DOCUMENT_MULTIMODAL_MANIFEST,
            resource_id=document_id,
        )
        manifest = self._gateway.get_multimodal_manifest(grant=grant, document_id=document_id)
        if manifest.document_asset_id != document_id or manifest.knowledge_space_id != grant.knowledge_space_id:
            return None
        return manifest
