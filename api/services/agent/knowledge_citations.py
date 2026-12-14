"""Project trusted runtime evidence into chat citations and user-facing answers."""

import re
import string
from collections.abc import Mapping

from dify_agent.protocol.knowledge_fs import KnowledgeFsCitation
from markdown_it import MarkdownIt
from pydantic import ValidationError

from core.app.entities.app_invoke_entities import DifyRunContext
from graphon.file.helpers import get_signed_file_url
from services.knowledge.entities.citation import RetrievalSourceMetadata
from services.knowledge.entities.inner_retrieval import InnerKnowledgeRetrieveCaller
from services.knowledge.retrieval.image_references import resolve_knowledge_image_info

_IMAGE_PREFIX = "[[knowledge-image:"
_IMAGE_MARKER = re.compile(re.escape(_IMAGE_PREFIX) + r"([A-Za-z0-9_-]{22})\]\]")
_MAX_IMAGES_PER_ANSWER = 8
# Escape Markdown, raw HTML and math syntax before the web client's preprocessors run.
_ESCAPE_LABEL = str.maketrans({c: f"&#{ord(c)};" for c in string.punctuation if c != "."})


def split_knowledge_image_delta(text: str) -> tuple[str, str]:
    """Hide handles in provisional text; only the terminal answer resolves and signs images.

    Feed the previous remainder plus each new delta. Return visible text and at most
    one incomplete marker; flush any remaining literal text at the segment boundary.
    """
    if "[" not in text:
        return text, ""
    visible = _IMAGE_MARKER.sub("", text)
    # A partial marker can have a 22-character handle and at most one closing bracket.
    start = visible.rfind("[[", -len(_IMAGE_PREFIX) - 22 - 1)
    if start != -1:
        tail = visible[start:]
        if _IMAGE_PREFIX.startswith(tail) or tail.startswith(_IMAGE_PREFIX):
            return visible[:start], tail
    return (visible[:-1], "[") if visible.endswith("[") else (visible, "")


def _image_markdown(caller: InnerKnowledgeRetrieveCaller, reference: str) -> str:
    """Sign only a currently authorized upload; unavailable images leave the rest of the answer usable."""
    info = resolve_knowledge_image_info(caller=caller, reference=reference)
    if info is None or not info.file.related_id:
        return "Image unavailable"
    try:
        url = get_signed_file_url(info.file.related_id)
    except ValueError:
        return "Image unavailable"
    name = (info.caption or "").strip() or info.file.filename or "Image"
    caption = " ".join(name.split())[:512].translate(_ESCAPE_LABEL)
    page = " ".join((info.page or "").split())[:32].translate(_ESCAPE_LABEL)
    label = f"{caption} (p. {page})" if page else caption
    return f"\n![{caption}]({url})\n\n{label}\n"


def render_knowledge_images(answer: str, *, context: DifyRunContext, conversation_id: str, run_id: str) -> str:
    """Expand standalone selections for this Agent App run only in its final display text.

    Leave ordinary text and code examples alone. Bound lookups, including misses, and
    never copy a URL supplied by the model or by an attachment into generated markup.
    """
    if _IMAGE_PREFIX not in answer:
        return answer
    caller = InnerKnowledgeRetrieveCaller(
        tenant_id=context.tenant_id,
        app_id=context.app_id,
        user_id=context.user_id,
        user_from=context.user_from.value,
        invoke_from=context.invoke_from,
        conversation_id=conversation_id,
        agent_run_id=run_id,
    )
    lines = answer.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    seen: set[str] = set()
    # Query only top-level text, not code fences, inline code or link labels.
    # Underscores in a token are data, never Markdown emphasis.
    for block in MarkdownIt().disable("emphasis").parse(answer):
        if block.type == "inline" and block.level == 1 and block.map:
            plain_text = {
                part.content.strip() for part in block.children or () if part.type == "text" and part.level == 0
            }
            for index in range(*block.map):
                marker = lines[index].strip()
                if marker in plain_text and (match := _IMAGE_MARKER.fullmatch(marker)):
                    reference = match[1]
                    lines[index] = ""
                    if reference not in seen and len(seen) < _MAX_IMAGES_PER_ANSWER:
                        seen.add(reference)
                        lines[index] = _image_markdown(caller, reference)
    return "\n".join(lines)


def knowledge_sources_from_tool_part(part: object) -> list[RetrievalSourceMetadata]:
    if not isinstance(part, dict) or part.get("part_kind") != "tool-return":
        return []
    metadata = part.get("metadata")
    if not isinstance(metadata, dict) or not isinstance(metadata.get("knowledge_fs_citations"), list):
        return []
    content = part.get("content")
    results = content.get("knowledge_results", []) if isinstance(content, dict) else []
    text_by_receipt: dict[str, str] = {}
    for result in results if isinstance(results, list) else []:
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            continue
        items = data.get("items", []) if "items" in data else [data]
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and isinstance(item.get("receipt_id"), str) and isinstance(item.get("text"), str):
                text_by_receipt[item["receipt_id"]] = item["text"][:4096]
    sources = []
    seen = set()
    for raw in metadata["knowledge_fs_citations"][:100]:
        try:
            citation = KnowledgeFsCitation.model_validate(raw)
        except ValidationError:
            continue
        if citation.id in seen:
            continue
        seen.add(citation.id)
        sources.append(
            RetrievalSourceMetadata(
                dataset_id=citation.control_space_id,
                dataset_name=citation.space_name,
                document_id=citation.document_asset_id,
                document_asset_id=citation.document_asset_id,
                document_version=citation.document_version,
                document_name=citation.document_title or citation.document_asset_id,
                segment_id=citation.node_id,
                index_node_hash=citation.artifact_hash,
                data_source_type="knowledge_fs",
                retriever_from="agent_knowledge_fs_cli",
                content=text_by_receipt.get(citation.id, ""),
                page=citation.page_number,
                knowledge_fs_citation=citation,
            )
        )
    return sources


def knowledge_sources_from_stream_event(data: object) -> list[RetrievalSourceMetadata]:
    if not isinstance(data, Mapping) or data.get("event_kind") != "function_tool_result":
        return []
    # PydanticAI serializes FunctionToolResultEvent under `part`; retain the
    # normalized adapter's `result` alias for older recorded events as well.
    return knowledge_sources_from_tool_part(data.get("part") or data.get("result"))
