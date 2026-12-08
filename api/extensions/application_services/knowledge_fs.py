"""Composition root for the Agent Knowledge Base (KnowledgeFS) console use cases."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from repositories.sqlalchemy_knowledge_fs_capability_issuance_auditor import (
    SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor,
)
from services.feature_service import FeatureService
from services.file_scan import FileScanService
from services.file_service import UploadFileCreator
from services.knowledge_agent import fetch_client_metadata
from services.knowledge_agent.components import build_knowledge_agent_components
from services.knowledge_agent.contracts import utcnow
from services.knowledge_agent.grants import KnowledgeAgentGrantConsole
from services.knowledge_agent.spaces import SQLKnowledgeAgentSpacePort
from services.knowledge_fs.agent_access.adapters import KnowledgeAgentConnections, KnowledgeAgentConsent
from services.knowledge_fs.agent_access.application import AgentAccessService
from services.knowledge_fs.app_bindings.adapters import ManagedAppBindings
from services.knowledge_fs.app_bindings.application import AppBindingsService
from services.knowledge_fs.buffered_upload_admission import DEFAULT_KNOWLEDGE_FS_BUFFERED_UPLOAD_ADMISSION
from services.knowledge_fs.capability_keys.adapters import ConfiguredPublicKeySource
from services.knowledge_fs.capability_keys.contracts import PublicKeySource
from services.knowledge_fs.control_space_commands import KnowledgeFSControlSpaceCommandService
from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.initial_source_preview import KnowledgeFSInitialSourcePreviewService
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval.adapters import (
    RemoteRetrievalGateway,
    RemoteRetrievalStreams,
    UploadedQueryImageReferences,
)
from services.knowledge_fs.retrieval.application import RetrievalService
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.knowledge_fs.source_imports.adapters import CeleryImportFinisher, RemoteSourceImportsGateway
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.source_previews.adapters import PluginDatasourcePreviews, RemotePreviewJobsGateway
from services.knowledge_fs.source_previews.application import SourcePreviewsService
from services.knowledge_fs.sources.adapters import RemoteSourcesGateway, SourceImportReimports
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess, CapabilityWorkspaceAccess
from services.knowledge_fs.space_members.adapters import ControlPlaneSpaceMembers
from services.knowledge_fs.space_members.application import SpaceMembersService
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
    agent_access: AgentAccessService
    app_bindings: AppBindingsService
    capability_keys: PublicKeySource
    document_detail: DocumentDetailService
    documents: DocumentsService
    quality: QualityService
    retrieval: RetrievalService
    source_imports: SourceImportsService
    source_previews: SourcePreviewsService
    sources: SourcesService
    space_members: SpaceMembersService
    space_overview: SpaceOverviewService
    space_settings: SpaceSettingsService
    spaces: SpacesService
    tidy: TidyService
    uploads: UploadsService


def _utc_now() -> datetime:
    return datetime.now(UTC)


def build_knowledge_fs_services(
    *, database_client: sessionmaker[Session], files: UploadFileCreator
) -> KnowledgeFSServices:
    """Wire the use cases without touching the KnowledgeFS deployment settings.

    The capability issuer and the remote client are resolved on each call, so a deployment
    without KnowledgeFS configured starts normally and fails only the requests that need it.
    """
    space_access = CapabilitySpaceAccess(load_issuer=lambda: get_knowledge_fs_runtime(database_client).broker)
    remote = KnowledgeFSRemoteCalls(load_remote=lambda: get_knowledge_fs_runtime(database_client).remote)
    file_remote = KnowledgeFSFileRemoteCalls(load_remote=lambda: get_knowledge_fs_runtime(database_client).remote)
    object_storage = KnowledgeFSObjectStorageService()
    source_imports = SourceImportsService(
        space_access=space_access,
        gateway=RemoteSourceImportsGateway(remote=remote),
        finisher=CeleryImportFinisher(),
    )
    return KnowledgeFSServices(
        agent_access=_agent_access(database_client=database_client),
        capability_keys=ConfiguredPublicKeySource(
            load_issuer=lambda: create_configured_knowledge_fs_capability_issuer(
                audit=SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor(database_client)
            )
        ),
        app_bindings=AppBindingsService(
            records=ManagedAppBindings(load_management=lambda: get_knowledge_fs_runtime(database_client).app_bindings)
        ),
        document_detail=DocumentDetailService(
            space_access=space_access,
            gateway=RemoteDocumentDetailGateway(remote=remote),
            assets=ObjectStorageDocumentAssetStore(object_storage=object_storage),
        ),
        documents=DocumentsService(
            space_access=space_access,
            gateway=RemoteDocumentsGateway(remote=remote),
            files=StorageDocumentFileStore(downloads=KnowledgeFSDownloadService(object_storage=object_storage)),
        ),
        quality=QualityService(
            space_access=space_access,
            gateway=RemoteQualityGateway(remote=remote),
            query_image_previews=UploadedQueryImagePreviews(session_maker=database_client),
        ),
        retrieval=RetrievalService(
            space_access=space_access,
            gateway=RemoteRetrievalGateway(remote=remote),
            streams=RemoteRetrievalStreams(load_remote=lambda: get_knowledge_fs_runtime(database_client).remote),
            query_images=UploadedQueryImageReferences(session_maker=database_client),
            query_image_previews=UploadedQueryImagePreviews(session_maker=database_client),
        ),
        source_imports=source_imports,
        source_previews=SourcePreviewsService(
            previews=PluginDatasourcePreviews(
                load_engine=lambda: KnowledgeFSInitialSourcePreviewService(database_client)
            ),
            workspace_access=CapabilityWorkspaceAccess(
                load_issuer=lambda: get_knowledge_fs_runtime(database_client).broker
            ),
            jobs=RemotePreviewJobsGateway(remote=remote),
        ),
        sources=SourcesService(
            space_access=space_access,
            gateway=RemoteSourcesGateway(remote=remote),
            reimports=SourceImportReimports(source_imports=source_imports),
        ),
        space_members=SpaceMembersService(
            records=ControlPlaneSpaceMembers(
                load_control_plane=lambda: get_knowledge_fs_runtime(database_client).control_plane
            )
        ),
        space_overview=SpaceOverviewService(
            space_access=space_access,
            gateway=RemoteSpaceOverviewGateway(remote=remote),
            linked_apps=AppBindingLinkedApps(
                load_counter=lambda: get_knowledge_fs_runtime(database_client).app_bindings
            ),
        ),
        space_settings=SpaceSettingsService(
            space_access=space_access, gateway=RemoteSpaceSettingsGateway(remote=remote)
        ),
        spaces=SpacesService(
            directory=ControlPlaneSpaceDirectory(
                load_catalog=lambda: get_knowledge_fs_runtime(database_client).product,
                load_permissions=DifyKnowledgeFSProductRBACPort,
            ),
            records=ControlPlaneSpaceRecords(
                load_commands=lambda: KnowledgeFSControlSpaceCommandService(database_client),
                load_control_plane=lambda: get_knowledge_fs_runtime(database_client).control_plane,
            ),
            space_access=space_access,
            metadata=RemoteSpaceMetadataGateway(remote=remote),
            tags=ControlPlaneSpaceTags(load_tags=lambda: get_knowledge_fs_runtime(database_client).space_tags),
            initial_sources=CeleryInitialSourceImports(),
        ),
        tidy=TidyService(space_access=space_access, gateway=RemoteTidyGateway(remote=remote)),
        uploads=UploadsService(
            space_access=space_access,
            gateway=RemoteUploadsGateway(remote=remote, files=file_remote),
            staged_uploads=SQLAlchemyStagedUploadRepository(session_maker=database_client, storage=storage),
            files=FileServiceStagedFileStore(files=files),
            scanner=FileScanUploadScanner(load_scans=lambda: FileScanService(database_client)),
            objects=AdoptingKnowledgeObjectStore(object_storage=object_storage),
            admission=DEFAULT_KNOWLEDGE_FS_BUFFERED_UPLOAD_ADMISSION,
            size_limits=FeatureServiceUploadSizeLimits(
                knowledge_file_size_limit=FeatureService.get_knowledge_file_size_limit
            ),
            readiness=RuntimeKnowledgeFSReadiness(load_runtime=lambda: get_knowledge_fs_runtime(database_client)),
            clock=_utc_now,
        ),
    )


def _agent_access(*, database_client: sessionmaker[Session]) -> AgentAccessService:
    """The console's connection and consent use cases over the knowledge-agent records and Redis."""
    components = build_knowledge_agent_components(
        session_maker=database_client,
        redis_client=redis_client,
        spaces=SQLKnowledgeAgentSpacePort(database_client),
        fetch_client_metadata=fetch_client_metadata,
        enabled=lambda: bool(dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED),
        clock=utcnow,
    )
    return AgentAccessService(
        connections=KnowledgeAgentConnections(
            grants=KnowledgeAgentGrantConsole(
                session_maker=database_client, tokens=components.tokens, policy=components.policy, clock=utcnow
            )
        ),
        consent=KnowledgeAgentConsent(server=components.authorization),
    )
