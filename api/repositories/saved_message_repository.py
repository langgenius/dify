from typing import cast, override

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from enums.creator import CreatorUserRole
from models.model import Conversation, Message
from models.web import SavedMessage
from repositories.conversation_access import message_actor_scope
from services.errors.message import LastMessageNotExistsError, MessageNotExistsError
from services.saved_message_service import (
    SavedMessageActor,
    SavedMessageFeedback,
    SavedMessageFileRecord,
    SavedMessageInputValue,
    SavedMessagePage,
    SavedMessageRecord,
    SavedMessageStore,
)


class SQLAlchemySavedMessageRepository(SavedMessageStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def pagination_by_last_id(
        self,
        *,
        app_id: str,
        actor: SavedMessageActor,
        last_id: str | None,
        limit: int,
    ) -> SavedMessagePage:
        """Return saved messages for the app and actor without modifying the saved set.

        A cursor must identify an accessible saved message unless the actor has
        no saved rows in the app, in which case the page is empty.
        """
        with self._session_factory() as session:
            saved_messages = select(SavedMessage.message_id).where(
                SavedMessage.app_id == app_id,
                SavedMessage.created_by_role == actor.role,
                SavedMessage.created_by == actor.id,
            )
            # An empty saved set ignores a supplied cursor, even before it is bound.
            if last_id and not session.scalar(select(saved_messages.exists())):
                return SavedMessagePage(limit=limit, has_more=False, data=())

            stmt = select(Message).where(
                saved_messages.where(SavedMessage.message_id == Message.id).exists(),
                Message.app_id == app_id,
                message_actor_scope(
                    app_id,
                    end_user_id=actor.id if actor.role == "end_user" else None,
                    account_id=actor.id if actor.role == "account" else None,
                ),
            )
            fetch_limit = limit + 1
            if last_id:
                last_message = session.scalar(stmt.where(Message.id == last_id).limit(1))
                if last_message is None:
                    raise LastMessageNotExistsError("The last_id cursor does not belong to the current saved messages.")
                stmt = stmt.where(
                    or_(
                        Message.created_at < last_message.created_at,
                        and_(Message.created_at == last_message.created_at, Message.id < last_message.id),
                    )
                )

            messages = list(
                session.scalars(stmt.order_by(Message.created_at.desc(), Message.id.desc()).limit(fetch_limit)).all()
            )
            has_more = len(messages) > limit
            if has_more:
                messages = messages[:limit]

            return SavedMessagePage(
                limit=limit,
                has_more=has_more,
                data=tuple(self._to_record(message=message, session=session) for message in messages),
            )

    @override
    def save(self, *, app_id: str, actor: SavedMessageActor, message_id: str) -> None:
        with self._session_factory() as session:
            saved_message = session.scalar(
                select(SavedMessage)
                .where(
                    SavedMessage.app_id == app_id,
                    SavedMessage.message_id == message_id,
                    SavedMessage.created_by_role == actor.role,
                    SavedMessage.created_by == actor.id,
                )
                .limit(1)
            )
            if saved_message is not None:
                return

            message_query = (
                select(Message)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(
                    Message.id == message_id,
                    Message.app_id == app_id,
                    message_actor_scope(
                        app_id,
                        end_user_id=actor.id if actor.role == "end_user" else None,
                        account_id=actor.id if actor.role == "account" else None,
                    ),
                )
                .limit(1)
            )
            if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED and actor.role == "end_user":
                message_query = message_query.with_for_update(of=Conversation)
            message = session.scalar(message_query)
            if message is None:
                raise MessageNotExistsError()

            session.add(
                SavedMessage(
                    app_id=app_id,
                    message_id=message.id,
                    created_by_role=CreatorUserRole(actor.role),
                    created_by=actor.id,
                )
            )
            session.commit()

    @override
    def delete(self, *, app_id: str, actor: SavedMessageActor, message_id: str) -> None:
        with self._session_factory() as session:
            message_query = (
                select(Message.id)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(
                    Message.id == message_id,
                    Message.app_id == app_id,
                    message_actor_scope(
                        app_id,
                        end_user_id=actor.id if actor.role == "end_user" else None,
                        account_id=actor.id if actor.role == "account" else None,
                    ),
                )
            )
            if dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED and actor.role == "end_user":
                message_query = message_query.with_for_update(of=Conversation)
            if session.scalar(message_query) is None:
                return
            saved_message = session.scalar(
                select(SavedMessage)
                .where(
                    SavedMessage.app_id == app_id,
                    SavedMessage.message_id == message_id,
                    SavedMessage.created_by_role == actor.role,
                    SavedMessage.created_by == actor.id,
                )
                .limit(1)
            )
            if saved_message is None:
                return

            session.delete(saved_message)
            session.commit()

    @staticmethod
    def _to_record(*, message: Message, session: Session) -> SavedMessageRecord:
        inputs = cast(dict[str, SavedMessageInputValue], message.inputs_with_session(session=session))
        message_files = SQLAlchemySavedMessageRepository._message_files(message=message, session=session)
        feedback = message.user_feedback_with_session(session=session)
        return SavedMessageRecord(
            id=message.id,
            inputs=inputs,
            query=message.query,
            answer=message.answer,
            message_files=message_files,
            user_feedback=SavedMessageFeedback(rating=feedback.rating.value) if feedback is not None else None,
            created_at=message.created_at,
        )

    @staticmethod
    def _message_files(*, message: Message, session: Session) -> list[SavedMessageFileRecord]:
        return [
            SavedMessageFileRecord(
                id=file["id"],
                filename=cast(str, file["filename"]),
                type=file["type"],
                url=file.get("url"),
                mime_type=file.get("mime_type"),
                size=file.get("size"),
                transfer_method=file["transfer_method"],
                belongs_to=file.get("belongs_to"),
                upload_file_id=file.get("upload_file_id"),
            )
            for file in message.message_files_with_session(session=session)
        ]
