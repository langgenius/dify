"""SDK adapters distinguish missing objects from backend faults and enforce no-overwrite writes."""

from dataclasses import dataclass, field
from typing import Self

import pytest
from baidubce.exception import BceServerError
from botocore.exceptions import ClientError
from google.api_core.exceptions import Forbidden, NotFound, PreconditionFailed
from obs.model import GetResult
from oss2.exceptions import NoSuchKey, ServerError
from qcloud_cos.cos_exception import CosServiceError
from requests import Response
from storage3.exceptions import StorageApiError
from tos.exceptions import TosServerError
from tos.http import Response as TosResponse

from extensions.storage.aliyun_oss_storage import AliyunOssStorage
from extensions.storage.aws_s3_storage import AwsS3Storage
from extensions.storage.baidu_obs_storage import BaiduObsStorage
from extensions.storage.base_storage import BaseStorage
from extensions.storage.google_cloud_storage import GoogleCloudStorage
from extensions.storage.huawei_obs_storage import HuaweiObsStorage
from extensions.storage.oracle_oci_storage import OracleOCIStorage
from extensions.storage.supabase_storage import SupabaseStorage
from extensions.storage.tencent_cos_storage import TencentCosStorage
from extensions.storage.volcengine_tos_storage import VolcengineTosStorage
from tests.helpers.unit.config_override import apply_config_overrides


@dataclass
class _StorageOperation:
    error: Exception | None = None
    requests: list[dict[str, object]] = field(default_factory=list)

    def __call__(self, *_args: object, **options: object) -> None:
        self.requests.append(options)
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class _Bucket:
    name: str


class _StorageClient:
    def __init__(self) -> None:
        self.read = _StorageOperation()
        self.write = _StorageOperation()
        self.get_object = self.download = self.download_as_bytes = self.read
        self.put_object = self.put_object_from_string = self.upload = self.upload_from_string = self.write
        self.storage = self

    def head_bucket(self, **options: object) -> None:
        assert options == {"Bucket": "keys"}

    def list_buckets(self) -> list[_Bucket]:
        return [_Bucket("keys")]

    def get_bucket(self, name: str) -> Self:
        assert name == "keys"
        return self

    bucket = from_ = get_bucket

    def get_blob(self, name: str) -> Self:
        assert name == "private.pem"
        return self

    blob = get_blob


def _supabase_storage(monkeypatch: pytest.MonkeyPatch, client: _StorageClient) -> SupabaseStorage:
    apply_config_overrides(
        monkeypatch,
        SUPABASE_URL="https://storage.example.com",
        SUPABASE_API_KEY="test-key",
        SUPABASE_BUCKET_NAME="keys",
    )
    monkeypatch.setattr("extensions.storage.supabase_storage.Client", lambda **_options: client)
    return SupabaseStorage()


def _tos_error(status: int, code: str) -> TosServerError:
    response = Response()
    response.status_code = status
    return TosServerError(TosResponse(response), code, code, "", "")


@dataclass
class _Boundary:
    storage: BaseStorage
    read: _StorageOperation
    write: _StorageOperation
    missing: Exception
    failure: Exception
    existing: Exception | None  # None accompanies an unsupported atomic-create capability.
    condition: dict[str, object] | None  # None means this SDK has no admitted atomic-create capability.


