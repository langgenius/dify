from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from inspect import unwrap
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, create_autospec, patch

import pytest
from flask import Flask, g
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden, ServiceUnavailable

from controllers.common.errors import PaidPlanRequiredError
from controllers.common.fields import SimpleResultResponse
from controllers.console.workspace.models import (
    DefaultModelApi,
    LoadBalancingPayload,
    ModelCredentialResponse,
    ModelProviderAvailableModelApi,
    ModelProviderModelApi,
    ModelProviderModelCredentialApi,
    ModelProviderModelCredentialSwitchApi,
    ModelProviderModelDisableApi,
    ModelProviderModelEnableApi,
    ModelProviderModelParameterRuleApi,
    ModelProviderModelValidateApi,
    ParserCreateCredential,
    ParserDeleteCredential,
    ParserDeleteModels,
    ParserGetCredentials,
    ParserGetDefault,
    ParserParameter,
    ParserPostDefault,
    ParserPostModels,
    ParserSwitch,
    ParserValidate,
)
from controllers.console.wraps import _is_setup_completed
from core.entities.model_entities import DefaultModelSetting
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import CustomConfiguration, CustomProviderConfiguration, SystemConfiguration
from core.provider_manager import ProviderManager
from core.rbac import RBACPermission
from extensions import ext_redis
from extensions.ext_key_provider import key_provider_manager
from extensions.ext_storage import storage
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderCredentialSchema,
    ProviderEntity,
)
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from graphon.model_runtime.protocols.runtime import ModelRuntime
from libs.login import AccountWithTenant
from models import Account
from models.account import Tenant, TenantAccountJoin, TenantAccountRole
from models.engine import db
from models.model import DifySetup
from models.provider import (
    LoadBalancingModelConfig,
    ProviderCredential,
    ProviderModelSetting,
    ProviderType,
    TenantDefaultModel,
)
from models.provider_ids import ModelProviderID
from services.model_load_balancing_service import LoadBalancingCredentials, ModelLoadBalancingService
from services.model_provider.service import ModelProviderService
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account


def _account() -> Account:
    return make_account(account_id="u1", name="Model User", email="model-user@example.com")


@dataclass(frozen=True)
class _ModelLoadBalancingFixture:
    app: Flask
    tenant: Tenant
    account: Account
    configuration: ProviderConfiguration
    provider_service: ModelProviderService
    lb_service: ModelLoadBalancingService
    session_factory: sessionmaker[Session]
    engine: Engine


def _no_cooldown_ttl(_key: str) -> int:
    return -2


