from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import Session, selectinload

from graphon.model_runtime.entities.model_entities import ModelType
from models.provider import (
    LoadBalancingModelConfig,
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderModelSetting,
    ProviderQuotaType,
    ProviderType,
)


class TestProviderTypeEnum:
    """Test suite for ProviderType enum validation."""

    def test_provider_type_value_of_system(self) -> None:
        """Test ProviderType.value_of returns SYSTEM for 'system' string."""
        # Act
        result = ProviderType.value_of("system")

        # Assert
        assert result == ProviderType.SYSTEM

    def test_provider_type_value_of_invalid_raises_error(self) -> None:
        """Test ProviderType.value_of raises ValueError for invalid value."""
        # Act & Assert
        with pytest.raises(ValueError, match="No matching enum found"):
            ProviderType.value_of("invalid_type")


class TestProviderQuotaTypeEnum:
    """Test suite for ProviderQuotaType enum validation."""

    def test_provider_quota_type_value_of_paid(self) -> None:
        """Test ProviderQuotaType.value_of returns PAID for 'paid' string."""
        # Act
        result = ProviderQuotaType.value_of("paid")

        # Assert
        assert result == ProviderQuotaType.PAID

    def test_provider_quota_type_value_of_free(self) -> None:
        """Test ProviderQuotaType.value_of returns FREE for 'free' string."""
        # Act
        result = ProviderQuotaType.value_of("free")

        # Assert
        assert result == ProviderQuotaType.FREE

    def test_provider_quota_type_value_of_trial(self) -> None:
        """Test ProviderQuotaType.value_of returns TRIAL for 'trial' string."""
        # Act
        result = ProviderQuotaType.value_of("trial")

        # Assert
        assert result == ProviderQuotaType.TRIAL

    def test_provider_quota_type_value_of_invalid_raises_error(self) -> None:
        """Test ProviderQuotaType.value_of raises ValueError for invalid value."""
        # Act & Assert
        with pytest.raises(ValueError, match="No matching enum found"):
            ProviderQuotaType.value_of("invalid_quota")


