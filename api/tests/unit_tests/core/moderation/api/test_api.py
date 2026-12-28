from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from flask import Flask
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from core.moderation.api.api import ApiModeration
from core.moderation.base import ModerationAction, ModerationInputsResult, ModerationOutputsResult
from domain.moderation.api_parameters import ModerationInputParams, ModerationOutputParams
from models.api_based_extension import APIBasedExtension
from repositories.api_based_extension_repository import APIBasedExtensionRepository
from services.api_moderation_service import APIModerationService

if TYPE_CHECKING:
    from controllers.console.app.model_config_payload import AppModerationConfigPayload


@dataclass
class _Outbound:
    input_calls: list[tuple[str, str, ModerationInputParams]] = field(default_factory=list)
    output_calls: list[tuple[str, str, ModerationOutputParams]] = field(default_factory=list)
    decrypt_calls: list[tuple[str, str]] = field(default_factory=list)
    response: JsonValue = field(default_factory=lambda: {"flagged": True, "action": "direct_output"})

    def decrypt(self, tenant_id: str, ciphertext: str) -> str:
        self.decrypt_calls.append((tenant_id, ciphertext))
        return "decrypted-key"

    def inputs(self, endpoint: str, key: str, params: ModerationInputParams) -> JsonValue:
        self.input_calls.append((endpoint, key, params))
        return self.response

    def outputs(self, endpoint: str, key: str, params: ModerationOutputParams) -> JsonValue:
        self.output_calls.append((endpoint, key, params))
        return self.response


