"""The console requests of Document detail recorded in ``fixtures/document_detail_console_baseline.json``.

The table imports nothing of the Document detail slice, so the same cases can be replayed against
the commit the slice started from to record the baseline.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace

from pydantic import JsonValue

from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from tests.helpers.unit.knowledge_fs_console import (
    ISSUER_ERRORS,
    KNOWLEDGE_SPACE_ID,
    REMOTE_ERRORS,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingStorage,
)

SPACE = "11111111-1111-1111-1111-111111111111"
DOCUMENT = "doc-1"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}/documents/{DOCUMENT}"
OUTLINE = f"{BASE}/outline"
MANIFEST = f"{BASE}/multimodal"
ASSET = f"{MANIFEST}/figure:1/asset"
REVISIONS = f"{BASE}/revisions"
CHUNKS = f"{REVISIONS}/3/chunks"
CHUNK = f"{CHUNKS}/chunk-1"

OUTLINE_LEAF: dict[str, JsonValue] = {
    "childNodeIds": [],
    "children": [],
    "endOffset": 90,
    "endPage": 3,
    "id": "node-2",
    "level": 2,
    "metadata": {"source": "toc", "nested": {"a": [1, None]}},
    "sectionPath": ["Refunds", "Exceptions"],
    "sourceElementIds": ["el-3"],
    "sourceNodeIds": ["src-2"],
    "startOffset": 40,
    "startPage": 2,
    "summary": "When refunds are refused.",
    "title": "Exceptions",
    "titleLocation": {"page": 2, "bbox": [0, 1.5, 2, 3]},
    "tocSource": "heading",
    "unknown": "dropped",
}
OUTLINE_ROOT: dict[str, JsonValue] = {
    "childNodeIds": ["node-2"],
    "children": [OUTLINE_LEAF],
    "endOffset": 100,
    "endPage": 3,
    "id": "node-1",
    "level": 1,
    "metadata": {},
    "sectionPath": ["Refunds"],
    "sourceElementIds": ["el-1", "el-2"],
    "sourceNodeIds": ["src-1"],
    "startOffset": 0,
    "startPage": 1,
    "summary": None,
    "title": "Refunds",
    "titleLocation": None,
    "tocSource": "pdf-outline",
}
OUTLINE_REPLY: dict[str, JsonValue] = {
    "artifactHash": "a" * 64,
    "createdAt": "2026-01-01T00:00:00Z",
    "documentAssetId": "asset-1",
    "id": "outline-1",
    "knowledgeSpaceId": "ks-1",
    "metadata": {"pages": 3},
    "nodes": [OUTLINE_ROOT],
    "outlineVersion": "document-outline@2",
    "parseArtifactId": "parse-1",
    "updatedAt": "2026-01-02T00:00:00.5Z",
    "version": 4,
    "unknown": "dropped",
}
OUTLINE_SNAKE: dict[str, JsonValue] = {
    "artifact_hash": "b" * 64,
    "created_at": "2026-01-01T08:00:00+08:00",
    "document_asset_id": "asset-2",
    "id": "outline-2",
    "knowledge_space_id": "ks-1",
    "metadata": {},
    "nodes": [
        {
            "child_node_ids": ["x"],
            "end_offset": 0,
            "end_page": 1,
            "id": "n",
            "level": 1,
            "metadata": {},
            "section_path": ["S"],
            "source_element_ids": ["e"],
            "source_node_ids": ["s"],
            "start_offset": 0,
            "start_page": 1,
            "title": "",
            "title_location": {},
            "toc_source": "llm",
        }
    ],
    "outline_version": "v",
    "parse_artifact_id": "p",
    "updated_at": None,
    "version": 1,
}
OUTLINE_MINIMAL: dict[str, JsonValue] = {
    "artifactHash": "h",
    "createdAt": "2026-01-01T00:00:00Z",
    "documentAssetId": "asset-1",
    "id": "outline-3",
    "knowledgeSpaceId": "ks-1",
    "metadata": {},
    "nodes": [{"id": "n", "level": 1, "metadata": {}, "title": "T", "tocSource": "heading"}],
    "outlineVersion": "v",
    "parseArtifactId": "p",
    "version": 1,
}
# Both spellings of one field: the snake_case one counts.
OUTLINE_BOTH_SPELLINGS: dict[str, JsonValue] = {
    **OUTLINE_MINIMAL,
    "artifact_hash": "snake",
    "nodes": [
        {
            "id": "n",
            "level": 1,
            "metadata": {},
            "title": "T",
            "tocSource": "camel",
            "toc_source": "snake",
            "sectionPath": ["camel"],
            "section_path": ["snake"],
        }
    ],
}


def _key(name: str, *, workspace: str = WORKSPACE_ID, space: str = KNOWLEDGE_SPACE_ID, document: str = DOCUMENT) -> str:
    return f"{workspace}/spaces/{space}/documents/{document}/assets/{name}"


FULL_KEY = _key("figure-1-full.png")
THUMBNAIL_KEY = _key("figure-1-thumbnail.webp")
TABLE_KEY = _key("table-1.pdf")
PLAIN_KEY = _key("page-1.bin")
BARE_KEY = _key("bare")
LARGE_KEY = _key("large.png")
ADOPTED_KEY = _key("adopted.png")
ORPHAN_KEY = _key("orphan.png")
ABSENT_KEY = _key("absent.png")
OTHER_SPACE_KEY = _key("other-space.png", space="ks-other")


def _item(item_id: str, asset_ref: JsonValue, **changes: JsonValue) -> dict[str, JsonValue]:
    return {
        "assetRef": asset_ref,
        "caption": "Architecture",
        "endOffset": 42,
        "id": item_id,
        "modality": "image",
        "ocrText": "Service A to Service B",
        "pageNumber": 2,
        "parseElementId": "parse-element-1",
        "sectionPath": ["Architecture"],
        "startOffset": 41,
        "textPreview": "Service A",
        "title": "System diagram",
        "unknown": "dropped",
        **changes,
    }


def _ref(object_key: JsonValue, **changes: JsonValue) -> dict[str, JsonValue]:
    return {"contentType": "image/png", "objectKey": object_key, "sha256": "a" * 64, **changes}


FIGURE_REF = _ref(
    FULL_KEY,
    variants={
        "thumbnail": {"contentType": "image/webp", "objectKey": THUMBNAIL_KEY, "sha256": "b" * 64},
        "blank": {"contentType": "image/png", "objectKey": "", "sha256": "c" * 64},
        "keyless": {"contentType": "image/png"},
        "foreign": {"objectKey": _key("foreign.png", document="doc-2")},
        "absent": {"objectKey": ABSENT_KEY},
    },
)


def _manifest(*items: JsonValue, **changes: JsonValue) -> dict[str, JsonValue]:
    return {
        "artifactHash": "c" * 64,
        "createdAt": "2026-08-14T12:00:00.000Z",
        "documentAssetId": DOCUMENT,
        "id": "manifest-1",
        "items": list(items),
        "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
        "manifestVersion": "document-multimodal@1",
        "updatedAt": "2026-08-14T12:01:00.000Z",
        "version": 3,
        "unknown": "dropped",
        **changes,
    }


FIGURE = _item("figure:1", FIGURE_REF)
MANIFEST_REPLY = _manifest(
    FIGURE,
    _item("table/1", _ref(TABLE_KEY, contentType="application/pdf", sha256=None), modality="table"),
    _item("page 1", _ref(PLAIN_KEY, contentType=" IMAGE/JPEG "), modality="page", pageNumber=None),
    _item("code-1", None, modality="code", caption=None, title=None, ocrText=None, textPreview=None),
    _item("blank-key", _ref("")),
    _item("no-key", {"contentType": "image/png"}),
    _item("thumbnail-only", {"variants": {"thumbnail": {"objectKey": THUMBNAIL_KEY}}}),
    _item("bare", {"objectKey": BARE_KEY}),
    _item("large", _ref(LARGE_KEY)),
    _item("adopted", _ref(ADOPTED_KEY)),
    _item("orphan", _ref(ORPHAN_KEY)),
    _item("absent", _ref(ABSENT_KEY)),
    _item("foreign-document", _ref(_key("x.png", document="doc-2"))),
    _item("foreign-workspace", _ref(_key("x.png", workspace="workspace-2"))),
    _item("foreign-space", _ref(_key("x.png", space="ks-2"))),
    _item("prefix-only", _ref(_key(""))),
    _item("doubled-slash", _ref(_key("a//b.png"))),
    _item("gif", _ref(FULL_KEY, contentType="image/gif")),
    _item("svg", _ref(FULL_KEY, contentType="image/svg+xml")),
    _item("typeless", {"objectKey": FULL_KEY, "sha256": "d" * 64}),
)
MANIFEST_SNAKE: dict[str, JsonValue] = {
    "artifact_hash": "h",
    "created_at": "2026-08-14T20:00:00+08:00",
    "document_asset_id": DOCUMENT,
    "id": "manifest-2",
    "items": [
        {
            "asset_ref": {
                "content_type": "image/png",
                "object_key": FULL_KEY,
                "variants": {"thumbnail": {"content_type": "image/webp", "object_key": THUMBNAIL_KEY}},
            },
            "end_offset": 0,
            "id": "figure:1",
            "modality": "image",
            "ocr_text": "o",
            "page_number": 1,
            "parse_element_id": "p",
            "section_path": ["s"],
            "start_offset": 0,
            "text_preview": "t",
        }
    ],
    "knowledge_space_id": KNOWLEDGE_SPACE_ID,
    "manifest_version": "v",
    "updated_at": None,
    "version": 1,
}
MANIFEST_MINIMAL: dict[str, JsonValue] = {
    "artifactHash": "h",
    "createdAt": "2026-08-14T12:00:00Z",
    "documentAssetId": DOCUMENT,
    "id": "manifest-3",
    "items": [{"id": "i", "modality": "code", "parseElementId": "p"}],
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "manifestVersion": "v",
    "version": 1,
}
MANIFEST_EMPTY = _manifest()
MANIFEST_OTHER_DOCUMENT = _manifest(FIGURE, documentAssetId="doc-2")
# The manifest names another knowledge base than the grant and its keys sit under that one.
MANIFEST_OTHER_SPACE = _manifest(_item("figure:1", _ref(OTHER_SPACE_KEY)), knowledgeSpaceId="ks-other")
# Both spellings of one field: the snake_case one counts.
MANIFEST_BOTH_SPELLINGS = _manifest(
    _item(
        "figure:1",
        {
            "objectKey": _key("camel.png"),
            "object_key": FULL_KEY,
            "contentType": "image/gif",
            "content_type": "image/png",
        },
        parse_element_id="snake",
    ),
    document_asset_id=DOCUMENT,
    documentAssetId="doc-2",
)


def _stored() -> tuple[tuple[str, bytes], ...]:
    """What Dify's file storage holds for the asset cases, written the way KnowledgeFS writes objects."""
    storage = RecordingStorage()
    objects = KnowledgeFSObjectStorageService(backend=storage)
    objects.put_object(key=FULL_KEY, body=b"\x89PNG full image", metadata={}, content_type="image/png")
    objects.put_object(key=THUMBNAIL_KEY, body=b"RIFF thumbnail", metadata={}, content_type="image/webp")
    objects.put_object(key=TABLE_KEY, body=b"%PDF table", metadata={"tenant_id": WORKSPACE_ID}, content_type=None)
    objects.put_object(key=PLAIN_KEY, body=b"", metadata={}, content_type="application/octet-stream")
    objects.put_object(key=BARE_KEY, body=b"bare", metadata={}, content_type="Image/WebP")
    objects.put_object(key=OTHER_SPACE_KEY, body=b"other", metadata={}, content_type="image/png")
    # An object whose recorded size is over the 25 MiB a console asset may have.
    large = objects.put_object(key=LARGE_KEY, body=b"l", metadata={}, content_type="image/png")
    sidecars = [name for name in storage.files if name.endswith(".json")]
    before = set(sidecars)
    for name in sidecars:
        payload = json.loads(storage.files[name])
        if payload["key"] == large.key:
            storage.files[name] = json.dumps({**payload, "size_bytes": 25 * 1024 * 1024 + 1}).encode()
    # An object adopted from an upload whose source file is gone.
    objects.put_object(key=ADOPTED_KEY, body=b"a", metadata={"tenant_id": WORKSPACE_ID}, content_type="image/png")
    for name in set(storage.files) - before:
        if name.endswith(".json"):
            payload = json.loads(storage.files[name])
            storage.files[name] = json.dumps(
                {**payload, "version": 2, "source_path": f"upload_files/{WORKSPACE_ID}/gone.png"}
            ).encode()
    # An object whose metadata sidecar is gone.
    before = set(storage.files)
    objects.put_object(key=ORPHAN_KEY, body=b"o", metadata={}, content_type="image/png")
    for name in set(storage.files) - before:
        if name.endswith(".json"):
            del storage.files[name]
    return tuple(sorted(storage.files.items()))


