from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.app.app_config.entities import (
    EasyUIBasedAppConfig,
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.entities.app_invoke_entities import (
    AgentAppGenerateEntity,
    ChatAppGenerateEntity,
    InvokeFrom,
    ModelConfigWithCredentialsEntity,
)
from core.entities.provider_entities import QuotaConfiguration, QuotaUnit, SystemConfiguration
from enums.provider import ProviderQuotaType
from events.event_handlers import update_provider_when_message_created
from models import AppMode, Message
from models.provider import Provider, ProviderType
from models.provider_ids import ModelProviderID
from tests.helpers.unit.core.model_fixtures import make_model_config


def _model_config(system_configuration: SystemConfiguration) -> ModelConfigWithCredentialsEntity:
    """Given a valid quota config, return a complete hosted model config without I/O."""
    config = make_model_config(provider="openai", model="gpt-4o", mode="chat")
    config.provider_model_bundle.configuration.using_provider_type = ProviderType.SYSTEM
    config.provider_model_bundle.configuration.system_configuration = system_configuration
    return config


def _app_config(tenant_id: str, app_mode: AppMode) -> EasyUIBasedAppConfig:
    """Given tenant and app mode, return a complete local app config without I/O."""
    return EasyUIBasedAppConfig(
        tenant_id=tenant_id,
        app_id="app-1",
        app_mode=app_mode,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.ARGS,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="openai", model="gpt-4o"),
        prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
    )


def test_message_created_trial_credit_accounting_does_not_raise_when_balance_is_insufficient(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given a complete trial invocation and limited balance, cap the debit at the remaining balance."""
    tenant_id = str(uuid4())
    system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.TRIAL,
        quota_configurations=[
            QuotaConfiguration(
                quota_used=0,
                is_valid=True,
                quota_type=ProviderQuotaType.TRIAL,
                quota_unit=QuotaUnit.TOKENS,
                quota_limit=10,
            )
        ],
    )
    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=_model_config(system_configuration),
    )
    message = Message(message_tokens=2, answer_tokens=1)
    message.id = "message-1"

    with (
        patch(
            "services.credit_pool_service.CreditPoolService.deduct_credits_capped",
            return_value=1,
        ) as mock_deduct,
        patch.object(update_provider_when_message_created, "_execute_provider_updates"),
    ):
        update_provider_when_message_created.handle(
            sender=message,
            application_generate_entity=application_generate_entity,
        )

    mock_deduct.assert_called_once()
    assert mock_deduct.call_args.kwargs["credits_required"] == 3
    assert mock_deduct.call_args.kwargs["pool_type"] == ProviderQuotaType.TRIAL
    assert "Credit pool exhausted during message-created accounting" in caplog.text


def test_agent_app_gateway_accounting_skips_legacy_message_charge() -> None:
    """Given an Agent invocation charged by its gateway, skip the legacy message debit."""
    tenant_id = str(uuid4())
    system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.TRIAL,
        quota_configurations=[
            QuotaConfiguration(
                quota_used=0,
                is_valid=True,
                quota_type=ProviderQuotaType.TRIAL,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=10,
            )
        ],
    )
    application_generate_entity = AgentAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        agent_id="agent-1",
        agent_config_snapshot_id="snapshot-1",
        app_config=_app_config(tenant_id, AppMode.AGENT),
        model_conf=_model_config(system_configuration),
        agent_llm_gateway_enabled=True,
    )

    with (
        patch.object(update_provider_when_message_created, "_deduct_credit_pool_quota_capped") as mock_deduct,
        patch.object(update_provider_when_message_created, "_execute_provider_updates") as mock_updates,
    ):
        update_provider_when_message_created.handle(
            sender=Message(message_tokens=2, answer_tokens=1),
            application_generate_entity=application_generate_entity,
        )

    mock_deduct.assert_not_called()
    mock_updates.assert_called_once()
    assert len(mock_updates.call_args.args[0]) == 1
    assert mock_updates.call_args.args[0][0].description == "basic_last_used_update"


def test_capped_credit_pool_accounting_skips_exhaustion_warning_when_full_amount_is_deducted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with patch(
        "services.credit_pool_service.CreditPoolService.deduct_credits_capped",
        return_value=3,
    ) as mock_deduct:
        update_provider_when_message_created._deduct_credit_pool_quota_capped(
            tenant_id="tenant-id",
            credits_required=3,
            pool_type="trial",
        )

    mock_deduct.assert_called_once_with(
        tenant_id="tenant-id",
        credits_required=3,
        pool_type="trial",
        request_id=None,
        metadata=None,
    )
    assert "Credit pool exhausted during message-created accounting" not in caplog.text


def test_handle_updates_provider_last_used_and_free_quota_via_configured_session_factory(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Given a configured global session_factory, handle commits last_used and FREE quota updates."""
    tenant_id = str(uuid4())
    system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.FREE,
        quota_configurations=[
            QuotaConfiguration(
                quota_used=10,
                is_valid=True,
                quota_type=ProviderQuotaType.FREE,
                quota_unit=QuotaUnit.TOKENS,
                quota_limit=100,
            )
        ],
    )
    model_conf = _model_config(system_configuration)
    provider_name = ModelProviderID(model_conf.provider).provider_name
    with sqlite_session_factory() as session, session.begin():
        provider = Provider(
            tenant_id=tenant_id,
            provider_name=provider_name,
            provider_type=ProviderType.SYSTEM,
            is_valid=True,
            quota_type=ProviderQuotaType.FREE,
            quota_limit=100,
            quota_used=10,
        )
        session.add(provider)
        session.flush()
        provider_id = provider.id

    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-free-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=model_conf,
    )
    message = Message(message_tokens=4, answer_tokens=6)
    message.id = "message-free-1"

    update_provider_when_message_created.handle(
        sender=message,
        application_generate_entity=application_generate_entity,
    )

    with sqlite_session_factory() as session:
        updated = session.get(Provider, provider_id)
        assert updated is not None
        assert updated.last_used is not None
        assert updated.quota_used == 20


