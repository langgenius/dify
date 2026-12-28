"""App audio use cases. Finish all App and Agent reads before upload or provider I/O."""

from typing import Protocol

from enums.agent import AgentConfigDraftType
from machinery.context import RequestContext
from services.app.audio.contracts import (
    AudioAppRef,
    AudioOutput,
    AudioUpload,
    AudioVoice,
    InstalledAudioAppRef,
    SpeechRequest,
    SpeechSource,
    WebAudioAppRef,
)
from services.app.audio.upload import read_audio
from services.entities.message_entities import MessageActor
from services.entities.passport_entities import WebAppGrant
from services.errors.app import ConsoleAppNotFoundError
from services.errors.audio import AudioTextRequiredError, SpeechToTextDisabledServiceError, TextToSpeechDisabledError
from services.installed_app_access_service import InstalledAppAccessDeniedError


class PublishedAudioStore(Protocol):
    """Read published Apps under the admitted owner, closing each session before return."""

    def get_published_asr(self, app: AudioAppRef) -> bool:
        """Recheck the admitted public App owner and mode before reading published STT."""
        ...

    def get_published_tts_source(self, app: AudioAppRef, actor: MessageActor, message_id: str | None) -> SpeechSource:
        """Recheck the App and read its published settings and caller-owned answer."""
        ...


class AppAudioStore(Protocol):
    """Read Studio visibility, messages and draft settings in short sessions."""

    def get_app_asr(self, context: RequestContext, app_id: str) -> tuple[AudioAppRef, bool]:
        """Require a supported chat App and read published STT, preserving missing-version errors."""
        ...

    def get_app_tts_source(
        self, context: RequestContext, app_id: str, *, message_id: str | None, read_draft: bool
    ) -> SpeechSource:
        """Read an account-owned answer and draft settings when an explicit voice is absent."""
        ...

    def require_audio_app(self, context: RequestContext, app_id: str) -> AudioAppRef:
        """Reject missing or hidden Apps before parsing a TTS request."""
        ...


class AgentAudioStore(Protocol):
    """Read existing runtime Apps and scoped Agent drafts without provisioning or writing."""

    def get_agent_asr(self, *, tenant_id: str, agent_id: str, account_id: str, build: bool) -> tuple[AudioAppRef, bool]:
        """Reject a missing runtime App or draft and return the effective STT setting."""
        ...

    def get_agent_tts_source(
        self, *, tenant_id: str, agent_id: str, account_id: str, message_id: str | None
    ) -> SpeechSource:
        """Return the persisted runtime App and an eligible account-owned answer, if any."""
        ...

    def resolve_existing_runtime_app_id(self, *, tenant_id: str, agent_id: str) -> str:
        """Require an existing tenant-owned runtime App without materializing one."""
        ...


class AudioUserAccess(Protocol):
    def require_passport_access(self, *, app_id: str, grant: WebAppGrant) -> None: ...

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool: ...


class AudioProvider(Protocol):
    """Use detached inputs. Never retain database state in a provider stream."""

    def speech_to_text(self, *, app: AudioAppRef, content: bytes, end_user: str | None) -> str: ...
    def text_to_speech(
        self, *, app: AudioAppRef, text: str, voice: str | None, end_user: str | None
    ) -> AudioOutput: ...
    def get_voices(self, *, tenant_id: str, language: str) -> list[AudioVoice]: ...


