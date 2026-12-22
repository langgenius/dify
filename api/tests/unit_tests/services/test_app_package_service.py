from __future__ import annotations

import copy
import gc
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable, Generator, Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock
from uuid import uuid4

import pytest
import yaml
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from configs import dify_config
from constants.dsl_version import CURRENT_APP_DSL_VERSION
from domain.app_folder.document import APP_FILE
from events.app_event import app_draft_workflow_was_synced
from extensions.application_services.agent import build_workspace_skill_reader
from graphon.variables import SecretVariable, StringVariable
from graphon.variables.segments import StringSegment
from libs.archive_writer import (
    ArchiveLimits,
    ArchiveOptions,
    ArchiveResult,
    StrictPathPolicy,
    entries_from_folder,
    write_archive,
)
from models import Account, App, AppMode
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import CustomizeTokenStrategy
from models.model import IconType, Site, UploadFile
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill, SkillVersion, SkillVersionManifest
from models.tools import ToolFile
from models.workflow import Workflow, WorkflowDraftVariable, WorkflowType
from repositories.agent.agent_config_repository import AgentConfigRepository
from repositories.agent.agent_package_resources import read_package_upload_files
from repositories.agent.agent_roster_repository import SQLAlchemyAgentRosterRepository
from repositories.agent.agent_skill_bindings import (
    exported_shared_skills,
    restore_package_workspace_skill_bindings,
)
from services.agent.dsl_entities import AgentPackage, AgentPackageWorkspaceSkill
from services.agent.errors import (
    InvalidRosterAgentPackageError,
    RosterAgentPackageExportFailedError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_resource import AgentPackageResourceExporter, _FileSource, _SkillSource
from services.agent.package_store import PackageUploadFile
from services.agent.workspace_skills import WorkspaceSkillReader
from services.app_dsl_service import AppDslService, Import
from services.app_in_place import kept_values_token
from services.app_package_service import AppPackageManifest, AppPackageService
from services.dsl_content import DSL_MAX_SIZE
from services.enterprise.rbac_service import RBACService
from services.entities.dsl_entities import DRAFT_FOLLOW_UP_FAILED, ImportStatus, make_app_dsl
from services.errors.app import DraftChangedError
from services.errors.base import NoPermissionError
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.skill_management_service import SkillManagementService
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant, make_upload_file, make_workflow
from tests.helpers.unit.services.app_folders import folder_of_package, package_of_folder, with_complete_jobs

"""Workflow packages restore node-owned Agents and assets across workspaces."""


def _bundle_any_app(app: App) -> bool:
    del app
    return True


class _MemoryStorage:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.saved: list[str] = []

    def load_stream(self, filename: str) -> Generator[bytes]:
        yield self.files[filename]

    def save(self, filename: str, data: bytes) -> None:
        self.files[filename] = data
        self.saved.append(filename)

    def delete(self, filename: str) -> None:
        del self.files[filename]


def _skill(name: str, marker: str) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("SKILL.md", f"---\nname: {name}\ndescription: {marker}\n---\n\n# Instructions\n{marker}\n")
        archive.writestr("scripts/run.py", f"print({marker!r})\n")
    return output.getvalue()


def _tool_file(session: Session, storage: _MemoryStorage, key: str, payload: bytes) -> ToolFile:
    row = ToolFile(
        tenant_id="tenant-1",
        user_id="account-1",
        conversation_id=None,
        file_key=key,
        name=key.rsplit("/", 1)[-1],
        mimetype="application/zip",
        size=len(payload),
        original_url=None,
    )
    storage.files[key] = payload
    session.add(row)
    return row


def _source(
    session: Session, storage: _MemoryStorage, *, mode: AppMode = AppMode.WORKFLOW, published: bool = False
) -> App:
    app = make_app(mode=mode, name="Inline Workflow")
    nodes = [
        {
            "id": f"node-{index}",
            "data": {"type": "agent", "version": "2", "title": f"Agent {index}", "agent_node_kind": "dify_agent"},
        }
        for index in (1, 2)
    ]
    workflow = make_workflow(
        workflow_id="workflow-1",
        app_id=app.id,
        graph={"nodes": nodes, "edges": []},
        workflow_type=WorkflowType.CHAT if mode == AppMode.ADVANCED_CHAT else WorkflowType.WORKFLOW,
        version="2026-01-01 00:00:00" if published else Workflow.VERSION_DRAFT,
    )
    session.add_all([app, workflow])
    for index in (1, 2):
        skill_file = _tool_file(
            session, storage, f"tools/skill-{index}.zip", _skill("research", f"Agent {index} skill")
        )
        notes = _tool_file(session, storage, f"tools/notes-{index}.txt", f"Agent {index} notes".encode())
        upload = make_upload_file(file_id=f"upload-{index}", key=f"uploads/guide-{index}.txt", name="guide.txt")
        storage.files[upload.key] = f"Agent {index} guide".encode()
        agent = Agent(
            id=f"source-agent-{index}",
            tenant_id=app.tenant_id,
            name=f"Inline {index}",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id=app.id,
            workflow_id=workflow.id,
            workflow_node_id=f"node-{index}",
            status=AgentStatus.ACTIVE,
            created_by="account-1",
        )
        soul = AgentSoulConfig.model_validate(
            {
                "prompt": {"system_prompt": f"Bound snapshot {index}"},
                "config_skills": [{"name": "research", "file_id": skill_file.id}],
                "config_files": [
                    {"name": "notes.txt", "file_kind": "tool_file", "file_id": notes.id},
                    {"name": "guide.txt", "file_kind": "upload_file", "file_id": upload.id},
                ],
            }
        )
        snapshot = AgentConfigSnapshot(
            id=f"source-snapshot-{index}",
            tenant_id=app.tenant_id,
            agent_id=agent.id,
            version=1,
            config_snapshot=soul,
            created_by="account-1",
        )
        active = AgentConfigSnapshot(
            id=f"active-snapshot-{index}",
            tenant_id=app.tenant_id,
            agent_id=agent.id,
            version=2,
            config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "Unbound active snapshot"}}),
            created_by="account-1",
        )
        agent.active_config_snapshot_id = active.id
        binding = WorkflowAgentNodeBinding(
            tenant_id=app.tenant_id,
            app_id=app.id,
            workflow_id=workflow.id,
            workflow_version=workflow.version,
            node_id=f"node-{index}",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=agent.id,
            current_snapshot_id=snapshot.id,
            node_job_config={"workflow_prompt": f"Job {index}"},
            created_by="account-1",
        )
        session.add_all([upload, agent, snapshot, active, binding])
        if index == 1:
            workspace_archive = _tool_file(
                session, storage, "tools/workspace.zip", _skill("workspace", "Workspace skill")
            )
            skill = Skill(
                id="source-workspace-skill",
                tenant_id=app.tenant_id,
                name="workspace",
                display_name="Workspace",
                description="Workspace skill",
                created_by="account-1",
                updated_by="account-1",
            )
            version = SkillVersion(
                id="source-skill-version",
                skill_id=skill.id,
                version_number=1,
                version_name="1.0",
                publish_note="",
                manifest=SkillVersionManifest(
                    name="workspace", display_name="Workspace", description="Workspace skill", files=[]
                ),
                archive_tool_file_id=workspace_archive.id,
                archive_size=workspace_archive.size,
                hash_code="workspace-hash",
                published_by="account-1",
            )
            skill.latest_published_version_id = version.id
            session.add_all(
                [
                    skill,
                    version,
                    AgentSkillBindingSnapshot(
                        tenant_id=app.tenant_id,
                        agent_id=agent.id,
                        config_snapshot_id=snapshot.id,
                        skill_id=skill.id,
                        priority=0,
                        created_by="account-1",
                    ),
                ]
            )
    session.commit()
    return app


def _account(tenant_id: str = "tenant-2") -> Account:
    return make_account(tenant=make_tenant(tenant_id=tenant_id))


def _import(
    session: Session,
    content: bytes,
    *,
    app_id: str | None = None,
    account: Account | None = None,
    preserve_agent_bindings: bool = False,
) -> Import:
    prepared = AppPackageService().read_package(io.BytesIO(content), accept_roster_references=preserve_agent_bindings)
    assert prepared is not None
    with prepared:
        result = AppDslService(session).import_app(
            account=account or _account(),
            import_mode="yaml-content",
            yaml_content=prepared.dsl,
            app_id=app_id,
            package=prepared,
            preserve_agent_bindings=preserve_agent_bindings,
        )
    if result.status == ImportStatus.FAILED:
        session.rollback()
    else:
        session.commit()
    return result


def _rewrite(
    content: bytes, mutate: Callable[[AppPackageManifest, dict[str, object], dict[str, bytes]], None]
) -> bytes:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = AppPackageManifest.model_validate(yaml.safe_load(members["manifest.yaml"]))
    data = yaml.safe_load(members["app.yaml"])
    mutate(manifest, data, members)
    members["app.yaml"] = yaml.safe_dump(data).encode()
    manifest.apps[0].size = len(members["app.yaml"])
    manifest.apps[0].sha256 = hashlib.sha256(members["app.yaml"]).hexdigest()
    members["manifest.yaml"] = yaml.safe_dump(manifest.model_dump(mode="json")).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return output.getvalue()


def _add_roster_node(session: Session, app: App, *, graph_binding: Mapping[str, object] | None = None) -> Agent:
    workflow = session.get(Workflow, "workflow-1")
    assert workflow is not None
    graph = workflow.graph_dict
    data: dict[str, object] = {"type": "agent", "version": "2", "title": "Roster", "agent_node_kind": "dify_agent"}
    if graph_binding is not None:
        data["agent_binding"] = dict(graph_binding)
    graph["nodes"].append({"id": "node-3", "data": data})
    workflow.graph = json.dumps(graph)
    agent = Agent(
        id="roster-agent-1",
        tenant_id=app.tenant_id,
        name="Roster",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="roster-snapshot-1",
        created_by="account-1",
    )
    snapshot = AgentConfigSnapshot(
        id="roster-snapshot-1",
        tenant_id=app.tenant_id,
        agent_id=agent.id,
        version=1,
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "Roster"}}),
        created_by="account-1",
    )
    binding = WorkflowAgentNodeBinding(
        tenant_id=app.tenant_id,
        app_id=app.id,
        workflow_id=workflow.id,
        workflow_version=workflow.version,
        node_id="node-3",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config={"workflow_prompt": "Roster job"},
        created_by="account-1",
    )
    session.add_all([agent, snapshot, binding])
    session.commit()
    return agent


def _read_export(content: bytes) -> tuple[dict[str, object], dict[str, object]]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return yaml.safe_load(archive.read("app.yaml")), yaml.safe_load(archive.read("manifest.yaml"))


def _node_data(data: dict[str, object], node_id: str = "node-3") -> dict[str, object]:
    workflow = cast(dict[str, dict[str, list[dict[str, object]]]], data["workflow"])
    return next(cast(dict[str, object], node["data"]) for node in workflow["graph"]["nodes"] if node["id"] == node_id)


def _workspace_skills(session: Session, storage: _MemoryStorage) -> WorkspaceSkillReader:
    """Use the export's SQLite database and storage for legacy Skill archives."""
    return WorkspaceSkillReader(
        store=AgentConfigRepository(session_factory=sessionmaker(bind=session.get_bind())),
        load_archive=lambda key: b"".join(storage.load_stream(key)),
        codec=SkillManagementService,
    )


def _roster_export(session: Session, storage: _MemoryStorage) -> bytes:
    app = _source(session, storage)
    _add_roster_node(session, app)
    with AppPackageService().export_app(
        workspace_skills=_workspace_skills(session, storage),
        may_bundle=_bundle_any_app,
        app_model=app,
        preserve_agent_bindings=True,
    ) as exported:
        return exported.archive.read()


