"""Shared App audio reads. The owning App or Agent repository supplies the short session."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from models.model import App, AppMode, Message
from models.workflow import Workflow
from repositories.conversation_access import message_actor_scope, message_sender_scope
from repositories.workflow.version_repository import find_draft_workflow
from services.app.audio.contracts import AudioAppRef, SpeechSettings, SpeechSource
from services.entities.message_entities import MessageAccount, MessageActor, MessageEndUser


def speech_source(session: Session, *, app: App, actor: MessageActor, message_id: str | None) -> SpeechSource:
    """Detach a scoped App and its eligible answer. An unavailable message never selects preview text."""
    ref = AudioAppRef(app.id, app.tenant_id, app.mode.value)
    if message_id is None:
        return SpeechSource(ref, None)
    try:
        message_id = str(UUID(message_id))
    except ValueError:
        return SpeechSource(ref, None)
    account_id = actor.account_id if isinstance(actor, MessageAccount) else None
    end_user_id = actor.end_user_id if isinstance(actor, MessageEndUser) else None
    scope = message_actor_scope(app.id, account_id=account_id, end_user_id=end_user_id)
    if isinstance(actor, MessageEndUser) and not actor.is_web_app:
        scope = and_(scope, message_sender_scope(app.id, account_id=None, end_user_id=actor.end_user_id))
    answer = session.scalar(select(Message.answer).where(Message.id == message_id, scope))
    return SpeechSource(ref, answer)


def draft_speech_settings(session: Session, app: App) -> SpeechSettings | None:
    if app.mode not in {AppMode.ADVANCED_CHAT, AppMode.WORKFLOW}:
        return None
    workflow = find_draft_workflow(session, tenant_id=app.tenant_id, app_id=app.id)
    return workflow_speech_settings(workflow)


def workflow_speech_settings(workflow: Workflow | None) -> SpeechSettings:
    settings = workflow.features_dict.get("text_to_speech", {}) if workflow else {}
    return speech_settings(settings)


def speech_enabled(settings: object) -> bool:
    """Only a stored boolean true enables speech. Missing or malformed settings fail closed."""
    return isinstance(settings, Mapping) and settings.get("enabled") is True


def speech_settings(settings: object) -> SpeechSettings:
    """Read a voice only from a settings object, without coercing the stored feature switch."""
    voice = settings.get("voice") if isinstance(settings, Mapping) else None
    return SpeechSettings(enabled=speech_enabled(settings), voice=voice if isinstance(voice, str) else None)
