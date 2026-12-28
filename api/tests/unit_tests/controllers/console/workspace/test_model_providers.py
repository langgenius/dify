from collections.abc import Callable
from inspect import unwrap
from types import FunctionType, SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask, g, request
from pydantic_core import ValidationError
from werkzeug.exceptions import Forbidden, UnprocessableEntity

from configs import dify_config
from controllers.common.rbac import AgentId, RBACPermission, Workspace
from controllers.console.agent.composer import AgentComposerApi, AgentComposerCandidatesApi, AgentComposerValidateApi
from controllers.console.agent.roster import AgentAppApi
from controllers.console.workspace.model_providers import (
    ModelProviderCredentialApi,
    ModelProviderCredentialSwitchApi,
    ModelProviderCreditsApi,
    ModelProviderIconApi,
    ModelProviderListApi,
    ModelProviderPaymentCheckoutUrlApi,
    ModelProviderSummaryListApi,
    ModelProviderValidateApi,
    ParserCredentialCreate,
    ParserCredentialDelete,
    ParserCredentialId,
    ParserCredentialSwitch,
    ParserCredentialUpdate,
    ParserCredentialValidate,
    ParserModelList,
    ParserPreferredProviderType,
    PreferredProviderTypeUpdateApi,
)
from controllers.console.workspace.models import ModelProviderModelCredentialApi
from controllers.console.workspace.tool_providers import (
    ToolBuiltinProviderAddApi,
    ToolMCPDetailApi,
    ToolOAuthCustomClient,
)
from core.entities.provider_entities import CredentialConfiguration
from enums import CloudPlan, DeploymentEdition
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from libs.external_api import ExternalApi
from models import Account
from models.account import AccountStatus, TenantAccountRole
from models.provider import ProviderType
from services.billing_client import billing
from services.billing_service import BillingService
from services.enterprise.rbac_service import RBACService
from services.entities.model_provider_entities import (
    CustomConfigurationResponse,
    CustomConfigurationStatus,
    ModelProviderCustomConfigurationSummaryResponse,
    ModelProviderPluginSummaryResponse,
    ModelProviderSummaryResponse,
    ModelProviderSystemConfigurationSummaryResponse,
    ProviderResponse,
    SystemConfigurationResponse,
)
from services.workspace.contracts import EffectiveCreditPool
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks


@pytest.mark.parametrize(
    ("method", "permission"),
    [
        (ToolBuiltinProviderAddApi.post, RBACPermission.CREDENTIAL_CREATE),
    ],
)
def test_workspace_credential_mutations_require_management_permission(
    method: FunctionType, permission: RBACPermission
) -> None:
    legacy_wrapper = unwrap(method, stop=lambda wrapper: "is_admin_or_owner_required" in wrapper.__code__.co_qualname)
    assert "is_admin_or_owner_required" in legacy_wrapper.__code__.co_qualname

    [check] = rbac_checks(method)
    assert check.scene == permission
    assert isinstance(check.locator, Workspace)


@pytest.mark.parametrize(
    "method",
    [
        ModelProviderCredentialApi.get,
        ModelProviderModelCredentialApi.get,
    ],
)
def test_model_provider_credential_get_requires_admin_and_rbac(
    method: FunctionType,
) -> None:
    """GET endpoints that return provider credential details must enforce
    the same admin + RBAC gates as their sibling POST/PUT/DELETE methods."""
    legacy_wrapper = unwrap(method, stop=lambda wrapper: "is_admin_or_owner_required" in wrapper.__code__.co_qualname)
    assert "is_admin_or_owner_required" in legacy_wrapper.__code__.co_qualname

    [check] = rbac_checks(method)
    assert check.scene == RBACPermission.CREDENTIAL_MANAGE
    assert isinstance(check.locator, Workspace)


def test_tool_oauth_custom_client_get_requires_admin_and_rbac() -> None:
    """GET endpoint that returns custom OAuth client params must enforce
    the same admin + RBAC gates as its sibling POST and DELETE methods."""
    method = ToolOAuthCustomClient.get

    legacy_wrapper = unwrap(method, stop=lambda wrapper: "is_admin_or_owner_required" in wrapper.__code__.co_qualname)
    assert "is_admin_or_owner_required" in legacy_wrapper.__code__.co_qualname

    [check] = rbac_checks(method)
    assert check.scene == RBACPermission.CREDENTIAL_MANAGE
    assert isinstance(check.locator, Workspace)


