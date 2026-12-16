"""Unit tests for the common AWS S3 storage adapter."""

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

import boto3
import pytest
from botocore.client import BaseClient, Config
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from extensions.storage.aws_s3_storage import AwsS3Storage
from extensions.storage.oracle_oci_storage import OracleOCIStorage


@pytest.fixture
def s3_storage(config_overrides: Callable[..., None]) -> tuple[AwsS3Storage, MagicMock]:
    client = MagicMock()
    client.head_bucket.return_value = dict[str, object]()
    config_overrides(S3_USE_AWS_MANAGED_IAM=False, S3_BUCKET_NAME="dify-files")
    with patch("extensions.storage.aws_s3_storage.boto3.client", return_value=client):
        storage = AwsS3Storage()
    return storage, client


@pytest.mark.parametrize(
    ("use_managed_iam", "endpoint"),
    [
        pytest.param(True, None, id="managed-iam"),
        pytest.param(True, "https://ignored.example.invalid", id="managed-iam-with-explicit-endpoint"),
        pytest.param(False, None, id="explicit-aws"),
        pytest.param(False, "https://storage.example.invalid", id="explicit-custom-endpoint"),
    ],
)
@pytest.mark.parametrize(
    ("connect_timeout", "read_timeout", "tcp_keepalive"),
    [(10.0, 15.0, True), (4.5, 8.25, False)],
    ids=["default", "overridden"],
)
def test_s3_client_socket_config_preserves_existing_options(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    use_managed_iam: bool,
    endpoint: str | None,
    connect_timeout: float,
    read_timeout: float,
    tcp_keepalive: bool,
) -> None:
    """Construct actual botocore clients and stub only their initial HeadBucket request."""
    profile = tmp_path / "aws-config"
    profile.write_text(
        "[default]\nregion = us-east-1\ns3 =\n    addressing_style = virtual\n    signature_version = s3\n"
    )
    monkeypatch.setenv("AWS_CONFIG_FILE", str(profile))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "iam-test-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "iam-test-secret-key")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "iam-test-session-token")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_REQUEST_CHECKSUM_CALCULATION", "when_supported")
    monkeypatch.setenv("AWS_RESPONSE_CHECKSUM_VALIDATION", "when_supported")
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)
    config_overrides(
        S3_BUCKET_NAME="dify-files",
        S3_REGION="us-east-1",
        S3_USE_AWS_MANAGED_IAM=use_managed_iam,
        S3_ENDPOINT=endpoint,
        S3_ACCESS_KEY="explicit-test-access-key",
        S3_SECRET_KEY="explicit-test-secret-key",
        S3_ADDRESS_STYLE="path",
        S3_CONNECT_TIMEOUT=connect_timeout,
        S3_READ_TIMEOUT=read_timeout,
        S3_TCP_KEEPALIVE=tcp_keepalive,
    )

    original_client = boto3.Session.client
    stubbers: list[Stubber] = []
    with ExitStack() as stack:

        def client_with_stub(
            session: boto3.Session,
            service_name: str,
            *,
            region_name: str | None,
            config: Config,
            aws_access_key_id: str | None = None,
            aws_secret_access_key: str | None = None,
            endpoint_url: str | None = None,
        ) -> BaseClient:
            # Verify the actual constructor arguments before botocore resolves
            # the profile's own default addressing and signature settings.
            assert service_name == "s3"
            assert region_name == "us-east-1"
            if use_managed_iam:
                assert aws_access_key_id is None
                assert aws_secret_access_key is None
                assert endpoint_url is None
            else:
                assert aws_access_key_id == "explicit-test-access-key"
                assert aws_secret_access_key == "explicit-test-secret-key"
                assert endpoint_url == endpoint

            client = original_client(
                session,
                service_name,
                region_name=region_name,
                config=config,
                aws_access_key_id=aws_access_key_id,
                aws_secret_access_key=aws_secret_access_key,
                endpoint_url=endpoint_url,
            )
            stack.callback(client.close)
            stubber = stack.enter_context(Stubber(client))
            stubber.add_response("head_bucket", {}, {"Bucket": "dify-files"})
            stubbers.append(stubber)
            return client

        monkeypatch.setattr(boto3.Session, "client", client_with_stub)
        storage = AwsS3Storage()
        assert len(stubbers) == 1
        stubbers[0].assert_no_pending_responses()
        effective = storage.client.meta.config
        assert effective.connect_timeout == connect_timeout
        assert effective.read_timeout == read_timeout
        assert effective.tcp_keepalive is tcp_keepalive
        assert effective.signature_version == "s3"
        assert effective.s3["signature_version"] == "s3"
        assert effective.s3["addressing_style"] == ("virtual" if use_managed_iam else "path")
        checksum_policy = "when_supported" if use_managed_iam else "when_required"
        assert effective.request_checksum_calculation == checksum_policy
        assert effective.response_checksum_validation == checksum_policy


