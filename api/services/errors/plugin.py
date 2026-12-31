from services.errors.base import BaseServiceError


class PluginInstallationForbiddenError(BaseServiceError):
    pass


class PluginIncompatibleError(PluginInstallationForbiddenError):
    """The plugin requires a newer Dify version than this deployment runs."""
