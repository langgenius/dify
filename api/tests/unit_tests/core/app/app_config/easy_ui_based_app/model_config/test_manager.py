import json
import re
from collections.abc import Mapping
from itertools import starmap
from typing import cast

import pytest
from pytest_mock import MockerFixture

from core.app.app_config.easy_ui_based_app.model_config.manager import ModelConfigManager
from core.app.app_config.entities import ModelConfigEntity
from core.entities.model_entities import ModelStatus, ModelWithProviderEntity, SimpleModelProviderEntity
from core.entities.provider_configuration import ProviderConfigurations
from core.plugin.impl.model_runtime_factory import PluginModelAssembly
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import FetchFrom, ModelPropertyKey, ModelType
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from models.model import AppModelConfigDict

OPENAI = "langgenius/openai/openai"
ANTHROPIC = "langgenius/anthropic/anthropic"


def _app_model_config(config: Mapping[str, object]) -> AppModelConfigDict:
    """App model configs are JSON loaded from the database; these tests build partial ones."""
    return cast(AppModelConfigDict, config)


def _provider(provider: str) -> ProviderEntity:
    return ProviderEntity(
        provider=provider,
        label=I18nObject(en_US=provider),
        supported_model_types=[ModelType.LLM],
        configurate_methods=[],
    )


def _model(name: str, mode: str | None) -> ModelWithProviderEntity:
    """Build an OpenAI model; ``mode=None`` means its schema declares no mode."""
    model_properties: dict[ModelPropertyKey, object] = {}
    if mode is not None:
        model_properties[ModelPropertyKey.MODE] = mode
    return ModelWithProviderEntity(
        model=name,
        label=I18nObject(en_US=name),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties=model_properties,
        status=ModelStatus.ACTIVE,
        provider=SimpleModelProviderEntity(_provider(OPENAI)),
    )


def _patch_model_assembly(
    mocker: MockerFixture, *, models: Mapping[str, str | None], tenant_id: str = "tenant1"
) -> None:
    """Serve ``models`` (name to mode) as the OpenAI models of ``tenant_id``, through one assembly only."""
    provider_entities = [_provider(OPENAI), _provider(ANTHROPIC)]
    model_list = list(starmap(_model, models.items()))
    assembly = PluginModelAssembly(tenant_id=tenant_id)
    unused_assemblies = [assembly]
    configurations = ProviderConfigurations(tenant_id=tenant_id)

    def get_providers() -> list[ProviderEntity]:
        return provider_entities

    def get_configurations(tenant_id: str) -> ProviderConfigurations:
        assert tenant_id == assembly.tenant_id
        return configurations

    def get_models(
        self: ProviderConfigurations, *, provider: str, model_type: ModelType
    ) -> list[ModelWithProviderEntity]:
        assert self is configurations
        assert provider == OPENAI
        assert model_type == ModelType.LLM
        return model_list

    def create_assembly(*, tenant_id: str) -> PluginModelAssembly:
        assert tenant_id == assembly.tenant_id
        assert unused_assemblies, "provider discovery and model listing must share one assembly"
        return unused_assemblies.pop()

    mocker.patch.object(assembly.model_provider_factory, "get_providers", new=get_providers)
    mocker.patch.object(assembly.provider_manager, "get_configurations", new=get_configurations)
    mocker.patch.object(ProviderConfigurations, "get_models", new=get_models)
    mocker.patch(
        "core.app.app_config.easy_ui_based_app.model_config.manager.create_plugin_model_assembly",
        new=create_assembly,
    )


class TestConvert:
    @pytest.mark.parametrize(
        ("model_config", "expected"),
        [
            (
                {
                    "provider": OPENAI,
                    "name": "gpt-4",
                    "completion_params": {"temperature": 0.5, "stop": ["END"]},
                },
                {
                    "provider": OPENAI,
                    "model": "gpt-4",
                    "mode": None,
                    "parameters": {"temperature": 0.5},
                    "stop": ["END"],
                },
            ),
            (
                {
                    "provider": "openai",
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                    "completion_params": {"temperature": 0.3, "stop": ["END", "\n", "END"]},
                },
                {
                    "provider": "openai",
                    "model": "gpt-4o-mini",
                    "mode": "chat",
                    "parameters": {"temperature": 0.3},
                    "stop": ["END", "\n", "END"],
                },
            ),
            (
                {"provider": OPENAI, "name": "gpt-4", "completion_params": {"temperature": 0.9}},
                {"provider": OPENAI, "model": "gpt-4", "parameters": {"temperature": 0.9}, "stop": list[str]()},
            ),
            (
                {"provider": OPENAI, "name": "gpt-4", "mode": "completion"},
                {"provider": OPENAI, "model": "gpt-4", "mode": "completion"},
            ),
        ],
        ids=["mode-missing", "all-fields", "stop-missing", "params-missing"],
    )
    def test_convert_success(self, model_config: dict[str, object], expected: dict[str, object]) -> None:
        result = ModelConfigManager.convert(_app_model_config({"model": model_config}))

        assert result == ModelConfigEntity.model_validate(expected)

    def test_convert_missing_model(self) -> None:
        with pytest.raises(ValueError, match="^model is required$"):
            ModelConfigManager.convert(_app_model_config({}))


