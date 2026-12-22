"""Why an app binding change was refused."""


class AppBindingsError(Exception):
    """Base of the app binding refusals."""


class AppBindingRequestInvalidError(AppBindingsError):
    """The app cannot be bound or unbound, or the caller kind is not one Dify knows."""
