import logging
import time as time_module
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypedDict, cast
from weakref import ReferenceType, ref

from pydantic import BaseModel
from sqlalchemy import event, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from configs import dify_config
from core.app.entities.app_invoke_entities import (
    AgentAppGenerateEntity,
    AgentChatAppGenerateEntity,
    ChatAppGenerateEntity,
    get_credit_usage_app_type,
    get_credit_usage_created_by,
)
from core.db.session_factory import session_factory
from core.entities.provider_entities import QuotaUnit, SystemConfiguration
from enums.provider import ProviderQuotaType
from events.message_event import message_was_created
from extensions.ext_redis import redis_client, redis_fallback
from graphon.model_runtime.entities.model_entities import ModelType
from libs import datetime_utils
from models.model import Message
from models.provider import Provider, ProviderType
from models.provider_ids import ModelProviderID

logger = logging.getLogger(__name__)

# Redis cache key prefix for provider last used timestamps
_PROVIDER_LAST_USED_CACHE_PREFIX = "provider:last_used"
# Default TTL for cache entries (10 minutes)
_CACHE_TTL_SECONDS = 600
LAST_USED_UPDATE_WINDOW_SECONDS = 60 * 5
_PENDING_CACHE_WRITES_SESSION_INFO_KEY = "provider_last_used_pending_cache_writes"


def _get_provider_cache_key(tenant_id: str, provider_name: str) -> str:
    """Generate Redis cache key for provider last used timestamp."""
    return f"{_PROVIDER_LAST_USED_CACHE_PREFIX}:{tenant_id}:{provider_name}"


@redis_fallback(default_return=None)
def _get_last_update_timestamp(cache_key: str) -> datetime | None:
    """Get last update timestamp from Redis cache."""
    timestamp_str = redis_client.get(cache_key)
    if timestamp_str:
        return datetime.fromtimestamp(float(timestamp_str.decode("utf-8")))
    return None


@redis_fallback()
def _set_last_update_timestamp(cache_key: str, timestamp: datetime):
    """Set last update timestamp in Redis cache with TTL."""
    redis_client.setex(cache_key, _CACHE_TTL_SECONDS, str(timestamp.timestamp()))


@dataclass(slots=True)
class _PendingProviderCacheWrite:
    cache_key: str
    timestamp: datetime
    transaction: ReferenceType[SessionTransaction] | None


@dataclass(slots=True)
class _ProviderCacheWriteState:
    pending: list[_PendingProviderCacheWrite] = field(default_factory=list)


def _provider_cache_write_state(session: Session) -> _ProviderCacheWriteState:
    state = session.info.get(_PENDING_CACHE_WRITES_SESSION_INFO_KEY)
    if isinstance(state, _ProviderCacheWriteState):
        return state
    state = _ProviderCacheWriteState()
    session.info[_PENDING_CACHE_WRITES_SESSION_INFO_KEY] = state
    event.listen(session, "after_commit", _flush_pending_provider_cache_writes)
    event.listen(session, "after_rollback", _discard_pending_provider_cache_writes)
    event.listen(session, "after_transaction_end", _discard_uncommitted_provider_cache_writes)
    return state


def _has_pending_provider_cache_writes(session: Session) -> _ProviderCacheWriteState | None:
    state = session.info.get(_PENDING_CACHE_WRITES_SESSION_INFO_KEY)
    return state if isinstance(state, _ProviderCacheWriteState) else None


def _dereference_transaction(
    transaction_reference: ReferenceType[SessionTransaction] | None,
) -> SessionTransaction | None:
    return transaction_reference() if transaction_reference is not None else None


def _transaction_in_scope(transaction: SessionTransaction | None, scope: SessionTransaction) -> bool:
    current = transaction
    while current is not None:
        if current is scope:
            return True
        current = current.parent
    return False


def _flush_pending_provider_cache_writes(session: Session) -> None:
    state = _has_pending_provider_cache_writes(session)
    if state is None or not state.pending:
        return
    nested_transaction = session.get_nested_transaction()
    if nested_transaction is not None:
        parent = nested_transaction.parent
        parent_reference = ref(parent) if parent is not None else None
        for pending_write in state.pending:
            if _transaction_in_scope(_dereference_transaction(pending_write.transaction), nested_transaction):
                pending_write.transaction = parent_reference
        return
    pending_writes = state.pending
    state.pending = []
    for pending_write in pending_writes:
        _set_last_update_timestamp(pending_write.cache_key, pending_write.timestamp)


