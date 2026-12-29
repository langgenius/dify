import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from models import Account
from models.model import App, AppMode, Conversation, EndUser
from repositories.conversation.lifecycle import retire_superseded_debug_conversations
from repositories.conversation_access import conversation_owner_scope
from services.errors.conversation import ConversationNotExistsError
from services.external_agents.retention import ExternalDeletionKind
from tasks.collect_agent_resources_task import enqueue_agent_resource_collection
from tasks.delete_conversation_task import delete_conversation_related_data

logger = logging.getLogger(__name__)


class ConversationService:
    @classmethod
    def get_conversation(
        cls,
        app_model: App,
        conversation_id: str,
        user: Account | EndUser | None,
        *,
        session: Session,
        lock: bool = False,
    ):
        conversation = cls.try_get_conversation(
            app_model=app_model, conversation_id=conversation_id, user=user, session=session, lock=lock
        )
        if not conversation:
            raise ConversationNotExistsError()
        return conversation

    @classmethod
    def try_get_conversation(
        cls,
        app_model: App,
        conversation_id: str,
        user: Account | EndUser | None,
        *,
        session: Session,
        lock: bool = False,
    ) -> Conversation | None:
        """Look up a conversation scoped to (app, user, id) and return it, or None if missing.

        Unlike ``get_conversation``, this never raises ``ConversationNotExistsError``. Use it when the
        caller is allowed to pass a previously unseen ``conversation_id`` (for example to use an
        external id minted by the caller's own system) and the generator must provision a new
        conversation row with that id when the lookup misses.
        """
        query = select(Conversation).where(
            Conversation.id == conversation_id, *conversation_owner_scope(app_model.id, user)
        )
        if (
            lock
            and dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED
            and isinstance(user, EndUser)
            and app_model.mode == AppMode.ADVANCED_CHAT
        ):
            query = query.with_for_update()
        return session.scalar(query.limit(1))

    @staticmethod
    def retire_superseded_debug_conversations(
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        account_id: str,
        current_conversation_id: str,
    ) -> None:
        """Retire superseded debug workspaces and enqueue collection after commit.

        Preconditions: the caller just persisted ``current_conversation_id`` as
        a debug Conversation of ``app_id`` for ``account_id``. Postconditions:
        the retirement is committed before collection is published so the
        backend never destroys a workspace a rollback would restore.
        """
        retired_workspace_ids = retire_superseded_debug_conversations(
            session=session,
            tenant_id=tenant_id,
            app_id=app_id,
            account_id=account_id,
            current_conversation_id=current_conversation_id,
        )
        session.commit()
        if retired_workspace_ids:
            enqueue_agent_resource_collection(tenant_id=tenant_id, workspace_ids=retired_workspace_ids)

    @staticmethod
    def enqueue_delete_cleanup(*, tenant_id: str, conversation_id: str, retired_workspace_ids: tuple[str, ...]) -> None:
        """Dispatch resource collection only after the lifecycle transaction commits."""
        from extensions.application_services.external_agent_lifecycle import fence_external_parent

        fence_external_parent(tenant_id, ExternalDeletionKind.CONVERSATION, conversation_id)
        if retired_workspace_ids:
            enqueue_agent_resource_collection(tenant_id=tenant_id, workspace_ids=retired_workspace_ids)
        try:
            delete_conversation_related_data.delay(conversation_id)
        except Exception:
            logger.exception("Failed to enqueue cleanup for conversation %s", conversation_id)