@pytest.mark.parametrize(
    ("method", "permission"),
    [
        (AgentAppApi.get, RBACPermission.AGENT_PREVIEW),
        (AgentComposerApi.get, RBACPermission.AGENT_PREVIEW),
        (AgentComposerApi.put, RBACPermission.AGENT_EDIT),
        (AgentComposerValidateApi.post, RBACPermission.AGENT_PREVIEW),
        (AgentComposerCandidatesApi.get, RBACPermission.AGENT_PREVIEW),
    ],
)
def test_agent_app_details_and_composer_require_agent_rbac(method: FunctionType, permission: RBACPermission) -> None:
    """Require the route's preview or edit permission on the Agent resource."""
    [check] = rbac_checks(method)
    assert check.scene == permission
    assert isinstance(check.locator, AgentId)


def test_tool_mcp_detail_get_requires_rbac() -> None:
    """GET endpoint that returns MCP provider details must enforce
    the workspace MCP management RBAC gate."""
    method = ToolMCPDetailApi.get

    [check] = rbac_checks(method)
    assert check.scene == RBACPermission.MCP_MANAGE
    assert isinstance(check.locator, Workspace)


VALID_UUID = "123e4567-e89b-12d3-a456-426614174000"
INVALID_UUID = "123"


def make_account() -> Account:
    account = Account(name="Provider Owner", email="owner@example.com")
    account.id = "account-1"
    return account


def make_provider_response() -> ProviderResponse:
    return ProviderResponse(
        tenant_id="tenant1",
        provider="openai",
        label=I18nObject(en_US="OpenAI", zh_Hans="OpenAI"),
        description=I18nObject(en_US="OpenAI models", zh_Hans="OpenAI models zh"),
        icon_small=I18nObject(en_US="icon.svg", zh_Hans="icon.svg"),
        icon_small_dark=I18nObject(en_US="icon-dark.svg", zh_Hans="icon-dark.svg"),
        background="#ffffff",
        supported_model_types=[ModelType.LLM, ModelType.TEXT_EMBEDDING],
        configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL, ConfigurateMethod.CUSTOMIZABLE_MODEL],
        preferred_provider_type=ProviderType.CUSTOM,
        custom_configuration=CustomConfigurationResponse(
            status=CustomConfigurationStatus.ACTIVE,
            current_credential_id=VALID_UUID,
            current_credential_name="production",
            available_credentials=[],
            custom_models=[],
            can_added_models=[],
        ),
        system_configuration=SystemConfigurationResponse(
            enabled=True,
            current_quota_type=None,
            quota_configurations=[],
        ),
    )


def expected_provider_payload() -> dict[str, object]:
    icon_url_prefix = f"{dify_config.CONSOLE_API_URL}/console/api/workspaces/tenant1/model-providers/openai"
    return {
        "tenant_id": "tenant1",
        "provider": "openai",
        "label": {"zh_Hans": "OpenAI", "en_US": "OpenAI"},
        "description": {"zh_Hans": "OpenAI models zh", "en_US": "OpenAI models"},
        "icon_small": {
            "zh_Hans": f"{icon_url_prefix}/icon_small/zh_Hans",
            "en_US": f"{icon_url_prefix}/icon_small/en_US",
        },
        "icon_small_dark": {
            "zh_Hans": f"{icon_url_prefix}/icon_small_dark/zh_Hans",
            "en_US": f"{icon_url_prefix}/icon_small_dark/en_US",
        },
        "background": "#ffffff",
        "help": None,
        "supported_model_types": ["llm", "text-embedding"],
        "configurate_methods": ["predefined-model", "customizable-model"],
        "provider_credential_schema": None,
        "model_credential_schema": None,
        "preferred_provider_type": "custom",
        "custom_configuration": {
            "status": "active",
            "current_credential_id": VALID_UUID,
            "current_credential_name": "production",
            "available_credentials": [],
            "custom_models": [],
            "can_added_models": [],
        },
        "system_configuration": {
            "enabled": True,
            "current_quota_type": None,
            "quota_configurations": [],
        },
    }


