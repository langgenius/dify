"""Portable Agent package DTOs and workspace-sensitive value filtering."""

from __future__ import annotations

import hashlib
from typing import Any, Final, Literal, Self, TypedDict

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator, with_config

from core.plugin.entities.plugin import PluginDependency
from models.agent import Agent
from models.agent_config_entities import AgentSoulConfig
from services.entities.dsl_entities import AppDslHeader
from services.entities.site_dsl import SiteDsl

AGENT_PACKAGE_SCHEMA_VERSION = 1
AGENT_PACKAGE_REF_KEY = "package_ref"
AGENT_NODE_JOB_DSL_KEY = "agent_job"


@with_config(ConfigDict(extra="allow"))
class AgentNodeBindingDict(TypedDict, total=False):
    """The ``agent_binding`` payload a workflow graph carries for one Dify Agent node.

    A portable export stores the package reference so the importer can rebuild the binding;
    a persisted graph stores the resolved agent and snapshot instead.
    """

    binding_type: str
    agent_id: str
    current_snapshot_id: str
    package_ref: str


@with_config(ConfigDict(extra="allow"))
class AgentNodeDataDict(TypedDict, total=False):
    """The ``data`` payload one Dify Agent node carries inside a workflow graph.

    ``type``/``version``/``agent_node_kind`` mirror the identification contract of
    :func:`domain.workflow.agent_node.is_dify_agent_node_data` (``BuiltinNodeTypes.AGENT``,
    ``AGENT_NODE_VERSION``, ``AGENT_NODE_KIND``); ``agent_binding`` and ``agent_job``
    are the portable fields this module's export/import helpers read and rewrite.
    """

    type: str
    version: str
    agent_node_kind: str
    agent_binding: AgentNodeBindingDict
    agent_job: dict[str, object]


@with_config(ConfigDict(extra="allow"))
class AgentNodeGraphNodeDict(TypedDict):
    """One workflow graph node whose ``data`` may carry an :class:`AgentNodeBindingDict`."""

    id: str
    data: AgentNodeDataDict


@with_config(ConfigDict(extra="allow"))
class AgentNodeGraphEdgeDict(TypedDict, total=False):
    """One workflow graph edge shared by every node type."""

    source: str
    target: str


@with_config(ConfigDict(extra="allow"))
class AgentNodeGraphDict(TypedDict):
    """The workflow graph envelope the portable-package helpers read Agent nodes from."""

    nodes: list[AgentNodeGraphNodeDict]
    edges: list[AgentNodeGraphEdgeDict]


_AGENT_NODE_GRAPH_ADAPTER = TypeAdapter(AgentNodeGraphDict)


def parse_agent_node_graph(value: object) -> AgentNodeGraphDict:
    """Validate the graph envelope while preserving fields owned by other node types."""

    return _AGENT_NODE_GRAPH_ADAPTER.validate_python(value)


class AgentPackageMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    role: str = ""
    icon_type: str | None = None
    icon: str | None = None
    icon_background: str | None = None


class AgentPackageOmittedAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["skill", "file"]
    name: str
    size: int | None = None
    hash: str | None = None
    mime_type: str | None = None


class AgentPackageWorkspaceSkill(BaseModel):
    """Workspace Skill binding represented without source-workspace identifiers."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    display_name: str = ""
    description: str = ""
    priority: int = Field(ge=0)


class AgentPackage(BaseModel):
    """One portable Agent Soul with display metadata and omitted asset hints."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    metadata: AgentPackageMetadata
    soul: AgentSoulConfig
    omitted_assets: list[AgentPackageOmittedAsset] = Field(default_factory=list)
    workspace_skills: list[AgentPackageWorkspaceSkill] = Field(default_factory=list)


class AgentAppReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_ref: str = Field(min_length=1)


