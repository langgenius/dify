import io
import json
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import override
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from extensions.application_services.agent import build_agent_app_repository
from extensions.ext_application_services import build_webapp_access
from machinery.context import RequestContext
from models import App, AppMode, AppModelConfig, Message
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource, MessageStatus
from models.model import AccountTrialAppRecord, Conversation
from models.workflow import Workflow, WorkflowType
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from repositories.webapp_access_query_repository import WebAppAccessQueryRepository
from services.agent.agent_config_contracts import AgentConfigVersionMissingError
from services.app.audio import provider_gateway as audio_provider_gateway
from services.app.audio.contracts import AudioAppRef, AudioOutput, AudioUpload, SpeechRequest
from services.app.audio.service import AppAudioService
from services.app_definition_query_service import AppDefinitionUnavailableError
from services.entities.message_entities import MessageAccount
from services.errors.app import ConsoleAppNotFoundError
from services.errors.audio import NoAudioUploadedServiceError, SpeechToTextDisabledServiceError
from tests.helpers.unit.model_factories import make_conversation

_ACCOUNT_ID = "11111111-1111-4111-8111-111111111111"


@dataclass
class _Harness:
    console: AppAudioService
    app: AudioAppRef
    config_id: str
    message_id: str
    engine: Engine
    closed_sessions: list[Session]
    asr_calls: list[tuple[AudioAppRef, bytes, str | None]] = field(default_factory=list)
    tts_calls: list[tuple[AudioAppRef, str, str | None, str | None]] = field(default_factory=list)
    output: AudioOutput = field(default_factory=lambda: AudioOutput(data=b"audio", mime_type="audio/wav"))

    def assert_database_closed(self) -> None:
        assert self.closed_sessions
        assert all(not session.in_transaction() and not session.identity_map for session in self.closed_sessions)
        pool = self.engine.pool
        assert isinstance(pool, QueuePool)
        assert pool.checkedout() == 0

    def tts(
        self, *, text: str | None = " Text input ", voice: str | None = None, message_id: str | None = None
    ) -> AudioOutput | None:
        return self.console.transcript_tts(
            app=self.app, actor=MessageAccount(_ACCOUNT_ID), request=SpeechRequest(text, voice, message_id)
        )

    def asr(self) -> dict[str, str]:
        return self.console.transcript_asr(
            app=self.app, audio=AudioUpload(stream=io.BytesIO(b"uploaded"), mime_type="audio/mp3")
        )