def _payload() -> dict[str, object]:
    """Mirror the source the ``@model_validate`` decorator reads for the request in scope.

    The tests build their contexts with ``test_request_context``, which defaults to GET even for
    handlers mounted on POST, so fall back to the JSON body whenever the query string is empty.
    """
    args: dict[str, object] = dict(request.args.to_dict(flat=True))
    if args:
        return args
    body = request.get_json(silent=True)
    return dict(body) if isinstance(body, dict) else {}


class TestModelProviderListApi:
    def test_get_success(self, app: Flask) -> None:
        api = ModelProviderListApi()
        method = unwrap(api.get)
        provider = make_provider_response()

        with (
            app.test_request_context("/?model_type=llm"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_provider_list",
                return_value=[provider],
            ) as get_provider_list,
        ):
            result = method(api, ParserModelList.model_validate(_payload()), "tenant1")

        get_provider_list.assert_called_once_with(tenant_id="tenant1", model_type=ModelType.LLM)
        assert result == {"data": [expected_provider_payload()]}


class TestModelProviderSummaryListApi:
    def test_get_success(self, app: Flask) -> None:
        api = ModelProviderSummaryListApi()
        method = unwrap(api.get)
        provider = ModelProviderSummaryResponse(
            tenant_id="tenant1",
            provider="langgenius/openai/openai",
            plugin_id="langgenius/openai",
            label=I18nObject(en_US="OpenAI"),
            description=I18nObject(en_US="OpenAI models"),
            icon_small=I18nObject(en_US="icon.svg"),
            icon_small_dark=None,
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            preferred_provider_type=ProviderType.CUSTOM,
            is_configured=True,
            custom_configuration=ModelProviderCustomConfigurationSummaryResponse(
                status=CustomConfigurationStatus.ACTIVE,
                has_custom_models=True,
                available_credentials=[
                    CredentialConfiguration(
                        credential_id=VALID_UUID,
                        credential_name="production",
                    ),
                    CredentialConfiguration(
                        credential_id="223e4567-e89b-12d3-a456-426614174000",
                        credential_name="backup",
                    ),
                ],
                current_credential_id=VALID_UUID,
                current_credential_name="production",
                current_credential_usable=True,
            ),
            system_configuration=ModelProviderSystemConfigurationSummaryResponse(enabled=False),
        )
        plugin = ModelProviderPluginSummaryResponse(
            installation_id="installation-1",
            plugin_id="langgenius/openai",
            plugin_unique_identifier="langgenius/openai:1.0.0@checksum",
            runtime_type="local",
            source="marketplace",
            version="1.0.0",
        )

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_provider_summary_list",
                return_value=([provider], {"langgenius/openai": plugin}),
            ) as get_provider_summary_list,
        ):
            result = method(api, "tenant1")

        get_provider_summary_list.assert_called_once_with(tenant_id="tenant1")
        assert result["data"][0]["provider"] == "langgenius/openai/openai"
        assert "tenant_id" not in result["data"][0]
        assert result["data"][0]["custom_configuration"] == {
            "status": "active",
            "has_custom_models": True,
            "available_credentials": [
                {
                    "credential_id": VALID_UUID,
                    "credential_name": "production",
                },
                {
                    "credential_id": "223e4567-e89b-12d3-a456-426614174000",
                    "credential_name": "backup",
                },
            ],
            "current_credential_id": VALID_UUID,
            "current_credential_name": "production",
            "current_credential_usable": True,
        }
        assert result["plugins"]["langgenius/openai"]["installation_id"] == "installation-1"


