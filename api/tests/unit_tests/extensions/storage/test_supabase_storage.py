from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path

import pytest
from storage3.exceptions import StorageApiError

from extensions.storage.supabase_storage import SupabaseStorage


class _Bucket:
    """In-memory bucket that accepts only the request shapes the adapter may send for reads."""

    def __init__(self, id: str, name: str) -> None:
        self.id = id
        self.name = name
        self.objects: dict[str, bytes] = {}
        self.denied: set[str] = set()
        self.listings: dict[str, Sequence[Mapping[str, str]]] = {}

    def download(self, path: str) -> bytes:
        return self.objects[path]

    def info(self, path: str) -> Mapping[str, str]:
        if path in self.denied:
            raise StorageApiError("Access denied", "AccessDenied", 403)
        if path not in self.objects:
            raise StorageApiError("Not found", "NotFound", "404")
        return {"name": path}

    def list(self, *, path: str) -> Sequence[Mapping[str, str]]:
        return self.listings.get(path, ())


class _SupabaseClient:
    def __init__(self, *bucket_names: str) -> None:
        self.buckets = [_Bucket(name, name) for name in bucket_names]
        self.storage = self

    def list_buckets(self) -> Sequence[_Bucket]:
        return tuple(self.buckets)

    def create_bucket(self, *, id: str, name: str) -> None:
        self.buckets.append(_Bucket(id, name))

    def from_(self, id: str) -> _Bucket:
        return {bucket.id: bucket for bucket in self.buckets}[id]


@pytest.fixture(autouse=True)
def _supabase_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        SUPABASE_URL="https://test.supabase.co",
        SUPABASE_API_KEY="test-api-key",
        SUPABASE_BUCKET_NAME="test-bucket",
    )


def _connect(monkeypatch: pytest.MonkeyPatch, client: _SupabaseClient) -> SupabaseStorage:
    unused_clients = [client]

    def create_client(*, supabase_url: str, supabase_key: str) -> _SupabaseClient:
        assert supabase_url == "https://test.supabase.co"
        assert supabase_key == "test-api-key"
        return unused_clients.pop()

    monkeypatch.setattr("extensions.storage.supabase_storage.Client", create_client)
    return SupabaseStorage()


@pytest.fixture
def client() -> _SupabaseClient:
    return _SupabaseClient("different-bucket", "test-bucket")


@pytest.fixture
def bucket(client: _SupabaseClient) -> _Bucket:
    return client.from_("test-bucket")


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch, client: _SupabaseClient) -> SupabaseStorage:
    return _connect(monkeypatch, client)


@pytest.mark.parametrize("setting", ["SUPABASE_URL", "SUPABASE_API_KEY", "SUPABASE_BUCKET_NAME"])
def test_init_rejects_missing_setting(setting: str, config_overrides: Callable[..., None]) -> None:
    config_overrides(**{setting: None})
    with pytest.raises(ValueError, match=rf"^{setting} is not set$"):
        SupabaseStorage()


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        ((), ("test-bucket",)),
        (("different-bucket",), ("different-bucket", "test-bucket")),
        (("different-bucket", "test-bucket", "archive"), ("different-bucket", "test-bucket", "archive")),
    ],
    ids=["no-buckets", "other-bucket", "among-others"],
)
def test_init_creates_only_a_missing_bucket(
    existing: tuple[str, ...], expected: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _SupabaseClient(*existing)

    storage = _connect(monkeypatch, client)

    assert storage.bucket_name == "test-bucket"
    assert [(bucket.id, bucket.name) for bucket in client.buckets] == [(name, name) for name in expected]


@pytest.mark.parametrize(
    ("filename", "chunks"),
    [
        ("tenant/large.bin", [b"a" * 4096, b"b" * 4096, b"end"]),
        ("empty.txt", []),
    ],
    ids=["several-chunks", "empty"],
)
def test_reads_return_the_stored_bytes(
    filename: str, chunks: list[bytes], storage: SupabaseStorage, bucket: _Bucket, tmp_path: Path
) -> None:
    content = b"".join(chunks)
    bucket.objects = {"unrelated.txt": b"unrelated", filename: content}
    target = tmp_path / "downloaded_file.txt"

    assert storage.load_once(filename) == content
    stream = storage.load_stream(filename)
    assert isinstance(stream, Generator)
    assert list(stream) == chunks
    storage.download(filename, str(target))
    assert target.read_bytes() == content


def test_exists_depends_on_the_listing_for_the_path(storage: SupabaseStorage, bucket: _Bucket) -> None:
    bucket.listings = {"test.txt": [{"name": "test.txt"}]}

    assert storage.exists("test.txt") is True
    assert storage.exists("missing.txt") is False


def test_read_probe_uses_exact_object(storage: SupabaseStorage, bucket: _Bucket) -> None:
    key = "logs/report.csv"
    bucket.objects[key] = b"report"
    assert storage.exists_for_read(key)

    del bucket.objects[key]
    bucket.listings[key] = [{"name": "unrelated.csv"}]
    assert not storage.exists_for_read(key)

    bucket.denied.add(key)
    with pytest.raises(StorageApiError):
        storage.exists_for_read(key)