@pytest.fixture
def harness(
    sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> _Harness:
    with sqlite_session_factory.begin() as session:
        app = App(tenant_id=str(uuid4()), name="Audio app", mode=AppMode.CHAT, enable_site=True, enable_api=False)
        session.add(app)
        session.flush()
        config = AppModelConfig(
            app_id=app.id,
            speech_to_text='{"enabled":true}',
            text_to_speech='{"enabled":true,"voice":"configured"}',
        )
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
        conversation = make_conversation(
            conversation_id=str(uuid4()),
            app_id=app.id,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            inputs={},
        )
        session.add(conversation)
        message = Message(
            app_id=app.id,
            conversation_id=conversation.id,
            query="Question",
            answer=" Message answer ",
            _inputs={},
            message={},
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=_ACCOUNT_ID,
            status=MessageStatus.NORMAL,
        )
        session.add(message)
        session.flush()

    closed_sessions: list[Session] = []

    class TrackedSession(Session):
        @override
        def commit(self) -> None:
            pytest.fail("Audio preparation must not commit")

        @override
        def close(self) -> None:
            super().close()
            closed_sessions.append(self)

    factory = sessionmaker[Session](bind=sqlite_engine, class_=TrackedSession, expire_on_commit=True)
    state = _Harness(
        console=AppAudioService(
            access=build_webapp_access(
                webapp_access_repository=WebAppAccessQueryRepository(session_factory=factory), webapp_auth_enabled=False
            ),
            published=AppDefinitionQueryRepository(session_factory=factory),
            apps=ConsoleAppRepository(session_factory=factory),
            agents=build_agent_app_repository(database_client=factory),
            provider=audio_provider_gateway,
        ),
        app=AudioAppRef(app_id=app.id, tenant_id=app.tenant_id, app_mode=app.mode),
        config_id=config.id,
        message_id=message.id,
        engine=sqlite_engine,
        closed_sessions=closed_sessions,
    )

    def transcribe(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
        state.assert_database_closed()
        state.asr_calls.append((app, content, end_user))
        return " transcript "

    def synthesize(*, app: AudioAppRef, text: str, voice: str | None, end_user: str | None) -> AudioOutput:
        state.assert_database_closed()
        state.tts_calls.append((app, text, voice, end_user))
        return state.output

    monkeypatch.setattr(audio_provider_gateway, "speech_to_text", transcribe)
    monkeypatch.setattr(audio_provider_gateway, "text_to_speech", synthesize)
    return state


def test_asr_reads_upload_and_invokes_provider_after_releasing_session(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    class CheckedUpload(io.BytesIO):
        @override
        def read(self, size: int | None = -1) -> bytes:
            harness.assert_database_closed()
            return super().read(size)

    assert harness.console.transcript_asr(
        app=harness.app,
        audio=AudioUpload(stream=CheckedUpload(b"uploaded"), mime_type="audio/x-m4a"),
    ) == {"text": " transcript "}
    assert harness.asr_calls == [
        (AudioAppRef(harness.app.app_id, harness.app.tenant_id, harness.app.app_mode), b"uploaded", None)
    ]
    with sqlite_session_factory() as session:
        assert session.scalar(select(AccountTrialAppRecord)) is None


# spec: workflow-point-and-talk/open-voice-input-in-either-editor
def test_dictation_rechecks_editor_mode_before_transcribing(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    context = RequestContext("test", None, _ACCOUNT_ID, harness.app.tenant_id)
    with pytest.raises(ConsoleAppNotFoundError):
        harness.console.admit_dictation(context, harness.app.app_id)
    for mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT):
        with sqlite_session_factory.begin() as session:
            app = session.get(App, harness.app.app_id)
            assert app is not None
            app.mode = mode
        admitted = harness.console.admit_dictation(context, harness.app.app_id)
        assert harness.console.dictate(context, admitted, b"voice") == {"text": " transcript "}
        with pytest.raises(ConsoleAppNotFoundError):
            harness.console.dictate(context, harness.app, b"stale")
    assert [audio for _, audio, _ in harness.asr_calls] == [b"voice", b"voice"]


@pytest.mark.parametrize("disabled", [False, True])
def test_asr_feature_error_precedes_missing_upload(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], disabled: bool
) -> None:
    with sqlite_session_factory.begin() as session:
        config = session.get(AppModelConfig, harness.config_id)
        assert config is not None
        config.speech_to_text = json.dumps({"enabled": not disabled})
    error = SpeechToTextDisabledServiceError if disabled else NoAudioUploadedServiceError
    with pytest.raises(error):
        harness.console.transcript_asr(app=harness.app, audio=None)
    harness.assert_database_closed()
    assert harness.asr_calls == []


@pytest.mark.parametrize("representation", ["canonical", "hex", "urn"])
def test_tts_prioritizes_owned_message_and_preserves_provider_output(harness: _Harness, representation: str) -> None:
    message_id = UUID(harness.message_id)
    value = {"canonical": str(message_id), "hex": message_id.hex, "urn": message_id.urn}[representation]
    assert harness.tts(message_id=value) is harness.output
    assert harness.tts_calls == [
        (
            AudioAppRef(harness.app.app_id, harness.app.tenant_id, harness.app.app_mode),
            "Message answer",
            "configured",
            None,
        )
    ]


@pytest.mark.parametrize(
    "case",
    [
        "malformed",
        "missing",
        "app",
        "account",
        "empty-normal",
        "empty-paused",
        "empty-error",
        "blank",
        "orphan",
        "deleted",
        "transferred",
        "source",
        "ambiguous",
        "conversation-source",
        "conversation-app",
    ],
)
# spec: webapp-runtime-and-conversations/empty-replies-produce-no-speech
def test_tts_unavailable_message_does_not_fall_back_to_text_or_invoke_provider(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], case: str
) -> None:
    message_id = harness.message_id
    if case == "malformed":
        message_id = "invalid-uuid"
    elif case == "missing":
        message_id = str(uuid4())
    else:
        with sqlite_session_factory.begin() as session:
            message = session.get(Message, message_id)
            assert message is not None
            conversation = session.get_one(Conversation, message.conversation_id)
            if case == "orphan":
                message.conversation_id = str(uuid4())
            elif case == "deleted":
                conversation.is_deleted = True
            elif case == "transferred":
                conversation.from_account_id = str(uuid4())
            elif case == "conversation-source":
                conversation.from_source = ConversationFromSource.API
            elif case == "conversation-app":
                conversation.app_id = str(uuid4())
            elif case == "source":
                message.from_source = ConversationFromSource.API
            elif case == "ambiguous":
                message.from_end_user_id = str(uuid4())
            elif case == "app":
                message.app_id = str(uuid4())
            elif case == "account":
                message.from_account_id = str(uuid4())
            else:
                message.answer = "  \t " if case == "blank" else ""
                message.status = {"empty-paused": MessageStatus.PAUSED, "empty-error": MessageStatus.ERROR}.get(
                    case, MessageStatus.NORMAL
                )
    assert harness.tts(message_id=message_id) is None
    assert harness.tts_calls == []
    harness.assert_database_closed()


@pytest.mark.parametrize("case", ["id", "missing", "tenant", "mode", "abnormal", "empty"])
# spec: explore-recommendations-and-trials/trial-audio-requires-a-normal-app
def test_trial_audio_revalidates_app_owner_mode_and_status(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], case: str
) -> None:
    with sqlite_session_factory.begin() as session:
        app = session.get(App, harness.app.app_id)
        assert app is not None
        if case == "id":
            # Leave a valid app in the database to lock down the app_id predicate.
            harness.app = replace(harness.app, app_id=str(uuid4()))
        elif case == "missing":
            session.delete(app)
        elif case == "tenant":
            app.tenant_id = str(uuid4())
        elif case == "mode":
            app.mode = AppMode.COMPLETION
        else:
            # Historical values cannot be written through the current AppStatus enum.
            session.execute(
                text("UPDATE apps SET status = :status WHERE id = :app_id"),
                {"status": "disabled" if case == "abnormal" else "", "app_id": app.id},
            )
    with pytest.raises(AppDefinitionUnavailableError):
        harness.asr()
    with pytest.raises(AppDefinitionUnavailableError):
        harness.tts(voice="explicit")
    assert harness.asr_calls == harness.tts_calls == []
    harness.assert_database_closed()


