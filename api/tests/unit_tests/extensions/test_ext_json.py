from datetime import datetime
from decimal import Decimal

import pytest
from flask import Flask, request

from extensions.ext_json import ApiJSONProvider


def test_response_preserves_large_integers_and_compact_utf8() -> None:
    app = Flask(__name__)
    app.json = ApiJSONProvider(app)

    @app.get("/")
    def index() -> dict[str, object]:
        return {"msg": "你好", "id": 2**100, "cost": Decimal("1.20")}

    response = app.test_client().get("/")
    assert response.mimetype == "application/json"
    assert response.get_data(as_text=True) == '{"msg":"你好","id":1267650600228229401496703205376,"cost":"1.20"}'


@pytest.mark.parametrize("identifier", [7, 2**100])
def test_response_keeps_naive_utc_format_with_large_integers(identifier: int) -> None:
    app = Flask(__name__)
    provider = ApiJSONProvider(app)
    encoded = provider.dumps({"id": identifier, "created_at": datetime(2026, 1, 1)})
    assert provider.loads(encoded) == {"id": identifier, "created_at": "2026-01-01T00:00:00+00:00"}


def test_response_html_and_unsupported_objects() -> None:
    class Html:
        def __html__(self) -> str:
            return "<b>ok</b>"

    app = Flask(__name__)
    provider = ApiJSONProvider(app)
    assert provider.dumps(Html()) == '"<b>ok</b>"'
    with pytest.raises(TypeError):
        provider.dumps(object())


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
        assert request.get_json(silent=True) is None
