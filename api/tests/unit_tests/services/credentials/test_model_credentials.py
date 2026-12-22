"""Model credential ownership and form selection are independent of provider loading."""

import pytest

from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.provider_entities import CredentialFormSchema, FormType
from services.credentials.model_credentials import configured_provider_names, secret_variables


@pytest.mark.parametrize(
    ("provider", "names"),
    [
        ("langgenius/openai/openai", ("langgenius/openai/openai", "openai")),
        ("langgenius/gemini/google", ("langgenius/gemini/google", "google")),
        ("langgenius/other/openai", ("langgenius/other/openai",)),
        ("vendor/openai/openai", ("vendor/openai/openai",)),
        ("openai", ("openai",)),
    ],
)
def test_configured_provider_names_do_not_expand_other_plugins(provider: str, names: tuple[str, ...]) -> None:
    assert configured_provider_names(provider) == names


def test_secret_variables_preserve_form_order_and_skip_non_secrets() -> None:
    label = I18nObject(en_US="Field")
    key = CredentialFormSchema(variable="key", label=label, type=FormType.SECRET_INPUT)
    url = CredentialFormSchema(variable="url", label=label, type=FormType.TEXT_INPUT)
    token = CredentialFormSchema(variable="token", label=label, type=FormType.SECRET_INPUT)
    assert secret_variables([]) == []
    assert secret_variables([url]) == []
    assert secret_variables([key, url, token, key]) == ["key", "token", "key"]
