"""Client-safe DTOs for the editable transcript layer."""

from pathlib import PurePosixPath
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_validator


class DifyTranscriptLayerConfig(BaseModel):
    """Fixed workspace transcript file plus the shell that can read and write it."""

    shell: str | None = None
    path: str = ".dify_transcript.json"

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        """Keep transcript I/O inside the session workspace."""
        candidate = PurePosixPath(value)
        if not value or candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError("transcript path must be a relative workspace path")
        return value


class DifyTranscriptRuntimeState(BaseModel):
    """Hashes and counts needed to detect edits without trusting the file."""

    last_saved_hash: str | None = None
    last_saved_item_count: int = 0
    last_notified_hash: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", validate_assignment=True)


__all__ = ["DifyTranscriptLayerConfig", "DifyTranscriptRuntimeState"]