STORED = _stored()

REVISION: dict[str, JsonValue] = {
    "activatedAt": "2026-01-02T00:00:00Z",
    "contentHash": "hash-3",
    "createdAt": "2026-01-01T00:00:00Z",
    "documentAssetId": "asset-3",
    "documentAssetVersion": 2,
    "documentId": DOCUMENT,
    "knowledgeSpaceId": "ks-1",
    "mimeType": "application/pdf",
    "revision": 3,
    "sizeBytes": 2048,
    "state": "active",
    "unknown": "dropped",
}
REVISION_SNAKE: dict[str, JsonValue] = {
    "activated_at": None,
    "content_hash": "hash-2",
    "created_at": "2026-01-01T08:00:00+08:00",
    "document_asset_id": "asset-2",
    "document_asset_version": 1,
    "document_id": DOCUMENT,
    "knowledge_space_id": "ks-1",
    "mime_type": "text/plain",
    "revision": 2,
    "size_bytes": 0,
    "state": "superseded",
}
REVISION_PAGE: dict[str, JsonValue] = {
    "items": [
        REVISION,
        {**REVISION, "revision": 4, "state": "candidate", "activatedAt": None},
        {**REVISION, "revision": 1, "state": "failed"},
    ],
    "nextCursor": "next-1",
}
REVISION_PAGE_SNAKE: dict[str, JsonValue] = {"data": [REVISION_SNAKE], "next_cursor": None}

