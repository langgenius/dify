"""Tenant-scoped helpers for checking and deducting hosted model quota.

The reservation entry point covers every model invocation type. Legacy quota
helpers remain LLM-specific because token-based settlement requires LLM usage.
"""

import logging
import warnings
from collections.abc import Generator, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum, auto
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from configs import dify_config
from core.app.llm.model_key import canonical_model_key
from core.app.llm.output_cap import (
    MeteredOutputCap,
    positive_schema_limit,
    resolve_metered_output_cap,
    resolve_schema_output_limit,
)
from core.app.llm.token_estimator import DEFAULT_METERED_CONTEXT_SIZE, estimate_input_tokens
from core.app.llm.usage_capture import RawLLMUsageTracker, capture_raw_llm_usage, stream_with_usage_capture
from core.credit_usage import (
    CreditUsageAppType,
    CreditUsageAppTypeInput,
    CreditUsageCreatedBy,
    CreditUsageCreatedByInput,
    normalize_credit_usage_app_type,
    normalize_credit_usage_created_by,
)
from core.entities.model_entities import ModelStatus
from core.entities.provider_configuration import ProviderConfiguration, configuration_for_model
from core.entities.provider_entities import QuotaUnit, current_quota_configuration
from core.errors.error import InsufficientHostedCreditsError, QuotaExceededError
from core.model_manager import ModelInstance
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from enums.provider import ProviderQuotaType
from extensions.ext_database import db
from graphon.model_runtime.callbacks.base_callback import Callback
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMUsage
from graphon.model_runtime.entities.message_entities import PromptMessage, PromptMessageTool
from graphon.model_runtime.entities.model_entities import ModelPropertyKey, ModelType
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from libs.datetime_utils import naive_utc_now
from models.provider import Provider, ProviderType
from models.provider_ids import ModelProviderID
from services.billing_client.billing import BillingHostedCreditsUpstreamInvalidResponseError
from services.credit_pool_service import (
    CREDIT_USAGE_APP_TYPE_META_KEY,
    CREDIT_USAGE_CREATED_BY_META_KEY,
    CreditPoolReservation,
    CreditPoolService,
)

logger = logging.getLogger(__name__)


def _normalize_optional_uuid(value: object) -> str | None:
    """Return a canonical nonzero UUID for optional attribution, or None for any unusable input."""
    if isinstance(value, str):
        try:
            value = UUID(value.strip())
        except ValueError:
            return None
    return str(value) if isinstance(value, UUID) and value.int != 0 else None


class ModelQuotaReservationState(StrEnum):
    RESERVED = auto()
    COMMITTED = auto()
    RELEASED = auto()


@dataclass
class ModelQuotaReservation:
    """Quota reserved for one system-hosted model invocation."""

    tenant_id: str
    provider: str
    model_type: ModelType
    model: str
    provider_configuration: Any
    quota_unit: QuotaUnit | None = None
    credit_pool_reservation: CreditPoolReservation | None = None
    app_type: CreditUsageAppType | None = None
    created_by: CreditUsageCreatedBy | None = None
    requires_settlement: bool = False
    _state: ModelQuotaReservationState = field(default=ModelQuotaReservationState.RESERVED, init=False, repr=False)

    @property
    def state(self) -> ModelQuotaReservationState:
        return self._state

    @property
    def commit_before_delivery(self) -> bool:
        """Fixed credit charges, including zero, can settle before terminal usage arrives."""
        return self.credit_pool_reservation is not None or (
            self.quota_unit == QuotaUnit.CREDITS and not self.requires_settlement
        )

    def commit(self, usage: LLMUsage | None = None) -> None:
        if self._state == ModelQuotaReservationState.COMMITTED:
            return
        if self._state == ModelQuotaReservationState.RELEASED:
            raise RuntimeError("Cannot commit a released model quota reservation.")

        if self.credit_pool_reservation is not None:
            self.credit_pool_reservation.commit()
        elif self.requires_settlement:
            used_quota = _resolve_model_used_quota(
                system_configuration=self.provider_configuration.system_configuration,
                model_type=self.model_type,
                model=self.model,
                usage=usage,
            )
            _deduct_used_model_quota(
                tenant_id=self.tenant_id,
                provider=self.provider,
                provider_configuration=self.provider_configuration,
                used_quota=used_quota,
                model_type=self.model_type,
                model=self.model,
                app_type=self.app_type,
                created_by=self.created_by,
            )

        self._state = ModelQuotaReservationState.COMMITTED

    def release(self) -> None:
        if self._state in {ModelQuotaReservationState.COMMITTED, ModelQuotaReservationState.RELEASED}:
            return

        if self.credit_pool_reservation is not None:
            self.credit_pool_reservation.release()
        self._state = ModelQuotaReservationState.RELEASED


