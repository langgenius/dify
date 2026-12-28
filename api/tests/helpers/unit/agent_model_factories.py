"""Model factories used by Agent repository and application-flow tests."""

from uuid import uuid4

from sqlalchemy.orm import Session

from models.account import Account
from models.agent import Agent, AgentConfigSnapshot, AgentKind, AgentScope, AgentSource, AgentStatus
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource, ConversationStatus
from models.model import App, AppMode, Conversation
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill, SkillVersion, SkillVersionManifest
from models.tools import ToolFile
from models.workflow import Workflow
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_workflow


def agent_soul_with_model() -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "model": {
                "plugin_id": "langgenius/openai/openai",
                "model_provider": "openai",
                "model": "gpt-4o",
            }
        }
    )


def make_test_agent(
    *,
    agent_id: str = "agent-1",
    tenant_id: str = "tenant-1",
    name: str = "Researcher",
    scope: AgentScope = AgentScope.ROSTER,
    source: AgentSource = AgentSource.ROSTER,
    app_id: str | None = None,
) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id=tenant_id,
        name=name,
        description="desc",
        role="assistant",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=scope,
        source=source,
        app_id=app_id,
        status=AgentStatus.ACTIVE,
        created_by="account-1",
        updated_by="account-1",
    )


def make_test_agent_snapshot(
    *,
    snapshot_id: str = "snapshot-1",
    tenant_id: str = "tenant-1",
    agent_id: str = "agent-1",
    version: int = 1,
    agent_soul: AgentSoulConfig | None = None,
) -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id=snapshot_id,
        tenant_id=tenant_id,
        agent_id=agent_id,
        version=version,
        config_snapshot=agent_soul or agent_soul_with_model(),
        created_by="account-1",
    )


def add_bound_workspace_skill(
    session: Session, *, agent: Agent, snapshot_id: str | None, name: str, size: int = 123, priority: int = 0
) -> ToolFile:
    """Stage a published Skill and its binding, using None for the Agent draft. Return its file for storage tests."""
    file = ToolFile(
        tenant_id=agent.tenant_id,
        user_id="account-1",
        conversation_id=None,
        file_key=f"tools/{name}.zip",
        mimetype="application/zip",
        name=f"{name}.zip",
        size=size,
    )
    skill = Skill(
        id=str(uuid4()),
        tenant_id=agent.tenant_id,
        name=name,
        display_name=name,
        description="Unpublished changes",
        latest_published_version_id=str(uuid4()),
    )
    version = SkillVersion(
        id=skill.latest_published_version_id,
        skill_id=skill.id,
        version_number=1,
        manifest=SkillVersionManifest(files=[], name=name, description="Published description"),
        archive_tool_file_id=file.id,
        archive_size=size,
        hash_code=f"hash-{name}",
    )
    binding = (
        AgentSkillBinding(tenant_id=agent.tenant_id, agent_id=agent.id, skill_id=skill.id, priority=priority)
        if snapshot_id is None
        else AgentSkillBindingSnapshot(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            skill_id=skill.id,
            priority=priority,
            config_snapshot_id=snapshot_id,
        )
    )
    session.add_all([skill, version, file, binding])
    return file


def make_test_agent_conversation(
    *, conversation_id: str = "conversation-1", account_id: str = "account-1"
) -> Conversation:
    return make_conversation(
        conversation_id=conversation_id,
        mode=AppMode.AGENT_CHAT,
        name="Debug",
        inputs={},
        override_model_configs="{}",
        summary="",
        introduction="",
        system_instruction="",
        status=ConversationStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=account_id,
        dialogue_count=0,
    )


def make_test_agent_workflow(
    *, workflow_id: str = "workflow-1", tenant_id: str = "tenant-1", app_id: str = "app-1"
) -> Workflow:
    return make_workflow(workflow_id=workflow_id, tenant_id=tenant_id, app_id=app_id)


def make_test_agent_app(
    *,
    app_id: str = "app-1",
    tenant_id: str = "tenant-1",
    name: str = "Agent App",
    mode: AppMode = AppMode.AGENT_CHAT,
) -> App:
    return make_app(
        app_id=app_id,
        tenant_id=tenant_id,
        name=name,
        mode=mode,
        icon="🤖",
        icon_background="#fff",
        enable_site=False,
        created_by="account-1",
    )


def make_test_agent_account(*, account_id: str = "account-1") -> Account:
    return make_account(account_id=account_id, name="Agent Tester", email=f"{account_id}@example.com")
