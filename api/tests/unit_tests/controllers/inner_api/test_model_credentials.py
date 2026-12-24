"""Exercise Enterprise activation against the stored workspace credentials."""

from collections.abc import Callable
from datetime import datetime
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from controllers.inner_api import bp
from core.db import session_factory
from core.helper import encrypter
from core.plugin.entities.plugin_daemon import PluginModelProviderEntity
from core.plugin.impl.model import PluginModelClient
from enums import DeploymentEdition
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod, ProviderEntity
from models.engine import db
from models.provider import (
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderModelCredential,
    ProviderType,
    TenantPreferredModelProvider,
)

ACTIVATE_PATH = "/inner/api/enterprise/model-credentials/activate"
INNER_HEADERS = {"X-Inner-Api-Key": "fixture-inner-key"}
PLUGIN_ID = "example/activation"
PROVIDER = f"{PLUGIN_ID}/activation"


@pytest.fixture(scope="module")
def _credential_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def credential_client(
    _credential_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> FlaskClient:
    """Bind the real route and its provider service to isolated SQLite and a local plugin catalog."""
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        INNER_API=True,
        INNER_API_KEY=INNER_HEADERS["X-Inner-Api-Key"],
        PLUGIN_MODEL_PROVIDERS_CACHE_ENABLED=False,
    )
    monkeypatch.setattr(session_factory, "_session_maker", sqlite_session_factory)
    monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
    # The fixture credentials hold no encrypted fields, so no workspace key is needed.
    monkeypatch.setattr(encrypter, "get_decrypt_decoding", lambda _tenant_id: None)

    def fetch_providers(_client: PluginModelClient, tenant_id: str) -> list[PluginModelProviderEntity]:
        """Return one installed custom provider for the workspace without contacting the plugin daemon."""
        return [
            PluginModelProviderEntity(
                id="fixture-provider",
                created_at=datetime(2026, 1, 1),
                updated_at=datetime(2026, 1, 1),
                provider="activation",
                tenant_id=tenant_id,
                plugin_unique_identifier=PLUGIN_ID,
                plugin_id=PLUGIN_ID,
                declaration=ProviderEntity(
                    provider="activation",
                    label=I18nObject(en_US="Activation fixture"),
                    supported_model_types=[ModelType.LLM],
                    configurate_methods=[ConfigurateMethod.CUSTOMIZABLE_MODEL],
                ),
            )
        ]

    monkeypatch.setattr(PluginModelClient, "fetch_model_providers", fetch_providers)
    return _credential_app.test_client()


def _activate(
    client: FlaskClient,
    tenant_id: str,
    credential_id: str,
    target: dict[str, str],
    *,
    provider: str = PROVIDER,
) -> TestResponse:
    """Submit an authenticated activation request for the given provider and target."""
    return client.post(
        ACTIVATE_PATH,
        json={"tenant_id": tenant_id, "provider": provider, "credential_id": credential_id, "target": target},
        headers=INNER_HEADERS,
    )


def test_enterprise_model_credential_activation_requires_inner_key(credential_client: FlaskClient) -> None:
    response = credential_client.post(ACTIVATE_PATH, json={})
    assert response.status_code == 401


# spec: credential-management/ee-activate-the-first-assigned-provider-credential
def test_enterprise_activation_initializes_assigned_provider_credential(
    credential_client: FlaskClient, sqlite_session: Session
) -> None:
    """An assigned provider credential can be activated repeatedly before a provider record exists."""
    tenant_id = str(uuid4())
    credential = ProviderCredential(
        tenant_id=tenant_id, provider_name=PROVIDER, credential_name="Assigned", encrypted_config="{}"
    )
    sqlite_session.add(credential)
    sqlite_session.commit()

    for _ in range(2):
        response = _activate(credential_client, tenant_id, credential.id, {"scope": "provider"})
        assert response.status_code == 200
        assert response.json == {"credential_id": credential.id}

    active = sqlite_session.scalars(select(Provider)).one()
    assert (active.tenant_id, active.provider_name, active.credential_id) == (tenant_id, PROVIDER, credential.id)
    assert active.is_valid


# spec: credential-management/ee-activate-the-first-assigned-custom-model-credential
def test_enterprise_activation_initializes_assigned_custom_model_credential(
    credential_client: FlaskClient, sqlite_session: Session
) -> None:
    """An assigned custom model credential can be activated repeatedly before a model record exists."""
    tenant_id = str(uuid4())
    credential = ProviderModelCredential(
        tenant_id=tenant_id,
        provider_name=PROVIDER,
        model_name="custom-model",
        model_type=ModelType.LLM,
        credential_name="Assigned",
        encrypted_config="{}",
    )
    sqlite_session.add(credential)
    sqlite_session.commit()

    target = {"scope": "model", "model_type": ModelType.LLM.value, "model": "custom-model"}
    for _ in range(2):
        response = _activate(credential_client, tenant_id, credential.id, target)
        assert response.status_code == 200
        assert response.json == {"credential_id": credential.id}

    active = sqlite_session.scalars(select(ProviderModel)).one()
    assert (active.tenant_id, active.model_name, active.credential_id) == (tenant_id, "custom-model", credential.id)
    assert active.is_valid


