from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import StrEnum
from itertools import batched
from typing import NotRequired, TypedDict

import click
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from core.db.session_factory import session_factory
from core.rbac import RBACResourceWhitelistScope
from models import (
    Agent,
    AgentStatus,
    App,
    Dataset,
    DatasetPermission,
    DatasetPermissionEnum,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
)
from services.enterprise.rbac_service import RBACService, sync_creator_access_policy_member_bindings
from services.rbac.contracts import (
    AgentRoleMigration,
    ListOption,
    RBACResourceType,
    ReplaceMemberBindings,
    ReplaceUserAccessPolicies,
)

_RBAC_DEFAULT_ACCESS_POLICY_ID = "default"
_RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE = 500

_AGENT_MIGRATION_STATE_LABEL = {
    False: "would change",
    True: "changed",
}

_LEGACY_ROLE_TO_BUILTIN_TAG = {
    TenantAccountRole.OWNER.value: "owner",
    TenantAccountRole.ADMIN.value: "admin",
    TenantAccountRole.EDITOR.value: "editor",
    TenantAccountRole.NORMAL.value: "normal",
    TenantAccountRole.DATASET_OPERATOR.value: "dataset_operator",
}


def _resolve_builtin_role_ids(tenant_id: str, operator_account_id: str) -> dict[str, str]:
    """Resolve every legacy workspace role to the current tenant's builtin RBAC role id.

    The migration replays the old `TenantAccountJoin.role` values onto the
    RBAC member-role binding API. Builtin RBAC roles are tenant-scoped and
    identified by runtime ids, so the command must look them up per tenant.
    """
    roles = RBACService.Roles.list(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        options=ListOption(page_number=1, results_per_page=100),
    ).data
    role_id_by_tag = {
        role.role_tag: role.id
        for role in roles
        if role.is_builtin and role.category == "global_system_default" and role.role_tag
    }
    resolved: dict[str, str] = {}
    for legacy_role, expected_builtin_tag in _LEGACY_ROLE_TO_BUILTIN_TAG.items():
        role_id = role_id_by_tag.get(expected_builtin_tag)
        if expected_builtin_tag == "dataset_operator" and not dify_config.DATASET_OPERATOR_ENABLED:
            continue
        if not role_id:
            raise ValueError(f"Builtin RBAC role not found for tenant={tenant_id}, legacy_role={legacy_role}")
        resolved[legacy_role] = role_id
    return resolved


def _resolve_builtin_role_id(tenant_id: str, operator_account_id: str, legacy_role: str) -> str:
    """Resolve a legacy workspace role to the current tenant's builtin RBAC role id.

    The migration replays the old `TenantAccountJoin.role` values onto the
    RBAC member-role binding API. Builtin RBAC roles are tenant-scoped and
    identified by runtime ids, so the command must look them up per tenant.
    """
    if legacy_role not in _LEGACY_ROLE_TO_BUILTIN_TAG:
        raise ValueError(f"Unsupported legacy workspace role: {legacy_role}")

    return _resolve_builtin_role_ids(tenant_id, operator_account_id)[legacy_role]


def _iter_tenant_ids(tenant_id: str | None, *, batch_size: int) -> Iterator[str]:
    if tenant_id:
        yield tenant_id
        return
    last_id: str | None = None
    while True:
        with session_factory.create_session() as session:
            stmt = select(Tenant.id).order_by(Tenant.id.asc()).limit(batch_size)
            if last_id is not None:
                stmt = stmt.where(Tenant.id > last_id)
            rows = session.execute(stmt).scalars().all()
        if not rows:
            return
        for row in rows:
            yield str(row)
        last_id = str(rows[-1])


def _emit_agent_migration_event(payload: dict[str, object]) -> None:
    click.echo(json.dumps(payload, sort_keys=True))


@dataclass(frozen=True)
class _AgentMigrationEventKind:
    event_stem: str
    include_tenant_id: bool = True

    @property
    def skipped(self) -> str:
        return f"{self.event_stem}_skipped"

    @property
    def failed(self) -> str:
        return f"{self.event_stem}_failed"

    def outcome(self, *, apply: bool) -> str:
        return f"{self.event_stem}_applied" if apply else f"{self.event_stem}_proposed_change"


_AGENT_ROLE_MIGRATION_EVENT_KIND = _AgentMigrationEventKind(event_stem="agent_manage_role_migration")
_AGENT_ROLE_TEMPLATE_MIGRATION_EVENT_KIND = _AgentMigrationEventKind(
    event_stem="agent_manage_role_template_migration", include_tenant_id=False
)
_AGENT_ACCESS_BOOTSTRAP_EVENT_KIND = _AgentMigrationEventKind(event_stem="agent_access_bootstrap")

_AGENT_BACKING_APP_SPECIFIC_WHITELIST_EVENT = "agent_backing_app_has_specific_whitelist"
_AGENT_ACCESS_BOOTSTRAP_MEMBER_SOURCE = "workspace_members"


class _AgentAccessBootstrapReason(StrEnum):
    ALREADY_INITIALIZED = "already_initialized"
    MISSING_WHITELIST_SCOPE = "missing_whitelist_scope"
    NO_CREATOR = "no_creator"


def _agent_manage_role_event(
    tenant_id: str | None,
    entry: AgentRoleMigration,
    *,
    apply: bool,
    kind: _AgentMigrationEventKind,
) -> dict[str, object]:
    base: dict[str, object] = {
        "dry_run": not apply,
        "role_id": entry.role_id,
        "role_name": entry.role_name,
    }
    if kind.include_tenant_id:
        base["tenant_id"] = tenant_id
    if entry.skipped:
        return {**base, "event": kind.skipped, "reason": entry.skipped}
    return {
        **base,
        "event": kind.outcome(apply=apply),
        "after": {
            "added_keys": entry.added_keys,
            "removed_keys": entry.removed_keys,
            "bound_policies": entry.bound_policies,
        },
    }


def _iter_tenant_member_batches(
    tenant_id: str | None,
    *,
    db_batch_size: int,
    api_batch_size: int,
) -> Iterator[tuple[str, str, list[tuple[str, str]]]]:
    """Yield legacy member roles in tenant-scoped API-sized batches.

    Rows are projected to primitive values and streamed from the database, so
    the command never materializes every TenantAccountJoin ORM object. The
    iterator only keeps one tenant's API-sized batches in memory while it
    finds that tenant's owner account.
    """
    with session_factory.create_session() as session:
        stmt = (
            select(TenantAccountJoin.tenant_id, TenantAccountJoin.account_id, TenantAccountJoin.role)
            .order_by(TenantAccountJoin.tenant_id.asc(), TenantAccountJoin.id.asc())
            .execution_options(yield_per=db_batch_size)
        )
        if tenant_id:
            stmt = stmt.where(TenantAccountJoin.tenant_id == tenant_id)

        current_tenant_id: str | None = None
        owner_account_id: str | None = None
        batches: list[list[tuple[str, str]]] = []
        batch: list[tuple[str, str]] = []

        def flush_current_tenant() -> Iterator[tuple[str, str, list[tuple[str, str]]]]:
            if current_tenant_id is None:
                return
            if batch:
                batches.append(batch.copy())
            if not owner_account_id:
                raise ValueError(f"Workspace owner not found for tenant={current_tenant_id}")
            for item in batches:
                yield current_tenant_id, owner_account_id, item

        for row in session.execute(stmt):
            workspace_id = str(row.tenant_id)
            if current_tenant_id is not None and workspace_id != current_tenant_id:
                yield from flush_current_tenant()
                owner_account_id = None
                batches = []
                batch = []
            current_tenant_id = workspace_id
            account_id = str(row.account_id)
            role = str(row.role)
            if role == TenantAccountRole.OWNER.value:
                owner_account_id = account_id
            batch.append((account_id, role))
            if len(batch) >= api_batch_size:
                batches.append(batch)
                batch = []

        yield from flush_current_tenant()


def _member_already_has_role(current_roles_by_account_id: dict[str, set[str]], account_id: str, role_id: str) -> bool:
    return current_roles_by_account_id.get(account_id) == {role_id}


def _replace_member_role(
    tenant_id: str,
    operator_account_id: str,
    member_account_id: str,
    role_id: str,
) -> str:
    RBACService.MemberRoles.replace(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        member_account_id=member_account_id,
        role_ids=[role_id],
    )
    return member_account_id


