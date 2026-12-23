from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Generator
from typing import override
from uuid import UUID, uuid4

import httpx
import pytest
import yaml
from sqlalchemy import Engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.plugin.entities.plugin import PluginDependency, PluginDependencyType
from extensions.application_services.agent import build_agent_app_repository, build_workspace_skill_reader
from extensions.storage.storage_type import StorageType
from models.account import Tenant
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from models.base import Base, TypeBase
from models.model import App, AppMode, AppModelConfig, InstalledApp, Site, UploadFile
from models.tools import ToolFile
from repositories.agent.agent_package_resources import SQLAlchemyAgentPackageResourceRepository
from repositories.agent.agent_roster_repository import SQLAlchemyAgentRosterRepository
from services.agent.dsl_entities import (
    AgentPackage,
    AgentPackageMetadata,
    AgentPackageWorkspaceSkill,
    make_agent_app_dsl,
)
from services.agent.errors import (
    AgentNameConflictError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageImportFailedError,
    RosterAgentPackageResourceUnavailableError,
    RosterAgentPackageTooLargeError,
)
from services.agent.package_resource import AgentPackageResourceImporter
from services.agent.roster_package import RosterAgentPackageExporter, RosterAgentPackageImporter
from services.agent.roster_package_entities import (
    ROSTER_AGENT_PACKAGE_FORMAT,
    ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
    RosterAgentPackageApp,
    RosterAgentPackageFile,
    RosterAgentPackageManifest,
    RosterAgentPackageSkill,
)
from services.agent.roster_package_reader import RosterAgentPackageReader
from services.app.initial_access import InitialAccessNotSavedError
from services.app_dsl_service import AppDslService
from services.app_quota_service import AppQuotaService
from services.app_service import AppService
from services.entities.app_entities import AppEvent
from services.entities.dsl_entities import make_app_dsl
from services.feature_service import FeatureService
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.recommended_app_package_service import RecommendedAgentPackageSource


class _MemoryStorage:
    def __init__(self, *, fail_save_at: int | None = None) -> None:
        self.files: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.save_count = 0
        self.fail_save_at = fail_save_at

    def save(self, filename: str, data: bytes) -> None:
        self.save_count += 1
        if self.fail_save_at == self.save_count:
            raise OSError("storage unavailable")
        self.files[filename] = data

    def delete(self, filename: str) -> None:
        self.deleted.append(filename)
        self.files.pop(filename, None)

    def load_stream(self, filename: str) -> Generator[bytes]:
        yield self.files[filename]


def _ignore_created(_event: AppEvent, _account_id: str, _agent_id: str) -> None:
    """Other tests exercise the committed state, without invoking external RBAC or billing."""


def _make_importer(
    factory: sessionmaker[Session],
    *,
    storage_backend: _MemoryStorage,
    notify_created: Callable[[AppEvent, str, str], None] = _ignore_created,
) -> RosterAgentPackageImporter:
    """Compose the importer with a real SQLite store and test-owned storage."""
    return RosterAgentPackageImporter(
        store=build_agent_app_repository(database_client=factory),
        check_quota=lambda tenant_id: AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id, added_slots=1, session_factory=factory
        ),
        resources=AgentPackageResourceImporter(
            store=SQLAlchemyAgentPackageResourceRepository(factory, storage_type=StorageType.LOCAL),
            storage_backend=storage_backend,
        ),
        allow_premium_site_settings=FeatureService.can_import_premium_site_settings,
        notify_created=notify_created,
        cache_dependencies=lambda app_id, dependencies: AppDslService.cache_import_dependencies(
            app_id=app_id, dependencies=dependencies
        ),
    )


@pytest.fixture(autouse=True)
def _dependency_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    cached: dict[str, str] = {}

    class Cache:
        def setex(self, key: str, _expiry: int, value: str) -> None:
            cached[key] = value

        def get(self, key: str) -> str | None:
            return cached.get(key)

    monkeypatch.setattr("services.app_dsl_service.redis_client", Cache())


_ACCOUNT_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
_INTERFACE_LANGUAGE = "en-US"


