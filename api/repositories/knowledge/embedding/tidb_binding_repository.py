"""Short transactions for tenant reservations and the idle TiDB pool."""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import func, literal, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Tenant
from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from services.knowledge.embedding.tidb import ProvisionedTidbCluster, TidbBinding, TidbBindingUnavailableError


def _snapshot(row: TidbAuthBinding) -> TidbBinding:
    return TidbBinding(
        id=row.id,
        tenant_id=row.tenant_id,
        cluster_id=row.cluster_id,
        cluster_name=row.cluster_name,
        active=row.active,
        status=row.status,
        account=row.account,
        password=row.password,
        qdrant_endpoint=row.qdrant_endpoint,
    )


def _tenant_binding(tenant_id: str):
    return select(TidbAuthBinding).where(TidbAuthBinding.tenant_id == tenant_id)


def _lock_reservation(session: Session, binding: TidbBinding) -> TidbAuthBinding | None:
    return session.scalar(
        select(TidbAuthBinding)
        .where(
            TidbAuthBinding.id == binding.id,
            TidbAuthBinding.tenant_id == binding.tenant_id,
            TidbAuthBinding.cluster_id == binding.cluster_id,
        )
        .with_for_update()
    )


def _pending():
    return select(TidbAuthBinding).where(
        TidbAuthBinding.active.is_(False), TidbAuthBinding.status == TidbAuthBindingStatus.CREATING
    )


class SQLAlchemyTidbBindingRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get(self, tenant_id: str) -> TidbBinding | None:
        with self._sessions() as session:
            row = session.scalars(_tenant_binding(tenant_id)).one_or_none()
            return _snapshot(row) if row else None

    def claim_or_reserve(
        self, tenant_id: str, *, allow_global_endpoint: bool, configured: bool
    ) -> tuple[TidbBinding, bool]:
        with self._sessions.begin() as session:
            binding = session.scalars(_tenant_binding(tenant_id)).one_or_none()
            if binding is not None:
                return _snapshot(binding), False
            if session.get(Tenant, tenant_id) is None:
                raise TidbBindingUnavailableError("Dify workspace does not exist")
            endpoint_available = or_(
                TidbAuthBinding.qdrant_endpoint.is_not(None) & (TidbAuthBinding.qdrant_endpoint != ""),
                literal(allow_global_endpoint),
            )
            binding = session.scalar(
                select(TidbAuthBinding)
                .where(
                    TidbAuthBinding.tenant_id.is_(None),
                    TidbAuthBinding.active.is_(False),
                    TidbAuthBinding.status == TidbAuthBindingStatus.ACTIVE,
                    TidbAuthBinding.account != "",
                    TidbAuthBinding.password != "",
                    endpoint_available,
                )
                .order_by(TidbAuthBinding.created_at, TidbAuthBinding.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if binding is not None:
                binding.tenant_id = tenant_id
                binding.active = True
                return _snapshot(binding), False
            if not configured:
                raise TidbBindingUnavailableError("TiDB cluster provisioning is not configured")
            binding = TidbAuthBinding(
                tenant_id=tenant_id,
                cluster_id="",
                cluster_name=uuid.uuid4().hex[:16],
                account="",
                password=uuid.uuid4().hex[:16],
                active=True,
                status=TidbAuthBindingStatus.CREATING,
            )
            session.add(binding)
            session.flush()
            return _snapshot(binding), True

    def record_cluster(self, binding: TidbBinding, cluster_id: str) -> None:
        with self._sessions.begin() as session:
            saved = _lock_reservation(session, binding)
            if saved is None or not saved.active or saved.cluster_id:
                raise TidbBindingUnavailableError("TiDB cluster reservation changed during provisioning")
            saved.cluster_id = cluster_id

    def fail_reservation(self, binding: TidbBinding) -> None:
        with self._sessions.begin() as session:
            saved = _lock_reservation(session, binding)
            if saved is not None and not saved.cluster_id:
                saved.status = TidbAuthBindingStatus.FAILED

    def activate(self, binding: TidbBinding, *, account: str, endpoint: str) -> TidbBinding:
        with self._sessions.begin() as session:
            saved = _lock_reservation(session, binding)
            if saved is None or not saved.active:
                raise TidbBindingUnavailableError("TiDB cluster binding changed during provisioning")
            saved.account = account
            saved.qdrant_endpoint = endpoint
            saved.status = TidbAuthBindingStatus.ACTIVE
            return _snapshot(saved)

    def pending(self) -> dict[str, str | None]:
        with self._sessions() as session:
            return {
                row.cluster_id: row.qdrant_endpoint
                for row in session.execute(
                    _pending().with_only_columns(TidbAuthBinding.cluster_id, TidbAuthBinding.qdrant_endpoint)
                )
            }

    def update_idle(self, ready: Mapping[str, tuple[str, str | None]]) -> None:
        with self._sessions.begin() as session:
            for row in session.scalars(_pending().where(TidbAuthBinding.cluster_id.in_(ready)).with_for_update()):
                row.account, endpoint = ready[row.cluster_id]
                row.qdrant_endpoint = row.qdrant_endpoint or endpoint
                if row.qdrant_endpoint:
                    row.status = TidbAuthBindingStatus.ACTIVE

    def idle_count(self) -> int:
        with self._sessions() as session:
            return session.scalar(select(func.count(TidbAuthBinding.id)).where(TidbAuthBinding.active.is_(False))) or 0

    def add_idle(self, clusters: Sequence[ProvisionedTidbCluster]) -> None:
        with self._sessions.begin() as session:
            session.add_all(
                TidbAuthBinding(
                    tenant_id=None,
                    cluster_id=item.cluster_id,
                    cluster_name=item.cluster_name,
                    account=item.account,
                    password=item.password,
                    qdrant_endpoint=item.qdrant_endpoint,
                    active=False,
                    status=TidbAuthBindingStatus.CREATING,
                )
                for item in clusters
            )
