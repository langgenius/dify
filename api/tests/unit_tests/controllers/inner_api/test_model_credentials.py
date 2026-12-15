"""Verify the authentication and response of Enterprise credential activation."""

from unittest.mock import patch
from uuid import uuid4

import pytest
from flask import Flask

from controllers.inner_api.model_credentials import EnterpriseModelCredentialActivateApi
from controllers.inner_api.wraps import InnerApiUnauthorizedError
from tests.helpers.unit.config_override import config_overrides_context


@pytest.mark.parametrize("authorized", [True, False])
def test_enterprise_model_credential_activation_requires_inner_key(app: Flask, authorized: bool) -> None:
    tenant_id, credential_id = str(uuid4()), str(uuid4())
    payload = {
        "tenant_id": tenant_id,
        "provider": "school/plugin/provider",
        "credential_id": credential_id,
        "target": {"scope": "provider"},
    }

    with (
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        patch("controllers.inner_api.model_credentials.ModelProviderService") as service,
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-test-key"),
        app.test_request_context(
            method="POST",
            json=payload,
            headers={"X-Inner-Api-Key": "inner-test-key"} if authorized else {},
        ),
    ):
        if not authorized:
            with pytest.raises(InnerApiUnauthorizedError):
                EnterpriseModelCredentialActivateApi().post()
            service.assert_not_called()
            return
        assert EnterpriseModelCredentialActivateApi().post() == {"credential_id": credential_id}
        service.return_value.switch_active_provider_credential.assert_called_once_with(
            tenant_id, "school/plugin/provider", credential_id, initialize_if_missing=True
        )