class AgentAppDsl(BaseModel):
    """The existing standalone Agent App DSL, also stored as archive app.yaml."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    kind: Literal["app"]
    app: dict[str, Any]
    site: SiteDsl | None = None
    agent: AgentAppReference
    agent_packages: dict[str, AgentPackage]
    dependencies: list[PluginDependency] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_agent_app(self) -> Self:
        if self.app.get("mode") != "agent":
            raise ValueError("Agent App DSL requires app.mode=agent")
        if not isinstance(self.app.get("name"), str) or not self.app["name"]:
            raise ValueError("Agent App DSL requires an app name")
        if set(self.agent_packages) != {self.agent.package_ref}:
            raise ValueError("Agent App DSL must contain exactly the referenced Agent package")
        return self

    @property
    def package(self) -> AgentPackage:
        return self.agent_packages[self.agent.package_ref]

    def to_yaml_data(self) -> dict[str, Any]:
        """Serialize the standalone DSL, omitting only an absent Site."""
        return self.model_dump(mode="json", exclude={"site"} if self.site is None else None)


def make_agent_app_dsl(
    app_data: AppDslHeader,
    *,
    package_ref: str,
    packages: dict[str, AgentPackage],
    dependencies: list[PluginDependency],
) -> AgentAppDsl:
    """Assemble a standalone Agent DSL from detached header and portable packages.

    The source header remains unchanged if the export later rewrites its icons.
    """
    return AgentAppDsl(
        version=app_data["version"],
        kind=app_data["kind"],
        app=dict(app_data["app"]),
        agent=AgentAppReference(package_ref=package_ref),
        agent_packages=packages,
        dependencies=dependencies,
    )


def make_agent_yaml_dsl(
    app_data: AppDslHeader,
    *,
    site: SiteDsl | None,
    metadata: AgentPackageMetadata,
    soul: AgentSoulConfig,
    workspace_skills: list[AgentPackageWorkspaceSkill],
) -> AgentAppDsl:
    """Build the YAML-only standalone Agent DSL from detached source values.

    No file payload is included; portable Soul references and their omission
    hints are produced by the existing package policy. Dependency resolution
    remains the caller's responsibility after its persistence read ends.
    """
    package_ref = "agent_1"
    package = make_portable_agent_package_from_metadata(metadata, soul, workspace_skills)
    app = make_agent_app_dsl(app_data, package_ref=package_ref, packages={package_ref: package}, dependencies=[])
    app.site = site
    return app


def portable_ref(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode()).hexdigest()[:16]
    return f"{prefix}-{digest}"


# What a secret's name contains once written without "-" and "_".
_SECRET_NAMES: Final = (
    "credential", "secret", "password", "apikey", "authorization",
    "accesstoken", "refreshtoken", "authtoken", "bearertoken",
)  # fmt: skip
# Model and paging settings named after a token that is no secret.
_PLAIN_TOKENS: Final = frozenset({
    "bostoken", "eostoken", "maxtoken", "mintoken", "nextpagetoken", "padtoken", "pagetoken", "stoptoken", "unktoken",
})  # fmt: skip


def is_sensitive_name(key: str) -> bool:
    name = key.lower().replace("-", "").replace("_", "")
    if name in _PLAIN_TOKENS:
        return False
    # Every other "..._token" is taken for a secret; a count is "..._tokens".
    return name.endswith("token") or any(part in name for part in _SECRET_NAMES) or key.lower().endswith("file_id")


def strip_sensitive_values(value: Any) -> Any:
    """Remove nested credential, secret, and uploaded-file locators."""

    if isinstance(value, list):
        return [strip_sensitive_values(item) for item in value]
    if not isinstance(value, dict):
        return value

    result: dict[str, Any] = {}
    for key, item in value.items():
        result[key] = None if is_sensitive_name(key) else strip_sensitive_values(item)
    return result


def make_portable_agent_soul(agent_soul: AgentSoulConfig) -> AgentSoulConfig:
    """Return an Agent Soul without workspace-local credentials or identities.

    Resource references are intentionally preserved. Container formats decide
    whether to omit their payloads, as YAML DSL does, or remap them to
    package-local identifiers, as Roster packages do.
    """

    soul_data = agent_soul.model_dump(mode="json")

    if soul_data.get("model"):
        soul_data["model"]["credential_ref"] = None

    for tool in soul_data.get("tools", {}).get("dify_tools", []):
        tool["credential_type"] = "unauthorized"
        tool["credential_ref"] = None
        tool["runtime_parameters"] = strip_sensitive_values(tool.get("runtime_parameters", {}))

    for tool in soul_data.get("tools", {}).get("cli_tools", []):
        env = tool.get("env") or {}
        env["secret_refs"] = [
            {
                key: secret_ref.get(key)
                for key in ("name", "key", "env_name", "variable", "type", "provider")
                if secret_ref.get(key) is not None
            }
            for secret_ref in env.get("secret_refs", [])
        ]
        tool["env"] = env

    soul_data.setdefault("env", {})["secret_refs"] = [
        {
            key: secret_ref.get(key)
            for key in ("name", "key", "env_name", "variable", "type", "provider")
            if secret_ref.get(key) is not None
        }
        for secret_ref in soul_data.get("env", {}).get("secret_refs", [])
    ]

    for contact in soul_data.get("human", {}).get("contacts", []):
        for key in ("id", "contact_id", "human_id", "tenant_id"):
            contact[key] = None

    return AgentSoulConfig.model_validate(soul_data)


def make_portable_agent_package(
    agent: Agent,
    agent_soul: AgentSoulConfig,
    workspace_skills: list[AgentPackageWorkspaceSkill] | None = None,
    *,
    include_assets: bool = False,
) -> AgentPackage:
    """Return a portable package for YAML, clipboard, or an asset-bearing archive.

    Archives preserve package-local references to included assets; standalone
    YAML and clipboard exports mark resources missing because they omit payloads.
    """

    return make_portable_agent_package_from_metadata(
        agent_package_metadata(agent), agent_soul, workspace_skills, include_assets=include_assets
    )


def agent_package_metadata(agent: Agent) -> AgentPackageMetadata:
    """Project a loaded Agent's display fields without retaining the ORM object."""
    icon_type = agent.icon_type.value if agent.icon_type is not None else None
    return AgentPackageMetadata(
        name=agent.name,
        description=agent.description or "",
        role=agent.role or "",
        icon_type=icon_type,
        icon=agent.icon,
        icon_background=agent.icon_background,
    )