@pytest.mark.parametrize("code", ["404", "NoSuchKey", "403", "AccessDenied", "SlowDown", "503", "NoSuchBucket"])
def test_exists_returns_false_for_s3_client_errors(s3_storage: tuple[AwsS3Storage, MagicMock], code: str) -> None:
    storage, client = s3_storage
    client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
    assert not storage.exists("logs/export.csv")


@pytest.mark.parametrize("provider", [AwsS3Storage, OracleOCIStorage])
def test_read_probe_distinguishes_missing_object_from_provider_failure(
    s3_storage: tuple[AwsS3Storage, MagicMock], provider: type[AwsS3Storage] | type[OracleOCIStorage]
) -> None:
    """Metadata probes for downloads must preserve ambiguous failures without changing legacy checks."""
    storage, client = s3_storage
    if provider is OracleOCIStorage:
        with patch("extensions.storage.oracle_oci_storage.boto3.client", return_value=client):
            storage = OracleOCIStorage()
    key = "logs/export.csv"
    assert storage.exists_for_read(key)
    for code in ("404", "NoSuchKey", "NotFound"):
        client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
        assert not storage.exists_for_read(key)
    for code in ("403", "AccessDenied", "SlowDown", "503", "NoSuchBucket"):
        client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
        with pytest.raises(ClientError):
            storage.exists_for_read(key)
        assert not storage.exists(key)
    client.get_object.assert_not_called()


def test_generate_presigned_url(s3_storage: tuple[AwsS3Storage, MagicMock]) -> None:
    storage, client = s3_storage
    client.generate_presigned_url.return_value = "https://s3.example.com/icon.png?signature=test"

    result = storage.generate_presigned_url(
        "upload_files/tenant/icon.png",
        expires_in=300,
        content_type="image/png",
    )

    assert result == "https://s3.example.com/icon.png?signature=test"
    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": "dify-files",
            "Key": "upload_files/tenant/icon.png",
            "ResponseContentType": "image/png",
        },
        ExpiresIn=300,
    )


def test_generate_presigned_url_for_attachment(s3_storage: tuple[AwsS3Storage, MagicMock]) -> None:
    storage, client = s3_storage

    storage.generate_presigned_url(
        "logs/export.csv",
        expires_in=300,
        content_type="text/csv; charset=utf-8",
        download_filename="应用日志.csv",
    )

    client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={
            "Bucket": "dify-files",
            "Key": "logs/export.csv",
            "ResponseContentType": "text/csv; charset=utf-8",
            "ResponseContentDisposition": "attachment; filename*=UTF-8''%E5%BA%94%E7%94%A8%E6%97%A5%E5%BF%97.csv",
        },
        ExpiresIn=300,
    )


def test_scan_lists_recursive_files_and_derived_directories(
    s3_storage: tuple[AwsS3Storage, MagicMock],
) -> None:
    storage, client = s3_storage
    paginator = client.get_paginator.return_value
    paginator.paginate.return_value = [
        {
            "Contents": [
                {"Key": "knowledge-fs/objects/tenant-1/a.txt"},
                {"Key": "knowledge-fs/objects/tenant-1/nested/b.txt"},
                {"Key": "knowledge-fs/objects/tenant-1/empty/"},
            ]
        },
        {"Contents": [{"Key": "knowledge-fs/objects/tenant-1/nested/c.txt"}]},
    ]

    result = storage.scan(
        "knowledge-fs/objects/tenant-1",
        files=True,
        directories=True,
    )

    assert result == [
        "knowledge-fs/objects/tenant-1/a.txt",
        "knowledge-fs/objects/tenant-1/empty/",
        "knowledge-fs/objects/tenant-1/nested/",
        "knowledge-fs/objects/tenant-1/nested/b.txt",
        "knowledge-fs/objects/tenant-1/nested/c.txt",
    ]
    client.get_paginator.assert_called_once_with("list_objects_v2")
    paginator.paginate.assert_called_once_with(
        Bucket="dify-files",
        Prefix="knowledge-fs/objects/tenant-1/",
    )


def test_scan_rejects_request_without_files_or_directories(
    s3_storage: tuple[AwsS3Storage, MagicMock],
) -> None:
    storage, _ = s3_storage

    with pytest.raises(ValueError, match="At least one"):
        storage.scan("knowledge-fs", files=False, directories=False)