def _discard_pending_provider_cache_writes(session: Session) -> None:
    state = _has_pending_provider_cache_writes(session)
    if state is None:
        return
    nested_transaction = session.get_nested_transaction()
    if nested_transaction is not None:
        state.pending = [
            pending_write
            for pending_write in state.pending
            if not _transaction_in_scope(_dereference_transaction(pending_write.transaction), nested_transaction)
        ]
        return
    state.pending.clear()


def _discard_uncommitted_provider_cache_writes(session: Session, transaction: SessionTransaction) -> None:
    state = _has_pending_provider_cache_writes(session)
    if state is None:
        return
    state.pending = [
        pending_write
        for pending_write in state.pending
        if not _transaction_in_scope(_dereference_transaction(pending_write.transaction), transaction)
    ]


def _queue_provider_cache_write(session: Session, cache_key: str, timestamp: datetime) -> None:
    """Write the cache timestamp only after the outermost transaction commits."""
    transaction = session.get_nested_transaction() or session.get_transaction()
    state = _provider_cache_write_state(session)
    state.pending.append(
        _PendingProviderCacheWrite(
            cache_key=cache_key,
            timestamp=timestamp,
            transaction=ref(transaction) if transaction is not None else None,
        )
    )


class _ProviderUpdateFilters(BaseModel):
    """Filters for identifying Provider records to update."""

    tenant_id: str
    provider_name: str
    provider_type: str | None = None
    quota_type: str | None = None


class _ProviderUpdateAdditionalFilters(BaseModel):
    """Additional filters for Provider updates."""

    quota_limit_check: bool = False


class _ProviderUpdateValues(BaseModel):
    """Values to update in Provider records."""

    last_used: datetime | None = None
    quota_used: Any | None = None  # Can be Provider.quota_used + int expression


class _ProviderUpdateOperation(BaseModel):
    """A single Provider update operation."""

    filters: _ProviderUpdateFilters
    values: _ProviderUpdateValues
    additional_filters: _ProviderUpdateAdditionalFilters = _ProviderUpdateAdditionalFilters()
    description: str = "unknown"


class _CreditDeductionContext(TypedDict, total=False):
    request_id: str | None
    metadata: Mapping[str, object]


