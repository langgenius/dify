"""Query image previews: what a preview adds to an image and when previews are loaded."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from services.knowledge_fs.query_image_previews.contracts import QueryImage, QueryImagePreview, with_previews

PREVIEW = QueryImagePreview(name="diagram.png", mime_type="image/png", byte_size=2048, preview_url="https://f/1")


@dataclass
class RecordingPreviews:
    known: dict[str, QueryImagePreview]
    requests: list[tuple[str, str, list[str]]] = field(default_factory=list)

    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        self.requests.append((workspace_id, account_id, list(upload_file_ids)))
        return self.known


def test_preview_fills_what_the_run_did_not_record() -> None:
    shown = QueryImage(upload_file_id="file-1").with_preview(PREVIEW)

    assert shown == QueryImage(
        upload_file_id="file-1", byte_size=2048, mime_type="image/png", name="diagram.png", preview_url="https://f/1"
    )


def test_size_and_type_recorded_by_the_run_are_kept() -> None:
    recorded = QueryImage(upload_file_id="file-1", byte_size=0, mime_type="image/jpeg", name="old", preview_url="old")

    shown = recorded.with_preview(PREVIEW)

    assert (shown.byte_size, shown.mime_type) == (0, "image/jpeg")
    assert (shown.name, shown.preview_url) == ("diagram.png", "https://f/1")


def test_previews_are_loaded_once_for_all_images_in_order() -> None:
    previews = RecordingPreviews(known={"file-1": PREVIEW})
    gone = QueryImage(upload_file_id="file-2", name="stale")
    images = [QueryImage(upload_file_id="file-1"), gone, QueryImage(upload_file_id="file-1")]

    shown = with_previews(images, previews=previews, workspace_id="ws-1", account_id="account-1")

    assert previews.requests == [("ws-1", "account-1", ["file-1", "file-2", "file-1"])]
    assert [image.preview_url for image in shown] == ["https://f/1", None, "https://f/1"]
    assert shown[1] is gone


def test_nothing_is_loaded_without_images() -> None:
    previews = RecordingPreviews(known={})

    assert with_previews([], previews=previews, workspace_id="ws-1", account_id="account-1") == ()
    assert previews.requests == []
