"""Upgrade failures shared by use cases, repositories and workers."""

from services.knowledge.upgrades.contracts import KnowledgeFSUpgradeModelIssueResponse


class KnowledgeFSUpgradeError(RuntimeError):
    """A persisted upgrade cannot safely continue."""


class KnowledgeFSUpgradeNotFoundError(KnowledgeFSUpgradeError):
    pass


class KnowledgeFSUpgradeConflictError(KnowledgeFSUpgradeError):
    pass


class KnowledgeFSUpgradeNotReadyError(KnowledgeFSUpgradeError):
    """Provisioning is progressing and the dedicated worker should retry."""


class KnowledgeFSUpgradeImportPendingError(KnowledgeFSUpgradeNotReadyError):
    """An external import is still producing documents for the private space."""


class KnowledgeFSUpgradeBusyError(KnowledgeFSUpgradeError):
    """Another delivery still owns this checkpoint's bounded execution window."""


class KnowledgeFSUpgradeModelsUnavailableError(KnowledgeFSUpgradeError):
    """At least one chosen model cannot be used for this upgrade right now."""

    def __init__(self, issues: list[KnowledgeFSUpgradeModelIssueResponse]) -> None:
        super().__init__("One or more upgrade models are unavailable")
        self.issues = issues


class KnowledgeFSUpgradeUnavailableError(KnowledgeFSUpgradeError):
    """The KnowledgeFS feature is disabled, so upgrades cannot start or retry."""
