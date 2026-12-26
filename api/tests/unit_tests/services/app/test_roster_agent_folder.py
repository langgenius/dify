"""Editing a standalone Agent as a folder, on a real store: what a check says and what a save writes and keeps."""

import io
import zipfile
from collections.abc import Callable, Collection, Generator, Mapping
from dataclasses import dataclass, field

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from domain.app_folder.document import APP_FILE
from extensions.application_services.agent import build_agent_app_repository, build_workspace_skill_reader
from extensions.storage.storage_type import StorageType
from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentIconType,
)
from models.agent_config_entities import (
    AgentCallCandidateKind,
    AgentCallCandidateRef,
    AgentCliToolConfig,
    AgentHumanContactConfig,
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
)
from models.model import App, UploadFile
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot
from models.tools import ToolFile
from repositories.agent.agent_package_resources import (
    SQLAlchemyAgentPackageResourceRepository,
    read_agent_package_configuration,
)
from repositories.agent.agent_roster_repository import SQLAlchemyAgentRosterRepository
from repositories.agent.composer_candidate_repository import agent_composer_scope, read_composer_revision
from repositories.agent.edited_agent_repository import EditedAgentRepository
from repositories.agent.tool_catalog import AgentToolCatalogRepository
from services.agent.app_composer import AgentAppComposer
from services.agent.errors import InvalidComposerConfigError
from services.agent.package_resource import AgentPackageResourceImporter
from services.agent.package_store import AgentEditingFacts
from services.agent.roster_package import RosterAgentPackageExporter, RosterAgentPackageImporter
from services.agent.roster_package_update import RosterAgentPackageUpdater
from services.agent.tool_catalog_gateway import AgentToolCatalog
from services.app.package_folder import dump_yaml
from services.app.package_folder_issues import FolderIssueCode
from services.app.package_folder_service import AppPackageFolderService, FolderCheck, FolderImport, FolderLimits
from services.app.roster_agent_folder import RosterAgentFolder
from services.app_package_service import AppPackageService
from services.errors.app import DraftChangedError
from tests.helpers.unit.services.app_folders import app_document, package_of_folder

_TENANT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
_ACCOUNT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
_CONTEXT = RequestContext("request-1", None, _ACCOUNT, _TENANT)
_SKILL_FILE = "skills/research/SKILL.md"
_SKILL_MD = b"---\nname: research\ndescription: Look things up\n---\nSearch first.\n"
_PNG = b"\x89PNG\r\n\x1a\n"
_TOKEN = "sk-private-value"
_FORBIDDEN_SPACE = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
_KNOWLEDGE_SET = {
    "id": "set-1",
    "name": "Documents",
    "query": {"mode": "user_query", "value": "query"},
    "retrieval": {"mode": "single", "model": {"provider": "provider/chat", "name": "chat", "mode": "chat"}},
}


@dataclass
class _Storage:
    files: dict[str, bytes] = field(default_factory=dict)

    def save(self, filename: str, data: bytes) -> None:
        self.files[filename] = data

    def delete(self, filename: str) -> None:
        del self.files[filename]

    def load_stream(self, filename: str) -> Generator[bytes]:
        yield self.files[filename]


@dataclass
class _Plugins:
    def ships(self, tool_provider: str) -> bool:
        return bool(tool_provider)

    def missing(self, context: RequestContext, plugin_ids: Collection[str]) -> Collection[str]:
        assert context == _CONTEXT
        return [plugin_id for plugin_id in plugin_ids if not plugin_id]


class _Models:
    """The workspace has every model but ``gone``."""

    def problem(self, context: RequestContext, *, provider: str, model: str) -> str | None:
        assert context == _CONTEXT
        return f"Model {model} of {provider} is not available" if model == "gone" else None