@message_was_created.connect
def handle(sender: Message, **kwargs):
    """
    Consolidated handler for Provider updates when a message is created.

    This handler replaces both:
    - update_provider_last_used_at_when_message_created
    - deduct_quota_when_message_created

    By performing all Provider updates in a single transaction, we ensure
    consistency and efficiency when updating Provider records.
    """
    message = sender
    application_generate_entity = kwargs.get("application_generate_entity")
    session: Session | None = kwargs.get("session")
    session_maker: sessionmaker[Session] | None = kwargs.get("session_maker")

    if not isinstance(application_generate_entity, ChatAppGenerateEntity | AgentChatAppGenerateEntity):
        return

    tenant_id = application_generate_entity.app_config.tenant_id
    provider_name = application_generate_entity.model_conf.provider
    current_time = datetime_utils.naive_utc_now()

    # Prepare updates for both scenarios
    updates_to_perform: list[_ProviderUpdateOperation] = []

    # 1. Always update last_used for the provider
    basic_update = _ProviderUpdateOperation(
        filters=_ProviderUpdateFilters(
            tenant_id=tenant_id,
            provider_name=provider_name,
        ),
        values=_ProviderUpdateValues(last_used=current_time),
        description="basic_last_used_update",
    )
    logger.info("provider used, tenant_id=%s, provider_name=%s", tenant_id, provider_name)
    updates_to_perform.append(basic_update)

    # 2. Check if we need to deduct quota (system provider only)
    model_config = application_generate_entity.model_conf
    provider_model_bundle = model_config.provider_model_bundle
    provider_configuration = provider_model_bundle.configuration
    app_mode = application_generate_entity.app_config.app_mode
    credit_deduction_metadata: dict[str, object] = {
        "provider": provider_name,
        "model": model_config.model,
        "model_type": ModelType.LLM.value,
        "app_type": get_credit_usage_app_type(app_mode),
        "created_by": get_credit_usage_created_by(app_mode),
    }
    credit_deduction_context: _CreditDeductionContext = {
        "request_id": message.id or None,
        "metadata": credit_deduction_metadata,
    }
    agent_gateway_metered = (
        isinstance(application_generate_entity, AgentAppGenerateEntity)
        and application_generate_entity.agent_llm_gateway_enabled
    )
    if (
        not agent_gateway_metered
        and provider_configuration.using_provider_type == ProviderType.SYSTEM
        and provider_configuration.system_configuration
        and provider_configuration.system_configuration.current_quota_type is not None
    ):
        system_configuration = provider_configuration.system_configuration

        # Calculate quota usage
        used_quota = _calculate_quota_usage(
            message=message,
            system_configuration=system_configuration,
            model_name=model_config.model,
        )
        if used_quota is not None:
            match provider_configuration.system_configuration.current_quota_type:
                case ProviderQuotaType.TRIAL:
                    _deduct_credit_pool_quota_capped(
                        tenant_id=tenant_id,
                        credits_required=used_quota,
                        pool_type="trial",
                        **credit_deduction_context,
                    )
                case ProviderQuotaType.PAID:
                    _deduct_credit_pool_quota_capped(
                        tenant_id=tenant_id,
                        credits_required=used_quota,
                        pool_type="paid",
                        **credit_deduction_context,
                    )
                case ProviderQuotaType.FREE:
                    quota_update = _ProviderUpdateOperation(
                        filters=_ProviderUpdateFilters(
                            tenant_id=tenant_id,
                            provider_name=ModelProviderID(model_config.provider).provider_name,
                            provider_type=ProviderType.SYSTEM.value,
                            quota_type=provider_configuration.system_configuration.current_quota_type,
                        ),
                        values=_ProviderUpdateValues(
                            quota_used=Provider.quota_used + used_quota, last_used=current_time
                        ),
                        additional_filters=_ProviderUpdateAdditionalFilters(
                            quota_limit_check=True  # Provider.quota_limit > Provider.quota_used
                        ),
                        description="quota_deduction_update",
                    )
                    updates_to_perform.append(quota_update)

    # Execute all updates
    start_time = time_module.perf_counter()
    try:
        if session is not None:
            _execute_provider_updates(updates_to_perform, session=session)
        elif session_maker is not None:
            with session_maker() as owned_session, owned_session.begin():
                _execute_provider_updates(updates_to_perform, session=owned_session)
        else:
            raise ValueError("message_was_created handler requires a session or session_maker")

        # Log successful completion with timing
        duration = time_module.perf_counter() - start_time

        logger.info(
            "Provider updates completed successfully. Updates: %s, Duration: %s s, Tenant: %s, Provider: %s",
            len(updates_to_perform),
            duration,
            tenant_id,
            provider_name,
        )

    except Exception:
        # Log failure with timing and context
        duration = time_module.perf_counter() - start_time

        logger.exception(
            "Provider updates failed after %s s. Updates: %s, Tenant: %s, Provider: %s",
            duration,
            len(updates_to_perform),
            tenant_id,
            provider_name,
        )
        raise