def _zip(members: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for path, payload in members.items():
            archive.writestr(path, payload)
    return output.getvalue()


def _skill_archive(name: str) -> bytes:
    return _zip(
        {
            "SKILL.md": f"---\nname: {name}\ndescription: {name} description.\n---\n\n# Skill\n".encode(),
            "scripts/run.py": b"print('ok')\n",
        }
    )


def _package(
    *,
    name: str = "Imported Agent",
    binary_dependency: bool = False,
    missing_knowledge: bool = False,
    include_dependency: bool = True,
) -> bytes:
    config_skill = _skill_archive("config-skill")
    workspace_skill = _skill_archive("workspace-skill")
    guide = b"guide-content"
    notes = b"notes-content"
    soul_data: dict[str, object] = {
        "prompt": {"system_prompt": "Imported prompt"},
        "config_skills": [{"name": "config-skill", "file_id": "s_000001"}],
        "config_files": [
            {"name": "guide.pdf", "file_kind": "upload_file", "file_id": "f_000001"},
            {"name": "notes.txt", "file_kind": "tool_file", "file_id": "f_000002"},
        ],
    }
    if missing_knowledge:
        soul_data["knowledge"] = {
            "sets": [
                {
                    "id": "set-1",
                    "name": "Documents",
                    "datasets": [{"id": "missing-dataset-id", "name": "Missing Docs"}],
                    "query": {"mode": "user_query", "value": "query"},
                    "retrieval": {
                        "mode": "single",
                        "model": {"provider": "provider/embedding", "name": "embed", "mode": "embedding"},
                    },
                }
            ]
        }
    soul = AgentSoulConfig.model_validate(soul_data)
    files = [
        RosterAgentPackageFile(
            id="f_000001",
            path="f_000001.pdf",
            size=len(guide),
            sha256=hashlib.sha256(guide).hexdigest(),
        ),
        RosterAgentPackageFile(
            id="f_000002",
            path="f_000002.txt",
            size=len(notes),
            sha256=hashlib.sha256(notes).hexdigest(),
        ),
    ]
    members = {
        "s_000001.zip": config_skill,
        "s_000002.zip": workspace_skill,
        "f_000001.pdf": guide,
        "f_000002.txt": notes,
    }
    dependency = PluginDependency(
        type=PluginDependencyType.Marketplace,
        value=PluginDependency.Marketplace(marketplace_plugin_unique_identifier="langgenius/example:1.0.0@digest"),
    )
    app = make_agent_app_dsl(
        make_app_dsl(App(name=name, mode=AppMode.AGENT)),
        package_ref="agent_1",
        packages={
            "agent_1": AgentPackage(
                metadata=AgentPackageMetadata(name=name, description="Imported description", role="researcher"),
                soul=soul,
                workspace_skills=[
                    AgentPackageWorkspaceSkill(
                        name="workspace-skill",
                        display_name="Workspace Skill",
                        description="workspace-skill description.",
                        priority=0,
                    )
                ],
            )
        },
        dependencies=[dependency] if include_dependency else [],
    )
    app_bytes = yaml.safe_dump(app.model_dump(mode="json")).encode()
    manifest = RosterAgentPackageManifest(
        format=ROSTER_AGENT_PACKAGE_FORMAT,
        format_version=ROSTER_AGENT_PACKAGE_FORMAT_VERSION,
        apps=[
            RosterAgentPackageApp(path="app.yaml", size=len(app_bytes), sha256=hashlib.sha256(app_bytes).hexdigest())
        ],
        skills=[
            RosterAgentPackageSkill(
                id="s_000001",
                scope="agent_config",
                name="config-skill",
                path="s_000001.zip",
                size=len(config_skill),
                sha256=hashlib.sha256(config_skill).hexdigest(),
            ),
            RosterAgentPackageSkill(
                id="s_000002",
                scope="workspace",
                name="workspace-skill",
                path="s_000002.zip",
                size=len(workspace_skill),
                sha256=hashlib.sha256(workspace_skill).hexdigest(),
            ),
        ],
        files=files,
    )
    manifest_data = manifest.model_dump(mode="json", exclude_none=True)
    if binary_dependency:
        manifest_data["files"][0]["role"] = "binary_dependency"
    return _zip({"manifest.yaml": yaml.safe_dump(manifest_data).encode(), "app.yaml": app_bytes, **members})


def _count(session: Session, model: type[Base | TypeBase]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


@pytest.mark.parametrize("skill_index", [0, 1], ids=["uploaded", "workspace"])
@pytest.mark.parametrize(
    "damage", ["invalid_zip", "missing_skill_md", "member_crc", "checksum", "size", "name_mismatch"]
)
def test_damaged_skill_becomes_missing_with_warning(
    sqlite_session_factory: sessionmaker[Session], skill_index: int, damage: str
) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = yaml.safe_load(members["manifest.yaml"])
    skill = manifest["skills"][skill_index]
    path = skill["path"]
    if damage == "invalid_zip":
        members[path] = b"not a zip archive"
    elif damage == "missing_skill_md":
        members[path] = _zip({"README.md": b"no entrypoint"})
    elif damage == "member_crc":
        members[path] = members[path].replace(b"print('ok')", b"print('NO')", 1)
    elif damage == "name_mismatch":
        members[path] = _skill_archive("different-name")
    skill["size"] = len(members[path]) + (1 if damage == "size" else 0)
    skill["sha256"] = "0" * 64 if damage == "checksum" else hashlib.sha256(members[path]).hexdigest()
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    storage = _MemoryStorage()
    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
        source=io.BytesIO(_zip(members)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    assert len(result.warnings) == 1
    warning = result.warnings[0]
    assert warning.code == "agent_skill_missing"
    assert warning.details["name"] == skill["name"]
    assert warning.details["path"] == path
    assert warning.details["reason"]
    assert storage.save_count == 3
    with sqlite_session_factory() as session:
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == result.agent_id))
        assert draft is not None
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        damaged = soul.config_skills[skill_index]
        assert damaged.name == skill["name"]
        assert damaged.is_missing is True
        assert damaged.file_id == ""
        assert soul.config_skills[1 - skill_index].is_missing is False
        assert all(not ref.is_missing for ref in soul.config_files)
        assert _count(session, ToolFile) == 2


def test_damaged_ordinary_file_still_rejects_package(sqlite_session_factory: sessionmaker[Session]) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    members["f_000001.pdf"] = b"damaged"
    storage = _MemoryStorage()
    with pytest.raises(InvalidRosterAgentPackageError):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_zip(members)),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
    assert storage.save_count == 0


