"""Query images of a recorded retrieval run and what the console needs to show them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol


@dataclass(frozen=True, slots=True)
class QueryImagePreview:
    """Display data of one stored query image and a short-lived signed URL to it."""

    name: str
    mime_type: str | None
    byte_size: int
    preview_url: str


@dataclass(frozen=True, slots=True)
class QueryImage:
    """One image a retrieval run was asked with.

    KnowledgeFS keeps the file reference and, at most, its size and type. ``name`` and
    ``preview_url`` are ``None`` until a preview is attached, and stay ``None`` for a file the
    reader can no longer see.
    """

    upload_file_id: str
    byte_size: int | None = None
    mime_type: str | None = None
    name: str | None = None
    preview_url: str | None = None

    def with_preview(self, preview: QueryImagePreview) -> "QueryImage":
        """Return the image with the preview's name and URL; size and type recorded by the run are kept."""
        return replace(
            self,
            name=preview.name,
            mime_type=self.mime_type or preview.mime_type,
            byte_size=self.byte_size if self.byte_size is not None else preview.byte_size,
            preview_url=preview.preview_url,
        )


class QueryImagePreviews(Protocol):
    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        """Return a preview by file id for each file of the workspace the account still owns.

        Files that were deleted or belong to someone else are left out.
        """
        ...


def with_previews(
    images: Sequence[QueryImage], *, previews: QueryImagePreviews, workspace_id: str, account_id: str
) -> tuple[QueryImage, ...]:
    """Attach previews to the images, in order; nothing is loaded when there are no images."""
    if not images:
        return ()
    loaded = previews.load(
        workspace_id=workspace_id,
        account_id=account_id,
        upload_file_ids=[image.upload_file_id for image in images],
    )
    return tuple(_shown(image, loaded.get(image.upload_file_id)) for image in images)


def _shown(image: QueryImage, preview: QueryImagePreview | None) -> QueryImage:
    return image if preview is None else image.with_preview(preview)
