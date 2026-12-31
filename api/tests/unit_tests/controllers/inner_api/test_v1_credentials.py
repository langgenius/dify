"""End-to-end HTTP + SQLite persistence tests for generic inner API v1 P2 credential endpoints."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.inner_api import bp
from controllers.inner_api.v1 import credentials as v1_credentials
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.entities.model_entities import ModelType
from models.enums import CredentialSourceType
from models.provider import LoadBalancingModelConfig

INNER_KEY = "test-inner-v1-p2-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


@pytest.fixture(scope="module")
def _inner_v1_p2_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def inner_v1_p2_client(
    _inner_v1_p2_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> FlaskClient:
    config_overrides(INNER_API=True, INNER_API_KEY=INNER_KEY)
    redis, _ = redis_transport
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=dify_config.DEPLOYMENT_EDITION,
        initialization_password="",
        redis=redis,
    )
    monkeypatch.setattr(v1_credentials, "application_services", lambda: services)
    monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
    return _inner_v1_p2_app.test_client()


def test_providers_models_credentials_and_load_balancing_crud(
    inner_v1_p2_client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant_id = str(uuid4())
    cred_id = str(uuid4())

    # Batch-create provider credentials with explicit ID.
    batch_cred = inner_v1_p2_client.post(
        "/inner/api/v1/provider-credentials:batchCreate",
        json={
            "items": [
                {
                    "id": cred_id,
                    "tenant_id": tenant_id,
                    "provider_name": "openai",
                    "credential_name": "prod-key",
                    "encrypted_config": "enc-v1",
                }
            ]
        },
        headers=HEADERS,
    )
    assert batch_cred.status_code == 201
    assert batch_cred.get_json()["items"][0]["id"] == cred_id

    # Update provider credential with tenant guard.
    assert (
        inner_v1_p2_client.patch(
            f"/inner/api/v1/provider-credentials/{cred_id}",
            json={"credential_name": "wrong", "expected_tenant_id": str(uuid4())},
            headers=HEADERS,
        ).status_code
        == 404
    )
    upd_cred = inner_v1_p2_client.patch(
        f"/inner/api/v1/provider-credentials/{cred_id}",
        json={"credential_name": "prod-key-v2", "encrypted_config": "enc-v2", "expected_tenant_id": tenant_id},
        headers=HEADERS,
    )
    assert upd_cred.status_code == 200
    assert upd_cred.get_json()["credential_name"] == "prod-key-v2"

    # Provider create + clear_credential_id + search.
    prov = inner_v1_p2_client.post(
        "/inner/api/v1/providers",
        json={"tenant_id": tenant_id, "provider_name": "openai", "credential_id": cred_id},
        headers=HEADERS,
    )
    assert prov.status_code == 201
    prov_id = prov.get_json()["id"]

    cleared = inner_v1_p2_client.patch(
        f"/inner/api/v1/providers/{prov_id}",
        json={"clear_credential_id": True},
        headers=HEADERS,
    )
    assert cleared.status_code == 200
    assert cleared.get_json()["credential_id"] is None

    # ProviderModel create + search + delete.
    pm = inner_v1_p2_client.post(
        "/inner/api/v1/provider-models",
        json={
            "tenant_id": tenant_id,
            "provider_name": "openai",
            "model_name": "gpt-4o",
            "model_type": "llm",
            "credential_id": cred_id,
        },
        headers=HEADERS,
    )
    assert pm.status_code == 201
    pm_id = pm.get_json()["id"]
    assert inner_v1_p2_client.delete(f"/inner/api/v1/provider-models/{pm_id}", headers=HEADERS).status_code == 200

    # Load balancing snapshot update & batch delete.
    with sqlite_session_factory.begin() as session:
        session.add(
            LoadBalancingModelConfig(
                tenant_id=tenant_id,
                provider_name="openai",
                model_name="gpt-4o",
                model_type=ModelType.LLM,
                name="old",
                encrypted_config="old-enc",
                credential_id=cred_id,
                credential_source_type=CredentialSourceType.PROVIDER,
            )
        )
    lb_upd = inner_v1_p2_client.post(
        "/inner/api/v1/load-balancing-model-configs:updateByCredential",
        json={
            "credential_id": cred_id,
            "credential_source_type": "provider",
            "encrypted_config": "new-enc",
            "name": "rotated",
        },
        headers=HEADERS,
    )
    assert lb_upd.status_code == 200
    assert lb_upd.get_json() == {"updated": 1}

    lb_del = inner_v1_p2_client.post(
        "/inner/api/v1/load-balancing-model-configs:batchDelete",
        json={"credential_ids": [cred_id], "credential_source_type": "provider"},
        headers=HEADERS,
    )
    assert lb_del.status_code == 200
    assert lb_del.get_json() == {"deleted": 1}

    # Provider model credentials: batchCreate, duplicate ID -> 409, rename model, provider_name_not_in.
    mc_id = str(uuid4())
    mc_batch = inner_v1_p2_client.post(
        "/inner/api/v1/provider-model-credentials:batchCreate",
        json={
            "items": [
                {
                    "id": mc_id,
                    "tenant_id": tenant_id,
                    "provider_name": "openai",
                    "model_name": "gpt-4o",
                    "model_type": "llm",
                    "credential_name": "mc-1",
                    "encrypted_config": "enc-mc",
                }
            ]
        },
        headers=HEADERS,
    )
    assert mc_batch.status_code == 201
    assert len(mc_batch.get_json()["items"]) == 1

    mc_dup = inner_v1_p2_client.post(
        "/inner/api/v1/provider-model-credentials",
        json={
            "id": mc_id,
            "tenant_id": tenant_id,
            "provider_name": "openai",
            "model_name": "gpt-4o",
            "model_type": "llm",
            "credential_name": "mc-dup",
            "encrypted_config": "enc-mc",
        },
        headers=HEADERS,
    )
    assert mc_dup.status_code == 409

    mc_patch = inner_v1_p2_client.patch(
        f"/inner/api/v1/provider-model-credentials/{mc_id}",
        json={"model_name": "gpt-4.1", "expected_tenant_id": tenant_id},
        headers=HEADERS,
    )
    assert mc_patch.status_code == 200
    assert mc_patch.get_json()["model_name"] == "gpt-4.1"

    mc_excluded = inner_v1_p2_client.post(
        "/inner/api/v1/provider-model-credentials:search",
        json={"tenant_id_in": [tenant_id], "provider_name_not_in": ["openai"]},
        headers=HEADERS,
    )
    assert mc_excluded.status_code == 200
    assert mc_excluded.get_json()["total"] == 0


def test_tool_builtin_provider_batch_create_and_set_default(inner_v1_p2_client: FlaskClient) -> None:
    tenant_id = str(uuid4())
    user_id = str(uuid4())

    batch = inner_v1_p2_client.post(
        "/inner/api/v1/tool-builtin-providers:batchCreate",
        json={
            "items": [
                {
                    "name": "key-1",
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "provider": "google",
                    "is_default": True,
                    "credential_type": "api-key",
                },
                {
                    "name": "key-2",
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "provider": "google",
                    "is_default": False,
                    "credential_type": "api-key",
                },
                {
                    "name": "oauth-1",
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "provider": "google",
                    "is_default": False,
                    "credential_type": "oauth2",
                },
            ]
        },
        headers=HEADERS,
    )
    assert batch.status_code == 201
    items = batch.get_json()["items"]
    key1_id, key2_id, oauth_id = items[0]["id"], items[1]["id"], items[2]["id"]

    # OAuth2 credential cannot become default api-key -> 400.
    assert (
        inner_v1_p2_client.post(
            f"/inner/api/v1/tool-builtin-providers/{oauth_id}:setDefault", headers=HEADERS
        ).status_code
        == 400
    )

    # Promoting key-2 atomically clears is_default on key-1.
    promoted = inner_v1_p2_client.post(f"/inner/api/v1/tool-builtin-providers/{key2_id}:setDefault", headers=HEADERS)
    assert promoted.status_code == 200
    assert promoted.get_json()["is_default"] is True

    key1 = inner_v1_p2_client.get(f"/inner/api/v1/tool-builtin-providers/{key1_id}", headers=HEADERS)
    assert key1.status_code == 200
    assert key1.get_json()["is_default"] is False
