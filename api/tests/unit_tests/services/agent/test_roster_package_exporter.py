"""Exercise roster exports with real SQLite source selection and detached file metadata."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.dsl_version import CURRENT_APP_DSL_VERSION
from core.plugin.entities.plugin import PluginDependency, PluginDependencyType
from extensions.application_services.agent import build_workspace_skill_reader
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import CreatorUserRole, CustomizeTokenStrategy
from models.model import App, AppMode, IconType, Site, UploadFile
from models.skill import AgentSkillBindingSnapshot, Skill
from repositories.agent.agent_roster_repository import SQLAlchemyAgentRosterRepository
from services.agent.errors import AgentNotFoundError, AgentVersionNotFoundError
from services.agent.roster_package import RosterAgentPackageExporter
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.app_dsl_service import AppDslService


@dataclass(frozen=True)
class _Source:
    tenant_id: str
    agent_id: str
    published_id: UUID
    hidden_id: UUID
    file_id: str
    icon_id: str


@dataclass
class _Storage:
    sessions: list[Session]
    reads: list[str]

    def load_stream(self, filename: str) -> Generator[bytes]:
        """Stream fixture bytes only after the repository's read transaction ends."""
        assert self.sessions
        assert all(not session.in_transaction() for session in self.sessions)
        self.reads.append(filename)
        yield {"icon.png": b"icon", "config.pdf": b"config"}[filename]


@pytest.fixture
def source(sqlite_session_factory: sessionmaker[Session]) -> _Source:
    tenant_id = str(uuid4())
    account_id = str(uuid4())

    def make_upload(*, key: str, extension: str, mime_type: str, size: int) -> UploadFile:
        return UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=key,
            name=key,
            size=size,
            extension=extension,
            mime_type=mime_type,
            created_by=account_id,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_at=naive_utc_now(),
            used=False,
        )

    icon = make_upload(key="icon.png", extension="png", mime_type="image/png", size=4)
    file = make_upload(key="config.pdf", extension="pdf", mime_type="application/pdf", size=6)
    app = App(
        tenant_id=tenant_id,
        name="Roster App",
        mode=AppMode.AGENT,
        enable_site=True,
        enable_api=False,
        icon_type=IconType.IMAGE,
        icon=icon.id,
    )
    agent = Agent(
        tenant_id=tenant_id,
        name="Roster Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=app.id,
        backing_app_id=app.id,
        icon_type=AgentIconType.IMAGE,
        icon=icon.id,
    )

    def soul(note: str) -> AgentSoulConfig:
        return AgentSoulConfig.model_validate(
            {
                "config_note": note,
                "config_files": [
                    {
                        "name": "config.pdf",
                        "file_kind": "upload_file",
                        "file_id": file.id,
                        "size": 6,
                        "mime_type": "application/pdf",
                    }
                ],
            }
        )

    published = AgentConfigSnapshot(
        tenant_id=tenant_id, agent_id=agent.id, version=1, config_snapshot=soul("published")
    )
    hidden = AgentConfigSnapshot(tenant_id=tenant_id, agent_id=agent.id, version=2, config_snapshot=soul("hidden"))
    agent.active_config_snapshot_id = published.id

    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                icon,
                file,
                app,
                agent,
                published,
                hidden,
                AgentConfigRevision(
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    revision=1,
                    current_snapshot_id=published.id,
                    operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                ),
                AgentConfigDraft(
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    draft_type=AgentConfigDraftType.DRAFT,
                    config_snapshot=soul("draft"),
                ),
                Site(
                    app_id=app.id,
                    title="Roster Site",
                    default_language="en-US",
                    customize_token_strategy=CustomizeTokenStrategy.UUID,
                    icon_type=IconType.IMAGE,
                    icon=icon.id,
                ),
            ]
        )
        skill = Skill(tenant_id=tenant_id, name="bound-skill", display_name="Bound Skill", description="Skill summary")
        session.add(skill)
        session.flush()
        session.add(
            AgentSkillBindingSnapshot(
                tenant_id=tenant_id,
                agent_id=agent.id,
                config_snapshot_id=published.id,
                skill_id=skill.id,
                priority=3,
            )
        )

    return _Source(tenant_id, agent.id, UUID(published.id), UUID(hidden.id), file.id, icon.id)


@pytest.fixture
def exporter(
    sqlite_session_factory: sessionmaker[Session], source: _Source
) -> tuple[RosterAgentPackageExporter, _Storage]:
    sessions: list[Session] = []

    def create_read_session() -> Session:
        session = sqlite_session_factory()
        sessions.append(session)
        return session

    def discover_dependencies(tenant_id: str, dependency_ids: list[str]) -> list[PluginDependency]:
        assert tenant_id == source.tenant_id
        assert dependency_ids == []
        assert sessions
        assert all(not session.in_transaction() for session in sessions)
        return []

    storage = _Storage(sessions=sessions, reads=[])
    return (
        RosterAgentPackageExporter(
            workspace_skills=build_workspace_skill_reader(database_client=create_read_session),
            store=SQLAlchemyAgentRosterRepository(session_factory=create_read_session),
            storage_backend=storage,
            dependency_provider=discover_dependencies,
        ),
        storage,
    )