def test_template_url_imports_archive_and_overrides_metadata(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    response = httpx.Response(
        200, stream=httpx.ByteStream(_package()), request=httpx.Request("GET", "https://example.com/agent.ifpkg")
    )
    monkeypatch.setattr("services.app_import_source.remote_fetcher.make_request", lambda *_args, **_kwargs: response)
    storage = _MemoryStorage()
    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package_url(
        url="https://example.com/agent.ifpkg",
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
        name="My Template Agent",
        description="",
        icon_type="emoji",
        icon="R",
        icon_background="#123456",
    )
    assert response.is_closed
    assert storage.save_count > 0
    with sqlite_session_factory() as session:
        app = session.get(App, result.app_id)
        agent = session.get(Agent, result.agent_id)
        assert app is not None
        assert agent is not None
        assert app.name == agent.name == "My Template Agent"
        assert app.icon == agent.icon == "R"
        assert app.description == agent.description == ""
        assert not agent.active_config_is_published


@pytest.mark.parametrize("case", ["size", "invalid"])
def test_template_url_rejects_failed_or_unsafe_download_before_writes(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    case: str,
) -> None:
    config_overrides(AGENT_PACKAGE_MAX_BYTES=4)

    class OversizedDownload(httpx.SyncByteStream):
        @override
        def __iter__(self) -> Generator[bytes]:
            yield b"x" * (2 * 1024 * 1024)
            pytest.fail("An oversized Agent package must stop downloading before reading the tail")

    response = httpx.Response(
        200,
        stream=OversizedDownload() if case == "size" else httpx.ByteStream(b"junk"),
        request=httpx.Request("GET", "https://example.com/agent.ifpkg"),
    )
    monkeypatch.setattr("services.app_import_source.remote_fetcher.make_request", lambda *_args, **_kwargs: response)
    storage = _MemoryStorage()
    with pytest.raises(RosterAgentPackageTooLargeError if case == "size" else InvalidRosterAgentPackageError):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package_url(
            url="https://example.com/agent.ifpkg",
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
    assert storage.save_count == 0
    assert response.is_closed


def test_template_url_rejects_embedded_credentials(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_request(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Invalid URL must not be fetched")

    monkeypatch.setattr("services.app_import_source.remote_fetcher.make_request", unexpected_request)
    with pytest.raises(InvalidRosterAgentPackageError):
        _make_importer(sqlite_session_factory, storage_backend=_MemoryStorage()).import_package_url(
            url="https://user:password@example.com/agent.ifpkg",
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )


def test_package_icon_override_rejects_foreign_file_before_staging(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    storage = _MemoryStorage()
    with pytest.raises(InvalidRosterAgentPackageError, match="current workspace"):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_package()),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
            icon_type="image",
            icon="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        )
    assert storage.save_count == 0


@pytest.mark.parametrize(
    ("icon_type", "name", "message"),
    [
        ("unsupported", None, "Invalid icon type"),
        (None, "", "Invalid Agent metadata overrides"),
    ],
)
def test_package_import_rejects_invalid_overrides_before_writes(
    sqlite_session_factory: sessionmaker[Session], icon_type: str | None, name: str | None, message: str
) -> None:
    """Invalid overrides are rejected before resource storage or App persistence."""
    storage = _MemoryStorage()
    with pytest.raises(InvalidRosterAgentPackageError, match=message):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_package()),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
            icon_type=icon_type,
            name=name,
        )
    assert storage.save_count == 0
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(App)) == 0
        assert session.scalar(select(func.count()).select_from(Agent)) == 0


def test_local_template_copies_published_resources_without_outer_archive(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    storage = _MemoryStorage()
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)
    original = importer.import_package(
        source=io.BytesIO(_package()),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    target = Tenant(name="Target workspace")
    target.id = str(uuid4())
    with sqlite_session_factory() as session:
        source_site = session.scalar(select(Site).where(Site.app_id == original.app_id))
        assert source_site is not None
        source_site.title = "Template site"
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == original.agent_id))
        assert draft is not None
        snapshot = AgentConfigSnapshot(
            tenant_id="tenant-1",
            agent_id=original.agent_id,
            version=2,
            config_snapshot=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
        )
        session.add(snapshot)
        session.flush()
        version_id = UUID(snapshot.id)
        agent = session.get(Agent, original.agent_id)
        assert agent is not None
        agent.active_config_snapshot_id = snapshot.id
        session.add(
            AgentConfigRevision(
                tenant_id="tenant-1",
                agent_id=agent.id,
                current_snapshot_id=snapshot.id,
                revision=2,
                operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            )
        )
        original_soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        draft.config_snapshot = AgentSoulConfig.model_validate({"prompt": {"system_prompt": "unpublished"}})
        session.commit()

    def unexpected_archive(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Local templates must not use HTTP or outer package serialization")

    monkeypatch.setattr(RosterAgentPackageExporter, "export", unexpected_archive)
    monkeypatch.setattr(RosterAgentPackageReader, "read", unexpected_archive)
    monkeypatch.setattr("services.app_import_source.remote_fetcher.make_request", unexpected_archive)
    exporter = RosterAgentPackageExporter(
        workspace_skills=build_workspace_skill_reader(database_client=sqlite_session_factory),
        store=SQLAlchemyAgentRosterRepository(session_factory=sqlite_session_factory),
        storage_backend=storage,
        dependency_provider=lambda *_args: [],
    )
    result = importer.import_template(
        source=RecommendedAgentPackageSource("tenant-1", original.agent_id, version_id),
        exporter=exporter,
        tenant_id=target.id,
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
        name="Local copy",
    )
    assert result.warnings == []
    with sqlite_session_factory() as session:
        app = session.get(App, result.app_id)
        assert app is not None
        assert app.tenant_id == target.id
        assert app.name == "Local copy"
        site = session.scalar(select(Site).where(Site.app_id == result.app_id))
        assert site is not None
        assert site.title == "Template site"
        copied_agent = session.scalar(select(Agent).where(Agent.app_id == app.id))
        assert copied_agent is not None
        copied_draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == copied_agent.id))
        assert copied_draft is not None
        copied = AgentSoulConfig.model_validate(copied_draft.config_snapshot_dict)
        assert copied.prompt.system_prompt == "Imported prompt"
        assert {item.name for item in copied.config_skills} == {"config-skill", "workspace-skill"}
        original_ids = {item.file_id for item in [*original_soul.config_skills, *original_soul.config_files]}
        for item in [*copied.config_skills, *copied.config_files]:
            assert item.file_id not in original_ids
            row = session.get(UploadFile if item.file_kind == "upload_file" else ToolFile, item.file_id)
            assert row is not None
            assert row.tenant_id == target.id
            assert row.key in storage.files if isinstance(row, UploadFile) else row.file_key in storage.files


