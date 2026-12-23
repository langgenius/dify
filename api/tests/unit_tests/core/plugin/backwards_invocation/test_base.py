from collections.abc import Generator

import pytest
from pydantic import BaseModel

from core.plugin.backwards_invocation.base import BaseBackwardsInvocation


class _Chunk(BaseModel):
    value: int


def test_stream_encodes_models_and_dicts_in_order_and_ends_with_the_error() -> None:
    def stream() -> Generator[_Chunk | dict[str, int] | str]:
        yield _Chunk(value=2)
        yield {"x": 1}
        yield "ignored"
        yield _Chunk(value=2)
        raise RuntimeError("boom")

    assert list(BaseBackwardsInvocation.convert_to_event_stream(stream())) == [
        b'{"data":{"value":2},"error":""}',
        b'{"data":{"x":1},"error":""}',
        b'{"data":{"value":2},"error":""}',
        b'{"data":null,"error":"boom"}',
    ]


def test_empty_stream_encodes_nothing() -> None:
    chunks: list[dict[str, int]] = []

    assert list(BaseBackwardsInvocation.convert_to_event_stream(chunk for chunk in chunks)) == []


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"ok": True}, b'{"data":{"ok":true},"error":""}'),
        (_Chunk(value=3), b'{"data":{"value":3},"error":""}'),
    ],
)
def test_single_response_is_one_encoded_chunk(response: dict[str, bool] | _Chunk, expected: bytes) -> None:
    assert list(BaseBackwardsInvocation.convert_to_event_stream(response)) == [expected]
