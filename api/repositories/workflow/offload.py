"""Upload capability consumed by workflow payload persistence."""

from typing import Protocol


class UploadedPayload(Protocol):
    @property
    def id(self) -> str: ...


class WorkflowOffloadUploader(Protocol):
    def __call__(self, *, filename: str, content: bytes) -> UploadedPayload: ...