def test_import_rejects_multiple_apps_before_writes(sqlite_session_factory: sessionmaker[Session]) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = yaml.safe_load(members["manifest.yaml"])
    members["second.yaml"] = members["app.yaml"]
    manifest["apps"].append({**manifest["apps"][0], "path": "second.yaml"})
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    storage = _MemoryStorage()
    with pytest.raises(InvalidRosterAgentPackageError, match="exactly one Agent App"):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_zip(members)),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
    assert storage.save_count == 0


def test_import_uses_indexed_app_path(sqlite_session_factory: sessionmaker[Session]) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = yaml.safe_load(members["manifest.yaml"])
    members["custom.yml"] = members.pop("app.yaml")
    manifest["apps"][0]["path"] = "custom.yml"
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    result = _make_importer(sqlite_session_factory, storage_backend=_MemoryStorage()).import_package(
        source=io.BytesIO(_zip(members)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    with sqlite_session_factory() as session:
        app = session.get(App, result.app_id)
        assert app is not None
        assert app.name == "Imported Agent"


@pytest.mark.parametrize("use_zip64", [False, True])
def test_invalid_utf8_skill_filename_is_recovered(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session], use_zip64: bool
) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    with monkeypatch.context() as scoped:
        if use_zip64:
            scoped.setattr(zipfile, "ZIP64_LIMIT", 0)
        skill = _zip(
            {
                "SKILL.md": b"---\nname: config-skill\ndescription: Recoverable skill.\n---\n",
                "scripts/\u00e9.py": b"print('ok')\n",
            }
        ).replace(b"\xc3\xa9.py", b"\xffa.py")
    members["s_000001.zip"] = skill
    manifest = yaml.safe_load(members["manifest.yaml"])
    manifest["skills"][0]["size"] = len(skill)
    manifest["skills"][0]["sha256"] = hashlib.sha256(skill).hexdigest()
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    storage = _MemoryStorage()
    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
        source=io.BytesIO(_zip(members)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    assert result.warnings == []
    with sqlite_session_factory() as session:
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == result.agent_id))
        assert draft is not None
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        assert soul.config_skills[0].is_missing is False
        tool_file = session.get(ToolFile, soul.config_skills[0].file_id)
        assert tool_file is not None
        with zipfile.ZipFile(io.BytesIO(storage.files[tool_file.file_key])) as archive:
            assert archive.read("scripts/\ufffda.py") == b"print('ok')\n"


@pytest.mark.parametrize("names", [["INVALID-NAME"], ["TOKEN", "TOKEN"]])
def test_import_rejects_invalid_shell_environment_before_writes(
    sqlite_session_factory: sessionmaker[Session], names: list[str]
) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    app = yaml.safe_load(members["app.yaml"])
    app["agent_packages"]["agent_1"]["soul"]["env"]["variables"] = [{"name": name, "value": "value"} for name in names]
    members["app.yaml"] = yaml.safe_dump(app).encode()
    manifest = yaml.safe_load(members["manifest.yaml"])
    manifest["apps"][0].update(size=len(members["app.yaml"]), sha256=hashlib.sha256(members["app.yaml"]).hexdigest())
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    storage = _MemoryStorage()
    with pytest.raises(InvalidRosterAgentPackageError, match="Soul is invalid"):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_zip(members)),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
    assert storage.save_count == 0
    with sqlite_session_factory() as session:
        assert _count(session, App) == 0