CHUNK_REPLY: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "documentId": DOCUMENT,
    "documentRevision": 3,
    "endOffset": 120,
    "enabled": True,
    "id": "chunk-1",
    "kind": "section",
    "knowledgeSpaceId": "ks-1",
    "ordinal": 0,
    "parentChunkId": "chunk-0",
    "parseElementIds": ["el-1", "el-2"],
    "sectionPath": ["Refunds"],
    "startOffset": 0,
    "text": "Refunds are possible within 30 days.",
    "tokenCount": 8,
    "userMetadata": {"lang": "en", "nested": {"a": [1, None]}},
    "unknown": "dropped",
}
CHUNK_SNAKE: dict[str, JsonValue] = {
    "created_at": "2026-01-01T08:00:00+08:00",
    "document_id": DOCUMENT,
    "document_revision": 1,
    "end_offset": None,
    "enabled": False,
    "id": "chunk-2",
    "kind": "table",
    "knowledge_space_id": "ks-1",
    "ordinal": 7,
    "parent_chunk_id": None,
    "parse_element_ids": [],
    "section_path": [],
    "start_offset": None,
    "text": "",
    "token_count": 0,
    "user_metadata": {},
}
CHUNK_MINIMAL: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "documentId": DOCUMENT,
    "documentRevision": 1,
    "enabled": True,
    "id": "chunk-3",
    "knowledgeSpaceId": "ks-1",
    "ordinal": 0,
    "parseElementIds": [],
    "text": "t",
    "tokenCount": 1,
    "userMetadata": {},
}
CHUNK_PAGE: dict[str, JsonValue] = {
    "items": [CHUNK_REPLY, CHUNK_MINIMAL, {**CHUNK_MINIMAL, "kind": "image"}, {**CHUNK_MINIMAL, "kind": "summary"}],
    "nextCursor": "next-1",
}
CHUNK_PAGE_SNAKE: dict[str, JsonValue] = {"data": [CHUNK_SNAKE], "next_cursor": None}