# Compatibility aliases for callers that still import the LLM-specific names.
LLMQuotaReservationState = ModelQuotaReservationState
LLMQuotaReservation = ModelQuotaReservation


@dataclass(frozen=True)
class PreparedHostedInvocation:
    """One admitted physical invocation with immutable billing identity."""

    tenant_id: str
    invocation_id: str
    cap: MeteredOutputCap
    meta: dict[str, str]


@dataclass(frozen=True)
class HostedMeteredInvocationManager:
    """Own the metered lifecycle of an eligible, bound System LLM route.

    Prepare precedes inference; Finish observes only raw usage and executes once
    after the source closes. Only an explicitly unpriced call may switch to
    fixed Credits before admission. The invocation still owns accounting.
    """

    instance: ModelInstance
    provider: str
    model_name: str
    bucket: str

    @classmethod
    def for_instance(cls, instance: ModelInstance) -> "HostedMeteredInvocationManager | None":
        """Select only finite trial/paid System credit LLMs included in the rollout."""
        if not dify_config.HOSTED_CREDITS_METERED_TENANT_IDS.strip():
            return None
        route = cls.metered_route(
            instance.provider_model_bundle.configuration,
            model_type=instance.model_type_instance.model_type,
            model_name=instance.model_name,
        )
        if route is None:
            return None
        return cls(instance, *route)

    @staticmethod
    def metered_route(
        configuration: ProviderConfiguration, *, model_type: ModelType, model_name: str
    ) -> tuple[str, str, str] | None:
        """Return the canonical provider, model and bucket for an eligible bound route.

        Balance and custom fallback do not change ownership once a System route is bound.
        The same predicate is used when selecting an executor and when saving a message.
        """
        if (
            model_type != ModelType.LLM
            or configuration.using_provider_type != ProviderType.SYSTEM
            or not dify_config.is_hosted_credits_metered_tenant_enabled(configuration.tenant_id)
        ):
            return None
        quota = current_quota_configuration(configuration.system_configuration)
        if not configuration.system_configuration.enabled or quota is None or not quota.uses_metered_hosted_credits:
            return None
        provider, canonical_name = canonical_model_key(configuration, model_type=model_type, model_name=model_name)
        if not dify_config.is_hosted_credits_metered_enabled(configuration.tenant_id, provider, canonical_name):
            return None
        return provider, canonical_name, quota.quota_type.value

    def _log_legacy_fallback(self, reason: str) -> None:
        """Record an opted-in pre-admission fallback without logging credentials or prompt data."""
        attributes = {
            "tenant_id": self.instance.provider_model_bundle.configuration.tenant_id,
            "provider": self.provider,
            "model": self.model_name,
            "fallback_reason": reason,
        }
        logger.warning(
            "Hosted LLM falling back to fixed Credits tenant_id=%(tenant_id)s provider=%(provider)s "
            "model=%(model)s fallback_reason=%(fallback_reason)s",
            attributes,
            extra={"attributes": attributes},
        )

    def prepare(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any] | None,
        tools: Sequence[PromptMessageTool] | None,
        request_id: str | None,
        request_metadata: Mapping[str, object] | None,
    ) -> PreparedHostedInvocation | None:
        """Resolve schema and reserve the exact enforced cap before dispatch.

        None requests fixed Credits only for an opted-in missing output rule
        or definitive missing price. Denials and all other errors propagate.
        A successful reservation always requires Finish. Missing or invalid
        app attribution never prevents an otherwise valid reservation.
        """
        configuration = self.instance.provider_model_bundle.configuration
        configuration.require_enabled_system_model(ModelType.LLM, self.instance.model_name)
        schema = self.instance.get_model_schema()
        output_parameter, _ = resolve_schema_output_limit(schema)
        if output_parameter is None:
            if dify_config.HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY:
                self._log_legacy_fallback("missing_output_token_rule")
                return None
            raise ValueError("Hosted metered LLM must declare an output token parameter.")
        context_size = (
            positive_schema_limit(schema.model_properties.get(ModelPropertyKey.CONTEXT_SIZE))
            or DEFAULT_METERED_CONTEXT_SIZE
        )
        cap = resolve_metered_output_cap(schema, model_parameters or {})
        metadata = request_metadata or {}
        meta = {
            "source": "llm.invoke",
            "provider": self.provider,
            "model": self.model_name,
            CREDIT_USAGE_APP_TYPE_META_KEY: normalize_credit_usage_app_type(metadata.get("app_type")).value,
            CREDIT_USAGE_CREATED_BY_META_KEY: normalize_credit_usage_created_by(metadata.get("created_by")).value,
        }
        app_id = _normalize_optional_uuid(metadata.get("app_id"))
        if app_id is not None:
            meta["app_id"] = app_id
        prepared = PreparedHostedInvocation(
            tenant_id=configuration.tenant_id,
            invocation_id=request_id or str(uuid4()),
            cap=cap,
            meta=meta,
        )
        estimated_tokens = estimate_input_tokens(
            model_name=self.model_name, prompt_messages=prompt_messages, tools=tools, context_size=context_size
        )
        try:
            CreditPoolService.prepare_hosted_model_invocation(
                tenant_id=prepared.tenant_id,
                invocation_id=prepared.invocation_id,
                bucket=self.bucket,
                provider=self.provider,
                model_name=self.model_name,
                est_input_tokens=estimated_tokens,
                output_token_cap=cap.effective_output_cap,
                meta=prepared.meta,
            )
        except BillingHostedCreditsUpstreamInvalidResponseError as error:
            if (
                not dify_config.HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY
                or error.status_code != 404
                or error.reason != "HOSTED_CREDITS_PRICE_NOT_FOUND"
            ):
                raise
            self._log_legacy_fallback(error.reason)
            return None
        return prepared

    def _invoke(
        self,
        prepared: PreparedHostedInvocation,
        *,
        prompt_messages: Sequence[PromptMessage],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        callbacks: list[Callback] | None,
        request_metadata: Mapping[str, object] | None,
        stream: bool,
    ) -> LLMResult | Generator[LLMResultChunk]:
        """Dispatch the bound System model with invocation-local credentials and cap."""
        model = self.instance.model_type_instance
        if not isinstance(model, LargeLanguageModel):
            raise TypeError("Hosted metered invocation requires an LLM.")
        return model.invoke(
            model=self.instance.model_name,
            credentials=self.dispatch_credentials(),
            prompt_messages=list(prompt_messages),
            model_parameters=prepared.cap.enforced_model_parameters,
            tools=list(tools) if tools else None,
            stop=list(stop) if stop else None,
            stream=stream,
            callbacks=callbacks,
            request_metadata=request_metadata,
        )

    def dispatch_credentials(self) -> dict[str, Any]:
        """Copy the bound hosted credentials with strict raw usage enabled for this dispatch."""
        credentials = deepcopy(self.instance.credentials)
        credentials["__dify_strict_actual_usage__"] = True
        return credentials

    @staticmethod
    def finish(prepared: PreparedHostedInvocation, usage: LLMUsage | None, *, suppress_error: bool) -> None:
        """Finish an admitted invocation with raw counts, or release it if raw usage is absent.

        The execution owner calls this once and suppresses errors while unwinding a failed invocation.
        """
        try:
            CreditPoolService.finish_hosted_model_invocation(
                tenant_id=prepared.tenant_id,
                invocation_id=prepared.invocation_id,
                usage_missing=usage is None,
                actual_input_tokens=usage.prompt_tokens if usage is not None else None,
                actual_output_tokens=usage.completion_tokens if usage is not None else None,
                meta=prepared.meta,
            )
        except Exception:
            if not suppress_error:
                raise
            logger.warning(
                "Hosted Credits finish failed while preserving invocation failure: tenant_id=%s invocation_id=%s",
                prepared.tenant_id,
                prepared.invocation_id,
                extra={
                    "tenant_id": prepared.tenant_id,
                    "invocation_id": prepared.invocation_id,
                    "usage_missing": usage is None,
                    "actual_input_tokens": usage.prompt_tokens if usage is not None else None,
                    "actual_output_tokens": usage.completion_tokens if usage is not None else None,
                },
                exc_info=True,
            )

    def invoke_non_stream(
        self,
        prepared: PreparedHostedInvocation,
        *,
        prompt_messages: Sequence[PromptMessage],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        callbacks: list[Callback] | None,
        request_metadata: Mapping[str, object] | None,
    ) -> LLMResult:
        """Settle raw usage before returning; settlement failure after success propagates."""
        tracker = RawLLMUsageTracker()
        successful = False
        try:
            with capture_raw_llm_usage(tracker):
                result = self._invoke(
                    prepared,
                    prompt_messages=prompt_messages,
                    tools=tools,
                    stop=stop,
                    callbacks=callbacks,
                    request_metadata=request_metadata,
                    stream=False,
                )
            if isinstance(result, Generator):
                result.close()
                raise TypeError("Non-streaming LLM invocation returned a generator.")
            successful = True
            return result
        finally:
            try:
                tracker.close_raw_streams()
            except Exception:
                successful = False
                raise
            finally:
                self.finish(prepared, tracker.latest_usage, suppress_error=not successful)

    def invoke_stream(
        self,
        prepared: PreparedHostedInvocation,
        *,
        prompt_messages: Sequence[PromptMessage],
        tools: Sequence[PromptMessageTool] | None,
        stop: Sequence[str] | None,
        callbacks: list[Callback] | None,
        request_metadata: Mapping[str, object] | None,
    ) -> Generator[LLMResultChunk]:
        """Yield each chunk immediately and settle once after raw stream closure.

        Call only inside the consuming generator immediately after Prepare.
        Finish failures after normal exhaustion propagate on the terminal next;
        after inference error or explicit close they are logged but do not mask it.
        """
        tracker = RawLLMUsageTracker()

        def invoke() -> Generator[LLMResultChunk]:
            result = self._invoke(
                prepared,
                prompt_messages=prompt_messages,
                tools=tools,
                stop=stop,
                callbacks=callbacks,
                request_metadata=request_metadata,
                stream=True,
            )
            if not isinstance(result, Generator):
                raise TypeError("Streaming LLM invocation did not return a generator.")
            yield from result

        def finish(observed: RawLLMUsageTracker, successful: bool) -> None:
            self.finish(prepared, observed.latest_usage, suppress_error=not successful)

        yield from stream_with_usage_capture(invoke, tracker, finish)


