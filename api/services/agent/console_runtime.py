"""Adapt Console Agent chat and Build chat finalization to the runtime engine."""

from collections.abc import Callable, Iterable, Mapping
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom
from machinery.context import RequestContext
from models.account import Account
from models.agent import AgentConfigDraftType
from models.model import App
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_debug_conversations import (
    find_current_agent_preview_conversation,
    get_or_create_agent_debug_conversation,
    stage_agent_preview_rotation,
)
from repositories.agent.agent_runtime_app import resolve_agent_runtime_app
from repositories.app.console_repository import console_app_actor
from services.agent.agent_app_contracts import AgentAppNotFoundError


class AgentConsoleConversationMissingError(Exception):
    """The supplied conversation does not identify the account's selected debug session."""


class AgentConsolePreviewDisabledError(Exception):
    """The deployment does not allow Agent preview runs."""


class AgentConsoleBlockingUnsupportedError(Exception):
    """Agent App generation does not support explicitly requested blocking responses."""


class _GenerateAgentChat(Protocol):
    def __call__(
        self,
        *,
        app_model: App,
        user: Account,
        args: Mapping[str, object],
        invoke_from: InvokeFrom,
        session: Session,
        streaming: bool,
    ) -> Mapping[str, object] | Iterable[str]:
        """Prepare generation in the caller's session and return its output for consumption."""
        ...


class _FinalizeAgentBuildChat(Protocol):
    def __call__(
        self,
        *,
        session: Session,
        app_model: App,
        user: Account,
        conversation_id: str,
        external_trace_id: str | None = None,
    ) -> None:
        """Run finalization synchronously in the account's resolved Build conversation."""
        ...


class _CollectRetiredBindings(Protocol):
    def __call__(self, *, tenant_id: str, binding_ids: tuple[str, ...]) -> None:
        """Schedule collection of committed retired bindings in the supplied tenant."""
        ...


