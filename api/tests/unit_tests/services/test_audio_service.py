import json
from collections.abc import Generator, Iterator
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from flask import Flask, has_request_context, request
from sqlalchemy.orm import Session
from werkzeug.datastructures import FileStorage

from core.credit_usage import CreditUsageAppType, CreditUsageCreatedBy
from core.errors.error import ProviderTokenNotInitError
from core.model_manager import ModelManager
from core.plugin.entities.plugin_daemon import TTSAudioChunk
from extensions.ext_database import db
from graphon.model_runtime.errors.invoke import InvokeBadRequestError
from graphon.model_runtime.protocols.tts_runtime import TTSModelVoice
from models.agent import Agent, AgentConfigSnapshot, AgentScope, AgentSource
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource, MessageStatus
from models.model import App as _audio_service_App
from models.model import AppMode as _audio_service_AppMode
from models.model import AppModelConfig, Message
from models.workflow import Workflow, WorkflowType
from services import audio_provider_gateway
from services.app_ref_service import AppRef, MessageRef
from services.audio_service import FILE_SIZE_LIMIT, AudioService, create_tts_response
from services.audio_types import AudioAppRef, AudioUpload
from services.errors.audio import (
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    ProviderNotSupportSpeechToTextServiceError,
    ProviderNotSupportTextToSpeechServiceError,
    SpeechToTextDisabledServiceError,
    UnsupportedAudioTypeServiceError,
)
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations
from tests.helpers.unit.model_factories import make_conversation, make_message

"""Validate plain audio uploads before calling the shared provider boundary."""