def test_import_clears_source_credentials(sqlite_session_factory: sessionmaker[Session]) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    app = yaml.safe_load(members["app.yaml"])
    soul = app["agent_packages"]["agent_1"]["soul"]
    soul["tools"]["dify_tools"] = [
        {
            "provider_id": "langgenius/example/example",
            "provider_type": "plugin",
            "credential_type": "api-key",
            "credential_ref": {"type": "tool", "id": "source-credential"},
            "runtime_parameters": {"api_key": "source-secret", "query": "keep"},
        }
    ]
    soul["model"] = {
        "plugin_id": "langgenius/example",
        "model_provider": "langgenius/example/example",
        "model": "example",
        "credential_ref": {"type": "provider", "id": "source-model"},
    }
    soul["env"]["secret_refs"] = [{"name": "TOKEN", "value": "source-secret", "id": "source-id"}]
    members["app.yaml"] = yaml.safe_dump(app).encode()
    manifest = yaml.safe_load(members["manifest.yaml"])
    manifest["apps"][0].update(size=len(members["app.yaml"]), sha256=hashlib.sha256(members["app.yaml"]).hexdigest())
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    result = _make_importer(sqlite_session_factory, storage_backend=_MemoryStorage()).import_package(
        source=io.BytesIO(_zip(members)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    with sqlite_session_factory() as session:
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == result.agent_id))
        assert draft is not None
        data = draft.config_snapshot_dict
        tool = data["tools"]["dify_tools"][0]
        assert tool["credential_type"] == "unauthorized"
        assert tool["credential_ref"] is None
        assert tool["runtime_parameters"] == {"api_key": None, "query": "keep"}
        assert data["model"]["credential_ref"] is None
        assert "source-secret" not in json.dumps(data)
        assert "source-id" not in json.dumps(data)


@pytest.mark.parametrize("include_dependency", [False, True])
def test_plugin_dependencies_do_not_block_import(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    include_dependency: bool,
) -> None:
    monkeypatch.setattr(DependenciesAnalysisService, "get_leaked_dependencies", lambda **kwargs: kwargs["dependencies"])
    storage = _MemoryStorage()
    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
        source=io.BytesIO(_package(include_dependency=include_dependency)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    assert storage.save_count > 0
    with sqlite_session_factory() as session:
        assert session.get(App, result.app_id) is not None
    missing = AppDslService.check_app_dependencies(tenant_id="tenant-1", app_id=result.app_id)
    assert len(missing.leaked_dependencies) == int(include_dependency)


def test_dependency_cache_failure_does_not_fail_committed_import(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    class UnavailableCache:
        def setex(self, *_args: object) -> None:
            raise OSError("cache unavailable")

    monkeypatch.setattr("services.app_dsl_service.redis_client", UnavailableCache())
    result = _make_importer(sqlite_session_factory, storage_backend=_MemoryStorage()).import_package(
        source=io.BytesIO(_package()),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    with sqlite_session_factory() as session:
        assert session.get(App, result.app_id) is not None


def test_import_materializes_agent_resources_and_unpublished_draft(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    storage = _MemoryStorage()
    monkeypatch.setattr("services.app_service.initialize_agent_rbac_access", lambda **_kwargs: None)
    monkeypatch.setattr("services.app_service.SystemFeatureService.is_webapp_auth_enabled", lambda: False)

    result = _make_importer(
        sqlite_session_factory,
        storage_backend=storage,
        notify_created=lambda app, account_id, agent_id: AppService.notify_created_app(
            event=app, account_id=account_id, backing_agent_id=agent_id
        ),
    ).import_package(
        source=io.BytesIO(_package()),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language="ja-JP",
    )

    assert result.warnings == []
    assert len(storage.files) == 4
    with sqlite_session_factory() as session:
        app = session.get(App, result.app_id)
        agent = session.get(Agent, result.agent_id)
        assert app is not None
        assert app.name == "Imported Agent"
        assert app.mode == "agent"
        assert app.enable_site is False
        assert app.enable_api is False
        model_config = session.get(AppModelConfig, app.app_model_config_id)
        assert model_config is not None
        assert model_config.app_id == app.id
        assert agent is not None
        assert agent.source == AgentSource.IMPORTED
        assert agent.scope == AgentScope.ROSTER
        assert agent.active_config_is_published is False
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == agent.id))
        assert draft is not None
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        assert [item.name for item in soul.config_skills] == ["config-skill", "workspace-skill"]
        assert all(item.file_id and not item.is_missing for item in soul.config_skills)
        assert [(item.name, item.file_kind) for item in soul.config_files] == [
            ("guide.pdf", "upload_file"),
            ("notes.txt", "tool_file"),
        ]
        assert all(item.file_id and not item.is_missing for item in soul.config_files)
        revision = session.scalar(select(AgentConfigRevision).where(AgentConfigRevision.agent_id == agent.id))
        assert revision is not None
        assert revision.operation == AgentConfigRevisionOperation.IMPORT_PACKAGE
        assert _count(session, ToolFile) == 3
        assert _count(session, UploadFile) == 1
        assert _count(session, Site) == 1
        site = session.scalar(select(Site).where(Site.app_id == app.id))
        assert site is not None
        assert site.default_language == "ja-JP"
        assert _count(session, InstalledApp) == 1
        assert _count(session, AgentDebugConversation) == 1


def test_import_ignores_unknown_resource_metadata(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    storage = _MemoryStorage()
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)

    result = importer.import_package(
        source=io.BytesIO(_package(binary_dependency=True)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )

    assert len(storage.files) == 4
    with sqlite_session_factory() as session:
        assert session.get(App, result.app_id) is not None
        assert _count(session, App) == 1


def test_import_marks_unavailable_knowledge_for_rebinding(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    storage = _MemoryStorage()

    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
        source=io.BytesIO(_package(missing_knowledge=True)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )

    assert [warning.code for warning in result.warnings] == ["agent_knowledge_unresolved"]
    with sqlite_session_factory() as session:
        draft = session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.agent_id == result.agent_id))
        assert draft is not None
        soul = AgentSoulConfig.model_validate(draft.config_snapshot_dict)
        dataset_id = soul.knowledge.sets[0].datasets[0].id
        assert dataset_id is not None
        assert dataset_id.startswith("missing-dataset-")
        assert dataset_id != "missing-dataset-id"


def test_import_validates_all_file_limits_before_staging(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage()
    monkeypatch.setattr("services.agent.package_resource.file_size_limit", lambda **_kwargs: 1)

    with pytest.raises(InvalidRosterAgentPackageError, match="file size limit"):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_package()),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )

    assert storage.files == {}


@pytest.mark.parametrize(
    ("requested", "existing_names", "expected"),
    [
        ("Imported Agent", [], "Imported Agent"),
        ("Imported Agent", ["Imported Agent"], "Imported Agent import"),
        (
            "Imported Agent",
            ["Imported Agent", "Imported Agent import", "Imported Agent import 2"],
            "Imported Agent import 3",
        ),
        (
            "Imported Agent",
            ["Imported Agent", "Imported Agent import 2"],
            "Imported Agent import",
        ),
        ("A" * 255, ["A" * 255], "A" * 248 + " import"),
    ],
)
def test_import_uses_available_name_for_app_and_agent(
    sqlite_session_factory: sessionmaker[Session],
    requested: str,
    existing_names: list[str],
    expected: str,
) -> None:
    with sqlite_session_factory() as session, session.begin():
        for name in existing_names:
            session.add(
                Agent(
                    tenant_id="tenant-1",
                    name=name,
                    description="",
                    role="",
                    agent_kind=AgentKind.DIFY_AGENT,
                    scope=AgentScope.ROSTER,
                    source=AgentSource.AGENT_APP,
                    status=AgentStatus.ACTIVE,
                    created_by=_ACCOUNT_ID,
                    updated_by=_ACCOUNT_ID,
                )
            )
    storage = _MemoryStorage()

    result = _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
        source=io.BytesIO(_package(name=requested)),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )

    with sqlite_session_factory() as session:
        app = session.get(App, result.app_id)
        agent = session.get(Agent, result.agent_id)
        assert app is not None
        assert agent is not None
        assert app.name == agent.name == expected
        assert _count(session, Agent) == len(existing_names) + 1
    assert len(storage.files) == 4