def test_only_bound_download_can_read_disabled_agent(
    source: _Source,
    exporter: tuple[RosterAgentPackageExporter, _Storage],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    service, storage = exporter
    with sqlite_session_factory.begin() as session:
        agent = session.get_one(Agent, source.agent_id)
        agent.status = AgentStatus.DISABLED
        app_id = agent.app_id
        assert app_id is not None

    with pytest.raises(AgentNotFoundError):
        service.export(tenant_id=source.tenant_id, app_id=app_id, agent_id=source.agent_id, version_id=None)
    with pytest.raises(AgentNotFoundError):
        service.export_for_download(
            tenant_id=source.tenant_id, app_id=str(uuid4()), agent_id=source.agent_id, version_id=None
        )
    assert storage.reads == []
    with (
        service.export_for_download(
            tenant_id=source.tenant_id, app_id=app_id, agent_id=source.agent_id, version_id=source.published_id
        ) as exported,
        RosterAgentPackageReader().read(exported.archive) as prepared,
    ):
        assert prepared.apps["app.yaml"].package.soul.config_note == "published"

    with sqlite_session_factory.begin() as session:
        session.get_one(Agent, source.agent_id).status = AgentStatus.ARCHIVED
    with pytest.raises(AgentNotFoundError):
        service.export_for_download(
            tenant_id=source.tenant_id, app_id=app_id, agent_id=source.agent_id, version_id=None
        )


@pytest.mark.parametrize("explicit_version", [False, True])
def test_archive_exports_selected_configuration_and_shared_icon_after_session_closes(
    source: _Source, exporter: tuple[RosterAgentPackageExporter, _Storage], explicit_version: bool
) -> None:
    service, storage = exporter
    version_id = source.published_id if explicit_version else None

    with service.export(tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=version_id) as exported:
        with RosterAgentPackageReader().read(exported.archive) as prepared:
            app = prepared.apps["app.yaml"]
            assert app.package.soul.config_note == ("published" if explicit_version else "draft")
            assert app.app["icon"] == app.package.metadata.icon == "i_000001"
            assert app.site is not None
            assert app.site.title == "Roster Site"
            assert app.site.icon == "i_000001"
            assert len(prepared.manifest.icons) == 1
            assert prepared.manifest.icons[0].path == "i_000001.png"
            file = app.package.soul.config_files[0]
            assert (file.file_id, file.mime_type) == ("f_000001", "application/pdf")
            assert RosterAgentPackageReader().read_member_bytes(prepared, "f_000001.pdf", max_bytes=6) == b"config"
            assert RosterAgentPackageReader().read_member_bytes(prepared, "i_000001.png", max_bytes=4) == b"icon"
    assert sorted(storage.reads) == ["config.pdf", "icon.png"]


@pytest.mark.parametrize("has_site", [False, True])
def test_yaml_exports_published_metadata_without_reading_file_payloads(
    sqlite_session_factory: sessionmaker[Session],
    source: _Source,
    exporter: tuple[RosterAgentPackageExporter, _Storage],
    has_site: bool,
) -> None:
    """Pin published YAML's wire fields independently of the shared assembly path."""
    with sqlite_session_factory.begin() as session:
        agent = session.get(Agent, source.agent_id)
        assert agent is not None
        assert agent.app_id is not None
        app = session.get(App, agent.app_id)
        assert app is not None
        if not has_site:
            site = session.scalars(select(Site).where(Site.app_id == app.id)).one()
            session.delete(site)
            session.flush()
        app_dsl = AppDslService.load_export_data(app, session=session, version_id=source.published_id)
    app_yaml = AppDslService.serialize_export_data(app_dsl)

    service, storage = exporter
    data = yaml.safe_load(
        service.export_yaml(tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=source.published_id)
    )
    expected: dict[str, object] = {
        "version": CURRENT_APP_DSL_VERSION,
        "kind": "app",
        "app": {
            "name": "Roster App",
            "mode": "agent",
            "description": "",
            "icon": source.icon_id,
            "icon_type": "image",
            "icon_background": None,
            "use_icon_as_answer_icon": False,
        },
        "agent": {"package_ref": "agent_1"},
        "agent_packages": {
            "agent_1": {
                "schema_version": 1,
                "metadata": {
                    "name": "Roster Agent",
                    "description": "",
                    "role": "",
                    "icon": source.icon_id,
                    "icon_type": "image",
                    "icon_background": None,
                },
                "soul": AgentSoulConfig.model_validate(
                    {
                        "config_note": "published",
                        "config_files": [
                            {
                                "name": "config.pdf",
                                "file_kind": "upload_file",
                                "file_id": "",
                                "is_missing": True,
                                "size": 6,
                                "mime_type": "application/pdf",
                            }
                        ],
                    }
                ).model_dump(mode="json"),
                "omitted_assets": [
                    {"kind": "file", "name": "config.pdf", "size": 6, "hash": None, "mime_type": "application/pdf"}
                ],
                "workspace_skills": [
                    {
                        "name": "bound-skill",
                        "display_name": "Bound Skill",
                        "description": "Skill summary",
                        "priority": 3,
                    }
                ],
            }
        },
        "dependencies": [],
    }
    if has_site:
        expected["site"] = {
            "title": "Roster Site",
            "description": None,
            "icon_type": "image",
            "icon": source.icon_id,
            "icon_background": None,
            "default_language": "en-US",
            "chat_color_theme": None,
            "chat_color_theme_inverted": False,
            "copyright": None,
            "privacy_policy": None,
            "input_placeholder": None,
            "custom_disclaimer": "",
            "show_workflow_steps": True,
            "use_icon_as_answer_icon": False,
        }
    assert data == expected
    assert storage.reads == []
    # Both entry points share assembly and serialization; parity is an additional check of their source selection.
    assert data == yaml.safe_load(app_yaml)


def test_yaml_serializes_resolved_plugin_dependencies(
    sqlite_session_factory: sessionmaker[Session], source: _Source
) -> None:
    """Serialize nonempty dependency results only after resolving the published Soul."""
    with sqlite_session_factory.begin() as session:
        snapshot = session.get(AgentConfigSnapshot, str(source.published_id))
        assert snapshot is not None
        snapshot.config_snapshot = AgentSoulConfig.model_validate(
            {
                **snapshot.config_snapshot_dict,
                "model": {
                    "plugin_id": "langgenius/openai",
                    "model_provider": "langgenius/openai/openai",
                    "model": "gpt-4o-mini",
                },
            }
        )

    def discover_dependencies(tenant_id: str, dependency_ids: list[str]) -> list[PluginDependency]:
        assert tenant_id == source.tenant_id
        assert dependency_ids == ["langgenius/openai"]
        return [
            PluginDependency(
                type=PluginDependencyType.Marketplace,
                value=PluginDependency.Marketplace(
                    marketplace_plugin_unique_identifier="langgenius/openai:1.0.0@digest"
                ),
            )
        ]

    storage = _Storage(sessions=[], reads=[])
    service = RosterAgentPackageExporter(
        workspace_skills=build_workspace_skill_reader(database_client=sqlite_session_factory),
        store=SQLAlchemyAgentRosterRepository(session_factory=sqlite_session_factory),
        storage_backend=storage,
        dependency_provider=discover_dependencies,
    )
    data = yaml.safe_load(
        service.export_yaml(tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=source.published_id)
    )
    assert data["dependencies"] == [
        {
            "type": "marketplace",
            "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:1.0.0@digest", "version": None},
            "current_identifier": None,
        }
    ]
    assert storage.reads == []


