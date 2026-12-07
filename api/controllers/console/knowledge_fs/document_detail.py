"""Console routes of Document detail: outline, pictures and tables, versions and chunks of one document."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from urllib.parse import quote, urlencode

from flask import Response
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from controllers.common.fields import BinaryFileResponse
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.console_urls import knowledge_fs_console_api_url
from controllers.console.knowledge_fs.error import (
    KNOWLEDGE_FS_SPACE_CALL_ERRORS,
    KnowledgeFSMultimodalAssetNotFoundHTTPError,
    KnowledgeFSMultimodalAssetTooLargeHTTPError,
    KnowledgeFSMultimodalManifestNotFoundHTTPError,
    KnowledgeFSObjectStorageUnavailableHTTPError,
    KnowledgeFSResourceNotFoundHTTPError,
    knowledge_fs_space_call_errors,
)
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled, knowledge_fs_validate
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.knowledge_fs.document_detail.contracts import (
    KnowledgeFSDocumentChunkKind,
    KnowledgeFSMultimodalModality,
    MultimodalItem,
    MultimodalManifest,
)
from services.knowledge_fs.document_detail.errors import (
    DocumentAssetStorageUnavailableError,
    DocumentMultimodalAssetNotFoundError,
    DocumentMultimodalAssetTooLargeError,
    DocumentMultimodalManifestNotFoundError,
)

# Shared with the logical document models until the Documents slice moves them.
from services.knowledge_fs.product_dto import KnowledgeFSDocumentRevisionResponse

# The rendition the console shows in lists.
_THUMBNAIL_VARIANT = "thumbnail"
# The stored files a browser may render in place; everything else is sent as a download.
_INLINE_CONTENT_TYPES = frozenset({"image/gif", "image/jpeg", "image/png", "image/webp"})


class KnowledgeFSDocumentMultimodalAssetQuery(BaseModel):
    variant: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._=-]+$")


class KnowledgeFSDocumentRevisionListQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSDocumentChunkListQuery(KnowledgeFSDocumentRevisionListQuery):
    query: str | None = Field(default=None, min_length=1, max_length=512)


class KnowledgeFSDocumentOutlineNodeResponse(ResponseModel):
    child_node_ids: list[str] = Field(default_factory=list)
    children: list["KnowledgeFSDocumentOutlineNodeResponse"] = Field(default_factory=list)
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


class KnowledgeFSDocumentOutlineResponse(ResponseModel):
    artifact_hash: str
    created_at: datetime
    document_asset_id: str
    id: str
    knowledge_space_id: str
    metadata: dict[str, object]
    nodes: list[KnowledgeFSDocumentOutlineNodeResponse]
    outline_version: str
    parse_artifact_id: str
    updated_at: datetime | None = None
    version: int = Field(ge=1)


class KnowledgeFSDocumentMultimodalItemResponse(ResponseModel):
    asset_url: str | None = None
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
    thumbnail_url: str | None = None
    title: str | None = None


class KnowledgeFSDocumentMultimodalManifestResponse(ResponseModel):
    artifact_hash: str
    created_at: datetime
    document_asset_id: str
    id: str
    items: list[KnowledgeFSDocumentMultimodalItemResponse]
    manifest_version: str
    updated_at: datetime | None = None
    version: int = Field(ge=1)


class KnowledgeFSDocumentRevisionListResponse(ResponseModel):
    data: list[KnowledgeFSDocumentRevisionResponse]
    next_cursor: str | None = None


class KnowledgeFSDocumentChunkResponse(ResponseModel):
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


class KnowledgeFSDocumentChunkListResponse(ResponseModel):
    data: list[KnowledgeFSDocumentChunkResponse]
    next_cursor: str | None = None


register_schema_models(console_ns, KnowledgeFSDocumentChunkListQuery, KnowledgeFSDocumentMultimodalAssetQuery)
register_response_schema_models(
    console_ns,
    KnowledgeFSDocumentChunkListResponse,
    KnowledgeFSDocumentChunkResponse,
    KnowledgeFSDocumentMultimodalManifestResponse,
    KnowledgeFSDocumentOutlineResponse,
    KnowledgeFSDocumentRevisionListResponse,
)


@contextmanager
def _document_detail_errors() -> Generator[None]:
    """Translate what reading one document's detail can fail with."""
    try:
        with knowledge_fs_space_call_errors():
            yield
    except DocumentMultimodalManifestNotFoundError as error:
        raise KnowledgeFSMultimodalManifestNotFoundHTTPError() from error
    except DocumentMultimodalAssetNotFoundError as error:
        raise KnowledgeFSMultimodalAssetNotFoundHTTPError() from error
    except DocumentMultimodalAssetTooLargeError as error:
        raise KnowledgeFSMultimodalAssetTooLargeHTTPError() from error
    except DocumentAssetStorageUnavailableError as error:
        raise KnowledgeFSObjectStorageUnavailableHTTPError() from error