@click.command(
    "rbac-migrate-member-roles", help="Migrate legacy workspace member roles into RBAC member-role bindings."
)
@click.option("--tenant-id", help="Only migrate a single workspace.")
@click.option("--dry-run", is_flag=True, default=False, help="Preview the migration without writing RBAC bindings.")
@click.option("--db-batch-size", default=5000, show_default=True, help="Rows fetched per database batch.")
@click.option("--api-batch-size", default=200, show_default=True, help="Members checked per RBAC batch_get call.")
@click.option("--workers", default=1, show_default=True, help="Concurrent member role replace calls per tenant batch.")
def migrate_member_roles_to_rbac(
    tenant_id: str | None,
    dry_run: bool,
    db_batch_size: int,
    api_batch_size: int,
    workers: int,
) -> None:
    """Backfill RBAC member-role bindings from legacy `TenantAccountJoin.role` data.

    This is an offline migration command for workspaces that already have
    members in the legacy role model but need matching records in the RBAC
    member-role binding store.
    """
    click.echo(click.style("Starting RBAC member-role migration.", fg="green"))
    if workers < 1:
        raise click.BadParameter("workers must be >= 1", param_hint="--workers")

    tenant_count = 0
    scanned_count = 0
    skipped_count = 0
    migrated_count = 0
    current_tenant_id: str | None = None
    role_ids_by_legacy_role: dict[str, str] = {}

    for workspace_id, owner_account_id, batch in _iter_tenant_member_batches(
        tenant_id,
        db_batch_size=db_batch_size,
        api_batch_size=api_batch_size,
    ):
        scanned_count += len(batch)
        if workspace_id != current_tenant_id:
            tenant_count += 1
            current_tenant_id = workspace_id
            role_ids_by_legacy_role = _resolve_builtin_role_ids(workspace_id, owner_account_id)
            click.echo(f"tenant={workspace_id}")

        current_roles_by_account_id: dict[str, set[str]] = {}
        if not dry_run:
            current_roles = RBACService.MemberRoles.batch_get(
                tenant_id=workspace_id,
                account_id=owner_account_id,
                member_account_ids=[account_id for account_id, _ in batch],
            )
            current_roles_by_account_id = {item.account_id: {role.id for role in item.roles} for item in current_roles}

        replace_jobs: list[tuple[str, str]] = []
        for member_account_id, legacy_role in batch:
            resolved_role_id = role_ids_by_legacy_role.get(legacy_role)
            if not resolved_role_id:
                raise ValueError(f"Unsupported legacy workspace role: {legacy_role}")

            if dry_run:
                click.echo(
                    f"tenant={workspace_id} member={member_account_id} "
                    f"legacy_role={legacy_role} -> rbac_role_id={resolved_role_id}"
                )
                continue

            if _member_already_has_role(current_roles_by_account_id, member_account_id, resolved_role_id):
                skipped_count += 1
                continue

            replace_jobs.append((member_account_id, resolved_role_id))

        if replace_jobs:
            if workers == 1:
                for member_account_id, resolved_role_id in replace_jobs:
                    _replace_member_role(workspace_id, owner_account_id, member_account_id, resolved_role_id)
                    migrated_count += 1
            else:
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = [
                        executor.submit(
                            _replace_member_role,
                            workspace_id,
                            owner_account_id,
                            member_account_id,
                            resolved_role_id,
                        )
                        for member_account_id, resolved_role_id in replace_jobs
                    ]
                    for future in as_completed(futures):
                        future.result()
                        migrated_count += 1

        if scanned_count % 10000 == 0:
            click.echo(
                f"progress scanned={scanned_count} migrated={migrated_count} skipped={skipped_count}",
                err=True,
            )

    if scanned_count == 0:
        click.echo(click.style("No workspace members found for migration.", fg="yellow"))
        return

    if dry_run:
        click.echo(
            click.style(
                f"Dry run completed. Scanned {scanned_count} members across {tenant_count} tenants. "
                "No RBAC bindings were written.",
                fg="yellow",
            )
        )
    else:
        click.echo(
            click.style(
                f"RBAC member-role migration completed. Scanned {scanned_count} members across {tenant_count} tenants, "
                f"migrated {migrated_count}, skipped {skipped_count} already up-to-date.",
                fg="green",
            )
        )


def _dataset_permission_enum(permission: DatasetPermissionEnum | str | None) -> DatasetPermissionEnum:
    if permission is None:
        return DatasetPermissionEnum.ONLY_ME
    try:
        return DatasetPermissionEnum(permission)
    except ValueError as exc:
        raise ValueError(f"Unsupported legacy dataset permission: {permission}") from exc


def _rbac_dataset_scope_for_legacy_permission(permission: DatasetPermissionEnum) -> RBACResourceWhitelistScope:
    if permission is DatasetPermissionEnum.ALL_TEAM:
        return RBACResourceWhitelistScope.ALL
    if permission in {DatasetPermissionEnum.ONLY_ME, DatasetPermissionEnum.PARTIAL_TEAM}:
        return RBACResourceWhitelistScope.SPECIFIC
    raise ValueError(f"Unsupported legacy dataset permission: {permission}")


def _emit_dataset_permission_migration_event(payload: dict[str, object]) -> None:
    click.echo(json.dumps(payload, sort_keys=True))


class _ResourceAccessState(BaseModel):
    """RBAC settings of an app or dataset before or after a change. Unset fields are omitted from events."""

    automatic_include_workspace_members: bool | None = None
    rbac_whitelist_scope: RBACResourceWhitelistScope | None = None
    legacy_account_ids: list[str] | None = None
    default_policy_member_source: str | None = None
    default_policy_account_ids: list[str] | None = None
    user_access_policy_ids: dict[str, list[str]] | None = None
    creator_account_id_to_sync: str | None = None


class _ResourceWhitelistEvent(BaseModel):
    """A whitelist migration or repair event for one app or dataset. Unset fields are omitted from the output."""

    event: str
    tenant_id: str
    resource_type: str
    resource_id: str
    dry_run: bool | None = None
    operator_account_id: str | None = None
    reason: str | None = None
    before: _ResourceAccessState | None = None
    after: _ResourceAccessState | None = None
    automatic_include_workspace_members: bool | None = None
    account_id: str | None = None
    policy_ids: list[str] | None = None
    error: str | None = None


class _AutomaticIncludeRepairSummary(BaseModel):
    """Totals reported after scanning every selected resource."""

    event: str
    dry_run: bool
    target_count: int
    changed_count: int
    failed_count: int


def _emit_resource_whitelist_scope_migration_event(
    event: _ResourceWhitelistEvent | _AutomaticIncludeRepairSummary,
) -> None:
    click.echo(json.dumps(event.model_dump(mode="json", exclude_unset=True), sort_keys=True))


def _normalize_rbac_whitelist_scope(scope: object) -> RBACResourceWhitelistScope | None:
    if scope is None:
        return None
    try:
        return RBACResourceWhitelistScope(str(scope))
    except ValueError as exc:
        raise ValueError(f"Unsupported RBAC whitelist scope: {scope}") from exc


def _owner_account_id(tenant_id: str, *, session: Session) -> str:
    account_id = session.scalar(
        select(TenantAccountJoin.account_id)
        .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
        .order_by(TenantAccountJoin.id.asc())
        .limit(1)
    )
    if not account_id:
        raise ValueError(f"Workspace owner not found for tenant={tenant_id}")
    return str(account_id)


def _workspace_member_account_id_batches(tenant_id: str, batch_size: int) -> Iterator[list[str]]:
    last_join_id: str | None = None
    while True:
        with session_factory.create_session() as session:
            stmt = (
                select(TenantAccountJoin.id, TenantAccountJoin.account_id)
                .where(TenantAccountJoin.tenant_id == tenant_id)
                .order_by(TenantAccountJoin.id.asc())
                .limit(batch_size)
            )
            if last_join_id:
                stmt = stmt.where(TenantAccountJoin.id > last_join_id)

            rows = list(session.execute(stmt).all())
            if not rows:
                return

        yield [str(row.account_id) for row in rows]
        last_join_id = str(rows[-1].id)