def make_portable_agent_package_from_metadata(
    metadata: AgentPackageMetadata,
    agent_soul: AgentSoulConfig,
    workspace_skills: list[AgentPackageWorkspaceSkill] | None = None,
    *,
    include_assets: bool = False,
) -> AgentPackage:
    """Build a portable package from detached metadata and the selected Soul.

    Preserve package-local assets only for asset-bearing exports. Return a new
    package so rewriting archive icons cannot mutate the supplied metadata.
    """

    portable_soul = make_portable_agent_soul(agent_soul)
    omitted_assets = [
        AgentPackageOmittedAsset(
            kind="skill",
            name=item.name,
            size=item.size,
            hash=item.hash,
            mime_type=item.mime_type,
        )
        for item in agent_soul.config_skills
        if not include_assets or item.is_missing
    ]
    omitted_assets.extend(
        AgentPackageOmittedAsset(
            kind="file",
            name=item.name,
            size=item.size,
            hash=item.hash,
            mime_type=item.mime_type,
        )
        for item in agent_soul.config_files
        if not include_assets or item.is_missing
    )
    for skill_ref in portable_soul.config_skills:
        if not include_assets or skill_ref.is_missing:
            skill_ref.file_id = ""
            skill_ref.is_missing = True
    for file_ref in portable_soul.config_files:
        if not include_assets or file_ref.is_missing:
            file_ref.file_id = ""
            file_ref.is_missing = True
    return AgentPackage(
        metadata=metadata.model_copy(deep=True),
        soul=portable_soul,
        omitted_assets=omitted_assets,
        workspace_skills=workspace_skills or [],
    )
