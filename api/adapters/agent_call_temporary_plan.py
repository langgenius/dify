"""Capture only the capabilities resolved for an admitted Parent execution."""

import hmac
import json
from base64 import b64decode, urlsafe_b64encode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESSIV
from dify_agent.layers.config import DifyConfigLayerConfig, DifyConfigSkillConfig
from dify_agent.layers.execution_context import DifyExecutionContextAgentMode
from dify_agent.layers.knowledge import DifyKnowledgeBaseLayerConfig
from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter

from clients.agent_backend import AgentBackendModelConfig
from context.connection_execution import ConnectionExecutionContext
from core.app.entities.app_invoke_entities import InvokeFrom
from models.agent_config_entities import (
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulDifyToolConfig,
    AgentSoulDifyToolCredentialRef,
)
from services.agent_calls.contracts import TemporaryCallConfiguration


class ResolvedRuntimeSkill(DifyConfigSkillConfig):
    """Carry the approved archive identity privately while building the Parent's skill list."""

    archive_id: str = Field(exclude=True)


class TemporarySkillAsset(BaseModel):
    """Only this exact archive was exposed to the originating Parent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    archive_id: str


class InheritedToolGrant(BaseModel):
    """Resolved authority without cleartext credentials from the prepared transport."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    config: AgentSoulDifyToolConfig
    credential_id: str | None
    connection_id: str | None
    plugin_installation: str | None

    def pin_credential(self) -> AgentSoulDifyToolConfig:
        """Re-resolve the credential selected for Parent, including when it came from a default."""
        if self.credential_id is None:
            return self.config
        ref = self.config.credential_ref or AgentSoulDifyToolCredentialRef()
        return self.config.model_copy(update={"credential_ref": ref.model_copy(update={"id": self.credential_id})})


class TemporaryExecutionPlan(BaseModel):
    """Reference-only input to the temporary runtime, detached from Parent scratch state.

    Knowledge DTOs contain only resolved filters for the selected knowledge sources.
    Tool credentials, request layers, free-form config files, notes, prompts,
    conversations, memory, and workflow variables are absent by construction.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    model: AgentBackendModelConfig
    source_model_provider: str
    invoke_from: InvokeFrom
    agent_mode: DifyExecutionContextAgentMode
    connection_context: ConnectionExecutionContext | None
    workflow_id: str | None
    node_id: str | None
    tools: tuple[InheritedToolGrant, ...]
    knowledge: DifyKnowledgeBaseLayerConfig | None
    knowledge_fs: DifyKnowledgeFsLayerConfig | None
    knowledge_spaces: tuple[AgentKnowledgeSpaceConfig, ...]
    shell: DifyShellLayerConfig
    skills: tuple[TemporarySkillAsset, ...]
    skill_descriptions: tuple[DifyConfigSkillConfig, ...]


_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def capture_temporary_configuration(
    *,
    configuration_id: str,
    configuration_kind: str,
    soul: AgentSoulConfig,
    model: AgentBackendModelConfig,
    invoke_from: InvokeFrom,
    agent_mode: DifyExecutionContextAgentMode,
    connection_context: ConnectionExecutionContext | None,
    workflow_id: str | None = None,
    node_id: str | None = None,
    tools: tuple[InheritedToolGrant, ...],
    knowledge: DifyKnowledgeBaseLayerConfig | None,
    knowledge_fs: DifyKnowledgeFsLayerConfig | None,
    shell: DifyShellLayerConfig,
    config: DifyConfigLayerConfig,
    runtime_skills: list[DifyConfigSkillConfig],
) -> TemporaryCallConfiguration | None:
    """Build a private immutable description from exactly the inputs of the trusted Parent builder.

    The caller supplies the resolved tool and skill grants from the same build.
    No I/O occurs here. Opt-out stores no temporary execution data.
    """
    if not soul.allow_temporary_agents or soul.model is None:
        return None
    archives = {skill.name: skill.archive_id for skill in runtime_skills if isinstance(skill, ResolvedRuntimeSkill)}
    archives.update({skill.name: skill.file_id for skill in soul.config_skills if not skill.is_missing})
    visible_skills = tuple(skill for skill in config.skills if skill.name in archives)
    planned = TemporaryExecutionPlan(
        model=model,
        source_model_provider=soul.model.model_provider,
        invoke_from=invoke_from,
        agent_mode=agent_mode,
        connection_context=connection_context,
        workflow_id=workflow_id,
        node_id=node_id,
        tools=tools,
        knowledge=knowledge,
        knowledge_fs=knowledge_fs,
        knowledge_spaces=tuple(soul.knowledge.spaces),
        # A difyctl PAT is scoped to the originating Agent run.
        shell=shell.model_copy(update={"difyctl_token": None}),
        skills=tuple(TemporarySkillAsset(name=skill.name, archive_id=archives[skill.name]) for skill in visible_skills),
        skill_descriptions=visible_skills,
    )
    serialized = planned.model_dump(mode="json", exclude={"shell": {"difyctl_token"}})
    return TemporaryCallConfiguration(configuration_id, configuration_kind, _JSON_OBJECT.validate_python(serialized))


def _capture_cipher(secret: bytes) -> AESSIV:
    if not secret:
        raise ValueError("Temporary configuration key is unavailable")
    return AESSIV(hmac.digest(secret, b"dify:agent-call:temporary-configuration:v1", "sha512"))


def _capture_scope(capture: TemporaryCallConfiguration, tenant_id: str, source_run_id: str) -> list[bytes]:
    return [
        value.encode() for value in (tenant_id, source_run_id, capture.configuration_id, capture.configuration_kind)
    ]


def seal_temporary_configuration(
    capture: TemporaryCallConfiguration | None,
    *,
    secret: bytes,
    tenant_id: str,
    source_run_id: str,
) -> TemporaryCallConfiguration | None:
    """Protect inherited settings at rest before writing any durable Parent authority.

    Authenticated, deterministic sealing gives the same registration payload on a
    faithful launch replay. The original Parent-run scope separates other uses of
    the same effective settings and binds them to the tenant and version.
    """
    if capture is None:
        return None
    plaintext = json.dumps(capture.data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    sealed = _capture_cipher(secret).encrypt(plaintext.encode(), _capture_scope(capture, tenant_id, source_run_id))
    return TemporaryCallConfiguration(
        capture.configuration_id, capture.configuration_kind, {"sealed": urlsafe_b64encode(sealed).decode()}
    )


def open_temporary_configuration(
    capture: TemporaryCallConfiguration,
    *,
    secret: bytes,
    tenant_id: str,
    source_run_id: str,
) -> TemporaryExecutionPlan:
    """Read only the exact authenticated plan selected in the durable dispatch permit."""
    value = capture.data.get("sealed")
    if not isinstance(value, str):
        raise ValueError("Temporary configuration is unavailable")
    try:
        plaintext = _capture_cipher(secret).decrypt(
            b64decode(value, altchars=b"-_", validate=True), _capture_scope(capture, tenant_id, source_run_id)
        )
        return TemporaryExecutionPlan.model_validate_json(plaintext)
    except (InvalidTag, ValueError) as exc:
        raise ValueError("Temporary configuration is unavailable") from exc