def _get_provider_configuration(*, tenant_id: str, provider: str):
    """Resolve the tenant-bound provider configuration for quota decisions."""
    provider_manager = create_plugin_provider_manager(tenant_id=tenant_id)
    provider_configuration = provider_manager.get_configurations(tenant_id).get(provider)
    if provider_configuration is None:
        raise ValueError(f"Provider {provider} does not exist.")
    return provider_configuration


def reserve_model_quota_for_model(
    *,
    tenant_id: str,
    provider: str,
    model_type: ModelType,
    model: str,
    request_id: str | None = None,
    app_type: CreditUsageAppTypeInput = None,
    created_by: CreditUsageCreatedByInput = None,
) -> ModelQuotaReservation:
    """Resolve the current provider and reserve its system-hosted quota before invocation."""
    configuration = _get_provider_configuration(tenant_id=tenant_id, provider=provider)
    if configuration.using_provider_type == ProviderType.CUSTOM:
        configuration = configuration_for_model(configuration, model_type, model)
    return reserve_model_quota_for_configuration(
        configuration,
        model_type=model_type,
        model=model,
        request_id=request_id,
        app_type=app_type,
        created_by=created_by,
    )


def reserve_model_quota_for_configuration(
    provider_configuration: ProviderConfiguration,
    *,
    model_type: ModelType,
    model: str,
    request_id: str | None,
    app_type: CreditUsageAppTypeInput,
    created_by: CreditUsageCreatedByInput,
) -> ModelQuotaReservation:
    """Reserve quota for the supplied, tenant-bound route without reselecting credentials.

    Custom routes incur no hosted charge. A System route must offer its selected quota
    or raise QuotaExceededError without reserving credits. Only an active, typed model
    offered by that bucket qualifies for zero-credit admission without settlement.
    A known exhausted finite hosted credit pool and a live Billing denial both
    raise InsufficientHostedCreditsError before inference. Other quota errors
    cannot authorize a switch to workspace credentials.
    """
    tenant_id = provider_configuration.tenant_id
    provider = provider_configuration.provider.provider
    effective_app_type = normalize_credit_usage_app_type(app_type)
    effective_created_by = normalize_credit_usage_created_by(created_by)
    reservation = ModelQuotaReservation(
        tenant_id=tenant_id,
        provider=provider,
        model_type=model_type,
        model=model,
        provider_configuration=provider_configuration,
        app_type=effective_app_type,
        created_by=effective_created_by,
    )
    if provider_configuration.using_provider_type != ProviderType.SYSTEM:
        return reservation

    quota_configuration = provider_configuration.require_current_system_quota()

    credit_cost = quota_configuration.hosted_credit_cost(model)
    if credit_cost == 0:
        provider_configuration.require_enabled_system_model(model_type, model)
        reservation.quota_unit = QuotaUnit.CREDITS
        return reservation

    provider_model = provider_configuration.get_provider_model(model_type=model_type, model=model)
    if provider_model and provider_model.status == ModelStatus.QUOTA_EXCEEDED:
        message = f"Model provider {provider} quota exceeded."
        if quota_configuration.uses_metered_hosted_credits:
            raise InsufficientHostedCreditsError(message)
        raise QuotaExceededError(message)
    if quota_configuration.quota_limit == -1:
        return reservation

    reservation.quota_unit = quota_configuration.quota_unit
    quota_type = quota_configuration.quota_type
    if quota_type in {ProviderQuotaType.TRIAL, ProviderQuotaType.PAID}:
        if credit_cost is not None:
            amount = credit_cost
        elif quota_configuration.quota_unit == QuotaUnit.TIMES:
            amount = 1
        elif quota_configuration.quota_unit == QuotaUnit.TOKENS:
            # Accurate terminal usage and an upper-bound reservation would be required.
            raise ValueError("Token-based hosted credit pools do not support pre-invocation reservation.")
        else:
            raise ValueError(f"Unsupported hosted credit pool quota unit: {quota_configuration.quota_unit}")

        reservation_meta = {"source": "llm.invoke", "provider": provider, "model": model}
        if model_type != ModelType.LLM:
            reservation_meta = {
                "source": "model.invoke",
                "provider": provider,
                "model_type": model_type.value,
                "model": model,
            }
        reservation_meta[CREDIT_USAGE_CREATED_BY_META_KEY] = effective_created_by
        reservation_meta[CREDIT_USAGE_APP_TYPE_META_KEY] = effective_app_type
        reservation.credit_pool_reservation = CreditPoolService.reserve_credits(
            tenant_id=tenant_id,
            credits_required=amount,
            pool_type="paid" if quota_type == ProviderQuotaType.PAID else "trial",
            request_id=request_id or str(uuid4()),
            meta=reservation_meta,
        )
    elif quota_type == ProviderQuotaType.FREE:
        if quota_configuration.quota_unit == QuotaUnit.TOKENS and model_type != ModelType.LLM:
            raise ValueError("Token-based quota settlement only supports LLM invocations.")
        reservation.requires_settlement = True

    return reservation


