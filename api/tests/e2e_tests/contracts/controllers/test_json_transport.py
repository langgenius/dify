"""Exercise Flask parsing, Dify's response provider and both SSE adapters together."""

import json
from collections.abc import Generator, Mapping

import pytest
from flask import Response, request
from flask.testing import FlaskClient

from core.app.apps.base_app_generator import BaseAppGenerator
from dify_app import DifyApp
from extensions import ext_json
from libs.helper import compact_generate_response
from services.message_more_like_this_generator import _MoreLikeThisEventStream


@pytest.fixture
def client() -> FlaskClient:
    app = DifyApp(__name__)
    ext_json.init_app(app)

    @app.post("/<mode>")
    def respond(mode: str) -> Response | dict[str, object]:
        payload: dict[str, object] = request.get_json()
        if mode == "blocking":
            return payload

        def events() -> Generator[Mapping[str, object] | str]:
            yield payload
            yield "ping"

        if mode == "more-like-this":
            return compact_generate_response(_MoreLikeThisEventStream(events()))
        return compact_generate_response(BaseAppGenerator.convert_to_event_stream(events()))

    return app.test_client()


@pytest.mark.parametrize("mode", ["blocking", "streaming", "more-like-this"])
@pytest.mark.parametrize("identifier", [2**64 + 1, -(2**100 + 1)])
def test_json_transport_preserves_exact_numbers_and_frame_boundaries(
    client: FlaskClient, mode: str, identifier: int
) -> None:
    payload = {"id": identifier, "data": [{"text": "你好\n\ndata: next", "active": True}]}
    # Use an independent codec on the client so matching encoder/decoder bugs cannot cancel out.
    wire = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    with client.post(f"/{mode}", data=wire, content_type="application/json", buffered=False) as response:
        assert response.status_code == 200
        if mode == "blocking":
            assert response.mimetype == "application/json"
            assert response.data == wire
            assert json.loads(response.data) == payload
        else:
            assert response.mimetype == "text/event-stream"
            assert response.headers["X-Accel-Buffering"] == "no"
            assert response.headers["Cache-Control"] == "no-cache"
            assert b"".join(response.iter_encoded()) == b"data: " + wire + b"\n\nevent: ping\n\n"


@pytest.mark.parametrize("body", [b'{"id":NaN}', b'{"id":1e400}', b'{"text":"\xff"}', b'{"id":'])
def test_invalid_json_fails_before_streaming(client: FlaskClient, body: bytes) -> None:
    with client.post("/streaming", data=body, content_type="application/json") as response:
        assert response.status_code == 400
        assert response.mimetype != "text/event-stream"