@pytest.mark.parametrize(
    ("scope", "same_credential", "preference"),
    [
        pytest.param("provider", True, None, id="provider-same-default-selection"),
        pytest.param("provider", True, ProviderType.CUSTOM, id="provider-same-custom-selection"),
        pytest.param("provider", True, ProviderType.SYSTEM, id="provider-competing-preference"),
        pytest.param("provider", False, ProviderType.CUSTOM, id="provider-competing-selection"),
        pytest.param("model", True, None, id="model-same-selection"),
        pytest.param("model", False, None, id="model-competing-selection"),
    ],
)
# spec: credential-management/ee-concurrent-first-activation-preserves-the-selected-credential
def test_concurrent_first_activation_preserves_the_selected_credential(
    credential_client: FlaskClient,
    sqlite_session: Session,
    scope: str,
    same_credential: bool,
    preference: ProviderType | None,
) -> None:
    """Commit a competing first selection before the activation request flushes its insert."""
    tenant_id = str(uuid4())
    target = {"scope": scope}
    credentials: list[ProviderCredential | ProviderModelCredential]
    if scope == "model":
        target.update(model_type=ModelType.LLM.value, model="custom-model")
        credentials = [
            ProviderModelCredential(
                tenant_id=tenant_id,
                provider_name=PROVIDER,
                model_name="custom-model",
                model_type=ModelType.LLM,
                credential_name=name,
                encrypted_config="{}",
            )
            for name in ("Requested", "Existing")
        ]
    else:
        credentials = [
            ProviderCredential(tenant_id=tenant_id, provider_name=PROVIDER, credential_name=name, encrypted_config="{}")
            for name in ("Requested", "Existing")
        ]
    sqlite_session.add_all(credentials)
    sqlite_session.commit()
    requested_id, existing_id = (row.id for row in credentials)
    selected_id = requested_id if same_credential else existing_id

    competing_rows: list[ProviderModel | Provider | TenantPreferredModelProvider]
    if scope == "model":
        competing_rows = [
            ProviderModel(
                tenant_id=tenant_id,
                provider_name=PROVIDER,
                model_name="custom-model",
                model_type=ModelType.LLM,
                credential_id=selected_id,
                is_valid=True,
            )
        ]
    else:
        competing_rows = [
            Provider(
                tenant_id=tenant_id,
                provider_name=PROVIDER,
                provider_type=ProviderType.CUSTOM,
                credential_id=selected_id,
                is_valid=True,
            ),
        ]
        if preference is not None:
            competing_rows.append(
                TenantPreferredModelProvider(
                    tenant_id=tenant_id, provider_name=PROVIDER, preferred_provider_type=preference
                )
            )

    competing_write_committed = False

    def commit_competing_selection(session: Session, _flush_context: object, _instances: object) -> None:
        """Interleave two actual database writes after the activation has read the missing target."""
        nonlocal competing_write_committed
        if competing_write_committed or not any(isinstance(row, (Provider, ProviderModel)) for row in session.new):
            return
        competing_write_committed = True
        sqlite_session.add_all(competing_rows)
        sqlite_session.commit()

    event.listen(Session, "before_flush", commit_competing_selection)
    try:
        response = _activate(credential_client, tenant_id, requested_id, target)
    finally:
        event.remove(Session, "before_flush", commit_competing_selection)

    assert competing_write_committed
    already_active = same_credential and preference != ProviderType.SYSTEM
    if already_active:
        assert response.status_code == 200
        assert response.json == {"credential_id": requested_id}
    else:
        assert response.status_code == 409
        assert response.json is not None
        assert response.json["message"].endswith("Retry the activation.")

    if scope == "model":
        assert sqlite_session.scalars(select(ProviderModel.credential_id)).one() == selected_id
    else:
        assert sqlite_session.scalars(select(Provider.credential_id)).one() == selected_id
        assert (
            sqlite_session.scalars(select(TenantPreferredModelProvider.preferred_provider_type)).first() == preference
        )

    if not already_active:
        retry = _activate(credential_client, tenant_id, requested_id, target)
        assert retry.status_code == 200
        assert retry.json == {"credential_id": requested_id}


def test_custom_model_activation_preserves_unrelated_integrity_errors(
    credential_client: FlaskClient, sqlite_session: Session
) -> None:
    """An unrelated write rejection rolls back the attempt and remains a server error."""
    tenant_id = str(uuid4())
    credential = ProviderModelCredential(
        tenant_id=tenant_id,
        provider_name=PROVIDER,
        model_name="custom-model",
        model_type=ModelType.LLM,
        credential_name="Assigned",
        encrypted_config="{}",
    )
    sqlite_session.add(credential)
    sqlite_session.execute(
        text(
            """
            CREATE TRIGGER reject_provider_model_insert
            BEFORE INSERT ON provider_models
            BEGIN
                SELECT RAISE(ABORT, 'fixture write rejection');
            END
            """
        )
    )
    sqlite_session.commit()

    response = _activate(
        credential_client,
        tenant_id,
        credential.id,
        {"scope": "model", "model_type": ModelType.LLM.value, "model": "custom-model"},
    )

    assert response.status_code == 500
    assert sqlite_session.scalars(select(ProviderModel)).first() is None


@pytest.mark.parametrize("provider", [PROVIDER, f"{PLUGIN_ID}/missing"], ids=["other-workspace", "missing-provider"])
def test_enterprise_activation_does_not_expose_an_unavailable_credential(
    credential_client: FlaskClient, sqlite_session: Session, provider: str
) -> None:
    """Foreign credentials and missing providers both return the same error without creating a provider."""
    credential = ProviderCredential(
        tenant_id=str(uuid4()), provider_name=PROVIDER, credential_name="Foreign", encrypted_config="{}"
    )
    sqlite_session.add(credential)
    sqlite_session.commit()

    response = _activate(credential_client, str(uuid4()), credential.id, {"scope": "provider"}, provider=provider)

    assert response.status_code == 404
    assert response.json is not None
    assert response.json["message"].startswith("Model provider or credential not found in the requested workspace.")
    assert sqlite_session.scalars(select(Provider)).first() is None
