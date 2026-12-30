"""Message ownership, feedback and generation reads shared by message capabilities.

History and more-like-this reads own short sessions and return detached data.
Only suggested-question configuration preparation borrows the caller's session.

TODO: Remove the session parameters from get_suggested_questions_context and
get_model_config once AgentRuntimeConfigService, WorkflowService and conversation
config helpers accept detached inputs and return detached results without a
shared caller session. These repository methods can then own their sessions and
return detached data too; configuration selection stays in the query/service layer.
"""

import json
from copy import deepcopy
from typing import NamedTuple, cast

from pydantic import JsonValue
from sqlalchemy import Select, and_, bindparam, case, func, literal, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants import UUID_NIL
from core.memory.token_buffer_memory import PreparedHistory, TokenBufferMemory
from machinery.context import ServiceApiEndUserContext
from machinery.message_history import MessageHistory
from models import Account, App, AppModelConfig, Conversation, EndUser, Message, MessageFile
from models.enums import FeedbackFromSource, FeedbackRating
from models.model import AppMode, InstalledApp, MessageFeedback, load_annotation_reply_config
from repositories.agent_calls.history import with_direct_calls
from repositories.conversation_access import (
    conversation_actor_scope,
    message_actor_scope,
    message_sender_scope,
    transferred_web_message_scope,
)
from repositories.message_projection import snapshot_console_message, snapshot_message
from services.app_definition_query_service import AppDefinitionUnavailableError
from services.entities.message_entities import (
    ConsoleMessageRecord,
    MessageAccount,
    MessageActor,
    MessageEndUser,
    MessagePage,
    MessageRecord,
    MessageSource,
)
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.conversation import ConversationNotExistsError
from services.errors.message import (
    FeedbackRatingRequiredError,
    FirstMessageNotExistsError,
    MessageActorNotFoundError,
    MessageNotExistsError,
)
from services.installed_app_access_service import InstalledAppNotFoundError, InstalledAppRef
from services.message_feedback_service import MessageFeedbackRecord
from services.message_more_like_this_service import (
    MoreLikeThisFile,
    MoreLikeThisNotCompletionError,
    MoreLikeThisSource,
)
from services.message_suggested_questions_service import SuggestedQuestionsContext


class SuggestedQuestionsRecords(NamedTuple):
    app: App
    conversation: Conversation


class MessageRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory: sessionmaker[Session] = session_factory

    def admit_message_history(
        self,
        *,
        context: ServiceApiEndUserContext,
        conversation_id: str,
        parent_message_id: str | None,
    ) -> MessageHistory:
        """Atomically admit a scoped chain and materialize unambiguous legacy edges.

        Lock the owned conversation before resolving metadata. All validation
        and selected-row locks precede conditional nil-edge updates. Missing,
        cyclic, overlong, ambiguous or concurrently changed chains roll back
        entirely. Success changes only nil parent links and returns frozen IDs;
        no model I/O, message text or descendant rewrites occur in this transaction.
        """
        with self._session_factory.begin() as session:
            self._require_branch_context(session, context=context, conversation_id=conversation_id, lock=True)
            if parent_message_id is None:
                return MessageHistory(app_id=context.app_id, conversation_id=conversation_id, message_ids=())
            scope = self._branch_statement(context=context, conversation_id=conversation_id)
            metadata = scope.add_columns(
                func.lag(Message.id).over(order_by=(Message.created_at, Message.id)).label("legacy_parent"),
                func.count().over(partition_by=Message.created_at).label("timestamp_count"),
            ).cte("branch_metadata")
            next_parent = case(
                (metadata.c.parent_message_id == UUID_NIL, metadata.c.legacy_parent),
                else_=metadata.c.parent_message_id,
            )
            ancestors = (
                select(
                    metadata.c.id,
                    metadata.c.parent_message_id,
                    next_parent.label("next_parent"),
                    metadata.c.timestamp_count,
                    literal(1).label("depth"),
                )
                .where(metadata.c.id == parent_message_id)
                .cte("branch_ancestors", recursive=True)
            )
            ancestors = ancestors.union_all(
                select(
                    metadata.c.id,
                    metadata.c.parent_message_id,
                    next_parent,
                    metadata.c.timestamp_count,
                    ancestors.c.depth + 1,
                )
                .join(ancestors, metadata.c.id == ancestors.c.next_parent)
                .where(ancestors.c.depth <= 500)
            )
            rows = session.execute(select(ancestors).order_by(ancestors.c.depth)).all()
            ids = [row.id for row in rows]
            if not rows or rows[-1].next_parent is not None and len(rows) <= 500:
                raise ValueError("Message branch is unavailable in this conversation.")
            ambiguous_timestamps = {row.id for row in rows if row.timestamp_count > 1}
            if any(
                row.parent_message_id == UUID_NIL
                and (row.id in ambiguous_timestamps or row.next_parent in ambiguous_timestamps)
                for row in rows
            ):
                raise ValueError("Legacy message timestamps are ambiguous; select an explicit branch or a new root.")
            if len(set(ids)) != len(ids):
                raise ValueError("Message branch contains a cycle.")
            if len(rows) > 500:
                raise ValueError("Explicit message branches support at most 500 ancestors.")
            locked = session.execute(scope.where(Message.id.in_(ids)).with_for_update()).all()
            expected = {row.id: row.parent_message_id for row in rows}
            if {row.id: row.parent_message_id for row in locked} != expected:
                raise ValueError("Selected message history changed during admission.")
            changes = [
                {"selected_id": row.id, "resolved_parent": row.next_parent}
                for row in rows
                if row.parent_message_id == UUID_NIL
            ]
            if changes:
                statement = (
                    update(Message)
                    .where(
                        Message.id == bindparam("selected_id"),
                        Message.parent_message_id == UUID_NIL,
                        Message.app_id == context.app_id,
                        Message.conversation_id == conversation_id,
                        Message.from_source == "api",
                        Message.from_end_user_id == context.end_user_id,
                        Message.from_account_id.is_(None),
                    )
                    .values(parent_message_id=bindparam("resolved_parent"))
                )
                result = session.connection().execute(statement, changes)
                if result.rowcount != len(changes):
                    raise ValueError("Selected message history changed during admission.")
            return MessageHistory(
                app_id=context.app_id, conversation_id=conversation_id, message_ids=tuple(reversed(ids))
            )

    def validate_message_history(self, *, context: ServiceApiEndUserContext, history: MessageHistory) -> MessageHistory:
        """Batch-revalidate frozen ownership and explicit edges after async boundaries.

        Missing or changed ancestors fail without writes or chronological
        re-resolution. New siblings and descendants cannot change this result.
        """
        with self._session_factory() as session:
            self._require_branch_context(session, context=context, conversation_id=history.conversation_id, lock=False)
            rows = session.execute(
                self._branch_statement(context=context, conversation_id=history.conversation_id).where(
                    Message.id.in_(history.message_ids)
                )
            ).all()
            parents = {row.id: row.parent_message_id for row in rows}
            expected = dict(zip(history.message_ids, (None, *history.message_ids[:-1]), strict=False))
            if parents != expected:
                raise ValueError("Selected message history is no longer available or its links changed.")
            return MessageHistory(
                app_id=context.app_id, conversation_id=history.conversation_id, message_ids=history.message_ids
            )

    def _require_branch_context(
        self, session: Session, *, context: ServiceApiEndUserContext, conversation_id: str, lock: bool
    ) -> None:
        """Require the persisted owner chain and optionally lock the owned conversation."""
        app = self._get_app(session, app_id=context.app_id, tenant_id=context.tenant_id)
        if app is None or app.mode != AppMode.ADVANCED_CHAT:
            raise ValueError("Advanced Chat app is unavailable.")
        self._require_page_actor(
            session,
            app_id=context.app_id,
            tenant_id=context.tenant_id,
            actor=MessageEndUser(end_user_id=context.end_user_id),
        )
        statement = select(Conversation.id).where(
            Conversation.id == conversation_id,
            Conversation.app_id == context.app_id,
            Conversation.from_source == "api",
            Conversation.from_end_user_id == context.end_user_id,
            Conversation.from_account_id.is_(None),
            Conversation.is_deleted.is_(False),
        )
        if session.scalar(statement.with_for_update() if lock else statement) is None:
            raise ConversationNotExistsError("Conversation is unavailable for this app and end user.")

    @staticmethod
    def _branch_statement(*, context: ServiceApiEndUserContext, conversation_id: str) -> Select[tuple[str, str | None]]:
        """Select only scoped parent metadata; prompt bodies are never loaded here."""
        return select(Message.id, Message.parent_message_id).where(
            Message.app_id == context.app_id,
            Message.conversation_id == conversation_id,
            Message.from_source == "api",
            Message.from_end_user_id == context.end_user_id,
            Message.from_account_id.is_(None),
        )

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
    ) -> MessagePage[MessageSource[MessageRecord]]:
        """Read an actor's live conversation as detached database snapshots."""
        with self._session_factory() as session:
            app = self._require_page_app(
                session, app_id=app_id, app_owner_tenant_id=app_owner_tenant_id, installed_app=installed_app
            )
            self._require_page_actor(session, app_id=app_id, tenant_id=app_owner_tenant_id, actor=actor)
            if not conversation_id:
                return MessagePage(limit=limit, has_more=False, data=())
            self._require_page_conversation(session, app_id=app_id, conversation_id=conversation_id, actor=actor)
            statement = self._page_statement(
                session,
                app_id=app_id,
                conversation_id=conversation_id,
                first_id=first_id,
                use_id_tiebreaker=installed_app is not None,
            )
            messages = list(session.scalars(statement.limit(limit + 1)))
            has_more = len(messages) > limit
            return MessagePage(
                limit=limit,
                has_more=has_more,
                data=with_direct_calls(
                    session,
                    app=app,
                    actor=actor,
                    conversation_id=conversation_id,
                    page=tuple(
                        snapshot_message(message=message, session=session) for message in reversed(messages[:limit])
                    ),
                ),
            )

    def get_console_message_page(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        conversation_id: str,
        first_id: str | None,
        limit: int,
    ) -> MessagePage[MessageSource[ConsoleMessageRecord]]:
        """Read Console history; Agent conversations remain account-owned."""
        with self._session_factory() as session:
            app = self._require_page_app(
                session, app_id=app_id, app_owner_tenant_id=app_owner_tenant_id, installed_app=None
            )
            actor = MessageAccount(account_id=account_id)
            self._require_page_actor(session, app_id=app_id, tenant_id=app_owner_tenant_id, actor=actor)
            self._require_page_conversation(
                session,
                app_id=app_id,
                conversation_id=conversation_id,
                actor=actor if app.mode == AppMode.AGENT else None,
            )
            statement = self._page_statement(
                session,
                app_id=app_id,
                conversation_id=conversation_id,
                first_id=first_id,
                use_id_tiebreaker=False,
            )
            messages = list(session.scalars(statement.limit(limit)))
            # Console's legacy has_more checks for a strictly older timestamp;
            # actor pages instead count the extra row, including timestamp ties.
            has_more = bool(
                len(messages) == limit
                and messages
                and session.scalar(select(statement.where(Message.created_at < messages[-1].created_at).exists()))
            )
            return MessagePage(
                limit=limit,
                has_more=has_more,
                data=with_direct_calls(
                    session,
                    app=app,
                    actor=actor,
                    conversation_id=conversation_id,
                    page=tuple(
                        snapshot_console_message(message=message, session=session) for message in reversed(messages)
                    ),
                ),
            )

    def get_console_message(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        account_id: str,
        message_id: str,
        require_owner: bool = False,
    ) -> MessageSource[ConsoleMessageRecord]:
        """Read one admitted detail. Preview-only readers must own the live Console conversation.

        Callers holding the app-wide log grant can still inspect other accounts' messages.
        Unknown and inaccessible messages produce the same error before metadata or files are loaded.
        """
        with self._session_factory() as session:
            self._require_page_app(session, app_id=app_id, app_owner_tenant_id=app_owner_tenant_id, installed_app=None)
            self._require_page_actor(
                session, app_id=app_id, tenant_id=app_owner_tenant_id, actor=MessageAccount(account_id=account_id)
            )
            statement = select(Message).where(Message.id == message_id, Message.app_id == app_id)
            if require_owner:
                statement = statement.join(Conversation, Conversation.id == Message.conversation_id).where(
                    *conversation_actor_scope(app_id, account_id=account_id, end_user_id=None)
                )
            message = session.scalar(statement)
            if message is None:
                raise MessageNotExistsError(f"Message {message_id} is unavailable for app {app_id}")
            return snapshot_console_message(message=message, session=session)

    def _require_page_app(
        self,
        session: Session,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        installed_app: InstalledAppRef | None,
    ) -> App:
        if installed_app is None:
            app = self._get_app(session, app_id=app_id, tenant_id=app_owner_tenant_id)
            if app is None:
                raise AppDefinitionUnavailableError(f"App {app_id} is unavailable in tenant {app_owner_tenant_id}")
            return app
        app = session.scalar(
            select(App)
            .join(InstalledApp, InstalledApp.app_id == App.id)
            .where(
                App.id == app_id,
                App.tenant_id == app_owner_tenant_id,
                App.tenant_id == installed_app.app_owner_tenant_id,
                InstalledApp.id == installed_app.id,
                InstalledApp.tenant_id == installed_app.tenant_id,
                InstalledApp.app_id == installed_app.app_id,
                InstalledApp.app_owner_tenant_id == installed_app.app_owner_tenant_id,
            )
        )
        if app is None:
            raise InstalledAppNotFoundError(f"Installed app {installed_app.id} no longer exists")
        return app

    def _require_page_actor(self, session: Session, *, app_id: str, tenant_id: str, actor: MessageActor) -> None:
        if not self._actor_exists(
            session,
            app_id=app_id,
            tenant_id=tenant_id,
            account_id=actor.account_id if isinstance(actor, MessageAccount) else None,
            end_user_id=None if isinstance(actor, MessageAccount) else actor.end_user_id,
        ):
            raise MessageActorNotFoundError(f"Message actor is unavailable for app {app_id}")

    @staticmethod
    def _require_page_conversation(
        session: Session, *, app_id: str, conversation_id: str, actor: MessageActor | None
    ) -> None:
        statement = select(Conversation.id).where(Conversation.id == conversation_id, Conversation.app_id == app_id)
        if actor is not None:
            statement = statement.where(
                Conversation.from_source == ("console" if isinstance(actor, MessageAccount) else "api"),
                Conversation.from_account_id == (actor.account_id if isinstance(actor, MessageAccount) else None),
                Conversation.from_end_user_id == (None if isinstance(actor, MessageAccount) else actor.end_user_id),
                Conversation.is_deleted.is_(False),
            )
        if session.scalar(statement) is None:
            raise ConversationNotExistsError(f"Conversation {conversation_id} is unavailable for this app and actor")

    @staticmethod
    def _page_statement(
        session: Session, *, app_id: str, conversation_id: str, first_id: str | None, use_id_tiebreaker: bool
    ) -> Select[tuple[Message]]:
        statement = select(Message).where(Message.app_id == app_id, Message.conversation_id == conversation_id)
        if first_id:
            first_message = session.scalar(statement.where(Message.id == first_id))
            if first_message is None:
                raise FirstMessageNotExistsError(
                    f"The first_id cursor {first_id} does not belong to conversation {conversation_id}"
                )
            if use_id_tiebreaker:
                statement = statement.where(
                    or_(
                        Message.created_at < first_message.created_at,
                        and_(Message.created_at == first_message.created_at, Message.id < first_message.id),
                    )
                )
            else:
                statement = statement.where(
                    Message.created_at < first_message.created_at, Message.id != first_message.id
                )
        # Explore already uses an ID tiebreaker; the other entrypoints retain timestamp-only cursors.
        statement = statement.order_by(Message.created_at.desc())
        return statement.order_by(Message.id.desc()) if use_id_tiebreaker else statement

    def set_feedback(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        actor: MessageActor,
        message_id: str,
        rating: FeedbackRating | None,
        content: str | None,
        app_wide: bool,
        installed_app: InstalledAppRef | None,
    ) -> MessageFeedbackRecord | None:
        """Validate ownership and write atomically; None rating revokes feedback.

        app_wide is reserved for an admitted Console admin. Installed requests
        also recheck their installation in this transaction; others pass None.
        The returned record is detached; revocation returns None.
        """
        with self._session_factory.begin() as session:
            if installed_app is None:
                app = self._get_app(session, app_id=app_id, tenant_id=app_owner_tenant_id)
            else:
                app = session.scalar(
                    select(App)
                    .join(InstalledApp, InstalledApp.app_id == App.id)
                    .where(
                        App.id == app_id,
                        App.tenant_id == app_owner_tenant_id,
                        App.tenant_id == installed_app.app_owner_tenant_id,
                        InstalledApp.id == installed_app.id,
                        InstalledApp.tenant_id == installed_app.tenant_id,
                        InstalledApp.app_id == installed_app.app_id,
                    )
                )
                if app is None:
                    raise InstalledAppNotFoundError(f"Installed app {installed_app.id} no longer exists")
            if app is None:
                raise AppDefinitionUnavailableError(f"App {app_id} is unavailable in tenant {app_owner_tenant_id}")

            account_id = actor.account_id if isinstance(actor, MessageAccount) else None
            end_user_id = None if isinstance(actor, MessageAccount) else actor.end_user_id
            if not self._actor_exists(
                session,
                app_id=app_id,
                tenant_id=app_owner_tenant_id,
                account_id=account_id,
                end_user_id=end_user_id,
            ):
                raise MessageActorNotFoundError(
                    f"Message actor {account_id or end_user_id} is unavailable for app {app_id}"
                )

            if app_wide:
                if not isinstance(actor, MessageAccount):
                    raise ValueError("App-wide feedback requires an admitted Console account")
                message = session.scalar(select(Message).where(Message.id == message_id, Message.app_id == app_id))
            else:
                message = self._get_message(
                    session,
                    message_id=message_id,
                    app_id=app_id,
                    actor=actor,
                    write=True,
                )
            if message is None:
                raise MessageNotExistsError(f"Message {message_id} is unavailable for this app and actor")

            source = FeedbackFromSource.ADMIN if isinstance(actor, MessageAccount) else FeedbackFromSource.USER
            feedback = session.scalar(
                select(MessageFeedback).where(
                    MessageFeedback.app_id == app_id,
                    MessageFeedback.message_id == message_id,
                    MessageFeedback.from_source == source,
                )
            )
            if rating is None:
                if feedback is None:
                    raise FeedbackRatingRequiredError(
                        f"Message {message_id} has no {source.value} feedback to remove; a rating is required."
                    )
                session.delete(feedback)
                return None
            if feedback is None:
                feedback = MessageFeedback(
                    app_id=app_id,
                    conversation_id=message.conversation_id,
                    message_id=message_id,
                    rating=rating,
                    content=content,
                    from_source=source,
                    from_end_user_id=end_user_id,
                    from_account_id=account_id,
                )
                session.add(feedback)
            else:
                # Admin feedback is shared per message; updating it preserves the
                # original reviewer identity, as in the existing Console endpoints.
                feedback.rating = rating
                feedback.content = content
            session.flush()
            return self._feedback_record(feedback)

    def get_feedbacks(
        self, *, app_id: str, app_owner_tenant_id: str, page: int, limit: int
    ) -> list[MessageFeedbackRecord]:
        with self._session_factory() as session:
            if self._get_app(session, app_id=app_id, tenant_id=app_owner_tenant_id) is None:
                raise AppDefinitionUnavailableError(f"App {app_id} is unavailable in tenant {app_owner_tenant_id}")
            feedbacks = session.scalars(
                select(MessageFeedback)
                .where(MessageFeedback.app_id == app_id)
                .order_by(MessageFeedback.created_at.desc(), MessageFeedback.id.desc())
                .limit(limit)
                .offset((page - 1) * limit)
            )
            return [self._feedback_record(feedback) for feedback in feedbacks]

    @staticmethod
    def _feedback_record(feedback: MessageFeedback) -> MessageFeedbackRecord:
        return MessageFeedbackRecord(
            id=feedback.id,
            app_id=feedback.app_id,
            conversation_id=feedback.conversation_id,
            message_id=feedback.message_id,
            rating=feedback.rating,
            content=feedback.content,
            from_source=feedback.from_source,
            from_end_user_id=feedback.from_end_user_id,
            from_account_id=feedback.from_account_id,
            created_at=feedback.created_at.isoformat(),
            updated_at=feedback.updated_at.isoformat(),
        )

    def get_suggested_questions_context(
        self,
        *,
        session: Session,
        app_id: str,
        app_owner_tenant_id: str,
        expected_app_mode: str,
        actor: MessageActor,
        message_id: str,
    ) -> SuggestedQuestionsRecords:
        app = self._get_app(session, app_id=app_id, tenant_id=app_owner_tenant_id)
        if app is None or app.mode != expected_app_mode:
            raise AppDefinitionUnavailableError(
                f"App {app_id} is unavailable in tenant {app_owner_tenant_id} with mode {expected_app_mode}"
            )

        account_id = actor.account_id if isinstance(actor, MessageAccount) else None
        end_user_id = None if isinstance(actor, MessageAccount) else actor.end_user_id
        source = "console" if isinstance(actor, MessageAccount) else "api"
        if not self._actor_exists(
            session,
            app_id=app_id,
            tenant_id=app_owner_tenant_id,
            account_id=account_id,
            end_user_id=end_user_id,
        ):
            if isinstance(actor, MessageAccount):
                raise MessageActorNotFoundError(f"Account {actor.account_id} no longer exists")
            raise MessageActorNotFoundError(
                f"End user {actor.end_user_id} does not exist for app {app_id} in tenant {app_owner_tenant_id}"
            )

        message = self._get_message(session, message_id=message_id, app_id=app_id, actor=actor)
        if message is None:
            raise MessageNotExistsError()

        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == message.conversation_id,
                Conversation.app_id == app_id,
                Conversation.from_source == source,
                Conversation.from_account_id == account_id,
                Conversation.from_end_user_id == end_user_id,
                Conversation.is_deleted.is_(False),
            )
        )
        if conversation is None:
            raise ConversationNotExistsError()
        return SuggestedQuestionsRecords(app, conversation)

    def get_model_config(self, *, session: Session, app_id: str, config_id: str | None) -> AppModelConfig | None:
        """Return the app-owned configuration; a missing pointer or row returns None."""
        if config_id is None:
            return None
        return session.scalar(
            select(AppModelConfig).where(AppModelConfig.id == config_id, AppModelConfig.app_id == app_id)
        )

    def load_suggested_questions_history(self, *, context: SuggestedQuestionsContext) -> PreparedHistory:
        # Model resolution separates the two read phases. Reload only the app
        # and conversation needed by the history reader, retaining their owner
        # scope without repeating actor and target-message admission queries.
        with self._session_factory(expire_on_commit=False) as session:
            app = self._get_app(session, app_id=context.app_id, tenant_id=context.tenant_id)
            if app is None or app.mode != context.app_mode:
                raise AppDefinitionUnavailableError(
                    f"App {context.app_id} is unavailable in tenant {context.tenant_id} with mode {context.app_mode}"
                )
            actor = context.actor
            account_id = actor.account_id if isinstance(actor, MessageAccount) else None
            end_user_id = None if isinstance(actor, MessageAccount) else actor.end_user_id
            conversation = session.scalar(
                select(Conversation).where(
                    Conversation.id == context.conversation_id,
                    Conversation.app_id == context.app_id,
                    Conversation.from_source == ("console" if isinstance(actor, MessageAccount) else "api"),
                    Conversation.from_account_id == account_id,
                    Conversation.from_end_user_id == end_user_id,
                    Conversation.is_deleted.is_(False),
                )
            )
            if conversation is None:
                raise ConversationNotExistsError()
            return TokenBufferMemory.load_history(
                conversation=conversation,
                app_record=app,
                session=session,
                message_limit=3,
            )

    def get_more_like_this_source(
        self,
        *,
        app_id: str,
        app_owner_tenant_id: str,
        actor: MessageActor,
        message_id: str,
    ) -> MoreLikeThisSource:
        with self._session_factory() as session:
            app = self._get_app(session, app_id=app_id, tenant_id=app_owner_tenant_id)
            if app is None:
                raise AppDefinitionUnavailableError(f"App {app_id} no longer exists in workspace {app_owner_tenant_id}")
            if app.mode != AppMode.COMPLETION:
                raise MoreLikeThisNotCompletionError(f"App {app_id} is not a completion app")

            account_id = actor.account_id if isinstance(actor, MessageAccount) else None
            end_user_id = None if isinstance(actor, MessageAccount) else actor.end_user_id
            source = "console" if isinstance(actor, MessageAccount) else "api"
            if not self._actor_exists(
                session,
                app_id=app_id,
                tenant_id=app_owner_tenant_id,
                account_id=account_id,
                end_user_id=end_user_id,
            ):
                if isinstance(actor, MessageAccount):
                    raise MessageActorNotFoundError(f"Account {actor.account_id} no longer exists")
                raise MessageActorNotFoundError(f"End user {actor.end_user_id} is unavailable for app {app_id}")

            message = self._get_message(session, message_id=message_id, app_id=app_id, actor=actor)
            if message is None:
                raise MessageNotExistsError(f"Message {message_id} is unavailable for this app and actor")

            current_feature_config = (
                session.scalar(
                    select(AppModelConfig.more_like_this).where(
                        AppModelConfig.id == app.app_model_config_id, AppModelConfig.app_id == app_id
                    )
                )
                if app.app_model_config_id
                else None
            )
            historical_model_config_id = (
                session.scalar(
                    select(Conversation.app_model_config_id).where(
                        Conversation.id == message.conversation_id,
                        Conversation.app_id == app_id,
                        Conversation.from_source == source,
                        Conversation.from_account_id == account_id,
                        Conversation.from_end_user_id == end_user_id,
                    )
                )
                if message.conversation_id
                else None
            )
            files = session.scalars(select(MessageFile).where(MessageFile.message_id == message.id)).all()
            return MoreLikeThisSource(
                app_id=app.id,
                tenant_id=app.tenant_id,
                query=message.query,
                inputs=deepcopy(cast(dict[str, JsonValue], message._inputs)),
                files=tuple(
                    MoreLikeThisFile(
                        id=file.id,
                        type=file.type,
                        transfer_method=file.transfer_method,
                        url=file.url,
                        upload_file_id=file.upload_file_id,
                    )
                    for file in files
                ),
                current_feature_config=current_feature_config,
                historical_model_config_id=historical_model_config_id,
            )

    def get_more_like_this_model_config(
        self, *, app_id: str, app_owner_tenant_id: str, model_config_id: str
    ) -> dict[str, JsonValue] | None:
        """Return the owned historical configuration, or None when unavailable."""
        with self._session_factory() as session:
            config = session.scalar(
                select(AppModelConfig)
                .join(App, App.id == AppModelConfig.app_id)
                .where(
                    App.id == app_id,
                    App.tenant_id == app_owner_tenant_id,
                    App.mode == AppMode.COMPLETION,
                    AppModelConfig.id == model_config_id,
                )
            )
            if config is None:
                return None
            annotation_reply = load_annotation_reply_config(session, app_id)
            try:
                model_config = config.to_dict(annotation_reply=annotation_reply)
            except json.JSONDecodeError as error:
                raise AppModelConfigBrokenError(
                    f"App {app_id}, configuration {model_config_id}: historical configuration contains invalid JSON"
                ) from error
            return deepcopy(cast(dict[str, JsonValue], model_config))

    @staticmethod
    def _get_app(session: Session, *, app_id: str, tenant_id: str) -> App | None:
        """Return the app within its owner tenant, or None when unavailable."""
        return session.scalar(select(App).where(App.id == app_id, App.tenant_id == tenant_id))

    @staticmethod
    def _actor_exists(
        session: Session, *, app_id: str, tenant_id: str, account_id: str | None, end_user_id: str | None
    ) -> bool:
        """Check the normalized actor scope; the other actor kind's ID is None."""
        if account_id is not None:
            return session.get(Account, account_id) is not None
        return (
            session.scalar(
                select(EndUser.id).where(
                    EndUser.id == end_user_id, EndUser.app_id == app_id, EndUser.tenant_id == tenant_id
                )
            )
            is not None
        )

    @staticmethod
    def _get_message(
        session: Session,
        *,
        message_id: str,
        app_id: str,
        actor: MessageActor,
        write: bool = False,
    ) -> Message | None:
        """Return a message for an admitted actor or None, without disclosing a foreign sender.

        Read callers check conversation availability separately, preserving their own
        missing/deleted conversation responses. Writes require current conversation
        ownership; Web writes also lock it when transfers are enabled.
        """
        end_user_id = actor.end_user_id if isinstance(actor, MessageEndUser) else None
        account_id = actor.account_id if isinstance(actor, MessageAccount) else None
        sender = message_sender_scope(app_id, end_user_id=end_user_id, account_id=account_id)
        statement = select(Message).where(Message.id == message_id)
        web_actor = actor if isinstance(actor, MessageEndUser) and actor.is_web_app else None
        if write:
            statement = statement.join(Conversation, Conversation.id == Message.conversation_id)
            if web_actor is not None:
                statement = statement.where(
                    message_actor_scope(app_id, end_user_id=web_actor.end_user_id, account_id=None)
                )
                if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED:
                    statement = statement.with_for_update(of=Conversation)
            else:
                statement = statement.where(
                    sender, *conversation_actor_scope(app_id, end_user_id=end_user_id, account_id=account_id)
                )
        elif web_actor is not None:
            statement = statement.where(
                or_(sender, transferred_web_message_scope(app_id, end_user_id=web_actor.end_user_id))
            )
        else:
            statement = statement.where(sender)
        return session.scalar(statement)
