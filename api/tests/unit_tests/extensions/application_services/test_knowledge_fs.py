"""The KnowledgeFS composition root: what it wires, and that wiring needs no KnowledgeFS deployment."""

from collections.abc import Callable
from dataclasses import fields

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.data_sources import build_data_source_credentials
from extensions.application_services.knowledge_fs import (
    KnowledgeFSServices,
    build_knowledge_fs_services,
)
from machinery.context import RequestContext
from repositories.knowledge.upgrades.upgrade_repository import SQLAlchemyUpgradeRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.knowledge.upgrades.worker import KnowledgeFSUpgradeDocumentReconciler, KnowledgeFSUpgradeRunner
from services.knowledge_fs.app_bindings.adapters import ManagedAppBindings
from services.knowledge_fs.capability_keys.adapters import ConfiguredPublicKeySource
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError
from services.knowledge_fs.initial_source_import import InitialSourceImportService
from services.knowledge_fs.initial_source_preview_job import KnowledgeFSInitialSourcePreviewJobService
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.query_images import QueryImageReader
from services.knowledge_fs.retrieval.application import RetrievalService
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.source_previews.application import SourcePreviewsService
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.space_members.adapters import ControlPlaneSpaceMembers
from services.knowledge_fs.space_overview.application import SpaceOverviewService
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.spaces.application import SpacesService
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.uploads.application import UploadsService
from services.knowledge_fs.uploads.contracts import NewUploadSession
from tests.helpers.unit.knowledge_fs_console import RecordingStorage
from tests.unit_tests.controllers.console.knowledge_fs.uploads_cases import RecordingFileCreator

_SERVICE_TYPES: dict[str, type] = {
    "image_reader": QueryImageReader,
    "preview_jobs": KnowledgeFSInitialSourcePreviewJobService,
    "initial_sources": InitialSourceImportService,
    "upgrade_runner": KnowledgeFSUpgradeRunner,
    "upgrade_reconciler": KnowledgeFSUpgradeDocumentReconciler,
    "app_bindings": ManagedAppBindings,
    "capability_keys": ConfiguredPublicKeySource,
    "document_detail": DocumentDetailService,
    "documents": DocumentsService,
    "quality": QualityService,
    "retrieval": RetrievalService,
    "source_imports": SourceImportsService,
    "source_previews": SourcePreviewsService,
    "sources": SourcesService,
    "space_members": ControlPlaneSpaceMembers,
    "space_overview": SpaceOverviewService,
    "space_settings": SpaceSettingsService,
    "spaces": SpacesService,
    "tidy": TidyService,
    "uploads": UploadsService,
}


def test_every_use_case_group_is_wired() -> None:
    assert set(_SERVICE_TYPES) | {"cleanup_upgrade_files", "load_runtime"} == {
        field.name for field in fields(KnowledgeFSServices)
    }


def test_services_are_built_without_a_configured_deployment_and_fail_only_when_used(
    config_overrides: Callable[..., None], sqlite_session_factory: sessionmaker[Session]
) -> None:
    config_overrides(KNOWLEDGE_FS_BASE_URL=None)

    files = RecordingFileCreator(session_maker=sqlite_session_factory, storage=RecordingStorage())
    services = build_knowledge_fs_services(
        database_client=sqlite_session_factory,
        files=files,
        upgrade_store=SQLAlchemyUpgradeRepository(sqlite_session_factory),
        credentials=build_data_source_credentials(database_client=sqlite_session_factory),
        active_member_role=WorkspaceRepository(session_factory=sqlite_session_factory).active_member_role,
    )

    assert isinstance(services, KnowledgeFSServices)
    wired: dict[str, object] = {
        "image_reader": services.image_reader,
        "preview_jobs": services.preview_jobs,
        "initial_sources": services.initial_sources,
        "upgrade_runner": services.upgrade_runner,
        "upgrade_reconciler": services.upgrade_reconciler,
        "app_bindings": services.app_bindings,
        "capability_keys": services.capability_keys,
        "document_detail": services.document_detail,
        "documents": services.documents,
        "quality": services.quality,
        "retrieval": services.retrieval,
        "source_imports": services.source_imports,
        "source_previews": services.source_previews,
        "sources": services.sources,
        "space_members": services.space_members,
        "space_overview": services.space_overview,
        "space_settings": services.space_settings,
        "spaces": services.spaces,
        "tidy": services.tidy,
        "uploads": services.uploads,
    }
    assert callable(services.cleanup_upgrade_files)
    assert callable(services.load_runtime)
    assert wired.keys() == _SERVICE_TYPES.keys()
    for field, service in wired.items():
        assert isinstance(service, _SERVICE_TYPES[field]), field
    context = RequestContext(request_id="r", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.tidy.get_settings(context=context, control_space_id="space-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.space_settings.get_settings(context=context, control_space_id="space-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.quality.list_golden_questions(context=context, control_space_id="space-1", limit=20, cursor=None)
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.document_detail.get_outline(context=context, control_space_id="space-1", document_id="doc-1")
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
        services.uploads.create_upload_session(
            context=context,
            control_space_id="space-1",
            upload=NewUploadSession(
                checksum_sha256_base64="checksum", content_type="text/plain", expected_size_bytes=1, file_name="a.txt"
            ),
            idempotency_key="key-12345",
        )
    for call in (
        lambda: services.retrieval.admit_query_stream(context=context, control_space_id="space-1"),
        lambda: services.source_imports.get_workflow(context=context, control_space_id="space-1", run_id="run-1"),
        lambda: services.sources.list_source_providers(context=context, control_space_id="space-1"),
        lambda: services.space_overview.get_inventory(context=context, control_space_id="space-1"),
        lambda: services.space_members.list_permissions(
            workspace_id="ws-1", account_id="account-1", control_space_id="space-1"
        ),
        lambda: services.app_bindings.list_bindings(
            workspace_id="ws-1", account_id="account-1", control_space_id="space-1"
        ),
        lambda: services.source_previews.get_website_preview(context=context, job_id="job-1"),
    ):
        with pytest.raises(KnowledgeFSOperationUnavailableError, match="not configured"):
            call()
    # Expiring staged uploads touches only Dify's own rows and files, so it runs without a deployment.
    assert services.uploads.expire_staged_uploads(limit=10) == 0
