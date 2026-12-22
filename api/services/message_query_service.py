"""Message queries returning complete, detached records."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from pydantic import JsonValue

from services.entities.message_entities import (
    ConsoleMessageRecord,
    MessageAccount,
    MessageActor,
    MessageFileProjection,
    MessageFileRecord,
    MessageFileReference,
    MessageInputValue,
    MessagePage,
    MessageRecord,
    MessageSource,
)
from services.installed_app_access_service import InstalledAppRef


class MessageNotChatAppError(Exception):
    pass


class MessageQueryStore(Protocol):
    def get_message_page(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        actor: MessageActor,
        conversation_id: str,
        first_id: str | None,
        limit: int,
        installed_app: InstalledAppRef | None,
    ) -> MessagePage[MessageSource[MessageRecord]]: ...

    def get_console_message_page(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        conversation_id: str,
        first_id: str | None,
        limit: int,
    ) -> MessagePage[MessageSource[ConsoleMessageRecord]]: ...

    def get_console_message(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        message_id: str,
        require_owner: bool = False,
    ) -> MessageSource[ConsoleMessageRecord]: ...


class MessageFiles(Protocol):
    def resolve(
        self,
        *,
        tenant_id: str,
        inputs: dict[str, MessageInputValue],
        answer: str,
        files: Sequence[MessageFileReference],
    ) -> MessageFileProjection: ...


class MessageExtraContents(Protocol):
    def get_by_message_ids(self, message_ids: Sequence[str]) -> list[list[dict[str, JsonValue]]]: ...


class AgentReplyFiles(Protocol):
    """Resolve only direct, completed output files for the authorized message sender."""

    def reply_files(
        self, *, tenant_id: str, app_id: str, conversation_id: str, actor: MessageActor, message_ids: tuple[str, ...]
    ) -> dict[str, list[MessageFileRecord]]: ...


class MessageQueryService:
    def __init__(
        self,
        *,
        messages: MessageQueryStore,
        files: MessageFiles,
        extra_contents: MessageExtraContents,
        reply_files: AgentReplyFiles | None = None,
    ) -> None:
        self._messages: MessageQueryStore = messages
        self._files: MessageFiles = files
        self._extra_contents: MessageExtraContents = extra_contents
        self._reply_files = reply_files

    def get_page(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        actor: MessageActor,
        conversation_id: str,
        first_id: str | None,
        limit: int,
        installed_app: InstalledAppRef | None = None,
    ) -> MessagePage[MessageRecord]:
        """Read an actor's conversation; installed_app rechecks Explore ownership.

        Web and Service API pass no installation. A missing first_id reads the
        latest page, presented oldest first within that page.
        """
        if installed_app is not None and installed_app.app_mode not in {"chat", "agent-chat", "advanced-chat"}:
            raise MessageNotChatAppError(f"Installed app {installed_app.id} is not a chat app.")
        page = self._messages.get_message_page(
            app_id=app_id,
            app_owner_tenant_id=app_owner_tenant_id,
            actor=actor,
            conversation_id=conversation_id,
            first_id=first_id,
            limit=limit,
            installed_app=installed_app,
        )
        return self._render_page(
            page, tenant_id=app_owner_tenant_id, app_id=app_id, actor=actor, conversation_id=conversation_id
        )

    def get_console_page(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        conversation_id: str,
        first_id: str | None,
        limit: int,
    ) -> MessagePage[ConsoleMessageRecord]:
        """Read Console logs, retaining account ownership for Agent conversations."""
        page = self._messages.get_console_message_page(
            app_id=app_id,
            app_owner_tenant_id=app_owner_tenant_id,
            account_id=account_id,
            conversation_id=conversation_id,
            first_id=first_id,
            limit=limit,
        )
        return self._render_page(
            page,
            tenant_id=app_owner_tenant_id,
            app_id=app_id,
            actor=MessageAccount(account_id),
            conversation_id=conversation_id,
        )

    def get_console_message(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        message_id: str,
        require_owner: bool = False,
    ) -> ConsoleMessageRecord:
        """Read an admitted detail. Preview-only access must verify ownership before rendering files."""
        source = self._messages.get_console_message(
            require_owner=require_owner,
            app_id=app_id,
            app_owner_tenant_id=app_owner_tenant_id,
            account_id=account_id,
            message_id=message_id,
        )
        return self._render((source,), tenant_id=app_owner_tenant_id)[0]

    def _render_page[RecordT: MessageRecord](
        self,
        page: MessagePage[MessageSource[RecordT]],
        *,
        tenant_id: str,
        app_id: str,
        actor: MessageActor,
        conversation_id: str,
    ) -> MessagePage[RecordT]:
        """Reissue cards after conversation admission, without persisting their expiring URLs."""
        records = self._render(page.data, tenant_id=tenant_id)
        turns = tuple(record.id for record in records if record.agent_calls)
        if turns and self._reply_files is not None:
            cards = self._reply_files.reply_files(
                tenant_id=tenant_id, app_id=app_id, actor=actor, conversation_id=conversation_id, message_ids=turns
            )
            records = tuple(
                replace(record, message_files=[*record.message_files, *cards[record.id]])
                if record.id in cards
                else record
                for record in records
            )
        return MessagePage(
            limit=page.limit,
            has_more=page.has_more,
            data=records,
        )

    def _render[RecordT: MessageRecord](
        self, sources: Sequence[MessageSource[RecordT]], *, tenant_id: str
    ) -> tuple[RecordT, ...]:
        if not sources:
            return ()

        # The repository has closed its read session before file restoration,
        # which may fetch remote metadata or open its own short lookup sessions.
        records: list[RecordT] = []
        for source in sources:
            files = self._files.resolve(
                tenant_id=tenant_id,
                inputs=source.record.inputs,
                answer=source.record.answer,
                files=source.files,
            )
            records.append(replace(source.record, inputs=files.inputs, answer=files.answer, message_files=files.files))

        contents = self._extra_contents.get_by_message_ids([record.id for record in records])
        return tuple(replace(record, extra_contents=items) for record, items in zip(records, contents, strict=True))
