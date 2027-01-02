import pytest

from libs.sse import encode_sse_data


@pytest.mark.parametrize("number", [2**64, -(2**100)])
def test_sse_preserves_large_integers_and_escapes_newlines(number: int) -> None:
    event = encode_sse_data({"text": "你好\nDify", "id": number})
    assert event == f'data: {{"text":"你好\\nDify","id":{number}}}\n\n'