@click.command("rbac-retry-resource-access", help="Retry default RBAC access initialization for workspace resources.")
@click.option("--tenant-id", required=True, help="Workspace to repair.")
@click.option(
    "--resource-type", type=click.Choice(["app", "dataset", "agent", "all"]), default="all", show_default=True
)
@click.option("--dry-run", is_flag=True, help="List resources without enqueueing tasks.")
def retry_resource_access(tenant_id: str, resource_type: str, dry_run: bool) -> None:
    """Queue default RBAC access initialization for each selected workspace resource.

    Requires an existing workspace owner and a running ``app_rbac`` Celery consumer.
    The task reads current workspace members, so rerunning it is safe for resources
    whose default access has already been initialized.
    """
    from tasks.initialize_created_app_rbac_access_task import initialize_created_app_rbac_access_task

    model_by_type = {"app": App, "dataset": Dataset, "agent": Agent}
    selected_types = list(model_by_type) if resource_type == "all" else [resource_type]
    with session_factory.create_session() as session:
        owner_account_id = session.scalar(
            select(TenantAccountJoin.account_id)
            .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.role == TenantAccountRole.OWNER)
            .order_by(TenantAccountJoin.id.asc())
            .limit(1)
        )
        if owner_account_id is None:
            raise click.ClickException(f"Workspace owner not found: {tenant_id}")
        resources = {
            kind: list(session.scalars(select(model.id).where(model.tenant_id == tenant_id).order_by(model.id.asc())))
            for kind, model in model_by_type.items()
            if kind in selected_types
        }

    queued = 0
    for kind, ids in resources.items():
        click.echo(f"{kind}: {len(ids)} resource(s)")
        for resource_id in ids:
            click.echo(f"  {resource_id}")
            if not dry_run:
                initialize_created_app_rbac_access_task.apply_async(
                    kwargs={"tenant_id": tenant_id, "account_id": str(owner_account_id), f"{kind}_id": str(resource_id)}
                )
                queued += 1
    click.echo("Dry run complete." if dry_run else f"Queued {queued} RBAC initialization task(s).")


def _workspace_non_admin_account_id_batches(
    tenant_id: str,
    operator_account_id: str,
    batch_size: int,
) -> Iterator[list[str]]:
    """Yield workspace members except accounts bound to RBAC's builtin Owner/Admin roles.

    Resource administrators receive access implicitly through RBAC and their
    resource access-policy bindings are locked. Resolve their current RBAC
    bindings in batches instead of relying on the legacy workspace role column.
    """
    for batch in _workspace_member_account_id_batches(tenant_id, batch_size):
        protected_account_ids = _protected_resource_policy_accounts(tenant_id, operator_account_id, batch)
        writable_batch = [account_id for account_id in batch if account_id not in protected_account_ids]
        if writable_batch:
            yield writable_batch


def _protected_resource_policy_accounts(
    tenant_id: str, operator_account_id: str, account_ids: list[str], *, include_ui_admins: bool = False
) -> set[str]:
    """Read the requested accounts' roles and return those protected from resource policy writes.

    Use the builtin Owner/Admin rule for legacy callers. Include roles locked by the UI when requested.
    """
    member_roles = RBACService.MemberRoles.batch_get(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        member_account_ids=account_ids,
    )
    return {
        member.account_id
        for member in member_roles
        if any(
            (role.is_builtin and role.category == "global_system_default" and role.role_tag in {"owner", "admin"})
            or (
                include_ui_admins
                and role.type == "workspace"
                and (
                    role.role_tag == "admin"
                    or (role.is_builtin and role.category == "global_system_default" and role.name.lower() == "admin")
                )
            )
            for role in member.roles
        )
    }


def _replace_resource_whitelist(
    resource_type: str,
    *,
    tenant_id: str,
    operator_account_id: str,
    resource_id: str,
    automatic_include_workspace_members: bool,
) -> None:
    payload = ReplaceMemberBindings(automatic_include_workspace_members=automatic_include_workspace_members)
    if resource_type == "app":
        RBACService.AppAccess.replace_whitelist(
            tenant_id=tenant_id,
            account_id=operator_account_id,
            app_id=resource_id,
            payload=payload,
        )
        return
    RBACService.DatasetAccess.replace_whitelist(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        dataset_id=resource_id,
        payload=payload,
    )


def _replace_resource_default_access_policies(
    resource_type: str,
    *,
    tenant_id: str,
    operator_account_id: str,
    resource_id: str,
    account_ids: list[str],
) -> None:
    if not account_ids:
        return
    payload = ReplaceUserAccessPolicies(
        access_policy_ids=[_RBAC_DEFAULT_ACCESS_POLICY_ID],
        account_ids=account_ids,
    )
    if resource_type == "app":
        RBACService.AppAccess.replace_user_access_policies(
            tenant_id=tenant_id,
            account_id=operator_account_id,
            app_id=resource_id,
            target_account_id=None,
            payload=payload,
        )
        return
    RBACService.DatasetAccess.replace_user_access_policies(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        dataset_id=resource_id,
        target_account_id=None,
        payload=payload,
    )


def _resource_legacy_whitelist_config(
    resource_type: str,
    *,
    tenant_id: str,
    operator_account_id: str,
    resource_id: str,
):
    if resource_type == "app":
        return RBACService.AppAccess.legacy_whitelist_config(
            tenant_id=tenant_id,
            account_id=operator_account_id,
            app_id=resource_id,
        )
    return RBACService.DatasetAccess.legacy_whitelist_config(
        tenant_id=tenant_id,
        account_id=operator_account_id,
        dataset_id=resource_id,
    )


def _iter_rbac_resource_rows(
    resource_type: str,
    *,
    tenant_id: str | None,
    resource_id: str | None,
    batch_size: int,
) -> Iterator[tuple[str, str, str, str | None]]:
    model = App if resource_type == "app" else Dataset
    last_resource_id: str | None = None
    while True:
        with session_factory.create_session() as session:
            stmt = select(model.id, model.tenant_id, model.maintainer).order_by(model.id.asc()).limit(batch_size)
            if tenant_id:
                stmt = stmt.where(model.tenant_id == tenant_id)
            if resource_id:
                stmt = stmt.where(model.id == resource_id)
            if last_resource_id:
                stmt = stmt.where(model.id > last_resource_id)

            rows = list(session.execute(stmt).all())
            if not rows:
                return

        for row in rows:
            yield resource_type, str(row.tenant_id), str(row.id), str(row.maintainer) if row.maintainer else None

        last_resource_id = str(rows[-1].id)
        if resource_id:
            return


def _iter_selected_rbac_resource_rows(
    resource_type: str,
    *,
    tenant_id: str | None,
    resource_id: str | None,
    batch_size: int,
) -> Iterator[tuple[str, str, str, str | None]]:
    if resource_type in {"app", "all"}:
        yield from _iter_rbac_resource_rows(
            "app",
            tenant_id=tenant_id,
            resource_id=resource_id if resource_type == "app" else None,
            batch_size=batch_size,
        )
    if resource_type in {"dataset", "all"}:
        yield from _iter_rbac_resource_rows(
            "dataset",
            tenant_id=tenant_id,
            resource_id=resource_id if resource_type == "dataset" else None,
            batch_size=batch_size,
        )


