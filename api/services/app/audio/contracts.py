"""Plain audio values shared by the application and provider boundary."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import IO, TypedDict

from services.auth.api_key_contracts import ServiceApiCredential
from services.entities.passport_entities import WebAppGrant


class AudioVoice(TypedDict):
    """A voice identifier and its display name."""

    name: str
    value: str


@dataclass(frozen=True, slots=True)
class AudioAppRef:
    """App identity and mode snapshot; tenant_id identifies the app's owner."""

    app_id: str
    tenant_id: str
    app_mode: str


@dataclass(frozen=True, slots=True)
class ServiceApiAudioAppRef(AudioAppRef):
    """Only the workflow checked by Service API admission can supply settings."""

    workflow_id: str | None
    credential: ServiceApiCredential
    end_user_id: str
    external_user_id: str | None


@dataclass(frozen=True, slots=True)
class WebAudioAppRef(AudioAppRef):
    app_code: str
    end_user_id: str
    grant: WebAppGrant | None


@dataclass(frozen=True, slots=True)
class InstalledAudioAppRef(AudioAppRef):
    installation_id: str
    installing_tenant_id: str
    account_id: str


@dataclass(frozen=True, slots=True)
class AudioUpload:
    stream: IO[bytes]
    mime_type: str


@dataclass(frozen=True, slots=True)
class AudioOutput:
    data: Iterable[bytes] | bytes | bytearray | memoryview
    mime_type: str | None


@dataclass(frozen=True, slots=True)
class SpeechSettings:
    """A missing workflow disables TTS. No voice delegates to the provider default."""

    enabled: bool
    voice: str | None


@dataclass(frozen=True, slots=True)
class SpeechSource:
    """An admitted App and a detached answer from a live conversation owned by the caller."""

    app: AudioAppRef
    message_answer: str | None
    # Only Studio previews may omit settings.
    settings: SpeechSettings | None = None


@dataclass(frozen=True, slots=True)
class SpeechRequest:
    """A nonempty message ID overrides text. A missing voice requests the configured default."""

    # A message ID can supply the text on published endpoints.
    text: str | None
    voice: str | None
    message_id: str | None

    def __post_init__(self) -> None:
        """Clients encode an unset voice or message selection as an empty string."""
        if self.voice == "":
            object.__setattr__(self, "voice", None)
        if self.message_id == "":
            object.__setattr__(self, "message_id", None)
