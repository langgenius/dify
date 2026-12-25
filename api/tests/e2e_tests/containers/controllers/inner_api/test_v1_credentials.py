from __future__ import annotations

from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from configs import dify_config
from graphon.model_runtime.entities.model_entities import ModelType
from models.enums import CredentialSourceType
from models.model import DifySetup
from models.provider import LoadBalancingModelConfig

INNER_KEY = "container-inner-v1-p2-key"
HEADERS = {"X-Inner-Api-Key": INNER_KEY}


def _enable_inner_api(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    db_session.add(DifySetup(version="inner-v1-p2-integration-test", instance_id=str(uuid4())))
    db_session.commit()
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", INNER_KEY)


def test_inner_v1_providers_and_model_credentials_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)
    tenant_id = str(uuid4())
    cred_id = str(uuid4())

    cred = test_client_with_containers.post(
        "/inner/api/v1/provider-credentials",
        json={
            "id": cred_id,
            "tenant_id": tenant_id,
            "provider_name": "openai",
            "credential_name": "primary",
            "encrypted_config": "enc-1",
        },
        headers=HEADERS,
    )
    assert cred.status_code == 201
    assert cred.get_json()["id"] == cred_id

    model_cred = test_client_with_containers.post(
        "/inner/api/v1/provider-model-credentials",
        json={
            "tenant_id": tenant_id,
            "provider_name": "openai",
            "model_name": "gpt-4o-mini",
            "model_type": "llm",
            "credential_name": "custom-cred",
            "encrypted_config": "enc-m1",
        },
        headers=HEADERS,
    )
    assert model_cred.status_code == 201
    model_cred_id = model_cred.get_json()["id"]

    prov = test_client_with_containers.post(
        "/inner/api/v1/providers",
        json={"tenant_id": tenant_id, "provider_name": "openai", "credential_id": cred_id},
        headers=HEADERS,
    )
    assert prov.status_code == 201
    prov_id = prov.get_json()["id"]

    prov_search = test_client_with_containers.post(
        "/inner/api/v1/providers:search",
        json={"tenant_id": tenant_id, "credential_id_in": [cred_id], "is_valid": True},
        headers=HEADERS,
    )
    assert prov_search.status_code == 200
    assert prov_search.get_json()["total"] == 1
    assert prov_search.get_json()["items"][0]["id"] == prov_id

    pm = test_client_with_containers.post(
        "/inner/api/v1/provider-models",
        json={
            "tenant_id": tenant_id,
            "provider_name": "openai",
            "model_name": "gpt-4o-mini",
            "model_type": "llm",
            "credential_id": model_cred_id,
        },
        headers=HEADERS,
    )
    assert pm.status_code == 201
    pm_id = pm.get_json()["id"]

    pm_search = test_client_with_containers.post(
        "/inner/api/v1/provider-models:search",
        json={"tenant_id_in": [tenant_id], "model_name_icontains": "4o-mini", "is_valid": True},
        headers=HEADERS,
    )
    assert pm_search.status_code == 200
    assert [item["id"] for item in pm_search.get_json()["items"]] == [pm_id]

    db_session_with_containers.add(
        LoadBalancingModelConfig(
            tenant_id=tenant_id,
            provider_name="openai",
            model_name="gpt-4o-mini",
            model_type=ModelType.LLM,
            name="lb-1",
            encrypted_config="old",
            credential_id=cred_id,
            credential_source_type=CredentialSourceType.PROVIDER,
        )
    )
    db_session_with_containers.commit()

    lb_upd = test_client_with_containers.post(
        "/inner/api/v1/load-balancing-model-configs:updateByCredential",
        json={
            "credential_id": cred_id,
            "credential_source_type": "provider",
            "encrypted_config": "rotated-enc",
            "name": "lb-rotated",
        },
        headers=HEADERS,
    )
    assert lb_upd.status_code == 200
    assert lb_upd.get_json() == {"updated": 1}

    lb_del = test_client_with_containers.post(
        "/inner/api/v1/load-balancing-model-configs:batchDelete",
        json={"credential_ids": [cred_id], "credential_source_type": "provider"},
        headers=HEADERS,
    )
    assert lb_del.status_code == 200
    assert lb_del.get_json() == {"deleted": 1}

    # Constrained batchDelete rejects empty scope and cleans up when scoped.
    assert (
        test_client_with_containers.post("/inner/api/v1/providers:batchDelete", json={}, headers=HEADERS).status_code
        == 400
    )
    assert test_client_with_containers.post(
        "/inner/api/v1/providers:batchDelete",
        json={"tenant_id": tenant_id},
        headers=HEADERS,
    ).get_json() == {"deleted": 1}
    assert test_client_with_containers.post(
        "/inner/api/v1/provider-credentials:batchDelete",
        json={"ids": [cred_id]},
        headers=HEADERS,
    ).get_json() == {"deleted": 1}
    assert test_client_with_containers.post(
        "/inner/api/v1/provider-model-credentials:batchDelete",
        json={"ids": [model_cred_id]},
        headers=HEADERS,
    ).get_json() == {"deleted": 1}


def test_inner_v1_tool_builtin_providers_set_default_in_postgres(
    db_session_with_containers: Session,
    test_client_with_containers: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_inner_api(db_session_with_containers, monkeypatch)
    tenant_id = str(uuid4())
    user_id = str(uuid4())

    batch = test_client_with_containers.post(
        "/inner/api/v1/tool-builtin-providers:batchCreate",
        json={
            "items": [
                {
                    "name": "api-1",
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "provider": "tavily",
                    "is_default": True,
                    "credential_type": "api-key",
                },
                {
                    "name": "api-2",
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "provider": "tavily",
                    "is_default": False,
                    "credential_type": "api-key",
                },
            ]
        },
        headers=HEADERS,
    )
    assert batch.status_code == 201
    p1_id, p2_id = [item["id"] for item in batch.get_json()["items"]]

    promoted = test_client_with_containers.post(
        f"/inner/api/v1/tool-builtin-providers/{p2_id}:setDefault",
        headers=HEADERS,
    )
    assert promoted.status_code == 200
    assert promoted.get_json()["is_default"] is True

    search = test_client_with_containers.post(
        "/inner/api/v1/tool-builtin-providers:search",
        json={"tenant_id_in": [tenant_id], "provider_in": ["tavily"], "is_default": True},
        headers=HEADERS,
    )
    assert search.status_code == 200
    assert [item["id"] for item in search.get_json()["items"]] == [p2_id]

    assert test_client_with_containers.post(
        "/inner/api/v1/tool-builtin-providers:batchDelete",
        json={"ids": [p1_id, p2_id]},
        headers=HEADERS,
    ).get_json() == {"deleted": 2}
