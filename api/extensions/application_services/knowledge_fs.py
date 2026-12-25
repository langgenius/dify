"""Composition root for the Agent Knowledge Base (KnowledgeFS) console use cases."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.file_access import DatabaseFileAccessController
from extensions.application_services.data_sources import DataSourceCredentials
from extensions.ext_storage import storage
from libs.datetime_utils import utc_now
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.file.upload_file_repository import UploadFileRepository
from repositories.knowledge.upgrades.file_leases import SQLAlchemyUpgradeFileCleanup
from repositories.knowledge.upgrades.upgrade_repository import SQLAlchemyUpgradeRepository
from repositories.knowledge_fs.access import SQLKnowledgeFSWorkspaceMemberPort
from repositories.knowledge_fs.control_space_commands import SQLAlchemyControlSpaceCommands
from repositories.knowledge_fs.query_image_file_repository import SQLAlchemyQueryImageFileRepository
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from repositories.sqlalchemy_knowledge_fs_capability_issuance_auditor import (
    SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor,
)
from services.api_token_service import ApiTokenCache
from services.feature_service import FeatureService
from services.file_adapters import build_upload_file_reclaimer
from services.file_scan import FileScanService
from services.file_service import UploadFileCreator
from services.knowledge.upgrades.adapters import resolve_snapshot_configuration
from services.knowledge.upgrades.application import cleanup_deferred_upgrade_files
from services.knowledge.upgrades.worker import KnowledgeFSUpgradeDocumentReconciler, KnowledgeFSUpgradeRunner
from services.knowledge_fs.app_bindings.adapters import ManagedAppBindings
from services.knowledge_fs.app_bindings.contracts import AppBindingRecords
from services.knowledge_fs.buffered_upload_admission import DEFAULT_KNOWLEDGE_FS_BUFFERED_UPLOAD_ADMISSION
from services.knowledge_fs.capability_keys.adapters import ConfiguredPublicKeySource
from services.knowledge_fs.capability_keys.contracts import PublicKeySource
from services.knowledge_fs.control_space_commands import KnowledgeFSControlSpaceCommandService
from services.knowledge_fs.control_space_lifecycle import record_transition_metric
from services.knowledge_fs.control_space_management import KnowledgeFSControlSpaceManagementService
from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.initial_source_import import InitialSourceImportService
from services.knowledge_fs.initial_source_preview import KnowledgeFSInitialSourcePreviewService
from services.knowledge_fs.initial_source_preview_job import KnowledgeFSInitialSourcePreviewJobService
from services.knowledge_fs.lifecycle_port import KnowledgeFSLifecycleRemotePort
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.observability import get_knowledge_fs_operational_metrics
from services.knowledge_fs.orphan_reconciler import KnowledgeFSOrphanReconciler
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.query_images import QueryImageReader
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval.adapters import (
    RemoteRetrievalGateway,
    RemoteRetrievalStreams,
    UploadedQueryImageReferences,
)
from services.knowledge_fs.retrieval.application import RetrievalService
from services.knowledge_fs.runtime import KnowledgeFSRuntime, get_knowledge_fs_runtime
from services.knowledge_fs.source_imports.adapters import CeleryImportFinisher, RemoteSourceImportsGateway
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.source_previews.adapters import PluginDatasourcePreviews, RemotePreviewJobsGateway
from services.knowledge_fs.source_previews.application import SourcePreviewsService
from services.knowledge_fs.sources.adapters import (
    RemoteSourcesGateway,
    RemoteSyncPolicyRevisions,
    SourceImportReimports,
)
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess, CapabilityWorkspaceAccess
from services.knowledge_fs.space_members.adapters import ControlPlaneSpaceMembers
from services.knowledge_fs.space_members.contracts import SpaceMemberRecords
from services.knowledge_fs.space_overview.adapters import AppBindingLinkedApps, RemoteSpaceOverviewGateway
from services.knowledge_fs.space_overview.application import SpaceOverviewService
from services.knowledge_fs.space_settings.adapters import RemoteSpaceSettingsGateway
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.spaces.adapters import (
    CeleryInitialSourceImports,
    ControlPlaneSpaceDirectory,
    ControlPlaneSpaceRecords,
    ControlPlaneSpaceTags,
    RemoteSpaceMetadataGateway,
)
from services.knowledge_fs.spaces.application import SpacesService
from services.knowledge_fs.tidy.adapters import RemoteTidyGateway
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.uploads.adapters import (
    AdoptingKnowledgeObjectStore,
    FeatureServiceUploadSizeLimits,
    FileScanUploadScanner,
    FileServiceStagedFileStore,
    RemoteUploadsGateway,
    RuntimeKnowledgeFSReadiness,
)
from services.knowledge_fs.uploads.application import UploadsService
from services.knowledge_fs_capability import create_configured_knowledge_fs_capability_issuer


@dataclass(frozen=True, slots=True)
class KnowledgeFSServices:
    load_runtime: Callable[[], KnowledgeFSRuntime]
    image_reader: QueryImageReader
    app_bindings: AppBindingRecords
    capability_keys: PublicKeySource
    document_detail: DocumentDetailService
    documents: DocumentsService
    quality: QualityService
    retrieval: RetrievalService
    source_imports: SourceImportsService
    source_previews: SourcePreviewsService
    sources: SourcesService
    space_members: SpaceMemberRecords
    space_overview: SpaceOverviewService
    space_settings: SpaceSettingsService
    spaces: SpacesService
    tidy: TidyService
    uploads: UploadsService
    preview_jobs: KnowledgeFSInitialSourcePreviewJobService
    initial_sources: InitialSourceImportService
    upgrade_runner: KnowledgeFSUpgradeRunner
    upgrade_reconciler: KnowledgeFSUpgradeDocumentReconciler
    cleanup_upgrade_files: Callable[[], int]


def _control_store(database_client: sessionmaker[Session]) -> SQLAlchemyControlSpaceCommands:
    return SQLAlchemyControlSpaceCommands(
        database_client,
        SQLKnowledgeFSWorkspaceMemberPort(),
        KnowledgeFSRevocationCommandProducer(),
        on_transition=partial(record_transition_metric, get_knowledge_fs_operational_metrics()),
    )


def build_control_space_management(database_client: sessionmaker[Session]) -> KnowledgeFSControlSpaceManagementService:
    return KnowledgeFSControlSpaceManagementService(_control_store(database_client))


def _space_commands(
    database_client: sessionmaker[Session],
) -> tuple[SQLAlchemyControlSpaceCommands, KnowledgeFSControlSpaceCommandService]:
    store = _control_store(database_client)
    return store, KnowledgeFSControlSpaceCommandService(store, ApiTokenCache.invalidate_by_tenant)


def build_control_space_commands(database_client: sessionmaker[Session]) -> KnowledgeFSControlSpaceCommandService:
    return _space_commands(database_client)[1]


def build_orphan_reconciler(
    database_client: sessionmaker[Session], remote: KnowledgeFSLifecycleRemotePort
) -> KnowledgeFSOrphanReconciler:
    store, commands = _space_commands(database_client)
    return KnowledgeFSOrphanReconciler(store, remote, commands)


def build_knowledge_fs_services(
    *,
    database_client: sessionmaker[Session],
    files: UploadFileCreator,
    upgrade_store: SQLAlchemyUpgradeRepository,
    credentials: DataSourceCredentials,
    active_member_role: Callable[[str, str], str | None],
) -> KnowledgeFSServices:
    """Wire the use cases without touching the KnowledgeFS deployment settings.

    The capability issuer and the remote client are resolved on each call, so a deployment
    without KnowledgeFS configured starts normally and fails only the requests that need it.
    """

    def load_runtime() -> KnowledgeFSRuntime:
        return get_knowledge_fs_runtime(database_client)

    space_access = CapabilitySpaceAccess(load_issuer=lambda: load_runtime().broker)
    query_image_files = SQLAlchemyQueryImageFileRepository(
        session_maker=database_client, file_access=DatabaseFileAccessController()
    )
    remote = KnowledgeFSRemoteCalls(load_remote=lambda: load_runtime().remote)
    file_remote = KnowledgeFSFileRemoteCalls(load_remote=lambda: load_runtime().remote)
    object_storage = KnowledgeFSObjectStorageService()
    policy_revisions = RemoteSyncPolicyRevisions(remote=remote)
    source_imports = SourceImportsService(
        space_access=space_access,
        gateway=RemoteSourceImportsGateway(remote=remote),
        policy_revisions=policy_revisions,
        finisher=CeleryImportFinisher(),
    )
    staged = SQLAlchemyStagedUploadRepository(session_maker=database_client, storage=storage)
    uploads = UploadsService(
        space_access=space_access,
        gateway=RemoteUploadsGateway(remote=remote, files=file_remote),
        staged_uploads=staged,
        files=FileServiceStagedFileStore(files=files),
        scanner=FileScanUploadScanner(load_scans=lambda: FileScanService(database_client)),
        objects=AdoptingKnowledgeObjectStore(object_storage=object_storage),
        admission=DEFAULT_KNOWLEDGE_FS_BUFFERED_UPLOAD_ADMISSION,
        size_limits=FeatureServiceUploadSizeLimits(
            knowledge_file_size_limit=FeatureService.get_knowledge_file_size_limit
        ),
        readiness=RuntimeKnowledgeFSReadiness(load_runtime=load_runtime),
        clock=utc_now,
    )
    documents = DocumentsService(
        space_access=space_access,
        gateway=RemoteDocumentsGateway(remote=remote),
        files=StorageDocumentFileStore(downloads=KnowledgeFSDownloadService(object_storage=object_storage)),
    )
    space_store, commands = _space_commands(database_client)
    preview = KnowledgeFSInitialSourcePreviewService(credentials.store, credentials.actor)
    initial_sources = InitialSourceImportService(
        load_facade=lambda: load_runtime().facade,
        credentials=credentials.store,
        account=SQLAlchemyAccountRepository(database_client).get,
        space=space_store.initial_source_space,
    )
    spaces = SpacesService(
        directory=ControlPlaneSpaceDirectory(
            load_catalog=lambda: load_runtime().product,
            load_permissions=DifyKnowledgeFSProductRBACPort,
        ),
        records=ControlPlaneSpaceRecords(
            load_commands=lambda: commands,
            load_control_plane=lambda: load_runtime().control_plane,
        ),
        space_access=space_access,
        metadata=RemoteSpaceMetadataGateway(remote=remote),
        tags=ControlPlaneSpaceTags(load_tags=lambda: load_runtime().space_tags),
        initial_sources=CeleryInitialSourceImports(),
    )
    return KnowledgeFSServices(
        image_reader=QueryImageReader(
            files=query_image_files, load_stream=storage.load_stream, signing_key=dify_config.SECRET_KEY
        ),
        load_runtime=load_runtime,
        preview_jobs=KnowledgeFSInitialSourcePreviewJobService(preview, active_member_role),
        initial_sources=initial_sources,
        upgrade_runner=KnowledgeFSUpgradeRunner(
            upgrade_store,
            access=lambda: load_runtime().control_plane,
            import_source=initial_sources.submit_for_upgrade,
            import_state=lambda context, space, run: (
                source_imports.get_workflow(context=context, control_space_id=space, run_id=run).state
            ),
            read_upload=storage.load,
            resolve_snapshot=resolve_snapshot_configuration,
            uploads=uploads,
            documents=documents,
            spaces=spaces,
        ),
        upgrade_reconciler=KnowledgeFSUpgradeDocumentReconciler(upgrade_store),
        cleanup_upgrade_files=partial(
            cleanup_deferred_upgrade_files,
            SQLAlchemyUpgradeFileCleanup(
                database_client,
                build_upload_file_reclaimer(
                    session_factory=database_client, files=UploadFileRepository(session_factory=database_client)
                ),
                storage.delete,
            ),
        ),
        capability_keys=ConfiguredPublicKeySource(
            load_issuer=lambda: create_configured_knowledge_fs_capability_issuer(
                audit=SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor(database_client)
            )
        ),
        app_bindings=ManagedAppBindings(load_management=lambda: load_runtime().app_bindings),
        document_detail=DocumentDetailService(
            space_access=space_access,
            gateway=RemoteDocumentDetailGateway(remote=remote),
            assets=ObjectStorageDocumentAssetStore(object_storage=object_storage),
        ),
        documents=documents,
        quality=QualityService(
            space_access=space_access,
            gateway=RemoteQualityGateway(remote=remote),
            query_image_previews=UploadedQueryImagePreviews(files=query_image_files),
        ),
        retrieval=RetrievalService(
            space_access=space_access,
            gateway=RemoteRetrievalGateway(remote=remote),
            streams=RemoteRetrievalStreams(load_remote=lambda: load_runtime().remote),
            query_images=UploadedQueryImageReferences(files=query_image_files),
            query_image_previews=UploadedQueryImagePreviews(files=query_image_files),
        ),
        source_imports=source_imports,
        source_previews=SourcePreviewsService(
            previews=PluginDatasourcePreviews(load_engine=lambda: preview),
            workspace_access=CapabilityWorkspaceAccess(load_issuer=lambda: load_runtime().broker),
            jobs=RemotePreviewJobsGateway(remote=remote),
        ),
        sources=SourcesService(
            space_access=space_access,
            gateway=RemoteSourcesGateway(remote=remote),
            policy_revisions=policy_revisions,
            reimports=SourceImportReimports(source_imports=source_imports),
        ),
        space_members=ControlPlaneSpaceMembers(load_control_plane=lambda: load_runtime().control_plane),
        space_overview=SpaceOverviewService(
            space_access=space_access,
            gateway=RemoteSpaceOverviewGateway(remote=remote),
            linked_apps=AppBindingLinkedApps(load_counter=lambda: load_runtime().app_bindings),
        ),
        space_settings=SpaceSettingsService(
            space_access=space_access, gateway=RemoteSpaceSettingsGateway(remote=remote)
        ),
        spaces=spaces,
        tidy=TidyService(space_access=space_access, gateway=RemoteTidyGateway(remote=remote)),
        uploads=uploads,
    )
