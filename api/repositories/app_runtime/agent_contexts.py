"""Tenant-scoped SQL persistence for Chatflow AgentLoop context snapshots."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.agent_context import ConversationAgentContext
from services.app_runtime import Run, RunConflictError


@dataclass(frozen=True, slots=True)
class AgentContextRecord:
    """Plain value record returned by SQLAgentContextStore (never leaks ORM models)."""

    context_id: str
    epoch: int
    system_prompt_sha256: str
    canonical_tools_digest: str
    entries_json: bytes
    committed_entry_count: int
    estimated_tokens: int


@dataclass(frozen=True, slots=True)
class AgentSandboxStateRecord:
    """Persisted sandbox hibernation metadata for a Chatflow AgentLoop context."""

    sandbox_state_key: str | None
    sandbox_status: str


@dataclass
class SQLAgentContextStore:
    """Repository owning conversation-scoped AgentLoop context persistence.

    Concurrency contract:
    - All reads and writes filter by ``(tenant_id, app_id, conversation_id, context_id)``.
    - Updates guard against ``expected_epoch`` via conditional ``UPDATE`` so concurrent
      writers cannot silently overwrite a newer compaction epoch.
    """

    _sessions: sessionmaker[Session]

    def load(
        self,
        *,
        run: Run,
        conversation_id: str,
        context_id: str,
    ) -> AgentContextRecord | None:
        """Load the latest persisted context snapshot for the conversation namespace."""
        if not conversation_id or not context_id:
            return None
        with self._sessions() as session:
            row = session.scalar(
                select(ConversationAgentContext).where(
                    ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    ConversationAgentContext.app_id == run.revision.app_id,
                    ConversationAgentContext.conversation_id == conversation_id,
                    ConversationAgentContext.context_id == context_id,
                )
            )
            if row is None:
                return None
            return AgentContextRecord(
                context_id=row.context_id,
                epoch=row.epoch,
                system_prompt_sha256=row.system_prompt_sha256,
                canonical_tools_digest=row.canonical_tools_digest,
                entries_json=row.entries_json.encode("utf-8"),
                committed_entry_count=row.committed_entry_count,
                estimated_tokens=row.estimated_tokens,
            )

    def save(
        self,
        *,
        run: Run,
        conversation_id: str,
        context_id: str,
        epoch: int,
        expected_epoch: int,
        system_prompt_sha256: str,
        canonical_tools_digest: str,
        entries_json: bytes,
        committed_entry_count: int,
        estimated_tokens: int,
        message_id: str | None = None,
    ) -> None:
        """Insert or conditionally update the conversation's AgentLoop context ledger.

        Raises:
            ValueError: If identifiers are missing or ``entries_json`` is invalid UTF-8.
            RunConflictError: If a concurrent writer already advanced the context epoch.
        """
        if not conversation_id or not context_id:
            raise ValueError("conversation_id and context_id are required")
        entries_text = entries_json.decode("utf-8")
        now = naive_utc_now()
        with self._sessions() as session:
            existing_id = session.scalar(
                select(ConversationAgentContext.id).where(
                    ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    ConversationAgentContext.app_id == run.revision.app_id,
                    ConversationAgentContext.conversation_id == conversation_id,
                    ConversationAgentContext.context_id == context_id,
                )
            )
            if existing_id is None:
                row = ConversationAgentContext(
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    conversation_id=conversation_id,
                    context_id=context_id,
                    epoch=epoch,
                    system_prompt_sha256=system_prompt_sha256,
                    canonical_tools_digest=canonical_tools_digest,
                    entries_json=entries_text,
                    committed_entry_count=committed_entry_count,
                    estimated_tokens=estimated_tokens,
                    last_message_id=message_id or None,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                try:
                    session.commit()
                except IntegrityError as exc:
                    session.rollback()
                    raise RunConflictError("Concurrent AgentLoop context creation conflict") from exc
                return

            result = session.execute(
                update(ConversationAgentContext)
                .where(
                    ConversationAgentContext.id == existing_id,
                    ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    ConversationAgentContext.epoch == expected_epoch,
                )
                .values(
                    epoch=epoch,
                    system_prompt_sha256=system_prompt_sha256,
                    canonical_tools_digest=canonical_tools_digest,
                    entries_json=entries_text,
                    committed_entry_count=committed_entry_count,
                    estimated_tokens=estimated_tokens,
                    last_message_id=message_id or None,
                    updated_at=now,
                )
            )
            if result.rowcount == 0:
                session.rollback()
                raise RunConflictError("Stale AgentLoop context epoch")
            session.commit()

    def load_sandbox_state(
        self,
        *,
        run: Run,
        conversation_id: str,
        context_id: str,
    ) -> AgentSandboxStateRecord | None:
        if not conversation_id or not context_id:
            return None
        with self._sessions() as session:
            row = session.scalar(
                select(ConversationAgentContext).where(
                    ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    ConversationAgentContext.app_id == run.revision.app_id,
                    ConversationAgentContext.conversation_id == conversation_id,
                    ConversationAgentContext.context_id == context_id,
                )
            )
            if row is None:
                return None
            return AgentSandboxStateRecord(
                sandbox_state_key=row.sandbox_state_key,
                sandbox_status=row.sandbox_status,
            )

    def save_sandbox_state(
        self,
        *,
        run: Run,
        conversation_id: str,
        context_id: str,
        sandbox_state_key: str | None,
        sandbox_status: str,
    ) -> None:
        if not conversation_id or not context_id:
            return
        now = naive_utc_now()
        with self._sessions() as session:
            existing_id = session.scalar(
                select(ConversationAgentContext.id).where(
                    ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    ConversationAgentContext.app_id == run.revision.app_id,
                    ConversationAgentContext.conversation_id == conversation_id,
                    ConversationAgentContext.context_id == context_id,
                )
            )
            if existing_id is None:
                row = ConversationAgentContext(
                    tenant_id=run.revision.tenant_id,
                    app_id=run.revision.app_id,
                    conversation_id=conversation_id,
                    context_id=context_id,
                    sandbox_state_key=sandbox_state_key,
                    sandbox_status=sandbox_status,
                    sandbox_last_active_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
                else:
                    return
                existing_id = session.scalar(
                    select(ConversationAgentContext.id).where(
                        ConversationAgentContext.tenant_id == run.revision.tenant_id,
                        ConversationAgentContext.app_id == run.revision.app_id,
                        ConversationAgentContext.conversation_id == conversation_id,
                        ConversationAgentContext.context_id == context_id,
                    )
                )
            if existing_id is not None:
                session.execute(
                    update(ConversationAgentContext)
                    .where(
                        ConversationAgentContext.id == existing_id,
                        ConversationAgentContext.tenant_id == run.revision.tenant_id,
                    )
                    .values(
                        sandbox_state_key=sandbox_state_key,
                        sandbox_status=sandbox_status,
                        sandbox_last_active_at=now,
                        updated_at=now,
                    )
                )
                session.commit()