def reserve_llm_quota_for_model(
    *,
    tenant_id: str,
    provider: str,
    model: str,
    request_id: str | None = None,
    app_type: CreditUsageAppTypeInput = None,
    created_by: CreditUsageCreatedByInput = None,
) -> ModelQuotaReservation:
    """Reserve system-hosted LLM quota before invoking the provider."""
    return reserve_model_quota_for_model(
        tenant_id=tenant_id,
        provider=provider,
        model_type=ModelType.LLM,
        model=model,
        request_id=request_id,
        app_type=app_type,
        created_by=created_by,
    )


def ensure_llm_quota_available_for_model(*, tenant_id: str, provider: str, model: str) -> None:
    """Check the LLM's resolved route without reserving credits; binding rejects an ineligible zero-credit offer."""
    provider_configuration = configuration_for_model(
        _get_provider_configuration(tenant_id=tenant_id, provider=provider), ModelType.LLM, model
    )
    if provider_configuration.using_provider_type != ProviderType.SYSTEM:
        return

    quota = provider_configuration.require_current_system_quota()
    if quota.hosted_credit_cost(model) == 0:
        return

    provider_model = provider_configuration.get_provider_model(
        model_type=ModelType.LLM,
        model=model,
    )
    if provider_model and provider_model.status == ModelStatus.QUOTA_EXCEEDED:
        raise QuotaExceededError(f"Model provider {provider} quota exceeded.")


