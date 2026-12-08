"""Composition root for the Agent Knowledge Base (KnowledgeFS) console use cases."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_storage import storage
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from services.feature_service import FeatureService
from services.file_scan import FileScanService
from services.file_service import UploadFileCreator
from services.knowledge_fs.buffered_upload_admission import DEFAULT_KNOWLEDGE_FS_BUFFERED_UPLOAD_ADMISSION
from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.knowledge_fs.sources.adapters import FacadeSourceReimports, RemoteSourcesGateway
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.space_settings.adapters import RemoteSpaceSettingsGateway
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.tidy.adapters import RemoteTidyGateway
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.uploads.adapters import (
    AdoptingKnowledgeObjectStore,
    FeatureServiceUploadSizeLimits,
    FileScanUploadScanner,
    FileServiceStagedFileStore,
    RemoteUploadsGateway,
)
from services.knowledge_fs.uploads.application import UploadsService


@dataclass(frozen=True, slots=True)
class KnowledgeFSServices:
    document_detail: DocumentDetailService
    documents: DocumentsService
    quality: QualityService
    sources: SourcesService
    space_settings: SpaceSettingsService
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
    return KnowledgeFSServices(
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
            query_image_previews=UploadedQueryImagePreviews(),
        ),
        sources=SourcesService(
            space_access=space_access,
            gateway=RemoteSourcesGateway(remote=remote),
            reimports=FacadeSourceReimports(load_facade=lambda: get_knowledge_fs_runtime(database_client).facade),
        ),
        space_settings=SpaceSettingsService(
            space_access=space_access, gateway=RemoteSpaceSettingsGateway(remote=remote)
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
            clock=_utc_now,
        ),
    )
