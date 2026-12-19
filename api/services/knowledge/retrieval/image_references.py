"""Run-scoped bridge between canonical retrieval hits, Agent App display and model input.

The cache remembers which attachment was selected, not a durable access decision. Never
replay a preview URL or grant unrelated file operations access to a knowledge upload.
"""

import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass
from itertools import islice

from dify_agent.layers.read_media import MAX_VISION_BYTES, VISION_MIME_TYPES, normalize_media_mime
from pydantic import BaseModel, ConfigDict, ValidationError
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from configs import dify_config
from constants import IMAGE_EXTENSIONS
from core.db.session_factory import session_factory
from core.workflow.file_reference import build_file_reference
from extensions.ext_redis import redis_client
from graphon.file import File, FileTransferMethod, FileType
from repositories.knowledge.segment_query_repository import SEGMENT_FILE_LINK, get_retrieved_image
from services.entities.agent_llm_inner import AgentLLMInvokeCaller
from services.knowledge.entities.inner_retrieval import InnerKnowledgeRetrieveCaller, InnerKnowledgeSource
from services.knowledge.entities.retrieval import RetrievedAttachment, Source

logger = logging.getLogger(__name__)
type KnowledgeImageCaller = InnerKnowledgeRetrieveCaller | AgentLLMInvokeCaller
_MAX_IMAGES_PER_RETRIEVAL = 8
# The importer may prepend FILES_URL including a deployment path. Only start scanning
# a prefix at a token boundary, not at every slash in a long, unrelated URL.
_IMAGE_LOCATION = re.compile(
    r"(?:!\[(?P<caption>[^\[\]\n]*)\]\()?"
    r"""(?:(?<![^\s("'<])(?:(?i:https?://)|/)[^\s()<>?#"']*?)?""" + SEGMENT_FILE_LINK.pattern + r"(?(caption)\))"
)


class _Hit(BaseModel):
    """Persist only the bound identifiers, never a storage locator or signed URL."""

    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1)
    dataset_id: str
    document_id: str
    segment_id: str
    upload_id: str


@dataclass(frozen=True, slots=True)
class KnowledgeImageInfo:
    """A managed image and any explicitly supplied source labels, not inferred hit positions."""

    file: File
    page: str | None = None
    caption: str | None = None


def _cache_key(caller: KnowledgeImageCaller, reference: str) -> str:
    """Given a trusted run, bind the handle to its complete identity without exposing it in cache keys."""
    scope = (
        caller.tenant_id,
        caller.app_id,
        caller.user_from,
        caller.user_id,
        caller.conversation_id,
        caller.agent_run_id,
        reference,
    )
    return "agent:knowledge-image:" + hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def _supported_image(mime_type: str | None, size: int) -> bool:
    """Accept only recorded image MIME types and sizes supported by read_media, never filename guesses."""
    return normalize_media_mime(mime_type) in VISION_MIME_TYPES and 0 < size <= MAX_VISION_BYTES


def _display_name(name: str, key: str | None) -> str:
    """Retain ordinary filenames, never the internal key or path used as an extracted image's name."""
    return "Image" if not name.strip() or name == key or "/" in name or "\\" in name else name


def _image_text(text: str, bound: dict[str, str | None]) -> tuple[str, dict[str, str]]:
    """Remove only bound preview locations and associate useful alt text by upload ID, not attachment order."""
    captions: dict[str, str] = {}

    def redact(match: re.Match[str]) -> str:
        upload_id = (match["upload"] or "").lower()
        if upload_id not in bound:
            return match.group()
        caption = (match["caption"] or "").strip()
        if caption == bound[upload_id] or "image_files/" in caption or "/files/" in caption:
            return "Image"
        if caption and caption.casefold() != "image":
            captions.setdefault(upload_id, caption[:255])
        return caption

    return _IMAGE_LOCATION.sub(redact, text), captions


