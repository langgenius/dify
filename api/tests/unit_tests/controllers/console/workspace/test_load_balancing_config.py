"""Unit tests for load balancing credential validation APIs."""

from __future__ import annotations

import builtins
import importlib
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from types import ModuleType
from unittest.mock import ANY, MagicMock, create_autospec

import pytest
from flask import Flask, g
from flask.views import MethodView
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from constants import HIDDEN_VALUE
from controllers.console.workspace.load_balancing_config import (
    LoadBalancingConfigCredentialsValidateApi,
    LoadBalancingCredentialPayload,
    LoadBalancingCredentialValidateResponse,
)
from controllers.console.wraps import _is_setup_completed
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import CustomConfiguration, SystemConfiguration
from core.plugin.impl.model_runtime_factory import PluginModelAssembly
from core.provider_manager import ProviderManager
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelType
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderCredentialSchema,
    ProviderEntity,
)
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from graphon.model_runtime.model_providers.model_provider_factory import ModelProviderFactory
from graphon.model_runtime.protocols.provider_runtime import ModelProviderRuntime
from graphon.model_runtime.protocols.runtime import ModelRuntime

if not hasattr(builtins, "MethodView"):
    builtins.MethodView = MethodView  # type: ignore[attr-defined]

from extensions.ext_application_services import ApplicationServices
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.model import DifySetup
from models.provider import LoadBalancingModelConfig, ProviderType
from models.provider_ids import ModelProviderID
from services.model_load_balancing_service import (
    LoadBalancingCredentials,
    ModelLoadBalancingService,
    encrypter_token_cipher,
)
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account


