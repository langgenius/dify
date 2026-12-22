from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO

from extensions.ext_storage import storage
from libs.archive_storage import get_export_storage
from services.retention.log_export_task import LogExportDownload, LogExportFileNotFoundError
from services.system_feature_service import SystemFeatureService


def store_log_export_csv(
    storage_key: str, write_csv: Callable[[TextIO], int], *, use_archive_storage: bool = False
) -> int:
    """Write and upload a UTF-8 CSV, returning the row count only after a successful upload.

    The CLI uses the configured storage. Cloud Console exports use the archive export bucket.
    """
    with TemporaryDirectory() as directory:
        path = Path(directory) / "logs.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            row_count = write_csv(output)
        if use_archive_storage:
            get_export_storage().upload_file(storage_key, str(path))
        else:
            storage.save_from_path(storage_key, path)
        return row_count


def store_console_log_export_csv(storage_key: str, write_csv: Callable[[TextIO], int]) -> int:
    """Upload a Console CSV to the same storage that serves its download."""
    return store_log_export_csv(
        storage_key, write_csv, use_archive_storage=SystemFeatureService.use_archive_storage_for_log_export()
    )


def open_log_export_csv(storage_key: str, expires_in: int, filename: str) -> LogExportDownload:
    """Sign a Cloud archive export download or stream the CSV from configured storage."""
    if SystemFeatureService.use_archive_storage_for_log_export():
        return get_export_storage().generate_presigned_url(
            storage_key, expires_in=expires_in, filename=filename, content_type="text/csv; charset=utf-8"
        )

    # Read the first chunk before sending headers so a missing CSV can return a 404.
    try:
        stream = storage.load(storage_key, stream=True)
        return next(stream), stream
    except (FileNotFoundError, StopIteration) as exc:
        raise LogExportFileNotFoundError() from exc
