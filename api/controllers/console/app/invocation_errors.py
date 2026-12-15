"""Shared error boundary for Console chat, completion and audio calls."""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from werkzeug.exceptions import HTTPException, InternalServerError

from controllers.console.app.error import (
    AppUnavailableError,
    CompletionRequestError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
)
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from graphon.model_runtime.errors.invoke import InvokeError
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.errors import AgentNotFoundError
from services.app.console_service import ConsoleResourceLookupError
from services.errors.app_model_config import AppModelConfigBrokenError

logger = logging.getLogger(__name__)


@contextmanager
def app_invocation_errors() -> Generator[None]:
    """Leave scoped resource failures to the Console handler, not the provider fallback."""
    try:
        yield
    except AgentAppNotFoundError as error:
        raise AgentNotFoundError from error
    except AppModelConfigBrokenError as error:
        logger.exception("App model config broken.")
        raise AppUnavailableError() from error
    except ProviderTokenNotInitError as error:
        raise ProviderNotInitializeError(error.description) from error
    except QuotaExceededError as error:
        raise ProviderQuotaExceededError() from error
    except ModelCurrentlyNotSupportError as error:
        raise ProviderModelCurrentlyNotSupportError() from error
    except InvokeError as error:
        raise CompletionRequestError(error.description) from error
    except (ConsoleResourceLookupError, HTTPException, ValueError):
        raise
    except Exception as error:
        logger.exception("Console App invocation failed")
        raise InternalServerError() from error