class TestProviderModel:
    """Test suite for Provider model validation and operations."""

    def test_provider_default_values(self) -> None:
        """Test provider default values are set correctly."""
        # Arrange & Act
        provider = Provider(
            tenant_id=str(uuid4()),
            provider_name="test_provider",
        )

        # Assert
        assert provider.provider_type == ProviderType.CUSTOM
        assert provider.is_valid is False
        assert provider.quota_type is None
        assert provider.quota_limit is None
        assert provider.quota_used == 0
        assert provider.credential_id is None

    def test_provider_token_is_set_false_when_no_credential(self) -> None:
        """Test token_is_set returns False when no credential."""
        # Arrange
        provider = Provider(
            tenant_id=str(uuid4()),
            provider_name="openai",
        )

        # Act & Assert
        assert provider.token_is_set is False

    def test_provider_credential_is_loaded_through_callers_session(self, sqlite_session: Session) -> None:
        """Test credential accessors read the row loaded by the caller's query after the session closes."""
        # Arrange
        credential = ProviderCredential(
            tenant_id=str(uuid4()),
            provider_name="openai",
            credential_name="primary",
            encrypted_config='{"api_key": "secret"}',
        )
        sqlite_session.add(credential)
        sqlite_session.flush()
        provider = Provider(tenant_id=credential.tenant_id, provider_name="openai", credential_id=credential.id)
        sqlite_session.add(provider)
        sqlite_session.commit()
        sqlite_session.expunge_all()

        # Act
        loaded = sqlite_session.scalars(
            select(Provider).where(Provider.id == provider.id).options(selectinload(Provider.credential))
        ).one()
        sqlite_session.close()

        # Assert
        assert loaded.credential_name == "primary"
        assert loaded.encrypted_config == '{"api_key": "secret"}'
        assert loaded.token_is_set is True

    def test_provider_credential_missing_row_reads_as_unset(self, sqlite_session: Session) -> None:
        """Test a credential row deleted before loading reads as unset."""
        # Arrange
        provider = Provider(tenant_id=str(uuid4()), provider_name="openai", credential_id=str(uuid4()))
        sqlite_session.add(provider)
        sqlite_session.commit()
        sqlite_session.expunge_all()

        # Act
        loaded = sqlite_session.scalars(
            select(Provider).where(Provider.id == provider.id).options(selectinload(Provider.credential))
        ).one()

        # Assert
        assert loaded.credential is None
        assert loaded.token_is_set is False

    def test_committed_provider_without_credential_reads_as_unset(self, sqlite_session: Session) -> None:
        """Test a committed record without credential_id needs no credential load."""
        # Arrange
        provider = Provider(tenant_id=str(uuid4()), provider_name="openai", provider_type=ProviderType.SYSTEM)
        sqlite_session.add(provider)

        # Act
        sqlite_session.commit()

        # Assert
        assert provider.credential_name is None
        assert provider.encrypted_config is None

    def test_provider_credential_is_not_loaded_implicitly(self, sqlite_session: Session) -> None:
        """Test reading a credential the query did not load fails instead of opening a query."""
        # Arrange
        provider = Provider(tenant_id=str(uuid4()), provider_name="openai", credential_id=str(uuid4()))
        sqlite_session.add(provider)
        sqlite_session.commit()
        sqlite_session.expunge_all()
        loaded = sqlite_session.scalars(select(Provider).where(Provider.id == provider.id)).one()

        # Act & Assert
        with pytest.raises(InvalidRequestError, match="lazy='raise'"):
            _ = loaded.token_is_set

    def test_provider_is_enabled_false_when_not_valid(self) -> None:
        """Test is_enabled returns False when provider is not valid."""
        # Arrange
        provider = Provider(
            tenant_id=str(uuid4()),
            provider_name="openai",
            is_valid=False,
        )

        # Act & Assert
        assert provider.is_enabled is False

    def test_provider_is_enabled_true_for_valid_system_provider(self) -> None:
        """Test is_enabled returns True for valid system provider."""
        # Arrange
        provider = Provider(
            tenant_id=str(uuid4()),
            provider_name="openai",
            provider_type=ProviderType.SYSTEM,
            is_valid=True,
        )

        # Act & Assert
        assert provider.is_enabled is True


class TestProviderModelEntity:
    """Test suite for ProviderModel entity validation."""

    def test_provider_model_default_values(self) -> None:
        """Test provider model default values."""
        # Arrange & Act
        provider_model = ProviderModel(
            tenant_id=str(uuid4()),
            provider_name="openai",
            model_name="gpt-3.5-turbo",
            model_type=ModelType.LLM,
        )

        # Assert
        assert provider_model.is_valid is False
        assert provider_model.credential_id is None


class TestProviderModelSetting:
    """Test suite for ProviderModelSetting load balancing configuration."""

    def test_provider_model_setting_creation(self) -> None:
        """Test creating a provider model setting."""
        # Arrange
        tenant_id = str(uuid4())

        # Act
        setting = ProviderModelSetting(
            tenant_id=tenant_id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
        )

        # Assert
        assert setting.tenant_id == tenant_id
        assert setting.provider_name == "openai"
        assert setting.model_name == "gpt-4"
        assert setting.model_type == "llm"
        assert setting.enabled is True
        assert setting.load_balancing_enabled is False


class TestLoadBalancingModelConfig:
    """Test suite for LoadBalancingModelConfig management."""

    def test_load_balancing_config_creation(self) -> None:
        """Test creating a load balancing model config."""
        # Arrange
        tenant_id = str(uuid4())

        # Act
        config = LoadBalancingModelConfig(
            tenant_id=tenant_id,
            provider_name="openai",
            model_name="gpt-4",
            model_type=ModelType.LLM,
            name="Primary API Key",
        )

        # Assert
        assert config.tenant_id == tenant_id
        assert config.provider_name == "openai"
        assert config.model_name == "gpt-4"
        assert config.model_type == "llm"
        assert config.name == "Primary API Key"
        assert config.enabled is True
