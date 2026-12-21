"""Composition root for the independent KnowledgeFS product services."""

from __future__ import annotations

from threading import Lock
from typing import NamedTuple

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.file_access import DatabaseFileAccessController
from extensions.ext_storage import storage
from repositories.knowledge_fs.access import SQLAlchemyControlSpaceAccess, SQLKnowledgeFSWorkspaceMemberPort
from repositories.knowledge_fs.app_bindings import SQLAlchemyAppBindings, SQLKnowledgeFSAppCatalog
from repositories.knowledge_fs.authorization import SQLAlchemyKnowledgeFSAuthorization
from repositories.knowledge_fs.product_spaces import SQLAlchemyProductSpaces
from repositories.knowledge_fs.query_image_file_repository import SQLAlchemyQueryImageFileRepository
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from repositories.sqlalchemy_knowledge_fs_capability_issuance_auditor import (
    SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor,
)
from services.knowledge_fs.app_admission_service import KnowledgeFSAppAdmissionService
from services.knowledge_fs.app_binding_management import (
    KnowledgeFSAppBindingManagementService,
)
from services.knowledge_fs.app_execution_capability import KnowledgeFSAppExecutionCapabilityService
from services.knowledge_fs.batch_capability import KnowledgeFSBatchCapabilityBroker
from services.knowledge_fs.capability_broker import KnowledgeFSCapabilityBroker
from services.knowledge_fs.control_plane_service import KnowledgeFSControlPlaneService
from services.knowledge_fs.cutover import KnowledgeFSWorkspaceCutoverService
from services.knowledge_fs.cutover_runtime_gate import SQLKnowledgeFSWorkspaceRuntimeGate
from services.knowledge_fs.data_facade import KnowledgeFSDataFacade
from services.knowledge_fs.greenfield_initializer import KnowledgeFSWorkspaceGreenfieldInitializer
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort
from services.knowledge_fs.product_remote import KnowledgeFSOperationUnavailableError, KnowledgeFSProductRemotePort
from services.knowledge_fs.product_remote_http import HTTPKnowledgeFSProductRemoteClient
from services.knowledge_fs.product_service import KnowledgeFSProductService
from services.knowledge_fs.query_images import QueryImageReader
from services.knowledge_fs.remote_registry import get_knowledge_fs_lifecycle_remote
from services.knowledge_fs.service_api_authorization import KnowledgeFSServiceApiAuthorizationService
from services.knowledge_fs.service_query_image_upload import ServiceQueryImages
from services.knowledge_fs.space_tag_service import KnowledgeFSSpaceTagService
from services.knowledge_fs_capability import create_configured_knowledge_fs_capability_issuer


class KnowledgeFSRuntime(NamedTuple):
    app_admission: KnowledgeFSAppAdmissionService
    app_bindings: KnowledgeFSAppBindingManagementService
    binding_store: SQLAlchemyAppBindings
    app_capabilities: KnowledgeFSAppExecutionCapabilityService
    broker: KnowledgeFSCapabilityBroker
    control_plane: KnowledgeFSControlPlaneService
    service_api_authorization: KnowledgeFSServiceApiAuthorizationService
    image_reader: QueryImageReader
    query_images: ServiceQueryImages
    facade: KnowledgeFSDataFacade
    product: KnowledgeFSProductService
    remote: KnowledgeFSProductRemotePort
    space_tags: KnowledgeFSSpaceTagService


_runtime_cache_lock = Lock()
_runtime_cache: tuple[sessionmaker[Session], KnowledgeFSRuntime] | None = None


def get_knowledge_fs_runtime(session_maker: sessionmaker[Session]) -> KnowledgeFSRuntime:
    """Reuse the process runtime so request handling never reparses the signing key."""
    global _runtime_cache

    cached = _runtime_cache
    if cached is not None and cached[0] is session_maker:
        return cached[1]

    with _runtime_cache_lock:
        cached = _runtime_cache
        if cached is not None and cached[0] is session_maker:
            return cached[1]
        runtime = create_knowledge_fs_runtime(session_maker)
        _runtime_cache = (session_maker, runtime)
        return runtime