@pytest.mark.parametrize("mode", [AppMode.CHAT, AppMode.COMPLETION])
@pytest.mark.parametrize("voice", [None, "explicit", ""])
def test_published_tts_disabled_for_every_voice(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], mode: AppMode, voice: str | None
) -> None:
    with sqlite_session_factory.begin() as session:
        app = session.get(App, harness.app.app_id)
        config = session.get(AppModelConfig, harness.config_id)
        assert app is not None
        assert config is not None
        app.mode = mode
        config.text_to_speech = '{"enabled":false,"voice":"disabled"}'
    harness.app = replace(harness.app, app_mode=mode)
    with pytest.raises(ValueError, match="^TTS is not enabled$"):
        harness.tts(voice=voice)
    assert harness.tts_calls == []
    harness.assert_database_closed()


def test_cross_app_config_pointer_cannot_enable_audio(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.get_one(AppModelConfig, harness.config_id).app_id = str(uuid4())
    with pytest.raises(SpeechToTextDisabledServiceError):
        harness.asr()
    with pytest.raises(ValueError, match="TTS is not enabled"):
        harness.tts(voice="explicit")
    assert harness.asr_calls == harness.tts_calls == []


@pytest.mark.parametrize("publication", ["valid", "draft", "other-app", "other-tenant", "invalid-switch"])
def test_both_methods_use_published_workflow_not_draft(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], publication: str
) -> None:
    with sqlite_session_factory.begin() as session:
        app = session.get(App, harness.app.app_id)
        assert app is not None
        app.mode = AppMode.ADVANCED_CHAT
        workflow = Workflow(
            tenant_id=app.tenant_id,
            app_id=app.id,
            type=WorkflowType.CHAT,
            version=Workflow.VERSION_DRAFT if publication == "draft" else "published",
            graph='{"nodes":[],"edges":[]}',
            _features='{"speech_to_text":{"enabled":true},"text_to_speech":{"enabled":true,"voice":"workflow"}}',
            created_by=_ACCOUNT_ID,
        )
        session.add(workflow)
        session.flush()
        app.workflow_id = workflow.id
        if publication == "invalid-switch":
            workflow._features = '{"speech_to_text":{"enabled":"true"},"text_to_speech":{"enabled":1}}'
        if publication == "other-app":
            workflow.app_id = str(uuid4())
        elif publication == "other-tenant":
            workflow.tenant_id = str(uuid4())
    harness.app = replace(harness.app, app_mode=AppMode.ADVANCED_CHAT)
    if publication == "valid":
        assert harness.tts() is harness.output
        assert harness.tts_calls[0][1:] == ("Text input", "workflow", None)
        assert harness.asr() == {"text": " transcript "}
    else:
        with pytest.raises(ValueError, match="^TTS is not enabled$"):
            harness.tts()
        with pytest.raises(SpeechToTextDisabledServiceError):
            harness.asr()
        assert harness.asr_calls == harness.tts_calls == []
    harness.assert_database_closed()