@dataclass
class _Facts:
    """The real facts, with a step to run between the check and the save."""

    repository: SQLAlchemyAgentRosterRepository
    before_save: Callable[[], None] = lambda: None
    hide_taken_name: bool = False

    def read_editing_facts(self, *, tenant_id: str, app_id: str, name: str) -> AgentEditingFacts:
        facts = self.repository.read_editing_facts(tenant_id=tenant_id, app_id=app_id, name=name)
        self.before_save()
        return AgentEditingFacts(
            name_taken=facts.name_taken and not self.hide_taken_name, has_build_copy=facts.has_build_copy
        )


def _allow_knowledge(*, tenant_id: str, account_id: str, soul: AgentSoulConfig) -> None:
    assert (tenant_id, account_id) == (_TENANT, _ACCOUNT)
    if any(space.control_space_id == _FORBIDDEN_SPACE and not space.is_missing for space in soul.knowledge.spaces):
        raise InvalidComposerConfigError("You cannot use this knowledge space")


def _document(name: str, settings: Mapping[str, object], soul: Mapping[str, object]) -> bytes:
    return dump_yaml(
        {
            "app": {"mode": "agent", "name": name, "description": "Follows prices", **settings},
            "kind": "app",
            "version": "0.7.0",
            "agent": {"package_ref": "agent_1"},
            "agent_packages": {
                "agent_1": {
                    "soul": {
                        "schema_version": 1,
                        "prompt": {"system_prompt": "Watch the market."},
                        "config_skills": [{"name": "research"}],
                        "config_files": [{"name": "guide.txt"}],
                        **soul,
                    },
                }
            },
        }
    )