@pytest.fixture
def app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def load_balancing_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Reload controller module with lightweight decorators for testing."""

    from controllers.console import console_ns, wraps
    from libs import login

    def _noop(func: Callable[..., object]) -> Callable[..., object]:
        return func

    monkeypatch.setattr(login, "login_required", _noop)
    monkeypatch.setattr(wraps, "setup_required", _noop)
    monkeypatch.setattr(wraps, "account_initialization_required", _noop)

    def _noop_route(*_args: object, **_kwargs: object):  # type: ignore[override]
        def _decorator(cls: type) -> type:
            return cls

        return _decorator

    monkeypatch.setattr(console_ns, "route", _noop_route)

    module_name = "controllers.console.workspace.load_balancing_config"
    sys.modules.pop(module_name, None)
    module = importlib.import_module(module_name)
    return module


def _account(role: TenantAccountRole) -> Account:
    return make_account(name="Owner", email="owner@example.com", role=role)


def _prepare_context(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, role: TenantAccountRole = TenantAccountRole.OWNER
) -> MagicMock:
    user = _account(role)
    from controllers.console import wraps

    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: (user, "tenant-123"))
    mock_service = MagicMock()
    monkeypatch.setattr(module, "ModelLoadBalancingService", lambda: mock_service)
    return mock_service


def _request_payload() -> dict[str, object]:
    return {"model": "gpt-4o", "model_type": ModelType.LLM, "credentials": {"api_key": "sk-***"}}


def test_validate_credentials_success(
    app: Flask, load_balancing_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _prepare_context(load_balancing_module, monkeypatch)

    with app.test_request_context(
        "/workspaces/current/model-providers/openai/models/load-balancing-configs/credentials-validate",
        method="POST",
        json=_request_payload(),
    ):
        response = load_balancing_module.LoadBalancingCredentialsValidateApi().post(provider="openai")

    assert response == {"result": "success"}
    service.validate_load_balancing_credentials.assert_called_once_with(
        tenant_id="tenant-123",
        provider="openai",
        model="gpt-4o",
        model_type=ModelType.LLM,
        credentials={"api_key": "sk-***"},
        session=ANY,
    )
    call_args = service.validate_load_balancing_credentials.call_args
    assert call_args is not None
    assert isinstance(call_args.kwargs["session"], Session)


def test_validate_credentials_returns_error_message(
    app: Flask, load_balancing_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _prepare_context(load_balancing_module, monkeypatch)
    service.validate_load_balancing_credentials.side_effect = CredentialsValidateFailedError("invalid credentials")

    with app.test_request_context(
        "/workspaces/current/model-providers/openai/models/load-balancing-configs/credentials-validate",
        method="POST",
        json=_request_payload(),
    ):
        response = load_balancing_module.LoadBalancingCredentialsValidateApi().post(provider="openai")

    assert response == {"result": "error", "error": "invalid credentials"}


def test_validate_credentials_requires_privileged_role(
    app: Flask, load_balancing_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    _prepare_context(load_balancing_module, monkeypatch, role=TenantAccountRole.NORMAL)

    with app.test_request_context(
        "/workspaces/current/model-providers/openai/models/load-balancing-configs/credentials-validate",
        method="POST",
        json=_request_payload(),
    ):
        api = load_balancing_module.LoadBalancingCredentialsValidateApi()
        with pytest.raises(Forbidden):
            api.post(provider="openai")


def test_validate_credentials_with_config_id(
    app: Flask, load_balancing_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _prepare_context(load_balancing_module, monkeypatch)

    with app.test_request_context(
        "/workspaces/current/model-providers/openai/models/load-balancing-configs/cfg-1/credentials-validate",
        method="POST",
        json=_request_payload(),
    ):
        response = load_balancing_module.LoadBalancingConfigCredentialsValidateApi().post(
            provider="openai", config_id="cfg-1"
        )

    assert response == {"result": "success"}
    service.validate_load_balancing_credentials.assert_called_once_with(
        tenant_id="tenant-123",
        provider="openai",
        model="gpt-4o",
        model_type=ModelType.LLM,
        credentials={"api_key": "sk-***"},
        session=ANY,
        config_id="cfg-1",
    )
    call_args = service.validate_load_balancing_credentials.call_args
    assert call_args is not None
    assert isinstance(call_args.kwargs["session"], Session)


class _CredentialValidationRuntime:
    def __init__(self, provider: ProviderEntity, *, valid_api_key: str) -> None:
        self._provider = provider
        self._valid_api_key = valid_api_key

    def fetch_model_providers(self) -> list[ProviderEntity]:
        return [self._provider]

    def validate_provider_credentials(self, *, provider: str, credentials: dict[str, str | bool]) -> None:
        del provider
        if credentials.get("api_key") != self._valid_api_key:
            raise CredentialsValidateFailedError("invalid credentials")

    def validate_model_credentials(
        self,
        *,
        provider: str,
        model_type: ModelType,
        model: str,
        credentials: dict[str, str | bool],
    ) -> None:
        del provider, model_type, model
        if credentials.get("api_key") != self._valid_api_key:
            raise CredentialsValidateFailedError("invalid credentials")

    def get_provider_icon(self, *, provider: str, icon_type: str, lang: str) -> tuple[bytes, str]:
        del provider, icon_type, lang
        return b"", "image/png"

    def get_model_schema(
        self,
        *,
        provider: str,
        model_type: ModelType,
        model: str,
        credentials: dict[str, str | bool],
    ) -> AIModelEntity | None:
        del provider, model_type, model, credentials
        return None


@dataclass(frozen=True)
class _ConfigSessionContext:
    tenant_id: str
    owner_account: Account
    service: ModelLoadBalancingService


@pytest.fixture
def config_session_context(
    app: Flask,
    account_application_services: ApplicationServices,
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[_ConfigSessionContext]:
    app.extensions["application_services"] = account_application_services
    with config_overrides_context(LOGIN_DISABLED=True):
        with sqlite_session_factory.begin() as seed_session:
            tenant = Tenant(name="Load Balancing Workspace")
            owner_account = make_account(
                account_id="lb-owner",
                name="Owner",
                email="owner@example.com",
                role=TenantAccountRole.OWNER,
            )
            seed_session.add_all([DifySetup(version="test"), tenant, owner_account])
            seed_session.flush()
            seed_session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=owner_account.id,
                    role=TenantAccountRole.OWNER,
                    current=True,
                )
            )
            owner_account._current_tenant = tenant

        provider_entity = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            provider_credential_schema=ProviderCredentialSchema(
                credential_form_schemas=[
                    CredentialFormSchema(
                        variable="api_key",
                        label=I18nObject(en_US="API Key"),
                        type=FormType.SECRET_INPUT,
                    )
                ]
            ),
        )
        configuration = ProviderConfiguration(
            tenant_id=tenant.id,
            provider=provider_entity,
            preferred_provider_type=ProviderType.SYSTEM,
            using_provider_type=ProviderType.SYSTEM,
            system_configuration=SystemConfiguration(enabled=False),
            custom_configuration=CustomConfiguration(provider=None, models=[]),
            model_settings=[],
        )
        configurations = ProviderConfigurations(tenant_id=tenant.id)
        configurations[str(ModelProviderID("openai"))] = configuration

        manager = ProviderManager(
            model_runtime=create_autospec(ModelRuntime, instance=True),
            session_maker=sqlite_session_factory,
        )
        manager._configurations_cache[tenant.id] = configurations

        runtime: ModelProviderRuntime = _CredentialValidationRuntime(provider_entity, valid_api_key="sk-valid")
        assembly = PluginModelAssembly(tenant_id=tenant.id)
        assembly._provider_manager = manager
        assembly._model_provider_factory = ModelProviderFactory(runtime=runtime)

        token_cipher = encrypter_token_cipher(
            encrypt_token=lambda _tenant_id, token: f"enc-{token}",
            decrypt_token=lambda _tenant_id, token: token.removeprefix("enc-"),
        )
        service = ModelLoadBalancingService(
            provider_manager=manager,
            model_assembly=assembly,
            token_cipher=token_cipher,
        )

        try:
            yield _ConfigSessionContext(
                tenant_id=tenant.id,
                owner_account=owner_account,
                service=service,
            )
        finally:
            _is_setup_completed.reset_success()


class TestLoadBalancingConfigSessionBoundary:
    def test_config_validate_loads_stored_secret_from_sqlite(
        self,
        app: Flask,
        sqlite_session_factory: sessionmaker[Session],
        config_session_context: _ConfigSessionContext,
    ) -> None:
        stored_encrypted = LoadBalancingCredentials({"api_key": "enc-sk-valid"}).model_dump_json()
        with sqlite_session_factory.begin() as seed_session:
            config = LoadBalancingModelConfig(
                tenant_id=config_session_context.tenant_id,
                provider_name="openai",
                model_name="gpt-4o",
                model_type=ModelType.LLM,
                name="primary",
                encrypted_config=stored_encrypted,
            )
            seed_session.add(config)
            seed_session.flush()
            config_id = config.id

        payload = LoadBalancingCredentialPayload(
            model="gpt-4o",
            model_type=ModelType.LLM,
            credentials={"api_key": HIDDEN_VALUE},
        )

        with app.test_request_context(
            f"/workspaces/current/model-providers/openai/models/load-balancing-configs/{config_id}/credentials-validate",
            method="POST",
            json=payload.model_dump(mode="json"),
        ):
            g._login_user = config_session_context.owner_account
            response = LoadBalancingConfigCredentialsValidateApi(
                model_load_balancing_service=config_session_context.service,
            ).post(provider="openai", config_id=config_id)

        parsed = LoadBalancingCredentialValidateResponse.model_validate(response)
        assert parsed.result == "success"
        assert parsed.error is None

        with sqlite_session_factory() as verify_session:
            persisted = verify_session.scalar(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.id == config_id)
            )
            assert persisted is not None
            assert persisted.encrypted_config == stored_encrypted

    def test_config_validate_missing_config_id_raises_value_error(
        self,
        app: Flask,
        config_session_context: _ConfigSessionContext,
    ) -> None:
        payload = LoadBalancingCredentialPayload(
            model="gpt-4o",
            model_type=ModelType.LLM,
            credentials={"api_key": HIDDEN_VALUE},
        )

        with app.test_request_context(
            "/workspaces/current/model-providers/openai/models/load-balancing-configs/missing-cfg/credentials-validate",
            method="POST",
            json=payload.model_dump(mode="json"),
        ):
            g._login_user = config_session_context.owner_account
            api = LoadBalancingConfigCredentialsValidateApi(
                model_load_balancing_service=config_session_context.service,
            )
            with pytest.raises(ValueError, match="Load balancing config missing-cfg does not exist"):
                api.post(provider="openai", config_id="missing-cfg")
