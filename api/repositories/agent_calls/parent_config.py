"""One persisted schema for retained delegation authority, separate from runtime state."""

from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictStr, model_validator

from services.agent_calls.contracts import (
    ParentCallConfig,
    ParentEntryPoint,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
)


def _canonical_id(value: str) -> str:
    return str(UUID(value))


type _Identifier = Annotated[StrictStr, AfterValidator(_canonical_id)]
type _ConfigId = Annotated[StrictStr, Field(min_length=1, max_length=255, pattern=r"\S")]


class _StoredTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    kind: TargetKind
    id: _Identifier


class _StoredTemporary(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)

    configuration_id: _ConfigId
    configuration_kind: str = Field(min_length=1, max_length=32, pattern=r"\S")
    data: dict[str, JsonValue]


class StoredParentConfig(BaseModel):
    """Validate the complete grant or reject it. Older rows can lack the optional capture and grant fields."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    configuration_id: _ConfigId
    configured_targets: list[_StoredTarget] = Field(strict=True)
    allow_temporary: StrictBool
    granted_upload_ids: list[_Identifier] = Field(default_factory=list, strict=True)
    entry_point: ParentEntryPoint | None = None
    temporary_configuration: _StoredTemporary | None = None

    @model_validator(mode="after")
    def _capture_belongs_to_parent(self) -> Self:
        if self.temporary_configuration and self.temporary_configuration.configuration_id != self.configuration_id:
            raise ValueError("mismatched temporary configuration")
        return self

    @classmethod
    def from_config(cls, config: ParentCallConfig) -> Self:
        """Convert a frozen runtime config to the same schema used on reads, in canonical order."""
        if not isinstance(config, ParentCallConfig):
            raise ValueError("invalid parent config")
        if not isinstance(config.configured_targets, frozenset) or not isinstance(config.granted_upload_ids, frozenset):
            raise ValueError("mutable grants")
        if config.entry_point is not None and not isinstance(config.entry_point, ParentEntryPoint):
            raise ValueError("invalid entry point")
        if any(not isinstance(t, Target) or not isinstance(t.kind, TargetKind) for t in config.configured_targets):
            raise ValueError("invalid target")
        targets = [_StoredTarget(kind=t.kind, id=t.id) for t in config.configured_targets]
        captured = config.temporary_configuration
        if captured is not None and not isinstance(captured, TemporaryCallConfiguration):
            raise ValueError("invalid temporary configuration")
        return cls(
            configuration_id=config.configuration_id,
            configured_targets=sorted(targets, key=lambda t: (t.kind.value, t.id)),
            allow_temporary=config.allow_temporary,
            granted_upload_ids=sorted({_canonical_id(identifier) for identifier in config.granted_upload_ids}),
            entry_point=config.entry_point,
            temporary_configuration=_StoredTemporary.model_validate(captured, from_attributes=True)
            if captured is not None
            else None,
        )

    def to_config(self) -> ParentCallConfig:
        """Restore only a validated snapshot. Never infer a parent entry point from the reader."""
        captured = self.temporary_configuration
        return ParentCallConfig(
            configuration_id=self.configuration_id,
            configured_targets=frozenset(Target(t.kind, t.id) for t in self.configured_targets),
            allow_temporary=self.allow_temporary,
            granted_upload_ids=frozenset(self.granted_upload_ids),
            entry_point=self.entry_point,
            temporary_configuration=TemporaryCallConfiguration(
                captured.configuration_id, captured.configuration_kind, captured.data
            )
            if captured is not None
            else None,
        )