def _asset_url(*, control_space_id: str, document_id: str, item_id: str, variant: str | None) -> str:
    path = (
        f"/knowledge-fs/spaces/{quote(control_space_id, safe='')}/documents/"
        f"{quote(document_id, safe='')}/multimodal/{quote(item_id, safe='')}/asset"
    )
    if variant is not None:
        path = f"{path}?{urlencode({'variant': variant})}"
    return knowledge_fs_console_api_url(path)


def _item_response(
    item: MultimodalItem, *, control_space_id: str, document_id: str
) -> KnowledgeFSDocumentMultimodalItemResponse:
    """Describe the item with links to its files instead of where they are stored."""

    def url_of(variant: str | None) -> str | None:
        if item.stored_file(variant) is None:
            return None
        return _asset_url(control_space_id=control_space_id, document_id=document_id, item_id=item.id, variant=variant)

    return KnowledgeFSDocumentMultimodalItemResponse(
        asset_url=url_of(None),
        caption=item.caption,
        end_offset=item.end_offset,
        id=item.id,
        modality=item.modality,
        ocr_text=item.ocr_text,
        page_number=item.page_number,
        parse_element_id=item.parse_element_id,
        section_path=list(item.section_path),
        start_offset=item.start_offset,
        text_preview=item.text_preview,
        thumbnail_url=url_of(_THUMBNAIL_VARIANT),
        title=item.title,
    )


def _manifest_response(
    manifest: MultimodalManifest, *, control_space_id: str, document_id: str
) -> KnowledgeFSDocumentMultimodalManifestResponse:
    return KnowledgeFSDocumentMultimodalManifestResponse(
        artifact_hash=manifest.artifact_hash,
        created_at=manifest.created_at,
        document_asset_id=manifest.document_asset_id,
        id=manifest.id,
        items=[
            _item_response(item, control_space_id=control_space_id, document_id=document_id) for item in manifest.items
        ],
        manifest_version=manifest.manifest_version,
        updated_at=manifest.updated_at,
        version=manifest.version,
    )


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/outline")
class KnowledgeFSSpaceDocumentOutlineApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document outline",
        console_ns.models[KnowledgeFSDocumentOutlineResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, document_id: str):
        with _document_detail_errors():
            outline = application_services().knowledge_fs.document_detail.get_outline(
                context=request_context, control_space_id=control_space_id, document_id=document_id
            )
        return dump_response(KnowledgeFSDocumentOutlineResponse, outline)


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/multimodal")
class KnowledgeFSSpaceDocumentMultimodalManifestApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document multimodal manifest",
        console_ns.models[KnowledgeFSDocumentMultimodalManifestResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(self, request_context: RequestContext, control_space_id: str, document_id: str):
        with _document_detail_errors():
            manifest = application_services().knowledge_fs.document_detail.get_multimodal_manifest(
                context=request_context, control_space_id=control_space_id, document_id=document_id
            )
        return dump_response(
            KnowledgeFSDocumentMultimodalManifestResponse,
            _manifest_response(manifest, control_space_id=control_space_id, document_id=document_id),
        )


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/multimodal/<path:item_id>/asset"
)
class KnowledgeFSSpaceDocumentMultimodalAssetApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSDocumentMultimodalAssetQuery))
    @console_ns.produces(["application/octet-stream", "image/gif", "image/jpeg", "image/png", "image/webp"])
    @console_ns.response(
        HTTPStatus.OK, "Agent Knowledge Base document multimodal asset", console_ns.models[BinaryFileResponse.__name__]
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentMultimodalAssetQuery)
    def get(
        self,
        query: KnowledgeFSDocumentMultimodalAssetQuery,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
        item_id: str,
    ):
        with _document_detail_errors():
            asset = application_services().knowledge_fs.document_detail.open_multimodal_asset(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                item_id=item_id,
                variant=query.variant,
            )
        inline = asset.content_type in _INLINE_CONTENT_TYPES
        response = Response(
            asset.body,
            content_type=asset.content_type if inline else "application/octet-stream",
            direct_passthrough=True,
        )
        response.content_length = asset.size_bytes
        response.headers["Cache-Control"] = "private, max-age=300"
        response.headers["Content-Disposition"] = "inline" if inline else "attachment"
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response.headers["ETag"] = f'"{asset.checksum}"'
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


