"""Space settings use cases: authorize each operation on the knowledge base, then forward it."""

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant
from services.knowledge_fs.space_settings.change_rule import (
    DraftEdit,
    EmbeddingProfileReplacement,
    RetrievalProfileReplacement,
    plan_settings_change,
)
from services.knowledge_fs.space_settings.contracts import (
    ProfileMigration,
    SpaceSettings,
    SpaceSettingsChange,
    SpaceSettingsGateway,
    SpaceSettingsUpdate,
)


class SpaceSettingsService:
    def __init__(self, *, space_access: SpaceAccess, gateway: SpaceSettingsGateway) -> None:
        self._space_access = space_access
        self._gateway = gateway

    def get_settings(self, *, context: RequestContext, control_space_id: str) -> SpaceSettings:
        """Read the models of the knowledge base and what it can do with them."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_SETTINGS)
        return self._gateway.get_settings(grant=grant)

    def update_settings(
        self, *, context: RequestContext, control_space_id: str, change: SpaceSettingsChange
    ) -> SpaceSettingsUpdate:
        """Apply new models to the knowledge base.

        Reads the current settings, then takes the one step ``plan_settings_change`` decides, each
        under its own grant. Returns the changed settings, or the settings still in use together
        with the migration that is applying the change. Raises the errors of
        ``plan_settings_change`` without sending the change.
        """
        current = self._gateway.get_settings(
            grant=self._grant(context, control_space_id, KnowledgeFSOperation.GET_SETTINGS)
        )
        step = plan_settings_change(revision=current.revision, active=current.active_profile_revisions, change=change)
        migration: ProfileMigration | None
        match step:
            case DraftEdit():
                grant = self._grant(context, control_space_id, KnowledgeFSOperation.UPDATE_SETTINGS)
                return SpaceSettingsUpdate(
                    settings=self._gateway.update_draft(grant=grant, change=change), migration=None
                )
            case EmbeddingProfileReplacement(model=model):
                grant = self._grant(context, control_space_id, KnowledgeFSOperation.UPDATE_EMBEDDING_PROFILE)
                migration = self._gateway.replace_embedding_profile(grant=grant, model=model)
            case RetrievalProfileReplacement(expected_revision=expected_revision, profile=profile):
                grant = self._grant(context, control_space_id, KnowledgeFSOperation.UPDATE_RETRIEVAL_PROFILE)
                migration = self._gateway.replace_retrieval_profile(
                    grant=grant, expected_revision=expected_revision, profile=profile
                )
        if migration is not None:
            return SpaceSettingsUpdate(settings=current, migration=migration)
        refreshed = self._gateway.get_settings(
            grant=self._grant(context, control_space_id, KnowledgeFSOperation.GET_SETTINGS)
        )
        return SpaceSettingsUpdate(settings=refreshed, migration=None)

    def get_profile_migration(
        self, *, context: RequestContext, control_space_id: str, migration_id: str
    ) -> ProfileMigration:
        """Read how far a profile migration of the knowledge base has come."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_PROFILE_MIGRATION)
        return self._gateway.get_profile_migration(grant=grant, migration_id=migration_id)

    def _grant(self, context: RequestContext, control_space_id: str, operation: KnowledgeFSOperation) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=operation,
        )
