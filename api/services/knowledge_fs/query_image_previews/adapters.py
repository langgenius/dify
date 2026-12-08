"""Query image previews read from the files uploaded to Dify."""

from collections.abc import Mapping, Sequence

from sqlalchemy.orm import Session, sessionmaker

from services.knowledge_fs.query_image_previews.contracts import QueryImagePreview
from services.knowledge_fs.query_images import load_query_image_previews


class UploadedQueryImagePreviews:
    """Previews of the files uploaded to Dify, read through ``session_maker``."""

    def __init__(self, *, session_maker: sessionmaker[Session]) -> None:
        self._session_maker = session_maker

    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        stored = load_query_image_previews(
            session_maker=self._session_maker,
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
