"""Editor conversation persistence within a caller-owned transaction."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.agent.workspace import AgentWorkspaceNotFoundError, WorkspaceOwnerScope
from models.agent import AgentConfigDraftType, AgentDebugConversation, AgentWorkspaceOwnerType
from models.enums import ConversationFromSource, ConversationStatus, InvokeFrom
from models.model import AppMode, Conversation, Message
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository


def create_agent_debug_conversation(session: Session, *, app_id: str, account_id: str) -> str:
    """Flush a new editor conversation for the resolved App in the caller's transaction."""

    conversation = Conversation(
        app_id=app_id,
        app_model_config_id=None,
        model_provider=None,
        model_id="",
        override_model_configs=None,
        mode=AppMode.AGENT,
        name="Agent Debugging Conversation",
        _inputs={},
        introduction="",
        system_instruction="",
        system_instruction_tokens=0,
        status=ConversationStatus.NORMAL,
        invoke_from=InvokeFrom.DEBUGGER,
        from_source=ConversationFromSource.CONSOLE,
        from_end_user_id=None,
        from_account_id=account_id,
    )
    session.add(conversation)
    session.flush()
    return conversation.id


def get_or_create_agent_debug_conversation(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    backing_app_id: str,
    account_id: str,
    draft_type: AgentConfigDraftType,
) -> str:
    """Reuse a valid editor conversation or flush a replacement for the resolved App."""
    mapping = _find_debug_mapping(
        session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, draft_type=draft_type
    )
    if mapping is not None:
        conversation_id = session.scalar(
            select(Conversation.id).where(
                Conversation.id == mapping.conversation_id,
                Conversation.app_id == backing_app_id,
                Conversation.from_source == ConversationFromSource.CONSOLE,
                Conversation.from_account_id == account_id,
                Conversation.is_deleted.is_(False),
            )
        )
        if conversation_id:
            return conversation_id

        mapping.conversation_id = create_agent_debug_conversation(
            session,
            app_id=backing_app_id,
            account_id=account_id,
        )
        mapping.app_id = backing_app_id
        session.flush()
        return mapping.conversation_id

    conversation_id = create_agent_debug_conversation(
        session,
        app_id=backing_app_id,
        account_id=account_id,
    )
    session.add(
        AgentDebugConversation(
            tenant_id=tenant_id,
            agent_id=agent_id,
            app_id=backing_app_id,
            account_id=account_id,
            draft_type=draft_type,
            conversation_id=conversation_id,
        )
    )
    session.flush()
    return conversation_id


def find_current_agent_preview_conversation(
    session: Session, *, tenant_id: str, agent_id: str, account_id: str
) -> str | None:
    """Read the editor's current live Preview conversation without creating one."""
    return session.scalar(
        select(Conversation.id)
        .join(AgentDebugConversation, AgentDebugConversation.conversation_id == Conversation.id)
        .where(
            AgentDebugConversation.tenant_id == tenant_id,
            AgentDebugConversation.agent_id == agent_id,
            AgentDebugConversation.account_id == account_id,
            AgentDebugConversation.draft_type == AgentConfigDraftType.DRAFT,
            AgentDebugConversation.app_id == Conversation.app_id,
            Conversation.from_source == ConversationFromSource.CONSOLE,
            Conversation.from_account_id == account_id,
            Conversation.is_deleted.is_(False),
        )
    )


def stage_agent_preview_rotation(
    session: Session, *, tenant_id: str, agent_id: str, app_id: str, account_id: str
) -> tuple[str, str | None]:
    """Stage a fresh Preview and retire its exact prior participant in the same transaction.

    The caller supplies a resolved runtime App and rolls back on failure.
    Return the new Conversation ID and an optional retired Binding ID for post-commit collection.
    """
    conversation_id = create_agent_debug_conversation(session, app_id=app_id, account_id=account_id)
    mapping = _find_debug_mapping(
        session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id, draft_type=AgentConfigDraftType.DRAFT
    )
    retired_binding_id = None
    if mapping is None:
        session.add(
            AgentDebugConversation(
                tenant_id=tenant_id,
                agent_id=agent_id,
                app_id=app_id,
                account_id=account_id,
                draft_type=AgentConfigDraftType.DRAFT,
                conversation_id=conversation_id,
            )
        )
    else:
        retired_binding_id = _retire_prior_preview_binding(session, mapping=mapping, replacement_app_id=app_id)
        mapping.app_id = app_id
        mapping.conversation_id = conversation_id
    session.flush()
    return conversation_id, retired_binding_id


def _find_debug_mapping(
    session: Session, *, tenant_id: str, agent_id: str, account_id: str, draft_type: AgentConfigDraftType
) -> AgentDebugConversation | None:
    """Read the exact editor and surface mapping in the caller's transaction."""
    return session.scalar(
        select(AgentDebugConversation).where(
            AgentDebugConversation.tenant_id == tenant_id,
            AgentDebugConversation.agent_id == agent_id,
            AgentDebugConversation.account_id == account_id,
            AgentDebugConversation.draft_type == draft_type,
        )
    )


def _retire_prior_preview_binding(
    session: Session, *, mapping: AgentDebugConversation, replacement_app_id: str
) -> str | None:
    """Stage retirement only for the mapped Conversation's exact active Binding and Agent."""
    if not mapping.conversation_id:
        return None
    prior_app_id = mapping.app_id or replacement_app_id
    conversation = session.scalar(
        select(Conversation).where(
            Conversation.id == mapping.conversation_id,
            Conversation.app_id == prior_app_id,
            Conversation.from_source == ConversationFromSource.CONSOLE,
            Conversation.from_account_id == mapping.account_id,
            Conversation.is_deleted.is_(False),
        )
    )
    if conversation is None or conversation.agent_workspace_binding_id is None:
        return None

    workspaces = AgentWorkspaceRepository(session=session)
    binding_id = conversation.agent_workspace_binding_id
    binding = workspaces.get_active_binding(
        tenant_id=mapping.tenant_id,
        binding_id=binding_id,
        expected_owner_scope=WorkspaceOwnerScope(
            tenant_id=mapping.tenant_id,
            app_id=prior_app_id,
            owner_type=AgentWorkspaceOwnerType.CONVERSATION,
            owner_id=conversation.id,
        ),
    )
    if binding is None or binding.agent_id != mapping.agent_id:
        raise AgentWorkspaceNotFoundError("Agent debug Conversation participant Binding is unavailable")
    retired_id = workspaces.retire_binding(tenant_id=mapping.tenant_id, binding_id=binding_id)
    if retired_id is None:
        raise AgentWorkspaceNotFoundError("Agent debug Conversation participant Binding is unavailable")
    return retired_id


def count_agent_debug_conversation_messages(session: Session, *, conversation_id: str) -> int:
    """Count messages for a conversation the caller has already resolved in its owner scope."""
    return session.scalar(select(func.count(Message.id)).where(Message.conversation_id == conversation_id)) or 0