def _resolve_model_used_quota(
    *, system_configuration, model_type: ModelType, model: str, usage: LLMUsage | None
) -> int | None:
    """Compute the quota impact for a model invocation under the current quota mode."""
    quota_unit = None
    for quota_configuration in system_configuration.quota_configurations:
        if quota_configuration.quota_type == system_configuration.current_quota_type:
            quota_unit = quota_configuration.quota_unit

            if quota_configuration.quota_limit == -1:
                return None

            break

    used_quota = None
    if quota_unit:
        if quota_unit == QuotaUnit.TOKENS:
            if model_type != ModelType.LLM or usage is None:
                raise ValueError("Accurate terminal usage is required for token-based LLM quota settlement.")
            used_quota = usage.total_tokens
        elif quota_unit == QuotaUnit.CREDITS:
            used_quota = dify_config.get_model_credits(model)
        else:
            used_quota = 1

    return used_quota


def _resolve_llm_used_quota(*, system_configuration, model: str, usage: LLMUsage) -> int | None:
    """Compute the quota impact for an LLM invocation under the current quota mode."""
    return _resolve_model_used_quota(
        system_configuration=system_configuration,
        model_type=ModelType.LLM,
        model=model,
        usage=usage,
    )


def _deduct_free_model_quota(
    *,
    tenant_id: str,
    provider: str,
    quota_type: ProviderQuotaType,
    used_quota: int,
) -> None:
    """Deduct FREE provider quota, capping at the limit before reporting exhaustion."""
    quota_exceeded = False
    with sessionmaker(bind=db.engine).begin() as session:
        provider_record = session.scalar(
            select(Provider)
            .where(
                Provider.tenant_id == tenant_id,
                # TODO: Use provider name with prefix after the data migration.
                Provider.provider_name == ModelProviderID(provider).provider_name,
                Provider.provider_type == ProviderType.SYSTEM.value,
                Provider.quota_type == quota_type,
            )
            .with_for_update()
        )
        if (
            provider_record is None
            or provider_record.quota_limit is None
            or provider_record.quota_used is None
            or provider_record.quota_limit <= provider_record.quota_used
        ):
            quota_exceeded = True
        else:
            available_quota = provider_record.quota_limit - provider_record.quota_used
            deducted_quota = min(used_quota, available_quota)
            provider_record.quota_used += deducted_quota
            provider_record.last_used = naive_utc_now()
            quota_exceeded = deducted_quota < used_quota

    if quota_exceeded:
        raise QuotaExceededError(f"Model provider {provider} quota exceeded.")