def _get(path: str, *replies: JsonValue) -> ConsoleCase:
    return ConsoleCase("GET", path, None, replies)


def _asset(item: str, manifest: JsonValue = MANIFEST_REPLY, *, query: str = "") -> ConsoleCase:
    return ConsoleCase("GET", f"{MANIFEST}/{item}/asset{query}", None, (manifest,), stored_files=STORED)


def _without(reply: dict[str, JsonValue], name: str) -> dict[str, JsonValue]:
    return {key: value for key, value in reply.items() if key != name}


SUCCESS: dict[str, ConsoleCase] = {
    "outline": _get(OUTLINE, OUTLINE_REPLY),
    "outline_snake_case_reply": _get(OUTLINE, OUTLINE_SNAKE),
    "outline_minimal": _get(OUTLINE, OUTLINE_MINIMAL),
    "outline_both_spellings": _get(OUTLINE, OUTLINE_BOTH_SPELLINGS),
    "outline_no_nodes": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": []}),
    "outline_ignores_query": _get(f"{OUTLINE}?cursor=x&limit=0", OUTLINE_REPLY),
    "manifest": _get(MANIFEST, MANIFEST_REPLY),
    "manifest_snake_case_reply": _get(MANIFEST, MANIFEST_SNAKE),
    "manifest_minimal": _get(MANIFEST, MANIFEST_MINIMAL),
    "manifest_empty": _get(MANIFEST, MANIFEST_EMPTY),
    "manifest_both_spellings": _get(MANIFEST, MANIFEST_BOTH_SPELLINGS),
    "asset": _asset("figure:1"),
    "asset_thumbnail": _asset("figure:1", query="?variant=thumbnail"),
    "asset_snake_case_reply": _asset("figure:1", MANIFEST_SNAKE),
    "asset_snake_case_thumbnail": _asset("figure:1", MANIFEST_SNAKE, query="?variant=thumbnail"),
    "asset_ignores_unknown_query": _asset("figure:1", query="?size=large"),
    "asset_item_id_with_slash": _asset("table/1"),
    "asset_item_id_with_space": _asset("page%201"),
    "asset_content_type_from_storage": _asset("bare"),
    "asset_gif": _asset("gif"),
    "asset_svg_is_an_attachment": _asset("svg"),
    "asset_without_reference_type": _asset("typeless"),
    "asset_both_spellings": _asset("figure:1", MANIFEST_BOTH_SPELLINGS),
    "revisions": _get(REVISIONS, REVISION_PAGE),
    "revisions_snake_case_reply": _get(REVISIONS, REVISION_PAGE_SNAKE),
    "revisions_paged": _get(f"{REVISIONS}?cursor=c-1&limit=7", REVISION_PAGE),
    "revisions_empty": _get(REVISIONS, {"items": []}),
    "revisions_data_wins_over_items": _get(REVISIONS, {"data": [], "items": [REVISION]}),
    "chunks": _get(CHUNKS, CHUNK_PAGE),
    "chunks_snake_case_reply": _get(CHUNKS, CHUNK_PAGE_SNAKE),
    "chunks_searched": _get(f"{CHUNKS}?cursor=c-1&query=refund%20policy&limit=7", CHUNK_PAGE),
    "chunks_empty": _get(CHUNKS, {"items": []}),
    "chunks_revision_zero": _get(f"{REVISIONS}/0/chunks", CHUNK_PAGE),
    "chunk": _get(CHUNK, CHUNK_REPLY),
    "chunk_snake_case_reply": _get(CHUNK, CHUNK_SNAKE),
    "chunk_minimal": _get(CHUNK, CHUNK_MINIMAL),
    "chunk_ignores_query": _get(f"{CHUNK}?query=", CHUNK_REPLY),
}

