"""Exercise exact authorization windows through both authenticated search endpoints."""

import base64
from collections.abc import Callable
from unittest.mock import patch
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient

from controllers.inner_api import inner_api_ns
from controllers.inner_api.knowledge_fs.texts import KnowledgeFSTextApi
from controllers.inner_api.knowledge_fs.vectors import KnowledgeFSVectorApi
from libs.external_api import ExternalApi

HEADERS = {"X-Inner-Api-Key": "trusted-key"}
IDS = [UUID(int=i) for i in range(8193)]


def packed(ids: list[UUID]) -> str:
    return base64.b64encode(b"".join(u.bytes for u in ids)).decode("ascii")


@pytest.fixture
def bridge(config_overrides: Callable[..., None]) -> FlaskClient:
    config_overrides(PLUGIN_DAEMON_KEY="enabled", INNER_API_KEY_FOR_PLUGIN="trusted-key")
    app = Flask(__name__)
    api = ExternalApi(app)
    api.models.update(inner_api_ns.models)
    api.add_resource(KnowledgeFSTextApi, "/texts")
    api.add_resource(KnowledgeFSVectorApi, "/vectors")
    return app.test_client()


def search(kind: str, ids: object) -> dict[str, object]:
    scope = {"tenant_id": str(IDS[1]), "knowledge_space_id": str(IDS[2])}
    if kind == "text":
        return {
            "operation": "search",
            "scope": {**scope, "index_version": "database-fts@2"},
            "text_format": "raw",
            "ids": ids,
            "query": "报销",
        }
    return {
        "operation": "search",
        "scope": {**scope, "kind": "dense", "dimension": 2, "vector_space_id": "embed"},
        "ids": ids,
        "query_vector": [1, 0],
    }


@pytest.mark.parametrize("kind", ["text", "vector"])
def test_packed_search_reuses_client_and_keeps_exact_provider_windows(bridge: FlaskClient, kind: str) -> None:
    base = f"controllers.inner_api.knowledge_fs.{kind}s"
    with (
        patch(f"{base}.configured_{kind}_client") as configure,
        patch(f"services.knowledge_fs.{kind}_store._execute_window") as execute,
    ):
        matches = [[{"id": str(IDS[i]), **({"score": 0.5} if kind == "vector" else {})}] for i in (0, 2048, 4096, 6144)]
        responses: list[dict[str, object]] = [{"points": [], "matches": batch} for batch in matches]
        execute.side_effect = responses
        response = bridge.post(f"/{kind}s", headers=HEADERS, json=search(kind, packed(IDS[:7000])))
        assert response.status_code == 200
        assert response.json == {"points": [], "matches": [], "match_batches": matches}
        configure.assert_called_once()
        calls = execute.call_args_list
        assert [len(call.args[1].ids) for call in calls] == [2048, 2048, 2048, 856]
        assert [point for call in calls for point in call.args[1].ids] == [str(i) for i in IDS[:7000]]
        assert all(call.args[0] is calls[0].args[0] for call in calls)


@pytest.mark.parametrize("kind", ["text", "vector"])
def test_invalid_packed_authorization_fails_before_backend(bridge: FlaskClient, kind: str) -> None:
    base = f"controllers.inner_api.knowledge_fs.{kind}s"
    with patch(f"{base}.configured_{kind}_client") as configure:
        for ids in (
            "!",
            packed(IDS[:1]),
            packed(IDS),
            packed(IDS[:2048] + IDS[:1]),
            packed(IDS[:4096])[:-4],
            [str(i) for i in IDS[:2049]],
        ):
            response = bridge.post(f"/{kind}s", headers=HEADERS, json=search(kind, ids))
            assert response.status_code == 400
        body = search(kind, packed(IDS[:4096]))
        for key in ("query", "query_vector"):
            body.pop(key, None)
        for op in ("get", "delete", "upsert"):
            response = bridge.post(f"/{kind}s", headers=HEADERS, json={**body, "operation": op})
            assert response.status_code == 400
        configure.assert_not_called()


@pytest.mark.parametrize("kind", ["text", "vector"])
def test_batch_failure_never_returns_partial_search(bridge: FlaskClient, kind: str) -> None:
    base = f"controllers.inner_api.knowledge_fs.{kind}s"
    with (
        patch(f"{base}.configured_{kind}_client"),
        patch(
            f"services.knowledge_fs.{kind}_store._execute_window",
            side_effect=[{"points": [], "matches": []}, RuntimeError("private")],
        ),
    ):
        response = bridge.post(f"/{kind}s", headers=HEADERS, json=search(kind, packed(IDS[:8192])))
        assert response.status_code == 503
        assert b"private" not in response.data


@pytest.mark.parametrize(("header", "expected"), [("bad", 400), ("1", 503)])
def test_expired_or_invalid_vector_budget_stops_before_client(bridge: FlaskClient, header: str, expected: int) -> None:
    with patch("controllers.inner_api.knowledge_fs.vectors.configured_vector_client") as configure:
        response = bridge.post(
            "/vectors",
            headers={**HEADERS, "X-Knowledge-FS-Deadline-Ms": header},
            json=search("vector", packed(IDS[:4096])),
        )
        assert response.status_code == expected
        configure.assert_not_called()


@pytest.mark.parametrize("kind", ["text", "vector"])
def test_blocking_provider_consuming_deadline_prevents_later_windows(bridge: FlaskClient, kind: str) -> None:
    base = f"controllers.inner_api.knowledge_fs.{kind}s"
    with (
        patch(f"{base}.configured_{kind}_client"),
        patch("services.knowledge_fs.search_deadline.time.monotonic", return_value=10) as clock,
        patch(f"services.knowledge_fs.{kind}_store._execute_window") as native,
    ):

        def block(*_args: object) -> dict[str, list[object]]:
            clock.return_value = 80
            return {"points": [], "matches": []}

        native.side_effect = block
        response = bridge.post(f"/{kind}s", headers=HEADERS, json=search(kind, packed(IDS[:8192])))
        assert response.status_code == 503
        assert native.call_count == 1