def _deduct_used_model_quota(
    *,
    tenant_id: str,
    provider: str,
    provider_configuration,
    used_quota: int | None,
    model_type: ModelType | None = None,
    model: str | None = None,
    app_type: CreditUsageAppTypeInput = None,
    created_by: CreditUsageCreatedByInput = None,
) -> None:
    """Apply a resolved model quota charge against the current provider quota bucket."""
    if provider_configuration.using_provider_type != ProviderType.SYSTEM:
        return

    system_configuration = provider_configuration.system_configuration
    if used_quota is not None and system_configuration.current_quota_type is not None:
        metadata: dict[str, object] = {"provider": provider}
        if model is not None:
            metadata["model"] = model
        if model_type is not None:
            metadata["model_type"] = model_type.value
        metadata[CREDIT_USAGE_APP_TYPE_META_KEY] = normalize_credit_usage_app_type(app_type)
        metadata[CREDIT_USAGE_CREATED_BY_META_KEY] = normalize_credit_usage_created_by(created_by)

        match system_configuration.current_quota_type:
            case quota_type if quota_type in {ProviderQuotaType.TRIAL, ProviderQuotaType.PAID}:
                from services.credit_pool_service import CreditPoolService

                CreditPoolService.deduct_credits_capped(
                    tenant_id=tenant_id,
                    credits_required=used_quota,
                    pool_type=quota_type,
                    metadata=metadata,
                )
            case ProviderQuotaType.FREE:
                _deduct_free_model_quota(
                    tenant_id=tenant_id,
                    provider=provider,
                    quota_type=system_configuration.current_quota_type,
                    used_quota=used_quota,
                )
            case _:
                return


