"""Initialize and sync RBAC access for resources that auto-include workspace members."""

import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from celery import shared_task
from sqlalchemy import select

from configs import dify_config
from core.db.session_factory import session_factory
from models import Agent, App, Dataset, TenantAccountJoin, TenantAccountRole
from services.enterprise import rbac_service as enterprise_rbac_service
from services.rbac import contracts as rbac_contracts

logger = logging.getLogger(__name__)

APP_RBAC_ACCOUNT_POLICY_BATCH_SIZE = 500
APP_RBAC_DEFAULT_ACCESS_POLICY_ID = "default"
APP_RBAC_QUEUE = "app_rbac"
APP_RBAC_RESOURCE_CONFIG_BATCH_SIZE = 500
APP_RBAC_MEMBER_APPEND_BATCH_SIZE = 500


def _owner_account_id(tenant_id: str) -> str | None:
    with session_factory.create_session() as session:
        return session.scalar(
            select(TenantAccountJoin.account_id)
            .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
            .order_by(TenantAccountJoin.id.asc())
            .limit(1)
        )


@dataclass(frozen=True)
class _WhitelistResourceKind[ItemT]:
    resource_type: rbac_contracts.RBACResourceType
    model: type[App] | type[Dataset] | type[Agent]
    get_policy_key: Callable[[], str]
    whitelist: Callable[[str, str, str], rbac_contracts.ResourceWhitelist]
    build_item: Callable[[str, Sequence[str], str], ItemT]
    append_members: Callable[[str, str | None, Sequence[ItemT]], None]

    def iter_id_batches(self, tenant_id: str, batch_size: int) -> Iterator[list[str]]:
        """Yield resource ids in ascending batches, closing each batch's session before yielding.

        Callers call the RBAC service between batches, so no database connection is held across a yield.
        """
        last_id: str | None = None
        while True:
            stmt = (
                select(self.model.id)
                .where(self.model.tenant_id == tenant_id)
                .order_by(self.model.id.asc())
                .limit(batch_size)
            )
            if last_id:
                stmt = stmt.where(self.model.id > last_id)
            with session_factory.create_session() as session:
                ids = list(session.scalars(stmt).all())
            if not ids:
                return
            yield ids
            last_id = ids[-1]

    def append_member(
        self,
        tenant_id: str,
        actor_account_id: str,
        resource_ids: list[str],
        member_account_id: str,
        policy_id: str,
        *,
        preserve_existing: bool,
    ) -> None:
        """Grant access on a batch of workspace resources, optionally skipping existing members.

        Whitelist read failures propagate before any write to the batch.
        """
        items = [
            self.build_item(resource_id, [member_account_id], policy_id)
            for resource_id in resource_ids
            if not preserve_existing
            or member_account_id not in self.whitelist(tenant_id, actor_account_id, resource_id).account_ids
        ]
        if items:
            self.append_members(tenant_id, actor_account_id, items)

    def append_member_batch(
        self,
        tenant_id: str,
        actor_account_id: str,
        resource_id: str,
        member_account_ids: Sequence[str],
        policy_id: str,
    ) -> None:
        """Grant the resolved policy to the given workspace members on one resource."""
        self.append_members(
            tenant_id,
            actor_account_id,
            [self.build_item(resource_id, member_account_ids, policy_id)],
        )