class TestModelProviderCreditsApi:
    def test_get_success(self) -> None:
        api = ModelProviderCreditsApi()
        method = unwrap(api.get)
        credit_pool = EffectiveCreditPool(
            plan=CloudPlan.TEAM,
            pool_type="paid",
            quota_limit=-1,
            quota_used=999,
            next_credit_reset_date=1775001600,
        )

        with patch(
            "controllers.console.workspace.model_providers.application_services",
        ) as services:
            get_effective_credit_pool = services.return_value.workspaces.management.get_effective_credit_pool
            get_effective_credit_pool.return_value = credit_pool
            result = method(api, "tenant1")

        get_effective_credit_pool.assert_called_once_with("tenant1")
        assert result == {
            "pool_type": "paid",
            "quota_limit": -1,
            "quota_used": 999,
            "remaining_credits": -1,
            "is_unlimited": True,
            "is_exhausted": False,
            "exhausted_at": None,
            "next_credit_reset_date": 1775001600,
        }

    def test_get_without_effective_pool(self) -> None:
        api = ModelProviderCreditsApi()
        method = unwrap(api.get)

        with patch(
            "controllers.console.workspace.model_providers.application_services",
        ) as services:
            services.return_value.workspaces.management.get_effective_credit_pool.return_value = EffectiveCreditPool()
            result = method(api, "tenant1")

        assert result == {
            "pool_type": None,
            "quota_limit": None,
            "quota_used": None,
            "remaining_credits": None,
            "is_unlimited": False,
            "is_exhausted": True,
            "exhausted_at": None,
            "next_credit_reset_date": None,
        }


class TestModelProviderCredentialApi:
    def test_get_success(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.get)

        with (
            app.test_request_context(f"/?credential_id={VALID_UUID}"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_provider_credential",
                return_value={
                    "api_key": "sk-test",
                    "endpoint": "https://api.example.com",
                    "nested": {"region": "us-east-1"},
                },
            ) as get_provider_credential,
        ):
            result = method(api, ParserCredentialId.model_validate(_payload()), "tenant1", provider="openai")

        get_provider_credential.assert_called_once_with(
            tenant_id="tenant1", provider="openai", credential_id=VALID_UUID
        )
        assert result == {
            "credentials": {
                "api_key": "sk-test",
                "endpoint": "https://api.example.com",
                "nested": {"region": "us-east-1"},
            }
        }

    def test_get_current_credential_without_id(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.get)

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_provider_credential",
                return_value=None,
            ) as get_provider_credential,
        ):
            result = method(api, ParserCredentialId.model_validate(_payload()), "tenant1", provider="openai")

        get_provider_credential.assert_called_once_with(tenant_id="tenant1", provider="openai", credential_id=None)
        assert result == {"credentials": None}

    def test_post_create_success(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.post)

        payload = {"credentials": {"a": "b"}, "name": "test"}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.create_provider_credential",
                return_value=None,
            ) as create_provider_credential,
        ):
            result, status = method(
                api, ParserCredentialCreate.model_validate(_payload()), "tenant1", provider="openai"
            )

        create_provider_credential.assert_called_once_with(
            tenant_id="tenant1",
            provider="openai",
            credentials={"a": "b"},
            credential_name="test",
        )
        assert result == {"result": "success"}
        assert status == 201

    def test_post_create_validation_error(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.post)

        payload = {"credentials": {"a": "b"}}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.create_provider_credential",
                side_effect=CredentialsValidateFailedError("bad"),
            ),
        ):
            with pytest.raises(ValueError, match="bad"):
                method(api, ParserCredentialCreate.model_validate(_payload()), "tenant1", provider="openai")

    def test_put_update_success(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.put)

        payload = {"credential_id": VALID_UUID, "credentials": {"a": "b"}}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.update_provider_credential",
                return_value=None,
            ) as update_provider_credential,
        ):
            result = method(api, ParserCredentialUpdate.model_validate(_payload()), "tenant1", provider="openai")

        update_provider_credential.assert_called_once_with(
            tenant_id="tenant1",
            provider="openai",
            credentials={"a": "b"},
            credential_id=VALID_UUID,
            credential_name=None,
        )
        assert result == {"result": "success"}

    def test_put_invalid_uuid(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.put)

        payload = {"credential_id": INVALID_UUID, "credentials": {"a": "b"}}

        with app.test_request_context("/", json=payload):
            with pytest.raises(ValidationError):
                method(api, ParserCredentialUpdate.model_validate(_payload()), "tenant1", provider="openai")

    def test_delete_success(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.delete)

        payload = {"credential_id": VALID_UUID}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.remove_provider_credential",
                return_value=None,
            ) as remove_provider_credential,
        ):
            result, status = method(
                api, ParserCredentialDelete.model_validate(_payload()), "tenant1", provider="openai"
            )

        remove_provider_credential.assert_called_once_with(
            tenant_id="tenant1", provider="openai", credential_id=VALID_UUID
        )
        assert status == 204
        assert result == ""

    def test_delete_via_query_params(self, app: Flask) -> None:
        api = ModelProviderCredentialApi()
        method = unwrap(api.delete)

        payload = {"credential_id": VALID_UUID}

        with (
            app.test_request_context("/", method="DELETE", query_string=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.remove_provider_credential",
                return_value=None,
            ) as remove_provider_credential,
        ):
            result, status = method(
                api, ParserCredentialDelete.model_validate(payload), "tenant1", provider="openai"
            )

        remove_provider_credential.assert_called_once_with(
            tenant_id="tenant1", provider="openai", credential_id=VALID_UUID
        )
        assert status == 204
        assert result == ""


