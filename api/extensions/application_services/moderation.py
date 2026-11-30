"""Composition for generic moderation policies bound during model assembly."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.entities.provider_configuration import ProviderModelBundle
from core.helper.ssrf_proxy import ssrf_proxy
from extensions.application_services.moderation_policy import (
    platform_moderation_configured,
    platform_moderation_enabled,
)
from extensions.ext_redis import redis_client
from graphon.model_runtime.entities.model_entities import ModelType
from machinery.context import AppRequestContext
from models.provider import ProviderType
from repositories.api_based_extension_repository import APIBasedExtensionRepository
from repositories.tokener_bootstrap_repository import TokenerBootstrapRepository
from services.api_based_extension_adapters import WorkspaceTokenCipher
from services.hosted_moderation_adapters import OpenAIHostedModerationClient, RedisHostedModerationVerdictCache
from services.hosted_moderation_service import BatchedHostedModerationService
from services.moderation_adapters import (
    ChainedLLMModerationPolicy,
    ExtensionModerationGateway,
    LLMModerationGuard,
    ModerationCheck,
)
from services.moderation_service import (
    ModerationPhase,
    ModerationRule,
    ModerationSegmentChecker,
    ModerationService,
    moderation_phase_config,
)

if TYPE_CHECKING:
    from core.model_manager import LLMModerationPolicy


def _managed_tokener_moderation_enabled(bundle: ProviderModelBundle, credential_id: str | None) -> bool:
    """Select a native managed credential without changing shared hosted admission.

    Only a durably bound credential of an enrolled workspace qualifies. Source
    provider credits are handled by the generic SYSTEM policy.
    """
    configuration = bundle.configuration
    if (
        not platform_moderation_configured()
        or bundle.model_type_instance.model_type != ModelType.LLM
        or configuration.using_provider_type != ProviderType.CUSTOM
        or credential_id is None
        or configuration.provider.provider != dify_config.TOKENER_PROVIDER_NAME
    ):
        return False

    from core.db.session_factory import session_factory
    from extensions.application_services.model_billing import build_model_billing_profiles

    if not build_model_billing_profiles().resolve(configuration.tenant_id).uses_tokener:
        return False
    bound_id, _active = TokenerBootstrapRepository(sessions=session_factory.create_session).bound_credential(
        configuration.tenant_id, configuration.provider.provider
    )
    return bound_id is not None and credential_id == bound_id


def build_platform_moderation_service() -> BatchedHostedModerationService:
    """Bind platform credentials, batch limits, and optional Redis without I/O or credit effects."""
    api_key = dify_config.HOSTED_OPENAI_API_KEY
    client: OpenAIHostedModerationClient | None = None
    cache: RedisHostedModerationVerdictCache | None = None
    if api_key and api_key.strip():
        client = OpenAIHostedModerationClient(
            http_client=ssrf_proxy,
            api_key=api_key,
            base_url=dify_config.HOSTED_OPENAI_API_BASE,
            organization=dify_config.HOSTED_OPENAI_API_ORGANIZATION,
        )
        ttl = dify_config.HOSTED_MODERATION_CACHE_TTL
        if ttl:
            cache = RedisHostedModerationVerdictCache(redis_client, ttl=ttl, hash_key=client.cache_key)
    return BatchedHostedModerationService(
        client=client,
        cache=cache,
        batch_max_items=dify_config.HOSTED_MODERATION_BATCH_MAX_ITEMS,
        batch_max_text_bytes=dify_config.HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES,
    )


def bind_hosted_llm_moderation(
    bundle: ProviderModelBundle, *, policy: LLMModerationPolicy | None, credential_id: str | None = None
) -> LLMModerationPolicy | None:
    """Bind both phases for hosted or bound native credentials; Tokener routes fail closed on outages."""
    system_hosted = platform_moderation_enabled(bundle)
    native_tokener = not system_hosted and _managed_tokener_moderation_enabled(bundle, credential_id)
    if not (system_hosted or native_tokener):
        return policy
    tokener_route = native_tokener or (system_hosted and bundle.configuration.system_configuration.tokener_funded)
    guard = build_llm_moderation_guard(
        AppRequestContext(tenant_id=bundle.configuration.tenant_id, app_id=""),
        service=build_platform_moderation_service(),
        rule=ModerationRule(
            type="openai_moderation",
            config={
                "inputs_config": {"enabled": True, "preset_response": "Model input was rejected by moderation."},
                "outputs_config": {"enabled": True, "preset_response": "Model output was rejected by moderation."},
            },
        ),
        platform=True,
        allow_platform_unavailable=not tokener_route,
    )
    return ChainedLLMModerationPolicy((guard, policy)) if policy is not None else guard


def build_moderation_service(*, database_client: sessionmaker[Session]) -> ModerationService:
    """Wire the three registered legacy moderation backends without performing I/O."""
    return ModerationService(
        gateway=ExtensionModerationGateway(
            extensions=APIBasedExtensionRepository(session_factory=database_client), cipher=WorkspaceTokenCipher()
        )
    )


def build_llm_moderation_guard(
    context: AppRequestContext,
    *,
    service: ModerationSegmentChecker,
    rule: ModerationRule,
    platform: bool = False,
    allow_platform_unavailable: bool = True,
) -> LLMModerationGuard:
    """Bind an admitted scope and snapshot of a rule for model assembly.

    Missing or malformed phase enablement fails during assembly. Disabled phases
    do not inspect content, and disabled output moderation preserves live streaming.
    Platform rejection rendering is reserved for a trusted OpenAI service and
    matching rule. An outage-tolerant platform batch service can enforce
    cached verdicts without retrying an unavailable backend. A strict route
    still uses the batch service normally but propagates its failure instead.
    """
    rule = rule.model_copy(deep=True)
    if platform and rule.type != "openai_moderation":
        raise ValueError("Platform moderation requires an OpenAI rule.")
    inputs = moderation_phase_config(rule, "input")
    outputs = moderation_phase_config(rule, "output")

    def check(segments: Iterable[str], phase: ModerationPhase) -> None:
        """Resolve verdicts for the runtime phase or raise the service's typed failure."""
        service.check_segments(context, rule=rule, segments=segments, phase=phase)

    check_cached: ModerationCheck | None = None
    if platform and allow_platform_unavailable and isinstance(service, BatchedHostedModerationService):

        def check_cache_only(segments: Iterable[str], phase: ModerationPhase) -> None:
            """Enforce existing verdicts without making or caching a new classification."""
            service.check_segments(context, rule=rule, segments=segments, phase=phase, cache_only=True)

        check_cached = check_cache_only

    return LLMModerationGuard(
        tenant_id=context.tenant_id,
        check=check,
        check_input=inputs["enabled"],
        check_output=outputs["enabled"],
        non_stream_segment_size=dify_config.MODERATION_NON_STREAM_SEGMENT_SIZE,
        stream_segment_size=dify_config.MODERATION_BUFFER_SIZE,
        platform=platform,
        check_cached=check_cached,
        allow_platform_unavailable=allow_platform_unavailable,
    )