_WHITELIST_RESOURCE_KINDS = (
    _WhitelistResourceKind(
        resource_type=rbac_contracts.RBACResourceType.APP,
        model=App,
        get_policy_key=lambda: dify_config.RBAC_AUTO_INCLUDE_APP_ACCESS_POLICY_KEY,
        whitelist=lambda tenant_id, account_id, app_id: enterprise_rbac_service.RBACService.AppAccess.whitelist(
            tenant_id, account_id, app_id
        ),
        build_item=lambda app_id, account_ids, policy_id: rbac_contracts.AppendAppWhitelistMembersBatchItem(
            app_id=app_id, account_ids=list(account_ids), policy_id=policy_id
        ),
        append_members=lambda tenant_id, account_id, data: (
            enterprise_rbac_service.RBACService.AppAccess.append_whitelist_members_batch(
                tenant_id=tenant_id, account_id=account_id, data=data
            )
        ),
    ),
    _WhitelistResourceKind(
        resource_type=rbac_contracts.RBACResourceType.DATASET,
        model=Dataset,
        get_policy_key=lambda: dify_config.RBAC_AUTO_INCLUDE_DATASET_ACCESS_POLICY_KEY,
        whitelist=lambda tenant_id, account_id, dataset_id: enterprise_rbac_service.RBACService.DatasetAccess.whitelist(
            tenant_id, account_id, dataset_id
        ),
        build_item=lambda dataset_id, account_ids, policy_id: rbac_contracts.AppendDatasetWhitelistMembersBatchItem(
            dataset_id=dataset_id, account_ids=list(account_ids), policy_id=policy_id
        ),
        append_members=lambda tenant_id, account_id, data: (
            enterprise_rbac_service.RBACService.DatasetAccess.append_whitelist_members_batch(
                tenant_id=tenant_id, account_id=account_id, data=data
            )
        ),
    ),
    _WhitelistResourceKind(
        resource_type=rbac_contracts.RBACResourceType.AGENT,
        model=Agent,
        get_policy_key=lambda: dify_config.RBAC_AUTO_INCLUDE_AGENT_ACCESS_POLICY_KEY,
        whitelist=lambda tenant_id, account_id, agent_id: enterprise_rbac_service.RBACService.AgentAccess.whitelist(
            tenant_id, account_id, agent_id
        ),
        build_item=lambda agent_id, account_ids, policy_id: rbac_contracts.AppendAgentWhitelistMembersBatchItem(
            agent_id=agent_id, account_ids=list(account_ids), policy_id=policy_id
        ),
        append_members=lambda tenant_id, account_id, data: (
            enterprise_rbac_service.RBACService.AgentAccess.append_whitelist_members_batch(
                tenant_id=tenant_id, account_id=account_id, data=data
            )
        ),
    ),
)
_WHITELIST_RESOURCE_KIND_BY_TYPE = {kind.resource_type: kind for kind in _WHITELIST_RESOURCE_KINDS}


def _resolve_auto_include_policy_id(
    tenant_id: str, actor_account_id: str, resource_type: rbac_contracts.RBACResourceType, policy_key: str
) -> str:
    """Resolve a policy key in the actor's workspace or fall back to the default policy.

    The default key needs no lookup. Missing keys and failed lookups log a warning.
    """
    if policy_key == APP_RBAC_DEFAULT_ACCESS_POLICY_ID:
        return APP_RBAC_DEFAULT_ACCESS_POLICY_ID

    page_number = total_pages = 1
    try:
        while page_number <= total_pages:
            policies = enterprise_rbac_service.RBACService.AccessPolicies.list(
                tenant_id,
                actor_account_id,
                resource_type=resource_type,
                options=rbac_contracts.ListOption(page_number=page_number),
            )
            for policy in policies.data:
                if policy.policy_key == policy_key:
                    return policy.id
            total_pages = policies.pagination.total_pages if policies.pagination else page_number
            page_number += 1
    except Exception:
        logger.warning(
            "Failed to look up auto-include RBAC policy, using default: tenant_id=%s resource_type=%s policy_key=%s",
            tenant_id,
            resource_type,
            policy_key,
            exc_info=True,
        )
    else:
        logger.warning(
            "Auto-include RBAC policy not found, using default: tenant_id=%s resource_type=%s policy_key=%s",
            tenant_id,
            resource_type,
            policy_key,
        )
    return APP_RBAC_DEFAULT_ACCESS_POLICY_ID


def _iter_resource_config_batches(
    tenant_id: str,
    batch_size: int,
) -> Iterator[list[rbac_contracts.ResourceWhitelistConfigResource]]:
    for kind in _WHITELIST_RESOURCE_KINDS:
        for ids in kind.iter_id_batches(tenant_id, batch_size):
            yield [
                rbac_contracts.ResourceWhitelistConfigResource(
                    resource_type=kind.resource_type, resource_id=resource_id
                )
                for resource_id in ids
            ]


def _chunks[T](items: list[T], chunk_size: int) -> Iterator[list[T]]:
    for index in range(0, len(items), chunk_size):
        yield items[index : index + chunk_size]


def _resolve_target_resource(
    resource_ids: dict[rbac_contracts.RBACResourceType, str | None],
) -> tuple[_WhitelistResourceKind, str]:
    provided = [(resource_type, rid) for resource_type, rid in resource_ids.items() if rid is not None]
    if len(provided) != 1:
        given = ", ".join(sorted(resource_type.value for resource_type, _ in provided)) or "none"
        raise ValueError(f"exactly one of app_id, dataset_id, agent_id must be given, got: {given}")
    resource_type, resource_id = provided[0]
    return _WHITELIST_RESOURCE_KIND_BY_TYPE[resource_type], resource_id