@contextmanager
def _raise_on_lb_config_insert(engine: Engine) -> Generator[None]:
    def raise_error(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        if statement.lstrip().upper().startswith("INSERT") and "load_balancing_model_configs" in statement:
            raise RuntimeError("forced insert failure")

    event.listen(engine, "before_cursor_execute", raise_error)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", raise_error)


@pytest.fixture
def lb_fixture(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_ModelLoadBalancingFixture]:
    previous_storage = storage.__dict__.copy()
    previous_key_provider = key_provider_manager._provider
    with (
        TemporaryDirectory(prefix="model-lb-keys-") as storage_path,
        config_overrides_context(
            RBAC_ENABLED=False,
            LOGIN_DISABLED=True,
            KEY_PROVIDER_TYPE="local",
            STORAGE_TYPE="opendal",
            OPENDAL_SCHEME="fs",
        ),
    ):
        monkeypatch.setenv("OPENDAL_FS_ROOT", storage_path)
        test_app = Flask(__name__)
        test_app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(test_app)
        storage.init_app(test_app)
        key_provider_manager.init_app(test_app)
        monkeypatch.setattr(ext_redis.redis_client, "ttl", _no_cooldown_ttl)

        with sqlite_session_factory.begin() as session:
            tenant = Tenant(name="Model LB Workspace")
            account = make_account(
                account_id="lb-owner",
                name="Model Owner",
                email="lb-owner@example.com",
                role=TenantAccountRole.OWNER,
            )
            session.add_all([DifySetup(version="test"), tenant, account])
            session.flush()
            tenant.encrypt_public_key = key_provider_manager.provider.generate_key_pair(tenant.id)
            session.add(
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=account.id,
                    role=TenantAccountRole.OWNER,
                    current=True,
                )
            )
            account._current_tenant = tenant

        configuration = ProviderConfiguration(
            tenant_id=tenant.id,
            provider=ProviderEntity(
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
            ),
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

        try:
            yield _ModelLoadBalancingFixture(
                app=test_app,
                tenant=tenant,
                account=account,
                configuration=configuration,
                provider_service=ModelProviderService(provider_manager=manager),
                lb_service=ModelLoadBalancingService(provider_manager=manager),
                session_factory=sqlite_session_factory,
                engine=sqlite_engine,
            )
        finally:
            _is_setup_completed.reset_success()
            with test_app.app_context():
                db.session.remove()
                db.engine.dispose()
            storage.__dict__.clear()
            storage.__dict__.update(previous_storage)
            key_provider_manager._provider = previous_key_provider


class TestDefaultModelApi:
    def test_get_success(self, app: Flask) -> None:
        api = DefaultModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context(
                "/",
                query_string={"model_type": ModelType.LLM},
            ),
            patch("controllers.console.workspace.models.ModelProviderService") as service_mock,
        ):
            service_mock.return_value.get_default_model_of_model_type.return_value = {
                "model": "gpt-4",
                "model_type": ModelType.LLM,
                "provider": {
                    "tenant_id": "tenant1",
                    "provider": "openai",
                    "label": {"en_US": "OpenAI", "zh_Hans": "OpenAI"},
                    "supported_model_types": [ModelType.LLM],
                },
            }

            result = method(api, ParserGetDefault(model_type=ModelType.LLM), "tenant1")

        assert "data" in result

    def test_post_success(self, app: Flask) -> None:
        api = DefaultModelApi()
        method = unwrap(api.post)

        payload = {
            "model_settings": [
                {
                    "model_type": ModelType.LLM,
                    "provider": "openai",
                    "model": "gpt-4",
                }
            ]
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            result = method(api, ParserPostDefault.model_validate(payload), "tenant1")

        assert result["result"] == "success"
        service.return_value.update_default_models.assert_called_once_with(
            tenant_id="tenant1",
            model_settings=[DefaultModelSetting(model_type=ModelType.LLM, provider="openai", model="gpt-4")],
        )

    @pytest.mark.parametrize(
        "cleared_setting",
        [
            None,
            {"model_type": ModelType.TEXT_EMBEDDING},
            {"model_type": ModelType.TEXT_EMBEDDING, "provider": None, "model": None},
            {"model_type": ModelType.TEXT_EMBEDDING, "model": "text-embedding-3-small"},
            {"model_type": ModelType.TEXT_EMBEDDING, "provider": "openai"},
        ],
    )
    def test_post_removes_unconfigured_defaults(
        self,
        app: Flask,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        cleared_setting: dict[str, str | None] | None,
    ) -> None:
        sqlite_session.add_all(
            [
                TenantDefaultModel(
                    tenant_id="tenant1",
                    model_type=ModelType.TEXT_EMBEDDING,
                    provider_name="openai",
                    model_name="text-embedding-3-small",
                ),
                TenantDefaultModel(
                    tenant_id="other-tenant",
                    model_type=ModelType.TEXT_EMBEDDING,
                    provider_name="openai",
                    model_name="text-embedding-3-small",
                ),
            ]
        )
        sqlite_session.commit()
        model_settings: list[dict[str, str | None]] = [
            {"model_type": ModelType.LLM, "provider": "openai", "model": "gpt-4"}
        ]
        if cleared_setting is not None:
            model_settings.append(cleared_setting)
        payload = ParserPostDefault.model_validate({"model_settings": model_settings})
        manager = ProviderManager(model_runtime=Mock(), session_maker=sqlite_session_factory)
        configurations = MagicMock()
        configurations.__contains__.return_value = True
        configurations.get_models.return_value = [Mock(model="gpt-4")]
        api = DefaultModelApi()

        with (
            app.test_request_context("/"),
            patch("services.model_provider.service.create_plugin_provider_manager", return_value=manager),
            patch.object(manager, "get_configurations", return_value=configurations),
        ):
            result = unwrap(api.post)(api, payload, "tenant1")

        assert result["result"] == "success"
        sqlite_session.expire_all()
        assert {
            (record.tenant_id, record.model_type, record.model_name)
            for record in sqlite_session.scalars(select(TenantDefaultModel))
        } == {
            ("tenant1", ModelType.LLM, "gpt-4"),
            ("other-tenant", ModelType.TEXT_EMBEDDING, "text-embedding-3-small"),
        }

    def test_post_empty_settings_clears_defaults(
        self, app: Flask, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        sqlite_session.add(
            TenantDefaultModel(
                tenant_id="tenant1", model_type=ModelType.LLM, provider_name="openai", model_name="gpt-4"
            )
        )
        sqlite_session.commit()
        manager = ProviderManager(model_runtime=Mock(), session_maker=sqlite_session_factory)
        api = DefaultModelApi()

        with (
            app.test_request_context("/"),
            patch("services.model_provider.service.create_plugin_provider_manager", return_value=manager),
        ):
            result = unwrap(api.post)(api, ParserPostDefault(model_settings=[]), "tenant1")

        assert result["result"] == "success"
        assert sqlite_session.scalar(select(TenantDefaultModel)) is None

    def test_get_returns_empty_when_no_default(self, app: Flask) -> None:
        api = DefaultModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/", query_string={"model_type": ModelType.LLM}),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            service.return_value.get_default_model_of_model_type.return_value = None

            result = method(api, ParserGetDefault(model_type=ModelType.LLM), "t1")

        assert "data" in result


class TestModelProviderModelApi:
    def test_get_models_success(self, app: Flask) -> None:
        api = ModelProviderModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.models.ModelProviderService") as service_mock,
        ):
            service_mock.return_value.get_models_by_provider.return_value = list[object]()

            result = method(api, "tenant1", "openai")

        assert "data" in result

    def test_post_models_success(self, sqlite_session: Session, lb_fixture: _ModelLoadBalancingFixture) -> None:
        credential = ProviderCredential(
            tenant_id=lb_fixture.tenant.id,
            provider_name="openai",
            credential_name="primary",
            encrypted_config=LoadBalancingCredentials({"api_key": "enc-primary"}).model_dump_json(),
        )
        sqlite_session.add(credential)
        sqlite_session.commit()

        api = ModelProviderModelApi(model_load_balancing_service=lb_fixture.lb_service)
        method = unwrap(api.post)
        req_data = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="predefined-model",
            load_balancing=LoadBalancingPayload(
                configs=[{"credential_id": credential.id, "enabled": True}],
                enabled=False,
            ),
        )

        with lb_fixture.app.test_request_context("/"):
            result, status = method(api, sqlite_session, req_data, lb_fixture.tenant.id, "openai")

        assert status == 200
        assert SimpleResultResponse.model_validate(result).result == "success"
        persisted = sqlite_session.scalar(
            select(LoadBalancingModelConfig).where(
                LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id,
                LoadBalancingModelConfig.provider_name == "openai",
                LoadBalancingModelConfig.model_name == "gpt-4",
            )
        )
        assert persisted is not None
        assert persisted.name == "primary"
        assert persisted.credential_id == credential.id

    def test_delete_model_success(self, app: Flask) -> None:
        api = ModelProviderModelApi()
        method = unwrap(api.delete)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result, status = method(api, ParserDeleteModels.model_validate(payload), "tenant1", "openai")

        assert status == 204

    def test_delete_model_via_query_params(self, app: Flask) -> None:
        api = ModelProviderModelApi()
        method = unwrap(api.delete)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
        }

        with (
            app.test_request_context("/", method="DELETE", query_string=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result, status = method(api, ParserDeleteModels.model_validate(payload), "tenant1", "openai")

        assert status == 204

    def test_get_models_returns_empty(self, app: Flask) -> None:
        api = ModelProviderModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            service.return_value.get_models_by_provider.return_value = list[object]()

            result = method(api, "t1", "openai")

        assert "data" in result


class TestModelProviderModelCredentialApi:
    def test_get_credentials_success(self, sqlite_session: Session, lb_fixture: _ModelLoadBalancingFixture) -> None:
        sqlite_session.add(
            LoadBalancingModelConfig(
                tenant_id=lb_fixture.tenant.id,
                provider_name="openai",
                model_name="gpt-4",
                model_type=ModelType.LLM,
                name="primary",
                encrypted_config=LoadBalancingCredentials({"api_key": "enc-primary"}).model_dump_json(),
            )
        )
        sqlite_session.commit()

        api = ModelProviderModelCredentialApi(
            model_provider_service=lb_fixture.provider_service,
            model_load_balancing_service=lb_fixture.lb_service,
        )
        method = unwrap(api.get)

        with lb_fixture.app.test_request_context("/"):
            result = method(
                api,
                sqlite_session,
                ParserGetCredentials(model="gpt-4", model_type=ModelType.LLM),
                lb_fixture.tenant.id,
                lb_fixture.account,
                "openai",
            )

        response = ModelCredentialResponse.model_validate(result)
        assert response.credentials == {}
        assert response.load_balancing.enabled is False
        assert [config.name for config in response.load_balancing.configs] == ["primary"]

    def test_create_credential_success(self, app: Flask) -> None:
        api = ModelProviderModelCredentialApi()
        method = unwrap(api.post)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
            "credentials": {"key": "val"},
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result, status = method(api, ParserCreateCredential.model_validate(payload), "tenant1", "openai")

        assert status == 201

    def test_get_empty_credentials(self, sqlite_session: Session, lb_fixture: _ModelLoadBalancingFixture) -> None:
        api = ModelProviderModelCredentialApi(
            model_provider_service=lb_fixture.provider_service,
            model_load_balancing_service=lb_fixture.lb_service,
        )
        method = unwrap(api.get)

        with lb_fixture.app.test_request_context("/"):
            result = method(
                api,
                sqlite_session,
                ParserGetCredentials(model="gpt", model_type=ModelType.LLM),
                lb_fixture.tenant.id,
                lb_fixture.account,
                "openai",
            )

        response = ModelCredentialResponse.model_validate(result)
        assert response.credentials == {}
        assert response.load_balancing.enabled is False
        assert response.load_balancing.configs == []

    def test_delete_success(self, app: Flask) -> None:
        api = ModelProviderModelCredentialApi()
        method = unwrap(api.delete)

        payload = {
            "model": "gpt",
            "model_type": ModelType.LLM,
            "credential_id": "123e4567-e89b-12d3-a456-426614174000",
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result, status = method(api, ParserDeleteCredential.model_validate(payload), "t1", "openai")

        assert status == 204

    def test_delete_credential_via_query_params(self, app: Flask) -> None:
        api = ModelProviderModelCredentialApi()
        method = unwrap(api.delete)

        payload = {
            "model": "gpt",
            "model_type": ModelType.LLM,
            "credential_id": "123e4567-e89b-12d3-a456-426614174000",
        }

        with (
            app.test_request_context("/", method="DELETE", query_string=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result, status = method(api, ParserDeleteCredential.model_validate(payload), "t1", "openai")

        assert status == 204


class TestModelProviderModelCredentialSwitchApi:
    def test_switch_success(self, app: Flask) -> None:
        api = ModelProviderModelCredentialSwitchApi()
        method = unwrap(api.post)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
            "credential_id": "abc",
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result = method(api, ParserSwitch.model_validate(payload), "tenant1", "openai")

        assert result["result"] == "success"


class TestModelConfigurationPermission:
    @pytest.mark.parametrize(
        ("method", "payload", "call"),
        [
            ("POST", {"model_settings": []}, lambda: DefaultModelApi().post()),
            (
                "POST",
                {"model": "custom-model", "model_type": "llm"},
                lambda: ModelProviderModelApi().post(provider="custom-provider"),
            ),
            (
                "DELETE",
                {"model": "custom-model", "model_type": "llm"},
                lambda: ModelProviderModelApi().delete(provider="custom-provider"),
            ),
        ],
    )
    def test_writes_check_configure_models_permission(
        self, app: Flask, method: str, payload: dict[str, object], call: Callable[[], object]
    ) -> None:
        account = make_account(role=TenantAccountRole.OWNER)
        identity = AccountWithTenant(account, "workspace")
        with (
            app.test_request_context("/", method=method, json=payload),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=True),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check", return_value=False) as access,
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            g._login_user = account
            with pytest.raises(Forbidden):
                call()

        service.assert_not_called()
        access.assert_called_once_with(
            "workspace",
            account.id,
            scene=RBACPermission.PLUGIN_MODEL_CONFIG,
            resource_type=None,
            resource_id=None,
        )


class TestModelEnableDisableApis:
    @pytest.mark.parametrize(
        ("resource", "operation"),
        [
            (ModelProviderModelEnableApi, "enable_model"),
            (ModelProviderModelDisableApi, "disable_model"),
        ],
    )
    @pytest.mark.parametrize(
        ("rbac_enabled", "role", "allowed"),
        [
            (False, TenantAccountRole.NORMAL, False),
            (False, TenantAccountRole.EDITOR, False),
            (False, TenantAccountRole.DATASET_OPERATOR, False),
            (False, TenantAccountRole.ADMIN, True),
            (False, TenantAccountRole.OWNER, True),
            (True, TenantAccountRole.NORMAL, True),
            (True, TenantAccountRole.OWNER, False),
        ],
    )
    def test_model_availability_requires_permission(
        self,
        app: Flask,
        resource: type[ModelProviderModelEnableApi] | type[ModelProviderModelDisableApi],
        operation: str,
        rbac_enabled: bool,
        role: TenantAccountRole,
        allowed: bool,
    ) -> None:
        account = make_account(role=role)
        identity = AccountWithTenant(account, "workspace")
        with (
            app.test_request_context("/", method="PATCH", json={"model": "custom-model", "model_type": "llm"}),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=rbac_enabled),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("libs.login.current_user", SimpleNamespace(_get_current_object=lambda: account)),
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check", return_value=allowed) as access,
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            g._login_user = account
            if allowed:
                assert resource().patch(provider="custom-provider") == {"result": "success"}
                getattr(service.return_value, operation).assert_called_once_with(
                    tenant_id="workspace", provider="custom-provider", model="custom-model", model_type="llm"
                )
            else:
                with pytest.raises(Forbidden):
                    resource().patch(provider="custom-provider")
                service.assert_not_called()

        if rbac_enabled:
            access.assert_called_once_with(
                "workspace",
                account.id,
                scene=RBACPermission.PLUGIN_MODEL_CONFIG,
                resource_type=None,
                resource_id=None,
            )
        else:
            access.assert_not_called()

    def test_enable_model(self, app: Flask) -> None:
        api = ModelProviderModelEnableApi()
        method = unwrap(api.patch)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result = method(api, ParserDeleteModels.model_validate(payload), "tenant1", "openai")

        assert result["result"] == "success"

    def test_disable_model(self, app: Flask) -> None:
        api = ModelProviderModelDisableApi()
        method = unwrap(api.patch)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result = method(api, ParserDeleteModels.model_validate(payload), "tenant1", "openai")

        assert result["result"] == "success"


class TestModelProviderModelValidateApi:
    def test_validate_success(self, app: Flask) -> None:
        api = ModelProviderModelValidateApi()
        method = unwrap(api.post)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
            "credentials": {"key": "val"},
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
        ):
            result = method(api, ParserValidate.model_validate(payload), "tenant1", "openai")

        assert result["result"] == "success"

    @pytest.mark.parametrize("model_name", ["gpt-4", "gpt"])
    def test_validate_failure(self, app: Flask, model_name: str) -> None:
        api = ModelProviderModelValidateApi()
        method = unwrap(api.post)

        payload = {
            "model": model_name,
            "model_type": ModelType.LLM,
            "credentials": dict[str, object](),
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService") as service_mock,
        ):
            service_mock.return_value.validate_model_credentials.side_effect = CredentialsValidateFailedError("invalid")

            result = method(api, ParserValidate.model_validate(payload), "tenant1", "openai")

        assert result["result"] == "error"


class TestParameterAndAvailableModels:
    def test_parameter_rules(self, app: Flask) -> None:
        api = ModelProviderModelParameterRuleApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/", query_string={"model": "gpt-4"}),
            patch("controllers.console.workspace.models.ModelProviderService") as service_mock,
        ):
            service_mock.return_value.get_model_parameter_rules.return_value = list[object]()

            result = method(api, ParserParameter(model="gpt-4"), "tenant1", "openai")

        assert "data" in result

    def test_available_models(self, app: Flask) -> None:
        api = ModelProviderAvailableModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.models.ModelProviderService") as service_mock,
        ):
            service_mock.return_value.get_models_by_model_type.return_value = list[object]()

            result = method(api, "tenant1", ModelType.LLM)

        assert "data" in result

    def test_empty_rules(self, app: Flask) -> None:
        api = ModelProviderModelParameterRuleApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/", query_string={"model": "gpt"}),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            service.return_value.get_model_parameter_rules.return_value = list[object]()

            result = method(api, ParserParameter(model="gpt"), "t1", "openai")

        assert result["data"] == []

    def test_no_models(self, app: Flask) -> None:
        api = ModelProviderAvailableModelApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
        ):
            service.return_value.get_models_by_model_type.return_value = list[object]()

            result = method(api, "t1", ModelType.LLM)

        assert result["data"] == []


class TestModelLoadBalancingSessionBoundary:
    def test_post_commits_injected_session_on_success(self, lb_fixture: _ModelLoadBalancingFixture) -> None:
        with lb_fixture.session_factory.begin() as seed_session:
            credential = ProviderCredential(
                tenant_id=lb_fixture.tenant.id,
                provider_name="openai",
                credential_name="primary",
                encrypted_config=LoadBalancingCredentials({"api_key": "enc-primary"}).model_dump_json(),
            )
            seed_session.add(credential)
            seed_session.flush()
            credential_id = credential.id

        req_payload = ParserPostModels(
            model="gpt-4o",
            model_type=ModelType.LLM,
            config_from="predefined-model",
            load_balancing=LoadBalancingPayload(
                configs=[{"credential_id": credential_id, "enabled": True}],
                enabled=False,
            ),
        ).model_dump(mode="json")

        with lb_fixture.app.test_request_context("/", method="POST", json=req_payload):
            g._login_user = lb_fixture.account
            response = ModelProviderModelApi(
                model_load_balancing_service=lb_fixture.lb_service,
            ).post(provider="openai")

        assert isinstance(response, tuple)
        result, status = response
        assert status == 200
        assert SimpleResultResponse.model_validate(result).result == "success"
        with lb_fixture.session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id,
                    LoadBalancingModelConfig.provider_name == "openai",
                    LoadBalancingModelConfig.model_name == "gpt-4o",
                )
            )
            assert row is not None
            assert row.name == "primary"
            assert row.credential_id == credential_id
            setting = verify_session.scalar(
                select(ProviderModelSetting).where(
                    ProviderModelSetting.tenant_id == lb_fixture.tenant.id,
                    ProviderModelSetting.provider_name == "openai",
                    ProviderModelSetting.model_name == "gpt-4o",
                )
            )
            assert setting is not None
            assert setting.load_balancing_enabled is False

    def test_post_rolls_back_injected_session_on_error(self, lb_fixture: _ModelLoadBalancingFixture) -> None:
        with lb_fixture.session_factory.begin() as seed_session:
            credential = ProviderCredential(
                tenant_id=lb_fixture.tenant.id,
                provider_name="openai",
                credential_name="primary",
                encrypted_config=LoadBalancingCredentials({"api_key": "enc-primary"}).model_dump_json(),
            )
            seed_session.add(credential)
            seed_session.flush()
            credential_id = credential.id

        req_payload = ParserPostModels(
            model="gpt-4o",
            model_type=ModelType.LLM,
            config_from="predefined-model",
            load_balancing=LoadBalancingPayload(
                configs=[{"credential_id": credential_id, "enabled": True}],
                enabled=False,
            ),
        ).model_dump(mode="json")

        with (
            lb_fixture.app.test_request_context("/", method="POST", json=req_payload),
            _raise_on_lb_config_insert(lb_fixture.engine),
        ):
            g._login_user = lb_fixture.account
            with pytest.raises(RuntimeError, match="forced insert failure"):
                ModelProviderModelApi(
                    model_load_balancing_service=lb_fixture.lb_service,
                ).post(provider="openai")

        with lb_fixture.session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id)
            )
            assert row is None

    def test_get_credentials_commits_lazy_inherit_config_through_with_session(
        self, lb_fixture: _ModelLoadBalancingFixture
    ) -> None:
        lb_fixture.configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={})

        with lb_fixture.app.test_request_context("/", query_string={"model": "gpt-4o", "model_type": ModelType.LLM}):
            g._login_user = lb_fixture.account
            result = ModelProviderModelCredentialApi(
                model_provider_service=lb_fixture.provider_service,
                model_load_balancing_service=lb_fixture.lb_service,
            ).get(provider="openai")

        response = ModelCredentialResponse.model_validate(result)
        assert response.credentials == {}
        assert response.load_balancing.enabled is False
        assert [config.name for config in response.load_balancing.configs] == ["__inherit__"]
        with lb_fixture.session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id,
                    LoadBalancingModelConfig.name == "__inherit__",
                )
            )
            assert row is not None

    def test_get_credentials_rolls_back_injected_session_on_error(self, lb_fixture: _ModelLoadBalancingFixture) -> None:
        lb_fixture.configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={})

        with (
            lb_fixture.app.test_request_context("/", query_string={"model": "gpt-4o", "model_type": ModelType.LLM}),
            _raise_on_lb_config_insert(lb_fixture.engine),
        ):
            g._login_user = lb_fixture.account
            with pytest.raises(RuntimeError, match="forced insert failure"):
                ModelProviderModelCredentialApi(
                    model_provider_service=lb_fixture.provider_service,
                    model_load_balancing_service=lb_fixture.lb_service,
                ).get(provider="openai")

        with lb_fixture.session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id)
            )
            assert row is None


