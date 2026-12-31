from collections.abc import Mapping
from typing import override

from pydantic import TypeAdapter

from extensions.ext_logging import get_request_id

_MAPPING_ADAPTER: TypeAdapter[Mapping] = TypeAdapter(Mapping)

# NOTE: Avoid renaming exception classes in this file, since
# the `_handle_plugin_daemon_error` in api/core/plugin/impl/base.py
# build exception instances based on the class name.
#
# Renaming of exception classes could result in incorrect exception
# being raised.


class PluginDaemonError(Exception):
    """Base class for all plugin daemon errors."""

    def __init__(self, description: str):
        self.description = description

    @override
    def __str__(self) -> str:
        # returns the class name and description
        return f"req_id: {get_request_id()} {self.__class__.__name__}: {self.description}"


class PluginDaemonInternalError(PluginDaemonError):
    pass


class PluginDaemonClientSideError(PluginDaemonError):
    pass


class PluginDaemonInternalServerError(PluginDaemonInternalError):
    description: str = "Internal Server Error"


class PluginDaemonUnauthorizedError(PluginDaemonInternalError):
    description: str = "Unauthorized"


class PluginDaemonNotFoundError(PluginDaemonInternalError):
    description: str = "Not Found"


class PluginDaemonUnavailableError(PluginDaemonInternalError):
    """Plugin daemon or plugin runtime is temporarily unavailable and the request is retryable."""

    description: str = "Plugin daemon unavailable"


_PLUGIN_RUNTIME_UNAVAILABLE_MARKERS = (
    "plugin runtime not found",
    "no available node",
    "request to plugin daemon service failed",
)


def is_plugin_runtime_unavailable(message: str) -> bool:
    """Return True when a plugin-daemon error describes a transient runtime outage.

    Matches restart/recovery windows such as empty Redis plugin state and
    ``no available node, plugin runtime not found``. Does not treat a missing
    plugin installation (``plugin not found``) as unavailable.
    """
    lowered = message.lower()
    return any(marker in lowered for marker in _PLUGIN_RUNTIME_UNAVAILABLE_MARKERS)


def plugin_daemon_unavailable_error(error: BaseException) -> PluginDaemonUnavailableError | None:
    """Return the retryable daemon outage in this exception chain, if any.

    Model runtimes wrap unknown provider failures as ``InvokeError`` while
    retaining the original exception as ``__cause__``. HTTP and SSE mapping must
    recover that typed outage instead of treating the wrapper as invalid input
    or a completion-request failure.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, PluginDaemonUnavailableError):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


class PluginDaemonBadRequestError(PluginDaemonClientSideError):
    description: str = "Bad Request"


class PluginRuntimeError(PluginDaemonInternalError):
    """A plugin runtime failed before it could return a valid plugin response."""

    lambda_request_id: str | None

    def __init__(self, description: str, lambda_request_id: str | None = None) -> None:
        self.lambda_request_id = lambda_request_id
        if lambda_request_id:
            description = description.replace(f"RequestId: {lambda_request_id} Error: ", "", 1)
        super().__init__(description)


class PluginInvokeError(PluginDaemonClientSideError, ValueError):
    description: str = "Invoke Error"

    def _get_error_object(self) -> Mapping:
        try:
            return _MAPPING_ADAPTER.validate_json(self.description)
        except Exception:
            return {}

    def get_error_type(self) -> str:
        return self._get_error_object().get("error_type", "unknown")

    def get_error_message(self) -> str:
        try:
            return self._get_error_object().get("message", "unknown")
        except Exception:
            return self.description

    def to_user_friendly_error(self, plugin_name: str = "currently running plugin") -> str:
        """
        Convert the error to a user-friendly error message.

        :param plugin_name: The name of the plugin that caused the error.
        :return: A user-friendly error message.
        """
        return (
            f"An error occurred in the {plugin_name}, "
            f"please contact the author of {plugin_name} for help, "
            f"error type: {self.get_error_type()}, "
            f"error details: {self.get_error_message()}"
        )


class PluginLLMPollingUnsupportedError(PluginInvokeError):
    """Plugin-backed LLM polling is unavailable for the requested model."""


class PluginUniqueIdentifierError(PluginDaemonClientSideError):
    description: str = "Unique Identifier Error"


class PluginNotFoundError(PluginDaemonClientSideError):
    description: str = "Plugin Not Found"


class PluginPermissionDeniedError(PluginDaemonClientSideError):
    description: str = "Permission Denied"