@shared_task(queue=APP_RBAC_QUEUE, bind=True, max_retries=3, default_retry_delay=60)
def initialize_created_app_rbac_access_task(
    self,
    tenant_id: str,
    account_id: str,
    app_id: str | None = None,
    dataset_id: str | None = None,
    agent_id: str | None = None,
) -> None:
    """Grant the auto-include policy on one app, dataset or agent to workspace members.

    The resource scope is persisted before queueing. A configured policy key preserves
    members already on the whitelist, even when lookup falls back to the default policy.
    Whitelist read and append failures trigger a retry.
    """
    if not dify_config.RBAC_ENABLED:
        return

    kind, resource_id = _resolve_target_resource(
        {
            rbac_contracts.RBACResourceType.APP: app_id,
            rbac_contracts.RBACResourceType.DATASET: dataset_id,
            rbac_contracts.RBACResourceType.AGENT: agent_id,
        }
    )

    from extensions.ext_application_services import application_services

    try:
        policy_key = kind.get_policy_key()
        policy_id = _resolve_auto_include_policy_id(tenant_id, account_id, kind.resource_type, policy_key)
        existing_account_ids = (
            set(kind.whitelist(tenant_id, account_id, resource_id).account_ids)
            if policy_key != APP_RBAC_DEFAULT_ACCESS_POLICY_ID
            else None
        )
        for account_ids in application_services().workspaces.management.iter_member_account_id_batches(
            tenant_id,
            APP_RBAC_ACCOUNT_POLICY_BATCH_SIZE,
        ):
            if existing_account_ids is not None:
                account_ids = tuple(member_id for member_id in account_ids if member_id not in existing_account_ids)
            if account_ids:
                kind.append_member_batch(tenant_id, account_id, resource_id, account_ids, policy_id)
    except Exception as exc:
        logger.exception(
            "Failed to initialize RBAC access; retrying: tenant_id=%s resource_type=%s resource_id=%s attempt=%s",
            tenant_id,
            kind.resource_type.value,
            resource_id,
            self.request.retries + 1,
        )
        raise self.retry(exc=exc) from exc


@shared_task(queue=APP_RBAC_QUEUE, bind=True, max_retries=3, default_retry_delay=60)
def sync_joined_workspace_member_rbac_access_task(
    self,
    tenant_id: str,
    member_account_id: str,
    operator_account_id: str | None = None,
) -> None:
    """Grant a joined member access to resources that auto-include workspace members.

    A workspace actor must be supplied or have an owner available. A configured policy
    key preserves existing whitelist membership, and whitelist read and append failures
    trigger a retry.
    """
    if not dify_config.RBAC_ENABLED:
        return

    try:
        actor_account_id = operator_account_id or _owner_account_id(tenant_id)
        if actor_account_id is None:
            logger.warning(
                "Skipping joined member RBAC access sync because workspace owner was not found: tenant_id=%s member=%s",
                tenant_id,
                member_account_id,
            )
            return

        auto_included: dict[rbac_contracts.RBACResourceType, list[str]] = {
            kind.resource_type: [] for kind in _WHITELIST_RESOURCE_KINDS
        }
        for resources in _iter_resource_config_batches(tenant_id, APP_RBAC_RESOURCE_CONFIG_BATCH_SIZE):
            configs = enterprise_rbac_service.RBACService.ResourceWhitelistConfigs.batch_get(
                tenant_id=tenant_id,
                account_id=actor_account_id,
                resources=resources,
            )
            for config in configs.data:
                if not config.automatic_include_workspace_members:
                    continue
                ids = auto_included.get(config.resource_type)
                if ids is not None:
                    ids.append(config.resource_id)

        for resource_type, resource_ids in auto_included.items():
            if resource_ids:
                kind = _WHITELIST_RESOURCE_KIND_BY_TYPE[resource_type]
                policy_key = kind.get_policy_key()
                policy_id = _resolve_auto_include_policy_id(tenant_id, actor_account_id, resource_type, policy_key)
                for id_batch in _chunks(resource_ids, APP_RBAC_MEMBER_APPEND_BATCH_SIZE):
                    kind.append_member(
                        tenant_id,
                        actor_account_id,
                        id_batch,
                        member_account_id,
                        policy_id,
                        preserve_existing=policy_key != APP_RBAC_DEFAULT_ACCESS_POLICY_ID,
                    )
    except Exception as exc:
        logger.exception(
            "Failed to sync joined member RBAC access; retrying: tenant_id=%s member=%s attempt=%s",
            tenant_id,
            member_account_id,
            self.request.retries + 1,
        )
        raise self.retry(exc=exc) from exc