@pytest.mark.parametrize("enabled", [False, True, 1, "true", "false", None])
def test_asr_and_tts_use_published_agent_soul_over_model_config(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session], enabled: object
) -> None:
    with sqlite_session_factory.begin() as session:
        app = session.get(App, harness.app.app_id)
        config = session.get(AppModelConfig, harness.config_id)
        assert app is not None
        assert config is not None
        app.mode = AppMode.AGENT
        config.speech_to_text = json.dumps({"enabled": enabled is not True})
        agent = Agent(
            tenant_id=app.tenant_id,
            name="Audio Agent",
            app_id=app.id,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
        )
        session.add(agent)
        session.flush()
        snapshot = AgentConfigSnapshot(
            tenant_id=app.tenant_id,
            agent_id=agent.id,
            version=1,
            config_snapshot=AgentSoulConfig.model_validate(
                {
                    "app_features": {
                        "speech_to_text": {"enabled": enabled},
                        "text_to_speech": {"enabled": enabled, "voice": "active_soul"},
                    }
                }
            ),
        )
        session.add(snapshot)
        session.flush()
        agent.active_config_snapshot_id = snapshot.id
        session.add(
            AgentConfigRevision(
                tenant_id=app.tenant_id,
                agent_id=agent.id,
                current_snapshot_id=snapshot.id,
                revision=1,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            )
        )
    harness.app = replace(harness.app, app_mode=AppMode.AGENT)
    if enabled is True:
        assert harness.asr() == {"text": " transcript "}
        assert harness.asr_calls[0][0].app_mode == AppMode.AGENT
        assert harness.tts(voice="") is harness.output
        assert harness.tts_calls[0][2] == "active_soul"
    else:
        with pytest.raises(SpeechToTextDisabledServiceError):
            harness.asr()
        with pytest.raises(ValueError, match="TTS is not enabled"):
            harness.tts(voice="explicit")
        assert harness.asr_calls == harness.tts_calls == []
    harness.assert_database_closed()