def create_knowledge_fs_runtime(session_maker: sessionmaker[Session]) -> KnowledgeFSRuntime:
    base_url = dify_config.KNOWLEDGE_FS_BASE_URL
    if base_url is None:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS integration is not configured")
    rbac = DifyKnowledgeFSProductRBACPort()
    remote = HTTPKnowledgeFSProductRemoteClient(
        base_url=base_url,
        timeout_seconds=dify_config.KNOWLEDGE_FS_TIMEOUT_SECONDS,
        retrieval_test_timeout_seconds=dify_config.KNOWLEDGE_FS_RETRIEVAL_TEST_TIMEOUT_SECONDS,
        max_response_bytes=dify_config.KNOWLEDGE_FS_PRODUCT_MAX_RESPONSE_BYTES,
    )
    issuer = create_configured_knowledge_fs_capability_issuer(
        audit=SQLAlchemyKnowledgeFSCapabilityIssuanceAuditor(session_maker)
    )
    greenfield_cutover = KnowledgeFSWorkspaceCutoverService(
        session_maker,
        remote_factory=get_knowledge_fs_lifecycle_remote,
    )
    greenfield_initializer = KnowledgeFSWorkspaceGreenfieldInitializer(
        session_maker,
        cutover=greenfield_cutover,
    )
    cutover_gate = SQLKnowledgeFSWorkspaceRuntimeGate(
        session_maker,
        initializer=greenfield_initializer,
    )
    authorization = SQLAlchemyKnowledgeFSAuthorization(session_maker)
    batch_capabilities = KnowledgeFSBatchCapabilityBroker(
        authorization,
        cutover_gate=cutover_gate,
        issuer=issuer,
    )
    product_spaces = SQLAlchemyProductSpaces(session_maker)
    product = KnowledgeFSProductService(
        product_spaces,
        batch_capabilities=batch_capabilities,
        cutover_gate=cutover_gate,
        remote=remote,
        rbac=rbac,
    )
    revocations = KnowledgeFSRevocationCommandProducer()
    control_plane = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(session_maker, SQLKnowledgeFSWorkspaceMemberPort(), revocations),
        product=product,
    )
    broker = KnowledgeFSCapabilityBroker(
        authorization,
        cutover_gate=cutover_gate,
        product=product,
        issuer=issuer,
    )
    image_files = SQLAlchemyQueryImageFileRepository(
        session_maker=session_maker, file_access=DatabaseFileAccessController()
    )
    query_images = ServiceQueryImages(
        files=image_files,
        storage=storage,
        storage_type=dify_config.STORAGE_TYPE,
    )
    facade = KnowledgeFSDataFacade(broker=broker, remote=remote, validate_query_images=query_images.validate_references)
    service_api_authorization = KnowledgeFSServiceApiAuthorizationService(authorization)
    app_admission = KnowledgeFSAppAdmissionService(authorization)
    binding_store = SQLAlchemyAppBindings(session_maker, apps=SQLKnowledgeFSAppCatalog(), revocations=revocations)
    return KnowledgeFSRuntime(
        app_admission=app_admission,
        app_bindings=KnowledgeFSAppBindingManagementService(binding_store, product=product),
        binding_store=binding_store,
        app_capabilities=KnowledgeFSAppExecutionCapabilityService(
            admission=app_admission,
            broker=broker,
            remote=remote,
        ),
        broker=broker,
        control_plane=control_plane,
        service_api_authorization=service_api_authorization,
        image_reader=QueryImageReader(
            files=image_files, load_stream=storage.load_stream, signing_key=dify_config.SECRET_KEY
        ),
        query_images=query_images,
        facade=facade,
        product=product,
        remote=remote,
        space_tags=KnowledgeFSSpaceTagService(product_spaces, product=product),
    )


__all__ = ["KnowledgeFSRuntime", "create_knowledge_fs_runtime", "get_knowledge_fs_runtime"]
