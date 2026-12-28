"""Unit tests for the shared S3-compatible storage operations used by AWS S3 and Oracle OCI."""

from collections.abc import Callable
from io import BytesIO
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from extensions.storage.aws_s3_storage import AwsS3Storage
from extensions.storage.oracle_oci_storage import OracleOCIStorage
from extensions.storage.s3_compatible_storage import S3CompatibleStorage


class FakeS3Client:
    """In-memory stand-in for the subset of the boto3 S3 client used by S3CompatibleStorage."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.downloads: list[tuple[str, str, str]] = []
        self.get_object_error: ClientError | None = None
        self.head_bucket_calls: list[dict[str, object]] = []

    @staticmethod
    def _path(params: dict[str, object]) -> str:
        return f"{params['Bucket']}/{params['Key']}"

    def head_bucket(self, **params: object) -> dict[str, object]:
        self.head_bucket_calls.append(params)
        return {}

    def put_object(self, **params: object) -> dict[str, object]:
        body = params["Body"]
        assert isinstance(body, bytes)
        self.objects[self._path(params)] = body
        return {}

    def get_object(self, **params: object) -> dict[str, object]:
        if self.get_object_error is not None:
            raise self.get_object_error
        data = self.objects.get(self._path(params))
        if data is None:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": StreamingBody(BytesIO(data), len(data))}

    def head_object(self, **params: object) -> dict[str, object]:
        if self._path(params) not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {}

    def download_file(self, bucket: str, key: str, target: str) -> None:
        self.downloads.append((bucket, key, target))

    def delete_object(self, **params: object) -> dict[str, object]:
        self.objects.pop(self._path(params), None)
        return {}


def _build_aws(config_overrides: Callable[..., None], client: FakeS3Client) -> S3CompatibleStorage:
    config_overrides(S3_USE_AWS_MANAGED_IAM=False, S3_BUCKET_NAME="dify-files")
    with patch("extensions.storage.aws_s3_storage.boto3.client", return_value=client):
        return AwsS3Storage()


def _build_oci(config_overrides: Callable[..., None], client: FakeS3Client) -> S3CompatibleStorage:
    config_overrides(OCI_BUCKET_NAME="dify-files")
    with patch("extensions.storage.oracle_oci_storage.boto3.client", return_value=client):
        return OracleOCIStorage()


@pytest.fixture(params=[pytest.param(_build_aws, id="aws"), pytest.param(_build_oci, id="oci")])
def storage(
    request: pytest.FixtureRequest, config_overrides: Callable[..., None]
) -> tuple[S3CompatibleStorage, FakeS3Client]:
    client = FakeS3Client()
    return request.param(config_overrides, client), client


def test_save_then_load_once(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, client = storage
    s.save("a/b.txt", b"data")
    assert client.objects == {"dify-files/a/b.txt": b"data"}
    assert s.load_once("a/b.txt") == b"data"


def test_load_once_missing_key_raises_file_not_found(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, _ = storage
    with pytest.raises(FileNotFoundError, match="File not found"):
        s.load_once("missing.txt")


def test_load_once_translates_other_client_errors_to_os_error(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, client = storage
    client.get_object_error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    with pytest.raises(OSError, match="S3 read failed") as exc_info:
        s.load_once("secret.txt")
    assert not isinstance(exc_info.value, FileNotFoundError)


def test_load_stream_yields_object_content(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, _ = storage
    s.save("a/b.txt", b"streamed data")
    assert b"".join(s.load_stream("a/b.txt")) == b"streamed data"


def test_load_stream_missing_key_raises_file_not_found(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, _ = storage
    with pytest.raises(FileNotFoundError, match="(?i)file not found"):
        list(s.load_stream("missing.txt"))


def test_load_stream_reraises_other_client_errors(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, client = storage
    error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    client.get_object_error = error
    with pytest.raises(ClientError) as exc_info:
        list(s.load_stream("secret.txt"))
    assert exc_info.value is error


def test_aws_load_stream_translates_max_retries(config_overrides: Callable[..., None]) -> None:
    client = FakeS3Client()
    s = _build_aws(config_overrides, client)
    client.get_object_error = ClientError(
        {"Error": {"Code": "SlowDown", "Message": "reached max retries"}}, "GetObject"
    )
    with pytest.raises(ValueError, match="please do not request the same file too frequently"):
        list(s.load_stream("hot.txt"))


def test_download_exists_and_delete(storage: tuple[S3CompatibleStorage, FakeS3Client]) -> None:
    s, client = storage
    s.download("a/b.txt", "/tmp/b.txt")
    assert client.downloads == [("dify-files", "a/b.txt", "/tmp/b.txt")]

    assert not s.exists("a/b.txt")
    s.save("a/b.txt", b"data")
    assert s.exists("a/b.txt")

    s.delete("a/b.txt")
    assert not s.exists("a/b.txt")