class _Desk:
    """One workspace with real repositories, and the folder service over them."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions
        self.storage = _Storage()
        self.notified: list[tuple[str, str]] = []
        self.listener_fails = False
        roster = SQLAlchemyAgentRosterRepository(session_factory=sessions)
        self.facts = _Facts(roster)
        tool_catalog = AgentToolCatalog(AgentToolCatalogRepository(sessions))
        composer = AgentAppComposer(
            store=build_agent_app_repository(database_client=sessions),
            authorize_knowledge=_allow_knowledge,
            workspace_tools=lambda **_arguments: [],
            tool_catalog=tool_catalog,
            authorize_publication_bindings=_allow_knowledge,
        )
        self.folders = AppPackageFolderService(
            kind=RosterAgentFolder(
                exports=RosterAgentPackageExporter(
                    store=roster,
                    workspace_skills=build_workspace_skill_reader(database_client=sessions),
                    storage_backend=self.storage,
                ),
                facts=self.facts,
                validator=AppPackageService(),
                checks=composer,
                saves=RosterAgentPackageUpdater(
                    sources=roster,
                    store=EditedAgentRepository(session_factory=sessions),
                    resources=SQLAlchemyAgentPackageResourceRepository(sessions, storage_type=StorageType.LOCAL),
                    authorize_knowledge=_allow_knowledge,
                    require_app_access=tool_catalog.require_app_access,
                    storage_backend=self.storage,
                    notify_updated=self._notify,
                ),
                plugins=_Plugins(),
                models=_Models(),
            ),
            limits=FolderLimits(max_entries=100, max_bytes=1_000_000),
        )

    def add_agent(
        self,
        name: str = "Market watch",
        *,
        settings: Mapping[str, object] | None = None,
        soul: Mapping[str, object] | None = None,
        files: Mapping[str, bytes] | None = None,
    ) -> str:
        """Create a standalone Agent through the package import and return its App id."""
        package = package_of_folder(
            {
                APP_FILE: _document(name, settings or {}, soul or {}),
                _SKILL_FILE: _SKILL_MD,
                "files/guide.txt": b"Returns within 30 days.\n",
                **(files or {}),
            }
        )
        importer = RosterAgentPackageImporter(
            store=build_agent_app_repository(database_client=self.sessions),
            resources=AgentPackageResourceImporter(
                store=SQLAlchemyAgentPackageResourceRepository(self.sessions, storage_type=StorageType.LOCAL),
                storage_backend=self.storage,
            ),
            allow_premium_site_settings=lambda _tenant_id: False,
            notify_created=lambda _event, _account_id, _agent_id: None,
            cache_dependencies=lambda _app_id, _dependencies: None,
        )
        return importer.import_package(
            source=io.BytesIO(package.package),
            tenant_id=_TENANT,
            account_id=_ACCOUNT,
            interface_language="en-US",
        ).app_id

    def export(self, app_id: str) -> dict[str, bytes]:
        content = self.folders.export_folder(_CONTEXT, app_id).content
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def check(self, app_id: str, folder: Mapping[str, bytes]) -> FolderCheck:
        return self.folders.check_folder(_CONTEXT, app_id, dict(folder))

    def save(self, app_id: str, folder: Mapping[str, bytes]) -> FolderImport:
        return self.folders.import_folder(_CONTEXT, app_id, dict(folder))

    def app(self, app_id: str) -> App:
        with self.sessions() as session:
            return session.scalars(select(App).where(App.id == app_id)).one()

    def agent(self, app_id: str) -> Agent:
        with self.sessions() as session:
            return session.scalars(select(Agent).where(Agent.app_id == app_id)).one()

    def soul(self, app_id: str) -> AgentSoulConfig:
        with self.sessions() as session:
            return AgentSoulConfig.model_validate(self._draft(session, app_id).config_snapshot_dict)

    def config_revision(self, app_id: str) -> str:
        with self.sessions() as session:
            return read_composer_revision(session, tenant_id=_TENANT, scope=agent_composer_scope(self.agent(app_id).id))

    def change_soul(self, app_id: str, change: Callable[[AgentSoulConfig], None]) -> None:
        """Save the draft the way another person would, behind the folder's back."""
        with self.sessions.begin() as session:
            draft = self._draft(session, app_id)
            soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
            change(soul)
            draft.config_snapshot = soul

    def _notify(self, tenant_id: str, app_id: str) -> None:
        if self.listener_fails:
            raise RuntimeError("listener")
        self.notified.append((tenant_id, app_id))

    def publish(self, app_id: str) -> None:
        """Make the active version one that was published from the draft."""
        with self.sessions.begin() as session:
            agent = session.scalars(select(Agent).where(Agent.app_id == app_id)).one()
            assert agent.active_config_snapshot_id is not None
            agent.active_config_is_published = True
            session.add(
                AgentConfigRevision(
                    tenant_id=_TENANT,
                    agent_id=agent.id,
                    current_snapshot_id=agent.active_config_snapshot_id,
                    revision=2,
                    operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                )
            )

    def share_skill(self, app_id: str, *, published_priority: int | None = None) -> None:
        """Give the draft a shared skill, which the published version uses at ``published_priority`` or not at all."""
        with self.sessions.begin() as session:
            agent = session.scalars(select(Agent).where(Agent.app_id == app_id)).one()
            session.add(
                AgentSkillBinding(
                    tenant_id=_TENANT, agent_id=agent.id, skill_id="skill-1", priority=0, created_by=_ACCOUNT
                )
            )
            if published_priority is not None:
                assert agent.active_config_snapshot_id is not None
                session.add(
                    AgentSkillBindingSnapshot(
                        tenant_id=_TENANT,
                        agent_id=agent.id,
                        config_snapshot_id=agent.active_config_snapshot_id,
                        skill_id="skill-1",
                        priority=published_priority,
                        created_by=_ACCOUNT,
                    )
                )

    def stored_files(self) -> tuple[int, int, int]:
        """Tool file rows, upload rows and stored blobs."""
        with self.sessions() as session:
            tools = session.scalar(select(func.count()).select_from(ToolFile)) or 0
            uploads = session.scalar(select(func.count()).select_from(UploadFile)) or 0
        return tools, uploads, len(self.storage.files)

    @staticmethod
    def _draft(session: Session, app_id: str) -> AgentConfigDraft:
        return session.scalars(
            select(AgentConfigDraft)
            .join(Agent, Agent.id == AgentConfigDraft.agent_id)
            .where(Agent.app_id == app_id, AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT)
        ).one()


