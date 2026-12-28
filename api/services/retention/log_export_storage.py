import base64
import hashlib
import hmac
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO
from urllib.parse import urlencode

from configs import dify_config
from extensions.ext_storage import storage
from libs.archive_storage import get_export_storage
from libs.datetime_utils import utc_now
from services.retention.log_export_task import (
    LogExportCsvStream,
    LogExportDownloadLink,
    LogExportFileNotFoundError,
    LogExportKind,
)
from services.system_feature_service import SystemFeatureService

_CLOUD_LOG_EXPORT_DOWNLOAD_URL_TTL_SECONDS = 300
_SELF_HOSTED_LOG_EXPORT_DOWNLOAD_URL_TTL_SECONDS = 60
_LOG_EXPORT_FILE_SIGNING_DOMAIN = "log-export-file"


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


def _log_export_signature_payload(
    *,
    workspace_id: str,
    export_kind: LogExportKind,
    app_id: str,
    task_id: str,
    expires: int,
    nonce: str,
) -> str:
    return f"{_LOG_EXPORT_FILE_SIGNING_DOMAIN}|{workspace_id}|{export_kind.value}|{app_id}|{task_id}|{expires}|{nonce}"


def _compute_log_export_signature(payload: str, secret_key: str) -> str:
    digest = hmac.new(secret_key.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode()


def sign_log_export_file_url(
    *,
    workspace_id: str,
    export_kind: LogExportKind,
    app_id: str,
    task_id: str,
    expires_in: int,
) -> LogExportDownloadLink:
    """Sign a short-lived, cookie-free `/files/log-exports/...` URL without exposing storage keys."""
    expires_ts = int((utc_now() + timedelta(seconds=expires_in)).timestamp())
    expires_at = datetime.fromtimestamp(expires_ts, tz=UTC)
    nonce = os.urandom(16).hex()
    payload = _log_export_signature_payload(
        workspace_id=workspace_id,
        export_kind=export_kind,
        app_id=app_id,
        task_id=task_id,
        expires=expires_ts,
        nonce=nonce,
    )
    sign = _compute_log_export_signature(payload, dify_config.SECRET_KEY)
    query = urlencode(
        {
            "workspace_id": workspace_id,
            "app_id": app_id,
            "expires": str(expires_ts),
            "nonce": nonce,
            "sign": sign,
        }
    )
    # Always return a relative `/files/...` path so the browser resolves it against the same API
    # origin it just used to request this URL (avoiding unreachable internal FILES_URL hosts and
    # CSP `frame-src` mismatches when downloads run inside a hidden iframe).
    download_url = f"/files/log-exports/{export_kind.value}/{task_id}?{query}"
    return LogExportDownloadLink(download_url=download_url, expires_at=expires_at)


def verify_log_export_file_signature(
    *,
    workspace_id: str,
    export_kind: LogExportKind,
    app_id: str,
    task_id: str,
    expires: str,
    nonce: str,
    sign: str,
) -> bool:
    """Verify the domain-isolated HMAC signature and expiry for a self-hosted log export download."""
    secret_key = dify_config.SECRET_KEY
    if not secret_key or not nonce or not sign:
        return False
    try:
        expires_ts = int(expires)
    except ValueError:
        return False
    if str(expires_ts) != expires:
        return False

    payload = _log_export_signature_payload(
        workspace_id=workspace_id,
        export_kind=export_kind,
        app_id=app_id,
        task_id=task_id,
        expires=expires_ts,
        nonce=nonce,
    )
    expected = _compute_log_export_signature(payload, secret_key)
    if not hmac.compare_digest(sign.encode(), expected.encode()):
        return False
    return expires_ts >= int(utc_now().timestamp())


def issue_log_export_download_url(
    *,
    storage_key: str,
    tenant_id: str,
    export_kind: LogExportKind,
    app_id: str,
    task_id: str,
    remaining_seconds: int,
    filename: str,
) -> LogExportDownloadLink:
    """Issue a Cloud pre-signed object storage URL or a self-hosted HMAC file delivery URL."""
    if SystemFeatureService.use_archive_storage_for_log_export():
        export_storage = get_export_storage()
        if not export_storage.object_exists(storage_key):
            raise LogExportFileNotFoundError()
        ttl = min(_CLOUD_LOG_EXPORT_DOWNLOAD_URL_TTL_SECONDS, remaining_seconds)
        download_url = export_storage.generate_presigned_url(
            storage_key, expires_in=ttl, filename=filename, content_type="text/csv; charset=utf-8"
        )
        return LogExportDownloadLink(download_url=download_url, expires_at=utc_now() + timedelta(seconds=ttl))

    if not storage.exists_for_read(storage_key):
        raise LogExportFileNotFoundError()
    ttl = min(_SELF_HOSTED_LOG_EXPORT_DOWNLOAD_URL_TTL_SECONDS, remaining_seconds)
    return sign_log_export_file_url(
        workspace_id=tenant_id,
        export_kind=export_kind,
        app_id=app_id,
        task_id=task_id,
        expires_in=ttl,
    )


def open_log_export_csv_stream(storage_key: str) -> LogExportCsvStream:
    """Read the first chunk before sending headers so a missing CSV returns 404."""
    try:
        stream = storage.load(storage_key, stream=True)
        return next(stream), stream
    except (FileNotFoundError, StopIteration) as exc:
        raise LogExportFileNotFoundError() from exc
