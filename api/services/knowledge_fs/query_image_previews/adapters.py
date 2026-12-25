"""Query image previews read from the files uploaded to Dify."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from pydantic import Field

from services.knowledge_fs.query_image_files import KnowledgeFSQueryImagePreview
from services.knowledge_fs.query_image_previews.contracts import QueryImagePreview
from services.knowledge_fs.remote_replies import KnowledgeFSReply


class QueryImagePreviewFiles(Protocol):
    """Reads previews of the uploaded files that query images name."""

    def load_previews(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, KnowledgeFSQueryImagePreview]: ...


class UploadedQueryImagePreviews:
    """Previews of the files uploaded to Dify."""

    def __init__(self, *, files: QueryImagePreviewFiles) -> None:
        self._files = files

    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        stored = self._files.load_previews(
            tenant_id=workspace_id,
            account_id=account_id,
            upload_file_ids=upload_file_ids,
        )
        return {
            upload_file_id: QueryImagePreview(
                name=preview.name,
                mime_type=preview.mime_type,
                byte_size=preview.byte_size,
                preview_url=preview.preview_url,
            )
            for upload_file_id, preview in stored.items()
        }


class QueryImageReply(KnowledgeFSReply):
    """A query image as a KnowledgeFS reply names it; quality traces and research tasks both carry them."""

    upload_file_id: str
    byte_size: int | None = Field(default=None, ge=0)
    mime_type: str | None = None
    name: str | None = None
    preview_url: str | None = Field(default=None, validation_alias="preview_url")
