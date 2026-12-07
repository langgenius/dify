"""Client-safe DTOs for the Dify config declaration layer."""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field


class DifyConfigVersionConfig(BaseModel):
    """Agent config version metadata visible to the runtime prompt."""

    id: str | None = None
    kind: Literal["snapshot", "draft", "build_draft"] = "snapshot"
    writable: bool = False

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class DifyConfigSkillConfig(BaseModel):
    """Prompt-safe summary of one Agent Soul config skill."""

    name: str
    description: str = ""
    size: int | None = None
    mime_type: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class DifyConfigFileConfig(BaseModel):
    """Prompt-safe summary of one Agent Soul config file."""

    name: str
    size: int | None = None
    mime_type: str | None = None

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class DifyConfigLayerConfig(BaseModel):
    """Agent Soul config context plus eager-pull instructions for prompt mentions."""

    shell: str = "shell"

    agent_id: str | None = None
    config_version: DifyConfigVersionConfig | None = None
    skills: list[DifyConfigSkillConfig] = Field(default_factory=list)
    files: list[DifyConfigFileConfig] = Field(default_factory=list)
    env_keys: list[str] = Field(default_factory=list)
    note: str = ""
    note_writable: bool = False
    """Whether the runtime may push ``note`` through ``config note push``.

    The note is the agent's own memory, so normal runs advertise the push
    command even though the config version itself is not writable.
    """
    mentioned_skill_names: list[str] = Field(default_factory=list)
    mentioned_file_names: list[str] = Field(default_factory=list)

    # Minimal harness profile: inject only the config manifest. CLI usage
    # guidance, CLI reference help, and the skill-reading tool are withheld
    # (an undocumented tool is not offered to the model).
    expose_cli_help: bool = True

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class DifyConfigRuntimeState(BaseModel):
    """Persisted outputs of completed shell-backed config pulls."""

    pulled_skill_outputs: dict[str, str] = Field(default_factory=dict)
    pulled_file_outputs: dict[str, str] = Field(default_factory=dict)

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", validate_assignment=True)


__all__ = [
    "DifyConfigFileConfig",
    "DifyConfigLayerConfig",
    "DifyConfigRuntimeState",
    "DifyConfigSkillConfig",
    "DifyConfigVersionConfig",
]