def _agent_source(source: Source, keys: dict[str, str]) -> InnerKnowledgeSource:
    """Remove private names and preview locations before text enters observations or saved history."""
    result = InnerKnowledgeSource.model_validate(source)
    # Legacy uploads with no MIME can still have a signed preview. Only redact by extension; never grant by it.
    images = {
        f["id"].lower(): f
        for f in result.files or ()
        if normalize_media_mime(f["mime_type"]).startswith("image/")
        or f["extension"].lstrip(".").lower() in IMAGE_EXTENSIONS
    }
    if not images:
        return result
    bound = {upload_id: keys.get(upload_id) for upload_id in images}
    captions: dict[str, str] = {}
    if result.content:
        result.content, captions = _image_text(result.content, bound)
    if result.summary:
        result.summary, _ = _image_text(result.summary, bound)
    for upload_id, attachment in images.items():
        attachment["name"] = captions.get(upload_id) or _display_name(attachment["name"], bound[upload_id])
    return result


def issue_knowledge_image_references(
    caller: KnowledgeImageCaller,
    sources: list[Source],
    attachments: tuple[RetrievedAttachment, ...] = (),
) -> list[InnerKnowledgeSource]:
    """Project finalized, owner-checked hits with bounded expiring handles for this run only.

    Missing run context or cache failures leave the retrieved text and original sources intact.
    """
    keys = {attachment.id.lower(): attachment.storage_key for attachment in attachments}
    results = [_agent_source(source, keys) for source in sources]
    ttl = min(dify_config.FILES_ACCESS_TIMEOUT, 300)
    if not caller.agent_run_id or not caller.conversation_id or ttl <= 0:
        return results
    candidates = (
        (source.metadata, attachment)
        for source in results
        if source.metadata.data_source_type != "external"
        for attachment in source.files or ()
        if _supported_image(attachment["mime_type"], attachment["size"])
    )
    try:
        for metadata, attachment in islice(candidates, _MAX_IMAGES_PER_RETRIEVAL):
            if metadata.segment_id and metadata.dataset_id and metadata.document_id and attachment["id"]:
                hit = _Hit(
                    dataset_id=metadata.dataset_id,
                    document_id=metadata.document_id,
                    segment_id=metadata.segment_id,
                    upload_id=attachment["id"],
                )
                reference = secrets.token_urlsafe(16)
                if redis_client.set(_cache_key(caller, reference), hit.model_dump_json(), ex=ttl, nx=True):
                    attachment["knowledge_ref"] = reference
    except (RedisError, RuntimeError):
        logger.warning("Knowledge image references unavailable for this retrieval")
    return results


def resolve_knowledge_image_info(*, caller: KnowledgeImageCaller, reference: str) -> KnowledgeImageInfo | None:
    """Resolve a handle for a trusted caller only while the current hit and upload remain eligible.

    Missing, expired, out-of-scope and revoked handles all yield None, without altering file grants.
    """
    if not caller.agent_run_id or not caller.conversation_id or not re.fullmatch(r"[a-zA-Z0-9_-]{22}", reference):
        return None
    try:
        value = redis_client.get(_cache_key(caller, reference))
        if value is None:
            return None
        hit = _Hit.model_validate_json(value)
        with session_factory.create_session() as session:
            row = get_retrieved_image(
                session,
                tenant_id=caller.tenant_id,
                app_id=caller.app_id,
                dataset_id=hit.dataset_id,
                document_id=hit.document_id,
                segment_id=hit.segment_id,
                upload_id=hit.upload_id,
            )
            if row is None:
                return None
            upload, content, metadata = row
            if not upload.key or not _supported_image(upload.mime_type, upload.size):
                return None
            file = File(
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                reference=build_file_reference(record_id=upload.id),
                storage_key=upload.key,
                filename=_display_name(upload.name, upload.key),
                extension="." + upload.extension.lstrip("."),
                mime_type=normalize_media_mime(upload.mime_type),
                size=upload.size,
            )
            labels = metadata if isinstance(metadata, dict) else {}
            page = labels.get("page", labels.get("page_number"))
            _, captions = _image_text(content, {upload.id.lower(): upload.key})
            caption = captions.get(upload.id.lower()) or labels.get("caption")
            return KnowledgeImageInfo(
                file=file,
                page=str(page) if isinstance(page, str | int) and not isinstance(page, bool) else None,
                caption=caption if isinstance(caption, str) else None,
            )
    except (RedisError, RuntimeError, SQLAlchemyError, ValidationError):
        logger.warning("Could not resolve a knowledge image")
        return None


def resolve_knowledge_image(*, caller: KnowledgeImageCaller, reference: str) -> File | None:
    """Return the authorized image for a model request, or None on the same denials as display."""
    info = resolve_knowledge_image_info(caller=caller, reference=reference)
    return info.file if info is not None else None