class TestAudioInputsCases:
    @staticmethod
    @pytest.mark.parametrize("size", [0, FILE_SIZE_LIMIT, FILE_SIZE_LIMIT + 1])
    def test_asr_accepts_empty_and_exact_limit_but_rejects_oversized_upload(
        monkeypatch: pytest.MonkeyPatch, size: int
    ) -> None:
        app = AudioAppRef(app_id="app", tenant_id="owner", app_mode="chat")
        contents: list[bytes] = []

        def transcribe(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
            assert app == AudioAppRef(app_id="app", tenant_id="owner", app_mode="chat")
            assert end_user == "provider-user"
            contents.append(content)
            return " transcript "

        monkeypatch.setattr(audio_provider_gateway, "speech_to_text", transcribe)
        content = b"a" * size
        upload = AudioUpload(stream=BytesIO(content), mime_type="audio/x-m4a")
        if size > FILE_SIZE_LIMIT:
            with pytest.raises(AudioTooLargeServiceError, match="Audio size larger than 30 mb"):
                AudioService.invoke_speech_to_text(app, upload, end_user="provider-user")
            assert contents == []
        else:
            assert AudioService.invoke_speech_to_text(app, upload, end_user="provider-user") == {"text": " transcript "}
            assert contents == [content]

    @staticmethod
    @pytest.mark.parametrize("missing", [False, True])
    def test_invalid_upload_does_not_read_stream_or_invoke_provider(
        monkeypatch: pytest.MonkeyPatch, missing: bool
    ) -> None:
        def unexpected_provider(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
            del app, content, end_user
            pytest.fail("Invalid audio reached the provider")

        monkeypatch.setattr(audio_provider_gateway, "speech_to_text", unexpected_provider)
        app = AudioAppRef(app_id="app", tenant_id="owner", app_mode="chat")
        stream = BytesIO(b"unread")
        audio = None if missing else AudioUpload(stream=stream, mime_type="application/octet-stream")
        error = NoAudioUploadedServiceError if missing else UnsupportedAudioTypeServiceError
        with pytest.raises(error):
            AudioService.invoke_speech_to_text(app, audio)
        assert stream.tell() == 0

    @staticmethod
    @pytest.mark.parametrize("mime_type", ["audio/mpeg", "audio/x-wav", "audio/wave", "audio/vnd.wave"])
    def test_asr_accepts_registered_mime_types_of_supported_formats(
        monkeypatch: pytest.MonkeyPatch, mime_type: str
    ) -> None:
        """MP3 and WAV uploads labelled with their standard MIME types reach the provider."""
        contents: list[bytes] = []

        def transcribe(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
            del app, end_user
            contents.append(content)
            return "transcript"

        monkeypatch.setattr(audio_provider_gateway, "speech_to_text", transcribe)
        app = AudioAppRef(app_id="app", tenant_id="owner", app_mode="chat")
        upload = AudioUpload(stream=BytesIO(b"audio"), mime_type=mime_type)

        assert AudioService.invoke_speech_to_text(app, upload) == {"text": "transcript"}
        assert contents == [b"audio"]

    @staticmethod
    def test_provider_exception_propagates_without_losing_details(monkeypatch: pytest.MonkeyPatch) -> None:
        error = RuntimeError("provider transcription failed: timeout")

        def transcribe(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
            del app, content, end_user
            raise error

        monkeypatch.setattr(audio_provider_gateway, "speech_to_text", transcribe)
        app = AudioAppRef(app_id="app", tenant_id="owner", app_mode="chat")
        audio = AudioUpload(stream=BytesIO(b"input"), mime_type="audio/mp3")
        with pytest.raises(RuntimeError) as caught:
            AudioService.invoke_speech_to_text(app, audio)
        assert caught.value is error


"""
Comprehensive unit tests for AudioService.

This test suite provides complete coverage of audio processing operations in Dify,
following TDD principles with the Arrange-Act-Assert pattern.

## Test Coverage

### 1. Speech-to-Text (ASR) Operations (TestAudioServiceASR)
Tests audio transcription functionality:
- Successful transcription for different app modes
- File validation (size, type, presence)
- Feature flag validation (speech-to-text enabled)
- Error handling for various failure scenarios
- Model instance availability checks

### 2. Text-to-Speech (TTS) Operations (TestAudioServiceTTS)
Tests text-to-audio conversion:
- TTS with text input
- TTS with message ID
- Voice selection (explicit and default)
- Feature flag validation (text-to-speech enabled)
- Draft workflow handling
- Streaming response handling
- Error handling for missing/invalid inputs

### 3. TTS Voice Listing (TestAudioServiceTTSVoices)
Tests available voice retrieval:
- Get available voices for a tenant
- Language filtering
- Error handling for missing provider

## Testing Approach

- **Isolation Strategy**: Real ModelManager, model wrappers and plugin clients process audio; only provider
  discovery and daemon transport are isolated. Uploads use FileStorage and persistence uses SQLite.
- **Factory Pattern**: AudioServiceTestDataFactory provides consistent test data
- **Fixtures**: Daemon response data and observations are configured per test method
- **Assertions**: Each test verifies return values, side effects, and error conditions

## Key Concepts

**Audio Formats:**
- Supported: mp3, wav, m4a, flac, ogg, opus, webm
- File size limit: 30 MB

**App Modes:**
- ADVANCED_CHAT/WORKFLOW: Use workflow features
- CHAT/COMPLETION: Use app_model_config

**Feature Flags:**
- speech_to_text: Enables ASR functionality
- text_to_speech: Enables TTS functionality
"""


APP_ID = "11111111-1111-1111-1111-111111111111"
TENANT_ID = "22222222-2222-2222-2222-222222222222"
MESSAGE_ID = "33333333-3333-3333-3333-333333333333"
CONVERSATION_ID = "44444444-4444-4444-4444-444444444444"
END_USER_ID = "55555555-5555-5555-5555-555555555555"
ACCOUNT_ID = "66666666-6666-6666-6666-666666666666"
OTHER_ID = "77777777-7777-7777-7777-777777777777"


def _message(*, answer: str = "Message answer") -> Message:
    message = make_message(
        message_id=MESSAGE_ID,
        app_id=APP_ID,
        conversation_id=CONVERSATION_ID,
        inputs={},
        query="Question",
        message={"role": "user", "content": "Question"},
        answer=answer,
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        status=MessageStatus.NORMAL,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=ACCOUNT_ID,
    )

    conversation = make_conversation(
        conversation_id=CONVERSATION_ID,
        app_id=APP_ID,
        mode=_audio_service_AppMode.CHAT,
        inputs={},
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=ACCOUNT_ID,
    )
    conversation.messages.append(message)
    return message


class AudioServiceTestDataFactory:
    """
    Factory for persisted application configuration and real upload streams.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_app_mock(
        self,
        app_id: str = APP_ID,
        mode: _audio_service_AppMode = _audio_service_AppMode.CHAT,
        tenant_id: str = TENANT_ID,
        *,
        workflow: Workflow | None = None,
        app_model_config: AppModelConfig | None = None,
        **kwargs: object,
    ) -> _audio_service_App:
        """
        Create and persist an App model.

        Args:
            app_id: Unique identifier for the app
            mode: App mode (CHAT, ADVANCED_CHAT, WORKFLOW, etc.)
            tenant_id: Tenant identifier
            **kwargs: Additional attributes to set on the mock

        Returns:
            Persisted App model with specified attributes
        """
        app = _audio_service_App(
            id=app_id,
            tenant_id=tenant_id,
            name="Audio test app",
            description="",
            mode=mode,
            icon_type=None,
            icon=None,
            icon_background=None,
            enable_site=False,
            enable_api=False,
            workflow_id=workflow.id if workflow else None,
            app_model_config_id=app_model_config.id if app_model_config else None,
        )
        for key, value in kwargs.items():
            setattr(app, key, value)
        self.session.add(app)
        self.session.commit()
        return app

    def create_workflow_mock(self, features_dict: dict[str, object] | None = None, **kwargs: object) -> Workflow:
        """
        Create and persist a Workflow model.

        Args:
            features_dict: Dictionary of workflow features
            **kwargs: Additional attributes to set on the mock

        Returns:
            Persisted Workflow model with specified attributes
        """
        workflow = Workflow(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            app_id=APP_ID,
            type=WorkflowType.CHAT,
            version=Workflow.VERSION_DRAFT,
            graph="{}",
            _features=json.dumps(features_dict or {}),
            created_by=ACCOUNT_ID,
        )
        for key, value in kwargs.items():
            setattr(workflow, key, value)
        self.session.add(workflow)
        self.session.commit()
        return workflow

    def create_app_model_config_mock(
        self,
        speech_to_text_dict: dict[str, object] | None = None,
        text_to_speech_dict: dict[str, object] | None = None,
        *,
        app_id: str = APP_ID,
        **kwargs: object,
    ) -> AppModelConfig:
        """
        Create and persist an AppModelConfig model.

        Args:
            speech_to_text_dict: Speech-to-text configuration
            text_to_speech_dict: Text-to-speech configuration
            **kwargs: Additional attributes to set on the mock

        Returns:
            Persisted AppModelConfig model with specified attributes
        """
        config = AppModelConfig(
            app_id=app_id,
            speech_to_text=json.dumps(speech_to_text_dict or {"enabled": False}),
            text_to_speech=json.dumps(text_to_speech_dict or {"enabled": False}),
        )
        for key, value in kwargs.items():
            setattr(config, key, value)
        self.session.add(config)
        self.session.commit()
        return config

    @staticmethod
    def create_file_storage(
        filename: str = "test.mp3",
        mimetype: str = "audio/mp3",
        content: bytes = b"fake audio content",
    ) -> FileStorage:
        """Create an upload with an in-memory byte stream and the requested MIME type."""
        return FileStorage(stream=BytesIO(content), filename=filename, content_type=mimetype)


class TestAudioServiceCases:
    @staticmethod
    @pytest.fixture
    def audio_provider(audio_runtime: AudioRuntimeObservations, app: Flask) -> Iterator[AudioRuntimeObservations]:
        # Real plugin TTS returns a stream, so the compatibility response needs a request context.
        with app.test_request_context("/text-to-audio", method="POST"):
            yield audio_runtime

    @staticmethod
    @pytest.fixture
    def factory(sqlite_session: Session) -> AudioServiceTestDataFactory:
        """Provide the test data factory to all tests."""
        return AudioServiceTestDataFactory(sqlite_session)

    @staticmethod
    @pytest.mark.parametrize("consumed_chunks", [0, 1, 2, None])
    def test_tts_response_closes_retained_provider_stream(consumed_chunks: int | None) -> None:
        closed: list[bool] = []
        audio_chunks = [b"RIFF\x24\x00\x00\x00WAVE" + b"\x00" * 32, b"first-tail", b"second-tail"]

        def chunks() -> Generator[bytes]:
            try:
                for chunk in audio_chunks:
                    assert has_request_context()
                    assert request.path == "/text-to-audio"
                    yield chunk
            finally:
                closed.append(True)

        source = chunks()
        app = Flask(__name__)
        with app.test_request_context("/text-to-audio", method="POST"):
            response = create_tts_response(source, "audio/x-wav")

        assert response.status_code == 200
        assert dict(response.headers) == {"Content-Type": "audio/wav"}
        assert response.is_streamed
        assert closed == []
        try:
            iterator = iter(response.response)
            if consumed_chunks is None:
                assert list(iterator) == audio_chunks
                assert closed == [True]
            else:
                assert [next(iterator) for _ in range(consumed_chunks)] == audio_chunks[:consumed_chunks]
                assert closed == []
        finally:
            response.close()
            response.close()

        assert closed == [True]
        with pytest.raises(StopIteration):
            next(source)

    class TestAudioServiceASR:
        """Test speech-to-text (ASR) operations."""

        @pytest.fixture(autouse=True)
        def _bind_sqlite_session(self, sqlite_session: Session) -> None:
            self.session = sqlite_session

        def test_transcript_asr_success_chat_mode(
            self, audio_provider: AudioRuntimeObservations, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test successful ASR transcription in CHAT mode."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )
            file = factory.create_file_storage()

            audio_provider.speech_to_text_result = "Transcribed text"

            # Act
            result = AudioService.transcript_asr(app_model=app, file=file, session=self.session, end_user="user-123")

            # Assert
            assert result == {"text": "Transcribed text"}
            assert audio_provider.speech_to_text_calls == [b"fake audio content"]
            assert audio_provider.runtime_calls[0]["request_metadata"] == {
                "app_type": CreditUsageAppType.CHATBOT,
                "created_by": CreditUsageCreatedBy.AUDIO,
            }
            assert audio_provider.manager_requests == [
                {
                    "tenant_id": app.tenant_id,
                    "user_id": "user-123",
                    "request_metadata": {
                        "app_type": CreditUsageAppType.CHATBOT,
                        "created_by": CreditUsageCreatedBy.AUDIO,
                    },
                },
            ]

        def test_transcript_asr_accepts_x_m4a_mimetype(
            self, audio_provider: AudioRuntimeObservations, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test that the x-m4a MIME alias follows the normal m4a transcription flow."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(mode=_audio_service_AppMode.CHAT, app_model_config=app_model_config)
            file = factory.create_file_storage(filename="audio.m4a", mimetype="audio/x-m4a")
            audio_provider.speech_to_text_result = "M4A transcript"

            # Act
            result = AudioService.transcript_asr(app_model=app, file=file, session=self.session)

            # Assert
            assert result == {"text": "M4A transcript"}
            assert audio_provider.speech_to_text_calls == [b"fake audio content"]

        def test_transcript_asr_success_advanced_chat_mode(
            self, audio_provider: AudioRuntimeObservations, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test successful ASR transcription in ADVANCED_CHAT mode."""
            # Arrange
            workflow = factory.create_workflow_mock(features_dict={"speech_to_text": {"enabled": True}})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.ADVANCED_CHAT,
                workflow=workflow,
            )
            file = factory.create_file_storage()

            audio_provider.speech_to_text_result = "Workflow transcribed text"

            # Act
            result = AudioService.transcript_asr(app_model=app, file=file, session=self.session)

            # Assert
            assert result == {"text": "Workflow transcribed text"}

        def test_transcript_asr_success_published_agent_mode(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
        ) -> None:
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT)
            file = factory.create_file_storage()
            agent_soul = AgentSoulConfig.model_validate({"app_features": {"speech_to_text": {"enabled": True}}})
            agent = Agent(
                tenant_id=app.tenant_id,
                app_id=app.id,
                name="Audio agent",
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
            )
            self.session.add(agent)
            self.session.flush()
            snapshot = AgentConfigSnapshot(
                tenant_id=app.tenant_id, agent_id=agent.id, version=1, config_snapshot=agent_soul
            )
            self.session.add(snapshot)
            self.session.flush()
            agent.active_config_snapshot_id = snapshot.id
            self.session.commit()
            audio_provider.speech_to_text_result = "Published Agent transcript"

            result = AudioService.transcript_asr(app_model=app, file=file, session=self.session, end_user="end-user-1")

            assert result == {"text": "Published Agent transcript"}
            assert audio_provider.manager_requests == [
                {
                    "tenant_id": app.tenant_id,
                    "user_id": "end-user-1",
                    "request_metadata": {
                        "app_type": CreditUsageAppType.AGENT_V2,
                        "created_by": CreditUsageCreatedBy.AUDIO,
                    },
                },
            ]

        def test_transcript_asr_legacy_agent_falls_back_to_app_model_config(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
        ) -> None:
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT, app_model_config=app_model_config)
            file = factory.create_file_storage()
            audio_provider.speech_to_text_result = "Legacy Agent transcript"

            result = AudioService.transcript_asr(app_model=app, file=file, session=self.session)

            assert result == {"text": "Legacy Agent transcript"}

        def test_transcript_agent_asr_uses_agent_soul_feature(
            self, audio_provider: AudioRuntimeObservations, factory: AudioServiceTestDataFactory
        ) -> None:
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT)
            file = factory.create_file_storage()
            agent_soul = AgentSoulConfig.model_validate({"app_features": {"speech_to_text": {"enabled": True}}})
            audio_provider.speech_to_text_result = "Agent transcript"

            result = AudioService.transcript_agent_asr(
                app_model=app,
                agent_soul=agent_soul,
                file=file,
                session=self.session,
                end_user="account-1",
            )

            assert result == {"text": "Agent transcript"}
            assert audio_provider.manager_requests == [
                {
                    "tenant_id": app.tenant_id,
                    "user_id": "account-1",
                    "request_metadata": {
                        "app_type": CreditUsageAppType.AGENT_V2,
                        "created_by": CreditUsageCreatedBy.AUDIO,
                    },
                },
            ]

        @pytest.mark.parametrize(
            "agent_soul",
            [
                AgentSoulConfig(),
                AgentSoulConfig.model_validate({"app_features": {"speech_to_text": {"enabled": False}}}),
            ],
        )
        def test_transcript_agent_asr_rejects_disabled_feature(
            self, factory: AudioServiceTestDataFactory, agent_soul: AgentSoulConfig
        ) -> None:
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT)
            file = factory.create_file_storage()

            with pytest.raises(SpeechToTextDisabledServiceError):
                AudioService.transcript_agent_asr(app_model=app, agent_soul=agent_soul, file=file, session=self.session)

        def test_transcript_agent_asr_preserves_legacy_feature_fallback(
            self, audio_provider: AudioRuntimeObservations, factory: AudioServiceTestDataFactory
        ) -> None:
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT, app_model_config=app_model_config)
            file = factory.create_file_storage()
            audio_provider.speech_to_text_result = "Legacy feature transcript"

            result = AudioService.transcript_agent_asr(
                app_model=app,
                agent_soul=AgentSoulConfig(),
                file=file,
                session=self.session,
            )

            assert result == {"text": "Legacy feature transcript"}

        def test_transcript_agent_asr_soul_disabled_overrides_legacy_feature(
            self, factory: AudioServiceTestDataFactory
        ) -> None:
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(mode=_audio_service_AppMode.AGENT, app_model_config=app_model_config)
            file = factory.create_file_storage()
            agent_soul = AgentSoulConfig.model_validate({"app_features": {"speech_to_text": {"enabled": False}}})

            with pytest.raises(SpeechToTextDisabledServiceError):
                AudioService.transcript_agent_asr(app_model=app, agent_soul=agent_soul, file=file, session=self.session)

        def test_transcript_asr_raises_error_when_feature_disabled_chat_mode(
            self, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test that ASR raises error when speech-to-text is disabled in CHAT mode."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": False})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )
            file = factory.create_file_storage()

            # Act & Assert
            with pytest.raises(SpeechToTextDisabledServiceError):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

        def test_transcript_asr_raises_error_when_feature_disabled_workflow_mode(
            self, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test that ASR raises error when speech-to-text is disabled in WORKFLOW mode."""
            # Arrange
            workflow = factory.create_workflow_mock(features_dict={"speech_to_text": {"enabled": False}})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.WORKFLOW,
                workflow=workflow,
            )
            file = factory.create_file_storage()

            # Act & Assert
            with pytest.raises(SpeechToTextDisabledServiceError):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

        def test_transcript_asr_raises_error_when_workflow_missing(self, factory: AudioServiceTestDataFactory) -> None:
            """Test that ASR raises error when workflow is missing in WORKFLOW mode."""
            # Arrange
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.WORKFLOW,
                workflow=None,
            )
            file = factory.create_file_storage()

            # Act & Assert
            with pytest.raises(SpeechToTextDisabledServiceError):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

        def test_transcript_asr_raises_error_when_no_file_uploaded(self, factory: AudioServiceTestDataFactory) -> None:
            """Test that ASR raises error when no file is uploaded."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )

            # Act & Assert
            with pytest.raises(NoAudioUploadedServiceError):
                AudioService.transcript_asr(app_model=app, file=None, session=self.session)

        def test_transcript_asr_raises_error_for_unsupported_audio_type(
            self, factory: AudioServiceTestDataFactory
        ) -> None:
            """Test that ASR raises error for unsupported audio file types."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )
            file = factory.create_file_storage(mimetype="video/mp4")

            # Act & Assert
            with pytest.raises(UnsupportedAudioTypeServiceError):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

        def test_transcript_asr_raises_error_for_large_file(self, factory: AudioServiceTestDataFactory) -> None:
            """Test that ASR raises error when file exceeds size limit (30MB)."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )
            # Create file larger than 30MB
            large_content = b"x" * (31 * 1024 * 1024)
            file = factory.create_file_storage(content=large_content)

            # Act & Assert
            with pytest.raises(AudioTooLargeServiceError, match="Audio size larger than 30 mb"):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

        @pytest.mark.parametrize("legacy_null", [False, True])
        def test_transcript_asr_raises_error_when_no_model_instance(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            monkeypatch: pytest.MonkeyPatch,
            legacy_null: bool,
        ) -> None:
            """Test that ASR raises error when no model instance is available."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(speech_to_text_dict={"enabled": True})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )
            file = factory.create_file_storage()

            audio_provider.default_available = False

            # Act & Assert
            # The real manager raises for absent defaults. Explicitly retain the legacy null-return guard too.
            if legacy_null:
                monkeypatch.setattr(ModelManager, "get_default_model_instance", lambda *_args, **_kwargs: None)
            with pytest.raises(
                ProviderNotSupportSpeechToTextServiceError if legacy_null else ProviderTokenNotInitError
            ):
                AudioService.transcript_asr(app_model=app, file=file, session=self.session)

    class TestAudioServiceTTS:
        """Test text-to-speech (TTS) operations."""

        def test_legacy_tts_preserves_the_callers_uncommitted_transaction(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            app = factory.create_app_mock()
            sqlite_session.add(_message())
            sqlite_session.flush()
            audio_provider.tts_result = b"pending message audio"

            result = AudioService.transcript_tts(
                app_model=app,
                session=sqlite_session,
                message_ref=MessageRef(
                    app=AppRef(tenant_id=TENANT_ID, app_id=APP_ID), message_id=MESSAGE_ID, account_id=ACCOUNT_ID
                ),
                voice="pending-voice",
            )

            assert result is not None
            assert result.get_data() == b"pending message audio"
            assert sqlite_session.in_transaction()
            assert audio_provider.tts_calls == [{"content_text": "Message answer", "voice": "pending-voice"}]
            sqlite_session.rollback()
            assert sqlite_session.get(Message, MESSAGE_ID) is None

        def test_transcript_tts_with_text_success(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test successful TTS with text input."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True, "voice": "en-US-Neural"}
            )
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )

            audio_provider.tts_result = b"audio data"

            # Act
            result = AudioService.transcript_tts(
                app_model=app,
                session=sqlite_session,
                text="Hello world",
                voice="en-US-Neural",
                end_user="user-123",
            )

            # Assert
            assert result is not None
            assert result.content_type == "audio/mpeg"
            assert result.get_data() == b"audio data"
            assert audio_provider.manager_requests == [
                {
                    "tenant_id": app.tenant_id,
                    "user_id": "user-123",
                    "request_metadata": {
                        "app_type": CreditUsageAppType.CHATBOT,
                        "created_by": CreditUsageCreatedBy.AUDIO,
                    },
                },
            ]
            assert audio_provider.tts_calls == [{"content_text": "Hello world", "voice": "en-US-Neural"}]
            assert audio_provider.runtime_calls[0]["request_metadata"] == {
                "app_type": CreditUsageAppType.CHATBOT,
                "created_by": CreditUsageCreatedBy.AUDIO,
            }

        def test_transcript_tts_with_default_voice(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test TTS uses default voice when none specified."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True, "voice": "default-voice"}
            )
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )

            audio_provider.tts_result = b"audio data"

            # Act
            result = AudioService.transcript_tts(
                app_model=app,
                session=sqlite_session,
                text="Test",
            )

            # Assert
            assert result is not None
            assert result.content_type == "audio/mpeg"
            assert result.get_data() == b"audio data"
            # Verify default voice was used
            assert audio_provider.tts_calls == [{"content_text": "Test", "voice": "default-voice"}]

        def test_transcript_tts_gets_first_available_voice_when_none_configured(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test TTS gets first available voice when none is configured."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True}  # No voice specified
            )
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )

            audio_provider.voices = [{"name": "Automatic", "value": "auto-voice"}]
            audio_provider.tts_result = b"audio data"

            # Act
            result = AudioService.transcript_tts(
                app_model=app,
                session=sqlite_session,
                text="Test",
            )

            # Assert
            assert result is not None
            assert result.content_type == "audio/mpeg"
            assert result.get_data() == b"audio data"
            assert audio_provider.tts_calls == [{"content_text": "Test", "voice": "auto-voice"}]

        def test_transcript_tts_workflow_mode_with_draft(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test TTS in WORKFLOW mode with draft workflow."""
            # Arrange
            factory.create_workflow_mock(features_dict={"text_to_speech": {"enabled": True, "voice": "draft-voice"}})
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.WORKFLOW,
            )

            audio_provider.tts_result = b"draft audio"
            # WorkflowService constructs its default repository from db.engine.
            # Leave that database empty so the draft must come from sqlite_session.
            flask_app = Flask(__name__)
            flask_app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
            db.init_app(flask_app)
            with flask_app.app_context():
                try:
                    result = AudioService.transcript_tts(
                        app_model=app,
                        session=sqlite_session,
                        text="Draft test",
                        is_draft=True,
                    )
                finally:
                    db.session.remove()
                    db.engine.dispose()

            # Assert
            assert result is not None
            assert result.content_type == "audio/mpeg"
            assert result.get_data() == b"draft audio"
            assert audio_provider.tts_calls == [{"content_text": "Draft test", "voice": "draft-voice"}]

        def test_transcript_tts_message_id_uses_provided_session(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test TTS message lookup uses the injected session."""
            # Arrange
            app = factory.create_app_mock(app_id=APP_ID, tenant_id=TENANT_ID, mode=_audio_service_AppMode.CHAT)
            message_ref = MessageRef(
                app=AppRef(tenant_id=TENANT_ID, app_id=APP_ID),
                message_id=MESSAGE_ID,
                account_id=ACCOUNT_ID,
            )
            sqlite_session.add(_message())
            sqlite_session.commit()

            audio_provider.tts_result = b"message audio"

            # Act
            for wrong_ref in (
                MessageRef(
                    app=AppRef(tenant_id=TENANT_ID, app_id=OTHER_ID),
                    message_id=MESSAGE_ID,
                    end_user_id=END_USER_ID,
                    account_id=ACCOUNT_ID,
                ),
                MessageRef(
                    app=AppRef(tenant_id=TENANT_ID, app_id=APP_ID),
                    message_id=MESSAGE_ID,
                    end_user_id=OTHER_ID,
                    account_id=ACCOUNT_ID,
                ),
                MessageRef(
                    app=AppRef(tenant_id=TENANT_ID, app_id=APP_ID),
                    message_id=MESSAGE_ID,
                    end_user_id=END_USER_ID,
                    account_id=OTHER_ID,
                ),
            ):
                assert (
                    AudioService.transcript_tts(
                        app_model=app,
                        session=sqlite_session,
                        message_ref=wrong_ref,
                        voice="message-voice",
                    )
                    is None
                )

            result = AudioService.transcript_tts(
                app_model=app,
                session=sqlite_session,
                message_ref=message_ref,
                voice="message-voice",
            )

            # Assert
            assert result is not None
            assert result.content_type == "audio/mpeg"
            assert result.get_data() == b"message audio"
            assert audio_provider.tts_calls == [{"content_text": "Message answer", "voice": "message-voice"}]

        def test_transcript_tts_uses_detected_wav_mime_type_for_streams(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
            app: Flask,
        ) -> None:
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True, "voice": "en-US-Neural"}
            )
            app_model = factory.create_app_mock(mode=_audio_service_AppMode.CHAT, app_model_config=app_model_config)
            audio_provider.tts_result = (
                chunk for chunk in [b"RIFF\x24\x00\x00\x00WAVEfmt ", b"\x10\x00\x00\x00audio-data"]
            )
            # Legacy plugins without format metadata must use the detected container.
            audio_provider.model_properties = {}

            with app.test_request_context("/text-to-audio", method="POST"):
                result = AudioService.transcript_tts(
                    app_model=app_model,
                    session=sqlite_session,
                    text="Hello world",
                    voice="en-US-Neural",
                )

            assert result is not None
            assert result.content_type == "audio/wav"
            assert result.get_data() == b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-data"

        def test_transcript_tts_returns_provider_output_error_for_mime_magic_mismatch(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
            app: Flask,
        ) -> None:
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True, "voice": "en-US-Neural"}
            )
            app_model = factory.create_app_mock(mode=_audio_service_AppMode.CHAT, app_model_config=app_model_config)
            audio_provider.tts_result = (
                chunk
                for chunk in [TTSAudioChunk(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-data", "audio/mpeg")]
            )

            with app.test_request_context("/text-to-audio", method="POST"):
                with pytest.raises(InvokeBadRequestError, match="declared audio/mpeg, detected audio/wav"):
                    AudioService.transcript_tts(
                        app_model=app_model,
                        session=sqlite_session,
                        text="Hello world",
                        voice="en-US-Neural",
                    )

        def test_transcript_tts_raises_error_when_text_missing(
            self,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test that TTS raises error when text is missing."""
            # Arrange
            app = factory.create_app_mock()

            # Act & Assert
            with pytest.raises(ValueError, match="Text is required"):
                AudioService.transcript_tts(app_model=app, session=sqlite_session, text=None)

        def test_transcript_tts_raises_error_when_no_voices_available(
            self,
            audio_provider: AudioRuntimeObservations,
            factory: AudioServiceTestDataFactory,
            sqlite_session: Session,
        ) -> None:
            """Test that TTS raises error when no voices are available."""
            # Arrange
            app_model_config = factory.create_app_model_config_mock(
                text_to_speech_dict={"enabled": True}  # No voice specified
            )
            app = factory.create_app_mock(
                mode=_audio_service_AppMode.CHAT,
                app_model_config=app_model_config,
            )

            audio_provider.voices = []

            # Act & Assert
            with pytest.raises(ValueError, match="Sorry, no voice available"):
                AudioService.transcript_tts(app_model=app, session=sqlite_session, text="Test")

    class TestAudioServiceTTSVoices:
        """Test TTS voice listing operations."""

        def test_transcript_tts_voices_success(self, audio_provider: AudioRuntimeObservations) -> None:
            """Test successful retrieval of TTS voices."""
            # Arrange
            tenant_id = "tenant-123"
            language = "en-US"

            expected_voices: list[TTSModelVoice] = [
                {"name": "Voice 1", "value": "voice-1"},
                {"name": "Voice 2", "value": "voice-2"},
            ]

            audio_provider.voices = expected_voices

            # Act
            result = AudioService.transcript_tts_voices(tenant_id=tenant_id, language=language)

            # Assert
            assert result == expected_voices
            assert audio_provider.voice_calls == [(language,)]

        @pytest.mark.parametrize("legacy_null", [False, True])
        def test_transcript_tts_voices_raises_error_when_no_model_instance(
            self, audio_provider: AudioRuntimeObservations, monkeypatch: pytest.MonkeyPatch, legacy_null: bool
        ) -> None:
            """Test that TTS voices raises error when no model instance is available."""
            # Arrange
            tenant_id = "tenant-123"
            language = "en-US"

            audio_provider.default_available = False

            # Act & Assert
            if legacy_null:
                monkeypatch.setattr(ModelManager, "get_default_model_instance", lambda *_args, **_kwargs: None)
            with pytest.raises(
                ProviderNotSupportTextToSpeechServiceError if legacy_null else ProviderTokenNotInitError
            ):
                AudioService.transcript_tts_voices(tenant_id=tenant_id, language=language)

        def test_transcript_tts_voices_propagates_exceptions(self, audio_provider: AudioRuntimeObservations) -> None:
            """Test that TTS voices propagates exceptions from model instance."""
            # Arrange
            tenant_id = "tenant-123"
            language = "en-US"

            audio_provider.voices_error = RuntimeError("Model error")

            # Act & Assert
            with pytest.raises(RuntimeError, match="Model error"):
                AudioService.transcript_tts_voices(tenant_id=tenant_id, language=language)
