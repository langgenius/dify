"""Contract of the Dify tenant-binding endpoint as used by KnowledgeFS."""

import base64
import hmac
import json
import time
from collections.abc import Callable
from typing import Never
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dify_vdb_tidb_on_qdrant.tidb_service import TidbService
from flask import Flask
from flask.testing import FlaskClient
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from controllers.inner_api import bp
from extensions.ext_redis import RedisClientWrapper
from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from repositories.knowledge.embedding.tidb_binding_repository import SQLAlchemyTidbBindingRepository
from services.knowledge.embedding import tidb
from services.knowledge.embedding.vector import VectorRuntime
from services.knowledge_fs import tidb_binding
from services.vector_space_admission_service import VectorSpaceAdmissionError, VectorSpaceAdmissionUnavailableError
from tests.helpers.unit.redis_commands import RedisCommandEmulator

TENANT = "018f0d60-7a49-7cc2-9c1b-5b36f18f0001"
PATH = "/inner/api/knowledge-fs/tidb-binding"
KEY = bytes(range(32))
ADMISSION = {"batch_id": "a" * 64, "point_count": 12, "dimension": 3072}


def _unexpected_lookup(_value: object) -> Never:
    raise AssertionError("TiDB binding should not resolve embeddings or collection names")


@pytest.fixture(autouse=True)
def redis_commands(
    redis_transport: tuple[RedisClientWrapper, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> RedisCommandEmulator:
    redis, commands = redis_transport
    emulator = RedisCommandEmulator()
    commands.side_effect = emulator
    monkeypatch.setattr(tidb_binding, "redis_client", redis)
    return emulator


@pytest.fixture(scope="module")
def _tidb_binding_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def client(
    _tidb_binding_app: Flask,
    sqlite_engine: Engine,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> FlaskClient:
    config_overrides(
        PLUGIN_DAEMON_KEY="enabled",
        INNER_API_KEY_FOR_PLUGIN="trusted-key",
        VECTOR_STORE="tidb_on_qdrant",
        KNOWLEDGE_TIDB_BINDING_KEY=SecretStr(KEY.hex()),
        TIDB_API_URL="https://tidb.test",
        TIDB_PUBLIC_KEY="test-only",
        TIDB_PRIVATE_KEY="test-only",
    )
    monkeypatch.setattr(
        TidbService,
        "get_tidb_serverless_cluster",
        lambda *_args: {"endpoints": {"public": {"host": "gateway.test", "port": 4000}}},
    )
    with Session(sqlite_engine) as session, session.begin():
        session.add(
            TidbAuthBinding(
                tenant_id=TENANT,
                cluster_id="tenant-cluster",
                cluster_name="tenant-cluster",
                status=TidbAuthBindingStatus.ACTIVE,
                active=True,
                account="tenant-account",
                password="tenant-password",
                qdrant_endpoint="https://qdrant-gateway.test",
            )
        )
    monkeypatch.setitem(
        _tidb_binding_app.extensions,
        "knowledge_vectors",
        VectorRuntime(
            embedding=_unexpected_lookup,
            collection_name=_unexpected_lookup,
            tidb=tidb.TidbBindingService(SQLAlchemyTidbBindingRepository(sessionmaker(sqlite_engine))),
        ),
    )
    return _tidb_binding_app.test_client()


def envelope(**changes: object) -> dict[str, object]:
    return {"tenant_id": TENANT, "allow_create": False, "issued_at": int(time.time()), "nonce": uuid4().hex, **changes}


def post(
    client: FlaskClient, data: dict[str, object], *, inner: str = "trusted-key", suffix: bytes = b""
) -> TestResponse:
    body = json.dumps(data, separators=(",", ":")).encode()
    signature = hmac.digest(KEY, b"kfs-tidb-request-v1\n" + body, "sha256").hex()
    return client.post(
        PATH,
        data=body + suffix,
        headers={
            "Content-Type": "application/json",
            "X-Inner-Api-Key": inner,
            "X-Knowledge-FS-Signature": signature,
        },
    )


def unseal(response: TestResponse, nonce: object) -> dict[str, object]:
    assert response.status_code == 200
    assert response.cache_control.no_store
    body = response.json
    assert isinstance(body, dict)
    assert set(body) == {"sealed"}
    sealed = base64.b64decode(body["sealed"], validate=True)
    aad = f"kfs-tidb-response-v1\n{TENANT}\n{nonce}".encode()
    with pytest.raises(InvalidTag):
        AESGCM(KEY).decrypt(sealed[:12], sealed[12:], aad)
    response_key = hmac.digest(KEY, b"kfs-tidb-response-key-v1", "sha256")
    return json.loads(AESGCM(response_key).decrypt(sealed[:12], sealed[12:], aad))


def test_issued_binding_is_authenticated_once_and_bound_to_request(
    client: FlaskClient, redis_commands: RedisCommandEmulator
) -> None:
    request = envelope()
    response = post(client, request)
    assert unseal(response, request["nonce"]) == {
        "tenantId": TENANT,
        "clusterId": "tenant-cluster",
        "account": "tenant-account",
        "password": "tenant-password",
        "qdrantUrl": "https://qdrant-gateway.test:6333",
        "sqlHost": "gateway.test",
        "sqlPort": 4000,
    }
    assert b"tenant-password" not in response.data
    assert list(redis_commands.values.values()) == [b"1"]
    with pytest.raises(InvalidTag):
        unseal(response, uuid4().hex)
    assert post(client, request).status_code == 403


def test_request_checks_auth_signature_and_timestamp_before_redis(
    client: FlaskClient, redis_commands: RedisCommandEmulator
) -> None:
    assert post(client, envelope(), inner="invalid").status_code == 404
    assert post(client, envelope(), suffix=b"{").status_code == 403
    assert client.post(PATH, headers={"X-Inner-Api-Key": "trusted-key"}).status_code == 403
    for offset in [-120, 120]:
        assert post(client, envelope(issued_at=int(time.time()) + offset)).status_code == 403
    assert not redis_commands.values


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": TENANT.upper()},
        {"tenant_id": "wrong-id"},
        {"allow_create": 1},
        {"nonce": "01"},
        {"qdrantUrl": "https://untrusted"},
        {"admission": ADMISSION},
        {"admission_only": True, "allow_create": True},
        {"allow_create": True, "admission": {**ADMISSION, "point_count": 65}},
        {"allow_create": True, "admission": {**ADMISSION, "extra": True}},
    ],
)
def test_invalid_request_is_rejected_before_provisioning(client: FlaskClient, changes: dict[str, object]) -> None:
    assert post(client, envelope(**changes)).status_code == 400


@pytest.mark.parametrize(
    "overrides",
    [
        {"KNOWLEDGE_TIDB_BINDING_KEY": None},
        {"KNOWLEDGE_TIDB_BINDING_KEY": SecretStr("bad")},
        {"VECTOR_STORE": "qdrant"},
        {"KNOWLEDGE_FS_ENABLED": False},
    ],
)
def test_unconfigured_or_wrong_backend_is_closed(
    client: FlaskClient, overrides: dict[str, object], config_overrides: Callable[..., None]
) -> None:
    config_overrides(**overrides)
    assert post(client, envelope()).status_code == 404


def test_nonce_storage_failure_is_not_an_authorization(
    client: FlaskClient, redis_commands: RedisCommandEmulator
) -> None:
    redis_commands.failing.add("SET")
    response = post(client, envelope())
    assert response.status_code == 503
    assert "Retry-After" not in response.headers


def test_admission_only_does_not_resolve_or_disclose_a_binding(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[dict[str, object]] = []

    def record(_self: object, **args: object) -> None:
        recorded.append(args)

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A quota-only request must skip binding resolution")

    monkeypatch.setattr(tidb_binding.VectorSpaceAdmissionService, "ensure_external_points_can_be_indexed", record)
    monkeypatch.setattr(tidb_binding, "resolve_tidb_auth_binding", unexpected)
    request = envelope(allow_create=True, admission=ADMISSION, admission_only=True)
    assert unseal(post(client, request), request["nonce"]) == {"tenantId": TENANT, "admitted": True}
    assert recorded == [{"tenant_id": TENANT, **ADMISSION}]


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (VectorSpaceAdmissionError("tenant-password"), 413),
        (VectorSpaceAdmissionUnavailableError("tenant-password"), 503),
    ],
)
def test_quota_failure_is_sanitized_and_prevents_allocation(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, error: Exception, status: int
) -> None:
    def deny(_self: object, **_kwargs: object) -> None:
        raise error

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Denied quota must not allocate a cluster")

    monkeypatch.setattr(tidb_binding.VectorSpaceAdmissionService, "ensure_external_points_can_be_indexed", deny)
    monkeypatch.setattr(tidb_binding, "resolve_tidb_auth_binding", unexpected)
    response = post(client, envelope(allow_create=True, admission=ADMISSION))
    assert response.status_code == status
    assert b"tenant-password" not in response.data
    assert "Retry-After" not in response.headers


