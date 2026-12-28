import base64
import hashlib
import os
from collections.abc import Generator
from io import BytesIO
from types import SimpleNamespace

import pytest
from baidubce.services.bos.bos_client import BosClient

from tests.helpers.unit.oss.__mock.base import (
    get_example_bucket,
    get_example_data,
    get_example_filename,
)


class MockBaiduObsClass:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.bucket_name = get_example_bucket()
        self.key = get_example_filename()
        self.content = get_example_data()

    def put_object(self, bucket_name: str, key: str, data: bytes, content_length: int, content_md5: bytes) -> None:
        assert bucket_name == self.bucket_name
        assert key == self.key
        assert data == self.content
        assert content_length == len(self.content)
        expected_md5 = base64.standard_b64encode(hashlib.md5(self.content).digest())
        assert content_md5 == expected_md5

    def get_object(self, bucket_name: str, key: str) -> SimpleNamespace:
        assert bucket_name == self.bucket_name
        assert key == self.key
        return SimpleNamespace(data=BytesIO(self.content))


MOCK = os.getenv("MOCK_SWITCH", "false").lower() == "true"


@pytest.fixture
def setup_baidu_obs_mock(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    if MOCK:
        monkeypatch.setattr(BosClient, "__init__", MockBaiduObsClass.__init__)
        monkeypatch.setattr(BosClient, "put_object", MockBaiduObsClass.put_object)
        monkeypatch.setattr(BosClient, "get_object", MockBaiduObsClass.get_object)

    yield

    if MOCK:
        monkeypatch.undo()
