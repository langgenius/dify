"""Persistence port for restoring a Roster Agent App from a portable package."""

from typing import Protocol

from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentPackageMetadata
from services.agent.package_soul import PackageSoulFacts
from services.entities.site_dsl import SiteDsl


class RosterAgentPackageImportStore(Protocol):
    """Look up local references and commit the package's App aggregate."""

    def is_valid_image_icon(self, *, tenant_id: str, icon_type: str | None, icon: str | None) -> bool:
        """Validate a proposed uploaded image against the target workspace.

        Non-image icon types need no file lookup. An image with an invalid,
        absent, or foreign file ID is rejected without any write.
        """
        ...

    def load_package_soul_facts(self, *, tenant_id: str, soul: AgentSoulConfig) -> PackageSoulFacts:
        """Return the target workspace's existing package references without writing."""
        ...

    def persist_import(
        self,
        *,
        tenant_id: str,
        account_id: str,
        interface_language: str | None,
        metadata: AgentPackageMetadata,
        app_metadata: AgentPackageMetadata,
        site_data: SiteDsl | None,
        allow_premium_site_settings: bool,
        soul: AgentSoulConfig,
    ) -> tuple[str, str]:
        """Commit the imported App, Agent, configuration, and required records together.

        The caller supplies validated, localized metadata and Soul, with file
        metadata already committed in the destination workspace. None for
        interface_language uses the default Site language; None for site_data
        keeps the destination's default Site settings. The store chooses an
        available Roster name and relies on the unique constraint to prevent
        concurrent duplicate names. A conflicting insert raises
        AgentAppNameConflictError. No imported App records commit on failure.
        Return (app_id, agent_id) only after a successful commit.
        """
        ...
