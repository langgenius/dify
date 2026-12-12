"""Verified streaming Parquet I/O for V2 workflow archives and their offloaded node data."""

import hashlib
import re
from collections.abc import Iterator
from contextlib import closing
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from extensions.ext_storage import storage as file_storage
from libs.archive_storage import ArchiveStorage
from models.model import UploadFile
from services.retention.workflow_run.archive_bundle_index import ArchiveBundleTableManifestEntry

OFFLOAD_FILES_TABLE = "workflow_node_execution_files"
_ROW_GROUP_BYTES = 8 * 1024 * 1024


def download_verified_parquet(storage: ArchiveStorage, entry: ArchiveBundleTableManifestEntry, path: Path) -> None:
    """Stream one indexed object to disk and verify its size and checksum before decoding; raise on corruption."""
    checksum = hashlib.md5()
    size = 0
    with path.open("wb") as output, closing(storage.get_object_stream(entry["object_key"])) as chunks:
        for chunk in chunks:
            size += len(chunk)
            if size > entry["size_bytes"]:
                raise ValueError(f"archive object size mismatch for {entry['object_key']}")
            checksum.update(chunk)
            output.write(chunk)
    if size != entry["size_bytes"]:
        raise ValueError(f"archive object size mismatch for {entry['object_key']}")
    if checksum.hexdigest() != entry["checksum"]:
        raise ValueError(f"archive object checksum mismatch for {entry['object_key']}")


def offload_file_ids(rows: list[dict[str, Any]], tenant_id: str) -> set[str]:
    """Return distinct upload IDs only for references owned by the bundle tenant."""
    if any(row["tenant_id"] != tenant_id for row in rows):
        raise ValueError("Offload reference belongs to another tenant")
    return {row["file_id"] for row in rows}


def _validate_upload_key(upload: dict[str, Any], tenant_id: str) -> None:
    """Reject keys outside this tenant's offload directory before reading or writing storage."""
    prefix = f"upload_files/{tenant_id}/"
    key = upload["key"]
    if (
        upload["tenant_id"] != tenant_id
        or not key.startswith(prefix)
        or not re.fullmatch(r"[\w-]+\.json", key.removeprefix(prefix))
    ):
        raise ValueError(f"Invalid archived offload storage key for upload {upload['id']}")


def _validate_content(upload: dict[str, Any], content: bytes) -> None:
    """Require the original byte length and, when recorded, the upload's SHA3-256."""
    if len(content) != upload["size"]:
        raise ValueError(f"Archived content size mismatch for upload {upload['id']}")
    if upload["hash"] is not None and hashlib.sha3_256(content).hexdigest() != upload["hash"]:
        raise ValueError(f"Archived content SHA3-256 mismatch for upload {upload['id']}")


def live_offload_files(
    session: Session, tenant_id: str, file_ids: set[str], *, lock: bool
) -> Iterator[tuple[dict[str, Any], str]]:
    """Read each referenced upload and validate its original bytes before archiving or using a live-only copy."""
    for ids in batched(sorted(file_ids), 500, strict=False):
        stmt = select(*UploadFile.__table__.columns).where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
        if lock:
            stmt = stmt.order_by(UploadFile.id).with_for_update()
        uploads: list[dict[str, Any]] = [dict(row) for row in session.execute(stmt).mappings()]
        missing = set(ids) - {upload["id"] for upload in uploads}
        if missing:
            raise ValueError(f"Missing workflow node offload uploads: {sorted(missing)}")
        for upload in uploads:
            _validate_upload_key(upload, tenant_id)
            try:
                raw = file_storage.load(upload["key"])
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"Missing workflow node offload {upload['id']} at {upload['key']}") from exc
            else:
                _validate_content(upload, raw)
                yield upload, raw.decode("utf-8")


def write_offload_files(
    session: Session, archive: ArchiveStorage | None, prefix: str, tenant_id: str, file_ids: set[str]
) -> ArchiveBundleTableManifestEntry:
    """Pack a nonempty set of referenced uploads. Publish only after every file is present; None previews size."""
    object_key = f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    with TemporaryDirectory() as directory:
        path = Path(directory) / "uploads.parquet"
        rows = live_offload_files(session, tenant_id, file_ids, lock=False)
        entry = pack_offload_files(path, object_key, rows)
        if archive is not None:
            archive.upload_file(object_key, str(path))
        return entry


def pack_offload_files(
    path: Path, object_key: str, rows: Iterator[tuple[dict[str, Any], str]]
) -> ArchiveBundleTableManifestEntry:
    """Encode just the supplied uploads in bounded row groups, returning the metrics of the actual file."""
    # Nullable fields must have the same Arrow type even when the first group has only null values.
    types = {"created_at": pa.timestamp("us"), "used_at": pa.timestamp("us"), "used": pa.bool_(), "size": pa.int64()}
    schema = pa.schema(
        [(col.name, types.get(col.name, pa.string())) for col in UploadFile.__table__.columns]
        + [("content", pa.large_string())]
    )
    count = 0
    pending = []
    buffered = 0
    with pq.ParquetWriter(path, schema, compression="zstd", use_dictionary=False) as writer:
        for upload, content in rows:
            count += 1
            if pending and (buffered + upload["size"] > _ROW_GROUP_BYTES or len(pending) >= 500):
                writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                pending.clear()
                buffered = 0
            pending.append({**upload, "content": content})
            buffered += upload["size"]
        if pending:
            writer.write_table(pa.Table.from_pylist(pending, schema=schema))
    with path.open("rb") as source:
        checksum = hashlib.file_digest(source, "md5").hexdigest()
    return ArchiveBundleTableManifestEntry(
        row_count=count, checksum=checksum, size_bytes=path.stat().st_size, object_key=object_key
    )


def read_offload_files(
    archive: ArchiveStorage,
    entry: ArchiveBundleTableManifestEntry,
    prefix: str,
    tenant_id: str,
    file_ids: set[str],
) -> Iterator[tuple[dict[str, Any], bytes]]:
    """Read a checksum-verified object, checking exact reference coverage before the caller commits."""
    if entry["object_key"] != f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet" or entry["row_count"] != len(file_ids):
        raise ValueError("Offload archive entry does not match the bundle")
    remaining = file_ids.copy()
    with TemporaryDirectory() as directory:
        path = Path(directory) / "uploads.parquet"
        download_verified_parquet(archive, entry, path)
        with pq.ParquetFile(path, pre_buffer=False) as parquet:
            for batch in parquet.iter_batches(batch_size=1, use_threads=False):
                row = batch.to_pylist()[0]
                content = row.pop("content").encode("utf-8")
                _validate_upload_key(row, tenant_id)
                _validate_content(row, content)
                remaining.remove(row["id"])
                yield row, content
    if remaining:
        raise ValueError(f"Missing archived workflow node offload files: {sorted(remaining)}")
