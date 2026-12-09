"""Capture delegation authority from the Soul already selected by a trusted runtime producer."""

from models.agent_config_entities import AgentSoulConfig
from services.agent_calls.contracts import (
    ParentCallConfig,
    ParentEntryPoint,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
)


def parent_call_config_from_soul(
    *,
    configuration_id: str,
    soul: AgentSoulConfig,
    granted_upload_ids: frozenset[str] = frozenset(),
    entry_point: ParentEntryPoint | None = None,
    temporary_configuration: TemporaryCallConfiguration | None = None,
) -> ParentCallConfig:
    """Freeze the trusted config identity, candidates, and scoped temporary execution authority.

    The handler supplies the exact resolved Soul and version/draft ID. This
    adapter never reloads a global latest version, reconstructs an actor/scope,
    or treats the presence of a material identifier as an ownership grant.
    """
    return ParentCallConfig(
        configuration_id=configuration_id,
        configured_targets=frozenset(Target(TargetKind(ref.kind.value), ref.agent_id) for ref in soul.call_agents),
        allow_temporary=soul.allow_temporary_agents,
        granted_upload_ids=frozenset(granted_upload_ids),
        entry_point=entry_point,
        temporary_configuration=temporary_configuration,
    )
