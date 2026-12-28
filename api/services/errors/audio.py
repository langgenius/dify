class NoAudioUploadedServiceError(Exception):
    pass


class AudioTooLargeServiceError(Exception):
    pass


class UnsupportedAudioTypeServiceError(Exception):
    pass


class SpeechToTextDisabledServiceError(Exception):
    """Raised when the effective app configuration disables speech-to-text."""


class AudioProviderError(Exception):
    """A provider failed with details that may contain credentials."""


class AudioInputError(ValueError):
    """An audio request error whose message is safe for the client."""


class AudioTextRequiredError(AudioInputError):
    def __init__(self) -> None:
        super().__init__("Text is required")


class AudioVoiceUnavailableError(AudioInputError):
    def __init__(self) -> None:
        super().__init__("Sorry, no voice available.")


class TextToSpeechDisabledError(AudioInputError):
    def __init__(self) -> None:
        super().__init__("TTS is not enabled")
