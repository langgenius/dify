"""Compatibility imports for workflow file references."""

from dify_runner_core.file_reference import (
    FileReference,
    build_file_reference,
    is_canonical_file_reference,
    parse_file_reference,
    resolve_file_record_id,
    resolve_local_file_record_id,
)

__all__ = [
    "FileReference",
    "build_file_reference",
    "is_canonical_file_reference",
    "parse_file_reference",
    "resolve_file_record_id",
    "resolve_local_file_record_id",
]