@pytest.fixture
def desk(sqlite_session_factory: sessionmaker[Session]) -> _Desk:
    return _Desk(sqlite_session_factory)


def _with_soul(folder: Mapping[str, bytes], **settings: object) -> dict[str, bytes]:
    document = app_document(dict(folder))
    document["agent_packages"]["agent_1"]["soul"].update(settings)
    return {**folder, APP_FILE: dump_yaml(document)}


def _with_app(folder: Mapping[str, bytes], **settings: object) -> dict[str, bytes]:
    document = app_document(dict(folder))
    document["app"].update(settings)
    return {**folder, APP_FILE: dump_yaml(document)}


def _codes(check: FolderCheck) -> set[str]:
    return {str(issue.code) for issue in check.issues}


def _set_token(soul: AgentSoulConfig, value: str) -> None:
    changed = AgentSoulConfig.model_validate(
        {**soul.model_dump(mode="json"), "env": {"secret_refs": [{"name": "TOKEN", "value": value}]}}
    )
    soul.env = changed.env


def test_an_exported_folder_changes_nothing_and_writes_nothing(desk: _Desk) -> None:
    app_id = desk.add_agent()
    before = desk.stored_files()

    result = desk.save(app_id, desk.export(app_id))

    assert (result.saved, result.check.changes) == (False, [])
    assert desk.stored_files() == before
    assert desk.notified == []


def test_an_edit_is_saved_once_and_keeps_the_files_it_did_not_touch(desk: _Desk) -> None:
    app_id = desk.add_agent()
    before = desk.soul(app_id)
    edited = {
        **_with_soul(desk.export(app_id), prompt={"system_prompt": "Watch closely."}),
        "files/guide.txt": b"Returns within 60 days.\n",
    }

    results = [desk.save(app_id, edited) for _ in range(3)]

    assert [result.saved for result in results] == [True, False, False]
    after = desk.soul(app_id)
    assert after.prompt.system_prompt == "Watch closely."
    assert after.config_skills == before.config_skills
    assert after.config_files[0].file_id != before.config_files[0].file_id
    assert desk.export(app_id)["files/guide.txt"] == b"Returns within 60 days.\n"
    assert desk.notified == [(_TENANT, app_id)]