class AgentConsoleRuntime:
    """Own the ORM compatibility boundary for Console Agent chat and finalization."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        preview_enabled: Callable[[], bool],
        generate: _GenerateAgentChat,
        finalize_build_chat: _FinalizeAgentBuildChat,
        collect_resources: _CollectRetiredBindings,
    ) -> None:
        """Use the supplied sessions, deployment policy, and execution entry points for debug runs."""
        self._sessions = session_factory
        self._preview_enabled = preview_enabled
        self._generate = generate
        self._finalize_build_chat = finalize_build_chat
        self._collect_resources = collect_resources

    def generate_chat(
        self,
        context: RequestContext,
        agent_id: str,
        *,
        args: Mapping[str, object],
        draft_type: AgentConfigDraftType,
        conversation_id: str | None,
    ) -> Mapping[str, object] | Iterable[str]:
        """Resolve the admitted editor's debug conversation and commit generation preparation.

        Build and new Preview mappings commit before generation. A Preview's
        prior Binding is retired in the same commit and scheduled afterward.
        """
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        with self._sessions(expire_on_commit=False) as session:
            target = resolve_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise AgentAppNotFoundError
            _, app = target
            self._require_preview_enabled(draft_type)
            resolved = self._prepare_debug_conversation(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                backing_app_id=app.id,
                account_id=account_id,
                draft_type=draft_type,
                conversation_id=conversation_id,
            )
            account = console_app_actor(session, context)
            response = self._generate_chat_in_session(
                session, app=app, account=account, args=args, conversation_id=resolved
            )
            session.commit()
        return response

    def finalize_build_chat(
        self,
        context: RequestContext,
        agent_id: str,
        *,
        external_trace_id: str | None = None,
        on_conversation_resolved: Callable[[str], None] | None = None,
    ) -> None:
        """Finalize the admitted account's Build draft in its stable debug conversation.

        Raise AgentAppNotFoundError when the Agent has no available runtime App in the workspace.
        Commit the Build conversation mapping and invoke ``on_conversation_resolved`` (when
        supplied) before calling the engine so callers retain the resolved conversation ID even
        when the engine raises. Engine errors propagate.
        """
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        with self._sessions(expire_on_commit=False) as session:
            target = resolve_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise AgentAppNotFoundError
            _, app = target
            resolved = get_or_create_agent_debug_conversation(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                backing_app_id=app.id,
                account_id=account_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
            )
            account = console_app_actor(session, context)
            session.commit()
            if on_conversation_resolved is not None:
                on_conversation_resolved(resolved)
            self._finalize_build_chat(
                session=session,
                app_model=app,
                user=account,
                conversation_id=resolved,
                external_trace_id=external_trace_id,
            )

    def generate_chat_for_app(
        self,
        *,
        session: Session,
        app_model: App,
        user: Account,
        args: Mapping[str, object],
        draft_type: AgentConfigDraftType,
        conversation_id: str | None,
        blocking_requested: bool,
    ) -> Mapping[str, object] | Iterable[str]:
        """Run the legacy, App-ID console route in its admitted caller's session.

        The caller has already checked App ownership, mode, account and edit/run
        permissions. Keep the admitted App as the generation target and retain
        the backing Agent's App for debug mappings, even if their IDs differ.
        Build/Preview preparation commits before generation; the caller owns
        the generation transaction. Reject an explicit blocking response before
        creating or rotating a conversation, while retaining preview policy
        precedence over lookup and response-mode errors.

        Remove this caller-session entry point when the shared legacy console
        chat route migrates to detached admission and generation.
        """
        self._require_preview_enabled(draft_type)
        tenant_id = app_model.tenant_id
        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_model.id)
        if agent is None:
            raise AgentAppNotFoundError
        if blocking_requested:
            raise AgentConsoleBlockingUnsupportedError
        resolved = self._prepare_debug_conversation(
            session,
            tenant_id=tenant_id,
            agent_id=agent.id,
            backing_app_id=agent.backing_app_id or app_model.id,
            account_id=user.id,
            draft_type=draft_type,
            conversation_id=conversation_id,
        )
        return self._generate_chat_in_session(session, app=app_model, account=user, args=args, conversation_id=resolved)

    def _require_preview_enabled(self, draft_type: AgentConfigDraftType) -> None:
        """Reject Preview in deployments that only support the Build debug path."""
        if draft_type == AgentConfigDraftType.DRAFT and not self._preview_enabled():
            raise AgentConsolePreviewDisabledError

    def _prepare_debug_conversation(
        self,
        session: Session,
        *,
        tenant_id: str,
        agent_id: str,
        backing_app_id: str,
        account_id: str,
        draft_type: AgentConfigDraftType,
        conversation_id: str | None,
    ) -> str:
        """Commit Build/new Preview mappings and return the selected editor conversation.

        An omitted conversation starts a fresh Preview or reuses the Build
        mapping. Supplied IDs must match the selected editor's conversation.
        Rotation and retirement commit atomically; collection follows commit.
        """
        if draft_type == AgentConfigDraftType.DEBUG_BUILD:
            resolved = get_or_create_agent_debug_conversation(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                backing_app_id=backing_app_id,
                account_id=account_id,
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
            )
            session.commit()
        elif not conversation_id:
            try:
                resolved, retired_binding_id = stage_agent_preview_rotation(
                    session, tenant_id=tenant_id, agent_id=agent_id, app_id=backing_app_id, account_id=account_id
                )
                session.commit()
            except Exception:
                session.rollback()
                raise
            if retired_binding_id is not None:
                self._collect_resources(tenant_id=tenant_id, binding_ids=(retired_binding_id,))
        else:
            resolved = find_current_agent_preview_conversation(
                session, tenant_id=tenant_id, agent_id=agent_id, account_id=account_id
            )
        if resolved is None or (conversation_id and conversation_id != resolved):
            raise AgentConsoleConversationMissingError
        return resolved

    def _generate_chat_in_session(
        self,
        session: Session,
        *,
        app: App,
        account: Account,
        args: Mapping[str, object],
        conversation_id: str,
    ) -> Mapping[str, object] | Iterable[str]:
        """Prepare streaming generation against the selected conversation in the caller's session."""
        return self._generate(
            app_model=app,
            user=account,
            args={**args, "conversation_id": conversation_id},
            invoke_from=InvokeFrom.DEBUGGER,
            session=session,
            streaming=True,
        )
