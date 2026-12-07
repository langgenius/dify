"""Composition root for the Agent Knowledge Base (KnowledgeFS) console use cases."""

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.query_image_previews.adapters import UploadedQueryImagePreviews
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.space_settings.adapters import RemoteSpaceSettingsGateway
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.tidy.adapters import RemoteTidyGateway
from services.knowledge_fs.tidy.application import TidyService


@dataclass(frozen=True, slots=True)
class KnowledgeFSServices:
    document_detail: DocumentDetailService
    documents: DocumentsService
    quality: QualityService
    space_settings: SpaceSettingsService
    tidy: TidyService


def build_knowledge_fs_services(*, database_client: sessionmaker[Session]) -> KnowledgeFSServices:
    """Wire the use cases without touching the KnowledgeFS deployment settings.

    The capability issuer and the remote client are resolved on each call, so a deployment
    without KnowledgeFS configured starts normally and fails only the requests that need it.
    """
    space_access = CapabilitySpaceAccess(load_issuer=lambda: get_knowledge_fs_runtime(database_client).broker)
    remote = KnowledgeFSRemoteCalls(load_remote=lambda: get_knowledge_fs_runtime(database_client).remote)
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
        space_settings=SpaceSettingsService(
            space_access=space_access, gateway=RemoteSpaceSettingsGateway(remote=remote)
        ),
        tidy=TidyService(space_access=space_access, gateway=RemoteTidyGateway(remote=remote)),
    )
