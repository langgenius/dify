"""When an edit of a source changes what the source imports.

A source remembers what it imports in its metadata. A website source remembers the URLs that
were selected, or, before the first edit, the URLs of its first preview or of its first crawl;
a connector source remembers a hash of each selected document or file. An edit that selects other
content, points the source elsewhere, or changes how the provider fetches content needs a new
import; an edit that selects the same content again only updates the source.

These invariants hold for every decision:

- The kind of content a source imports never changes: a website source stays a website source,
  an online-document source stays one, an online-drive source stays one.
- A source whose last import failed is imported again whatever the edit selects.
- Website URLs are compared after ``normalize_source_url``, as a multiset; their order does not count.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from typing import TypeGuard
from urllib.parse import urlsplit, urlunsplit

from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType

# Metadata of a source that records what it imports. Dify writes these keys; KnowledgeFS keeps them.
PROVIDER_SELECTION_KEY = "__knowledgeFsProviderSelection"
_WEBSITE_SELECTION_KEY = "__knowledgeFsWebsiteSelection"
_WEBSITE_SELECTION_VERSION = 1
_PROVIDER_KIND_KEY = "providerKind"
_PROVIDER_PARAMETERS_KEY = "parameters"
_INITIAL_PREVIEW_KEY = "initialPreview"
_CRAWLED_KEY = "crawled"
# The one metadata key an edit may send without it counting as a content change.
_SYNC_POLICY_KEY = "syncPolicy"


class KnowledgeFSSourceSelectionKind(StrEnum):
    """The kind of content an edit selects for a source."""

    WEBSITE_CRAWL = "website_crawl"
    ONLINE_DOCUMENT = "online_document"
    ONLINE_DRIVE = "online_drive"

    @property
    def provider_kind(self) -> str | None:
        """How a connector source of this kind names its provider in its metadata; ``None`` for websites."""
        match self:
            case KnowledgeFSSourceSelectionKind.ONLINE_DOCUMENT:
                return "online-document"
            case KnowledgeFSSourceSelectionKind.ONLINE_DRIVE:
                return "online-drive"
            case KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL:
                return None


@dataclass(frozen=True, slots=True)
class ContentSelection:
    """What an edit selects: website URLs, or the provider ids of documents or files."""

    kind: KnowledgeFSSourceSelectionKind
    identities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SourceContent:
    """What a source imports today, as KnowledgeFS reports the source."""

    type: KnowledgeFSSourceType
    status: KnowledgeFSSourceStatus
    uri: str
    metadata: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class ContentEdit:
    """The parts of an edit that can change what a source imports; ``None`` leaves a part unchanged."""

    selection: ContentSelection
    uri: str | None
    provider_parameters: Mapping[str, bool | float | str] | None
    metadata: Mapping[str, object] | None


def selects_other_kind(source: SourceContent, selection: ContentSelection) -> bool:
    """Whether ``selection`` is another kind of content than the source is known to import."""
    configured_kind = _configured_kind(source)
    return configured_kind is not None and selection.kind is not configured_kind


def edit_changes_content(source: SourceContent, edit: ContentEdit) -> bool:
    """Whether the edit needs a new import of the source.

    Only meaningful for an edit that selects the kind of content the source imports (see
    ``selects_other_kind``).
    """
    return (
        source.status is KnowledgeFSSourceStatus.ERROR
        or (edit.uri is not None and edit.uri != source.uri)
        or (
            edit.provider_parameters is not None
            and edit.provider_parameters != source.metadata.get(_PROVIDER_PARAMETERS_KEY)
        )
        or (
            edit.metadata is not None
            and any(
                key != _SYNC_POLICY_KEY and value != source.metadata.get(key) for key, value in edit.metadata.items()
            )
        )
        or _selection_changed(source.metadata, edit.selection)
    )


def normalize_source_url(source_url: str) -> str:
    """The identity of a website URL: scheme and host lowercased, default port and trailing slash dropped.

    The query is kept, since it may select content. A value that is not an http(s) URL with a host,
    or whose port is malformed, is only stripped of surrounding whitespace.
    """
    value = source_url.strip()
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or parsed.hostname is None:
        return value
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        return value
    default_port = (parsed.scheme.lower() == "http" and port == 80) or (
        parsed.scheme.lower() == "https" and port == 443
    )
    netloc = host if port is None or default_port else f"{host}:{port}"
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parsed.scheme.lower(), netloc, path, parsed.query, ""))


def _configured_kind(source: SourceContent) -> KnowledgeFSSourceSelectionKind | None:
    """The kind of content the source imports, when its type or metadata tells; ``None`` when unknown."""
    provider_kind = source.metadata.get(_PROVIDER_KIND_KEY)
    if isinstance(provider_kind, str):
        return next(
            (kind for kind in KnowledgeFSSourceSelectionKind if kind.provider_kind == provider_kind),
            None,
        )
    if source.type is KnowledgeFSSourceType.WEB:
        return KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL
    return None


def _selection_changed(metadata: Mapping[str, object], selection: ContentSelection) -> bool:
    if selection.kind is KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL:
        selected = Counter(normalize_source_url(url) for url in selection.identities)
        return selected != Counter(normalize_source_url(url) for url in _imported_urls(metadata))
    marker = metadata.get(PROVIDER_SELECTION_KEY)
    hashes = marker.get("identityHashes") if isinstance(marker, dict) else None
    current = set(hashes) if isinstance(hashes, list) else set()
    return {_identity_hash(selection.kind, item_id) for item_id in selection.identities} != current


def _imported_urls(metadata: Mapping[str, object]) -> Sequence[str]:
    """The URLs a website source imports: its recorded selection, else its first preview, else its crawl."""
    recorded = metadata.get(_WEBSITE_SELECTION_KEY)
    recorded_urls = (
        recorded.get("sourceUrls")
        if isinstance(recorded, dict) and recorded.get("version") == _WEBSITE_SELECTION_VERSION
        else None
    )
    if _is_text_list(recorded_urls):
        return recorded_urls
    preview = metadata.get(_INITIAL_PREVIEW_KEY)
    preview_urls = (
        preview.get("canonicalSourceUrls") or preview.get("requestedSourceUrls") if isinstance(preview, dict) else None
    )
    if _is_text_list(preview_urls):
        return preview_urls
    crawled = metadata.get(_CRAWLED_KEY)
    return list(crawled) if isinstance(crawled, dict) else []


def _is_text_list(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _identity_hash(kind: KnowledgeFSSourceSelectionKind, provider_item_id: str) -> str:
    return sha256(f"{kind.provider_kind}\0{provider_item_id}".encode()).hexdigest()