class AppAudioService:
    def __init__(
        self,
        *,
        apps: AppAudioStore,
        published: PublishedAudioStore,
        agents: AgentAudioStore,
        provider: AudioProvider,
        access: AudioUserAccess,
    ) -> None:
        """Bind scoped readers and a provider without opening a session."""
        self._published = published
        self._apps = apps
        self._agents = agents
        self._provider = provider
        self._access = access

    def _recheck_user_access(self, app: AudioAppRef) -> None:
        """Call external policy only after the published configuration read has closed."""
        if isinstance(app, WebAudioAppRef) and app.grant is not None:
            self._access.require_passport_access(app_id=app.app_id, grant=app.grant)
        elif isinstance(app, InstalledAudioAppRef) and not self._access.is_user_allowed(
            user_id=app.account_id, app_id=app.app_id
        ):
            raise InstalledAppAccessDeniedError()

    def transcript_asr(
        self, *, app: AudioAppRef, audio: AudioUpload | bytes | None, end_user: str | None = None
    ) -> dict[str, str]:
        """Enforce the owner's published STT configuration for every runtime surface."""
        enabled = self._published.get_published_asr(app)
        self._recheck_user_access(app)
        if not enabled:
            raise SpeechToTextDisabledServiceError()
        return self._transcribe(AudioAppRef(app.app_id, app.tenant_id, app.app_mode), audio, end_user)

    def transcript_tts(
        self, *, app: AudioAppRef, actor: MessageActor, request: SpeechRequest, end_user: str | None = None
    ) -> AudioOutput | None:
        """A voice override selects a voice only after the published feature check."""
        source = self._published.get_published_tts_source(app, actor, request.message_id)
        self._recheck_user_access(app)
        if source.settings is None or not source.settings.enabled:
            raise TextToSpeechDisabledError()
        return self._synthesize(source, request, end_user)

    def admit_dictation(self, context: RequestContext, app_id: str) -> AudioAppRef:
        """Editor instructions are available only on workflow and chatflow canvases."""
        app = self._apps.require_audio_app(context, app_id)
        if app.app_mode not in {"workflow", "advanced-chat"}:
            raise ConsoleAppNotFoundError()
        return app

    def dictate(self, context: RequestContext, app: AudioAppRef, content: bytes) -> dict[str, str]:
        """Recheck the editor's app after upload without consulting the published app's ASR settings."""
        if self.admit_dictation(context, app.app_id) != app:
            raise ConsoleAppNotFoundError()
        return self._transcribe(app, content)

    def admit_transcription(self, context: RequestContext, app_id: str) -> AudioAppRef:
        """Require visibility and enabled ASR before parsing an upload or starting transcription."""
        app, enabled = self._apps.get_app_asr(context, app_id)
        if not enabled:
            raise SpeechToTextDisabledServiceError()
        return app

    def transcribe(self, context: RequestContext, app: AudioAppRef, content: bytes) -> dict[str, str]:
        """After validating an upload and caller, transcribe only if the same visible App still allows ASR."""
        current = self.admit_transcription(context, app.app_id)
        if current != app:
            raise ConsoleAppNotFoundError()
        return self._transcribe(current, content)

    def transcribe_agent(
        self,
        context: RequestContext,
        *,
        agent_id: str,
        draft_type: AgentConfigDraftType,
        audio: AudioUpload | None,
    ) -> dict[str, str]:
        """Read the admitted Agent runtime App and select the shared or account-owned draft."""
        app, enabled = self._agents.get_agent_asr(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            account_id=context.account_id,
            build=draft_type == AgentConfigDraftType.DEBUG_BUILD,
        )
        if not enabled:
            raise SpeechToTextDisabledServiceError()
        return self._transcribe(app, audio)

    def _transcribe(
        self, app: AudioAppRef, audio: AudioUpload | bytes | None, end_user: str | None = None
    ) -> dict[str, str]:
        content = audio if isinstance(audio, bytes) else read_audio(audio)
        return {"text": self._provider.speech_to_text(app=app, content=content, end_user=end_user)}

    def admit_app(self, context: RequestContext, app_id: str) -> AudioAppRef:
        """Establish visibility before parsing a TTS body or language query."""
        return self._apps.require_audio_app(context, app_id)

    def synthesize(self, context: RequestContext, app: AudioAppRef, request: SpeechRequest) -> AudioOutput | None:
        """Always recheck the admitted App. An explicit preview voice skips only the draft settings."""
        source = self._apps.get_app_tts_source(
            context, app.app_id, message_id=request.message_id, read_draft=request.voice is None
        )
        if source.app != app:
            raise ConsoleAppNotFoundError()
        if source.settings is not None and not source.settings.enabled:
            raise TextToSpeechDisabledError()
        return self._synthesize(source, request)

    def synthesize_agent(self, context: RequestContext, agent_id: str, request: SpeechRequest) -> AudioOutput | None:
        """Synthesize on an existing Agent App without creating a backing App."""
        source = self._agents.get_agent_tts_source(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            account_id=context.account_id,
            message_id=request.message_id,
        )
        return self._synthesize(source, request)

    def _synthesize(
        self, source: SpeechSource, request: SpeechRequest, end_user: str | None = None
    ) -> AudioOutput | None:
        """Never substitute preview text for an unavailable answer or a published voice for a draft."""
        text = source.message_answer if request.message_id is not None else request.text
        if text is None or not (text := text.strip()):
            if request.message_id is not None:
                return None
            raise AudioTextRequiredError()
        voice = request.voice
        if voice is None and source.settings is not None:
            voice = source.settings.voice
        return self._provider.text_to_speech(app=source.app, text=text, voice=voice, end_user=end_user)

    def voices(self, app: AudioAppRef, language: str) -> list[AudioVoice]:
        """Discover tenant voices using the App admitted before query validation."""
        return self._provider.get_voices(tenant_id=app.tenant_id, language=language)

    def agent_voices(self, context: RequestContext, agent_id: str, language: str) -> list[AudioVoice]:
        """Discover tenant voices only for an existing Agent runtime App."""
        self._agents.resolve_existing_runtime_app_id(tenant_id=context.active_workspace_id, agent_id=agent_id)
        return self._provider.get_voices(tenant_id=context.active_workspace_id, language=language)