@pytest.mark.parametrize(("pending", "allow_create"), [(True, True), (True, False), (False, False)])
def test_only_pending_allocations_are_retryable(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, pending: bool, allow_create: bool
) -> None:
    calls: list[tuple[str, bool]] = []

    def fail(tenant_id: str, *, allow_create: bool) -> None:
        calls.append((tenant_id, allow_create))
        if pending:
            raise tidb.TidbBindingPendingError("tenant-password")
        raise tidb.TidbBindingUnavailableError("tenant-password")

    monkeypatch.setattr(tidb_binding, "resolve_tidb_auth_binding", fail)
    response = post(client, envelope(allow_create=allow_create))
    assert calls == [(TENANT, allow_create)]
    assert response.status_code == 503
    assert ("Retry-After" in response.headers) == (pending and allow_create)
    assert b"tenant-password" not in response.data


def test_missing_cloud_metadata_allows_existing_vector_access(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine, config_overrides: Callable[..., None]
) -> None:
    def fail(*_args: str) -> None:
        raise RuntimeError("tenant-password")

    monkeypatch.setattr(TidbService, "get_tidb_serverless_cluster", fail)
    config_overrides(TIDB_ON_QDRANT_URL="https://cluster.test:443/")
    with Session(sqlite_engine) as session, session.begin():
        session.scalars(select(TidbAuthBinding)).one().qdrant_endpoint = None
    request = envelope(allow_create=True, admission=ADMISSION)
    result = unseal(post(client, request), request["nonce"])
    assert result["qdrantUrl"] == "https://cluster.test:443"
    assert (result["sqlHost"], result["sqlPort"]) == ("", 0)