NOT_FOUND: dict[str, ConsoleCase] = {
    # KnowledgeFS answered with the manifest of another knowledge base than the authorized one.
    "manifest_other_space": _get(MANIFEST, MANIFEST_OTHER_SPACE),
    "asset_other_space": _asset("figure:1", MANIFEST_OTHER_SPACE),
    "manifest_of_another_document": _get(MANIFEST, MANIFEST_OTHER_DOCUMENT),
    "asset_of_another_document": _asset("figure:1", MANIFEST_OTHER_DOCUMENT),
    "asset_unknown_item": _asset("figure:2"),
    "asset_item_without_reference": _asset("code-1"),
    "asset_blank_key": _asset("blank-key"),
    "asset_no_key": _asset("no-key"),
    "asset_unknown_variant": _asset("figure:1", query="?variant=large"),
    "asset_variant_of_item_without_reference": _asset("code-1", query="?variant=thumbnail"),
    "asset_variant_blank_key": _asset("figure:1", query="?variant=blank"),
    "asset_variant_no_key": _asset("figure:1", query="?variant=keyless"),
    "asset_variant_foreign_document": _asset("figure:1", query="?variant=foreign"),
    "asset_variant_absent": _asset("figure:1", query="?variant=absent"),
    "asset_main_missing_but_thumbnail_present": _asset("thumbnail-only"),
    "asset_thumbnail_only": _asset("thumbnail-only", query="?variant=thumbnail"),
    "asset_foreign_document": _asset("foreign-document"),
    "asset_foreign_workspace": _asset("foreign-workspace"),
    "asset_foreign_space": _asset("foreign-space"),
    "asset_prefix_only": _asset("prefix-only"),
    "asset_absent": _asset("absent"),
    "asset_empty_storage": replace(_asset("figure:1"), stored_files=()),
    "chunks_revision_not_a_number": _get(f"{REVISIONS}/three/chunks", CHUNK_PAGE),
    "chunks_revision_negative": _get(f"{REVISIONS}/-1/chunks", CHUNK_PAGE),
    "chunk_revision_not_a_number": _get(f"{REVISIONS}/1.5/chunks/chunk-1", CHUNK_REPLY),
}