@pytest.mark.parametrize("fail_after_write", [False, True])
def test_import_does_not_create_records_when_storage_fails(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    fail_after_write: bool,
) -> None:
    storage = _MemoryStorage(fail_save_at=None if fail_after_write else 2)
    if fail_after_write:
        save = storage.save

        def save_then_fail(filename: str, data: bytes) -> None:
            save(filename, data)
            if storage.save_count == 2:
                raise OSError("storage write completed but acknowledgement failed")

        monkeypatch.setattr(storage, "save", save_then_fail)

    with pytest.raises(RosterAgentPackageResourceUnavailableError):
        _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
            source=io.BytesIO(_package()),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )

    assert len(storage.files) == (2 if fail_after_write else 1)
    assert storage.deleted == []
    with sqlite_session_factory() as session:
        assert _count(session, App) == 0
        assert _count(session, ToolFile) == 0


@pytest.mark.parametrize(
    ("constraint", "expected"),
    [("roster_unique_name", AgentNameConflictError), ("other constraint", RosterAgentPackageImportFailedError)],
)
def test_import_preserves_database_error_mapping(
    sqlite_session_factory: sessionmaker[Session], constraint: str, expected: type[Exception]
) -> None:
    """Translate only the roster-name constraint; keep file commits on App transaction failure."""
    storage = _MemoryStorage()

    def fail_after_flush(session: Session, _flush_context: object) -> None:
        if any(isinstance(row, Agent) for row in session.new):
            raise IntegrityError("insert", {}, RuntimeError(constraint))

    event.listen(sqlite_session_factory.class_, "after_flush", fail_after_flush)
    try:
        with pytest.raises(expected):
            _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
                source=io.BytesIO(_package()),
                tenant_id="tenant-1",
                account_id=_ACCOUNT_ID,
                interface_language=_INTERFACE_LANGUAGE,
            )
    finally:
        event.remove(sqlite_session_factory.class_, "after_flush", fail_after_flush)
    with sqlite_session_factory() as session:
        assert _count(session, App) == 0
        assert _count(session, Agent) == 0
        assert _count(session, ToolFile) == 3
        assert _count(session, UploadFile) == 1


