"""Query image previews read from Dify's uploaded files."""

from collections.abc import Sequence

from services.knowledge_fs.query_image_files import KnowledgeFSQueryImagePreview
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.query_image_previews.contracts import QueryImagePreview


class _StoredPreviews:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str, list[str]]] = []

    def load_previews(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> dict[str, KnowledgeFSQueryImagePreview]:
        self.asked.append((tenant_id, account_id, list(upload_file_ids)))
        return {
            "file-1": KnowledgeFSQueryImagePreview(
                upload_file_id="file-1", name="diagram.png", mime_type=None, byte_size=7, preview_url="https://f/1"
            )
        }


def test_previews_of_owned_files_are_returned_by_file_id() -> None:
    stored = _StoredPreviews()

    previews = UploadedQueryImagePreviews(files=stored).load(
        workspace_id="ws-1", account_id="account-1", upload_file_ids=["file-1", "file-2"]
    )

    assert stored.asked == [("ws-1", "account-1", ["file-1", "file-2"])]
    assert previews == {
        "file-1": QueryImagePreview(name="diagram.png", mime_type=None, byte_size=7, preview_url="https://f/1")
    }