STORAGE: dict[str, ConsoleCase] = {
    "asset_empty_body": _asset("page%201"),
    "asset_pdf_is_an_attachment": _asset("table/1"),
    "asset_too_large": _asset("large"),
    "asset_adopted_source_missing": _asset("adopted"),
    "asset_metadata_missing": _asset("orphan"),
    "asset_key_with_empty_segment": _asset("doubled-slash"),
    "asset_storage_os_error": replace(_asset("figure:1"), storage_error=lambda: OSError("disk")),
    "asset_storage_timeout": replace(_asset("figure:1"), storage_error=lambda: TimeoutError("slow")),
}

INVALID_INPUT: dict[str, ConsoleCase] = {
    "outline_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, 'a%25b')}/outline", OUTLINE_REPLY),
    "manifest_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, '%20x')}/multimodal", MANIFEST_REPLY),
    "asset_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, 'a%25b')}/multimodal/figure:1/asset", MANIFEST_REPLY),
    "asset_variant_empty": _asset("figure:1", query="?variant="),
    "asset_variant_unsafe": _asset("figure:1", query="?variant=a/b"),
    "asset_variant_spaced": _asset("figure:1", query="?variant=thumb%20nail"),
    "asset_variant_too_long": _asset("figure:1", query=f"?variant={'v' * 65}"),
    "asset_variant_longest": _asset("figure:1", query=f"?variant={'v' * 64}"),
    "asset_variant_repeated": _asset("figure:1", query="?variant=thumbnail&variant=large"),
    "revisions_limit_too_large": _get(f"{REVISIONS}?limit=101", REVISION_PAGE),
    "revisions_limit_zero": _get(f"{REVISIONS}?limit=0", REVISION_PAGE),
    "revisions_limit_not_a_number": _get(f"{REVISIONS}?limit=ten", REVISION_PAGE),
    "revisions_empty_cursor": _get(f"{REVISIONS}?cursor=", REVISION_PAGE),
    "revisions_cursor_too_long": _get(f"{REVISIONS}?cursor={'c' * 1001}", REVISION_PAGE),
    "revisions_unknown_key": _get(f"{REVISIONS}?query=x", REVISION_PAGE),
    "revisions_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, 'a%25b')}/revisions", REVISION_PAGE),
    "chunks_empty_query": _get(f"{CHUNKS}?query=", CHUNK_PAGE),
    "chunks_query_too_long": _get(f"{CHUNKS}?query={'q' * 513}", CHUNK_PAGE),
    "chunks_query_longest": _get(f"{CHUNKS}?query={'q' * 512}", CHUNK_PAGE),
    "chunks_limit_too_large": _get(f"{CHUNKS}?limit=101", CHUNK_PAGE),
    "chunks_unknown_key": _get(f"{CHUNKS}?kind=table", CHUNK_PAGE),
    "chunks_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, 'a%25b')}/revisions/3/chunks", CHUNK_PAGE),
    "chunk_unsafe_chunk_id": _get(f"{CHUNKS}/a%25b", CHUNK_REPLY),
    "chunk_unsafe_document_id": _get(f"{BASE.replace(DOCUMENT, '%20x')}/revisions/3/chunks/chunk-1", CHUNK_REPLY),
}