def test_handle_uses_injected_session_maker_over_global_session_factory(
    sqlite_session_factory: sessionmaker[Session],
    unbound_session_factory: sessionmaker[Session],
) -> None:
    """Given an explicit session_maker, handle uses it instead of the global session_factory."""
    assert unbound_session_factory is not sqlite_session_factory
    tenant_id = str(uuid4())
    model_conf = make_model_config(provider="openai", model="gpt-4o", mode="chat")
    model_conf.provider_model_bundle.configuration.using_provider_type = ProviderType.CUSTOM
    with sqlite_session_factory() as session, session.begin():
        provider = Provider(
            tenant_id=tenant_id,
            provider_name=model_conf.provider,
            provider_type=ProviderType.CUSTOM,
            is_valid=True,
        )
        session.add(provider)
        session.flush()
        provider_id = provider.id

    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-custom-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=model_conf,
    )
    message = Message(message_tokens=2, answer_tokens=3)
    message.id = "message-custom-1"

    update_provider_when_message_created.handle(
        sender=message,
        application_generate_entity=application_generate_entity,
        session_maker=sqlite_session_factory,
    )

    with sqlite_session_factory() as session:
        updated = session.get(Provider, provider_id)
        assert updated is not None
        assert updated.last_used is not None


def test_handle_skips_free_quota_deduction_and_warns_when_quota_limit_reached(
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given an exhausted FREE quota row, keep quota_used unchanged and log a warning."""
    tenant_id = str(uuid4())
    system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.FREE,
        quota_configurations=[
            QuotaConfiguration(
                quota_used=10,
                is_valid=True,
                quota_type=ProviderQuotaType.FREE,
                quota_unit=QuotaUnit.TOKENS,
                quota_limit=10,
            )
        ],
    )
    model_conf = _model_config(system_configuration)
    provider_name = ModelProviderID(model_conf.provider).provider_name
    with sqlite_session_factory() as session, session.begin():
        provider = Provider(
            tenant_id=tenant_id,
            provider_name=provider_name,
            provider_type=ProviderType.SYSTEM,
            is_valid=True,
            quota_type=ProviderQuotaType.FREE,
            quota_limit=10,
            quota_used=10,
        )
        session.add(provider)
        session.flush()
        provider_id = provider.id

    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-free-exhausted",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=model_conf,
    )
    message = Message(message_tokens=3, answer_tokens=2)
    message.id = "message-free-exhausted"

    update_provider_when_message_created.handle(
        sender=message,
        application_generate_entity=application_generate_entity,
    )

    with sqlite_session_factory() as session:
        updated = session.get(Provider, provider_id)
        assert updated is not None
        assert updated.quota_used == 10
        assert updated.last_used is not None
    assert "No Provider rows updated for quota deduction" in caplog.text


def test_execute_provider_updates_skips_session_when_updates_empty(
    unbound_session_factory: sessionmaker[Session],
) -> None:
    """Given no update operations, _execute_provider_updates returns without opening a session."""
    update_provider_when_message_created._execute_provider_updates(
        [],
        session_maker=unbound_session_factory,
    )