class TestApiModeration:
    @pytest.fixture(autouse=True)
    def bound_runtime(self, sqlite_session_factory: sessionmaker[Session]) -> Iterator[_Outbound]:
        with sqlite_session_factory.begin() as session:
            extension = APIBasedExtension(
                tenant_id="test-tenant-id",
                name="Test Extension",
                api_endpoint="http://api.test",
                api_key="encrypted-key",
            )
            extension.id = "test-extension-id"
            session.add(extension)
        outbound = _Outbound()
        app = Flask(__name__)
        app.extensions["api_moderation"] = APIModerationService(
            find_extension=APIBasedExtensionRepository(session_factory=sqlite_session_factory).find_extension,
            decrypt_key=outbound.decrypt,
            request_inputs=outbound.inputs,
            request_outputs=outbound.outputs,
        )
        with app.app_context():
            yield outbound

    @pytest.fixture
    def api_config(self) -> AppModerationConfigPayload:
        return {
            "inputs_config": {
                "enabled": True,
            },
            "outputs_config": {
                "enabled": True,
            },
            "api_based_extension_id": "test-extension-id",
        }

    @pytest.fixture
    def api_moderation(self, api_config: AppModerationConfigPayload) -> ApiModeration:
        return ApiModeration(app_id="test-app-id", tenant_id="test-tenant-id", config=dict(api_config))

    def test_validate_config_success(self, bound_runtime: _Outbound, api_config: AppModerationConfigPayload) -> None:
        ApiModeration.validate_config("test-tenant-id", dict(api_config))
        assert bound_runtime.decrypt_calls == []
        assert bound_runtime.input_calls == []
        assert bound_runtime.output_calls == []

    def test_validate_config_missing_extension_id(self) -> None:
        config = {
            "inputs_config": {"enabled": True},
            "outputs_config": {"enabled": True},
        }
        with pytest.raises(ValueError, match="api_based_extension_id is required"):
            ApiModeration.validate_config("test-tenant-id", config)

    def test_validate_config_extension_not_found(self, api_config: AppModerationConfigPayload) -> None:
        api_config["api_based_extension_id"] = "missing"
        with pytest.raises(ValueError, match="API-based Extension not found"):
            ApiModeration.validate_config("test-tenant-id", dict(api_config))

    def test_moderation_for_inputs_enabled(self, bound_runtime: _Outbound, api_moderation: ApiModeration) -> None:
        bound_runtime.response = {"flagged": True, "action": "direct_output", "preset_response": "Blocked by API"}

        result = api_moderation.moderation_for_inputs(inputs={"q": "a"}, query="hello")

        assert isinstance(result, ModerationInputsResult)
        assert result.flagged is True
        assert result.action == ModerationAction.DIRECT_OUTPUT
        assert result.preset_response == "Blocked by API"

        assert bound_runtime.decrypt_calls == [("test-tenant-id", "encrypted-key")]
        assert bound_runtime.input_calls == [
            (
                "http://api.test",
                "decrypted-key",
                ModerationInputParams(app_id="test-app-id", inputs={"q": "a"}, query="hello"),
            )
        ]
        assert bound_runtime.output_calls == []

    def test_moderation_for_inputs_disabled(self) -> None:
        config = {
            "inputs_config": {"enabled": False},
            "outputs_config": {"enabled": True},
            "api_based_extension_id": "ext-id",
        }
        moderation = ApiModeration("app-id", "tenant-id", config)
        result = moderation.moderation_for_inputs(inputs={}, query="")

        assert result.flagged is False
        assert result.action == ModerationAction.DIRECT_OUTPUT
        assert result.preset_response == ""

    def test_moderation_for_inputs_no_config(self) -> None:
        moderation = ApiModeration("app-id", "tenant-id", None)
        with pytest.raises(ValueError, match="The config is not set"):
            moderation.moderation_for_inputs({}, "")

    def test_moderation_for_outputs_enabled(self, bound_runtime: _Outbound, api_moderation: ApiModeration) -> None:
        bound_runtime.response = {"flagged": False, "action": "direct_output", "preset_response": ""}

        result = api_moderation.moderation_for_outputs(text="hello world")

        assert isinstance(result, ModerationOutputsResult)
        assert result.flagged is False

        assert bound_runtime.output_calls == [
            ("http://api.test", "decrypted-key", ModerationOutputParams(app_id="test-app-id", text="hello world"))
        ]
        assert bound_runtime.input_calls == []

    def test_moderation_for_outputs_disabled(self) -> None:
        config = {
            "inputs_config": {"enabled": True},
            "outputs_config": {"enabled": False},
            "api_based_extension_id": "ext-id",
        }
        moderation = ApiModeration("app-id", "tenant-id", config)
        result = moderation.moderation_for_outputs(text="test")

        assert result.flagged is False
        assert result.action == ModerationAction.DIRECT_OUTPUT

    def test_moderation_for_outputs_no_config(self) -> None:
        moderation = ApiModeration("app-id", "tenant-id", None)
        with pytest.raises(ValueError, match="The config is not set"):
            moderation.moderation_for_outputs("test")

    def test_moderation_for_inputs_extension_not_found(
        self, api_config: AppModerationConfigPayload, bound_runtime: _Outbound
    ) -> None:
        api_config["api_based_extension_id"] = "missing"
        moderation = ApiModeration("test-app-id", "test-tenant-id", dict(api_config))
        with pytest.raises(ValueError, match="API-based Extension not found"):
            moderation.moderation_for_inputs({})
        assert bound_runtime.decrypt_calls == []
        assert bound_runtime.input_calls == []

    def test_get_api_based_extension(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        target = APIBasedExtension(
            tenant_id="tenant-1",
            name="Target extension",
            api_endpoint="https://example.com/moderate",
            api_key="encrypted-key",
        )
        target.id = "ext-1"
        other_tenant = APIBasedExtension(
            tenant_id="tenant-2",
            name="Other extension",
            api_endpoint="https://example.com/other",
            api_key="other-key",
        )
        other_tenant.id = "ext-2"
        sqlite_session.add_all((target, other_tenant))
        sqlite_session.commit()

        repository = APIBasedExtensionRepository(session_factory=sqlite_session_factory)
        result = repository.find_extension("tenant-1", "ext-1")
        assert result is not None
        assert result.id == target.id
        assert result.api_endpoint == target.api_endpoint
        assert repository.find_extension("tenant-1", "ext-2") is None