@dataclass(frozen=True)
class _ResourcePolicyTarget:
    """An app or dataset and the workspace account operating on its RBAC configuration."""

    resource_type: str
    tenant_id: str
    resource_id: str
    operator_account_id: str

    @property
    def access(self) -> type[RBACService.AppAccess] | type[RBACService.DatasetAccess]:
        """Return the RBAC adapter for this app or dataset."""
        return RBACService.AppAccess if self.resource_type == "app" else RBACService.DatasetAccess

    def read_policies(self) -> dict[str, set[str]]:
        """Return the current nonempty bindings only after verifying that all member pages were read."""
        policies: dict[str, set[str]] = {}
        seen_accounts: set[str] = set()
        page_number = 1
        requested_page_size = 100
        page_size = requested_page_size
        total_pages = 1
        total_count: int | None = None
        incomplete_snapshot = f"Could not read all user access policies for {self.resource_type} {self.resource_id}"
        while page_number <= total_pages:
            page = self.access.user_access_policies(
                self.tenant_id,
                self.operator_account_id,
                self.resource_id,
                options=ListOption(page_number=page_number, results_per_page=requested_page_size),
            )
            pagination = page.pagination
            if page_number == 1:
                if pagination is None or pagination.total_pages < 0:
                    raise click.ClickException(incomplete_snapshot)
                page_size = max(1, pagination.per_page or len(page.data))
                total_pages = pagination.total_pages
                if total_pages == 0:
                    if "total_count" not in pagination.model_fields_set:
                        raise click.ClickException(incomplete_snapshot)
                    total_pages = max(1, (pagination.total_count + page_size - 1) // page_size)
            if pagination is not None:
                if pagination.current_page not in (0, page_number) or pagination.total_pages not in (0, total_pages):
                    raise click.ClickException(incomplete_snapshot)
                if "total_count" in pagination.model_fields_set:
                    if total_count is not None and pagination.total_count != total_count:
                        raise click.ClickException(incomplete_snapshot)
                    total_count = pagination.total_count
            if (page_number < total_pages and len(page.data) != page_size) or (page_number > 1 and not page.data):
                raise click.ClickException(incomplete_snapshot)
            for member in page.data:
                account_id = member.account.account_id
                if account_id in seen_accounts:
                    raise click.ClickException(incomplete_snapshot)
                seen_accounts.add(account_id)
                if member.access_policies:
                    policies[account_id] = {policy.id for policy in member.access_policies}
            page_number += 1
        if total_count is not None and len(seen_accounts) != total_count:
            raise click.ClickException(incomplete_snapshot)
        return policies

    def protected_accounts(self, account_ids: Collection[str], batch_size: int) -> set[str]:
        """Read current workspace roles for the affected accounts before any binding write."""
        protected: set[str] = set()
        for batch in batched(sorted(account_ids), batch_size, strict=False):
            protected.update(
                _protected_resource_policy_accounts(
                    self.tenant_id, self.operator_account_id, list(batch), include_ui_admins=True
                )
            )
        return protected

    def _write_policy(self, account_id: str, policy_ids: list[str]) -> None:
        """Replace one writable account's policy bindings, propagating write errors to the caller."""
        self.access.replace_user_access_policies(
            self.tenant_id,
            self.operator_account_id,
            self.resource_id,
            account_id,
            ReplaceUserAccessPolicies(access_policy_ids=policy_ids),
        )

    def _restore(self, policies: dict[str, set[str]], automatic_include: bool) -> None:
        """Restore the saved whitelist setting and attempt every saved account, reporting each write failure."""
        try:
            self.access.replace_whitelist(
                self.tenant_id,
                self.operator_account_id,
                self.resource_id,
                ReplaceMemberBindings(automatic_include_workspace_members=automatic_include),
            )
        except Exception as exc:
            _emit_resource_whitelist_scope_migration_event(
                _ResourceWhitelistEvent(
                    event="resource_whitelist_restore_failed",
                    tenant_id=self.tenant_id,
                    operator_account_id=self.operator_account_id,
                    resource_type=self.resource_type,
                    resource_id=self.resource_id,
                    automatic_include_workspace_members=automatic_include,
                    error=str(exc),
                )
            )
        for account_id, policy_ids in sorted(policies.items()):
            sorted_policy_ids = sorted(policy_ids)
            try:
                self._write_policy(account_id, sorted_policy_ids)
            except Exception as exc:
                _emit_resource_whitelist_scope_migration_event(
                    _ResourceWhitelistEvent(
                        event="resource_user_access_policy_restore_failed",
                        tenant_id=self.tenant_id,
                        operator_account_id=self.operator_account_id,
                        resource_type=self.resource_type,
                        resource_id=self.resource_id,
                        account_id=account_id,
                        policy_ids=sorted_policy_ids,
                        error=str(exc),
                    )
                )

    def turn_off(
        self,
        current_policies: dict[str, set[str]],
        retained_policies: dict[str, set[str]],
        *,
        recover_automatic_include: bool | None = None,
        creator_to_sync: str | None = None,
    ) -> None:
        """Turn off inclusion and replay writable bindings using a complete snapshot for recovery.

        Read the original inclusion setting before writing if the caller has not already read it.
        On any write error, attempt recovery and propagate the original error.
        """
        if recover_automatic_include is None:
            config = self.access.whitelist_config(self.tenant_id, self.operator_account_id, self.resource_id)
            recover_automatic_include = config.automatic_include_workspace_members
        try:
            self.access.replace_whitelist(
                self.tenant_id,
                self.operator_account_id,
                self.resource_id,
                ReplaceMemberBindings(automatic_include_workspace_members=False),
            )
            for account_id, policy_ids in sorted(retained_policies.items()):
                self._write_policy(account_id, sorted(policy_ids))
            if creator_to_sync is not None:
                sync_creator_access_policy_member_bindings(
                    self.tenant_id, creator_to_sync, self.resource_type, self.resource_id
                )
        except Exception:
            self._restore(current_policies, recover_automatic_include)
            raise


def _keep_off_migration_policies(
    target: _ResourcePolicyTarget, default_accounts: list[str], batch_size: int
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Snapshot writable policies and add default for the selected legacy members and maintainer."""
    before = target.read_policies()
    protected = target.protected_accounts(before.keys() | set(default_accounts), batch_size)
    before = {account_id: policy_ids for account_id, policy_ids in before.items() if account_id not in protected}
    after = before.copy()
    for account_id in set(default_accounts) - protected:
        after[account_id] = before.get(account_id, set()) | {_RBAC_DEFAULT_ACCESS_POLICY_ID}
    return before, after


def _legacy_default_policy_accounts(
    scope: RBACResourceWhitelistScope | None, account_ids: list[str], maintainer_account_id: str | None
) -> list[str]:
    """Return the maintainer and any members explicitly selected by legacy specific scope."""
    members = set(account_ids) if scope is RBACResourceWhitelistScope.SPECIFIC else set()
    if maintainer_account_id is not None:
        members.add(maintainer_account_id)
    return sorted(members)


def _policy_event_payload(policies: dict[str, set[str]]) -> dict[str, list[str]]:
    """Render each account's policy IDs in stable order for JSON events."""
    return {account_id: sorted(policy_ids) for account_id, policy_ids in policies.items()}


class _DatasetPolicyPreviewBefore(TypedDict):
    legacy_dataset_permission: str
    legacy_partial_member_id: NotRequired[str]
    rbac_user_access_policy_ids: NotRequired[list[str]]


def _emit_dataset_policy_migration_preview(
    target: _ResourcePolicyTarget,
    permission: DatasetPermissionEnum,
    account_id: str,
    payload: ReplaceUserAccessPolicies,
    *,
    current_policy_ids: set[str] | None,
) -> None:
    """Preview a dataset binding write. A missing snapshot indicates the legacy partial-member migration."""
    before: _DatasetPolicyPreviewBefore = {"legacy_dataset_permission": permission.value}
    if current_policy_ids is None:
        before["legacy_partial_member_id"] = account_id
    else:
        before["rbac_user_access_policy_ids"] = sorted(current_policy_ids)
    _emit_dataset_permission_migration_event(
        {
            "event": "dataset_permission_migration_proposed_change",
            "action": "replace_user_access_policies",
            "dry_run": True,
            "tenant_id": target.tenant_id,
            "dataset_id": target.resource_id,
            "operator_account_id": target.operator_account_id,
            "target_account_id": account_id,
            "before": before,
            "after": {"rbac_user_access_policy_ids": payload.access_policy_ids},
            "call": {
                "method": "RBACService.DatasetAccess.replace_user_access_policies",
                "kwargs": {
                    "tenant_id": target.tenant_id,
                    "account_id": target.operator_account_id,
                    "dataset_id": target.resource_id,
                    "target_account_id": account_id,
                    "payload": payload.model_dump(mode="json", exclude_unset=True),
                },
            },
        }
    )


_KEEP_AUTOMATIC_INCLUDE_OFF_HELP = "Keep automatic workspace inclusion off and preserve existing member policies."


@click.command(
    "rbac-migrate-resource-whitelist-scopes",
    help=(
        "Migrate RBAC app/dataset whitelist scope values to automatic_include_workspace_members. "
        "Old scope all becomes true; specific and only_me become false."
    ),
)
@click.option("--tenant-id", help="Only migrate resources in a single workspace.")
@click.option(
    "--resource-type",
    type=click.Choice(["app", "dataset", "all"]),
    default="all",
    show_default=True,
    help="Resource type to migrate.",
)
@click.option("--resource-id", help="Only migrate a single resource. Requires --resource-type app or dataset.")
@click.option("--batch-size", default=500, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--member-batch-size",
    default=_RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE,
    show_default=True,
    type=click.IntRange(min=1),
    help="Workspace members written per default-policy call when migrating old scope all.",
)
@click.option(
    "--dry-run/--apply",
    default=True,
    show_default=True,
    help="Preview the migration without writing RBAC bindings. Use --apply to write changes.",
)
@click.option("--keep-automatic-include-off", is_flag=True, help=_KEEP_AUTOMATIC_INCLUDE_OFF_HELP)
def migrate_resource_whitelist_scopes_to_automatic_include(
    tenant_id: str | None,
    resource_type: str,
    resource_id: str | None,
    batch_size: int,
    member_batch_size: int,
    dry_run: bool,
    keep_automatic_include_off: bool = False,
) -> None:
    """Backfill app/dataset inclusion from legacy RBAC scope, or preserve member policies with inclusion off."""
    if resource_id and resource_type == "all":
        raise click.BadParameter("--resource-id requires --resource-type app or dataset", param_hint="--resource-id")

    click.echo(click.style("Starting RBAC resource whitelist scope migration.", fg="green"))

    scanned_count = 0
    migrated_count = 0
    member_policy_batch_count = 0
    owner_account_ids_by_tenant_id: dict[str, str] = {}

    for (
        current_resource_type,
        workspace_id,
        current_resource_id,
        maintainer_account_id,
    ) in _iter_selected_rbac_resource_rows(
        resource_type,
        tenant_id=tenant_id,
        resource_id=resource_id,
        batch_size=batch_size,
    ):
        scanned_count += 1
        with session_factory.create_session() as session:
            operator_account_id = maintainer_account_id or owner_account_ids_by_tenant_id.get(workspace_id)
            if not operator_account_id:
                operator_account_id = _owner_account_id(workspace_id, session=session)
                owner_account_ids_by_tenant_id[workspace_id] = operator_account_id

        legacy_config = _resource_legacy_whitelist_config(
            current_resource_type,
            tenant_id=workspace_id,
            operator_account_id=operator_account_id,
            resource_id=current_resource_id,
        )
        scope = _normalize_rbac_whitelist_scope(legacy_config.rbac_whitelist_scope)
        if scope is None and not keep_automatic_include_off:
            _emit_resource_whitelist_scope_migration_event(
                _ResourceWhitelistEvent(
                    event="resource_whitelist_scope_migration_skipped",
                    reason="missing_legacy_scope",
                    dry_run=dry_run,
                    tenant_id=workspace_id,
                    resource_type=current_resource_type,
                    resource_id=current_resource_id,
                )
            )
            continue

        automatic_include_workspace_members = not keep_automatic_include_off and scope is RBACResourceWhitelistScope.ALL
        after_state = _ResourceAccessState(automatic_include_workspace_members=automatic_include_workspace_members)
        keep_off = None
        if keep_automatic_include_off:
            target = _ResourcePolicyTarget(
                current_resource_type, workspace_id, current_resource_id, operator_account_id
            )
            member_account_ids = _legacy_default_policy_accounts(
                scope, legacy_config.account_ids, maintainer_account_id
            )
            before, after = _keep_off_migration_policies(target, member_account_ids, member_batch_size)
            keep_off = (target, before, after)
            member_account_ids = [account_id for account_id in member_account_ids if account_id in after]
            member_source = "legacy_specific_members_and_maintainer"
            after_state.user_access_policy_ids = _policy_event_payload(after)
        elif scope is RBACResourceWhitelistScope.SPECIFIC:
            member_account_ids = sorted(set(legacy_config.account_ids))
            member_source = "legacy_specific_members"
        elif scope is RBACResourceWhitelistScope.ONLY_ME:
            member_account_ids = [maintainer_account_id] if maintainer_account_id else []
            member_source = "resource_maintainer"
        else:
            member_account_ids = []
            member_source = "workspace_members"
        after_state.default_policy_member_source = member_source
        after_state.default_policy_account_ids = member_account_ids

        _emit_resource_whitelist_scope_migration_event(
            _ResourceWhitelistEvent(
                event="resource_whitelist_scope_migration_proposed_change",
                dry_run=dry_run,
                tenant_id=workspace_id,
                operator_account_id=operator_account_id,
                resource_type=current_resource_type,
                resource_id=current_resource_id,
                before=_ResourceAccessState(
                    rbac_whitelist_scope=scope,
                    legacy_account_ids=sorted(set(legacy_config.account_ids)),
                ),
                after=after_state,
            )
        )

        if dry_run:
            continue

        migrated_count += 1
        if keep_off is not None:
            target, before, after = keep_off
            target.turn_off(before, after)
            member_policy_batch_count += len(after)
        else:
            _replace_resource_whitelist(
                current_resource_type,
                tenant_id=workspace_id,
                operator_account_id=operator_account_id,
                resource_id=current_resource_id,
                automatic_include_workspace_members=automatic_include_workspace_members,
            )

            if scope is RBACResourceWhitelistScope.ALL:
                for batch in _workspace_non_admin_account_id_batches(
                    workspace_id, operator_account_id, member_batch_size
                ):
                    _replace_resource_default_access_policies(
                        current_resource_type,
                        tenant_id=workspace_id,
                        operator_account_id=operator_account_id,
                        resource_id=current_resource_id,
                        account_ids=batch,
                    )
                    member_policy_batch_count += 1
            else:
                _replace_resource_default_access_policies(
                    current_resource_type,
                    tenant_id=workspace_id,
                    operator_account_id=operator_account_id,
                    resource_id=current_resource_id,
                    account_ids=member_account_ids,
                )
                if member_account_ids:
                    member_policy_batch_count += 1

    if scanned_count == 0:
        click.echo(click.style("No RBAC resources found for migration.", fg="yellow"))
        return

    if dry_run:
        click.echo(
            click.style(
                f"Dry run completed. Scanned {scanned_count} RBAC resources. No RBAC bindings were written.",
                fg="yellow",
            )
        )
    else:
        policy_write_label = "user policy bindings" if keep_automatic_include_off else "default-policy batches"
        click.echo(
            click.style(
                "RBAC resource whitelist scope migration completed. "
                f"Scanned {scanned_count} resources, migrated {migrated_count}, "
                f"wrote {member_policy_batch_count} {policy_write_label}.",
                fg="green",
            )
        )


@click.command(
    "rbac-migrate-resource-whitelist-scopes",
    help=(
        "Migrate RBAC app/dataset whitelist configs whose old scope is only_me to "
        "automatic_include_workspace_members=true and sync workspace members into the whitelist."
    ),
)
@click.option("--tenant-id", help="Only migrate resources in a single workspace.")
@click.option(
    "--resource-type",
    type=click.Choice(["app", "dataset", "all"]),
    default="all",
    show_default=True,
    help="Resource type to migrate.",
)
@click.option("--resource-id", help="Only migrate a single resource. Requires --resource-type app or dataset.")
@click.option("--batch-size", default=500, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--member-batch-size",
    default=_RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE,
    show_default=True,
    type=click.IntRange(min=1),
    help="Workspace members written per default-policy call.",
)
@click.option(
    "--dry-run/--apply",
    default=True,
    show_default=True,
    help="Preview the migration without writing RBAC bindings. Use --apply to write changes.",
)
@click.option("--keep-automatic-include-off", is_flag=True, help=_KEEP_AUTOMATIC_INCLUDE_OFF_HELP)
def migrate_only_me_resource_whitelist_scopes_to_automatic_include(
    tenant_id: str | None,
    resource_type: str,
    resource_id: str | None,
    batch_size: int,
    member_batch_size: int,
    dry_run: bool,
    keep_automatic_include_off: bool = False,
) -> None:
    """Enable inclusion for old only_me resources, or disable it while preserving policies on selected resources."""
    if resource_id and resource_type == "all":
        raise click.BadParameter("--resource-id requires --resource-type app or dataset", param_hint="--resource-id")

    click.echo(click.style("Starting RBAC only_me resource whitelist scope migration.", fg="green"))

    scanned_count = 0
    only_me_count = 0
    migrated_count = 0
    member_policy_batch_count = 0
    owner_account_ids_by_tenant_id: dict[str, str] = {}

    for (
        current_resource_type,
        workspace_id,
        current_resource_id,
        maintainer_account_id,
    ) in _iter_selected_rbac_resource_rows(
        resource_type,
        tenant_id=tenant_id,
        resource_id=resource_id,
        batch_size=batch_size,
    ):
        scanned_count += 1
        with session_factory.create_session() as session:
            operator_account_id = maintainer_account_id or owner_account_ids_by_tenant_id.get(workspace_id)
            if not operator_account_id:
                operator_account_id = _owner_account_id(workspace_id, session=session)
                owner_account_ids_by_tenant_id[workspace_id] = operator_account_id

        legacy_config = _resource_legacy_whitelist_config(
            current_resource_type,
            tenant_id=workspace_id,
            operator_account_id=operator_account_id,
            resource_id=current_resource_id,
        )
        scope = _normalize_rbac_whitelist_scope(legacy_config.rbac_whitelist_scope)
        if scope is not RBACResourceWhitelistScope.ONLY_ME and not keep_automatic_include_off:
            continue

        if scope is RBACResourceWhitelistScope.ONLY_ME:
            only_me_count += 1
        after_state = _ResourceAccessState(
            automatic_include_workspace_members=not keep_automatic_include_off,
            default_policy_member_source="workspace_members",
        )
        keep_off = None
        if keep_automatic_include_off:
            target = _ResourcePolicyTarget(
                current_resource_type, workspace_id, current_resource_id, operator_account_id
            )
            default_accounts = _legacy_default_policy_accounts(scope, legacy_config.account_ids, maintainer_account_id)
            before, after = _keep_off_migration_policies(target, default_accounts, member_batch_size)
            keep_off = (target, before, after)
            after_state.default_policy_member_source = "legacy_specific_members_and_maintainer"
            after_state.default_policy_account_ids = [
                account_id for account_id in default_accounts if account_id in after
            ]
            after_state.user_access_policy_ids = _policy_event_payload(after)
        _emit_resource_whitelist_scope_migration_event(
            _ResourceWhitelistEvent(
                event="only_me_resource_whitelist_scope_migration_proposed_change",
                dry_run=dry_run,
                tenant_id=workspace_id,
                operator_account_id=operator_account_id,
                resource_type=current_resource_type,
                resource_id=current_resource_id,
                before=_ResourceAccessState(
                    rbac_whitelist_scope=scope,
                    legacy_account_ids=sorted(set(legacy_config.account_ids)),
                ),
                after=after_state,
            )
        )

        if dry_run:
            continue

        migrated_count += 1
        if keep_off is not None:
            target, before, after = keep_off
            target.turn_off(before, after)
            member_policy_batch_count += len(after)
        else:
            _replace_resource_whitelist(
                current_resource_type,
                tenant_id=workspace_id,
                operator_account_id=operator_account_id,
                resource_id=current_resource_id,
                automatic_include_workspace_members=True,
            )

            for batch in _workspace_non_admin_account_id_batches(workspace_id, operator_account_id, member_batch_size):
                _replace_resource_default_access_policies(
                    current_resource_type,
                    tenant_id=workspace_id,
                    operator_account_id=operator_account_id,
                    resource_id=current_resource_id,
                    account_ids=batch,
                )
                member_policy_batch_count += 1

    if scanned_count == 0:
        click.echo(click.style("No RBAC resources found for migration.", fg="yellow"))
        return

    if dry_run:
        click.echo(
            click.style(
                f"Dry run completed. Scanned {scanned_count} RBAC resources, found {only_me_count} only_me resources. "
                "No RBAC bindings were written.",
                fg="yellow",
            )
        )
    else:
        policy_write_label = "user policy bindings" if keep_automatic_include_off else "default-policy batches"
        click.echo(
            click.style(
                "RBAC only_me resource whitelist scope migration completed. "
                f"Scanned {scanned_count} resources, migrated {migrated_count}, "
                f"wrote {member_policy_batch_count} {policy_write_label}.",
                fg="green",
            )
        )


@click.command(
    "rbac-migrate-dataset-permissions",
    help=(
        "Migrate legacy dataset permission scopes and partial members into RBAC dataset access bindings. "
        "Side effect: replacing each dataset whitelist clears existing per-user policy bindings; "
        "the command then recreates legacy partial-member default bindings."
    ),
)
@click.option("--tenant-id", help="Only migrate datasets in a single workspace.")
@click.option("--dataset-id", help="Only migrate a single dataset.")
@click.option("--batch-size", default=500, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--dry-run/--apply",
    default=True,
    show_default=True,
    help="Preview the migration without writing RBAC bindings. Use --apply to write changes.",
)
@click.option("--keep-automatic-include-off", is_flag=True, help=_KEEP_AUTOMATIC_INCLUDE_OFF_HELP)
def migrate_dataset_permissions_to_rbac(
    tenant_id: str | None,
    dataset_id: str | None,
    batch_size: int,
    dry_run: bool,
    keep_automatic_include_off: bool = False,
) -> None:
    """Backfill RBAC dataset access config from legacy `Dataset.permission`.

    Legacy mapping:
    - all_team_members -> RBAC dataset whitelist scope "all"
    - partial_members  -> RBAC dataset whitelist scope "specific" plus each partial member gets the
      virtual default policy
    - only_me          -> RBAC dataset whitelist scope "specific" with no member policy bindings

    The command replaces each dataset's RBAC whitelist scope first. RBAC clears
    existing per-user policy bindings during that replace, then this command
    recreates the legacy partial-member default bindings. Re-running it is
    therefore idempotent for a dataset's current legacy configuration.
    With the opt-in flag, inclusion stays off and the existing writable policies
    are replayed along with default for the maintainer and legacy partial members.
    """
    click.echo(click.style("Starting RBAC dataset permission migration.", fg="green"))

    scanned_count = 0
    scope_migrated_count = 0
    user_policy_migrated_count = 0
    partial_dataset_count = 0

    last_dataset_id: str | None = None
    while True:
        with session_factory.create_session() as session:
            stmt = (
                select(Dataset.id, Dataset.tenant_id, Dataset.permission, Dataset.created_by)
                .order_by(Dataset.id.asc())
                .limit(batch_size)
            )
            if keep_automatic_include_off:
                stmt = stmt.add_columns(Dataset.maintainer)
            if tenant_id:
                stmt = stmt.where(Dataset.tenant_id == tenant_id)
            if dataset_id:
                stmt = stmt.where(Dataset.id == dataset_id)
            if last_dataset_id:
                stmt = stmt.where(Dataset.id > last_dataset_id)

            dataset_rows = list(session.execute(stmt).all())
            if not dataset_rows:
                break

            dataset_ids = [str(row.id) for row in dataset_rows]
            partial_members_by_dataset_id: dict[str, list[str]] = {item: [] for item in dataset_ids}
            permission_rows = session.execute(
                select(DatasetPermission.dataset_id, DatasetPermission.account_id).where(
                    DatasetPermission.dataset_id.in_(dataset_ids)
                )
            ).all()
            for row in permission_rows:
                partial_members_by_dataset_id[str(row.dataset_id)].append(str(row.account_id))

        for dataset in dataset_rows:
            workspace_id = str(dataset.tenant_id)
            current_dataset_id = str(dataset.id)
            operator_account_id = str(dataset.created_by)
            target = _ResourcePolicyTarget("dataset", workspace_id, current_dataset_id, operator_account_id)
            permission_value = _dataset_permission_enum(dataset.permission)
            scope = _rbac_dataset_scope_for_legacy_permission(permission_value)
            if keep_automatic_include_off:
                scope = RBACResourceWhitelistScope.SPECIFIC
            partial_member_ids = sorted(set(partial_members_by_dataset_id[current_dataset_id]))
            should_bind_partial_members = permission_value is DatasetPermissionEnum.PARTIAL_TEAM

            click.echo(
                f"tenant={workspace_id} dataset={current_dataset_id} "
                f"operator={operator_account_id} "
                f"legacy_permission={permission_value} -> rbac_scope={scope} "
                f"partial_members={len(partial_member_ids) if should_bind_partial_members else 0}"
            )

            scanned_count += 1
            replace_whitelist_payload = ReplaceMemberBindings(
                automatic_include_workspace_members=scope is RBACResourceWhitelistScope.ALL
            )
            if dry_run:
                _emit_dataset_permission_migration_event(
                    {
                        "event": "dataset_permission_migration_proposed_change",
                        "action": "replace_whitelist",
                        "dry_run": True,
                        "tenant_id": workspace_id,
                        "dataset_id": current_dataset_id,
                        "operator_account_id": operator_account_id,
                        "before": {
                            "legacy_dataset_permission": permission_value.value,
                            "legacy_partial_member_ids": partial_member_ids if should_bind_partial_members else [],
                        },
                        "after": {
                            "rbac_whitelist_scope": scope.value,
                            **({"automatic_include_workspace_members": False} if keep_automatic_include_off else {}),
                        },
                        "call": {
                            "method": "RBACService.DatasetAccess.replace_whitelist",
                            "kwargs": {
                                "tenant_id": workspace_id,
                                "account_id": operator_account_id,
                                "dataset_id": current_dataset_id,
                                "payload": replace_whitelist_payload.model_dump(mode="json"),
                            },
                        },
                    }
                )
            if keep_automatic_include_off:
                maintainer_account_id = str(dataset.maintainer or dataset.created_by)
                default_accounts = [maintainer_account_id, *(partial_member_ids if should_bind_partial_members else [])]
                before, after = _keep_off_migration_policies(
                    target, default_accounts, _RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE
                )
                if dry_run:
                    for account_id, policy_ids in sorted(after.items()):
                        _emit_dataset_policy_migration_preview(
                            target,
                            permission_value,
                            account_id,
                            ReplaceUserAccessPolicies(access_policy_ids=sorted(policy_ids)),
                            current_policy_ids=before.get(account_id, set()),
                        )
                else:
                    target.turn_off(before, after)
                    scope_migrated_count += 1
                    user_policy_migrated_count += len(after)
            elif not dry_run:
                RBACService.DatasetAccess.replace_whitelist(
                    tenant_id=workspace_id,
                    account_id=operator_account_id,
                    dataset_id=current_dataset_id,
                    payload=replace_whitelist_payload,
                )
                scope_migrated_count += 1

            if should_bind_partial_members:
                partial_dataset_count += 1
            if should_bind_partial_members and not keep_automatic_include_off:
                for member_account_id in partial_member_ids:
                    replace_user_access_policies_payload = ReplaceUserAccessPolicies(
                        access_policy_ids=[_RBAC_DEFAULT_ACCESS_POLICY_ID],
                    )
                    if dry_run:
                        _emit_dataset_policy_migration_preview(
                            target,
                            permission_value,
                            member_account_id,
                            replace_user_access_policies_payload,
                            current_policy_ids=None,
                        )
                        continue
                    RBACService.DatasetAccess.replace_user_access_policies(
                        tenant_id=workspace_id,
                        account_id=operator_account_id,
                        dataset_id=current_dataset_id,
                        target_account_id=member_account_id,
                        payload=replace_user_access_policies_payload,
                    )
                    user_policy_migrated_count += 1

        last_dataset_id = dataset_ids[-1]

        if dataset_id:
            break

    if scanned_count == 0:
        click.echo(click.style("No datasets found for migration.", fg="yellow"))
        return

    if dry_run:
        click.echo(
            click.style(
                f"Dry run completed. Scanned {scanned_count} datasets; "
                f"{partial_dataset_count} partial-member datasets would be migrated.",
                fg="yellow",
            )
        )
    else:
        policy_write_label = "user policy bindings" if keep_automatic_include_off else "user default-policy bindings"
        click.echo(
            click.style(
                "RBAC dataset permission migration completed. "
                f"Scanned {scanned_count} datasets, migrated {scope_migrated_count} scopes, "
                f"wrote {user_policy_migrated_count} {policy_write_label}.",
                fg="green",
            )
        )


@dataclass(frozen=True)
class _AutomaticIncludeRepair:
    """Settings before and after turning inclusion off for one resource."""

    before: _ResourceAccessState
    after: _ResourceAccessState


def _turn_off_resource_automatic_include(
    target: _ResourcePolicyTarget,
    maintainer_account_id: str | None,
    *,
    dry_run: bool,
) -> _AutomaticIncludeRepair:
    """Plan or apply repair for a resource with inclusion enabled, retaining explicit access where possible.

    Legacy member IDs are kept only for scope specific. For scope all they list every workspace member.
    """
    current = target.read_policies()
    legacy = target.access.legacy_whitelist_config(target.tenant_id, target.operator_account_id, target.resource_id)
    scope = _normalize_rbac_whitelist_scope(legacy.rbac_whitelist_scope)
    legacy_accounts = set(legacy.account_ids) if scope is RBACResourceWhitelistScope.SPECIFIC else set()
    retained_accounts = legacy_accounts.copy()
    if maintainer_account_id is not None:
        retained_accounts.add(maintainer_account_id)

    protected = target.protected_accounts(current.keys() | retained_accounts, _RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE)
    writable = {account_id: policy_ids for account_id, policy_ids in current.items() if account_id not in protected}
    kept = {
        account_id: policy_ids
        for account_id, policy_ids in writable.items()
        if account_id in retained_accounts or policy_ids - {_RBAC_DEFAULT_ACCESS_POLICY_ID}
    }
    for account_id in legacy_accounts - protected - kept.keys():
        kept[account_id] = {_RBAC_DEFAULT_ACCESS_POLICY_ID}

    creator_to_sync = None
    if (
        maintainer_account_id is not None
        and maintainer_account_id not in protected
        and maintainer_account_id not in kept
    ):
        creator_to_sync = maintainer_account_id
    if not dry_run:
        target.turn_off(writable, kept, recover_automatic_include=True, creator_to_sync=creator_to_sync)

    return _AutomaticIncludeRepair(
        before=_ResourceAccessState(automatic_include_workspace_members=True, rbac_whitelist_scope=scope),
        after=_ResourceAccessState(
            automatic_include_workspace_members=False,
            user_access_policy_ids=_policy_event_payload(kept),
            creator_account_id_to_sync=creator_to_sync,
        ),
    )


@click.command("rbac-turn-off-automatic-include", help="Turn off automatic workspace inclusion for apps and datasets.")
@click.option("--tenant-id", help="Only repair resources in a single workspace.")
@click.option("--resource-type", type=click.Choice(["app", "dataset", "all"]), default="all", show_default=True)
@click.option("--resource-id", help="Only repair a single resource. Requires --resource-type app or dataset.")
@click.option("--batch-size", default=500, show_default=True, type=click.IntRange(min=1))
@click.option("--dry-run/--apply", default=True, show_default=True, help="Preview changes. Use --apply to write them.")
def turn_off_automatic_include(
    tenant_id: str | None,
    resource_type: str,
    resource_id: str | None,
    batch_size: int,
    dry_run: bool,
) -> None:
    """Repair selected resources with inclusion enabled. Report failed resources and finish scanning before exiting."""
    if resource_id is not None and resource_type == "all":
        raise click.BadParameter("--resource-id requires --resource-type app or dataset", param_hint="--resource-id")
    if resource_id is not None and not resource_id.strip():
        raise click.BadParameter("--resource-id must be nonempty", param_hint="--resource-id")

    event_prefix = "resource_automatic_include_turn_off"
    outcome = "proposed_change" if dry_run else "applied"
    target_count = 0
    changed_count = 0
    failed_count = 0
    owner_account_ids: dict[str, str] = {}
    click.echo(click.style("Starting RBAC automatic inclusion repair.", fg="green"))
    for kind, workspace_id, current_resource_id, maintainer_account_id in _iter_selected_rbac_resource_rows(
        resource_type, tenant_id=tenant_id, resource_id=resource_id, batch_size=batch_size
    ):
        event = _ResourceWhitelistEvent(
            event=f"{event_prefix}_{outcome}",
            dry_run=dry_run,
            tenant_id=workspace_id,
            resource_type=kind,
            resource_id=current_resource_id,
        )
        try:
            operator_account_id = maintainer_account_id or owner_account_ids.get(workspace_id)
            if not operator_account_id:
                with session_factory.create_session() as session:
                    operator_account_id = _owner_account_id(workspace_id, session=session)
                owner_account_ids[workspace_id] = operator_account_id
            event.operator_account_id = operator_account_id
            target = _ResourcePolicyTarget(kind, workspace_id, current_resource_id, operator_account_id)
            config = target.access.whitelist_config(workspace_id, operator_account_id, current_resource_id)
            if config.automatic_include_workspace_members:
                target_count += 1
                repair = _turn_off_resource_automatic_include(
                    target,
                    maintainer_account_id,
                    dry_run=dry_run,
                )
                if not dry_run:
                    changed_count += 1
                _emit_resource_whitelist_scope_migration_event(
                    event.model_copy(update={"before": repair.before, "after": repair.after})
                )
        except Exception as exc:
            failed_count += 1
            _emit_resource_whitelist_scope_migration_event(
                event.model_copy(update={"event": f"{event_prefix}_failed", "error": str(exc)})
            )

    _emit_resource_whitelist_scope_migration_event(
        _AutomaticIncludeRepairSummary(
            event=f"{event_prefix}_summary",
            dry_run=dry_run,
            target_count=target_count,
            changed_count=changed_count,
            failed_count=failed_count,
        )
    )
    if failed_count:
        raise click.exceptions.Exit(1)


_AgentRow = tuple[str, str | None, str | None]


def _iter_agent_row_batches(tenant_id: str, batch_size: int) -> Iterator[list[_AgentRow]]:
    last_agent_id: str | None = None
    while True:
        with session_factory.create_session() as session:
            stmt = (
                select(Agent.id, Agent.created_by, Agent.backing_app_id)
                .where(Agent.tenant_id == tenant_id, Agent.status != AgentStatus.ARCHIVED)
                .order_by(Agent.id.asc())
                .limit(batch_size)
            )
            if last_agent_id:
                stmt = stmt.where(Agent.id > last_agent_id)

            rows = list(session.execute(stmt).all())
            if not rows:
                return

        yield [
            (
                str(row.id),
                str(row.created_by) if row.created_by else None,
                str(row.backing_app_id) if row.backing_app_id else None,
            )
            for row in rows
        ]

        last_agent_id = str(rows[-1].id)


@dataclass
class _AgentAccessBootstrapCounts:
    changed: int = 0
    already_initialized: int = 0


@dataclass(frozen=True)
class _AgentAccessBootstrapOptions:
    tenant_id: str
    agent_id: str
    creator_account_id: str | None
    backing_app_id: str | None
    operator_account_id: str
    member_batch_size: int
    apply: bool
    initialized: bool


def _report_backing_app_specific_whitelist(options: _AgentAccessBootstrapOptions) -> None:
    if not options.backing_app_id:
        return
    app_config = _resource_legacy_whitelist_config(
        "app",
        tenant_id=options.tenant_id,
        operator_account_id=options.operator_account_id,
        resource_id=options.backing_app_id,
    )
    if _normalize_rbac_whitelist_scope(app_config.rbac_whitelist_scope) is not RBACResourceWhitelistScope.SPECIFIC:
        return
    _emit_agent_migration_event(
        {
            "event": _AGENT_BACKING_APP_SPECIFIC_WHITELIST_EVENT,
            "dry_run": not options.apply,
            "tenant_id": options.tenant_id,
            "agent_id": options.agent_id,
            "app_id": options.backing_app_id,
            "backing_app_account_ids": sorted(set(app_config.account_ids)),
        }
    )


def _write_agent_access_rows(options: _AgentAccessBootstrapOptions) -> None:
    for batch in _workspace_non_admin_account_id_batches(
        options.tenant_id,
        options.operator_account_id,
        options.member_batch_size,
    ):
        RBACService.AgentAccess.replace_user_access_policies(
            tenant_id=options.tenant_id,
            account_id=options.operator_account_id,
            agent_id=options.agent_id,
            target_account_id=None,
            payload=ReplaceUserAccessPolicies(
                access_policy_ids=[_RBAC_DEFAULT_ACCESS_POLICY_ID],
                account_ids=batch,
            ),
        )
    if options.creator_account_id:
        RBACService.AccessPolicies.sync_creator_access_policy_member_bindings(
            tenant_id=options.tenant_id,
            account_id=options.creator_account_id,
            resource_type=RBACResourceType.AGENT,
            resource_id=options.agent_id,
        )
    RBACService.AgentAccess.replace_whitelist(
        tenant_id=options.tenant_id,
        account_id=options.operator_account_id,
        agent_id=options.agent_id,
        payload=ReplaceMemberBindings(automatic_include_workspace_members=True),
    )


def _emit_agent_access_bootstrap_skipped(
    options: _AgentAccessBootstrapOptions,
    reason: _AgentAccessBootstrapReason,
) -> None:
    _emit_agent_migration_event(
        {
            "event": _AGENT_ACCESS_BOOTSTRAP_EVENT_KIND.skipped,
            "reason": reason.value,
            "dry_run": not options.apply,
            "tenant_id": options.tenant_id,
            "agent_id": options.agent_id,
            "operator_account_id": options.operator_account_id,
        }
    )


def _agent_access_bootstrap_failure(
    options: _AgentAccessBootstrapOptions,
    exc: Exception,
) -> click.ClickException:
    _emit_agent_migration_event(
        {
            "event": _AGENT_ACCESS_BOOTSTRAP_EVENT_KIND.failed,
            "tenant_id": options.tenant_id,
            "agent_id": options.agent_id,
            "error": str(exc),
        }
    )
    return click.ClickException(f"tenant {options.tenant_id} agent {options.agent_id}: {exc}")


def _bootstrap_agent_access(options: _AgentAccessBootstrapOptions, counts: _AgentAccessBootstrapCounts) -> None:
    if options.initialized:
        counts.already_initialized += 1
        _emit_agent_access_bootstrap_skipped(options, _AgentAccessBootstrapReason.ALREADY_INITIALIZED)
        return

    config = RBACService.AgentAccess.legacy_whitelist_config(
        tenant_id=options.tenant_id,
        account_id=options.operator_account_id,
        agent_id=options.agent_id,
    )
    try:
        scope = _normalize_rbac_whitelist_scope(config.rbac_whitelist_scope)
    except ValueError as exc:
        raise _agent_access_bootstrap_failure(options, exc) from exc
    if scope is None:
        _emit_agent_access_bootstrap_skipped(options, _AgentAccessBootstrapReason.MISSING_WHITELIST_SCOPE)
        return

    account_ids = sorted(set(config.account_ids))
    _report_backing_app_specific_whitelist(options)

    if options.apply:
        try:
            _write_agent_access_rows(options)
        except Exception as exc:
            raise _agent_access_bootstrap_failure(options, exc) from exc
    counts.changed += 1

    event: dict[str, object] = {
        "event": _AGENT_ACCESS_BOOTSTRAP_EVENT_KIND.outcome(apply=options.apply),
        "dry_run": not options.apply,
        "tenant_id": options.tenant_id,
        "agent_id": options.agent_id,
        "operator_account_id": options.operator_account_id,
        "before": {"rbac_whitelist_scope": scope.value, "whitelist_account_ids": account_ids},
        "after": {
            "automatic_include_workspace_members": True,
            "default_policy_member_source": _AGENT_ACCESS_BOOTSTRAP_MEMBER_SOURCE,
            "creator_access_policy_synced": bool(options.creator_account_id),
        },
    }
    if not options.creator_account_id:
        event["reason"] = _AgentAccessBootstrapReason.NO_CREATOR.value
    _emit_agent_migration_event(event)


def _bootstrap_tenant_agent_access(
    tenant_id: str,
    *,
    agent_batch_size: int,
    member_batch_size: int,
    apply: bool,
    counts: _AgentAccessBootstrapCounts,
) -> None:
    owner_account_id: str | None = None
    for rows in _iter_agent_row_batches(tenant_id, agent_batch_size):
        initialized_agent_ids = set(
            RBACService.Migrations.list_configured_agent_ids(tenant_id, [agent_id for agent_id, _, _ in rows])
        )
        for agent_id, creator_account_id, backing_app_id in rows:
            if creator_account_id:
                operator_account_id = creator_account_id
            else:
                if owner_account_id is None:
                    with session_factory.create_session() as session:
                        owner_account_id = _owner_account_id(tenant_id, session=session)
                operator_account_id = owner_account_id
            _bootstrap_agent_access(
                _AgentAccessBootstrapOptions(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    creator_account_id=creator_account_id,
                    backing_app_id=backing_app_id,
                    operator_account_id=operator_account_id,
                    member_batch_size=member_batch_size,
                    apply=apply,
                    initialized=agent_id in initialized_agent_ids,
                ),
                counts,
            )


@click.command(
    "rbac-migrate-agent-permissions",
    help=(
        "Upgrade step for agent RBAC. Phase 1 asks the RBAC service to replace agent.manage on every "
        "custom role with agent.create plus the agent.full_access binding. Phase 2 bootstraps the access "
        "rows pre-existing agents never got, so they stay visible to workspace members. Agents that "
        "already have a whitelist scope row are skipped. Dry run by default."
    ),
)
@click.option("--tenant-id", help="Only migrate a single workspace.")
@click.option(
    "--batch-size",
    default=500,
    show_default=True,
    type=click.IntRange(min=1),
    help="Tenants fetched per database batch.",
)
@click.option(
    "--agent-batch-size",
    default=500,
    show_default=True,
    type=click.IntRange(min=1),
    help="Agents fetched per database batch.",
)
@click.option(
    "--member-batch-size",
    default=_RBAC_RESOURCE_ACCESS_POLICY_BATCH_SIZE,
    show_default=True,
    type=click.IntRange(min=1),
    help="Workspace members written per default-policy call when bootstrapping an agent.",
)
@click.option("--apply", is_flag=True, default=False, help="Write changes. Without it nothing is written.")
def migrate_agent_permissions_to_rbac(
    tenant_id: str | None,
    batch_size: int,
    agent_batch_size: int,
    member_batch_size: int,
    apply: bool,
) -> None:
    click.echo(click.style("Starting agent RBAC migration: custom roles holding agent.manage.", fg="green"))
    tenant_count = 0
    role_count = 0
    skipped_count = 0
    seen_template_ids: set[str] = set()
    template_count = 0
    agent_counts = _AgentAccessBootstrapCounts()
    for workspace_id in _iter_tenant_ids(tenant_id, batch_size=batch_size):
        tenant_count += 1
        try:
            report = RBACService.Migrations.migrate_agent_manage_roles(workspace_id, apply=apply)
        except Exception as exc:
            raise click.ClickException(f"tenant {workspace_id}: {exc}") from exc
        for entry in report.roles:
            role_count += 1
            if entry.skipped:
                skipped_count += 1
            _emit_agent_migration_event(
                _agent_manage_role_event(workspace_id, entry, apply=apply, kind=_AGENT_ROLE_MIGRATION_EVENT_KIND)
            )
        for template in report.role_templates:
            if template.role_id in seen_template_ids:
                continue
            seen_template_ids.add(template.role_id)
            template_count += 1
            _emit_agent_migration_event(
                _agent_manage_role_event(None, template, apply=apply, kind=_AGENT_ROLE_TEMPLATE_MIGRATION_EVENT_KIND)
            )
        _bootstrap_tenant_agent_access(
            workspace_id,
            agent_batch_size=agent_batch_size,
            member_batch_size=member_batch_size,
            apply=apply,
            counts=agent_counts,
        )
    role_state = _AGENT_MIGRATION_STATE_LABEL[apply]
    click.echo(
        f"{tenant_count} tenant(s), {role_count} role(s) {role_state}, {skipped_count} skipped, "
        f"{template_count} template(s) {role_state}, "
        f"{agent_counts.changed} agent(s) {role_state}, "
        f"{agent_counts.already_initialized} already initialised"
    )
    if not apply:
        click.echo(click.style("Dry run: no changes written. Re-run with --apply.", fg="yellow"))
