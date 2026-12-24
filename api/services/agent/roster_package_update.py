"""Save a standalone Agent's own edited package over its draft, name, description and icon."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Protocol

from pydantic import TypeAdapter

from enums import IconType
from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentAppDsl, AgentPackage
from services.agent.package_resource import AgentPackageResourceImporter, PackageStorageBackend, ReusableAssets
from services.agent.package_soul import keep_hidden_soul_values
from services.agent.package_store import (
    AgentPackageResourceStore,
    RosterAgentEditingSource,
    RosterAgentPackageSource,
)
from services.agent.roster_package import source_errors
from services.agent.roster_package_entities import PreparedRosterAgentPackage
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.entities.app_entities import AppFieldChanges
from services.entities.dsl_entities import DRAFT_FOLLOW_UP_FAILED, DslImportWarning
from services.errors.app import DraftChangedError

logger = logging.getLogger(__name__)

_APP_FIELDS: Final = TypeAdapter(AppFieldChanges)


@dataclass(frozen=True)
class EditedAgent:
    """What a save writes. ``identity`` holds only what changed. ``package`` has its hidden values and stored files.

    ``authorized_spaces`` are the knowledge control spaces the caller was just allowed to use.
    """

    package: AgentPackage
    previous: AgentSoulConfig
    identity: AppFieldChanges
    authorized_spaces: frozenset[str]
    warnings: list[DslImportWarning]


class AgentEditingSources(Protocol):
    def load_editing_source(self, *, tenant_id: str, app_id: str) -> RosterAgentEditingSource: ...


class EditedAgentStore(Protocol):
    def save_edited_agent(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str,
        kept_token: str,
        edited: EditedAgent,
    ) -> list[DslImportWarning]:
        """Commit the edited Agent whole, or nothing.

        Raises DraftChangedError when ``kept_token`` no longer names what is saved, AgentPackageSourceMissingError
        when the Agent is gone and AgentAppNameConflictError for a name in use.
        """
        ...


class KnowledgeAuthorization(Protocol):
    def __call__(self, *, tenant_id: str, account_id: str, soul: AgentSoulConfig) -> None: ...


class RosterAgentPackageUpdater:
    def __init__(
        self,
        *,
        sources: AgentEditingSources,
        store: EditedAgentStore,
        resources: AgentPackageResourceStore,
        authorize_knowledge: KnowledgeAuthorization,
        require_app_access: Callable[[str, AgentSoulConfig], None],
        storage_backend: PackageStorageBackend,
        notify_updated: Callable[[str, str], None],
    ) -> None:
        self._sources = sources
        self._store = store
        self._resources = resources
        self._authorize_knowledge = authorize_knowledge
        self._require_app_access = require_app_access
        self._storage = storage_backend
        self._notify_updated = notify_updated

    def save(
        self, *, tenant_id: str, app_id: str, account_id: str, package: bytes, kept_token: str
    ) -> list[DslImportWarning]:
        """Save ``package``, made from the export that carried ``kept_token``, and tell listeners after the commit.
        A listener that fails is a warning, as the save stands.

        Accounts, secrets, approvals and the shared skills stay. Raises InvalidRosterAgentPackageError and
        InvalidComposerConfigError for a package, knowledge or App that is refused, and what the store raises.
        """
        with source_errors(), RosterAgentPackageReader().read(io.BytesIO(package)) as prepared:
            saved = self._sources.load_editing_source(tenant_id=tenant_id, app_id=app_id)
            if saved.token != kept_token:
                raise DraftChangedError()
            [app] = prepared.apps.values()
            self._authorize_knowledge(tenant_id=tenant_id, account_id=account_id, soul=app.package.soul)
            self._require_app_access(tenant_id, app.package.soul)
            warnings = self._store.save_edited_agent(
                tenant_id=tenant_id,
                app_id=app_id,
                account_id=account_id,
                kept_token=kept_token,
                edited=self._prepare(prepared, app, saved.source, account_id),
            )
        try:
            self._notify_updated(tenant_id, app_id)
        except Exception:
            logger.exception("A step after a committed Agent import failed, app_id=%s", app_id)
            message = "The Agent is saved, but Dify could not finish what follows a save"
            return [*warnings, DslImportWarning(code=DRAFT_FOLLOW_UP_FAILED, path="agent", message=message)]
        return warnings

    def _prepare(
        self,
        prepared: PreparedRosterAgentPackage,
        app: AgentAppDsl,
        saved: RosterAgentPackageSource,
        account_id: str,
    ) -> EditedAgent:
        importer = AgentPackageResourceImporter(store=self._resources, storage_backend=self._storage)
        importer.validate(resources=prepared.manifest, agent_package=app.package)
        package, warnings = importer.materialize(
            archive=prepared,
            resources=prepared.manifest,
            agent_package=app.package,
            tenant_id=saved.agent.tenant_id,
            account_id=account_id,
            reuse=ReusableAssets(saved.agent, self._storage),
        )
        previous = saved.agent.soul
        return EditedAgent(
            package=package.model_copy(update={"soul": keep_hidden_soul_values(previous, package.soul)}),
            previous=previous,
            identity=self._identity(prepared, app, saved, account_id, importer),
            authorized_spaces=frozenset(
                space.control_space_id for space in app.package.soul.knowledge.spaces if not space.is_missing
            ),
            warnings=warnings,
        )

    def _identity(
        self,
        prepared: PreparedRosterAgentPackage,
        app: AgentAppDsl,
        saved: RosterAgentPackageSource,
        account_id: str,
        importer: AgentPackageResourceImporter,
    ) -> AppFieldChanges:
        """The app settings that differ from the saved ones."""
        before, sent = _app_settings(saved.app_data["app"]), _app_settings(app.app)
        if sent["icon_type"] == IconType.IMAGE:
            sent["icon"] = self._icon_file(prepared, str(sent["icon"]), saved, account_id, importer)
        return _APP_FIELDS.validate_python({key: value for key, value in sent.items() if value != before[key]})

    def _icon_file(
        self,
        prepared: PreparedRosterAgentPackage,
        icon_id: str,
        saved: RosterAgentPackageSource,
        account_id: str,
        importer: AgentPackageResourceImporter,
    ) -> str:
        """The stored file of a packaged icon: the saved one for the same picture, else a new one."""
        [icon] = [icon for icon in prepared.manifest.icons if icon.id == icon_id]
        saved_id = str(saved.app_data["app"]["icon"])
        saved_file = saved.agent.files.upload_files.get(saved_id)
        if saved_file is not None:
            picture = RosterAgentPackageReader().read_member_bytes(prepared, icon.path, max_bytes=icon.size)
            if b"".join(self._storage.load_stream(saved_file.storage_key)) == picture:
                return saved_id
        stored = importer.materialize_icons(
            archive=prepared, icons=[icon], tenant_id=saved.agent.tenant_id, account_id=account_id
        )
        return stored[icon_id]


def _app_settings(settings: Mapping[str, object]) -> dict[str, object]:
    """The app settings a folder holds, with the console's value for each one that is absent or null."""
    return {
        "name": settings["name"],
        "description": settings.get("description") or "",
        "icon_type": settings.get("icon_type") or IconType.EMOJI.value,
        "icon": settings.get("icon") or "",
        "icon_background": settings.get("icon_background") or "",
        "use_icon_as_answer_icon": settings.get("use_icon_as_answer_icon") or False,
    }
