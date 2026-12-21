import pytest
from flask import Flask

from extensions.ext_orjson import ApiJSONProvider


def test_provider_preserves_nested_keys_across_requests() -> None:
    app = Flask(__name__)
    provider = ApiJSONProvider(app)
    for key in ("name", "名字", "Name"):
        payload = {key: [{key: 1234567890123456789}]}
        assert provider.loads(provider.dumps(payload).encode()) == payload


@pytest.mark.parametrize("payload", [b'{"x":NaN}', b'{"x":1e400}', b'{"x":"\xff"}', b"[", b"[" * 2000])
def test_invalid_json_is_a_client_error(payload: bytes) -> None:
    app = Flask(__name__)
    app.json = ApiJSONProvider(app)
    with app.test_request_context("/", method="POST", data=payload, content_type="application/json"):
        from flask import request

        assert request.get_json(silent=True) is None
