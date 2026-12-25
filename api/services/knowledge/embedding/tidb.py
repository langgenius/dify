"""Resolve tenant-owned TiDB clusters for both datasets and KnowledgeFS.

Claim an existing idle cluster before provisioning. Persist a reservation before
the cloud request, so retries and concurrent requests cannot create a second
cluster. SQL transactions never span a cloud request. An ambiguous create result
keeps its reservation for reconciliation instead of issuing another paid create.
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import batched
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import LockError

from configs import dify_config
from extensions.ext_redis import redis_client
from models.enums import TidbAuthBindingStatus
from providers.vdb.contracts import VectorConnection


class TidbBindingUnavailableError(Exception):
    """Safe error message; never include cloud responses or credentials."""


class TidbBindingPendingError(TidbBindingUnavailableError):
    """The same cluster is being initialized; retry without provisioning again."""


@dataclass(frozen=True, slots=True)
class TidbBinding:
    id: str
    tenant_id: str | None
    cluster_id: str
    cluster_name: str
    active: bool
    status: TidbAuthBindingStatus
    account: str
    password: str = field(repr=False)
    qdrant_endpoint: str | None


DEFAULT_CLUSTER_BATCH_SIZE = 20


class ProvisionedTidbCluster(BaseModel):
    model_config = ConfigDict(frozen=True)

    cluster_id: str
    cluster_name: str
    account: str
    password: str = Field(repr=False)
    qdrant_endpoint: str | None = None


class ClusterBatchCreator(Protocol):
    def __call__(
        self,
        *,
        batch_size: int,
        project_id: str,
        api_url: str,
        iam_url: str,
        public_key: str,
        private_key: str,
        region: str,
    ) -> Sequence[ProvisionedTidbCluster]: ...


def _create_tidb_cluster_batch(
    *,
    batch_size: int,
    project_id: str,
    api_url: str,
    iam_url: str,
    public_key: str,
    private_key: str,
    region: str,
) -> list[ProvisionedTidbCluster]:
    from dify_vdb_tidb_on_qdrant.tidb_service import TidbService

    raw_clusters = TidbService.batch_create_tidb_serverless_cluster(
        batch_size=batch_size,
        project_id=project_id,
        api_url=api_url,
        iam_url=iam_url,
        public_key=public_key,
        private_key=private_key,
        region=region,
    )
    return [ProvisionedTidbCluster.model_validate(cluster) for cluster in raw_clusters]


class TidbBindingRepository(Protocol):
    def get(self, tenant_id: str) -> TidbBinding | None: ...
    def claim_or_reserve(
        self, tenant_id: str, *, allow_global_endpoint: bool, configured: bool
    ) -> tuple[TidbBinding, bool]: ...
    def record_cluster(self, binding: TidbBinding, cluster_id: str) -> None: ...
    def fail_reservation(self, binding: TidbBinding) -> None: ...
    def activate(self, binding: TidbBinding, *, account: str, endpoint: str) -> TidbBinding: ...
    def pending(self) -> dict[str, str | None]: ...
    def update_idle(self, ready: Mapping[str, tuple[str, str | None]]) -> None: ...
    def idle_count(self) -> int: ...
    def add_idle(self, clusters: Sequence[ProvisionedTidbCluster]) -> None: ...


def _cloud_configured() -> bool:
    return (
        all(
            (
                dify_config.TIDB_PROJECT_ID,
                dify_config.TIDB_API_URL,
                dify_config.TIDB_PUBLIC_KEY,
                dify_config.TIDB_PRIVATE_KEY,
                dify_config.TIDB_REGION,
            )
        )
        and dify_config.TIDB_SPEND_LIMIT is not None
        and dify_config.TIDB_SPEND_LIMIT >= 0
    )


class TidbBindingService:
    def __init__(self, store: TidbBindingRepository) -> None:
        self._store = store

    def refresh_idle(self) -> None:
        from dify_vdb_tidb_on_qdrant.tidb_service import TidbService

        for batch in batched(self._store.pending().items(), 20, strict=False):
            ready = TidbService.batch_get_ready_clusters(
                dict(batch),
                dify_config.TIDB_API_URL or "",
                dify_config.TIDB_PUBLIC_KEY or "",
                dify_config.TIDB_PRIVATE_KEY or "",
            )
            if ready:
                self._store.update_idle(ready)

    def replenish_idle(
        self,
        target: int,
        *,
        batch_size: int = DEFAULT_CLUSTER_BATCH_SIZE,
        cluster_creator: ClusterBatchCreator = _create_tidb_cluster_batch,
    ) -> None:
        while self._store.idle_count() < target:
            clusters = cluster_creator(
                batch_size=batch_size,
                project_id=dify_config.TIDB_PROJECT_ID or "",
                api_url=dify_config.TIDB_API_URL or "",
                iam_url=dify_config.TIDB_IAM_API_URL or "",
                public_key=dify_config.TIDB_PUBLIC_KEY or "",
                private_key=dify_config.TIDB_PRIVATE_KEY or "",
                region=dify_config.TIDB_REGION or "",
            )
            if not clusters:
                return
            self._store.add_idle(clusters)

    def vector_connection(self, tenant_id: str) -> VectorConnection:
        """Classic indexing waits for readiness. KnowledgeFS retries asynchronously."""
        deadline = time.monotonic() + 900
        while True:
            try:
                binding = self.resolve(tenant_id, allow_create=True)
                return VectorConnection(
                    endpoint=binding.qdrant_endpoint or dify_config.TIDB_ON_QDRANT_URL or "",
                    api_key=f"{binding.account}:{binding.password}",
                )
            except TidbBindingPendingError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(5)

    def _start_cluster(self, binding: TidbBinding) -> None:
        from dify_vdb_tidb_on_qdrant.tidb_service import TidbService

        try:
            cluster_id = TidbService.start_tidb_serverless_cluster(
                project_id=dify_config.TIDB_PROJECT_ID or "",
                api_url=dify_config.TIDB_API_URL or "",
                public_key=dify_config.TIDB_PUBLIC_KEY or "",
                private_key=dify_config.TIDB_PRIVATE_KEY or "",
                region=dify_config.TIDB_REGION or "",
                display_name=binding.cluster_name,
                password=binding.password,
            )
            self._store.record_cluster(binding, cluster_id)
        except Exception:
            # Keep the tenant and generated name/password even if the cloud response
            # or SQL acknowledgement was lost. Never reissue this create on retry.
            self._store.fail_reservation(binding)
            raise TidbBindingUnavailableError("TiDB cluster creation needs administrator reconciliation") from None

    def _ready_or_refresh(self, binding: TidbBinding) -> TidbBinding:
        if not binding.active:
            raise TidbBindingUnavailableError("Dify workspace vector backend binding is inactive")
        if binding.status == TidbAuthBindingStatus.FAILED:
            raise TidbBindingUnavailableError("TiDB cluster creation needs administrator reconciliation")
        if binding.status == TidbAuthBindingStatus.ACTIVE:
            if (
                not (binding.qdrant_endpoint or dify_config.TIDB_ON_QDRANT_URL)
                or not binding.account
                or not binding.password
            ):
                raise TidbBindingUnavailableError("Dify workspace vector backend binding is incomplete")
            return binding
        if not binding.cluster_id:
            raise TidbBindingPendingError("Dify workspace vector backend is being provisioned")
        if not _cloud_configured():
            raise TidbBindingUnavailableError("TiDB cluster provisioning is not configured")
        from dify_vdb_tidb_on_qdrant.tidb_service import TidbService

        try:
            cluster = TidbService.get_tidb_serverless_cluster(
                dify_config.TIDB_API_URL or "",
                dify_config.TIDB_PUBLIC_KEY or "",
                dify_config.TIDB_PRIVATE_KEY or "",
                binding.cluster_id,
            )
        except Exception:
            raise TidbBindingPendingError("TiDB cluster readiness could not yet be confirmed") from None
        if not isinstance(cluster, dict):
            raise TidbBindingPendingError("TiDB cluster readiness response is incomplete")
        endpoint = TidbService.extract_qdrant_endpoint(cluster)
        prefix = cluster.get("userPrefix")
        if cluster.get("state") != "ACTIVE" or not isinstance(prefix, str) or not prefix or not endpoint:
            raise TidbBindingPendingError("Dify workspace vector backend is being provisioned")
        return self._store.activate(binding, account=f"{prefix}.root", endpoint=endpoint)

    def resolve(self, tenant_id: str, *, allow_create: bool) -> TidbBinding:
        """Read a binding; allocation requires the caller's explicit allow_create."""
        binding = self._store.get(tenant_id)
        if binding is not None:
            return self._ready_or_refresh(binding)
        if not allow_create:
            raise TidbBindingUnavailableError("Dify workspace has no active vector backend binding")
        try:
            # Cloud create is one bounded request; readiness polling happens outside
            # this lock. Durable reservations outlive the lease or caller disconnect.
            with redis_client.lock("create_tidb_serverless_cluster_lock", timeout=90, blocking_timeout=5):
                binding, created = self._store.claim_or_reserve(
                    tenant_id,
                    allow_global_endpoint=bool(dify_config.TIDB_ON_QDRANT_URL),
                    configured=_cloud_configured(),
                )
                if created:
                    self._start_cluster(binding)
        except LockError:
            raise TidbBindingPendingError("Dify workspace vector backend allocation is in progress") from None
        if created:
            raise TidbBindingPendingError("Dify workspace vector backend is being provisioned")
        return self._ready_or_refresh(binding)
