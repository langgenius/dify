"""Recognized knowledge file upload sources shared by admission and upload handling."""

from enum import StrEnum
from typing import Self

from flask import request


class FileUploadSource(StrEnum):
    DATASETS = "datasets"
    KNOWLEDGE_PIPELINE = "knowledge_pipeline"

    @classmethod
    def from_request(cls) -> Self | None:
        """Prefer a nonempty query source, and treat unrecognized sources as general uploads."""
        try:
            return cls(request.args.get("source") or request.form.get("source", ""))
        except ValueError:
            return None
