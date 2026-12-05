from collections.abc import Callable
from dataclasses import dataclass
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from flask import Flask, g
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from controllers.console.workspace.models import (
    DefaultModelApi,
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
from core.entities.model_entities import DefaultModelSetting
from core.provider_manager import ProviderManager
from core.rbac import RBACPermission
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from libs.login import AccountWithTenant
from models import Account
from models.account import TenantAccountRole
from models.provider import LoadBalancingModelConfig, TenantDefaultModel
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account


def _account() -> Account:
    return make_account(account_id="u1", name="Model User", email="model-user@example.com")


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

    def test_post_models_success(self, app: Flask, sqlite_session: Session) -> None:
        api = ModelProviderModelApi()
        method = unwrap(api.post)

        payload = {
            "model": "gpt-4",
            "model_type": ModelType.LLM,
            "load_balancing": {
                "configs": [{"weight": 1}],
                "enabled": True,
            },
        }

        with (
            app.test_request_context("/", json=payload),
            patch("controllers.console.workspace.models.ModelProviderService"),
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            result, status = method(api, sqlite_session, ParserPostModels.model_validate(payload), "tenant1", "openai")

        assert status == 200
        lb_service.return_value.update_load_balancing_configs.assert_called_once_with(
            tenant_id="tenant1",
            provider="openai",
            model="gpt-4",
            model_type=ModelType.LLM,
            configs=[{"weight": 1}],
            config_from="",
            session=sqlite_session,
        )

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
    def test_get_credentials_success(self, app: Flask, sqlite_session: Session) -> None:
        api = ModelProviderModelCredentialApi()
        method = unwrap(api.get)

        with (
            app.test_request_context(
                "/",
                query_string={
                    "model": "gpt-4",
                    "model_type": ModelType.LLM,
                },
            ),
            patch("controllers.console.workspace.models.ModelProviderService") as provider_service,
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            provider_service.return_value.get_model_credential.return_value = {
                "credentials": dict[str, object](),
                "current_credential_id": None,
                "current_credential_name": None,
            }
            provider_service.return_value.provider_manager.get_provider_model_available_credentials.return_value = list[
                object
            ]()
            lb_service.return_value.get_load_balancing_configs.return_value = (False, list[object]())

            result = method(
                api,
                sqlite_session,
                ParserGetCredentials(model="gpt-4", model_type=ModelType.LLM),
                "tenant1",
                _account(),
                "openai",
            )

        assert "credentials" in result
        lb_service.return_value.get_load_balancing_configs.assert_called_once_with(
            tenant_id="tenant1",
            provider="openai",
            model="gpt-4",
            model_type=ModelType.LLM,
            session=sqlite_session,
            config_from="",
        )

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

    def test_get_empty_credentials(self, app: Flask, sqlite_session: Session) -> None:
        api = ModelProviderModelCredentialApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/", query_string={"model": "gpt", "model_type": ModelType.LLM}),
            patch("controllers.console.workspace.models.ModelProviderService") as service,
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb,
        ):
            service.return_value.get_model_credential.return_value = None
            service.return_value.provider_manager.get_provider_model_available_credentials.return_value = list[object]()
            lb.return_value.get_load_balancing_configs.return_value = (False, list[object]())

            result = method(
                api,
                sqlite_session,
                ParserGetCredentials(model="gpt", model_type=ModelType.LLM),
                "t1",
                _account(),
                "openai",
            )

        assert result["credentials"] == {}
        lb.return_value.get_load_balancing_configs.assert_called_once_with(
            tenant_id="t1",
            provider="openai",
            model="gpt",
            model_type=ModelType.LLM,
            session=sqlite_session,
            config_from="",
        )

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


@dataclass(frozen=True)
class _CurrentUserProxy:
    account: Account

    def _get_current_object(self) -> Account:
        return self.account


class TestModelLoadBalancingSessionBoundary:
    def test_post_commits_injected_session_on_success(
        self, app: Flask, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "11111111-1111-4111-8111-111111111111"
        account = make_account(role=TenantAccountRole.OWNER)
        identity = AccountWithTenant(account, tenant_id)
        payload = {
            "model": "gpt-4o",
            "model_type": ModelType.LLM,
            "load_balancing": {
                "configs": [{"name": "primary", "enabled": True}],
                "enabled": True,
            },
        }
        seen_sessions: list[Session] = []

        def _fake_update_configs(
            *,
            tenant_id: str,
            provider: str,
            model: str,
            model_type: ModelType,
            configs: list[dict[str, object]],
            config_from: str,
            session: Session,
        ) -> None:
            assert configs == [{"name": "primary", "enabled": True}]
            assert config_from == ""
            seen_sessions.append(session)
            session.add(
                LoadBalancingModelConfig(
                    tenant_id=tenant_id,
                    provider_name=provider,
                    model_name=model,
                    model_type=model_type,
                    name="primary",
                )
            )

        with (
            app.test_request_context("/", method="POST", json=payload),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=False),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("libs.login.current_user", _CurrentUserProxy(account)),
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            g._login_user = account
            lb_service.return_value.update_load_balancing_configs.side_effect = _fake_update_configs

            response = ModelProviderModelApi().post(provider="openai")

        assert isinstance(response, tuple)
        result, status = response
        assert status == 200
        assert result == {"result": "success"}
        assert len(seen_sessions) == 1
        assert isinstance(seen_sessions[0], Session)
        with sqlite_session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == tenant_id,
                    LoadBalancingModelConfig.provider_name == "openai",
                    LoadBalancingModelConfig.model_name == "gpt-4o",
                )
            )
            assert row is not None
            assert row.name == "primary"

    def test_post_rolls_back_injected_session_on_error(
        self, app: Flask, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "22222222-2222-4222-8222-222222222222"
        account = make_account(role=TenantAccountRole.OWNER)
        identity = AccountWithTenant(account, tenant_id)
        payload = {
            "model": "gpt-4o",
            "model_type": ModelType.LLM,
            "load_balancing": {
                "configs": [{"name": "primary", "enabled": True}],
                "enabled": True,
            },
        }

        def _failing_update_configs(
            *,
            tenant_id: str,
            provider: str,
            model: str,
            model_type: ModelType,
            configs: list[dict[str, object]],
            config_from: str,
            session: Session,
        ) -> None:
            assert configs == [{"name": "primary", "enabled": True}]
            assert config_from == ""
            session.add(
                LoadBalancingModelConfig(
                    tenant_id=tenant_id,
                    provider_name=provider,
                    model_name=model,
                    model_type=model_type,
                    name="uncommitted",
                )
            )
            session.flush()
            raise ValueError("update failed")

        with (
            app.test_request_context("/", method="POST", json=payload),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=False),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("libs.login.current_user", _CurrentUserProxy(account)),
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            g._login_user = account
            lb_service.return_value.update_load_balancing_configs.side_effect = _failing_update_configs

            with pytest.raises(ValueError, match="update failed"):
                ModelProviderModelApi().post(provider="openai")

        with sqlite_session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == tenant_id)
            )
            assert row is None

    def test_get_credentials_commits_lazy_inherit_config_through_with_session(
        self, app: Flask, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "33333333-3333-4333-8333-333333333333"
        account = make_account(role=TenantAccountRole.OWNER)
        identity = AccountWithTenant(account, tenant_id)
        seen_sessions: list[Session] = []

        def _fake_get_configs(
            *,
            tenant_id: str,
            provider: str,
            model: str,
            model_type: ModelType,
            session: Session,
            config_from: str,
        ) -> tuple[bool, list[object]]:
            assert config_from == ""
            seen_sessions.append(session)
            session.add(
                LoadBalancingModelConfig(
                    tenant_id=tenant_id,
                    provider_name=provider,
                    model_name=model,
                    model_type=model_type,
                    name="__inherit__",
                )
            )
            return False, []

        with (
            app.test_request_context("/", query_string={"model": "gpt-4o", "model_type": ModelType.LLM}),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=False),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("libs.login.current_user", _CurrentUserProxy(account)),
            patch("controllers.console.workspace.models.ModelProviderService") as provider_service,
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            g._login_user = account
            provider_service.return_value.get_model_credential.return_value = None
            provider_service.return_value.get_provider_model_available_credentials.return_value = list[object]()
            lb_service.return_value.get_load_balancing_configs.side_effect = _fake_get_configs

            result = ModelProviderModelCredentialApi().get(provider="openai")

        assert isinstance(result, dict)
        assert result["credentials"] == {}
        assert result["load_balancing"] == {"enabled": False, "configs": []}
        assert len(seen_sessions) == 1
        assert isinstance(seen_sessions[0], Session)
        with sqlite_session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == tenant_id,
                    LoadBalancingModelConfig.name == "__inherit__",
                )
            )
            assert row is not None

    def test_get_credentials_rolls_back_injected_session_on_error(
        self, app: Flask, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "44444444-4444-4444-8444-444444444444"
        account = make_account(role=TenantAccountRole.OWNER)
        identity = AccountWithTenant(account, tenant_id)

        def _failing_get_configs(
            *,
            tenant_id: str,
            provider: str,
            model: str,
            model_type: ModelType,
            session: Session,
            config_from: str,
        ) -> tuple[bool, list[object]]:
            assert config_from == ""
            session.add(
                LoadBalancingModelConfig(
                    tenant_id=tenant_id,
                    provider_name=provider,
                    model_name=model,
                    model_type=model_type,
                    name="__inherit__",
                )
            )
            session.flush()
            raise ValueError("lookup failed")

        with (
            app.test_request_context("/", query_string={"model": "gpt-4o", "model_type": ModelType.LLM}),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=False),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=identity),
            patch("controllers.common.wraps.current_account_with_tenant", return_value=identity),
            patch("libs.login.current_user", _CurrentUserProxy(account)),
            patch("controllers.console.workspace.models.ModelProviderService") as provider_service,
            patch("controllers.console.workspace.models.ModelLoadBalancingService") as lb_service,
        ):
            g._login_user = account
            provider_service.return_value.get_model_credential.return_value = None
            lb_service.return_value.get_load_balancing_configs.side_effect = _failing_get_configs

            with pytest.raises(ValueError, match="lookup failed"):
                ModelProviderModelCredentialApi().get(provider="openai")

        with sqlite_session_factory() as verify_session:
            row = verify_session.scalar(
                select(LoadBalancingModelConfig).where(LoadBalancingModelConfig.tenant_id == tenant_id)
            )
            assert row is None
