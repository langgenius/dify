"""Query image previews read from Dify's uploaded files."""

from collections.abc import Sequence

import pytest
from sqlalchemy.orm import Session, sessionmaker

from services.knowledge_fs.query_image_previews import adapters
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.query_image_previews.contracts import QueryImagePreview
from services.knowledge_fs.query_images import KnowledgeFSQueryImagePreview


def test_previews_of_owned_files_are_returned_by_file_id(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    asked: list[tuple[object, str, str, list[str]]] = []

    def stored(
        *, session_maker: object, tenant_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> dict[str, KnowledgeFSQueryImagePreview]:
        asked.append((session_maker, tenant_id, account_id, list(upload_file_ids)))
        return {
            "file-1": KnowledgeFSQueryImagePreview(
                upload_file_id="file-1", name="diagram.png", mime_type=None, byte_size=7, preview_url="https://f/1"
            )
        }

    monkeypatch.setattr(adapters, "load_query_image_previews", stored)

    previews = UploadedQueryImagePreviews(session_maker=sqlite_session_factory).load(
        workspace_id="ws-1", account_id="account-1", upload_file_ids=["file-1", "file-2"]
    )

    assert asked == [(sqlite_session_factory, "ws-1", "account-1", ["file-1", "file-2"])]
    assert previews == {
        "file-1": QueryImagePreview(name="diagram.png", mime_type=None, byte_size=7, preview_url="https://f/1")
    }