class TestModelProviderCredentialSwitchApi:
    def test_switch_success(self, app: Flask) -> None:
        api = ModelProviderCredentialSwitchApi()
        method = unwrap(api.post)

        payload = {"credential_id": VALID_UUID}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.switch_active_provider_credential",
                return_value=None,
            ) as switch_active_provider_credential,
        ):
            result = method(api, ParserCredentialSwitch.model_validate(_payload()), "tenant1", provider="openai")

        switch_active_provider_credential.assert_called_once_with(
            tenant_id="tenant1",
            provider="openai",
            credential_id=VALID_UUID,
        )
        assert result == {"result": "success"}

    def test_switch_invalid_uuid(self, app: Flask) -> None:
        api = ModelProviderCredentialSwitchApi()
        method = unwrap(api.post)

        payload = {"credential_id": INVALID_UUID}

        with app.test_request_context("/", json=payload):
            with pytest.raises(ValidationError):
                method(api, ParserCredentialSwitch.model_validate(_payload()), "tenant1", provider="openai")


class TestModelProviderValidateApi:
    def test_validate_success(self, app: Flask) -> None:
        api = ModelProviderValidateApi()
        method = unwrap(api.post)

        payload = {"credentials": {"a": "b"}}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.validate_provider_credentials",
                return_value=None,
            ) as validate_provider_credentials,
        ):
            result = method(api, ParserCredentialValidate.model_validate(_payload()), "tenant1", provider="openai")

        validate_provider_credentials.assert_called_once_with(
            tenant_id="tenant1", provider="openai", credentials={"a": "b"}
        )
        assert result == {"result": "success", "error": None}

    def test_validate_failure(self, app: Flask) -> None:
        api = ModelProviderValidateApi()
        method = unwrap(api.post)

        payload = {"credentials": {"a": "b"}}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.validate_provider_credentials",
                side_effect=CredentialsValidateFailedError("bad"),
            ),
        ):
            result = method(api, ParserCredentialValidate.model_validate(_payload()), "tenant1", provider="openai")

        assert result == {"result": "error", "error": "bad"}


class TestModelProviderIconApi:
    @pytest.mark.parametrize("icon_type", ["icon_small", "icon_small_dark", "ICON_SMALL", "ICON_SMALL_DARK"])
    def test_icon_success(self, app: Flask, icon_type: str) -> None:
        api = ModelProviderIconApi()

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_model_provider_icon",
                return_value=(b"123", "image/png"),
            ) as get_model_provider_icon,
        ):
            response = api.get(VALID_UUID, "openai", icon_type, "en_US")

        get_model_provider_icon.assert_called_once_with(
            tenant_id=VALID_UUID, provider="openai", icon_type=icon_type.lower(), lang="en_US"
        )
        assert response.mimetype == "image/png"
        response.direct_passthrough = False
        assert response.get_data() == b"123"

    def test_icon_not_found(self, app: Flask) -> None:
        api = ModelProviderIconApi()

        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.get_model_provider_icon",
                return_value=(None, None),
            ),
        ):
            with pytest.raises(
                ValueError, match="icon not found for provider openai, icon_type icon_small, lang en_US"
            ):
                api.get(VALID_UUID, "openai", "icon_small", "en_US")

    @pytest.mark.parametrize(
        ("tenant_id", "icon_type", "invalid_field"),
        [
            ("current", "icon_large", "tenant_id"),
            ("current", "icon_small", "tenant_id"),
            (INVALID_UUID, "icon_small", "tenant_id"),
            (VALID_UUID, "icon_large", "icon_type"),
            (VALID_UUID, "logo", "icon_type"),
        ],
    )
    def test_invalid_icon_path_returns_bad_request(self, tenant_id: str, icon_type: str, invalid_field: str) -> None:
        """Reject invalid paths over HTTP without configuring provider dependencies."""
        app = Flask(__name__)
        api = ExternalApi(app)
        api.add_resource(
            ModelProviderIconApi,
            "/console/api/workspaces/<string:tenant_id>/model-providers/"
            "<path:provider>/<string:icon_type>/<string:lang>",
        )

        response = app.test_client().get(
            f"/console/api/workspaces/{tenant_id}/model-providers/ollama/{icon_type}/en_US"
        )

        assert response.status_code == 400
        body = response.get_json()
        assert body["code"] == "invalid_param"
        assert body["status"] == 400
        assert invalid_field in body["message"]