def test_yaml_rejects_non_native_agent_before_external_io(
    sqlite_session_factory: sessionmaker[Session], source: _Source
) -> None:
    """Even a non-native Agent with otherwise eligible App and snapshot records cannot export YAML."""
    with sqlite_session_factory.begin() as session:
        agent = session.get(Agent, source.agent_id)
        assert agent is not None
        agent.agent_kind = AgentKind.EXTERNAL_A2A

    dependency_calls: list[tuple[str, list[str]]] = []

    def discover_dependencies(tenant_id: str, dependency_ids: list[str]) -> list[PluginDependency]:
        dependency_calls.append((tenant_id, dependency_ids))
        return []

    storage = _Storage(sessions=[], reads=[])
    exporter = RosterAgentPackageExporter(
        workspace_skills=build_workspace_skill_reader(database_client=sqlite_session_factory),
        store=SQLAlchemyAgentRosterRepository(session_factory=sqlite_session_factory),
        storage_backend=storage,
        dependency_provider=discover_dependencies,
    )
    with pytest.raises(AgentNotFoundError):
        exporter.export_yaml(tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=source.published_id)
    assert dependency_calls == []
    assert storage.reads == []


def test_archive_uses_active_snapshot_when_shared_draft_is_absent(
    sqlite_session_factory: sessionmaker[Session],
    source: _Source,
    exporter: tuple[RosterAgentPackageExporter, _Storage],
) -> None:
    with sqlite_session_factory.begin() as session:
        draft = session.scalars(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == source.agent_id)).one()
        session.delete(draft)

    service, _ = exporter
    app, _ = service.collect(tenant_id=source.tenant_id, agent_id=source.agent_id, version_id=None)
    assert app.package.soul.config_note == "published"


@pytest.mark.parametrize("yaml_format", [False, True])
def test_exports_keep_missing_owner_and_hidden_version_errors(
    source: _Source, exporter: tuple[RosterAgentPackageExporter, _Storage], yaml_format: bool
) -> None:
    service, storage = exporter

    def export(tenant_id: str, version_id: UUID) -> None:
        if yaml_format:
            service.export_yaml(tenant_id=tenant_id, agent_id=source.agent_id, version_id=version_id)
        else:
            with service.export(tenant_id=tenant_id, agent_id=source.agent_id, version_id=version_id):
                pytest.fail("The hidden or foreign source must not produce an archive")

    with pytest.raises(AgentNotFoundError):
        export(str(uuid4()), source.published_id)
    with pytest.raises(AgentVersionNotFoundError):
        export(source.tenant_id, source.hidden_id)
    assert storage.reads == []