def deduct_llm_quota_for_model(
    *,
    tenant_id: str,
    provider: str,
    model: str,
    usage: LLMUsage,
    app_type: CreditUsageAppTypeInput = None,
    created_by: CreditUsageCreatedByInput = None,
) -> None:
    """Deduct tenant-bound quota for the resolved LLM model identity."""
    provider_configuration = _get_provider_configuration(tenant_id=tenant_id, provider=provider)
    used_quota = _resolve_llm_used_quota(
        system_configuration=provider_configuration.system_configuration,
        model=model,
        usage=usage,
    )
    _deduct_used_model_quota(
        tenant_id=tenant_id,
        provider=provider,
        provider_configuration=provider_configuration,
        used_quota=used_quota,
        model_type=ModelType.LLM,
        model=model,
        app_type=app_type,
        created_by=created_by,
    )


def _require_llm_model_instance(model_instance: ModelInstance) -> None:
    """Reject deprecated wrapper calls that pass a non-LLM model instance."""
    if model_instance.model_type_instance.model_type != ModelType.LLM:
        raise ValueError("LLM quota helpers only support LLM model instances.")


def ensure_llm_quota_available(*, model_instance: ModelInstance) -> None:
    """Deprecated compatibility wrapper for callers that still pass ModelInstance."""
    warnings.warn(
        "ensure_llm_quota_available(model_instance=...) is deprecated; "
        "use ensure_llm_quota_available_for_model(...) instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    _require_llm_model_instance(model_instance)
    ensure_llm_quota_available_for_model(
        tenant_id=model_instance.provider_model_bundle.configuration.tenant_id,
        provider=model_instance.provider,
        model=model_instance.model_name,
    )


def deduct_llm_quota(*, tenant_id: str, model_instance: ModelInstance, usage: LLMUsage) -> None:
    """Deprecated compatibility wrapper for callers that still pass ModelInstance."""
    warnings.warn(
        "deduct_llm_quota(tenant_id=..., model_instance=..., usage=...) is deprecated; "
        "use deduct_llm_quota_for_model(...) instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    _require_llm_model_instance(model_instance)
    deduct_llm_quota_for_model(
        tenant_id=tenant_id,
        provider=model_instance.provider,
        model=model_instance.model_name,
        usage=usage,
    )
