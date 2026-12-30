"""Materialized dataset read contracts, independent of persistence and HTTP.

Timestamps remain datetimes until transport serialization. JSON configuration
objects retain their stored keys; this boundary does not apply response defaults.
"""

from __future__ import annotations

import base64
import mimetypes
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import NamedTuple, NotRequired, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError

from constants import IMAGE_EXTENSIONS


class DatasetIconInfo(BaseModel):
    """Stored knowledge-base icon metadata, preserving unknown legacy keys."""

    model_config = ConfigDict(extra="allow")

    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None

    @classmethod
    def from_stored(cls, raw: object) -> DatasetIconInfo | None:
        try:
            return cls.model_validate(raw)
        except ValidationError:
            return None

    @property
    def image_file_id(self) -> str | None:
        if self.icon_type != "image" or not isinstance(self.icon, str) or not self.icon:
            return None
        try:
            return str(UUID(self.icon))
        except ValueError:
            return None

    def with_icon_url(self, icon_url: str | None) -> DatasetIconInfo:
        return self.model_copy(update={"icon_url": icon_url})

    def stored(self) -> dict[str, JsonValue]:
        return self.model_dump(exclude_unset=True)


_DATASET_ICON_MAPPING_ADAPTER = TypeAdapter(dict[str, JsonValue])


def stored_dataset_icon_info(raw: object) -> dict[str, JsonValue] | None:
    """Return a JSON mapping for legacy icon payloads; None means no stored icon."""
    if raw is None:
        return None
    try:
        return _DATASET_ICON_MAPPING_ADAPTER.validate_python(raw)
    except ValidationError:
        return None


class LegacyDatasetIcon(NamedTuple):
    """Malformed legacy icon JSON retained verbatim because it cannot be typed."""

    payload: dict[str, JsonValue]


type MaterializedDatasetIcon = DatasetIconInfo | LegacyDatasetIcon


def dataset_icon_payload(icon: MaterializedDatasetIcon | None) -> dict[str, JsonValue] | None:
    """Serialize a materialized icon for the response contract."""
    if icon is None:
        return None
    if isinstance(icon, LegacyDatasetIcon):
        return icon.payload
    return icon.stored()


class DatasetIconUpload(NamedTuple):
    key: str
    name: str
    extension: str
    mime_type: str | None


def is_previewable_icon_extension(extension: str | None) -> bool:
    return extension is not None and extension.lower() in IMAGE_EXTENSIONS


def _icon_upload_mime_type(upload: DatasetIconUpload) -> str | None:
    if isinstance(upload.mime_type, str):
        mime_type = upload.mime_type.split(";", 1)[0].strip().lower()
        if mime_type.startswith("image/"):
            return mime_type
    guessed = mimetypes.guess_type(upload.name)[0]
    if guessed is not None and guessed.startswith("image/"):
        return guessed
    extension = upload.extension.lower()
    if extension in IMAGE_EXTENSIONS:
        return {"jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml"}.get(extension, f"image/{extension}")
    return None


def portable_icon_info(
    icon_info: object,
    upload: DatasetIconUpload | None,
    *,
    load_bytes: Callable[[str], bytes],
) -> dict[str, JsonValue] | None:
    """Return icon metadata with durable image bytes inlined for DSL export."""
    stored = stored_dataset_icon_info(icon_info)
    if upload is None or stored is None:
        return stored
    mime_type = _icon_upload_mime_type(upload)
    if mime_type is None:
        return stored
    encoded = base64.b64encode(load_bytes(upload.key)).decode("ascii")
    return {**stored, "icon_url": f"data:{mime_type};base64,{encoded}"}


class DatasetTagRecord(TypedDict):
    id: str
    name: str
    type: str


class DatasetDetailRecord(TypedDict):
    id: str
    name: str
    description: str | None
    provider: str
    permission: str
    data_source_type: str | None
    indexing_technique: str | None
    keyword_number: int | None
    app_count: int
    document_count: int
    word_count: int
    created_by: str
    author_name: str | None
    created_at: datetime
    updated_by: str | None
    updated_at: datetime
    embedding_model: str | None
    embedding_model_provider: str | None
    # None means availability has not been evaluated by the application service.
    embedding_available: bool | None
    retrieval_model_dict: Mapping[str, JsonValue]
    summary_index_setting: Mapping[str, JsonValue] | None
    tags: list[DatasetTagRecord]
    doc_form: str | None
    external_knowledge_info: Mapping[str, JsonValue] | None
    external_retrieval_model: Mapping[str, JsonValue] | None
    doc_metadata: Sequence[Mapping[str, str]]
    built_in_field_enabled: bool
    pipeline_id: str | None
    runtime_mode: str | None
    chunk_structure: str | None
    icon_info: Mapping[str, JsonValue] | None
    is_published: bool
    total_documents: int
    total_available_documents: int
    enable_api: bool
    is_multimodal: bool
    permission_keys: list[str]
    maintainer: str | None
    # Detail/create responses may omit membership or explicitly return null;
    # listing and updates materialize a list, including an empty one.
    partial_member_list: NotRequired[list[str] | None]
    # Listing attaches Classic-to-Agent knowledge base upgrade availability.
    knowledge_fs_upgrade: NotRequired[Mapping[str, JsonValue]]


class DatasetPage(TypedDict):
    data: list[DatasetDetailRecord]
    has_more: bool
    total: int
    page: int
    limit: int


class DatasetCleanupRecord(NamedTuple):
    """Dataset state needed to schedule index cleanup after the row is deleted."""

    id: str
    workspace_id: str
    indexing_technique: str | None
    index_struct: str | None
    collection_binding_id: str | None
    # None means neither the dataset nor any of its documents declares a form.
    doc_form: str | None
    pipeline_id: str | None