def test_a_dropped_file_leaves_the_draft(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_soul(desk.export(app_id), config_files=[])
    del folder["files/guide.txt"]

    assert desk.save(app_id, folder).saved
    assert desk.soul(app_id).config_files == []


def test_name_description_and_icon_change_at_once_and_the_check_says_so(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_app(desk.export(app_id), name="Price watch", description="Watches prices", icon="📈")

    assert FolderIssueCode.CHANGES_AT_ONCE in _codes(desk.check(app_id, folder))
    assert desk.save(app_id, folder).saved

    app, agent = desk.app(app_id), desk.agent(app_id)
    assert (app.name, app.description, app.icon) == ("Price watch", "Watches prices", "📈")
    assert (agent.name, agent.description, agent.icon) == ("Price watch", "Watches prices", "📈")
    assert not desk.save(app_id, folder).saved


def test_a_picture_is_stored_when_it_is_new_and_kept_after_that(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = {
        **_with_app(desk.export(app_id), icon_type="image", icon="i_000001"),
        "icons/i_000001.png": _PNG,
    }

    assert desk.save(app_id, folder).saved
    icon = desk.app(app_id).icon
    stored = desk.stored_files()
    assert desk.agent(app_id).icon == icon
    assert desk.agent(app_id).icon_type == AgentIconType.IMAGE

    assert desk.save(app_id, _with_soul(desk.export(app_id), prompt={"system_prompt": "Again."})).saved
    assert desk.app(app_id).icon == icon
    assert desk.stored_files() == stored


def test_a_picture_sent_under_another_number_is_stored_once(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = {
        **_with_app(desk.export(app_id), icon_type="image", icon="i_000007"),
        "icons/i_000007.png": _PNG,
    }

    assert desk.save(app_id, folder).saved
    assert desk.check(app_id, folder).changes == []
    assert "icons/i_000001.png" in desk.export(app_id)


def test_a_name_in_use_stops_the_save(desk: _Desk) -> None:
    desk.add_agent("Taken")
    app_id = desk.add_agent()

    result = desk.save(app_id, _with_app(desk.export(app_id), name="Taken"))

    assert not result.saved
    assert FolderIssueCode.NAME_TAKEN in _codes(result.check)


def test_a_name_taken_after_the_check_fails_the_save(desk: _Desk) -> None:
    desk.add_agent("Taken")
    app_id = desk.add_agent()
    before = desk.soul(app_id)
    desk.facts.hide_taken_name = True

    result = desk.save(app_id, _with_app(desk.export(app_id), name="Taken"))

    assert not result.saved
    assert FolderIssueCode.SAVE_FAILED in _codes(result.check)
    assert desk.soul(app_id) == before
    assert desk.app(app_id).name == "Market watch"
    assert desk.notified == []


def test_a_private_value_is_never_exported_and_survives_the_save(desk: _Desk) -> None:
    app_id = desk.add_agent()
    desk.change_soul(app_id, lambda soul: _set_token(soul, _TOKEN))
    folder = desk.export(app_id)

    assert not any(_TOKEN.encode() in data for data in folder.values())
    result = desk.save(app_id, _with_soul(folder, prompt={"system_prompt": "Watch closely."}))

    assert result.saved
    assert not any(_TOKEN in issue.message for issue in result.check.issues)
    assert _TOKEN in desk.soul(app_id).model_dump_json()


def test_a_save_another_save_overtook_is_refused_and_keeps_the_other_one(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_soul(desk.export(app_id), prompt={"system_prompt": "Watch closely."})
    desk.facts.before_save = lambda: desk.change_soul(app_id, lambda soul: _set_token(soul, _TOKEN))

    with pytest.raises(DraftChangedError):
        desk.save(app_id, folder)

    saved = desk.soul(app_id)
    assert saved.prompt.system_prompt != "Watch closely."
    assert _TOKEN in saved.model_dump_json()


def test_an_unfinished_agent_is_reported_and_still_saved(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_soul(desk.export(app_id), prompt={"system_prompt": "Use [§skill:absent:Absent§]."})

    result = desk.save(app_id, folder)

    assert result.saved
    assert not result.check.valid
    assert {FolderIssueCode.NOT_PUBLISHABLE, FolderIssueCode.MENTION_MISSING} <= _codes(result.check)


def test_an_agent_nobody_edited_yet_is_read_with_the_skills_its_draft_would_have(desk: _Desk) -> None:
    app_id = desk.add_agent()
    with desk.sessions.begin() as session:
        session.execute(delete(AgentConfigDraft))

    with desk.sessions() as session:
        read = read_agent_package_configuration(session, agent=desk.agent(app_id), version_id=None)

    assert read.include_draft


def test_a_setting_of_the_wrong_kind_is_named_without_its_value(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_soul(desk.export(app_id), config_note=["not-a-note"])

    [issue] = desk.check(app_id, folder).issues

    assert "agent_packages.agent_1.soul.config_note: " in issue.message
    assert "not-a-note" not in issue.message


def test_a_knowledge_base_the_workspace_lacks_keeps_its_place_on_every_save(desk: _Desk) -> None:
    app_id = desk.add_agent(
        soul={
            "knowledge": {
                "sets": [
                    {**_KNOWLEDGE_SET, "datasets": [{"id": "gone", "name": "Old docs"}]},
                ]
            }
        }
    )
    before = desk.soul(app_id).knowledge

    for prompt in ("One.", "Two."):
        assert desk.save(app_id, _with_soul(desk.export(app_id), prompt={"system_prompt": prompt})).saved

    assert desk.soul(app_id).knowledge == before


def test_a_knowledge_base_that_is_new_and_missing_is_saved_once(desk: _Desk) -> None:
    app_id = desk.add_agent()
    folder = _with_soul(desk.export(app_id), knowledge={"sets": [{**_KNOWLEDGE_SET, "datasets": [{"id": "gone"}]}]})

    assert desk.save(app_id, folder).saved
    assert not desk.save(app_id, folder).saved


def test_a_space_marked_missing_is_not_switched_on_again(desk: _Desk) -> None:
    app_id = desk.add_agent()
    space = AgentKnowledgeSpaceConfig(id="space-1", control_space_id=_FORBIDDEN_SPACE, name="Plans")
    desk.change_soul(app_id, lambda soul: soul.knowledge.spaces.append(space))
    folder = _with_soul(
        desk.export(app_id), knowledge={"spaces": [{**space.model_dump(mode="json"), "is_missing": True}]}
    )

    assert desk.save(app_id, folder).saved
    assert [saved.is_missing for saved in desk.soul(app_id).knowledge.spaces] == [True]


def test_a_contact_mentioned_by_its_id_counts_as_mentioned(desk: _Desk) -> None:
    app_id = desk.add_agent(soul={"prompt": {"system_prompt": "Ask [§human:person-1§]."}})
    contact = AgentHumanContactConfig(id="person-1", name="Ada", email="ada@example.com")
    desk.change_soul(app_id, lambda soul: soul.human.contacts.append(contact))

    messages = [issue.message for issue in desk.check(app_id, desk.export(app_id)).issues]

    assert not [message for message in messages if "human" in message]


def test_the_agents_it_may_call_stay_hidden_and_kept_and_an_open_editor_has_to_reload(desk: _Desk) -> None:
    target = "11111111-1111-4111-8111-111111111111"
    app_id = desk.add_agent(soul={"prompt": {"system_prompt": f"Ask [§agent:{target}§]."}})
    ref = AgentCallCandidateRef(agent_id=target, kind=AgentCallCandidateKind.DIFY)
    before = desk.export(app_id)
    unresolved = [issue.code for issue in desk.check(app_id, before).issues]
    desk.change_soul(app_id, lambda soul: soul.call_agents.append(ref))
    folder = desk.export(app_id)
    assert "call_agents" not in app_document(folder)["agent_packages"]["agent_1"]["soul"]
    assert FolderIssueCode.MENTION_MISSING in unresolved
    assert FolderIssueCode.MENTION_MISSING not in [issue.code for issue in desk.check(app_id, folder).issues]

    revision = desk.config_revision(app_id)
    assert desk.save(app_id, _with_soul(folder, config_note="Shorter")).saved

    assert desk.soul(app_id).call_agents == [ref]
    assert desk.config_revision(app_id) != revision


def test_a_listener_that_fails_after_the_commit_is_a_warning(desk: _Desk) -> None:
    app_id = desk.add_agent()
    desk.listener_fails = True

    result = desk.save(app_id, _with_soul(desk.export(app_id), prompt={"system_prompt": "New."}))

    assert result.saved
    assert FolderIssueCode.SAVE_UNFINISHED in _codes(result.check)
    assert desk.soul(app_id).prompt.system_prompt == "New."


def test_an_edit_undone_is_published_again_unless_the_shared_skills_differ(desk: _Desk) -> None:
    app_id = desk.add_agent()
    published = desk.export(app_id)
    desk.publish(app_id)

    assert desk.save(app_id, _with_soul(published, prompt={"system_prompt": "New."})).saved
    assert not desk.agent(app_id).active_config_is_published
    assert desk.save(app_id, published).saved
    assert desk.agent(app_id).active_config_is_published

    desk.share_skill(app_id)
    assert desk.save(app_id, _with_app(published, description="Other")).saved
    assert not desk.agent(app_id).active_config_is_published


@pytest.mark.parametrize(("published_priority", "published"), [(0, True), (1, False)])
def test_the_order_of_shared_skills_counts_as_a_change(desk: _Desk, published_priority: int, published: bool) -> None:
    app_id = desk.add_agent()
    desk.publish(app_id)
    desk.share_skill(app_id, published_priority=published_priority)

    assert desk.save(app_id, _with_app(desk.export(app_id), description="Other")).saved

    assert desk.agent(app_id).active_config_is_published is published


def test_a_tool_whose_secret_was_denied_is_reported_when_it_is_enabled(desk: _Desk) -> None:
    app_id = desk.add_agent()
    tool = AgentCliToolConfig.model_validate(
        {
            "id": "cli-1",
            "name": "search",
            "command": "rg",
            "enabled": False,
            "env": {"secret_refs": [{"name": "TOKEN", "permission_status": "denied"}]},
        }
    )
    desk.change_soul(app_id, lambda soul: soul.tools.cli_tools.append(tool))
    folder = _with_soul(desk.export(app_id), tools={"cli_tools": [{"id": "cli-1", "enabled": True}]})

    messages = [issue.message for issue in desk.check(app_id, folder).issues]

    assert [message for message in messages if "secret reference 'TOKEN' is not authorized" in message]


def test_a_folder_without_its_agent_is_refused(desk: _Desk) -> None:
    app_id = desk.add_agent()
    document = dict(app_document(desk.export(app_id)))
    del document["agent"], document["agent_packages"]

    check = desk.check(app_id, {APP_FILE: dump_yaml(document)})

    assert not check.valid
    assert "one Agent" in check.issues[-1].message


def test_knowledge_the_caller_may_not_use_stops_the_save(desk: _Desk) -> None:
    app_id = desk.add_agent()
    before = desk.soul(app_id)
    folder = _with_soul(
        desk.export(app_id),
        knowledge={"spaces": [{"id": "space-1", "control_space_id": _FORBIDDEN_SPACE, "name": "Secret plans"}]},
    )

    result = desk.save(app_id, folder)

    assert not result.saved
    assert FolderIssueCode.KNOWLEDGE_REFUSED in _codes(result.check)
    assert desk.soul(app_id) == before


def _with_tool(folder: Mapping[str, bytes], settings: Mapping[str, object]) -> dict[str, bytes]:
    tool = {
        "provider_type": "api",
        "provider_id": "bd2d8b55-5f78-4c31-a8bc-84b2947a1231",
        "tool_name": "call",
        "runtime_parameters": settings,
    }
    return _with_soul(folder, tools={"dify_tools": [tool]})


def test_a_tool_that_does_not_exist_is_saved_and_reported_as_not_publishable(desk: _Desk) -> None:
    app_id = desk.add_agent()

    result = desk.save(app_id, _with_tool(desk.export(app_id), {}))

    assert result.saved
    problems = [issue.message for issue in result.check.issues if issue.code == FolderIssueCode.NOT_PUBLISHABLE]
    assert any("agent_tool_declaration_not_found" in problem for problem in problems)


def test_a_tool_setting_naming_an_app_of_another_workspace_stops_the_save(desk: _Desk) -> None:
    app_id = desk.add_agent()
    before = desk.soul(app_id)
    exported = desk.export(app_id)

    refused = desk.save(app_id, _with_tool(exported, {"app": {"app_id": "0d4a7a50-2f0c-4f0a-9e0f-5a5b0c3f7e11"}}))

    assert not refused.saved
    assert FolderIssueCode.DRAFT_REFUSED in _codes(refused.check)
    assert desk.soul(app_id) == before
    assert desk.save(app_id, _with_tool(exported, {"app": {"app_id": app_id}})).saved
