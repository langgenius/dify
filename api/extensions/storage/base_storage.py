"""Abstract interface for file storage implementations."""

from abc import ABC, abstractmethod
from collections.abc import Generator, Iterable
from pathlib import Path


class BaseStorage(ABC):
    """Interface for file storage."""

    @abstractmethod
    def save(self, filename: str, data: bytes):
        raise NotImplementedError

    def save_from_path(self, key: str, source: Path) -> None:
        """Read a completed local file for backends that implement byte-oriented writes."""
        self.save(key, source.read_bytes())

    @abstractmethod
    def load_once(self, filename: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def load_stream(self, filename: str) -> Generator:
        raise NotImplementedError

    @abstractmethod
    def download(self, filename: str, target_filepath: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def exists(self, filename: str) -> bool:
        raise NotImplementedError

    def exists_for_read(self, filename: str) -> bool:
        """Check an authorized object and propagate errors when absence cannot be established.

        Providers whose legacy existence probe masks errors must override this method.
        """
        return self.exists(filename)

    @abstractmethod
    def delete(self, filename: str) -> None:
        """Delete ``filename``; succeed when the object is already absent."""
        raise NotImplementedError

    def generate_presigned_url(
        self,
        filename: str,
        *,
        expires_in: int,
        content_type: str | None = None,
        download_filename: str | None = None,
    ) -> str:
        """Generate a temporary direct-download URL when the backend supports it."""
        raise NotImplementedError("This storage backend doesn't support presigned URLs")

    def scan(self, path, files=True, directories=False) -> list[str]:
        """
        Scan files and directories in the given path.
        This method is implemented only in some storage backends.
        If a storage backend doesn't support scanning, it will raise NotImplementedError.
        """
        raise NotImplementedError("This storage backend doesn't support scanning")

    @staticmethod
    def _filter_scan_keys(keys: Iterable[str], files: bool, directories: bool) -> list[str]:
        """Filter recursive object listings; directory entries end with '/'."""
        if not files and not directories:
            raise ValueError("At least one of files or directories must be True")
        return [key for key in keys if (key.endswith("/") and directories) or (not key.endswith("/") and files)]