BAD_REPLY: dict[str, ConsoleCase] = {
    "outline_null": _get(OUTLINE, None),
    "outline_list": _get(OUTLINE, [OUTLINE_REPLY]),
    "outline_text": _get(OUTLINE, "outline"),
    "outline_without_nodes": _get(OUTLINE, _without(OUTLINE_MINIMAL, "nodes")),
    "outline_without_metadata": _get(OUTLINE, _without(OUTLINE_MINIMAL, "metadata")),
    "outline_metadata_null": _get(OUTLINE, {**OUTLINE_MINIMAL, "metadata": None}),
    "outline_version_zero": _get(OUTLINE, {**OUTLINE_MINIMAL, "version": 0}),
    "outline_version_text": _get(OUTLINE, {**OUTLINE_MINIMAL, "version": "4"}),
    "outline_version_float": _get(OUTLINE, {**OUTLINE_MINIMAL, "version": 4.5}),
    "outline_created_at_invalid": _get(OUTLINE, {**OUTLINE_MINIMAL, "createdAt": "yesterday"}),
    "outline_created_at_number": _get(OUTLINE, {**OUTLINE_MINIMAL, "createdAt": 1767225600}),
    "outline_id_number": _get(OUTLINE, {**OUTLINE_MINIMAL, "id": 7}),
    "outline_node_level_zero": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "level": 0}]}),
    "outline_node_without_title": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [_without(OUTLINE_LEAF, "title")]}),
    "outline_node_start_page_zero": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "startPage": 0}]}),
    "outline_node_negative_offset": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "endOffset": -1}]}),
    "outline_node_title_location_list": _get(
        OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "titleLocation": [1]}]}
    ),
    "outline_child_invalid": _get(
        OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_ROOT, "children": [{**OUTLINE_LEAF, "level": "two"}]}]}
    ),
    "outline_children_null": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "children": None}]}),
    "outline_section_path_text": _get(OUTLINE, {**OUTLINE_MINIMAL, "nodes": [{**OUTLINE_LEAF, "sectionPath": "a"}]}),
    "manifest_null": _get(MANIFEST, None),
    "manifest_list": _get(MANIFEST, [MANIFEST_REPLY]),
    "manifest_without_items": _get(MANIFEST, _without(MANIFEST_MINIMAL, "items")),
    "manifest_without_space": _get(MANIFEST, _without(MANIFEST_MINIMAL, "knowledgeSpaceId")),
    "manifest_version_zero": _get(MANIFEST, {**MANIFEST_MINIMAL, "version": 0}),
    "manifest_unknown_modality": _get(MANIFEST, _manifest(_item("i", None, modality="audio"))),
    "manifest_empty_parse_element": _get(MANIFEST, _manifest(_item("i", None, parseElementId=""))),
    "manifest_long_parse_element": _get(MANIFEST, _manifest(_item("i", None, parseElementId="p" * 513))),
    "manifest_longest_parse_element": _get(MANIFEST, _manifest(_item("i", None, parseElementId="p" * 512))),
    "manifest_page_zero": _get(MANIFEST, _manifest(_item("i", None, pageNumber=0))),
    "manifest_negative_offset": _get(MANIFEST, _manifest(_item("i", None, startOffset=-1))),
    "manifest_item_without_id": _get(MANIFEST, _manifest(_without(_item("i", None), "id"))),
    "manifest_reference_text": _get(MANIFEST, _manifest(_item("i", "key"))),
    "manifest_key_number": _get(MANIFEST, _manifest(_item("i", {"objectKey": 7}))),
    "manifest_variants_list": _get(MANIFEST, _manifest(_item("i", {"variants": []}))),
    "manifest_variants_null": _get(MANIFEST, _manifest(_item("i", {"variants": None}))),
    "manifest_variant_text": _get(MANIFEST, _manifest(_item("i", {"variants": {"thumbnail": "key"}}))),
    "asset_manifest_null": _asset("figure:1", None),
    "asset_manifest_unknown_modality": _asset("figure:1", _manifest(FIGURE, _item("i", None, modality="audio"))),
    "revisions_null": _get(REVISIONS, None),
    "revisions_list": _get(REVISIONS, [REVISION]),
    "revisions_without_items": _get(REVISIONS, {"nextCursor": "n"}),
    "revisions_unknown_state": _get(REVISIONS, {"items": [{**REVISION, "state": "draft"}]}),
    "revisions_revision_zero": _get(REVISIONS, {"items": [{**REVISION, "revision": 0}]}),
    "revisions_asset_version_zero": _get(REVISIONS, {"items": [{**REVISION, "documentAssetVersion": 0}]}),
    "revisions_negative_size": _get(REVISIONS, {"items": [{**REVISION, "sizeBytes": -1}]}),
    "revisions_without_hash": _get(REVISIONS, {"items": [_without(REVISION, "contentHash")]}),
    "revisions_cursor_number": _get(REVISIONS, {"items": [], "nextCursor": 7}),
    "chunks_null": _get(CHUNKS, None),
    "chunks_without_items": _get(CHUNKS, {}),
    "chunks_unknown_kind": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "kind": "audio"}]}),
    "chunks_kind_null": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "kind": None}]}),
    "chunks_negative_ordinal": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "ordinal": -1}]}),
    "chunks_revision_zero_in_reply": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "documentRevision": 0}]}),
    "chunks_without_text": _get(CHUNKS, {"items": [_without(CHUNK_REPLY, "text")]}),
    "chunks_enabled_text": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "enabled": "maybe"}]}),
    "chunks_enabled_word": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "enabled": "yes"}]}),
    "chunks_metadata_list": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "userMetadata": []}]}),
    "chunks_parse_elements_null": _get(CHUNKS, {"items": [{**CHUNK_REPLY, "parseElementIds": None}]}),
    "chunk_null": _get(CHUNK, None),
    "chunk_list": _get(CHUNK, [CHUNK_REPLY]),
    "chunk_without_id": _get(CHUNK, _without(CHUNK_REPLY, "id")),
    "chunk_negative_tokens": _get(CHUNK, {**CHUNK_REPLY, "tokenCount": -1}),
    "chunk_token_count_text": _get(CHUNK, {**CHUNK_REPLY, "tokenCount": "8"}),
}

