import pytest
from pydantic import ValidationError
from pytest_mock import MockerFixture

from core.app.app_config.common.sensitive_word_avoidance.manager import (
    SensitiveWordAvoidanceConfigManager,
)
from core.app.app_config.entities import SensitiveWordAvoidanceEntity


class TestSensitiveWordAvoidanceConfigManagerConvert:
    """Tests for convert classmethod"""

    @pytest.mark.parametrize(
        "config",
        [
            {},
            {"sensitive_word_avoidance": None},
            {"sensitive_word_avoidance": {}},
            {"sensitive_word_avoidance": {"enabled": False}},
        ],
    )
    def test_convert_returns_none_when_disabled_or_missing(self, config: dict[str, object]) -> None:
        # Act
        result = SensitiveWordAvoidanceConfigManager.convert(config)

        # Assert
        assert result is None

    @pytest.mark.parametrize(
        ("avoidance", "expected_config"),
        [
            ({"enabled": True, "type": "keywords", "config": {"key": "value"}}, {"key": "value"}),
            ({"enabled": True, "type": "keywords"}, {}),
        ],
        ids=["with-config", "config-missing"],
    )
    def test_convert_returns_entity_when_enabled(
        self, avoidance: dict[str, object], expected_config: dict[str, object]
    ) -> None:
        result = SensitiveWordAvoidanceConfigManager.convert({"sensitive_word_avoidance": avoidance})

        assert result == SensitiveWordAvoidanceEntity(type="keywords", config=expected_config)

    def test_convert_enabled_without_type_raises(self) -> None:
        config = {"sensitive_word_avoidance": {"enabled": True}}

        with pytest.raises(ValidationError) as exc_info:
            SensitiveWordAvoidanceConfigManager.convert(config)

        assert exc_info.value.errors()[0]["loc"] == ("type",)
        assert exc_info.value.errors()[0]["type"] == "string_type"


class TestSensitiveWordAvoidanceConfigManagerValidateAndSetDefaults:
    """Tests for validate_and_set_defaults classmethod"""

    def test_validate_raises_when_not_dict(self) -> None:
        config = {"sensitive_word_avoidance": "invalid"}

        with pytest.raises(ValueError, match="^sensitive_word_avoidance must be of dict type$"):
            SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(tenant_id="tenant1", config=config)

    @pytest.mark.parametrize(
        "config",
        [
            {},
            {"sensitive_word_avoidance": {"enabled": False}},
            {"sensitive_word_avoidance": {"enabled": None}},
            {"sensitive_word_avoidance": {}},
            {"sensitive_word_avoidance": {"enabled": False, "type": "keywords", "config": {"k": "v"}}},
            {"sensitive_word_avoidance": {"enabled": None, "type": "", "config": {}}},
            {"sensitive_word_avoidance": {"enabled": None, "type": "keywords", "config": {"k": "v"}}},
        ],
        ids=[
            "missing",
            "false",
            "none",
            "empty",
            "disabled-with-old-settings",
            "none-with-empty-settings",
            "none-with-old-settings",
        ],
    )
    def test_validate_disables_when_enabled_false_or_missing(self, config: dict[str, object]) -> None:
        result_config, fields = SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(
            tenant_id="tenant1", config=config
        )

        assert result_config == {"sensitive_word_avoidance": {"enabled": False}}
        assert fields == ["sensitive_word_avoidance"]

    @pytest.mark.parametrize(
        "enabled",
        ["yes", 1],
        ids=["truthy-string", "truthy-int"],
    )
    def test_validate_raises_when_enabled_is_truthy_non_bool(self, enabled: object) -> None:
        config: dict[str, object] = {"sensitive_word_avoidance": {"enabled": enabled}}

        with pytest.raises(ValidationError):
            SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(tenant_id="tenant1", config=config)

    @pytest.mark.parametrize(
        "avoidance",
        [
            {"enabled": 0, "type": "keywords", "config": {"k": "v"}},
            {"enabled": "", "type": "keywords", "config": {"k": "v"}},
            {"enabled": [], "type": "keywords", "config": {"k": "v"}},
            {"enabled": ""},
            {"enabled": []},
        ],
        ids=[
            "falsy-int-with-settings",
            "empty-string-with-settings",
            "empty-list-with-settings",
            "empty-string",
            "empty-list",
        ],
    )
    def test_validate_raises_when_enabled_is_falsy_non_bool(self, avoidance: dict[str, object]) -> None:
        config: dict[str, object] = {"sensitive_word_avoidance": avoidance}

        with pytest.raises(ValidationError):
            SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(tenant_id="tenant1", config=config)

    @pytest.mark.parametrize(
        ("settings", "error"),
        [
            ({}, "discriminator 'type'"),
            ({"type": 123}, "does not match any of the expected tags"),
            ({"type": "mock_type"}, "does not match any of the expected tags"),
            ({"type": "keywords", "config": "invalid"}, "valid dictionary"),
        ],
        ids=["type-missing", "type-not-string", "type-unknown", "config-not-dict"],
    )
    def test_validate_raises_when_enabled_settings_invalid(self, settings: dict[str, object], error: str) -> None:
        config: dict[str, object] = {"sensitive_word_avoidance": {"enabled": True, **settings}}

        with pytest.raises(ValidationError, match=error):
            SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(tenant_id="tenant1", config=config)

    def test_validate_calls_moderation_factory(self, mocker: MockerFixture) -> None:
        # Arrange
        mock_validate = mocker.patch(
            "core.app.app_config.common.sensitive_word_avoidance.manager.ModerationFactory.validate_config"
        )

        config = {
            "sensitive_word_avoidance": {
                "enabled": True,
                "type": "keywords",
                "config": {"k": "v"},
            }
        }

        # Act
        result_config, fields = SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(
            tenant_id="tenant1", config=config
        )

        # Assert
        mock_validate.assert_called_once_with(name="keywords", tenant_id="tenant1", config={"k": "v"})
        assert result_config == {
            "sensitive_word_avoidance": {"enabled": True, "type": "keywords", "config": {"k": "v"}}
        }
        assert fields == ["sensitive_word_avoidance"]

    def test_validate_sets_empty_dict_when_config_none(self, mocker: MockerFixture) -> None:
        # Arrange
        mock_validate = mocker.patch(
            "core.app.app_config.common.sensitive_word_avoidance.manager.ModerationFactory.validate_config"
        )

        config = {
            "sensitive_word_avoidance": {
                "enabled": True,
                "type": "keywords",
                "config": None,
            }
        }

        # Act
        SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(tenant_id="tenant1", config=config)

        # Assert
        mock_validate.assert_called_once_with(name="keywords", tenant_id="tenant1", config={})

    def test_validate_only_structure_validate_skips_factory(self, mocker: MockerFixture) -> None:
        # Arrange
        mock_validate = mocker.patch(
            "core.app.app_config.common.sensitive_word_avoidance.manager.ModerationFactory.validate_config"
        )

        config = {
            "sensitive_word_avoidance": {
                "enabled": True,
                "type": "keywords",
                "config": {"k": "v"},
            }
        }

        # Act
        SensitiveWordAvoidanceConfigManager.validate_and_set_defaults(
            tenant_id="tenant1", config=config, only_structure_validate=True
        )

        # Assert
        mock_validate.assert_not_called()