@pytest.fixture(params=["s3", "oci", "oss", "bos", "cos", "tos", "supabase", "gcs"])
def boundary(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> _Boundary:
    client = _StorageClient()

    def connect(*_args: object, **_options: object) -> _StorageClient:
        return client

    storage: BaseStorage
    condition: dict[str, object] | None
    if request.param in ("s3", "oci"):
        apply_config_overrides(monkeypatch, S3_BUCKET_NAME="keys", S3_USE_AWS_MANAGED_IAM=False, OCI_BUCKET_NAME="keys")
        monkeypatch.setattr("boto3.client", connect)
        storage = AwsS3Storage() if request.param == "s3" else OracleOCIStorage()
        missing = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        failure = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
        existing = ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        condition = {"IfNoneMatch": "*"}
    elif request.param == "oss":
        apply_config_overrides(
            monkeypatch,
            ALIYUN_OSS_BUCKET_NAME="keys",
            ALIYUN_OSS_PATH="prefix",
            ALIYUN_OSS_ACCESS_KEY="test-key",
            ALIYUN_OSS_SECRET_KEY="test-secret",
        )
        monkeypatch.setattr("extensions.storage.aliyun_oss_storage.aliyun_s3.Bucket", connect)
        storage = AliyunOssStorage()
        missing = NoSuchKey(404, {}, b"", {"Code": "NoSuchKey"})
        failure = ServerError(403, {}, b"", {"Code": "AccessDenied"})
        existing = ServerError(409, {}, b"", {"Code": "FileAlreadyExists"})
        condition = {"headers": {"x-oss-forbid-overwrite": "true"}}
    elif request.param == "bos":
        apply_config_overrides(
            monkeypatch,
            BAIDU_OBS_BUCKET_NAME="keys",
            BAIDU_OBS_ACCESS_KEY="test-key",
            BAIDU_OBS_SECRET_KEY="test-secret",
        )
        monkeypatch.setattr("extensions.storage.baidu_obs_storage.BosClient", connect)
        storage = BaiduObsStorage()
        missing = BceServerError("Missing object", status_code=404, code="NoSuchKey")
        failure = BceServerError("Access denied", status_code=403, code="AccessDenied")
        existing = None
        condition = None
    elif request.param == "cos":
        apply_config_overrides(
            monkeypatch,
            TENCENT_COS_BUCKET_NAME="keys",
            TENCENT_COS_REGION="ap-guangzhou",
            TENCENT_COS_SECRET_ID="test-key",
            TENCENT_COS_SECRET_KEY="test-secret",
        )
        monkeypatch.setattr("extensions.storage.tencent_cos_storage.CosS3Client", connect)
        storage = TencentCosStorage()
        missing = CosServiceError("GET", {"code": "NoSuchKey"}, 404)
        failure = CosServiceError("GET", {"code": "AccessDenied"}, 403)
        existing = None
        condition = None
    elif request.param == "tos":
        apply_config_overrides(
            monkeypatch,
            VOLCENGINE_TOS_BUCKET_NAME="keys",
            VOLCENGINE_TOS_ACCESS_KEY="test-key",
            VOLCENGINE_TOS_SECRET_KEY="test-secret",
            VOLCENGINE_TOS_ENDPOINT="https://storage.example.com",
            VOLCENGINE_TOS_REGION="cn-beijing",
        )
        monkeypatch.setattr("extensions.storage.volcengine_tos_storage.tos.TosClientV2", connect)
        storage = VolcengineTosStorage()
        missing = _tos_error(404, "NoSuchKey")
        failure = _tos_error(403, "AccessDenied")
        existing = _tos_error(409, "FileAlreadyExists")
        condition = {"forbid_overwrite": True}
    elif request.param == "supabase":
        storage = _supabase_storage(monkeypatch, client)
        missing = StorageApiError("Missing object", "NoSuchKey", 404)
        failure = StorageApiError("Access denied", "AccessDenied", 403)
        existing = StorageApiError("Existing object", "Duplicate", 409)
        condition = {"file_options": {"upsert": "false"}}
    else:
        apply_config_overrides(
            monkeypatch, GOOGLE_STORAGE_BUCKET_NAME="keys", GOOGLE_STORAGE_SERVICE_ACCOUNT_JSON_BASE64=""
        )
        monkeypatch.setattr("extensions.storage.google_cloud_storage.google_cloud_storage.Client", connect)
        storage = GoogleCloudStorage()
        missing, failure, existing = (
            NotFound("Missing object"),
            Forbidden("Access denied"),
            PreconditionFailed("Exists"),
        )
        condition = {"if_generation_match": 0}
    return _Boundary(storage, client.read, client.write, missing, failure, existing, condition)


def test_only_missing_objects_have_file_not_found_semantics(boundary: _Boundary) -> None:
    boundary.read.error = boundary.missing
    with pytest.raises(FileNotFoundError):
        boundary.storage.load_once("private.pem")
    boundary.read.error = boundary.failure
    with pytest.raises(OSError, match="read failed") as captured:
        boundary.storage.load_once("private.pem")
    assert not isinstance(captured.value, FileNotFoundError)
    assert boundary.write.requests == []


def test_creation_requires_a_storage_side_no_overwrite_condition(boundary: _Boundary) -> None:
    if boundary.condition is None:
        with pytest.raises(NotImplementedError, match="atomic creation"):
            boundary.storage.save_if_absent("private.pem", b"key material")
        assert boundary.write.requests == []
    else:
        assert boundary.storage.save_if_absent("private.pem", b"key material")
        (options,) = boundary.write.requests
        for name, expected in boundary.condition.items():
            assert options[name] == expected
        assert boundary.read.requests == []


def test_creation_conflicts_are_distinct_from_backend_faults(boundary: _Boundary) -> None:
    if boundary.existing is not None:
        boundary.write.error = boundary.existing
        assert not boundary.storage.save_if_absent("private.pem", b"candidate")
        boundary.write.error = boundary.failure
        with pytest.raises(OSError, match="atomic creation failed"):
            boundary.storage.save_if_absent("private.pem", b"candidate")
    else:
        with pytest.raises(NotImplementedError, match="atomic creation"):
            boundary.storage.save_if_absent("private.pem", b"candidate")
        assert boundary.write.requests == []


@pytest.mark.parametrize("storage_cls", [AwsS3Storage, OracleOCIStorage])
def test_s3_compatible_conditional_request_conflict_reports_existing(
    storage_cls: type[AwsS3Storage | OracleOCIStorage],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _StorageClient()
    client.write.error = ClientError({"Error": {"Code": "ConditionalRequestConflict"}}, "PutObject")

    def connect(*_args: object, **_options: object) -> _StorageClient:
        return client

    apply_config_overrides(monkeypatch, S3_BUCKET_NAME="keys", S3_USE_AWS_MANAGED_IAM=False, OCI_BUCKET_NAME="keys")
    monkeypatch.setattr("boto3.client", connect)
    storage = AwsS3Storage() if storage_cls is AwsS3Storage else OracleOCIStorage()

    assert not storage.save_if_absent("private.pem", b"candidate")


@pytest.mark.parametrize(
    ("status", "code", "missing"),
    [(404, "NoSuchKey", True), (403, "AccessDenied", False), (503, "ServiceUnavailable", False)],
)
def test_obs_checks_status_before_reading_body(
    status: int, code: str, missing: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_config_overrides(monkeypatch, HUAWEI_OBS_BUCKET_NAME="keys", HUAWEI_OBS_SERVER="https://storage.example.com")
    storage = HuaweiObsStorage()
    monkeypatch.setattr(storage.client, "getObject", lambda **_options: GetResult(status=status, code=code))
    with pytest.raises(OSError, match="File not found|read failed") as captured:
        storage.load_once("private.pem")
    assert isinstance(captured.value, FileNotFoundError) is missing


@pytest.mark.parametrize("code", ["NoSuchBucket", "not_found"])
def test_supabase_missing_bucket_is_not_missing_key(code: str, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _StorageClient()
    client.read.error = StorageApiError("Bucket not found", code, 404)
    storage = _supabase_storage(monkeypatch, client)
    with pytest.raises(OSError, match="read failed") as captured:
        storage.load_once("private.pem")
    assert not isinstance(captured.value, FileNotFoundError)