@pytest.fixture
def agent_id(harness: _Harness, sqlite_session_factory: sessionmaker[Session]) -> str:
    """Bind the harness App and its existing audio data to a tenant-owned roster Agent."""
    with sqlite_session_factory.begin() as session:
        app = session.get_one(App, harness.app.app_id)
        app.mode = AppMode.AGENT
        agent = Agent(
            tenant_id=app.tenant_id,
            name="Audio Agent",
            app_id=app.id,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
        )
        session.add(agent)
        session.flush()
        agent_id = agent.id
    harness.app = replace(harness.app, app_mode=AppMode.AGENT.value)
    return agent_id


def test_agent_asr_preserves_draft_scope_and_model_config_fallback(
    harness: _Harness, agent_id: str, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Use the requested draft and close its read session before calling the provider."""
    other_account = str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                AgentConfigDraft(
                    tenant_id=harness.app.tenant_id,
                    agent_id=agent_id,
                    draft_type=AgentConfigDraftType.DRAFT,
                    draft_owner_key="",
                    config_snapshot=AgentSoulConfig(),
                ),
                AgentConfigDraft(
                    tenant_id=harness.app.tenant_id,
                    agent_id=agent_id,
                    draft_type=AgentConfigDraftType.DEBUG_BUILD,
                    account_id=other_account,
                    draft_owner_key=other_account,
                    config_snapshot=AgentSoulConfig.model_validate(
                        {"app_features": {"speech_to_text": {"enabled": False}}}
                    ),
                ),
            ]
        )
    assert harness.console.transcribe_agent(
        RequestContext("test", None, _ACCOUNT_ID, harness.app.tenant_id),
        agent_id=agent_id,
        draft_type=AgentConfigDraftType.DRAFT,
        audio=AudioUpload(stream=io.BytesIO(b"draft audio"), mime_type="audio/mp3"),
    ) == {"text": " transcript "}
    with pytest.raises(AgentConfigVersionMissingError):
        harness.console.transcribe_agent(
            RequestContext("test", None, _ACCOUNT_ID, harness.app.tenant_id),
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            audio=None,
        )
    with pytest.raises(SpeechToTextDisabledServiceError):
        harness.console.transcribe_agent(
            RequestContext("test", None, other_account, harness.app.tenant_id),
            agent_id=agent_id,
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            audio=None,
        )
    assert harness.asr_calls == [(harness.app, b"draft audio", None)]
    harness.assert_database_closed()


def test_agent_tts_uses_owned_message_without_falling_back_to_text(harness: _Harness, agent_id: str) -> None:
    """Use the owned answer and provider voice default, then reject the same message for another account."""
    context = RequestContext("test", None, _ACCOUNT_ID, harness.app.tenant_id)
    request = SpeechRequest(text="fallback text", voice=None, message_id=harness.message_id)
    assert harness.console.synthesize_agent(context, agent_id, request) is harness.output
    assert harness.console.synthesize_agent(context._replace(account_id=str(uuid4())), agent_id, request) is None
    assert harness.tts_calls == [(harness.app, "Message answer", None, None)]
    harness.assert_database_closed()


def test_tts_stream_is_unconsumed_and_sessions_stay_closed_during_iteration(harness: _Harness) -> None:
    chunks_read: list[bytes] = []

    def stream() -> Iterator[bytes]:
        harness.assert_database_closed()
        chunks_read.append(b"first")
        yield b"first"
        yield b"second"

    chunks = stream()
    harness.output = AudioOutput(data=chunks, mime_type="audio/wav")
    assert harness.tts() is harness.output
    assert chunks_read == []
    assert list(chunks) == [b"first", b"second"]
    assert chunks_read == [b"first"]


def test_failed_message_with_partial_answer_still_synthesizes(
    harness: _Harness, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.get_one(Message, harness.message_id).status = MessageStatus.ERROR
    assert harness.tts(message_id=harness.message_id) is harness.output
    assert harness.tts_calls[0][1] == "Message answer"