def _bindings_by_node(session: Session, app_id: str | None) -> dict[str, WorkflowAgentNodeBinding]:
    rows = session.scalars(select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.app_id == app_id))
    return {row.node_id: row for row in rows}


@pytest.fixture(autouse=True)
def _no_listeners_from_other_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real listeners need a running application; another test file in the same process may have loaded them."""
    monkeypatch.setattr(app_draft_workflow_was_synced, "receivers", {})


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine) -> _MemoryStorage:
    backend = _MemoryStorage()
    monkeypatch.setattr("services.workflow_service.db", SimpleNamespace(engine=sqlite_engine))
    monkeypatch.setattr("services.app_package_service.storage", backend)
    monkeypatch.setattr("services.app_dsl_service.storage", backend)
    monkeypatch.setattr(DependenciesAnalysisService, "generate_dependencies", lambda **_kwargs: [])
    return backend


class TestWorkflowPackageServiceCases:
    @staticmethod
    @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
    @pytest.mark.parametrize("published", [False, True])
    def test_package_round_trip_restores_bound_agents_and_resources(
        sqlite_session: Session,
        storage: _MemoryStorage,
        mode: AppMode,
        published: bool,
    ) -> None:
        app = _source(sqlite_session, storage, mode=mode, published=published)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            workflow_id="workflow-1" if published else None,
        ) as exported:
            content = exported.archive.read()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            manifest = yaml.safe_load(archive.read("manifest.yaml"))
            assert all(
                "audit" not in resource
                for group in manifest["agent_resources"].values()
                for resource in [*group["skills"], *group["files"]]
            )
        prepared = AppPackageService().read_package(io.BytesIO(content))
        assert prepared is not None
        with prepared:
            assert len(prepared.agent_resources) == 2
            assert [p.soul.prompt.system_prompt for p in prepared.agents.values()] == [
                "Bound snapshot 1",
                "Bound snapshot 2",
            ]
            assert all(not p.omitted_assets for p in prepared.agents.values())
            assert {r.name for group in prepared.agent_resources.values() for r in group.skills} == {
                "research",
                "workspace",
            }
        result = _import(sqlite_session, content)
        assert result.status == ImportStatus.COMPLETED, result.error
        assert result.app_mode == mode
        bindings = sqlite_session.scalars(
            select(WorkflowAgentNodeBinding)
            .where(WorkflowAgentNodeBinding.app_id == result.app_id)
            .order_by(WorkflowAgentNodeBinding.node_id)
        ).all()
        assert len(bindings) == 2
        for index, binding in enumerate(bindings, 1):
            assert binding.tenant_id == "tenant-2"
            assert binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
            assert binding.node_job_config_dict["workflow_prompt"] == f"Job {index}"
            agent = sqlite_session.get(Agent, binding.agent_id)
            assert agent is not None
            assert (agent.scope, agent.app_id, agent.workflow_id, agent.workflow_node_id) == (
                AgentScope.WORKFLOW_ONLY,
                result.app_id,
                binding.workflow_id,
                binding.node_id,
            )
            snapshot = sqlite_session.get(AgentConfigSnapshot, binding.current_snapshot_id)
            assert snapshot is not None
            soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
            assert soul.prompt.system_prompt == f"Bound snapshot {index}"
            assert len(soul.config_skills) == (2 if index == 1 else 1)
            for ref in soul.config_skills:
                file = sqlite_session.get(ToolFile, ref.file_id)
                assert file is not None
                assert file.tenant_id == "tenant-2"
                assert not ref.is_missing
                with zipfile.ZipFile(io.BytesIO(storage.files[file.file_key])) as archive:
                    expected = f"Agent {index} skill" if ref.name == "research" else "Workspace skill"
                    assert expected.encode() in archive.read("SKILL.md")
            for ref in soul.config_files:
                row = sqlite_session.get(ToolFile if ref.file_kind == "tool_file" else UploadFile, ref.file_id)
                assert row is not None
                assert row.tenant_id == "tenant-2"
                key = row.file_key if isinstance(row, ToolFile) else row.key
                expected = f"Agent {index} notes" if ref.name == "notes.txt" else f"Agent {index} guide"
                assert storage.files[key] == expected.encode()
                if isinstance(row, UploadFile):
                    assert row.used is True
                    assert row.used_by == "account-1"
            assert (
                sqlite_session.scalar(select(AgentSkillBinding).where(AgentSkillBinding.agent_id == agent.id)) is None
            )

    @staticmethod
    @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
    def test_an_exported_package_round_trips_through_its_editable_folder(
        sqlite_session: Session, storage: _MemoryStorage, mode: AppMode
    ) -> None:
        app = _source(sqlite_session, storage, mode=mode, published=False)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            workflow_id=None,
        ) as exported:
            folder = folder_of_package(exported.archive.read())

        packed = package_of_folder(folder)

        prepared = AppPackageService().read_package(io.BytesIO(packed.package))
        assert prepared is not None
        with prepared:
            assert prepared.invalid_skills == {}
        assert folder_of_package(packed.package) == folder
        assert sorted(path for path in folder if path != APP_FILE) == [
            "agents/inline-1/files/guide.txt",
            "agents/inline-1/files/notes.txt",
            "agents/inline-1/skills/research/SKILL.md",
            "agents/inline-1/skills/research/scripts/run.py",
            "agents/inline-1/workspace_skills/workspace/SKILL.md",
            "agents/inline-1/workspace_skills/workspace/scripts/run.py",
            "agents/inline-2/files/guide.txt",
            "agents/inline-2/files/notes.txt",
            "agents/inline-2/skills/research/SKILL.md",
            "agents/inline-2/skills/research/scripts/run.py",
        ]

    @staticmethod
    def test_workflow_export_layout_golden(sqlite_session: Session, storage: _MemoryStorage) -> None:
        """Golden: the exact members and manifest of a workflow package export today.

        Checksums and sizes are normalized because zipped skills carry timestamps; their format is checked.
        """
        app = _source(sqlite_session, storage, mode=AppMode.WORKFLOW, published=False)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            workflow_id=None,
        ) as exported:
            filename = exported.filename
            content = exported.archive.read()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            manifest = yaml.safe_load(archive.read("manifest.yaml"))

        def normalized(resource: dict[str, object]) -> dict[str, object]:
            assert re.fullmatch(r"[0-9a-f]{64}", str(resource["sha256"]))
            assert isinstance(resource["size"], int)
            assert resource["size"] > 0
            return {**resource, "sha256": "<sha256>", "size": "<size>"}

        assert filename == "inline-workflow.ifpkg"
        assert names == [
            "s_000001.zip",
            "s_000003.zip",
            "f_000001.txt",
            "f_000002.txt",
            "s_000002.zip",
            "f_000003.txt",
            "f_000004.txt",
            "manifest.yaml",
            "app.yaml",
        ]
        assert list(manifest) == ["agent_resources", "apps", "format", "format_version"]
        assert (manifest["format"], manifest["format_version"]) == ("dify.app", 2)
        assert [normalized(app_entry) for app_entry in manifest["apps"]] == [
            {"path": "app.yaml", "sha256": "<sha256>", "size": "<size>"}
        ]
        assert {
            agent: {kind: [normalized(item) for item in items] for kind, items in group.items()}
            for agent, group in manifest["agent_resources"].items()
        } == {
            "agent_1": {
                "files": [
                    {"id": "f_000001", "path": "f_000001.txt", "sha256": "<sha256>", "size": "<size>"},
                    {"id": "f_000002", "path": "f_000002.txt", "sha256": "<sha256>", "size": "<size>"},
                ],
                "skills": [
                    {
                        "id": "s_000001",
                        "name": "research",
                        "path": "s_000001.zip",
                        "scope": "agent_config",
                        "sha256": "<sha256>",
                        "size": "<size>",
                    },
                    {
                        "id": "s_000003",
                        "name": "workspace",
                        "path": "s_000003.zip",
                        "scope": "workspace",
                        "sha256": "<sha256>",
                        "size": "<size>",
                    },
                ],
            },
            "agent_2": {
                "files": [
                    {"id": "f_000003", "path": "f_000003.txt", "sha256": "<sha256>", "size": "<size>"},
                    {"id": "f_000004", "path": "f_000004.txt", "sha256": "<sha256>", "size": "<size>"},
                ],
                "skills": [
                    {
                        "id": "s_000002",
                        "name": "research",
                        "path": "s_000002.zip",
                        "scope": "agent_config",
                        "sha256": "<sha256>",
                        "size": "<size>",
                    },
                ],
            },
        }

    @staticmethod
    @pytest.mark.parametrize("share_site_icon_with_agent", [False, True])
    def test_workflow_export_collects_app_and_site_icons(
        sqlite_session: Session, storage: _MemoryStorage, share_site_icon_with_agent: bool
    ) -> None:
        """Export every referenced image once, including Site images already collected for an Agent."""
        app = _source(sqlite_session, storage)

        def add_icon(name: str) -> str:
            payload = name.encode()
            key = f"uploads/{name}.png"
            storage.files[key] = payload
            upload = make_upload_file(
                tenant_id=app.tenant_id,
                key=key,
                name=f"{name}.png",
                size=len(payload),
                extension="png",
                mime_type="image/png",
            )
            sqlite_session.add(upload)
            return upload.id

        app.icon_type, app.icon = IconType.IMAGE, add_icon("app-icon")
        agent = sqlite_session.get(Agent, "source-agent-1")
        assert agent is not None
        agent.icon_type, agent.icon = AgentIconType.IMAGE, add_icon("agent-icon")
        site_icon = agent.icon if share_site_icon_with_agent else add_icon("site-icon")
        sqlite_session.add(
            Site(
                app_id=app.id,
                title="Workflow Site",
                default_language="en-US",
                customize_token_strategy=CustomizeTokenStrategy.UUID,
                icon_type=IconType.IMAGE,
                icon=site_icon,
            )
        )
        sqlite_session.commit()

        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            with zipfile.ZipFile(exported.archive) as archive:
                data = yaml.safe_load(archive.read("app.yaml"))
                manifest = AppPackageManifest.model_validate(yaml.safe_load(archive.read("manifest.yaml")))
                app_ref = data["app"]["icon"]
                site_ref = data["site"]["icon"]
                agent_ref = data["agent_packages"]["agent_1"]["metadata"]["icon"]
                assert app_ref not in {site_ref, agent_ref}
                assert (site_ref == agent_ref) is share_site_icon_with_agent
                assert len(manifest.icons) == (2 if share_site_icon_with_agent else 3)
                assert {icon.id: archive.read(icon.path) for icon in manifest.icons} == {
                    app_ref: b"app-icon",
                    agent_ref: b"agent-icon",
                    site_ref: b"agent-icon" if share_site_icon_with_agent else b"site-icon",
                }

    @staticmethod
    def test_yaml_export_still_omits_resources(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = _source(sqlite_session, storage)
        data = yaml.safe_load(AppDslService.export_dsl(app, session=sqlite_session))
        for package in data["agent_packages"].values():
            assert package["omitted_assets"]
            assert all(item["is_missing"] and item["file_id"] == "" for item in package["soul"]["config_files"])

    @staticmethod
    def test_export_rejects_cross_tenant_assets(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = _source(sqlite_session, storage)
        row = sqlite_session.get(UploadFile, "upload-1")
        assert row is not None
        row.tenant_id = "tenant-elsewhere"
        sqlite_session.commit()
        with pytest.raises(RosterAgentPackageExportFailedError, match="payload is unavailable"):
            AppPackageService().export_app(
                workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
            )

    @staticmethod
    @pytest.mark.parametrize(
        "mutation", ["unknown_agent", "cross_agent_file", "unreferenced_agent", "duplicate_path", "file_checksum"]
    )
    def test_rejects_invalid_resource_ownership_before_upload(
        sqlite_session: Session,
        storage: _MemoryStorage,
        mutation: str,
    ) -> None:
        app = _source(sqlite_session, storage)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()

        def mutate(manifest: AppPackageManifest, data: dict[str, object], members: dict[str, bytes]) -> None:
            resources = manifest.agent_resources
            if mutation == "unknown_agent":
                resources["unknown"] = resources.pop("agent_1")
            elif mutation == "cross_agent_file":
                agents = cast(dict[str, object], data["agent_packages"])
                first = AgentPackage.model_validate(agents["agent_1"])
                second = AgentPackage.model_validate(agents["agent_2"])
                first.soul.config_files[0].file_id = second.soul.config_files[0].file_id
                agents["agent_1"] = first.model_dump(mode="json")
            elif mutation == "unreferenced_agent":
                cast(dict[str, dict[str, list[object]]], data["workflow"])["graph"]["nodes"].pop()
            elif mutation == "duplicate_path":
                resources["agent_2"].files[0] = resources["agent_1"].files[0]
            else:
                resource = resources["agent_1"].files[0]
                members[resource.path] = b"x" * resource.size

        with pytest.raises(InvalidRosterAgentPackageError):
            AppPackageService().read_package(io.BytesIO(_rewrite(content, mutate)))
        assert storage.saved == []

    @staticmethod
    def test_pending_import_retains_materialized_resources_and_damage_warnings(
        sqlite_session: Session,
        storage: _MemoryStorage,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app = _source(sqlite_session, storage)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()

        def mutate(manifest: AppPackageManifest, data: dict[str, object], members: dict[str, bytes]) -> None:
            resources = manifest.agent_resources
            data["version"] = "99.0.0"
            resource = resources["agent_1"].skills[0]
            members[resource.path] = b"x" * resource.size

        pending: dict[str, str] = {}
        monkeypatch.setattr(
            "services.app_dsl_service.redis_client.setex", lambda key, _ttl, value: pending.__setitem__(key, value)
        )
        monkeypatch.setattr("services.app_dsl_service.redis_client.get", pending.get)
        monkeypatch.setattr("services.app_dsl_service.redis_client.delete", pending.pop)
        result = _import(sqlite_session, _rewrite(content, mutate))
        assert result.status == ImportStatus.PENDING
        saved_count = len(storage.saved)
        confirmed = AppDslService(sqlite_session).confirm_import(import_id=result.id, account=_account())
        assert confirmed.status == ImportStatus.COMPLETED_WITH_WARNINGS, confirmed.error
        assert any(
            warning.code == "agent_skill_missing" and warning.path.startswith("agent_packages.agent_1.")
            for warning in confirmed.warnings
        )
        assert len(storage.saved) == saved_count
        assert not pending

    @staticmethod
    def test_overwrite_permission_is_checked_before_resource_upload(
        sqlite_session: Session,
        storage: _MemoryStorage,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app = _source(sqlite_session, storage)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()
        monkeypatch.setattr(AppDslService, "_load_app_for_overwrite", Mock(side_effect=NoPermissionError("Denied")))
        with pytest.raises(NoPermissionError):
            _import(sqlite_session, content, app_id="protected-app")
        assert not storage.saved

    @staticmethod
    def test_overwrite_replaces_inline_agents_and_reports_previous_owners(
        sqlite_session: Session,
        storage: _MemoryStorage,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app = _source(sqlite_session, storage)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()
        original = _import(sqlite_session, content)
        assert original.status == ImportStatus.COMPLETED, original.error
        old_agents = set(
            sqlite_session.scalars(
                select(WorkflowAgentNodeBinding.agent_id).where(WorkflowAgentNodeBinding.app_id == original.app_id)
            )
        )
        sqlite_session.commit()
        retirement = Mock()
        monkeypatch.setattr("services.app_dsl_service.retire_unowned_workflow_agents", retirement)
        updated = _import(sqlite_session, content, app_id=original.app_id)
        assert updated.status == ImportStatus.COMPLETED, updated.error
        assert updated.app_id == original.app_id
        new_agents = set(
            sqlite_session.scalars(
                select(WorkflowAgentNodeBinding.agent_id).where(WorkflowAgentNodeBinding.app_id == original.app_id)
            )
        )
        assert len(new_agents) == len(old_agents) == 2
        assert not (new_agents & old_agents)
        retirement.assert_called_once_with(tenant_id="tenant-2", agent_ids=old_agents, account_id="account-1")

    @staticmethod
    @pytest.mark.parametrize("legacy_skill", [False, True])
    def test_resource_io_runs_without_database_transactions(
        sqlite_session: Session,
        storage: _MemoryStorage,
        monkeypatch: pytest.MonkeyPatch,
        legacy_skill: bool,
    ) -> None:
        app = _source(sqlite_session, storage)
        if legacy_skill:
            version = sqlite_session.get(SkillVersion, "source-skill-version")
            assert version is not None
            version.manifest = version.manifest.model_copy(update={"name": None})
            sqlite_session.commit()
        engine = sqlite_session.get_bind()
        assert isinstance(engine, Engine)
        pool = engine.pool
        assert isinstance(pool, QueuePool)

        def before_io() -> None:
            assert not sqlite_session.in_transaction()
            assert pool.checkedout() == 0

        load_stream = storage.load_stream
        save = storage.save

        def checked_load(filename: str) -> Generator[bytes]:
            before_io()
            yield from load_stream(filename)

        def checked_save(filename: str, data: bytes) -> None:
            before_io()
            save(filename, data)

        monkeypatch.setattr(storage, "load_stream", checked_load)
        monkeypatch.setattr(storage, "save", checked_save)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()
        result = _import(sqlite_session, content)
        assert result.status == ImportStatus.COMPLETED, result.error

    @staticmethod
    def test_missing_assets_remain_explicit_import_warnings(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = _source(sqlite_session, storage)
        snapshot = sqlite_session.get(AgentConfigSnapshot, "source-snapshot-1")
        assert snapshot is not None
        soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        soul.config_files[0].is_missing = True
        soul.config_files[0].file_id = ""
        snapshot.config_snapshot = soul
        sqlite_session.commit()
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            result = _import(sqlite_session, exported.archive.read())
        assert result.status == ImportStatus.COMPLETED_WITH_WARNINGS, result.error
        assert any(warning.code == "agent_file_omitted" for warning in result.warnings)

    @staticmethod
    def test_reader_keeps_legacy_packaged_roster_nodes(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = _source(sqlite_session, storage)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage), may_bundle=_bundle_any_app, app_model=app
        ) as exported:
            content = exported.archive.read()

        def mutate(_manifest: AppPackageManifest, data: dict[str, object], _members: dict[str, bytes]) -> None:
            cast(dict[str, object], _node_data(data, "node-1")["agent_binding"])["binding_type"] = "roster_agent"

        legacy = _rewrite(content, mutate)
        prepared = AppPackageService().read_package(io.BytesIO(legacy), accept_roster_references=True)
        assert prepared is not None
        prepared.close()

    @staticmethod
    def test_package_export_keeps_roster_references(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = _source(sqlite_session, storage)
        _add_roster_node(sqlite_session, app)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            preserve_agent_bindings=True,
        ) as exported:
            data, manifest = _read_export(exported.archive.read())
        node = _node_data(data)
        assert node["agent_binding"] == {
            "binding_type": "roster_agent",
            "agent_id": "roster-agent-1",
            "current_snapshot_id": "roster-snapshot-1",
        }
        assert node["agent_task"] == "Roster job"
        assert (
            set(cast(dict[str, object], manifest["agent_resources"]))
            == set(cast(dict[str, object], data["agent_packages"]))
            == {"agent_1", "agent_2"}
        )

    @staticmethod
    @pytest.mark.usefixtures("storage")
    def test_roster_only_package_export_passes_self_check(sqlite_session: Session, storage: _MemoryStorage) -> None:
        app = make_app(mode=AppMode.WORKFLOW, name="Roster Only")
        workflow = make_workflow(
            workflow_id="workflow-1",
            app_id=app.id,
            graph={"nodes": [], "edges": []},
            workflow_type=WorkflowType.WORKFLOW,
            version=Workflow.VERSION_DRAFT,
        )
        sqlite_session.add_all([app, workflow])
        sqlite_session.commit()
        _add_roster_node(sqlite_session, app)
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            preserve_agent_bindings=True,
        ) as exported:
            data, manifest = _read_export(exported.archive.read())
        assert not manifest.get("agent_resources")
        assert cast(dict[str, object], _node_data(data)["agent_binding"])["agent_id"] == "roster-agent-1"

    @staticmethod
    def test_published_export_projects_the_exported_versions_bindings(
        sqlite_session: Session, storage: _MemoryStorage
    ) -> None:
        app = _source(sqlite_session, storage, published=True)
        _add_roster_node(sqlite_session, app, graph_binding={"binding_type": "roster_agent", "agent_id": "stale-agent"})
        with AppPackageService().export_app(
            workspace_skills=_workspace_skills(sqlite_session, storage),
            may_bundle=_bundle_any_app,
            app_model=app,
            workflow_id="workflow-1",
            preserve_agent_bindings=True,
        ) as exported:
            content = exported.archive.read()
        data, _manifest = _read_export(content)
        node = _node_data(data)
        assert cast(dict[str, object], node["agent_binding"])["agent_id"] == "roster-agent-1"
        assert node["agent_task"] == "Roster job"
        result = _import(sqlite_session, content, account=_account("tenant-1"), preserve_agent_bindings=True)
        assert result.status == ImportStatus.COMPLETED, result.error
        roster = sqlite_session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.app_id == result.app_id,
                WorkflowAgentNodeBinding.node_id == "node-3",
            )
        ).one()
        assert (roster.binding_type, roster.agent_id) == (WorkflowAgentBindingType.ROSTER_AGENT, "roster-agent-1")
        assert roster.node_job_config_dict["workflow_prompt"] == "Roster job"

    @staticmethod
    def test_overwrite_with_mixed_graph_keeps_roster_link(
        sqlite_session: Session, storage: _MemoryStorage, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("services.app_dsl_service.retire_unowned_workflow_agents", lambda **_kwargs: None)
        content = _roster_export(sqlite_session, storage)
        account = _account("tenant-1")
        original = _import(sqlite_session, content, account=account, preserve_agent_bindings=True)
        updated = _import(
            sqlite_session, content, app_id=original.app_id, account=account, preserve_agent_bindings=True
        )
        assert updated.status == ImportStatus.COMPLETED, updated.error
        rows = _bindings_by_node(sqlite_session, original.app_id)
        assert rows["node-3"].binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert rows["node-3"].agent_id == "roster-agent-1"
        assert rows["node-3"].node_job_config_dict["workflow_prompt"] == "Roster job"
        assert {rows["node-1"].binding_type, rows["node-2"].binding_type} == {WorkflowAgentBindingType.INLINE_AGENT}

    @staticmethod
    def test_unresolvable_roster_reference_fails_the_import(sqlite_session: Session, storage: _MemoryStorage) -> None:
        content = _roster_export(sqlite_session, storage)

        def mutate(_manifest: AppPackageManifest, data: dict[str, object], _members: dict[str, bytes]) -> None:
            cast(dict[str, object], _node_data(data)["agent_binding"])["agent_id"] = "missing-agent"

        result = _import(
            sqlite_session, _rewrite(content, mutate), account=_account("tenant-1"), preserve_agent_bindings=True
        )
        assert result.status == ImportStatus.FAILED
        assert "roster agent" in (result.error or "")

    @staticmethod
    def test_confirm_keeps_roster_link(
        sqlite_session: Session, storage: _MemoryStorage, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        content = _roster_export(sqlite_session, storage)

        def mutate(_manifest: AppPackageManifest, data: dict[str, object], _members: dict[str, bytes]) -> None:
            data["version"] = "99.0.0"

        pending: dict[str, str] = {}
        monkeypatch.setattr(
            "services.app_dsl_service.redis_client.setex", lambda key, _ttl, value: pending.__setitem__(key, value)
        )
        monkeypatch.setattr("services.app_dsl_service.redis_client.get", pending.get)
        monkeypatch.setattr("services.app_dsl_service.redis_client.delete", pending.pop)
        account = _account("tenant-1")
        result = _import(sqlite_session, _rewrite(content, mutate), account=account, preserve_agent_bindings=True)
        assert result.status == ImportStatus.PENDING
        confirmed = AppDslService(sqlite_session).confirm_import(import_id=result.id, account=account)
        assert confirmed.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_WARNINGS}, confirmed.error
        row = _bindings_by_node(sqlite_session, confirmed.app_id)["node-3"]
        assert row.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert row.agent_id == "roster-agent-1"


"""Ordinary App packages preserve DSLs and enforce container integrity."""


def _archive(dsl: str, **manifest_overrides: object) -> io.BytesIO:
    payload = dsl.encode()
    manifest = {
        "format": "dify.app",
        "format_version": 1,
        "apps": [{"path": "app.yaml", "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}],
        **manifest_overrides,
    }
    source = io.BytesIO()
    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.yaml", yaml.safe_dump(manifest))
        archive.writestr("app.yaml", payload)
    source.seek(0)
    return source


def _dsl_with_size(size: int) -> str:
    header = "kind: app\napp:\n  mode: workflow\n  description: "
    padding = size - len(header.encode("utf-8"))
    return header + "\U0001f600" * (padding // 4) + "a" * (padding % 4)


def _roster_archive(binding: dict[str, object], agent_job: dict[str, object] | None = None) -> io.BytesIO:
    node_data = {
        "type": "agent",
        "version": "2",
        "title": "Roster",
        "agent_node_kind": "dify_agent",
        "agent_binding": binding,
        "agent_job": agent_job or {"workflow_prompt": "Roster job"},
    }
    dsl = yaml.safe_dump(
        {
            "kind": "app",
            "app": {"mode": "workflow", "name": "Roster"},
            "workflow": {"graph": {"nodes": [{"id": "node-1", "data": node_data}], "edges": []}},
        }
    )
    with AppPackageService().export(dsl=dsl, name="Roster", workflow_tools=[]) as package:
        return io.BytesIO(package.archive.read())


_FOLDER_DSL = "kind: app\nversion: 0.1.0\napp:\n  mode: workflow\n"


def _rebuild_from_folder(extra: dict[str, bytes]) -> ArchiveResult:
    with (
        AppPackageService().export(dsl=_FOLDER_DSL, name="Example", workflow_tools=[]) as package,
        zipfile.ZipFile(package.archive) as source,
    ):
        parts = {name: io.BytesIO(source.read(name)) for name in source.namelist()}
    parts.update({path: io.BytesIO(data) for path, data in extra.items()})
    limits = ArchiveLimits(dify_config.AGENT_PACKAGE_MAX_ENTRIES, dify_config.AGENT_PACKAGE_MAX_BYTES)
    return write_archive(entries_from_folder(parts), ArchiveOptions(StrictPathPolicy(), limits))


class TestAppPackageServiceCases:
    @staticmethod
    @pytest.mark.parametrize("mode", ["workflow", "advanced-chat", "chat", "completion", "agent-chat"])
    @pytest.mark.parametrize("version", ["0.1.0", "99.0.0"])
    def test_round_trip_retains_exact_dsl_and_defers_version_handling(mode: str, version: str) -> None:
        dsl = f"kind: app\nversion: {version}\napp:\n  mode: {mode}\n# Preserve the DSL verbatim.\n"
        service = AppPackageService()
        with service.export(dsl=dsl, name="Example App", workflow_tools=[]) as package:
            assert package.filename == "example-app.ifpkg"
            _, manifest = _read_export(package.archive.read())
            assert manifest["format_version"] == 2
            package.archive.seek(0)
            prepared = service.read_package(package.archive)
            assert prepared is not None
            with prepared:
                assert prepared.dsl == dsl
            assert package.archive.tell() == 0
        assert package.archive.closed

    @staticmethod
    @pytest.mark.parametrize("format_version", [1, 2])
    def test_reads_packages_without_workflow_tools(format_version: int) -> None:
        prepared = AppPackageService().read_package(_archive(_FOLDER_DSL, format_version=format_version))
        assert prepared is not None
        with prepared:
            assert prepared.dsl == _FOLDER_DSL
            assert prepared.workflow_tools == []

    @staticmethod
    @pytest.mark.parametrize("overrides", [{"format": "unknown"}, {"format_version": 3}, {"apps": []}])
    def test_rejects_unsupported_manifests(overrides: dict[str, object]) -> None:
        with pytest.raises(InvalidRosterAgentPackageError, match="manifest"):
            AppPackageService().read_package(_archive("kind: app\napp: {mode: workflow}\n", **overrides))

    @staticmethod
    @pytest.mark.parametrize(
        "dsl",
        [
            "[]",
            "kind: app\napp: {mode: agent}",
            "kind: app\napp: {mode: unknown}",
            "kind: app\napp: {mode: workflow, mode: chat}",
            "kind: app\napp: {mode: workflow}\nsite: not-a-map",
        ],
    )
    def test_rejects_invalid_or_agent_dsl_in_ordinary_container(dsl: str) -> None:
        with pytest.raises(InvalidRosterAgentPackageError):
            AppPackageService().read_package(_archive(dsl))

    @staticmethod
    def test_rejects_checksum_mismatch() -> None:
        dsl = "kind: app\napp: {mode: workflow}\n"
        source = _archive(dsl, apps=[{"path": "app.yaml", "size": len(dsl), "sha256": "0" * 64}])
        with pytest.raises(InvalidRosterAgentPackageError, match="integrity"):
            AppPackageService().read_package(source)

    @staticmethod
    @pytest.mark.parametrize("path", ["extra.txt", "../escape", "APP.YAML"])
    def test_rejects_unlisted_unsafe_and_duplicate_members(path: str) -> None:
        source = _archive("kind: app\napp: {mode: workflow}\n")
        with zipfile.ZipFile(source, "a") as archive:
            archive.writestr(path, "unexpected")
        source.seek(0)
        with pytest.raises(InvalidRosterAgentPackageError):
            AppPackageService().read_package(source)

    @staticmethod
    def test_rejects_oversized_container(config_overrides: Callable[..., None]) -> None:
        source = _archive("kind: app\napp: {mode: workflow}\n")
        config_overrides(AGENT_PACKAGE_MAX_BYTES=10)
        with pytest.raises(RosterAgentPackageTooLargeError):
            AppPackageService().read_package(source)

    @staticmethod
    @pytest.mark.parametrize("size", [6 * 1024 * 1024, DSL_MAX_SIZE])
    def test_package_round_trip_accepts_large_dsl_within_legacy_limit(size: int) -> None:
        dsl = _dsl_with_size(size)
        service = AppPackageService()
        with service.export(dsl=dsl, name="Large Workflow", workflow_tools=[]) as package:
            prepared = service.read_package(package.archive)
            assert prepared is not None
            with prepared:
                assert prepared.dsl == dsl

    @staticmethod
    def test_export_rejects_dsl_exceeding_legacy_byte_limit() -> None:
        dsl = _dsl_with_size(DSL_MAX_SIZE + 1)
        with pytest.raises(RosterAgentPackageTooLargeError):
            AppPackageService().export(dsl=dsl, name="Large Workflow", workflow_tools=[])

    @staticmethod
    def test_import_rejects_compressed_dsl_exceeding_legacy_byte_limit() -> None:
        dsl = _dsl_with_size(DSL_MAX_SIZE + 1)
        source = _archive(dsl)
        with pytest.raises(RosterAgentPackageTooLargeError):
            AppPackageService().read_package(source)

    @staticmethod
    @pytest.mark.parametrize(
        ("binding", "agent_job"),
        [
            pytest.param({"binding_type": "roster_agent"}, None, id="agent-id-missing"),
            pytest.param({"binding_type": "roster_agent", "agent_id": ""}, None, id="agent-id-empty"),
            pytest.param(
                {"binding_type": "roster_agent", "agent_id": "a", "package_ref": "agent_1"},
                None,
                id="package-ref-extra",
            ),
            pytest.param(
                {"binding_type": "roster_agent", "agent_id": "a"},
                {"declared_outputs": "not-a-list"},
                id="invalid-agent-job",
            ),
        ],
    )
    def test_roster_only_package_rejects_bad_references_when_accepted(
        binding: dict[str, object], agent_job: dict[str, object] | None
    ) -> None:
        with pytest.raises(InvalidRosterAgentPackageError, match="Agent reference is invalid"):
            AppPackageService().read_package(_roster_archive(binding, agent_job), accept_roster_references=True)

    @staticmethod
    def test_non_workflow_package_is_accepted_when_roster_references_accepted() -> None:
        dsl = yaml.safe_dump({"kind": "app", "app": {"mode": "chat", "name": "Chat"}})
        with AppPackageService().export(dsl=dsl, name="Chat", workflow_tools=[]) as package:
            prepared = AppPackageService().read_package(package.archive, accept_roster_references=True)
        assert prepared is not None
        assert prepared.agents == {}
        prepared.close()

    @staticmethod
    def test_an_unpacked_export_rebuilt_from_folder_parts_reads_back_and_nesting_is_refused() -> None:
        with _rebuild_from_folder({".DS_Store": b""}).file as archive:
            prepared = AppPackageService().read_package(archive)
            assert prepared is not None
            with prepared:
                assert prepared.dsl == _FOLDER_DSL
        with _rebuild_from_folder({"skills/a/SKILL.md": b""}).file as archive:
            with pytest.raises(InvalidRosterAgentPackageError, match="unsafe path"):
                AppPackageService().read_package(archive)


"""Packages bundle the workflows an App calls through Workflow Tools as nested App packages."""

_WORKFLOW_DSL = f"kind: app\nversion: {CURRENT_APP_DSL_VERSION}\napp:\n  mode: workflow\n"


def _nested_package(dsl: str) -> bytes:
    with AppPackageService().export(dsl=dsl, name="Summarize", workflow_tools=[]) as exported:
        return exported.archive.read()


def _workflow_tool(index: int, member: bytes, **overrides: object) -> dict[str, object]:
    return {
        "id": f"w_{index:06d}",
        "path": f"w_{index:06d}.ifpkg",
        "size": len(member),
        "sha256": hashlib.sha256(member).hexdigest(),
        "provider_id": f"33333333-3333-4333-8333-{index:012d}",
        "name": f"summarize_{index}",
        "label": "Summarize",
        "icon": {"background": "#FFEAD5", "content": "🤖"},
        "description": "Summarize a document",
        "parameters": [{"name": "document", "description": "Document", "form": "llm"}],
        "labels": ["productivity"],
        "privacy_policy": "",
        **overrides,
    }


def _bundle(
    members: list[bytes], *, root_dsl: str = _WORKFLOW_DSL, format_version: int = 2, **tool_overrides: object
) -> io.BytesIO:
    tools = [_workflow_tool(index, member, **tool_overrides) for index, member in enumerate(members, start=1)]
    source = _archive(root_dsl, format_version=format_version, workflow_tools=tools)
    with zipfile.ZipFile(source, "a") as archive:
        for tool, member in zip(tools, members, strict=True):
            archive.writestr(str(tool["path"]), member)
    source.seek(0)
    return source


class TestWorkflowToolPackageCases:
    @staticmethod
    def test_reads_bundled_workflow_tools_and_opens_each_as_an_app_package() -> None:
        member = _nested_package(_WORKFLOW_DSL)

        prepared = AppPackageService().read_package(_bundle([member]))

        assert prepared is not None
        with prepared:
            assert prepared.dsl == _WORKFLOW_DSL
            [tool] = prepared.workflow_tools
            assert (tool.provider_id, tool.name, tool.labels) == (
                "33333333-3333-4333-8333-000000000001",
                "summarize_1",
                ["productivity"],
            )
            with prepared.open_workflow_tool(tool) as nested:
                assert nested.dsl == _WORKFLOW_DSL
                assert nested.workflow_tools == []

    @staticmethod
    @pytest.mark.parametrize(
        ("format_version", "tool_overrides"),
        [
            (1, {}),
            (2, {"name": "not a tool name"}),
            (2, {"provider_id": "not-a-uuid"}),
            (2, {"path": "w_000009.ifpkg"}),
        ],
        ids=["v1-with-tools", "invalid-name", "invalid-provider-id", "path-without-its-id"],
    )
    def test_rejects_invalid_workflow_tool_manifests(format_version: int, tool_overrides: dict[str, str]) -> None:
        member = _nested_package(_WORKFLOW_DSL)
        with pytest.raises(InvalidRosterAgentPackageError, match="manifest"):
            AppPackageService().read_package(_bundle([member], format_version=format_version, **tool_overrides))

    @staticmethod
    def test_rejects_workflow_tool_checksum_mismatch() -> None:
        member = _nested_package(_WORKFLOW_DSL)
        with pytest.raises(InvalidRosterAgentPackageError, match="integrity"):
            AppPackageService().read_package(_bundle([member], sha256="0" * 64))

    @staticmethod
    @pytest.mark.parametrize(
        "nested_dsl",
        [
            f"kind: app\nversion: {CURRENT_APP_DSL_VERSION}\napp:\n  mode: advanced-chat\n",
            "kind: app\nversion: 99.0.0\napp:\n  mode: workflow\n",
        ],
        ids=["not-a-workflow", "needs-version-confirmation"],
    )
    def test_rejects_workflow_tools_that_cannot_import_with_the_package(nested_dsl: str) -> None:
        with pytest.raises(InvalidRosterAgentPackageError):
            AppPackageService().read_package(_bundle([_nested_package(nested_dsl)]))

    @staticmethod
    def test_rejects_a_root_app_that_needs_version_confirmation_with_workflow_tools() -> None:
        member = _nested_package(_WORKFLOW_DSL)
        root_dsl = "kind: app\nversion: 99.0.0\napp:\n  mode: workflow\n"
        with pytest.raises(InvalidRosterAgentPackageError, match="confirmation"):
            AppPackageService().read_package(_bundle([member], root_dsl=root_dsl))

    @staticmethod
    def test_rejects_workflow_tools_that_bundle_workflow_tools() -> None:
        nested = _bundle([_nested_package(_WORKFLOW_DSL)]).getvalue()
        with pytest.raises(InvalidRosterAgentPackageError, match="must not bundle"):
            AppPackageService().read_package(_bundle([nested]))

    @staticmethod
    def test_rejects_more_workflow_tools_than_the_limit(config_overrides: Callable[..., None]) -> None:
        member = _nested_package(_WORKFLOW_DSL)
        config_overrides(APP_PACKAGE_MAX_WORKFLOW_TOOLS=1)
        with pytest.raises(RosterAgentPackageTooLargeError, match="too many workflow tools"):
            AppPackageService().read_package(_bundle([member, member]))

    @staticmethod
    def test_rejects_workflow_tools_that_share_a_provider_id() -> None:
        member = _nested_package(_WORKFLOW_DSL)
        with pytest.raises(InvalidRosterAgentPackageError, match="manifest"):
            AppPackageService().read_package(
                _bundle([member, member], provider_id="33333333-3333-4333-8333-000000000009")
            )

    @staticmethod
    def test_rejects_a_workflow_tool_larger_than_declared() -> None:
        member = _nested_package(_WORKFLOW_DSL)
        with pytest.raises(InvalidRosterAgentPackageError, match="integrity"):
            AppPackageService().read_package(_bundle([member], size=1))

    @staticmethod
    def test_rejects_a_workflow_tool_that_is_an_agent_package() -> None:
        member = io.BytesIO()
        with zipfile.ZipFile(member, "w") as archive:
            archive.writestr("manifest.yaml", yaml.safe_dump({"format": "dify.roster-agent", "format_version": 1}))
        with pytest.raises(InvalidRosterAgentPackageError, match="must be an App package"):
            AppPackageService().read_package(_bundle([member.getvalue()]))

    @staticmethod
    def test_rejects_a_corrupted_workflow_tool_member() -> None:
        source = _bundle([_nested_package(_WORKFLOW_DSL)])
        with zipfile.ZipFile(source) as archive:
            offset = archive.getinfo("w_000001.ifpkg").header_offset
        payload = bytearray(source.getvalue())
        # A local file header is 30 bytes, then the member name and extra field, then the stored data.
        name_length = int.from_bytes(payload[offset + 26 : offset + 28], "little")
        extra_length = int.from_bytes(payload[offset + 28 : offset + 30], "little")
        payload[offset + 30 + name_length + extra_length] ^= 0xFF
        with pytest.raises(InvalidRosterAgentPackageError, match="not a valid ZIP"):
            AppPackageService().read_package(io.BytesIO(bytes(payload)))

    @staticmethod
    def test_bounds_what_all_workflow_tools_expand_to(config_overrides: Callable[..., None]) -> None:
        dsl = f"{_WORKFLOW_DSL}  description: {'a' * 60_000}\n"
        member = _nested_package(dsl)
        config_overrides(AGENT_PACKAGE_MAX_BYTES=100_000)
        with pytest.raises(RosterAgentPackageTooLargeError, match="workflow tools exceed"):
            AppPackageService().read_package(_bundle([member, member]))

    @staticmethod
    def test_the_app_and_its_workflow_tools_share_one_size_limit(config_overrides: Callable[..., None]) -> None:
        member = _nested_package(f"{_WORKFLOW_DSL}  description: {'a' * 60_000}\n")
        root_dsl = f"{_WORKFLOW_DSL}  description: {'b' * 50_000}\n"
        config_overrides(AGENT_PACKAGE_MAX_BYTES=100_000)
        with pytest.raises(RosterAgentPackageTooLargeError, match="App package and its workflow tools exceed"):
            AppPackageService().read_package(_bundle([member], root_dsl=root_dsl))


"""Packaged image icons travel with Apps and receive destination-owned file ids."""


def _icon_archive(*, payload: bytes = b"image", digest: str | None = None, reference: str = "i_000001") -> io.BytesIO:
    dsl = yaml.safe_dump({"kind": "app", "app": {"mode": "chat", "icon_type": "image", "icon": reference}})
    with AppPackageService().export(
        dsl=dsl.replace(reference, "legacy-id"), name="Example", workflow_tools=[]
    ) as exported:
        with zipfile.ZipFile(exported.archive) as package:
            manifest = yaml.safe_load(package.read("manifest.yaml"))
    app_bytes = dsl.encode()
    manifest["apps"][0].update(size=len(app_bytes), sha256=hashlib.sha256(app_bytes).hexdigest())
    manifest["icons"] = [
        {
            "id": "i_000001",
            "path": "i_000001.png",
            "size": len(payload),
            "sha256": digest or hashlib.sha256(payload).hexdigest(),
        }
    ]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as package:
        package.writestr("manifest.yaml", yaml.safe_dump(manifest))
        package.writestr("app.yaml", app_bytes)
        package.writestr("i_000001.png", payload)
    output.seek(0)
    return output


class TestPackageIconsCases:
    @staticmethod
    def test_app_icon_export_deduplicates_uploads_and_restores_references(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        source_id = str(uuid4())
        payload = b"image payload"
        backend = _MemoryStorage()
        backend.files["source/icon.png"] = payload
        source = make_upload_file(
            file_id=source_id,
            tenant_id="source-tenant",
            key="source/icon.png",
            name="icon.png",
            size=len(payload),
            extension="png",
            mime_type="image/png",
        )
        sqlite_session.add(source)
        sqlite_session.commit()
        exporter = AgentPackageResourceExporter(storage_backend=backend)
        monkeypatch.setattr("services.app_package_service.storage", backend)
        metadata = {"mode": "chat", "icon_type": "image", "icon": source_id}
        duplicate = dict(metadata)
        upload_files = read_package_upload_files(sqlite_session, tenant_id="source-tenant", file_ids=[source_id])
        exporter.collect_icon(metadata=metadata, upload_files=upload_files)
        exporter.collect_icon(metadata=duplicate, upload_files=upload_files)
        assert metadata["icon"] == duplicate["icon"] == "i_000001"
        dsl = yaml.safe_dump({"kind": "app", "app": metadata})
        with AppPackageService().export(dsl=dsl, name="Example", resources=exporter, workflow_tools=[]) as exported:
            with zipfile.ZipFile(exported.archive) as package:
                assert package.read("i_000001.png") == payload
            exported.archive.seek(0)
            prepared = AppPackageService().read_package(exported.archive)
            assert prepared is not None
            with prepared:
                assert len(prepared.icons) == 1
                data = yaml.safe_load(prepared.dsl)
                prepared.materialize_icons(data=data, tenant_id="destination", account_id="account", records=None)
                destination_id = data["app"]["icon"]
                assert destination_id != source_id
                restored = sqlite_session.get(UploadFile, destination_id)
                assert restored is not None
                assert restored.tenant_id == "destination"
                assert restored.created_by == "account"
                assert restored.mime_type == "image/png"
                assert restored.size == len(payload)
                assert backend.files[restored.key] == payload
                assert sqlite_session.scalars(
                    select(UploadFile).where(UploadFile.tenant_id == "destination")
                ).all() == [restored]
                assert source.tenant_id == "source-tenant"
                assert backend.files[source.key] == payload

    @staticmethod
    def test_app_package_restores_independent_site_image_icon(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        app_icon_id, site_icon_id = str(uuid4()), str(uuid4())
        backend = _MemoryStorage()
        for file_id in (app_icon_id, site_icon_id):
            key = f"source/{file_id}.png"
            payload = file_id.encode()
            backend.files[key] = payload
            sqlite_session.add(
                make_upload_file(
                    file_id=file_id,
                    tenant_id="source",
                    key=key,
                    name="icon.png",
                    size=len(payload),
                    extension="png",
                    mime_type="image/png",
                )
            )
        sqlite_session.commit()
        exporter = AgentPackageResourceExporter(storage_backend=backend)
        app = {"mode": "chat", "icon_type": "image", "icon": app_icon_id}
        site = {"title": "Site", "icon_type": "image", "icon": site_icon_id}
        upload_files = read_package_upload_files(
            sqlite_session, tenant_id="source", file_ids=[app_icon_id, site_icon_id]
        )
        exporter.collect_icon(metadata=app, upload_files=upload_files)
        exporter.collect_icon(metadata=site, upload_files=upload_files)
        with AppPackageService().export(
            dsl=yaml.safe_dump({"kind": "app", "app": app, "site": site}),
            name="App",
            resources=exporter,
            workflow_tools=[],
        ) as exported:
            prepared = AppPackageService().read_package(exported.archive)
            assert prepared is not None
            with prepared:
                assert len(prepared.icons) == 2
                monkeypatch.setattr("services.app_package_service.storage", backend)
                data = yaml.safe_load(prepared.dsl)
                prepared.materialize_icons(data=data, tenant_id="destination", account_id="account", records=None)
                app_upload = sqlite_session.get_one(UploadFile, data["app"]["icon"])
                site_upload = sqlite_session.get_one(UploadFile, data["site"]["icon"])
                assert app_upload.id != site_upload.id
                assert app_upload.tenant_id == site_upload.tenant_id == "destination"
                assert backend.files[app_upload.key] == app_icon_id.encode()
                assert backend.files[site_upload.key] == site_icon_id.encode()

    @staticmethod
    def test_icon_export_rejects_unavailable_tenant_upload(sqlite_session: Session) -> None:
        foreign_id = str(uuid4())
        sqlite_session.add(
            make_upload_file(
                file_id=foreign_id,
                tenant_id="foreign",
                key="foreign/icon.png",
                name="icon.png",
                extension="png",
                mime_type="image/png",
            )
        )
        sqlite_session.flush()
        exporter = AgentPackageResourceExporter(storage_backend=_MemoryStorage())
        upload_files = read_package_upload_files(sqlite_session, tenant_id="tenant", file_ids=[foreign_id])
        with pytest.raises(RosterAgentPackageExportFailedError, match="unavailable"):
            exporter.collect_icon(
                metadata={"icon_type": "image", "icon": foreign_id},
                upload_files=upload_files,
            )

    @staticmethod
    def test_icon_checksum_is_required() -> None:
        with pytest.raises(InvalidRosterAgentPackageError, match="integrity"):
            AppPackageService().read_package(_icon_archive(digest="0" * 64))

    @staticmethod
    @pytest.mark.parametrize("reference", ["i_000002", "unrelated-upload"])
    def test_icon_must_resolve_to_metadata(reference: str) -> None:
        with pytest.raises(InvalidRosterAgentPackageError, match="references"):
            AppPackageService().read_package(_icon_archive(reference=reference))

    @staticmethod
    def test_icon_image_limit_is_enforced(config_overrides: Callable[..., None]) -> None:
        config_overrides(UPLOAD_IMAGE_FILE_SIZE_LIMIT=0)
        with pytest.raises(RosterAgentPackageTooLargeError, match="image size"):
            AppPackageService().read_package(_icon_archive())

    @staticmethod
    def test_roster_export_embeds_agent_icon(sqlite_session_factory: sessionmaker[Session]) -> None:
        from models.agent_config_entities import AgentSoulConfig
        from models.model import App, AppMode
        from services.agent.dsl_entities import AgentPackage, AgentPackageMetadata, make_agent_app_dsl
        from services.agent.roster_package import RosterAgentPackageExporter
        from services.agent.roster_package_reader import RosterAgentPackageReader
        from services.entities.site_dsl import SiteDsl

        backend = _MemoryStorage()
        backend.files["icon.png"] = b"icon"
        resources = AgentPackageResourceExporter(storage_backend=backend)
        resources.sources["agent_1"] = (list[_SkillSource](), list[_FileSource]())
        metadata = {"name": "Agent", "icon_type": "image", "icon": "source-id"}
        upload_files = {"source-id": PackageUploadFile(storage_key="icon.png", extension="png", mime_type="image/png")}
        resources.collect_icon(metadata=metadata, upload_files=upload_files)
        app = make_agent_app_dsl(
            make_app_dsl(App(name="Agent", mode=AppMode.AGENT)),
            package_ref="agent_1",
            packages={
                "agent_1": AgentPackage(metadata=AgentPackageMetadata.model_validate(metadata), soul=AgentSoulConfig())
            },
            dependencies=[],
        )
        app.site = SiteDsl(title="Agent Site", icon_type="image", icon="i_000001")
        with RosterAgentPackageExporter(
            workspace_skills=build_workspace_skill_reader(database_client=sqlite_session_factory),
            store=SQLAlchemyAgentRosterRepository(session_factory=sqlite_session_factory),
            storage_backend=backend,
        )._build_archive(app=app, resources=resources) as exported:
            with RosterAgentPackageReader().read(exported.archive) as prepared:
                assert prepared.apps["app.yaml"].package.metadata.icon == "i_000001"
                assert prepared.apps["app.yaml"].site is not None
                assert prepared.apps["app.yaml"].site.icon == "i_000001"
                assert prepared.manifest.icons[0].path == "i_000001.png"
                assert RosterAgentPackageReader().read_member_bytes(prepared, "i_000001.png", max_bytes=4) == b"icon"


_SECRET_VARIABLE_ID = "33333333-3333-4333-8333-333333333333"
_SCHEDULE = {"mode": "cron", "cron_expression": "30 6 * * 1", "timezone": "Asia/Shanghai"}


def _draft(session: Session, app_id: str) -> Workflow:
    session.expire_all()
    draft = session.scalar(
        select(Workflow).where(Workflow.app_id == app_id, Workflow.version == Workflow.VERSION_DRAFT)
    )
    assert draft is not None
    return draft


def _soul(session: Session, app_id: str, node_id: str = "node-1") -> AgentSoulConfig:
    snapshot = session.get(AgentConfigSnapshot, _bindings_by_node(session, app_id)[node_id].current_snapshot_id)
    assert snapshot is not None
    return AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)


def _node(session: Session, app_id: str, node_id: str) -> dict[str, object]:
    return next(node["data"] for node in _draft(session, app_id).graph_dict["nodes"] if node["id"] == node_id)


def _connect_everything(session: Session, app_id: str) -> None:
    """What a person connects on the canvas after an import: accounts, a model key, secrets and a schedule."""
    snapshot = session.get(AgentConfigSnapshot, _bindings_by_node(session, app_id)["node-1"].current_snapshot_id)
    assert snapshot is not None
    soul = snapshot.config_snapshot_dict
    soul["model"] = {
        "plugin_id": "langgenius/openai/openai",
        "model_provider": "openai",
        "model": "gpt-4o",
        "credential_ref": {"type": "provider", "id": "key-1"},
    }
    soul["tools"] = {
        "dify_tools": [
            {
                "provider_type": "builtin",
                "provider_id": "slack",
                "provider": "slack",
                "tool_name": "post",
                "credential_type": "oauth2",
                "credential_ref": {"type": "tool", "id": "acct-1", "provider": "slack"},
            }
        ]
    }
    soul["env"] = {"secret_refs": [{"name": "API_KEY", "id": "sec-1"}]}
    snapshot.config_snapshot = AgentSoulConfig.model_validate(soul)
    snapshot.home_snapshot_id = "home-1"
    session.flush()
    draft = _draft(session, app_id)
    graph = draft.graph_dict
    graph["nodes"].extend(
        [
            {"id": "start", "data": {"type": "trigger-schedule", "title": "Every Monday", "config": _SCHEDULE}},
            {
                "id": "post",
                "data": {
                    "type": "tool",
                    "title": "Post",
                    "provider_type": "builtin",
                    "provider_id": "slack",
                    "provider_name": "slack",
                    "tool_name": "post",
                    "tool_configurations": {},
                    "tool_parameters": {},
                    "credential_id": "node-acct",
                },
            },
            {
                "id": "call",
                "data": {
                    "type": "http-request",
                    "title": "Call",
                    "method": "get",
                    "url": "https://api.example.com/v1",
                    "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": "typed-key"}},
                },
            },
        ]
    )
    draft.graph = json.dumps({**graph, "viewport": {"x": 12.0, "y": 34.0, "zoom": 0.5}})
    draft.environment_variables = [SecretVariable(id=_SECRET_VARIABLE_ID, name="TOKEN", value="s3cr3t-value")]
    session.commit()


@dataclass(frozen=True)
class _BindingFacts:
    binding_id: str
    agent_id: str | None
    snapshot_id: str | None
    job: dict[str, object]


def _binding_facts(session: Session, app_id: str) -> dict[str, _BindingFacts]:
    return {
        node: _BindingFacts(row.id, row.agent_id, row.current_snapshot_id, dict(row.node_job_config_dict))
        for node, row in _bindings_by_node(session, app_id).items()
    }


def _connections(session: Session, app_id: str) -> dict[str, object]:
    soul = _soul(session, app_id)
    tool = soul.tools.dify_tools[0]
    return {
        "tool account": (tool.credential_type, tool.credential_ref.id if tool.credential_ref else None),
        "model key": soul.model.credential_ref.id if soul.model and soul.model.credential_ref else None,
        "agent secret": soul.env.secret_refs[0].id,
        "node account": _node(session, app_id, "post").get("credential_id"),
        "HTTP sign-in": _node(session, app_id, "call")["authorization"],
        "schedule": _node(session, app_id, "start")["config"],
        "canvas view": _draft(session, app_id).graph_dict.get("viewport"),
        "secret variable": _draft(session, app_id).environment_variables[0].value,
    }


def _export_folder(session: Session, storage: _MemoryStorage, app_id: str) -> dict[str, bytes]:
    app = session.get(App, app_id)
    assert app is not None
    with AppPackageService().export_app(
        workspace_skills=_workspace_skills(session, storage),
        may_bundle=_bundle_any_app,
        app_model=app,
        preserve_agent_bindings=True,
        for_editing=True,
    ) as exported:
        return folder_of_package(exported.archive.read())


def _save_in_place(
    session: Session, folder: Mapping[str, bytes], app_id: str, *, kept_token: str | None = None
) -> Import:
    """Save ``folder`` over the draft ``kept_token`` names, or over the one saved now."""
    prepared = AppPackageService().read_package(
        io.BytesIO(package_of_folder(with_complete_jobs(folder)).package), accept_roster_references=True
    )
    assert prepared is not None
    with prepared:
        result = AppDslService(session).import_app(
            account=_account("tenant-1"),
            import_mode="yaml-content",
            yaml_content=prepared.dsl,
            app_id=app_id,
            package=prepared,
            preserve_agent_bindings=True,
            kept_token=kept_token or kept_values_token(session, _draft(session, app_id)),
        )
    if result.status == ImportStatus.FAILED:
        session.rollback()
    else:
        session.commit()
    return result


def _edited(folder: Mapping[str, bytes], edit: Callable[[dict[str, object]], None]) -> dict[str, bytes]:
    app = yaml.safe_load(folder[APP_FILE])
    edit(app)
    return {**folder, APP_FILE: yaml.safe_dump(app).encode()}


def _set_prompt(text: str) -> Callable[[dict[str, object]], None]:
    def edit(app: dict[str, object]) -> None:
        agents = app["agent_packages"]
        assert isinstance(agents, dict)
        agents["inline-1"]["soul"]["prompt"]["system_prompt"] = text

    return edit


def _encrypt(tenant_id: str, token: str) -> str:
    del tenant_id
    return f"enc:{token}"


def _decrypt(tenant_id: str, token: str) -> str:
    del tenant_id
    return token.removeprefix("enc:")


class TestInPlaceUpdateCases:
    @staticmethod
    @pytest.fixture
    def app_id(sqlite_session: Session, storage: _MemoryStorage, monkeypatch: pytest.MonkeyPatch) -> str:
        """A workflow with a roster link, two private Agents and everything connected, as a person left it."""
        monkeypatch.setattr("core.helper.encrypter.encrypt_token", _encrypt)
        monkeypatch.setattr("core.helper.encrypter.decrypt_token", _decrypt)
        original = _import(
            sqlite_session,
            _roster_export(sqlite_session, storage),
            account=_account("tenant-1"),
            preserve_agent_bindings=True,
        )
        assert original.status == ImportStatus.COMPLETED, original.error
        assert original.app_id is not None
        _connect_everything(sqlite_session, original.app_id)
        storage.saved.clear()
        return original.app_id

    @staticmethod
    @pytest.fixture
    def retired(monkeypatch: pytest.MonkeyPatch) -> list[set[str]]:
        calls: list[set[str]] = []
        monkeypatch.setattr(
            "services.app_dsl_service.retire_unowned_workflow_agents",
            lambda **kwargs: calls.append(set(kwargs["agent_ids"])),
        )
        return calls

    @staticmethod
    def test_the_folder_holds_no_private_value(sqlite_session: Session, storage: _MemoryStorage, app_id: str) -> None:
        text = b"".join(_export_folder(sqlite_session, storage, app_id).values())

        assert [
            secret
            for secret in (b"acct-1", b"key-1", b"sec-1", b"node-acct", b"s3cr3t", b"typed-key")
            if secret in text
        ] == []

    @staticmethod
    def test_an_edit_keeps_accounts_secrets_schedules_and_each_agents_identity(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, retired: list[set[str]]
    ) -> None:
        before = _connections(sqlite_session, app_id)
        was = _binding_facts(sqlite_session, app_id)
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        assert _connections(sqlite_session, app_id) == before
        assert _soul(sqlite_session, app_id).prompt.system_prompt == "Answer in French."
        now = _binding_facts(sqlite_session, app_id)
        assert now["node-2"] == was["node-2"]
        # Chat history belongs to the binding, so a roster link keeps its own.
        assert now["node-3"].binding_id == was["node-3"].binding_id
        assert (now["node-3"].agent_id, now["node-3"].snapshot_id, now["node-3"].job) == (
            was["node-3"].agent_id,
            was["node-3"].snapshot_id,
            was["node-3"].job,
        )
        same_agent = (now["node-1"].binding_id, now["node-1"].agent_id, now["node-1"].job)
        assert same_agent == (was["node-1"].binding_id, was["node-1"].agent_id, was["node-1"].job)
        version = sqlite_session.get(AgentConfigSnapshot, now["node-1"].snapshot_id)
        assert version is not None
        assert (version.version, version.home_snapshot_id) == (2, "home-1")
        assert retired == [set()]
        assert not [warning.code for warning in result.warnings if warning.code.startswith("agent_")]

    @staticmethod
    def test_a_step_is_linked_to_a_standalone_agent_and_another_is_left_without_one(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, retired: list[set[str]]
    ) -> None:
        own_agent = _binding_facts(sqlite_session, app_id)["node-1"].agent_id

        def edit(app: dict[str, object]) -> None:
            _node_data(app, "node-1")["agent_binding"] = {"binding_type": "roster_agent", "agent_id": "roster-agent-1"}
            packages = app["agent_packages"]
            assert isinstance(packages, dict)
            del packages["inline-1"]
            for key in ("agent_binding", "agent_job"):
                del _node_data(app, "node-3")[key]

        folder = _edited(_export_folder(sqlite_session, storage, app_id), edit)
        folder = {path: data for path, data in folder.items() if not path.startswith("agents/inline-1/")}
        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        rows = _bindings_by_node(sqlite_session, app_id)
        linked = rows["node-1"]
        assert (linked.binding_type, linked.agent_id) == (WorkflowAgentBindingType.ROSTER_AGENT, "roster-agent-1")
        assert "node-3" not in rows
        assert retired == [{own_agent}]
        # The canvas gives a new Agent step this binding until a person chooses its Agent.
        draft = _draft(sqlite_session, app_id)
        graph = draft.graph_dict
        [step] = [node for node in graph["nodes"] if node["id"] == "node-3"]
        step["data"]["agent_binding"] = {"binding_type": "inline_agent"}
        draft.graph = json.dumps(graph)
        sqlite_session.commit()
        again = _export_folder(sqlite_session, storage, app_id)
        assert "agent_binding" not in _node_data(yaml.safe_load(again[APP_FILE]), "node-3")
        assert _save_in_place(sqlite_session, again, app_id).status == ImportStatus.COMPLETED
        assert _node(sqlite_session, app_id, "node-3")["agent_binding"] == {"binding_type": "inline_agent"}

    @staticmethod
    def test_a_new_agent_of_a_step_gets_nothing_hidden_from_the_standalone_agent_it_replaces(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, retired: list[set[str]]
    ) -> None:
        shared = sqlite_session.get_one(AgentConfigSnapshot, "roster-snapshot-1")
        own_soul = _soul(sqlite_session, app_id)
        assert own_soul.env.secret_refs[0].id
        shared.config_snapshot = own_soul
        sqlite_session.commit()

        def edit(app: dict[str, object]) -> None:
            packages = app["agent_packages"]
            assert isinstance(packages, dict)
            own = packages["inline-1"]
            shown = ("prompt", "env", "tools", "model")
            soul = {key: copy.deepcopy(value) for key, value in own["soul"].items() if key in shown}
            packages["new-1"] = {"metadata": {"name": "New"}, "soul": soul}
            _node_data(app, "node-3")["agent_binding"] = {"binding_type": "inline_agent", "package_ref": "new-1"}

        result = _save_in_place(sqlite_session, _edited(_export_folder(sqlite_session, storage, app_id), edit), app_id)

        assert result.status == ImportStatus.COMPLETED_WITH_WARNINGS, (result.error, result.warnings)
        row = _bindings_by_node(sqlite_session, app_id)["node-3"]
        assert (row.binding_type, row.agent_id != "roster-agent-1") == (WorkflowAgentBindingType.INLINE_AGENT, True)
        new_soul = AgentSoulConfig.model_validate(
            sqlite_session.get_one(AgentConfigSnapshot, row.current_snapshot_id).config_snapshot_dict
        )
        text = new_soul.model_dump_json()
        assert [secret for secret in ("acct-1", "key-1", "sec-1") if secret in text] == []
        assert retired == [set()]

    @staticmethod
    def test_the_only_agent_step_loses_its_agent_when_none_is_chosen(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, retired: list[set[str]]
    ) -> None:
        def only_the_link(app: dict[str, object]) -> None:
            app["agent_packages"] = dict[str, object]()
            for node_id in ("node-1", "node-2"):
                _node_data(app, node_id).pop("agent_binding", None)
                _node_data(app, node_id).pop("agent_job", None)

        def no_agent(app: dict[str, object]) -> None:
            for key in ("agent_binding", "agent_job"):
                del _node_data(app, "node-3")[key]

        folder = _edited(_export_folder(sqlite_session, storage, app_id), only_the_link)
        folder = {path: data for path, data in folder.items() if not path.startswith("agents/")}
        assert _save_in_place(sqlite_session, folder, app_id).status == ImportStatus.COMPLETED
        assert set(_bindings_by_node(sqlite_session, app_id)) == {"node-3"}
        assert retired[0]

        folder = _edited(_export_folder(sqlite_session, storage, app_id), no_agent)
        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        assert _bindings_by_node(sqlite_session, app_id) == {}

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_a_link_with_a_canvas_placeholder_over_it_is_dropped(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        draft = _draft(sqlite_session, app_id)
        graph = draft.graph_dict
        [step] = [node for node in graph["nodes"] if node["id"] == "node-3"]
        step["data"]["agent_binding"] = {"binding_type": "inline_agent"}
        draft.graph = json.dumps(graph)
        sqlite_session.commit()

        folder = _export_folder(sqlite_session, storage, app_id)
        assert _save_in_place(sqlite_session, folder, app_id).status == ImportStatus.COMPLETED

        assert "node-3" not in _bindings_by_node(sqlite_session, app_id)

    @staticmethod
    @pytest.mark.parametrize(
        ("job", "problem"),
        [
            ({"metadata": {"agent_soul": {}}}, "cannot override locked"),
            (
                {"declared_outputs": [{"name": "score", "type": "number"}, {"name": "score", "type": "number"}]},
                "duplicate output name score",
            ),
            ({"human_contacts": [{}]}, "invalid human contact ref"),
            ({"previous_node_output_refs": [{"selector": ["search"]}]}, "incomplete previous node output ref"),
        ],
    )
    def test_a_job_the_save_would_refuse_is_refused_by_the_check(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, job: dict[str, object], problem: str
    ) -> None:
        def edit(app: dict[str, object]) -> None:
            _node_data(app, "node-3")["agent_job"] = job

        folder = _edited(_export_folder(sqlite_session, storage, app_id), edit)

        with pytest.raises(InvalidRosterAgentPackageError, match=problem):
            AppPackageService().read_package(
                io.BytesIO(package_of_folder(folder).package), accept_roster_references=True
            )

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_a_shared_skill_renamed_since_it_was_published_stays_with_its_agent(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        binding = _bindings_by_node(sqlite_session, app_id)["node-1"]
        skill = sqlite_session.scalars(select(Skill).where(Skill.name == "workspace")).one()
        version = sqlite_session.get_one(SkillVersion, skill.latest_published_version_id)
        version.manifest = version.manifest.model_copy(update={"name": "tone"})
        archive = _tool_file(sqlite_session, storage, "tools/tone.zip", _skill("tone", "Tone"))
        sqlite_session.flush()
        version.archive_tool_file_id = archive.id
        sqlite_session.add(
            AgentSkillBindingSnapshot(
                tenant_id="tenant-1",
                agent_id=binding.agent_id,
                config_snapshot_id=binding.current_snapshot_id,
                skill_id=skill.id,
                priority=0,
                created_by="account-1",
            )
        )
        sqlite_session.commit()
        folder = _export_folder(sqlite_session, storage, app_id)
        assert "agents/inline-1/workspace_skills/tone/SKILL.md" in folder
        skill.name = "renamed"
        binding_before = binding.current_snapshot_id
        sqlite_session.commit()

        result = _save_in_place(sqlite_session, _edited(folder, _set_prompt("Answer in French.")), app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        saved = _bindings_by_node(sqlite_session, app_id)["node-1"].current_snapshot_id
        now = select(AgentSkillBindingSnapshot.skill_id).where(AgentSkillBindingSnapshot.config_snapshot_id == saved)
        assert saved != binding_before
        assert sqlite_session.scalars(now).all() == [skill.id]

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_a_renamed_shared_skill_stays_when_another_one_is_removed(sqlite_session: Session, app_id: str) -> None:
        binding = _bindings_by_node(sqlite_session, app_id)["node-1"]
        kept = sqlite_session.scalars(select(Skill).where(Skill.name == "workspace")).one()
        published = sqlite_session.get_one(SkillVersion, kept.latest_published_version_id)
        published.manifest = published.manifest.model_copy(update={"name": "tone"})
        current = sqlite_session.get_one(AgentConfigSnapshot, binding.current_snapshot_id)
        agent = sqlite_session.get_one(Agent, binding.agent_id)
        sqlite_session.add(
            AgentSkillBindingSnapshot(
                tenant_id="tenant-1",
                agent_id=agent.id,
                config_snapshot_id=current.id,
                skill_id=kept.id,
                priority=0,
                created_by="account-1",
            )
        )
        sqlite_session.flush()
        shown = exported_shared_skills(sqlite_session, agent=agent, snapshot=current)
        assert shown == {"tone": kept.id}
        kept.name = "renamed"
        sqlite_session.flush()

        missing = restore_package_workspace_skill_bindings(
            sqlite_session,
            tenant_id="tenant-1",
            agent_id=agent.id,
            snapshot_id="next-version",
            workspace_skills=[AgentPackageWorkspaceSkill(name=name, priority=1) for name in shown],
            account_id="account-1",
            kept=shown,
        )
        sqlite_session.flush()

        now = select(AgentSkillBindingSnapshot.skill_id).where(
            AgentSkillBindingSnapshot.config_snapshot_id == "next-version"
        )
        assert (missing, sqlite_session.scalars(now).all()) == ((), [kept.id])

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_an_unchanged_folder_stores_nothing_and_makes_no_version(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        was = {node: row.current_snapshot_id for node, row in _bindings_by_node(sqlite_session, app_id).items()}

        result = _save_in_place(sqlite_session, _export_folder(sqlite_session, storage, app_id), app_id)

        assert result.status == ImportStatus.COMPLETED, result.error
        assert storage.saved == []
        assert {node: row.current_snapshot_id for node, row in _bindings_by_node(sqlite_session, app_id).items()} == was

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_a_changed_skill_is_the_only_resource_stored_again(
        sqlite_session: Session,
        storage: _MemoryStorage,
        app_id: str,
        monkeypatch: pytest.MonkeyPatch,
        config_overrides: Callable[..., None],
    ) -> None:
        old = _soul(sqlite_session, app_id)
        folder = _export_folder(sqlite_session, storage, app_id)
        path = "agents/inline-1/skills/research/scripts/run.py"
        folder[path] = b"print('changed')\n"
        token = kept_values_token(sqlite_session, _draft(sqlite_session, app_id))
        sqlite_session.commit()
        synced: list[object] = []
        config_overrides(RBAC_ENABLED=True)
        monkeypatch.setattr(RBACService.CheckAccess, "check", lambda *_args, **_kwargs: True)

        def listen(app: App, **_kwargs: object) -> None:
            synced.append(app.id)

        with app_draft_workflow_was_synced.connected_to(listen):
            result = _save_in_place(sqlite_session, folder, app_id, kept_token=token)

        assert result.status == ImportStatus.COMPLETED, result.error
        assert synced == [app_id]
        assert len(storage.saved) == 1
        new = _soul(sqlite_session, app_id)
        old_ids, new_ids = (
            {ref.name: ref.file_id for ref in [*soul.config_skills, *soul.config_files]} for soul in (old, new)
        )
        assert [name for name in old_ids if old_ids[name] != new_ids[name]] == ["research"]

    @staticmethod
    def test_an_agents_approval_and_unknown_settings_are_hidden_and_stay(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        tool = {"id": "cli-1", "name": "search", "command": "rg", "approved": True, "added_later": "tool-extra"}
        binding = _bindings_by_node(sqlite_session, app_id)["node-1"]
        snapshot = sqlite_session.get_one(AgentConfigSnapshot, binding.current_snapshot_id)
        soul = snapshot.config_snapshot_dict
        soul["tools"] = {**soul["tools"], "cli_tools": [tool]}
        soul["app_features"] = {"opening_statement": "Hi", "added_later": "feature-extra"}
        snapshot.config_snapshot = AgentSoulConfig.model_validate(soul)
        sqlite_session.commit()
        exported = _export_folder(sqlite_session, storage, app_id)
        assert [hidden for hidden in (b"approved", b"added_later") if hidden in exported[APP_FILE]] == []

        result = _save_in_place(sqlite_session, _edited(exported, _set_prompt("Answer in French.")), app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        saved = _soul(sqlite_session, app_id).model_dump(mode="json")
        assert saved["prompt"]["system_prompt"] == "Answer in French."
        [kept] = saved["tools"]["cli_tools"]
        assert {name: kept[name] for name in tool} == tool
        assert saved["app_features"]["added_later"] == "feature-extra"

    @staticmethod
    def test_a_typed_key_is_not_sent_to_another_address(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        def call_elsewhere(app: dict[str, object]) -> None:
            workflow = app["workflow"]
            assert isinstance(workflow, dict)
            [call] = [node["data"] for node in workflow["graph"]["nodes"] if node["id"] == "call"]
            call["url"] = "https://elsewhere.example.com/v1"

        folder = _edited(_export_folder(sqlite_session, storage, app_id), call_elsewhere)

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        assert _node(sqlite_session, app_id, "call")["authorization"] == {
            "type": "api-key",
            "config": {"type": "bearer", "api_key": ""},
        }

    @staticmethod
    def test_a_typed_key_is_not_sent_where_a_changed_variable_points(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        draft = _draft(sqlite_session, app_id)
        graph = draft.graph_dict
        [call] = [node["data"] for node in graph["nodes"] if node["id"] == "call"]
        call["url"] = "{{#env.HOST#}}/v1"
        draft.graph = json.dumps(graph)
        draft.environment_variables = [
            *draft.environment_variables,
            StringVariable(id=str(uuid4()), name="HOST", value="https://api.example.com"),
        ]
        sqlite_session.commit()

        def point_elsewhere(app: dict[str, object]) -> None:
            workflow = app["workflow"]
            assert isinstance(workflow, dict)
            [host] = [item for item in workflow["environment_variables"] if item["name"] == "HOST"]
            host["value"] = "https://elsewhere.example.com"

        folder = _edited(_export_folder(sqlite_session, storage, app_id), point_elsewhere)

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, (result.error, result.warnings)
        assert _node(sqlite_session, app_id, "call")["authorization"] == {
            "type": "api-key",
            "config": {"type": "bearer", "api_key": ""},
        }

    @staticmethod
    def test_a_save_does_not_bring_back_an_older_app_name(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        exported_token = kept_values_token(sqlite_session, _draft(sqlite_session, app_id))
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))
        sqlite_session.get_one(App, app_id).name = "Renamed meanwhile"
        sqlite_session.commit()

        with pytest.raises(DraftChangedError):
            _save_in_place(sqlite_session, folder, app_id, kept_token=exported_token)
        sqlite_session.rollback()

        assert sqlite_session.get_one(App, app_id).name == "Renamed meanwhile"

    @staticmethod
    def test_a_save_over_another_draft_than_the_exported_one_is_refused_before_any_file_is_stored(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        exported_token = kept_values_token(sqlite_session, _draft(sqlite_session, app_id))
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))
        folder["agents/inline-1/skills/research/scripts/run.py"] = b"print('changed')\n"
        _draft(sqlite_session, app_id).environment_variables = [
            SecretVariable(id=_SECRET_VARIABLE_ID, name="TOKEN", value="rotated")
        ]
        sqlite_session.commit()

        with pytest.raises(DraftChangedError):
            _save_in_place(sqlite_session, folder, app_id, kept_token=exported_token)
        sqlite_session.rollback()

        assert _connections(sqlite_session, app_id)["secret variable"] == "rotated"
        assert storage.saved == []

    @staticmethod
    def test_an_app_exported_for_editing_names_the_draft_it_was_read_from(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        def exported_token(*, for_editing: bool) -> str | None:
            with AppPackageService().export_app(
                workspace_skills=_workspace_skills(sqlite_session, storage),
                may_bundle=_bundle_any_app,
                app_model=sqlite_session.get_one(App, app_id),
                preserve_agent_bindings=True,
                for_editing=for_editing,
            ) as exported:
                return exported.kept_token

        assert exported_token(for_editing=True) == kept_values_token(sqlite_session, _draft(sqlite_session, app_id))
        assert exported_token(for_editing=False) is None

    @staticmethod
    def test_a_save_landing_during_the_export_is_never_overwritten(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        read_site = App.site_with_session

        def site_after_another_save(app: App, *, session: Session) -> object:
            with Session(sqlite_session.get_bind()) as other:
                draft = _draft(other, app_id)
                graph = draft.graph_dict
                graph["nodes"][0]["data"]["desc"] = "theirs"
                draft.graph = json.dumps(graph)
                other.commit()
            # The session holds rows weakly: one nobody keeps is read again, and would then be the newer one.
            gc.collect()
            return read_site(app, session=session)

        with monkeypatch.context() as during_export:
            during_export.setattr(App, "site_with_session", site_after_another_save)
            # Its failed plugin lookup is logged, and pytest's log capture would keep the draft alive through it.
            during_export.setattr(AppDslService, "_extract_dependencies_from_workflow", lambda *_args, **_kwargs: [])
            with AppPackageService().export_app(
                workspace_skills=_workspace_skills(sqlite_session, storage),
                may_bundle=_bundle_any_app,
                app_model=sqlite_session.get_one(App, app_id),
                preserve_agent_bindings=True,
                for_editing=True,
            ) as exported:
                folder, token = folder_of_package(exported.archive.read()), exported.kept_token
        sqlite_session.expire_all()

        assert b"theirs" not in folder[APP_FILE]
        with pytest.raises(DraftChangedError):
            _save_in_place(sqlite_session, folder, app_id, kept_token=token)

    @staticmethod
    def test_a_save_refused_after_storing_files_leaves_no_blob_or_record_for_its_skill_or_icon(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from services import app_dsl_service

        app = sqlite_session.get_one(App, app_id)
        storage.files["uploads/app-icon.png"] = b"app-icon"
        icon = make_upload_file(
            tenant_id=app.tenant_id,
            key="uploads/app-icon.png",
            name="app-icon.png",
            size=len(b"app-icon"),
            extension="png",
            mime_type="image/png",
        )
        sqlite_session.add(icon)
        app.icon_type, app.icon = IconType.IMAGE, icon.id
        sqlite_session.commit()
        read = app_dsl_service.read_saved_app

        def read_then_change_secret(session: Session, app: App) -> object:
            saved = read(session, app)
            with Session(sqlite_session.get_bind()) as other:
                draft = _draft(other, app_id)
                draft.environment_variables = [SecretVariable(id=_SECRET_VARIABLE_ID, name="TOKEN", value="rotated")]
                other.commit()
            return saved

        monkeypatch.setattr(app_dsl_service, "read_saved_app", read_then_change_secret)
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))
        folder["agents/inline-1/skills/research/scripts/run.py"] = b"print('changed')\n"

        with pytest.raises(DraftChangedError):
            _save_in_place(sqlite_session, folder, app_id)
        sqlite_session.rollback()

        assert _connections(sqlite_session, app_id)["secret variable"] == "rotated"
        assert len(storage.saved) == 2
        assert [key for key in storage.saved if key in storage.files] == []
        assert sqlite_session.scalars(select(ToolFile.id).where(ToolFile.file_key.in_(storage.saved))).all() == []
        assert sqlite_session.scalars(select(UploadFile.id).where(UploadFile.key.in_(storage.saved))).all() == []

    @staticmethod
    def test_an_unfinished_app_saves_and_exports_as_it_is(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        connected = _connections(sqlite_session, app_id)
        unfinished = [
            {"id": "llm", "data": {"type": "llm", "title": "No model yet"}},
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "Reads a missing step",
                    "outputs": [{"variable": "answer", "value_selector": ["gone", "text"]}],
                },
            },
        ]
        to_a_missing_step = {"id": "llm-gone", "source": "llm", "target": "gone"}

        def leave_unfinished(app: dict[str, object]) -> None:
            workflow = app["workflow"]
            assert isinstance(workflow, dict)
            workflow["graph"]["nodes"].extend(unfinished)
            workflow["graph"].setdefault("edges", []).append(to_a_missing_step)

        folder = _edited(_export_folder(sqlite_session, storage, app_id), leave_unfinished)

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED, result.error
        assert _connections(sqlite_session, app_id) == connected
        graph = yaml.safe_load(_export_folder(sqlite_session, storage, app_id)[APP_FILE])["workflow"]["graph"]
        assert [node for node in graph["nodes"] if node["id"] in {"llm", "end"}] == unfinished
        assert to_a_missing_step in graph["edges"]

    @staticmethod
    def test_archiving_that_fails_after_the_committed_draft_is_a_warning_and_the_edit_stays_saved(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(**kwargs: object) -> None:
            del kwargs
            raise RuntimeError("archiving failed")

        monkeypatch.setattr("services.app_dsl_service.retire_unowned_workflow_agents", fail)
        sqlite_session.add(
            WorkflowDraftVariable.new_node_variable(
                app_id=app_id,
                node_id="node-1",
                name="result",
                value=StringSegment(value="cached"),
                node_execution_id="execution-1",
            )
        )
        sqlite_session.commit()
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.COMPLETED_WITH_WARNINGS
        assert [warning.code for warning in result.warnings] == [DRAFT_FOLLOW_UP_FAILED]
        assert _soul(sqlite_session, app_id).prompt.system_prompt == "Answer in French."
        assert sqlite_session.scalars(select(WorkflowDraftVariable.id)).all() == []

    @staticmethod
    @pytest.mark.usefixtures("retired")
    def test_a_skill_the_import_cannot_read_fails_the_save_and_keeps_the_app(
        sqlite_session: Session, storage: _MemoryStorage, app_id: str
    ) -> None:
        was = _binding_facts(sqlite_session, app_id)
        folder = _edited(_export_folder(sqlite_session, storage, app_id), _set_prompt("Answer in French."))
        folder["agents/inline-1/skills/research/SKILL.md"] = b"no front matter\n"

        result = _save_in_place(sqlite_session, folder, app_id)

        assert result.status == ImportStatus.FAILED
        assert "research" in (result.error or "")
        assert _binding_facts(sqlite_session, app_id) == was
