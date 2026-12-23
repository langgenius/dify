from collections.abc import Generator
from pathlib import Path

import pytest

from extensions.storage.opendal_storage import OpenDALStorage
from tests.helpers.unit.oss.__mock.base import (
    get_example_data,
    get_example_filename,
)

"""Unit coverage for OpenDAL filesystem root selection."""


class TestOpenDALFsDefaultRoot:
    """Test that OpenDALStorage with scheme='fs' works correctly when no root is provided."""

    @pytest.mark.parametrize(
        ("source", "directory"),
        [("default", "storage"), ("explicit", "custom_storage"), ("environment", "env_storage")],
    )
    def test_fs_root_selection(
        self, source: str, directory: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A missing root directory is created from the argument, the environment or the default."""
        # The default root is relative, and a .env file in the working directory would be read.
        monkeypatch.chdir(tmp_path)
        root = tmp_path / directory
        if source == "default":
            monkeypatch.delenv("OPENDAL_FS_ROOT", raising=False)
        else:
            # An explicit root takes precedence over the configured one.
            monkeypatch.setenv("OPENDAL_FS_ROOT", str(tmp_path / "env_storage"))

        if source == "explicit":
            storage = OpenDALStorage(scheme="fs", root=str(root))
        else:
            storage = OpenDALStorage(scheme="fs")

        assert root.is_dir()
        content = f"{source} data".encode()
        storage.save("test_root.txt", content)
        assert (root / "test_root.txt").read_bytes() == content
        assert storage.exists("test_root.txt")
        assert storage.load_once("test_root.txt") == content

    def test_atomic_creation_preserves_existing_bytes(self, tmp_path: Path) -> None:
        storage = OpenDALStorage("fs", root=str(tmp_path))
        assert storage.save_if_absent("keys/private.pem", b"original")
        assert not storage.save_if_absent("keys/private.pem", b"replacement")
        assert storage.load_once("keys/private.pem") == b"original"

    def test_unsupported_conditional_write_fails_without_creating_material(self) -> None:
        storage = OpenDALStorage("memory")
        with pytest.raises(OSError, match="atomic creation failed"):
            storage.save_if_absent("key", b"material")
        assert not storage.exists("key")


class TestOpenDAL:
    @pytest.fixture(autouse=True)
    def setup_method(self, tmp_path: Path) -> None:
        """Executed before each test method."""
        self.storage_root = tmp_path
        self.storage = OpenDALStorage(
            scheme="fs",
            root=str(self.storage_root),
        )

    def test_object_lifecycle(self) -> None:
        """An object exists with its saved bytes until it is deleted; repeated delete succeeds."""
        filename = get_example_filename()
        data = get_example_data()

        assert not self.storage.exists(filename)
        self.storage.save(filename, data)
        assert self.storage.exists(filename)
        assert self.storage.load_once(filename) == data

        self.storage.delete(filename)
        assert not self.storage.exists(filename)
        self.storage.delete(filename)

    def test_load_stream(self) -> None:
        """Test loading data as a stream."""
        filename = get_example_filename()
        chunks = 5
        chunk_size = 4096
        data = get_example_data(length=chunk_size * chunks)

        self.storage.save(filename, data)
        generator = self.storage.load_stream(filename)
        assert isinstance(generator, Generator)
        for i in range(chunks):
            fetched = next(generator)
            assert len(fetched) == chunk_size
            assert fetched == data[i * chunk_size : (i + 1) * chunk_size]
        with pytest.raises(StopIteration):
            next(generator)

    def test_download(self, tmp_path_factory: pytest.TempPathFactory) -> None:
        """Test downloading data to a file outside the storage root."""
        filename = get_example_filename()
        target = tmp_path_factory.mktemp("downloads") / "downloaded.txt"
        data = get_example_data()

        self.storage.save(filename, data)
        self.storage.download(filename, str(target))
        assert target.read_bytes() == data

    def test_reading_a_missing_file_raises_file_not_found(self, tmp_path_factory: pytest.TempPathFactory) -> None:
        target = tmp_path_factory.mktemp("downloads") / "downloaded.txt"

        with pytest.raises(FileNotFoundError, match="^File not found$"):
            self.storage.load_once("missing.txt")
        with pytest.raises(FileNotFoundError, match="^File not found$"):
            next(self.storage.load_stream("missing.txt"))
        with pytest.raises(FileNotFoundError, match="^File not found$"):
            self.storage.download("missing.txt", str(target))
        assert not target.exists()
