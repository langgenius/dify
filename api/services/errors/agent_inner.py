"""Framework-neutral errors for Agent Inner API use cases."""


class AgentInnerAppNotFoundError(Exception):
    """The requested runtime App does not exist."""


class AgentInnerAppTenantMismatchError(Exception):
    """The runtime App belongs to a different tenant."""


class AgentFileTenantNotFoundError(Exception):
    """The requested tenant is unavailable."""


class AgentFileUploadOwnerNotFoundError(Exception):
    """The upload owner cannot be resolved or the URI cannot be signed."""


class AgentFileDownloadUnavailableError(Exception):
    """The file cannot be resolved into an accessible download URI."""


class AgentLLMModelNotFoundError(Exception):
    """The requested provider model does not exist."""


class AgentToolDeclarationNotFoundError(Exception):
    """The requested tool provider or declaration is unavailable."""


class AgentToolCredentialInvalidError(Exception):
    """The tool credential failed validation."""


class AgentToolParametersInvalidError(Exception):
    """The tool invocation parameters failed validation."""


class AgentToolInvocationFailedError(Exception):
    """The tool invocation could not be completed."""


class AgentToolUnexpectedError(Exception):
    """The tool runtime raised an unexpected error."""