@pytest.mark.parametrize("failed_phase", ["files", "agent"])
def test_import_rolls_back_only_the_failed_transaction(
    sqlite_session_factory: sessionmaker[Session], failed_phase: str
) -> None:
    storage = _MemoryStorage()

    def fail_after_flush(session: Session, _flush_context) -> None:
        target = ToolFile if failed_phase == "files" else Site
        if any(isinstance(row, target) for row in session.new):
            raise RuntimeError("database write failed after flush")

    event.listen(sqlite_session_factory.class_, "after_flush", fail_after_flush)
    try:
        with pytest.raises(RosterAgentPackageImportFailedError):
            _make_importer(sqlite_session_factory, storage_backend=storage).import_package(
                source=io.BytesIO(_package()),
                tenant_id="tenant-1",
                account_id=_ACCOUNT_ID,
                interface_language=_INTERFACE_LANGUAGE,
            )
    finally:
        event.remove(sqlite_session_factory.class_, "after_flush", fail_after_flush)

    assert len(storage.files) == 4
    assert storage.deleted == []
    with sqlite_session_factory() as session:
        for model in (
            App,
            AppModelConfig,
            Agent,
            AgentConfigSnapshot,
            AgentConfigRevision,
            AgentConfigDraft,
            AgentDebugConversation,
            Site,
            InstalledApp,
        ):
            assert _count(session, model) == 0
        assert _count(session, ToolFile) == (0 if failed_phase == "files" else 3)
        assert _count(session, UploadFile) == (0 if failed_phase == "files" else 1)
        if failed_phase == "agent":
            uploaded = session.scalar(select(UploadFile))
            assert uploaded is not None
            assert uploaded.used is False


def test_uploads_do_not_hold_database_transactions(
    sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
) -> None:
    """Observe real pool checkouts during resource uploads and post-commit notification."""
    connections: set[object] = set()
    notifications: list[AppEvent] = []

    def checkout(connection: object, *_args: object) -> None:
        connections.add(connection)

    def checkin(connection: object, *_args: object) -> None:
        connections.discard(connection)

    class ObservedStorage(_MemoryStorage):
        @override
        def save(self, filename: str, data: bytes) -> None:
            assert not connections
            super().save(filename, data)

    def notify_created(app: AppEvent, account_id: str, agent_id: str) -> None:
        assert not connections
        assert account_id == _ACCOUNT_ID
        with sqlite_session_factory() as session:
            assert session.get(App, app.id) is not None
            assert session.get(Agent, agent_id) is not None
        notifications.append(app)

    event.listen(sqlite_engine, "checkout", checkout)
    event.listen(sqlite_engine, "checkin", checkin)
    try:
        storage = ObservedStorage()
        result = _make_importer(
            sqlite_session_factory, storage_backend=storage, notify_created=notify_created
        ).import_package(
            source=io.BytesIO(_package()),
            tenant_id="tenant-1",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
        assert storage.save_count == 4
        assert notifications == [AppEvent(result.app_id, "tenant-1", "agent")]
    finally:
        event.remove(sqlite_engine, "checkout", checkout)
        event.remove(sqlite_engine, "checkin", checkin)


def test_import_warns_when_the_new_apps_access_was_not_saved(sqlite_session_factory: sessionmaker[Session]) -> None:
    def fail_access(_app: AppEvent, _account_id: str, _agent_id: str) -> None:
        raise InitialAccessNotSavedError("down")

    result = _make_importer(
        sqlite_session_factory, storage_backend=_MemoryStorage(), notify_created=fail_access
    ).import_package(
        source=io.BytesIO(_package()),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )

    assert [warning.code for warning in result.warnings] == ["web_app_access_not_saved"]


def test_import_succeeds_when_post_commit_initialization_fails(
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage = _MemoryStorage()

    def fail_notification(_app: AppEvent, _account_id: str, _agent_id: str) -> None:
        raise RuntimeError("finalization failed")

    result = _make_importer(
        sqlite_session_factory, storage_backend=storage, notify_created=fail_notification
    ).import_package(
        source=io.BytesIO(_package()),
        tenant_id="tenant-1",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    assert len(storage.files) == 4
    assert storage.deleted == []
    assert result.warnings == []
    assert "post-commit initialization failed" in caplog.text
    with sqlite_session_factory() as session:
        assert session.get(App, result.app_id) is not None
        assert session.get(Agent, result.agent_id) is not None
        for model in (
            AppModelConfig,
            AgentConfigSnapshot,
            AgentConfigRevision,
            AgentConfigDraft,
            AgentDebugConversation,
            Site,
            InstalledApp,
            UploadFile,
        ):
            assert _count(session, model) == 1
        assert _count(session, ToolFile) == 3
        uploaded = session.scalar(select(UploadFile))
        assert uploaded is not None
        assert uploaded.used is True


@pytest.mark.parametrize("shared_icon", [False, True])
@pytest.mark.parametrize("duplicate_name", [False, True])
def test_import_restores_app_and_agent_image_icons(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    shared_icon: bool,
    duplicate_name: bool,
) -> None:
    with zipfile.ZipFile(io.BytesIO(_package())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = yaml.safe_load(members["manifest.yaml"])
    app = yaml.safe_load(members["app.yaml"])
    app["app"].update(icon_type="image", icon="i_000001")
    agent_icon = "i_000001" if shared_icon else "i_000002"
    site_icon = "i_000001" if shared_icon else "i_000003"
    app["site"] = {
        "title": "Imported Site",
        "icon_type": "image",
        "icon": site_icon,
        "use_icon_as_answer_icon": True,
        "copyright": "Source copyright",
        "input_placeholder": "Source placeholder",
    }
    app["agent_packages"]["agent_1"]["metadata"].update(icon_type="image", icon=agent_icon)
    manifest["icons"] = []
    for icon_id in sorted({"i_000001", agent_icon, site_icon}):
        payload = f"image-{icon_id}".encode()
        members[f"{icon_id}.png"] = payload
        manifest["icons"].append(
            {
                "id": icon_id,
                "path": f"{icon_id}.png",
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    members["app.yaml"] = yaml.safe_dump(app).encode()
    manifest["apps"][0].update(size=len(members["app.yaml"]), sha256=hashlib.sha256(members["app.yaml"]).hexdigest())
    members["manifest.yaml"] = yaml.safe_dump(manifest).encode()
    storage = _MemoryStorage()
    monkeypatch.setattr(FeatureService, "can_import_premium_site_settings", lambda _tenant_id: False)
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)
    if duplicate_name:
        importer.import_package(
            source=io.BytesIO(_zip(members)),
            tenant_id="destination",
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )
    result = importer.import_package(
        source=io.BytesIO(_zip(members)),
        tenant_id="destination",
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )
    with sqlite_session_factory() as session:
        imported_app = session.get(App, result.app_id)
        agent = session.get(Agent, result.agent_id)
        site = session.scalar(select(Site).where(Site.app_id == result.app_id))
        assert imported_app is not None
        assert agent is not None
        assert site is not None
        for owner, original_id in [(imported_app, "i_000001"), (agent, agent_icon), (site, site_icon)]:
            assert owner.icon_type == "image"
            upload = session.get(UploadFile, owner.icon)
            assert upload is not None
            assert upload.tenant_id == "destination"
            assert upload.created_by == _ACCOUNT_ID
            assert storage.files[upload.key] == members[f"{original_id}.png"]
        assert imported_app.name == agent.name == ("Imported Agent import" if duplicate_name else "Imported Agent")
        assert (imported_app.icon == agent.icon) is shared_icon
        assert site.title == "Imported Site"
        assert site.use_icon_as_answer_icon is True
        assert (site.icon == imported_app.icon) is shared_icon
        assert site.copyright is None
        assert site.input_placeholder is None


def test_import_rejects_when_cloud_quota_exhausted_before_uploading_resources(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
) -> None:
    from services.entities.feature_entities import FeatureModel, LimitationModel
    from services.errors.base import NoPermissionError

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    tenant_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Quota Workspace")
        tenant.id = tenant_id
        existing_app = App(
            tenant_id=tenant_id,
            name="Existing Workflow",
            mode=AppMode.WORKFLOW,
            enable_site=True,
            enable_api=True,
        )
        existing_app.id = str(uuid4())
        session.add_all([tenant, existing_app])

    # Billing reports stale-low size=0, but the existing Workflow App already occupies the only slot.
    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(size=0, limit=1)),
    )
    storage = _MemoryStorage()
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)

    with pytest.raises(NoPermissionError, match="limit"):
        importer.import_package(
            source=io.BytesIO(_package()),
            tenant_id=tenant_id,
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )

    assert storage.save_count == 0
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count(Agent.id)).where(Agent.tenant_id == tenant_id)) == 0
        assert session.scalar(select(func.count(App.id)).where(App.tenant_id == tenant_id)) == 1


