"""Translate audio application and provider errors at the HTTP boundary."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from typing import NamedTuple

from controllers.common.errors import InternalServerError
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from graphon.model_runtime.errors.invoke import InvokeError
from libs.exception import BaseHTTPException
from services.app_definition_query_service import AppDefinitionUnavailableError
from services.errors.app import ConsoleResourceLookupError
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.audio import (
    AudioInputError,
    AudioProviderError,
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    SpeechToTextDisabledServiceError,
    UnsupportedAudioTypeServiceError,
)
from services.webapp_access_query_service import WebAppQuotaDisabledError

logger = logging.getLogger(__name__)


class AudioErrors(NamedTuple):
    """Surface-specific errors for the shared audio HTTP contract."""

    AppUnavailableError: type[BaseHTTPException]
    NoAudioUploadedError: type[BaseHTTPException]
    AudioTooLargeError: type[BaseHTTPException]
    UnsupportedAudioTypeError: type[BaseHTTPException]
    SpeechToTextDisabledError: type[BaseHTTPException]
    ProviderNotInitializeError: type[BaseHTTPException]
    ProviderQuotaExceededError: type[BaseHTTPException]
    ProviderModelCurrentlyNotSupportError: type[BaseHTTPException]
    CompletionRequestError: type[BaseHTTPException]


@contextmanager
def audio_errors(errors: AudioErrors) -> Generator[None]:
    """Expose only known request errors. A plugin can raise ValueError during stream inspection."""
    try:
        yield
    except (AppModelConfigBrokenError, AppDefinitionUnavailableError) as exc:
        raise errors.AppUnavailableError() from exc
    except NoAudioUploadedServiceError as exc:
        raise errors.NoAudioUploadedError() from exc
    except AudioTooLargeServiceError as exc:
        raise errors.AudioTooLargeError(str(exc)) from exc
    except UnsupportedAudioTypeServiceError as exc:
        raise errors.UnsupportedAudioTypeError() from exc
    except SpeechToTextDisabledServiceError as exc:
        raise errors.SpeechToTextDisabledError() from exc
    except ProviderTokenNotInitError:
        raise errors.ProviderNotInitializeError() from None
    except QuotaExceededError as exc:
        raise errors.ProviderQuotaExceededError() from exc
    except ModelCurrentlyNotSupportError as exc:
        raise errors.ProviderModelCurrentlyNotSupportError() from exc
    except InvokeError:
        raise errors.CompletionRequestError() from None
    except AudioProviderError:
        # The gateway already logged the failure before redacting it.
        raise InternalServerError() from None
    except (AudioInputError, BaseHTTPException, ConsoleResourceLookupError, WebAppQuotaDisabledError):
        raise
    except Exception as exc:
        # Provider exceptions can carry credentials, including in their cause chain.
        logger.log(logging.ERROR, "Audio operation failed (%s)", type(exc).__name__)
        raise InternalServerError() from None
