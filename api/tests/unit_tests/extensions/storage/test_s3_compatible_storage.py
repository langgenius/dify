"""Unit tests for the shared S3-compatible storage operations used by AWS S3 and Oracle OCI."""

from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from extensions.storage.aws_s3_storage import AwsS3Storage
from extensions.storage.oracle_oci_storage import OracleOCIStorage
from extensions.storage.s3_compatible_storage import S3CompatibleStorage


def _build_aws(config_overrides: Callable[..., None], client: MagicMock) -> S3CompatibleStorage:
    client.head_bucket.return_value = dict[str, object]()
    config_overrides(S3_USE_AWS_MANAGED_IAM=False, S3_BUCKET_NAME="dify-files")
    with patch("extensions.storage.aws_s3_storage.boto3.client", return_value=client):
        return AwsS3Storage()


def _build_oci(config_overrides: Callable[..., None], client: MagicMock) -> S3CompatibleStorage:
    config_overrides(OCI_BUCKET_NAME="dify-files")
    with patch("extensions.storage.oracle_oci_storage.boto3.client", return_value=client):
        return OracleOCIStorage()


@pytest.fixture(params=[pytest.param(_build_aws, id="aws"), pytest.param(_build_oci, id="oci")])
def storage(
    request: pytest.FixtureRequest, config_overrides: Callable[..., None]
) -> tuple[S3CompatibleStorage, MagicMock]:
    client = MagicMock()
    return request.param(config_overrides, client), client


def _missing_key() -> ClientError:
    return ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")


def test_save_puts_object(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    s.save("a/b.txt", b"data")
    client.put_object.assert_called_once_with(Bucket="dify-files", Key="a/b.txt", Body=b"data")


def test_load_once_reads_body(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    client.get_object.return_value = {"Body": MagicMock(read=MagicMock(return_value=b"data"))}
    assert s.load_once("a/b.txt") == b"data"
    client.get_object.assert_called_once_with(Bucket="dify-files", Key="a/b.txt")


def test_load_once_missing_key_raises_file_not_found(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    client.get_object.side_effect = _missing_key()
    with pytest.raises(FileNotFoundError, match="File not found"):
        s.load_once("missing.txt")


def test_load_once_reraises_other_client_errors(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    client.get_object.side_effect = error
    with pytest.raises(ClientError) as exc_info:
        s.load_once("secret.txt")
    assert exc_info.value is error


def test_load_stream_yields_chunks(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    client.get_object.return_value = {"Body": MagicMock(iter_chunks=MagicMock(return_value=iter([b"a", b"b"])))}
    assert list(s.load_stream("a/b.txt")) == [b"a", b"b"]


def test_load_stream_missing_key_raises_file_not_found(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    client.get_object.side_effect = _missing_key()
    with pytest.raises(FileNotFoundError, match="(?i)file not found"):
        list(s.load_stream("missing.txt"))


def test_load_stream_reraises_other_client_errors(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    client.get_object.side_effect = error
    with pytest.raises(ClientError) as exc_info:
        list(s.load_stream("secret.txt"))
    assert exc_info.value is error


def test_aws_load_stream_translates_max_retries(config_overrides: Callable[..., None]) -> None:
    client = MagicMock()
    s = _build_aws(config_overrides, client)
    client.get_object.side_effect = ClientError(
        {"Error": {"Code": "SlowDown", "Message": "reached max retries"}}, "GetObject"
    )
    with pytest.raises(ValueError, match="please do not request the same file too frequently"):
        list(s.load_stream("hot.txt"))


def test_download_exists_and_delete(storage: tuple[S3CompatibleStorage, MagicMock]) -> None:
    s, client = storage
    s.download("a/b.txt", "/tmp/b.txt")
    client.download_file.assert_called_once_with("dify-files", "a/b.txt", "/tmp/b.txt")

    assert s.exists("a/b.txt")
    client.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
    assert not s.exists("missing.txt")

    s.delete("a/b.txt")
    client.delete_object.assert_called_once_with(Bucket="dify-files", Key="a/b.txt")