class TestValidateModelCompletionParams:
    @pytest.mark.parametrize("raw_params", ["null", '"string"', "123", "[]"])
    def test_invalid_type(self, raw_params: str) -> None:
        with pytest.raises(ValueError, match="^model.completion_params must be of object type$"):
            ModelConfigManager.validate_model_completion_params(json.loads(raw_params))

    def test_default_stop(self) -> None:
        result = ModelConfigManager.validate_model_completion_params({"temperature": 0.2})

        assert result == {"temperature": 0.2, "stop": []}

    def test_accepts_four_stop_sequences(self) -> None:
        result = ModelConfigManager.validate_model_completion_params({"stop": ["d", "a", "c", "a"]})

        assert result == {"stop": ["d", "a", "c", "a"]}

    @pytest.mark.parametrize(
        ("stop", "error"),
        [
            ("invalid", "stop in model.completion_params must be of list type"),
            ([1, 2, 3, 4, 5], "stop sequences must be less than 4"),
        ],
    )
    def test_invalid_stop(self, stop: list[int] | str, error: str) -> None:
        with pytest.raises(ValueError, match=f"^{error}$"):
            ModelConfigManager.validate_model_completion_params({"stop": stop})


class TestValidateAndSetDefaults:
    @pytest.mark.parametrize(
        ("tenant_id", "models", "model_config", "expected"),
        [
            (
                "tenant1",
                {"gpt-4": "chat"},
                {"provider": OPENAI, "name": "gpt-4", "completion_params": {"temperature": 0.5, "stop": ["END"]}},
                {
                    "provider": OPENAI,
                    "name": "gpt-4",
                    "mode": "chat",
                    "completion_params": {"temperature": 0.5, "stop": ["END"]},
                },
            ),
            (
                "tenant-1",
                {"gpt-3.5-turbo-instruct": "completion", "gpt-4o-mini": "chat", "davinci": "completion"},
                {"provider": "openai", "name": "gpt-4o-mini", "completion_params": {"stop": list[str]()}},
                {
                    "provider": OPENAI,
                    "name": "gpt-4o-mini",
                    "mode": "chat",
                    "completion_params": {"stop": list[str]()},
                },
            ),
            (
                "tenant1",
                {"gpt-4": None},
                {"provider": OPENAI, "name": "gpt-4", "completion_params": dict[str, object]()},
                {
                    "provider": OPENAI,
                    "name": "gpt-4",
                    "mode": "completion",
                    "completion_params": {"stop": list[str]()},
                },
            ),
        ],
        ids=["one-model", "short-provider-and-several-models", "model-without-mode"],
    )
    def test_success(
        self,
        mocker: MockerFixture,
        tenant_id: str,
        models: dict[str, str | None],
        model_config: dict[str, object],
        expected: dict[str, object],
    ) -> None:
        _patch_model_assembly(mocker, models=models, tenant_id=tenant_id)

        updated_config, keys = ModelConfigManager.validate_and_set_defaults(tenant_id, {"model": model_config})

        assert updated_config == {"model": expected}
        assert keys == ["model"]

    @pytest.mark.parametrize(
        ("config", "error"),
        [({}, "model is required"), ({"model": "invalid"}, "model must be of object type")],
    )
    def test_invalid_model_raises(self, config: dict[str, object], error: str) -> None:
        with pytest.raises(ValueError, match=f"^{error}$"):
            ModelConfigManager.validate_and_set_defaults("tenant1", config)

    @pytest.mark.parametrize(
        ("models", "model_config", "error"),
        [
            (
                {},
                {"name": "gpt-4", "completion_params": dict[str, object]()},
                f"model.provider is required and must be in ['{OPENAI}', '{ANTHROPIC}']",
            ),
            (
                {},
                {"provider": "invalid/provider", "name": "gpt-4", "completion_params": dict[str, object]()},
                f"model.provider is required and must be in ['{OPENAI}', '{ANTHROPIC}']",
            ),
            ({}, {"provider": OPENAI, "completion_params": dict[str, object]()}, "model.name is required"),
            (
                {},
                {"provider": OPENAI, "name": "gpt-4", "completion_params": dict[str, object]()},
                "model.name must be in the specified model list",
            ),
            (
                {"gpt-4": "chat"},
                {"provider": OPENAI, "name": "invalid", "completion_params": dict[str, object]()},
                "model.name must be in the specified model list",
            ),
            ({"gpt-4": "chat"}, {"provider": OPENAI, "name": "gpt-4"}, "model.completion_params is required"),
        ],
        ids=["provider-missing", "provider-unknown", "name-missing", "no-models", "name-unknown", "params-missing"],
    )
    def test_invalid_model_config_raises(
        self,
        mocker: MockerFixture,
        models: dict[str, str | None],
        model_config: dict[str, object],
        error: str,
    ) -> None:
        _patch_model_assembly(mocker, models=models)

        with pytest.raises(ValueError, match=f"^{re.escape(error)}$"):
            ModelConfigManager.validate_and_set_defaults("tenant1", {"model": model_config})