class TestPreferredProviderTypeUpdateApi:
    def test_update_success(self, app: Flask) -> None:
        api = PreferredProviderTypeUpdateApi()
        method = unwrap(api.post)

        payload = {"preferred_provider_type": "custom"}

        with (
            app.test_request_context("/", json=payload),
            patch(
                "controllers.console.workspace.model_providers.ModelProviderService.switch_preferred_provider",
                return_value=None,
            ) as switch_preferred_provider,
        ):
            result = method(api, ParserPreferredProviderType.model_validate(_payload()), "tenant1", provider="openai")

        switch_preferred_provider.assert_called_once_with(
            tenant_id="tenant1", provider="openai", preferred_provider_type="custom"
        )
        assert result == {"result": "success"}


class TestModelProviderPaymentCheckoutUrlApi:
    def test_checkout_success(self, app: Flask) -> None:
        api = ModelProviderPaymentCheckoutUrlApi()
        method = unwrap(api.get)

        user = make_account()
        with (
            app.test_request_context("/"),
            patch(
                "controllers.console.workspace.model_providers.BillingService.get_model_provider_payment_link",
                return_value=billing.GetModelProviderPaymentLinkReply(url="https://payment.example.com/provider"),
            ) as get_model_provider_payment_link,
        ):
            result = method(api, "tenant1", user, provider="anthropic")

        get_model_provider_payment_link.assert_called_once_with(
            provider_name="anthropic",
            tenant_id="tenant1",
            account_id="account-1",
            prefilled_email="owner@example.com",
        )
        assert result == {"payment_link": "https://payment.example.com/provider"}

    def test_invalid_provider(self, app: Flask) -> None:
        api = ModelProviderPaymentCheckoutUrlApi()
        method = unwrap(api.get)

        with app.test_request_context("/"):
            with pytest.raises(ValueError, match="provider name openai is invalid"):
                method(api, "tenant1", make_account(), provider="openai")

    def test_checkout_declares_admin_and_billing_manage_rbac(self) -> None:
        method = ModelProviderPaymentCheckoutUrlApi.get
        legacy_wrapper = unwrap(
            method, stop=lambda wrapper: "is_admin_or_owner_required" in wrapper.__code__.co_qualname
        )
        assert "is_admin_or_owner_required" in legacy_wrapper.__code__.co_qualname

        [check] = rbac_checks(method)
        assert check.scene == RBACPermission.BILLING_MANAGE
        assert isinstance(check.locator, Workspace)

    @pytest.mark.parametrize(
        ("role", "allowed"),
        [
            (TenantAccountRole.OWNER, False),
            (TenantAccountRole.NORMAL, True),
        ],
    )
    def test_checkout_enforces_billing_manage_rbac(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        role: TenantAccountRole,
        allowed: bool,
    ) -> None:
        api = ModelProviderPaymentCheckoutUrlApi()
        account = make_account()
        account.role = role
        account.status = AccountStatus.ACTIVE

        rbac_calls: list[tuple[str, str | None, str, str | None, str | None]] = []
        payment_link_calls: list[tuple[str, str, str, str]] = []

        def check_access(
            tenant_id: str,
            account_id: str | None,
            *,
            scene: str,
            resource_type: str | None = None,
            resource_id: str | None = None,
            language: str | None = None,
        ) -> bool:
            del language
            rbac_calls.append((tenant_id, account_id, scene, resource_type, resource_id))
            return allowed

        def get_payment_link(
            provider_name: str,
            tenant_id: str,
            account_id: str,
            prefilled_email: str,
        ) -> billing.GetModelProviderPaymentLinkReply:
            payment_link_calls.append((provider_name, tenant_id, account_id, prefilled_email))
            return billing.GetModelProviderPaymentLinkReply(url="https://payment.example.com/provider")

        monkeypatch.setattr("controllers.console.wraps._is_setup_completed", lambda: True)
        monkeypatch.setattr(
            "controllers.common.wraps.current_account_with_tenant",
            lambda: (account, "tenant1"),
        )
        monkeypatch.setattr(
            "controllers.console.wraps.current_account_with_tenant",
            lambda: (account, "tenant1"),
        )
        monkeypatch.setattr(RBACService.CheckAccess, "check", check_access)
        monkeypatch.setattr(BillingService, "get_model_provider_payment_link", staticmethod(get_payment_link))

        with (
            app.test_request_context("/"),
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
                LOGIN_DISABLED=True,
                RBAC_ENABLED=True,
            ),
        ):
            g._login_user = account
            if allowed:
                result = api.get(provider="anthropic")
                assert result == {"payment_link": "https://payment.example.com/provider"}
                assert payment_link_calls == [("anthropic", "tenant1", "account-1", "owner@example.com")]
            else:
                with pytest.raises(Forbidden):
                    api.get(provider="anthropic")
                assert payment_link_calls == []

        assert rbac_calls == [("tenant1", "account-1", RBACPermission.BILLING_MANAGE, None, None)]

    def test_checkout_rejects_non_privileged_role(self, app: Flask) -> None:
        api = ModelProviderPaymentCheckoutUrlApi()
        account = make_account()

        with (
            app.test_request_context("/"),
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
                LOGIN_DISABLED=True,
                RBAC_ENABLED=False,
            ),
            patch(
                "controllers.console.workspace.model_providers.BillingService.get_model_provider_payment_link",
            ) as get_model_provider_payment_link,
        ):
            g._login_user = account
            with pytest.raises(Forbidden):
                api.get(provider="anthropic")

        get_model_provider_payment_link.assert_not_called()


