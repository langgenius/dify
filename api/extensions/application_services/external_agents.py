"""Composition root for External Agent control, execution, files and observations."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from celery import current_app as celery_app
from sqlalchemy.orm import Session, sessionmaker

from adapters.external_agents.call_usage import MetadataCallUsageProof
from adapters.external_agents.files import DifyFileAdapter, RemoteFileRequester
from adapters.external_agents.gateway import A2AGateway
from adapters.external_agents.runtime_io import ExternalOutputNormalizer, ExternalRequestPartsBuilder
from adapters.external_agents.secret_codec import WorkspaceExternalSecretCodec
from adapters.external_agents.transport import BoundedTransport, SSRFRequester
from adapters.external_agents.workflow_wake import DifyExternalWorkflowWake
from configs import dify_config
from extensions.ext_storage import storage
from libs.uuid_utils import uuidv7
from machinery.context import RequestContext
from repositories.external_agents.asset_repository import ExternalAssetRepository
from repositories.external_agents.file_lifecycle_repository import ExternalFileLifecycleRepository
from repositories.external_agents.observability_repository import (
    ConnectionTraceSecretReader,
    DatabaseExternalObservationAccess,
    DatabaseTemporaryTestFileRemover,
    ExistingProviderTraceSender,
    ExternalObservabilityRepository,
)
from repositories.external_agents.runtime_repository import ExternalRuntimeRepository
from services.external_agents.contracts import ExternalAgentLimits
from services.external_agents.execution_usage import ExternalExecutionUsageQuery
from services.external_agents.file_profile import FILE_MODES, FileLimits, supported_input_file_types
from services.external_agents.invocation_service import ExternalInvocationService
from services.external_agents.observability import (
    ExternalObservabilityService,
    ExternalObservationAccess,
    InvocationObservationOwner,
    MonitoringScope,
    ObservationAccessDeniedError,
)
from services.external_agents.retention import ExternalRetentionService
from services.external_agents.runtime_contracts import RuntimeClock, RuntimeSettings
from services.external_agents.traceability import TraceabilityNormalizer, TraceLimits
from services.external_agents.tracing_config import ExternalTraceDeliveryService
from services.file_service import FileService
from services.tracing.adapters import WorkspaceTracingSecretCipher
from services.tracing.egress import SSRFEgress
from services.tracing.providers import ProviderConfigCodec
from services.tracing.registry import EntryPointTraceProviderCatalog

if TYPE_CHECKING:
    from extensions.application_services.rbac import RBACServices
    from extensions.application_services.tracing import TracingServices
    from repositories.workspace.workspace_repository import WorkspaceRepository
    from services.agent_calls.external_contracts import ExternalCallTransport
    from services.agent_calls.files import ExternalCallFileWriter
    from services.external_agents.agent_call_trace import ExternalCallInternalTrace
    from services.external_agents.asset_service import ExternalAssetService
    from services.external_agents.test_file_access import ExternalTestFileAccessService
    from services.external_agents.test_service import ExternalTestService
    from services.external_agents.tracing_config import ExternalTracingConfigService
    from services.external_agents.workflow_binding_service import ExternalWorkflowBindingService

logger = logging.getLogger(__name__)


class _Clock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class _Ids:
    def new_id(self) -> str:
        return str(uuidv7())


def _resume(workflow_run_id: str) -> None:
    from tasks.app_generate import resume_app_execution

    resume_app_execution.apply_async(kwargs={"payload": {"workflow_run_id": workflow_run_id}})


def _resume_from_worker(workflow_run_id: str) -> None:
    """Publish the existing resume contract without importing the workflow executor."""
    from tasks.workflow_execution_contract import RESUME_APP_EXECUTION_TASK, WORKFLOW_BASED_APP_EXECUTION_QUEUE

    celery_app.send_task(
        RESUME_APP_EXECUTION_TASK,
        kwargs={"payload": {"workflow_run_id": workflow_run_id}},
        queue=WORKFLOW_BASED_APP_EXECUTION_QUEUE,
    )


@dataclass(frozen=True, slots=True)
class ExternalAgentServices:
    enabled: bool
    assets: ExternalAssetService
    tests: ExternalTestService
    test_file_access: ExternalTestFileAccessService
    bindings: ExternalWorkflowBindingService
    runtime: ExternalInvocationService
    repository: ExternalRuntimeRepository
    call_transport: ExternalCallTransport
    call_internal_trace: ExternalCallInternalTrace
    call_facts: ExternalObservabilityRepository
    execution_usage: ExternalExecutionUsageQuery
    clock: RuntimeClock
    observability: ExternalObservabilityService
    tracing_configs: ExternalTracingConfigService
    trace_delivery: ExternalTraceDeliveryService
    retention: ExternalRetentionService
    settings: RuntimeSettings
    limits: ExternalAgentLimits
    file_limits: FileLimits

    @property
    def capabilities(self) -> dict:
        return {
            "enabled": self.enabled,
            "protocol": "a2a-1.0.1",
            "transport": "HTTP+JSON",
            "authentication": ("none", "bearer"),
            "input_file_modes": tuple(sorted(FILE_MODES)),
            "input_file_types": tuple(asdict(value) for value in supported_input_file_types(tuple(FILE_MODES))),
            "limits": {**asdict(self.limits), "files": asdict(self.file_limits)},
        }

    def capabilities_for(self, context: RequestContext, *, agent_id: str | None) -> dict:
        """Present the deployment profile or an admitted Agent's effective file subset.

        The no-Agent response retains its existing MIME modes. Supplying an
        Agent invokes the same detail permission/visibility gate and only
        intersects its saved defaults; no network or business task is started.
        """
        result = self.capabilities
        if agent_id is not None:
            types = self.assets.input_file_types(context, agent_id)
            result["input_file_modes"] = tuple(value.media_type for value in types)
            result["input_file_types"] = tuple(asdict(value) for value in types)
        return result

    def enqueue(self) -> None:
        """Wake this capability's dedicated consumer without activating legacy cleanup.

        Commands are already durable before publication. Broker failure leaves
        them available to the control queue's periodic sweep; it never authorizes a
        second business Send or requires consuming unrelated retention work.
        """
        try:
            celery_app.send_task(
                "tasks.external_agent_task.drain_external_commands",
                queue=dify_config.external_agents_control_queue,
                expires=30,
            )
        except Exception:
            # Durable Commands are the source of truth; beat recovers a missed wakeup.
            logger.warning("External Agent command wakeup could not reach the broker")


@dataclass(frozen=True, slots=True)
class ExternalAgentTaskServices:
    """The four capabilities consumed by durable Celery tasks, not the HTTP graph."""

    runtime: ExternalInvocationService
    repository: ExternalRuntimeRepository
    retention: ExternalRetentionService
    trace_delivery: ExternalTraceDeliveryService


@dataclass(frozen=True, slots=True)
class _RuntimeComponents:
    tasks: ExternalAgentTaskServices
    clock: _Clock
    ids: _Ids
    codec: WorkspaceExternalSecretCodec
    assets: ExternalAssetRepository
    limits: ExternalAgentLimits
    file_limits: FileLimits
    settings: RuntimeSettings
    gateway: A2AGateway
    remote: BoundedTransport
    temporary_copies: DatabaseTemporaryTestFileRemover
    observations: ExternalObservabilityRepository
    observation_service: ExternalObservabilityService


class _TaskObservationAccess:
    """No Console identity is admitted by the worker's application context.

    Internal observation writes independently revalidate their durable owner
    chain. Any accidental public read/manage operation must fail closed rather
    than grant permission or construct unrelated membership services.
    """

    def trace_read(self, context: RequestContext, owner: InvocationObservationOwner) -> None:
        raise ObservationAccessDeniedError("External observation requires Console admission.")

    def monitor(self, context: RequestContext, agent_id: str) -> MonitoringScope:
        raise ObservationAccessDeniedError("External observation requires Console admission.")

    def manage(self, context: RequestContext, agent_id: str) -> None:
        raise ObservationAccessDeniedError("External observation requires Console admission.")


def _build_runtime(
    *,
    sessions: sessionmaker[Session],
    files: FileService,
    observation_access: ExternalObservationAccess,
    enqueue_resume: Callable[[str], None],
) -> _RuntimeComponents:
    """Compose one process-local runtime used by both the API and native task child.

    Both roots share the exact gateway, file, SQL, observation and lease policies.
    The worker app exposes only durable task services, with no public admission.
    """
    clock, ids = _Clock(), _Ids()
    codec = WorkspaceExternalSecretCodec()
    assets = ExternalAssetRepository(session_factory=sessions)
    limits = ExternalAgentLimits(
        logical_budget_seconds=min(
            dify_config.EXTERNAL_AGENTS_LOGICAL_BUDGET_SECONDS, dify_config.WORKFLOW_MAX_EXECUTION_TIME
        ),
        connect_timeout_seconds=dify_config.EXTERNAL_AGENTS_HTTP_CONNECT_SECONDS,
        request_timeout_seconds=dify_config.EXTERNAL_AGENTS_HTTP_TIMEOUT_SECONDS,
        sse_window_seconds=dify_config.EXTERNAL_AGENTS_SSE_WINDOW_SECONDS,
        poll_interval_seconds=dify_config.EXTERNAL_AGENTS_POLL_SECONDS,
        cancellation_window_seconds=dify_config.EXTERNAL_AGENTS_CANCEL_WINDOW_SECONDS,
        tracking_seconds=dify_config.EXTERNAL_AGENTS_TRACKING_SECONDS,
        max_background_queries=dify_config.EXTERNAL_AGENTS_BACKGROUND_MAX_QUERIES,
        workspace_query_concurrency=dify_config.EXTERNAL_AGENTS_WORKSPACE_QUERY_CONCURRENCY,
        endpoint_query_concurrency=dify_config.EXTERNAL_AGENTS_ENDPOINT_QUERY_CONCURRENCY,
        query_defer_seconds=dify_config.EXTERNAL_AGENTS_QUERY_DEFER_SECONDS,
    )
    file_limits = FileLimits(
        max_files=min(dify_config.EXTERNAL_AGENTS_MAX_FILES, dify_config.UPLOAD_FILE_BATCH_LIMIT),
        max_document_bytes=min(
            dify_config.EXTERNAL_AGENTS_DOCUMENT_BYTES, dify_config.UPLOAD_FILE_SIZE_LIMIT * 1024**2
        ),
        max_image_bytes=min(
            dify_config.EXTERNAL_AGENTS_IMAGE_BYTES, dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT * 1024**2
        ),
        max_total_bytes=dify_config.EXTERNAL_AGENTS_TOTAL_FILE_BYTES,
    )
    settings = RuntimeSettings(
        admission_enabled=dify_config.EXTERNAL_AGENTS_ENABLED,
        logical_budget_seconds=limits.logical_budget_seconds,
        io_timeout_seconds=limits.request_timeout_seconds,
        sse_window_seconds=limits.sse_window_seconds,
        poll_interval_seconds=limits.poll_interval_seconds,
        cancellation_window_seconds=limits.cancellation_window_seconds,
        tracking_seconds=limits.tracking_seconds,
        background_initial_interval_seconds=dify_config.EXTERNAL_AGENTS_BACKGROUND_INITIAL_SECONDS,
        background_max_interval_seconds=dify_config.EXTERNAL_AGENTS_BACKGROUND_MAX_SECONDS,
        background_max_queries=limits.max_background_queries,
        workspace_query_concurrency=limits.workspace_query_concurrency,
        endpoint_query_concurrency=limits.endpoint_query_concurrency,
        query_defer_seconds=limits.query_defer_seconds,
    )
    transport_settings = {
        "max_concurrent_io": dify_config.EXTERNAL_AGENTS_IO_CONCURRENCY,
        "connect_timeout_seconds": limits.connect_timeout_seconds,
        "request_timeout_seconds": limits.request_timeout_seconds,
    }
    gateway = A2AGateway(BoundedTransport(SSRFRequester(), **transport_settings), credential_decoder=codec)
    remote = BoundedTransport(RemoteFileRequester(), **transport_settings)
    temporary_copies = DatabaseTemporaryTestFileRemover(sessions=sessions, storage=storage)
    file_adapter = DifyFileAdapter(
        sessions=sessions,
        storage=storage,
        files=files,
        lifecycle=ExternalFileLifecycleRepository(sessions=sessions),
        copies=temporary_copies,
        remote_transport=remote,
        limits=file_limits,
    )
    trace_limits = TraceLimits()
    observations = ExternalObservabilityRepository(sessions=sessions, limits=trace_limits)
    observation_service = ExternalObservabilityService(
        store=observations,
        access=observation_access,
        normalizer=TraceabilityNormalizer(trace_limits),
        secrets=ConnectionTraceSecretReader(sessions=sessions, codec=codec),
    )
    trace_delivery = ExternalTraceDeliveryService(
        store=observations,
        access=observation_access,
        clock=clock.now,
        secrets=ConnectionTraceSecretReader(sessions=sessions, codec=codec),
        limits=trace_limits,
        sender=ExistingProviderTraceSender(
            providers=EntryPointTraceProviderCatalog(),
            codec=ProviderConfigCodec(WorkspaceTracingSecretCipher()),
            egress=SSRFEgress(),
        ),
    )
    normalizer = ExternalOutputNormalizer(
        files=file_adapter,
        observations=observation_service,
        usage_proof=MetadataCallUsageProof(),
        limits=file_limits,
        trace_delivery=trace_delivery,
        now=clock.now,
        max_variable_bytes=dify_config.MAX_VARIABLE_SIZE,
    )
    repository = ExternalRuntimeRepository(sessions, settings)
    runtime = ExternalInvocationService(
        store=repository,
        connections=repository,
        gateway=gateway,
        inputs=ExternalRequestPartsBuilder(
            assets=assets,
            files=file_adapter,
            limits=file_limits,
            trace_delivery=trace_delivery,
            now=clock.now,
            max_variable_bytes=dify_config.MAX_VARIABLE_SIZE,
        ),
        outputs=normalizer,
        observer=normalizer,
        wake=DifyExternalWorkflowWake(
            sessions=sessions, enqueue_resume=enqueue_resume, usage=observations, files=files, now=clock.now
        ),
        clock=clock,
        ids=ids,
        settings=settings,
    )
    return _RuntimeComponents(
        tasks=ExternalAgentTaskServices(
            runtime=runtime,
            repository=repository,
            trace_delivery=trace_delivery,
            retention=ExternalRetentionService(store=observations, files=temporary_copies),
        ),
        clock=clock,
        ids=ids,
        codec=codec,
        assets=assets,
        limits=limits,
        file_limits=file_limits,
        settings=settings,
        gateway=gateway,
        remote=remote,
        temporary_copies=temporary_copies,
        observations=observations,
        observation_service=observation_service,
    )


def build_external_agent_task_services(
    *, sessions: sessionmaker[Session], files: FileService
) -> ExternalAgentTaskServices:
    """Build only the durable runtime; all native dependencies belong to this process."""
    return _build_runtime(
        sessions=sessions, files=files, observation_access=_TaskObservationAccess(), enqueue_resume=_resume_from_worker
    ).tasks


def build_external_agent_services(
    *,
    sessions: sessionmaker[Session],
    workspaces: WorkspaceRepository,
    rbac: RBACServices,
    tracing: TracingServices,
    files: FileService,
    call_files: ExternalCallFileWriter | None = None,
) -> ExternalAgentServices:
    """Compose the public control plane and delegated Calls on the shared durable runtime."""
    from adapters.external_agents.agent_call import ExternalAgentCallAdapter
    from adapters.external_agents.control_adapters import DifyExternalIconURLs, WorkspaceExternalAssetAccess
    from adapters.external_agents.test_file_urls import DifyTestFileURLSigner
    from adapters.external_agents.test_files import ExternalTestFileUpload
    from adapters.external_agents.workflow_access import ExternalWorkflowBindingAccess
    from repositories.external_agents.test_file_access_repository import ExternalTestFileAccessRepository
    from repositories.external_agents.test_file_repository import ExternalTestFileRepository
    from repositories.external_agents.workflow_bindings import ExternalWorkflowBindingRepository
    from services.external_agents.agent_call_trace import ExternalCallInternalTrace
    from services.external_agents.asset_service import ExternalAssetService
    from services.external_agents.test_file_access import ExternalTestFileAccessService
    from services.external_agents.test_service import ExternalTestService
    from services.external_agents.tracing_config import ExternalTracingConfigService
    from services.external_agents.workflow_binding_service import ExternalWorkflowBindingService

    access = WorkspaceExternalAssetAccess(
        workspaces=workspaces, permissions=rbac.members, rbac_enabled=dify_config.RBAC_ENABLED
    )
    observation_access = DatabaseExternalObservationAccess(sessions=sessions, assets=access, permissions=rbac.members)
    components = _build_runtime(
        sessions=sessions,
        files=files,
        observation_access=observation_access,
        enqueue_resume=_resume,
    )
    clock, ids, codec, assets = components.clock, components.ids, components.codec, components.assets
    limits, file_limits, settings = components.limits, components.file_limits, components.settings
    runtime, repository = components.tasks.runtime, components.tasks.repository
    observations, observation_service = components.observations, components.observation_service
    gateway, remote, temporary_copies = components.gateway, components.remote, components.temporary_copies
    trace_delivery = components.tasks.trace_delivery
    return ExternalAgentServices(
        enabled=dify_config.EXTERNAL_AGENTS_ENABLED,
        test_file_access=ExternalTestFileAccessService(
            store=ExternalTestFileAccessRepository(sessions=sessions, clock=clock.now),
            access=access,
            signer=DifyTestFileURLSigner(
                secret_key=dify_config.SECRET_KEY,
                base_url=dify_config.FILES_URL,
                signature_ttl_seconds=dify_config.FILES_ACCESS_TIMEOUT,
                clock=clock.now,
            ),
        ),
        bindings=ExternalWorkflowBindingService(
            store=ExternalWorkflowBindingRepository(sessions=sessions),
            access=access,
            workflows=ExternalWorkflowBindingAccess(),
        ),
        assets=ExternalAssetService(
            store=assets,
            access=access,
            permissions=access,
            reference_access=observation_access,
            icons=DifyExternalIconURLs(),
            gateway=gateway,
            secrets=codec,
            clock=clock.now,
            new_id=ids.new_id,
            limits=limits,
        ),
        tests=ExternalTestService(
            assets=assets,
            access=access,
            runtime=runtime,
            statistics=observations,
            clock=clock,
            files=ExternalTestFileRepository(sessions=sessions, limits=file_limits),
            uploads=ExternalTestFileUpload(files=files, copies=temporary_copies, remote=remote, limits=file_limits),
            limits=file_limits,
            max_variable_bytes=dify_config.MAX_VARIABLE_SIZE,
        ),
        runtime=runtime,
        repository=repository,
        call_transport=ExternalAgentCallAdapter(
            repository=repository,
            observations=observation_service,
            gateway=gateway,
            now=clock.now,
            io_timeout_seconds=settings.io_timeout_seconds,
            sse_window_seconds=settings.sse_window_seconds,
            max_payload_bytes=dify_config.MAX_VARIABLE_SIZE,
            call_files=call_files,
            file_transport=BoundedTransport(
                SSRFRequester(),
                max_concurrent_io=dify_config.EXTERNAL_AGENTS_IO_CONCURRENCY,
                connect_timeout_seconds=limits.connect_timeout_seconds,
                request_timeout_seconds=limits.request_timeout_seconds,
            )
            if call_files is not None
            else None,
            file_limits=file_limits,
        ),
        call_internal_trace=ExternalCallInternalTrace(store=observations, access=observation_access),
        call_facts=observations,
        execution_usage=observations,
        clock=clock,
        observability=observation_service,
        tracing_configs=ExternalTracingConfigService(
            store=observations, access=observation_access, provider=tracing.provider_configs
        ),
        trace_delivery=trace_delivery,
        retention=components.tasks.retention,
        settings=settings,
        limits=limits,
        file_limits=file_limits,
    )
