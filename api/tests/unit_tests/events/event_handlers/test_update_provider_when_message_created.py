from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select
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
    sqlite_session: Session,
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
            session=sqlite_session,
        )

    mock_deduct.assert_called_once()
    assert mock_deduct.call_args.kwargs["credits_required"] == 3
    assert mock_deduct.call_args.kwargs["pool_type"] == ProviderQuotaType.TRIAL
    assert "Credit pool exhausted during message-created accounting" in caplog.text


def test_agent_app_gateway_accounting_skips_legacy_message_charge(sqlite_session: Session) -> None:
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
            session=sqlite_session,
        )

    mock_deduct.assert_not_called()
    mock_updates.assert_called_once()
    assert mock_updates.call_args.kwargs["session"] is sqlite_session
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


def test_execute_provider_updates_uses_shared_session_factory(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    cache_writes: list[tuple[str, datetime]] = []
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(
        update_provider_when_message_created,
        "_set_last_update_timestamp",
        lambda key, timestamp: cache_writes.append((key, timestamp)),
    )
    last_used = datetime(2026, 1, 2, 3, 4, 5)
    operation = update_provider_when_message_created._ProviderUpdateOperation(
        filters=update_provider_when_message_created._ProviderUpdateFilters(
            tenant_id=tenant_id, provider_name="openai"
        ),
        values=update_provider_when_message_created._ProviderUpdateValues(last_used=last_used),
    )

    update_provider_when_message_created._execute_provider_updates([operation])

    sqlite_session.expire_all()
    updated = sqlite_session.get(Provider, provider.id)
    assert updated is not None
    assert updated.last_used == last_used
    assert len(cache_writes) == 1
    assert cache_writes[0][0] == f"provider:last_used:{tenant_id}:openai"
    assert isinstance(cache_writes[0][1], datetime)


def test_execute_provider_updates_with_caller_session_rolls_back_with_caller(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(update_provider_when_message_created, "_set_last_update_timestamp", lambda _key, _ts: None)
    last_used = datetime(2026, 1, 2, 3, 4, 5)
    operation = update_provider_when_message_created._ProviderUpdateOperation(
        filters=update_provider_when_message_created._ProviderUpdateFilters(
            tenant_id=tenant_id, provider_name="openai"
        ),
        values=update_provider_when_message_created._ProviderUpdateValues(last_used=last_used),
    )

    update_provider_when_message_created._execute_provider_updates([operation], session=sqlite_session)
    sqlite_session.expire_all()
    staged = sqlite_session.get(Provider, provider.id)
    assert staged is not None
    assert staged.last_used == last_used

    sqlite_session.rollback()
    sqlite_session.expire_all()
    rolled_back = sqlite_session.get(Provider, provider.id)
    assert rolled_back is not None
    assert rolled_back.last_used is None


def test_execute_provider_updates_defers_cache_write_until_commit(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    cache: dict[str, datetime] = {}
    cache_writes: list[tuple[str, datetime]] = []

    def read_cache(key: str) -> datetime | None:
        return cache.get(key)

    def write_cache(key: str, timestamp: datetime) -> None:
        cache[key] = timestamp
        cache_writes.append((key, timestamp))

    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", read_cache)
    monkeypatch.setattr(update_provider_when_message_created, "_set_last_update_timestamp", write_cache)
    cache_key = f"provider:last_used:{tenant_id}:openai"

    def operation(timestamp: datetime) -> update_provider_when_message_created._ProviderUpdateOperation:
        return update_provider_when_message_created._ProviderUpdateOperation(
            filters=update_provider_when_message_created._ProviderUpdateFilters(
                tenant_id=tenant_id, provider_name="openai"
            ),
            values=update_provider_when_message_created._ProviderUpdateValues(last_used=timestamp),
        )

    rolled_back_ts = datetime(2026, 1, 2, 3, 4, 5)
    update_provider_when_message_created._execute_provider_updates([operation(rolled_back_ts)], session=sqlite_session)
    assert cache_writes == []

    sqlite_session.rollback()
    assert cache_writes == []
    assert cache == {}

    committed_ts = datetime(2026, 1, 2, 4, 5, 6)
    update_provider_when_message_created._execute_provider_updates([operation(committed_ts)], session=sqlite_session)
    assert cache_writes == []

    sqlite_session.commit()
    assert len(cache_writes) == 1
    assert cache_writes[0][0] == cache_key
    assert cache[cache_key] == cache_writes[0][1]
    sqlite_session.expire_all()
    updated = sqlite_session.get(Provider, provider.id)
    assert updated is not None
    assert updated.last_used == committed_ts


def test_handle_forwards_caller_session_to_provider_updates(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=_model_config(
            SystemConfiguration(enabled=False, current_quota_type=ProviderQuotaType.FREE, quota_configurations=[])
        ),
    )
    captured: list[Session | None] = []

    def capture(_updates: object, *, session: Session | None = None) -> None:
        captured.append(session)

    monkeypatch.setattr(update_provider_when_message_created, "_execute_provider_updates", capture)
    message = Message(message_tokens=2, answer_tokens=1)
    message.id = "message-1"

    update_provider_when_message_created.handle(
        sender=message,
        application_generate_entity=application_generate_entity,
        session=sqlite_session,
    )

    assert captured == [sqlite_session]


def test_handle_requires_session_or_session_maker() -> None:
    tenant_id = str(uuid4())
    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=_model_config(
            SystemConfiguration(enabled=False, current_quota_type=ProviderQuotaType.FREE, quota_configurations=[])
        ),
    )
    message = Message(message_tokens=2, answer_tokens=1)
    message.id = "message-1"

    with pytest.raises(ValueError, match="requires a session or session_maker"):
        update_provider_when_message_created.handle(
            sender=message,
            application_generate_entity=application_generate_entity,
        )


def test_handle_session_maker_commits_provider_update(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(
            Provider(
                tenant_id=tenant_id,
                provider_name="openai",
                provider_type=ProviderType.CUSTOM,
                is_valid=True,
            )
        )
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(update_provider_when_message_created, "_set_last_update_timestamp", lambda _key, _ts: None)
    application_generate_entity = ChatAppGenerateEntity(
        task_id="task-1",
        inputs={},
        files=[],
        user_id="user-1",
        stream=False,
        invoke_from=InvokeFrom.DEBUGGER,
        app_config=_app_config(tenant_id, AppMode.CHAT),
        model_conf=_model_config(
            SystemConfiguration(enabled=False, current_quota_type=ProviderQuotaType.FREE, quota_configurations=[])
        ),
    )
    message = Message(message_tokens=2, answer_tokens=1)
    message.id = "message-1"

    update_provider_when_message_created.handle(
        sender=message,
        application_generate_entity=application_generate_entity,
        session_maker=sqlite_session_factory,
    )

    with sqlite_session_factory() as verify_session:
        updated = verify_session.scalar(
            select(Provider).where(Provider.tenant_id == tenant_id, Provider.provider_name == "openai")
        )
    assert updated is not None
    assert updated.last_used is not None


def test_execute_provider_updates_writes_cache_after_each_reused_session_commit(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    cache_writes: list[tuple[str, datetime]] = []
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(
        update_provider_when_message_created,
        "_set_last_update_timestamp",
        lambda key, timestamp: cache_writes.append((key, timestamp)),
    )

    def operation(timestamp: datetime) -> update_provider_when_message_created._ProviderUpdateOperation:
        return update_provider_when_message_created._ProviderUpdateOperation(
            filters=update_provider_when_message_created._ProviderUpdateFilters(
                tenant_id=tenant_id, provider_name="openai"
            ),
            values=update_provider_when_message_created._ProviderUpdateValues(last_used=timestamp),
        )

    first_timestamp = datetime(2026, 1, 2, 3, 4, 5)
    update_provider_when_message_created._execute_provider_updates([operation(first_timestamp)], session=sqlite_session)
    sqlite_session.commit()
    assert len(cache_writes) == 1

    second_timestamp = datetime(2026, 1, 2, 4, 5, 6)
    update_provider_when_message_created._execute_provider_updates(
        [operation(second_timestamp)], session=sqlite_session
    )
    sqlite_session.commit()
    assert len(cache_writes) == 2
    sqlite_session.expire_all()
    updated = sqlite_session.get(Provider, provider.id)
    assert updated is not None
    assert updated.last_used == second_timestamp


def test_execute_provider_updates_defers_cache_write_past_savepoints(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    cache_writes: list[tuple[str, datetime]] = []
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(
        update_provider_when_message_created,
        "_set_last_update_timestamp",
        lambda key, timestamp: cache_writes.append((key, timestamp)),
    )

    def operation(timestamp: datetime) -> update_provider_when_message_created._ProviderUpdateOperation:
        return update_provider_when_message_created._ProviderUpdateOperation(
            filters=update_provider_when_message_created._ProviderUpdateFilters(
                tenant_id=tenant_id, provider_name="openai"
            ),
            values=update_provider_when_message_created._ProviderUpdateValues(last_used=timestamp),
        )

    rolled_back_timestamp = datetime(2026, 1, 2, 3, 4, 5)
    root_transaction = sqlite_session.begin()
    savepoint = sqlite_session.begin_nested()
    update_provider_when_message_created._execute_provider_updates(
        [operation(rolled_back_timestamp)], session=sqlite_session
    )
    savepoint.commit()
    assert cache_writes == []
    root_transaction.rollback()
    assert cache_writes == []

    committed_timestamp = datetime(2026, 1, 2, 4, 5, 6)
    root_transaction = sqlite_session.begin()
    savepoint = sqlite_session.begin_nested()
    update_provider_when_message_created._execute_provider_updates(
        [operation(committed_timestamp)], session=sqlite_session
    )
    savepoint.commit()
    assert cache_writes == []
    root_transaction.commit()
    assert len(cache_writes) == 1
    sqlite_session.expire_all()
    committed = sqlite_session.get(Provider, provider.id)
    assert committed is not None
    assert committed.last_used == committed_timestamp


def test_execute_provider_updates_discards_cache_write_when_savepoint_closes(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant_id = str(uuid4())
    provider = Provider(
        tenant_id=tenant_id,
        provider_name="openai",
        provider_type=ProviderType.CUSTOM,
        is_valid=True,
    )
    sqlite_session.add(provider)
    sqlite_session.commit()
    cache_writes: list[tuple[str, datetime]] = []
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(
        update_provider_when_message_created,
        "_set_last_update_timestamp",
        lambda key, timestamp: cache_writes.append((key, timestamp)),
    )

    def operation(timestamp: datetime) -> update_provider_when_message_created._ProviderUpdateOperation:
        return update_provider_when_message_created._ProviderUpdateOperation(
            filters=update_provider_when_message_created._ProviderUpdateFilters(
                tenant_id=tenant_id, provider_name="openai"
            ),
            values=update_provider_when_message_created._ProviderUpdateValues(last_used=timestamp),
        )

    outer_timestamp = datetime(2026, 1, 2, 3, 4, 5)
    inner_timestamp = datetime(2026, 1, 2, 4, 5, 6)
    root_transaction = sqlite_session.begin()
    update_provider_when_message_created._execute_provider_updates([operation(outer_timestamp)], session=sqlite_session)
    savepoint = sqlite_session.begin_nested()
    update_provider_when_message_created._execute_provider_updates([operation(inner_timestamp)], session=sqlite_session)
    savepoint.close()
    assert cache_writes == []
    root_transaction.commit()
    assert len(cache_writes) == 1
    sqlite_session.expire_all()
    updated = sqlite_session.get(Provider, provider.id)
    assert updated is not None
    assert updated.last_used == outer_timestamp