class TestModelValidateDecorator:
    """The tests above unwrap the view, so this is what covers the decorators themselves."""

    EMPTY_BODY: dict[str, object] = {}
    EMPTY_KWARGS: dict[str, object] = {}

    @pytest.mark.parametrize(
        ("verb", "url", "body", "call"),
        [
            ("GET", "/?model_type=not-a-model-type", None, lambda: ModelProviderListApi().get()),
            (
                "GET",
                "/?credential_id=not-a-uuid",
                None,
                lambda: ModelProviderCredentialApi().get(provider="openai"),
            ),
            ("POST", "/", EMPTY_BODY, lambda: ModelProviderCredentialApi().post(provider="openai")),
            ("PUT", "/", EMPTY_BODY, lambda: ModelProviderCredentialApi().put(provider="openai")),
            ("DELETE", "/", EMPTY_BODY, lambda: ModelProviderCredentialApi().delete(provider="openai")),
            ("POST", "/", EMPTY_BODY, lambda: ModelProviderCredentialSwitchApi().post(provider="openai")),
            ("POST", "/", EMPTY_BODY, lambda: ModelProviderValidateApi().post(provider="openai")),
            ("POST", "/", EMPTY_BODY, lambda: PreferredProviderTypeUpdateApi().post(provider="openai")),
        ],
    )
    def test_invalid_input_is_rejected_before_the_handler_runs(
        self,
        app: Flask,
        verb: str,
        url: str,
        body: dict[str, object] | None,
        call: Callable[[], object],
    ) -> None:
        account = make_account()
        account.role = TenantAccountRole.OWNER

        with (
            app.test_request_context(url, method=verb, json=body),
            config_overrides_context(LOGIN_DISABLED=True, RBAC_ENABLED=False),
            patch("controllers.console.wraps._is_setup_completed", return_value=True),
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(account, "tenant1"),
            ),
            patch("libs.login.current_user", SimpleNamespace(_get_current_object=lambda: account)),
            patch("controllers.console.workspace.model_providers.ModelProviderService") as service,
        ):
            g._login_user = account
            with pytest.raises(UnprocessableEntity) as exc_info:
                call()

        assert exc_info.value.code == 422
        service.assert_not_called()
