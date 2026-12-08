from collections.abc import Generator
from contextlib import contextmanager
from inspect import unwrap
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from pytest_mock import MockerFixture

from controllers.common.rbac import Workspace
from controllers.console.workspace.error import CustomModelOrderConflictError, CustomModelOrderInvalidError
from controllers.console.workspace.model_order import ModelOrderPayload, ModelProviderModelOrderApi
from controllers.console.wraps import RBACPermission
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.entities.model_entities import ModelType
from machinery.context import RequestContext
from services.model_provider.custom_model_order_service import (
    CustomModelOrder,
    CustomModelOrderDuplicateModelError,
    CustomModelOrderMismatchError,
)
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks

TENANT_ID = "11111111-1111-4111-8111-111111111111"
PROVIDER = "langgenius/openai_api_compatible/openai_api_compatible"


def _request_context() -> RequestContext:
    return RequestContext(request_id="request-id", trace_id=None, account_id="account-1", active_workspace_id=TENANT_ID)


@contextmanager
def _application_services(services: ApplicationServices) -> Generator[None]:
    with patch("controllers.console.workspace.model_order.application_services", return_value=services):
        yield


def test_route_declares_the_model_configuration_permission() -> None:
    (check,) = rbac_checks(ModelProviderModelOrderApi.patch)

    assert check.scene is RBACPermission.PLUGIN_MODEL_CONFIG
    assert isinstance(check.locator, Workspace)


def test_payload_requires_at_least_one_model() -> None:
    with pytest.raises(ValidationError):
        ModelOrderPayload(model_type=ModelType.LLM, models=[])


def test_patch_forwards_the_order_to_the_application_service(
    account_application_services: ApplicationServices, mocker: MockerFixture
) -> None:
    reorder = mocker.patch.object(account_application_services.custom_model_orders, "reorder")
    api = ModelProviderModelOrderApi()

    with _application_services(account_application_services):
        result = unwrap(api.patch)(
            api,
            req_data=ModelOrderPayload(model_type=ModelType.LLM, models=["b", "a"]),
            request_context=_request_context(),
            provider=PROVIDER,
        )

    reorder.assert_called_once_with(
        _request_context(),
        CustomModelOrder(provider=PROVIDER, model_type=ModelType.LLM, model_names=("b", "a")),
    )
    assert result == {"result": "success"}


@pytest.mark.parametrize(
    ("service_error", "http_error"),
    [
        (CustomModelOrderDuplicateModelError(["a"]), CustomModelOrderInvalidError),
        (CustomModelOrderMismatchError("stale"), CustomModelOrderConflictError),
    ],
)
def test_patch_translates_service_errors(
    account_application_services: ApplicationServices,
    mocker: MockerFixture,
    service_error: Exception,
    http_error: type[Exception],
) -> None:
    mocker.patch.object(account_application_services.custom_model_orders, "reorder", side_effect=service_error)
    api = ModelProviderModelOrderApi()

    with _application_services(account_application_services), pytest.raises(http_error):
        unwrap(api.patch)(
            api,
            req_data=ModelOrderPayload(model_type=ModelType.LLM, models=["a"]),
            request_context=_request_context(),
            provider=PROVIDER,
        )