@pytest.mark.parametrize(
    "endpoint", ["http://cluster.test", "https://name:password@cluster.test", "https://host?param=1"]
)
def test_refuse_insecure_or_ambiguous_gateway(client: FlaskClient, sqlite_engine: Engine, endpoint: str) -> None:
    with Session(sqlite_engine) as session, session.begin():
        session.scalars(select(TidbAuthBinding)).one().qdrant_endpoint = endpoint
    response = post(client, envelope())
    assert response.status_code == 503
    assert b"password" not in response.data


def test_fresh_lookup_observes_changed_sql_endpoint(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    request = envelope()
    assert unseal(post(client, request), request["nonce"])["sqlHost"] == "gateway.test"
    monkeypatch.setattr(
        TidbService,
        "get_tidb_serverless_cluster",
        lambda *_args: {"endpoints": {"public": {"host": "moved.test", "port": 4001}}},
    )
    request = envelope()
    result = unseal(post(client, request), request["nonce"])
    assert (result["sqlHost"], result["sqlPort"]) == ("moved.test", 4001)


def test_resolver_owner_mismatch_cannot_issue_cross_tenant_credentials(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine
) -> None:
    with Session(sqlite_engine) as session:
        other = session.scalars(select(TidbAuthBinding)).one()
    monkeypatch.setattr(tidb_binding, "resolve_tidb_auth_binding", lambda *_args, **_kwargs: other)
    response = post(client, envelope(tenant_id=str(uuid4())))
    assert response.status_code == 503
    assert response.cache_control.no_store
    assert b"sealed" not in response.data


def test_body_cap_rejects_a_data_payload_before_nonce_storage(
    client: FlaskClient, redis_commands: RedisCommandEmulator
) -> None:
    response = post(client, envelope(text="a" * 8192))
    assert response.status_code == 413
    assert not redis_commands.values
