from dataclasses import dataclass
from unittest.mock import MagicMock, create_autospec

import pytest
from obs import ObsClient

from extensions.storage.huawei_obs_storage import HuaweiObsStorage
from tests.helpers.unit.config_override import apply_config_overrides


@dataclass(frozen=True)
class _ObsResponse:
    status: int
    errorCode: str  # noqa: N815  # Mirrors the OBS SDK response attribute.


class _HuaweiClient:
    def __init__(self, response: _ObsResponse) -> None:
        self.response = response
        self.deleted: list[tuple[str, str]] = []

    def deleteObject(self, *, bucketName: str, objectKey: str) -> _ObsResponse:  # noqa: N802, N803
        self.deleted.append((bucketName, objectKey))
        return self.response


def _make_storage(client: _HuaweiClient, monkeypatch: pytest.MonkeyPatch) -> HuaweiObsStorage:
    client_port = create_autospec(ObsClient, instance=True, spec_set=True)
    client_port.deleteObject.side_effect = client.deleteObject
    client_port.getObjectMetadata.return_value = client.response
    apply_config_overrides(
        monkeypatch,
        HUAWEI_OBS_BUCKET_NAME="test-bucket",
        HUAWEI_OBS_ACCESS_KEY="access-key",
        HUAWEI_OBS_SECRET_KEY="secret-key",
        HUAWEI_OBS_SERVER="https://obs.example.com",
        HUAWEI_OBS_PATH_STYLE=False,
    )
    monkeypatch.setattr("extensions.storage.huawei_obs_storage.ObsClient", lambda **_kwargs: client_port)
    return HuaweiObsStorage()


def test_read_probe_separates_deleted_and_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only a missing key may be described as deleted to a log reader."""
    key = "logs/result.csv"
    assert _make_storage(_HuaweiClient(_ObsResponse(200, "")), monkeypatch).exists_for_read(key)
    assert not _make_storage(_HuaweiClient(_ObsResponse(404, "NoSuchKey")), monkeypatch).exists_for_read(key)
    with pytest.raises(RuntimeError, match="metadata unavailable"):
        _make_storage(_HuaweiClient(_ObsResponse(403, "AccessDenied")), monkeypatch).exists_for_read(key)


def test_delete_succeeds_when_object_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _HuaweiClient(_ObsResponse(status=404, errorCode="NoSuchKey"))

    _make_storage(client, monkeypatch).delete("missing.txt")

    assert client.deleted == [("test-bucket", "missing.txt")]


def test_delete_propagates_non_missing_storage_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _HuaweiClient(_ObsResponse(status=403, errorCode="AccessDenied"))

    with pytest.raises(RuntimeError, match="status=403, code=AccessDenied"):
        _make_storage(client, monkeypatch).delete("retry.txt")

    assert client.deleted == [("test-bucket", "retry.txt")]


def test_init_uses_oidc_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(
        monkeypatch,
        HUAWEI_OBS_USE_OIDC=True,
        HUAWEI_OBS_SERVER="https://obs.example.com",
        HUAWEI_OBS_PATH_STYLE=False,
    )
    obs_client = MagicMock()
    monkeypatch.setattr("extensions.storage.huawei_obs_storage.ObsClient", obs_client)

    HuaweiObsStorage()

    obs_client.assert_called_once_with(
        server="https://obs.example.com",
        path_style=False,
        security_provider_policy="OIDC",
    )
