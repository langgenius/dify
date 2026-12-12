"""File encoding detection utilities."""

import concurrent.futures
from typing import NamedTuple

import charset_normalizer


class FileEncoding(NamedTuple):
    """A file encoding as the NamedTuple."""

    encoding: str | None
    """The encoding of the file."""
    confidence: float
    """The confidence of the encoding."""
    language: str | None
    """The language of the file."""


def detect_file_encodings(file_path: str, timeout: float = 5, sample_size: int = 1024 * 1024) -> list[FileEncoding]:
    """Try to detect the file encoding.

    Returns a list of `FileEncoding` tuples with the detected encodings ordered
    by confidence.

    Args:
        file_path: The path to the file to detect the encoding for.
        timeout: Maximum time in seconds to wait for encoding detection.
        sample_size: The number of bytes to read for encoding detection. Default is 1MB.
            For large files, reading only a sample is sufficient and prevents timeout.

    Raises:
        TimeoutError: If encoding detection exceeds `timeout`. The caller receives
            `TimeoutError` without waiting for an already-running detector thread to finish.
        RuntimeError: If no valid encoding can be detected for the file.
    """

    def read_and_detect(filename: str) -> list[FileEncoding]:
        with open(filename, "rb") as file:
            sample = file.read(sample_size)
        rst = charset_normalizer.from_bytes(sample)
        best = rst.best()
        if best is None:
            return []
        file_encoding = FileEncoding(encoding=best.encoding, confidence=best.coherence, language=best.language)
        return [file_encoding]

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future: concurrent.futures.Future[list[FileEncoding]] | None = None
    try:
        future = executor.submit(read_and_detect, file_path)
        try:
            encodings = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as caught_error:
            raise TimeoutError(f"Timeout reached while detecting encoding for {file_path}") from caught_error
    finally:
        if future is not None and not future.done():
            future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
        else:
            executor.shutdown(wait=True)

    if all(encoding.encoding is None for encoding in encodings):
        raise RuntimeError(f"Could not detect encoding for {file_path}")
    return [enc for enc in encodings if enc.encoding is not None]