@console_ns.route("/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions")
class KnowledgeFSSpaceDocumentRevisionsApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSDocumentRevisionListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document revisions",
        console_ns.models[KnowledgeFSDocumentRevisionListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentRevisionListQuery)
    def get(
        self,
        query: KnowledgeFSDocumentRevisionListQuery,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
    ):
        with _document_detail_errors():
            revisions = application_services().knowledge_fs.document_detail.list_revisions(
                context=request_context, control_space_id=control_space_id, document_id=document_id, cursor=query.cursor
            )
        return dump_response(KnowledgeFSDocumentRevisionListResponse, revisions)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions/<int:revision>/chunks"
)
class KnowledgeFSSpaceDocumentChunksApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.doc(params=query_params_from_model(KnowledgeFSDocumentChunkListQuery))
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document chunks",
        console_ns.models[KnowledgeFSDocumentChunkListResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    @knowledge_fs_validate(KnowledgeFSDocumentChunkListQuery)
    def get(
        self,
        query: KnowledgeFSDocumentChunkListQuery,
        request_context: RequestContext,
        control_space_id: str,
        document_id: str,
        revision: int,
    ):
        with _document_detail_errors():
            chunks = application_services().knowledge_fs.document_detail.list_chunks(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                revision=revision,
                cursor=query.cursor,
                query_text=query.query,
            )
        return dump_response(KnowledgeFSDocumentChunkListResponse, chunks)


@console_ns.route(
    "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>/revisions/<int:revision>/chunks/<string:chunk_id>"
)
class KnowledgeFSSpaceDocumentChunkApi(Resource):
    @error_responses(*KNOWLEDGE_FS_SPACE_CALL_ERRORS, KnowledgeFSResourceNotFoundHTTPError)
    @console_ns.response(
        HTTPStatus.OK,
        "Agent Knowledge Base document chunk",
        console_ns.models[KnowledgeFSDocumentChunkResponse.__name__],
    )
    @console_account_admission()
    @knowledge_fs_enabled
    def get(
        self, request_context: RequestContext, control_space_id: str, document_id: str, revision: int, chunk_id: str
    ):
        with _document_detail_errors():
            chunk = application_services().knowledge_fs.document_detail.get_chunk(
                context=request_context,
                control_space_id=control_space_id,
                document_id=document_id,
                revision=revision,
                chunk_id=chunk_id,
            )
        return dump_response(KnowledgeFSDocumentChunkResponse, chunk)
