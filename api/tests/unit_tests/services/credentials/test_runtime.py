"""Runtime errors stop a batch before the next provider and never disclose stored values."""

from dataclasses import dataclass, field

import pytest

from services.credentials.query import ToolRuntimeCredential
from services.credentials.runtime import RuntimeCredentialService
from services.credentials.runtime_types import (
    InvalidRuntimeCredentialError,
    ModelCredentialSchema,
    ModelSchemaLookup,
    RuntimeCredentialNotFoundError,
    RuntimeCredentialRequest,
    ToolDecryptor,
)

MODEL = RuntimeCredentialRequest("m", "model-provider", "model")
TOOL = RuntimeCredentialRequest("t", "tool-provider", "tool")


@dataclass
class Credentials:
    config: str | None
    calls: list[str] = field(default_factory=list)

    def get_model_credential_config(
        self, *, workspace_id: str, providers: tuple[str, ...], credential_id: str
    ) -> str | None:
        assert (workspace_id, providers, credential_id) == ("tenant", ("canonical", "legacy"), "m")
        self.calls.append("model")
        return self.config

    def get_tool_credential(
        self, *, workspace_id: str, providers: tuple[str, ...], credential_id: str
    ) -> ToolRuntimeCredential:
        assert (workspace_id, providers, credential_id) == ("tenant", ("tool-provider",), "t")
        self.calls.append("tool")
        return ToolRuntimeCredential("t", workspace_id, "owner", providers[0], "oauth2", "sensitive", 1)

    def models(self, workspace_id: str) -> ModelSchemaLookup:
        self.calls.append("catalog")
        assert workspace_id == "tenant"
        return lambda _provider: ModelCredentialSchema(("canonical", "legacy"), ("key", "optional", "absent"))

    def tool(self, workspace_id: str, provider: str) -> ToolDecryptor:
        self.calls.append("provider")
        if provider != TOOL.provider:
            raise LookupError("sensitive")
        return lambda record: {"value": self.decrypt(workspace_id, record.encrypted_credentials or "")}

    @staticmethod
    def decrypt(workspace_id: str, token: str) -> str:
        assert workspace_id == "tenant"
        raise ValueError(f"failed to read {token}")

    def service(self) -> RuntimeCredentialService:
        return RuntimeCredentialService(
            queries=self, load_models=self.models, load_tool=self.tool, decrypt_token=self.decrypt
        )


@pytest.mark.parametrize("config", ["{", "null", "[]", '"string"', "0"])
def test_invalid_config_stops_before_loading_the_next_provider(config: str) -> None:
    credentials = Credentials(config)
    with pytest.raises(InvalidRuntimeCredentialError, match="credential 'm' has invalid config"):
        credentials.service().resolve(workspace_id="tenant", credentials=[MODEL, TOOL])
    assert credentials.calls == ["catalog", "model"]


@pytest.mark.parametrize("config", ["", None])
def test_missing_config_is_not_a_decryption_error(config: str | None) -> None:
    with pytest.raises(RuntimeCredentialNotFoundError, match="credential 'm' not found"):
        Credentials(config).service().resolve(workspace_id="tenant", credentials=[MODEL])


def test_tool_provider_failure_precedes_query_and_model_loading(caplog: pytest.LogCaptureFixture) -> None:
    credentials = Credentials(None)
    missing = RuntimeCredentialRequest("t", "missing", "tool")
    with pytest.raises(RuntimeCredentialNotFoundError, match="tool provider 'missing' not found"):
        credentials.service().resolve(workspace_id="tenant", credentials=[missing, MODEL])
    assert credentials.calls == ["provider"]
    assert "sensitive" not in caplog.text


@pytest.mark.parametrize("item", [MODEL, TOOL])
def test_decryption_failure_hides_secret_and_stops_batch(
    caplog: pytest.LogCaptureFixture, item: RuntimeCredentialRequest
) -> None:
    credentials = Credentials('{"key": "sensitive"}')
    with pytest.raises(InvalidRuntimeCredentialError) as exc:
        credentials.service().resolve(workspace_id="tenant", credentials=[item, MODEL])
    assert str(exc.value) == f"credential '{item.credential_id}' decrypt failed"
    assert credentials.calls == (["catalog", "model"] if item == MODEL else ["provider", "tool"])
    assert "sensitive" not in caplog.text
    assert "failed to resolve runtime" in caplog.text


def test_null_and_missing_secrets_skip_decryption_and_catalog_is_batch_local() -> None:
    credentials = Credentials('{"optional": null, "host": "example"}')
    service = credentials.service()
    for _ in range(2):
        [result] = service.resolve(workspace_id="tenant", credentials=[MODEL])
        assert result.values == {"optional": None, "host": "example"}
    assert credentials.calls == ["catalog", "model", "catalog", "model"]