def _deduct_credit_pool_quota_capped(
    *,
    tenant_id: str,
    credits_required: int,
    pool_type: str,
    request_id: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> None:
    """Apply post-generation credit accounting without failing message persistence on quota exhaustion."""
    from services.credit_pool_service import CreditPoolService

    deducted_credits = CreditPoolService.deduct_credits_capped(
        tenant_id=tenant_id,
        credits_required=credits_required,
        pool_type=pool_type,
        request_id=request_id,
        metadata=metadata,
    )
    if deducted_credits < credits_required:
        logger.warning(
            "Credit pool exhausted during message-created accounting, "
            "tenant_id=%s, pool_type=%s, credits_required=%s, credits_deducted=%s",
            tenant_id,
            pool_type,
            credits_required,
            deducted_credits,
        )


def _calculate_quota_usage(
    *, message: Message, system_configuration: SystemConfiguration, model_name: str
) -> int | None:
    """Calculate quota usage based on message tokens and quota type."""
    quota_unit = None
    for quota_configuration in system_configuration.quota_configurations:
        if quota_configuration.quota_type == system_configuration.current_quota_type:
            quota_unit = quota_configuration.quota_unit
            if quota_configuration.quota_limit == -1:
                return None
            break
    if quota_unit is None:
        return None

    try:
        if quota_unit == QuotaUnit.TOKENS:
            tokens = message.message_tokens + message.answer_tokens
            return tokens
        if quota_unit == QuotaUnit.CREDITS:
            tokens = dify_config.get_model_credits(model_name)
            return tokens
        elif quota_unit == QuotaUnit.TIMES:
            return 1
        return None
    except Exception:
        logger.exception("Failed to calculate quota usage")
        return None


def _execute_provider_updates(
    updates_to_perform: list[_ProviderUpdateOperation], *, session: Session | None = None
) -> None:
    """Execute all Provider updates in a single transaction.

    When ``session`` is provided, the updates join the caller's transaction so the caller
    controls commit or rollback.
    """
    if not updates_to_perform:
        return

    updates_to_perform = sorted(updates_to_perform, key=lambda i: (i.filters.tenant_id, i.filters.provider_name))

    if session is not None:
        _apply_provider_updates(session, updates_to_perform)
        return

    # Use SQLAlchemy's context manager for transaction management
    # This automatically handles commit/rollback
    with session_factory.create_session() as owned_session, owned_session.begin():
        _apply_provider_updates(owned_session, updates_to_perform)


def _apply_provider_updates(session: Session, updates_to_perform: list[_ProviderUpdateOperation]) -> None:
    # Use a single transaction for all updates
    for update_operation in updates_to_perform:
        filters = update_operation.filters
        values = update_operation.values
        additional_filters = update_operation.additional_filters
        description = update_operation.description

        # Build the where conditions
        where_conditions = [
            Provider.tenant_id == filters.tenant_id,
            Provider.provider_name == filters.provider_name,
        ]

        # Add additional filters if specified
        if filters.provider_type is not None:
            where_conditions.append(Provider.provider_type == filters.provider_type)
        if filters.quota_type is not None:
            where_conditions.append(Provider.quota_type == filters.quota_type)
        if additional_filters.quota_limit_check:
            where_conditions.append(Provider.quota_limit > Provider.quota_used)

        # Prepare values dict for SQLAlchemy update
        update_values = {}
        cache_write: tuple[str, datetime] | None = None

        # NOTE: For frequently used providers under high load, this implementation may experience
        # race conditions or update contention despite the time-window optimization:
        # 1. Multiple concurrent requests might check the same cache key simultaneously
        # 2. Redis cache operations are not atomic with database updates
        # 3. Heavy providers could still face database lock contention during peak usage
        # The current implementation is acceptable for most scenarios, but future optimization
        # considerations could include: batched updates, or async processing.
        if values.last_used is not None:
            cache_key = _get_provider_cache_key(filters.tenant_id, filters.provider_name)
            now = datetime_utils.naive_utc_now()
            last_update = _get_last_update_timestamp(cache_key)

            if last_update is None or (now - last_update).total_seconds() > LAST_USED_UPDATE_WINDOW_SECONDS:  # type: ignore
                update_values["last_used"] = values.last_used
                cache_write = (cache_key, now)

        if values.quota_used is not None:
            update_values["quota_used"] = values.quota_used
        # Skip the current update operation if no updates are required.
        if not update_values:
            continue

        # Build and execute the update statement
        stmt = update(Provider).where(*where_conditions).values(**update_values)
        result = cast(CursorResult, session.execute(stmt))
        if cache_write is not None:
            _queue_provider_cache_write(session, cache_write[0], cache_write[1])
        rows_affected = result.rowcount

        logger.debug(
            "Provider update (%s): %s rows affected. Filters: %s, Values: %s",
            description,
            rows_affected,
            filters.model_dump(),
            update_values,
        )

        # If no rows were affected for quota updates, log a warning
        if rows_affected == 0 and description == "quota_deduction_update":
            logger.warning(
                "No Provider rows updated for quota deduction. "
                "This may indicate quota limit exceeded or provider not found. "
                "Filters: %s",
                filters.model_dump(),
            )

    logger.debug("Successfully processed %s Provider updates", len(updates_to_perform))
