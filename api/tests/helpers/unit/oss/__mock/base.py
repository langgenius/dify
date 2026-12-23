from collections.abc import Generator
from io import BytesIO

import pytest
from requests import Response

from extensions.storage.base_storage import BaseStorage


def object_response(content: bytes) -> Response:
    response = Response()
    response.status_code = 200
    response.headers["Content-Length"] = str(len(content))
    response.raw = BytesIO(content)
    return response


def get_example_folder() -> str:
    return "~/dify"


def get_example_bucket() -> str:
    return "dify"


def get_example_filename() -> str:
    return "test.txt"


def get_example_data(length: int = 4) -> bytes:
    chars = "test"
    result = "".join(chars[i % len(chars)] for i in range(length)).encode()
    assert len(result) == length
    return result


def get_example_filepath() -> str:
    return "~/test"


class BaseStorageTest:
    @pytest.fixture(autouse=True)
    def setup_method(self, *_args: object, **_kwargs: object) -> None:
        """Should be implemented in child classes to setup specific storage."""
        self.storage: BaseStorage

    def test_save(self) -> None:
        """Test saving data."""
        self.storage.save(get_example_filename(), get_example_data())

    def test_load_once(self) -> None:
        """Test loading data once."""
        assert self.storage.load_once(get_example_filename()) == get_example_data()

    def test_load_stream(self) -> None:
        """Test loading data as a stream."""
        generator = self.storage.load_stream(get_example_filename())
        assert isinstance(generator, Generator)
        assert next(generator) == get_example_data()
        assert list(generator) == []