def test_import_propagates_quota_check_error_without_wrapping(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    from services.errors.app import AppQuotaCheckError

    config_overrides(DEPLOYMENT_EDITION="CLOUD")

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("billing unavailable")

    monkeypatch.setattr(FeatureService, "get_features", _boom)
    storage = _MemoryStorage()
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)

    with pytest.raises(AppQuotaCheckError, match="Unable to check the app quota"):
        importer.import_package(
            source=io.BytesIO(_package()),
            tenant_id=str(uuid4()),
            account_id=_ACCOUNT_ID,
            interface_language=_INTERFACE_LANGUAGE,
        )

    assert storage.save_count == 0


def test_import_within_quota_consumes_single_shared_slot(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
) -> None:
    from repositories.app_quota_repository import count_app_quota_resources
    from services.entities.feature_entities import FeatureModel, LimitationModel

    config_overrides(DEPLOYMENT_EDITION="CLOUD")
    tenant_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Quota Workspace")
        tenant.id = tenant_id
        session.add(tenant)

    monkeypatch.setattr(
        FeatureService,
        "get_features",
        lambda *_args, **_kwargs: FeatureModel(apps=LimitationModel(size=0, limit=1)),
    )
    monkeypatch.setattr(FeatureService, "can_import_premium_site_settings", lambda _tenant_id: False)
    storage = _MemoryStorage()
    importer = _make_importer(sqlite_session_factory, storage_backend=storage)

    result = importer.import_package(
        source=io.BytesIO(_package()),
        tenant_id=tenant_id,
        account_id=_ACCOUNT_ID,
        interface_language=_INTERFACE_LANGUAGE,
    )

    with sqlite_session_factory() as session:
        assert session.get(App, result.app_id) is not None
        assert session.get(Agent, result.agent_id) is not None
        assert count_app_quota_resources(session, tenant_id=tenant_id) == 1