class TestModelProviderModelLoadBalancingPlanGate:
    @pytest.mark.parametrize(
        "load_balancing",
        [
            pytest.param(
                LoadBalancingPayload(
                    configs=[{"name": "extra", "credentials": {"api_key": "k2"}, "enabled": True}], enabled=True
                ),
                id="add-entry",
            ),
            pytest.param(
                LoadBalancingPayload(configs=[{"id": "cfg-1", "name": "edited", "enabled": False}], enabled=True),
                id="edit-entry",
            ),
            pytest.param(
                LoadBalancingPayload(configs=[], enabled=False),
                id="clear-entries",
            ),
            pytest.param(
                LoadBalancingPayload(configs=[], enabled=None),
                id="clear-entries-without-switch",
            ),
            pytest.param(
                LoadBalancingPayload(configs=None, enabled=True),
                id="enable-switch-only",
            ),
            pytest.param(
                LoadBalancingPayload(configs=None, enabled=False),
                id="disable-switch-only",
            ),
        ],
    )
    def test_post_rejects_load_balancing_mutations_before_any_write_when_plan_disallows(
        self,
        sqlite_session: Session,
        lb_fixture: _ModelLoadBalancingFixture,
        load_balancing: LoadBalancingPayload,
    ) -> None:
        existing = LoadBalancingModelConfig(
            tenant_id=lb_fixture.tenant.id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
            name="existing",
            encrypted_config=LoadBalancingCredentials({"api_key": "enc-existing"}).model_dump_json(),
            enabled=True,
        )
        setting = ProviderModelSetting(
            tenant_id=lb_fixture.tenant.id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
            enabled=True,
            load_balancing_enabled=True,
        )
        sqlite_session.add_all([existing, setting])
        sqlite_session.commit()

        denied_lb_service = ModelLoadBalancingService(
            provider_manager=lb_fixture.lb_service._provider_manager,
            token_cipher=lb_fixture.lb_service._token_cipher,
            can_modify_load_balancing=lambda _tenant_id: False,
        )
        provider_service = create_autospec(ModelProviderService, instance=True)
        api = ModelProviderModelApi(
            model_provider_service=provider_service,
            model_load_balancing_service=denied_lb_service,
        )
        method = unwrap(api.post)
        payload_lb = load_balancing
        if payload_lb.configs and payload_lb.configs[0].get("id") == "cfg-1":
            payload_lb = LoadBalancingPayload(
                configs=[{"id": existing.id, "name": "edited", "enabled": False}],
                enabled=payload_lb.enabled,
            )
        req_data = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="custom-model",
            credential_id="11111111-1111-4111-8111-111111111111",
            load_balancing=payload_lb,
        )

        with lb_fixture.app.test_request_context("/"), pytest.raises(PaidPlanRequiredError) as exc_info:
            method(api, sqlite_session, req_data, lb_fixture.tenant.id, "openai")

        assert exc_info.value.code == 403
        assert exc_info.value.error_code == "paid_plan_required"
        assert exc_info.value.error_code != "forbidden"
        provider_service.switch_active_custom_model_credential.assert_not_called()

        sqlite_session.expire_all()
        rows = sqlite_session.scalars(
            select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id)
        ).all()
        assert [(row.id, row.name, row.enabled) for row in rows] == [(existing.id, "existing", True)]
        refreshed_setting = sqlite_session.get(ProviderModelSetting, setting.id)
        assert refreshed_setting is not None
        assert refreshed_setting.load_balancing_enabled is True

    @pytest.mark.parametrize(
        "load_balancing",
        [
            pytest.param(None, id="omitted"),
            pytest.param(LoadBalancingPayload(), id="empty-object"),
        ],
    )
    def test_post_allows_custom_model_default_credential_switch_when_plan_disallows_load_balancing(
        self,
        sqlite_session: Session,
        lb_fixture: _ModelLoadBalancingFixture,
        load_balancing: LoadBalancingPayload | None,
    ) -> None:
        entitlement_calls: list[str] = []

        def _deny(tenant_id: str) -> bool:
            entitlement_calls.append(tenant_id)
            return False

        denied_lb_service = ModelLoadBalancingService(
            provider_manager=lb_fixture.lb_service._provider_manager,
            token_cipher=lb_fixture.lb_service._token_cipher,
            can_modify_load_balancing=_deny,
        )
        provider_service = create_autospec(ModelProviderService, instance=True)
        api = ModelProviderModelApi(
            model_provider_service=provider_service,
            model_load_balancing_service=denied_lb_service,
        )
        method = unwrap(api.post)
        credential_id = "11111111-1111-4111-8111-111111111111"
        req_data = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="custom-model",
            credential_id=credential_id,
            load_balancing=load_balancing,
        )

        with lb_fixture.app.test_request_context("/"):
            result, status = method(api, sqlite_session, req_data, lb_fixture.tenant.id, "openai")

        assert status == 200
        assert SimpleResultResponse.model_validate(result).result == "success"
        assert entitlement_calls == []
        provider_service.switch_active_custom_model_credential.assert_called_once_with(
            tenant_id=lb_fixture.tenant.id,
            provider="openai",
            model_type=ModelType.LLM,
            model="gpt-4",
            credential_id=credential_id,
        )

    def test_post_returns_503_before_switching_credential_when_billing_is_unavailable(
        self,
        sqlite_session: Session,
        lb_fixture: _ModelLoadBalancingFixture,
    ) -> None:
        from services.errors.billing import BillingUpstreamUnavailableError

        def _fail_billing(_tenant_id: str) -> bool:
            raise BillingUpstreamUnavailableError("billing down")

        lb_service = ModelLoadBalancingService(
            provider_manager=lb_fixture.lb_service._provider_manager,
            token_cipher=lb_fixture.lb_service._token_cipher,
            can_modify_load_balancing=_fail_billing,
        )
        provider_service = create_autospec(ModelProviderService, instance=True)
        api = ModelProviderModelApi(
            model_provider_service=provider_service,
            model_load_balancing_service=lb_service,
        )
        method = unwrap(api.post)
        req_data = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="custom-model",
            credential_id="11111111-1111-4111-8111-111111111111",
            load_balancing=LoadBalancingPayload(enabled=False),
        )

        with lb_fixture.app.test_request_context("/"), pytest.raises(ServiceUnavailable):
            method(api, sqlite_session, req_data, lb_fixture.tenant.id, "openai")

        provider_service.switch_active_custom_model_credential.assert_not_called()

    def test_post_clears_configs_and_toggles_switch_independently_when_entitled(
        self,
        sqlite_session: Session,
        lb_fixture: _ModelLoadBalancingFixture,
    ) -> None:
        first = LoadBalancingModelConfig(
            tenant_id=lb_fixture.tenant.id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
            name="first",
            encrypted_config=LoadBalancingCredentials({"api_key": "enc-1"}).model_dump_json(),
            enabled=True,
        )
        second = LoadBalancingModelConfig(
            tenant_id=lb_fixture.tenant.id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
            name="second",
            encrypted_config=LoadBalancingCredentials({"api_key": "enc-2"}).model_dump_json(),
            enabled=True,
        )
        sqlite_session.add_all([first, second])
        sqlite_session.commit()

        entitlement_calls: list[str] = []

        def _allow(tenant_id: str) -> bool:
            entitlement_calls.append(tenant_id)
            return True

        entitled_lb_service = ModelLoadBalancingService(
            provider_manager=lb_fixture.lb_service._provider_manager,
            token_cipher=lb_fixture.lb_service._token_cipher,
            can_modify_load_balancing=_allow,
        )
        api = ModelProviderModelApi(model_load_balancing_service=entitled_lb_service)
        method = unwrap(api.post)

        # Toggle switch only (configs=None) keeps existing configs and checks entitlement once.
        toggle_req = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="predefined-model",
            load_balancing=LoadBalancingPayload(configs=None, enabled=True),
        )
        with lb_fixture.app.test_request_context("/"):
            result, status = method(api, sqlite_session, toggle_req, lb_fixture.tenant.id, "openai")

        assert status == 200
        assert SimpleResultResponse.model_validate(result).result == "success"
        assert entitlement_calls == [lb_fixture.tenant.id]
        sqlite_session.expire_all()
        remaining = sqlite_session.scalars(
            select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id)
        ).all()
        assert len(remaining) == 2
        setting = sqlite_session.scalar(
            select(ProviderModelSetting).where(
                ProviderModelSetting.tenant_id == lb_fixture.tenant.id,
                ProviderModelSetting.model_name == "gpt-4",
            )
        )
        assert setting is not None
        assert setting.load_balancing_enabled is True

        # Clearing entries with configs=[] deletes all entries and disables load balancing.
        clear_req = ParserPostModels(
            model="gpt-4",
            model_type=ModelType.LLM,
            config_from="predefined-model",
            load_balancing=LoadBalancingPayload(configs=[], enabled=False),
        )
        with lb_fixture.app.test_request_context("/"):
            result, status = method(api, sqlite_session, clear_req, lb_fixture.tenant.id, "openai")

        assert status == 200
        assert SimpleResultResponse.model_validate(result).result == "success"
        assert entitlement_calls == [lb_fixture.tenant.id, lb_fixture.tenant.id]
        sqlite_session.expire_all()
        assert (
            sqlite_session.scalars(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id)
            ).all()
            == []
        )
        refreshed_setting = sqlite_session.get(ProviderModelSetting, setting.id)
        assert refreshed_setting is not None
        assert refreshed_setting.load_balancing_enabled is False

    def test_get_credentials_exposes_effective_enabled_without_creating_inherit_when_plan_disallows(
        self,
        sqlite_session: Session,
        lb_fixture: _ModelLoadBalancingFixture,
    ) -> None:
        from services.feature_service import ModelLoadBalancingReadPolicy

        lb_fixture.configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={})
        sqlite_session.add(
            ProviderModelSetting(
                tenant_id=lb_fixture.tenant.id,
                provider_name="openai",
                model_name="gpt-4",
                model_type=ModelType.LLM,
                enabled=True,
                load_balancing_enabled=True,
            )
        )
        sqlite_session.add(
            LoadBalancingModelConfig(
                tenant_id=lb_fixture.tenant.id,
                provider_name="openai",
                model_name="gpt-4",
                model_type=ModelType.LLM,
                name="backup",
                encrypted_config=LoadBalancingCredentials({"api_key": "enc-backup"}).model_dump_json(),
                enabled=True,
            )
        )
        sqlite_session.commit()

        denied_lb_service = ModelLoadBalancingService(
            provider_manager=lb_fixture.lb_service._provider_manager,
            token_cipher=lb_fixture.lb_service._token_cipher,
            read_policy_provider=lambda _tenant_id: ModelLoadBalancingReadPolicy(
                effective=False, allow_inherit_init=False
            ),
        )
        api = ModelProviderModelCredentialApi(
            model_provider_service=lb_fixture.provider_service,
            model_load_balancing_service=denied_lb_service,
        )
        method = unwrap(api.get)

        with lb_fixture.app.test_request_context("/"):
            result = method(
                api,
                sqlite_session,
                ParserGetCredentials(model="gpt-4", model_type=ModelType.LLM),
                lb_fixture.tenant.id,
                lb_fixture.account,
                "openai",
            )

        response = ModelCredentialResponse.model_validate(result)
        assert response.load_balancing.enabled is True
        assert response.load_balancing.effective_enabled is False
        assert [config.name for config in response.load_balancing.configs] == ["backup"]
        assert (
            sqlite_session.scalar(
                select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == lb_fixture.tenant.id,
                    LoadBalancingModelConfig.name == "__inherit__",
                )
            )
            is None
        )