# One request per route, for the failures every route shares.
ROUTES: dict[str, ConsoleCase] = {
    "outline": _get(OUTLINE, OUTLINE_REPLY),
    "manifest": _get(MANIFEST, MANIFEST_REPLY),
    "asset": _asset("figure:1"),
    "revisions": _get(REVISIONS, REVISION_PAGE),
    "chunks": _get(CHUNKS, CHUNK_PAGE),
    "chunk": _get(CHUNK, CHUNK_REPLY),
}


def _cases() -> Iterator[tuple[str, ConsoleCase]]:
    for group, table in (
        ("success", SUCCESS),
        ("not_found", NOT_FOUND),
        ("storage", STORAGE),
        ("invalid_input", INVALID_INPUT),
        ("bad_reply", BAD_REPLY),
    ):
        for name, case in table.items():
            yield f"{group}/{name}", case
    for route, case in ROUTES.items():
        for name, issuer_error in ISSUER_ERRORS.items():
            yield f"issuer_error/{route}/{name}", replace(case, issuer_error=issuer_error)
        for name, remote_error in REMOTE_ERRORS.items():
            yield f"remote_error/{route}/{name}", replace(case, remote_error=remote_error)
        yield f"feature_off/{route}", replace(case, enabled=False)
        yield f"rate_limited/{route}", replace(case, rate_limited=True)


CASES: dict[str, ConsoleCase] = dict(_cases())
