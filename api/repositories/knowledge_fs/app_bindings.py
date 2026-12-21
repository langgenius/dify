"""Persist Agent and Workflow bindings, including exact sets staged by publishers."""

from __future__ import annotations

import builtins
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.enums import AppStatus
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
)
from models.model import App, AppMode
from repositories.knowledge_fs.access import KnowledgeFSRevocationCommandPort, LockedAccess, lock_space_accesses
from services.knowledge_fs.errors import (
    KnowledgeFSAppBindingManagementError,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSAppBindingListResponse,
    KnowledgeFSAppBindingPayload,
    KnowledgeFSAppBindingResponse,
)
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError


def lock_app(session: Session, tenant_id: str, app_id: str) -> None:
    session.scalar(sa.select(App.id).where(App.tenant_id == tenant_id, App.id == app_id).with_for_update())


class KnowledgeFSAppCatalogPort(Protocol):
    def lock_for_binding(
        self,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> bool: ...


class SQLKnowledgeFSAppCatalog:
    _MODES_BY_CALLER = {
        KnowledgeFSAppSpaceJoinType.AGENT: (AppMode.AGENT, AppMode.AGENT_CHAT),
        KnowledgeFSAppSpaceJoinType.WORKFLOW: (AppMode.ADVANCED_CHAT, AppMode.WORKFLOW),
    }

    def lock_for_binding(
        self,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> bool:
        return (
            session.scalar(
                sa.select(App.id)
                .where(
                    App.id == app_id,
                    App.tenant_id == tenant_id,
                    App.status == AppStatus.NORMAL,
                    App.mode.in_(self._MODES_BY_CALLER[caller_kind]),
                )
                .with_for_update()
            )
            is not None
        )


class SQLAlchemyAppBindings:
    def __init__(
        self,
        session_maker: sessionmaker[Session],
        *,
        apps: KnowledgeFSAppCatalogPort,
        revocations: KnowledgeFSRevocationCommandPort,
    ) -> None:
        self._session_maker = session_maker
        self._apps = apps
        self._revocations = revocations

    def count_active(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
    ) -> int:
        with self._session_maker() as session:
            count = session.scalar(
                sa.select(sa.func.count(sa.distinct(AppKnowledgeFSSpaceJoin.app_id))).where(
                    AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
                    AppKnowledgeFSSpaceJoin.control_space_id == control_space_id,
                    AppKnowledgeFSSpaceJoin.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE,
                )
            )
        return count or 0

    def list(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
    ) -> KnowledgeFSAppBindingListResponse:
        with self._session_maker() as session:
            bindings = tuple(
                session.scalars(
                    sa.select(AppKnowledgeFSSpaceJoin)
                    .where(
                        AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
                        AppKnowledgeFSSpaceJoin.control_space_id == control_space_id,
                    )
                    .order_by(AppKnowledgeFSSpaceJoin.app_id, AppKnowledgeFSSpaceJoin.join_type)
                )
            )
        return KnowledgeFSAppBindingListResponse(data=[_response(binding) for binding in bindings])

    def upsert(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        payload: KnowledgeFSAppBindingPayload,
    ) -> KnowledgeFSAppBindingResponse:
        with self._session_maker.begin() as session:
            if not self._apps.lock_for_binding(
                session=session,
                tenant_id=tenant_id,
                app_id=payload.app_id,
                caller_kind=payload.caller_kind,
            ):
                raise KnowledgeFSAppBindingManagementError("App is not eligible for this KnowledgeFS caller channel")
            locked = _lock_bindings(session, tenant_id, {control_space_id})[control_space_id]
            binding = session.scalar(
                sa.select(AppKnowledgeFSSpaceJoin)
                .where(
                    AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
                    AppKnowledgeFSSpaceJoin.control_space_id == control_space_id,
                    AppKnowledgeFSSpaceJoin.app_id == payload.app_id,
                    AppKnowledgeFSSpaceJoin.join_type == payload.caller_kind,
                )
                .with_for_update()
            )
            binding = self._activate(
                session,
                binding,
                locked,
                tenant_id,
                control_space_id,
                actor_account_id,
                payload.app_id,
                payload.caller_kind,
            )
            return _response(binding)

    def stage_authorized_bindings(
        self,
        *,
        session: Session,
        tenant_id: str,
        actor_account_id: str,
        app_id: str,
        control_space_ids: builtins.list[str],
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> builtins.list[KnowledgeFSAppBindingResponse]:
        desired = set(control_space_ids)
        responses_by_space: dict[str, KnowledgeFSAppBindingResponse] = {}
        if not self._apps.lock_for_binding(
            session=session,
            tenant_id=tenant_id,
            app_id=app_id,
            caller_kind=caller_kind,
        ):
            raise KnowledgeFSAppBindingManagementError("App is not eligible for this KnowledgeFS caller channel")
        filters = (
            AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
            AppKnowledgeFSSpaceJoin.app_id == app_id,
            AppKnowledgeFSSpaceJoin.join_type == caller_kind,
        )
        # The App lock serializes disjoint desired sets even when there are no existing joins.
        active = set(
            session.scalars(
                sa.select(AppKnowledgeFSSpaceJoin.control_space_id).where(
                    *filters, AppKnowledgeFSSpaceJoin.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE
                )
            )
        )
        access = _lock_bindings(session, tenant_id, desired | active)
        existing = tuple(
            session.scalars(
                sa.select(AppKnowledgeFSSpaceJoin)
                .where(*filters)
                .order_by(AppKnowledgeFSSpaceJoin.control_space_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if any(
            row.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE and row.control_space_id not in access
            for row in existing
        ):
            raise KnowledgeFSAppBindingManagementError("KnowledgeFS app bindings changed during synchronization")
        bindings_by_space = {binding.control_space_id: binding for binding in existing}

        for control_space_id in control_space_ids:
            binding = bindings_by_space.get(control_space_id)
            binding = self._activate(
                session,
                binding,
                access[control_space_id],
                tenant_id,
                control_space_id,
                actor_account_id,
                app_id,
                caller_kind,
            )
            responses_by_space[control_space_id] = _response(binding)

        for binding in existing:
            if binding.control_space_id in desired or binding.status is KnowledgeFSAppSpaceJoinStatus.REVOKED:
                continue
            self._revoke(session, binding, access[binding.control_space_id], actor_account_id)

        session.flush()
        return [responses_by_space[space_id] for space_id in control_space_ids]

    def revoke(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> None:
        with self._session_maker.begin() as session:
            # Revocation also works for a deleted or disabled App.
            lock_app(session, tenant_id, app_id)
            locked = _lock_bindings(session, tenant_id, {control_space_id})[control_space_id]
            binding = session.scalar(
                sa.select(AppKnowledgeFSSpaceJoin)
                .where(
                    AppKnowledgeFSSpaceJoin.tenant_id == tenant_id,
                    AppKnowledgeFSSpaceJoin.control_space_id == control_space_id,
                    AppKnowledgeFSSpaceJoin.app_id == app_id,
                    AppKnowledgeFSSpaceJoin.join_type == caller_kind,
                )
                .with_for_update()
            )
            if binding is None:
                raise KnowledgeFSAppBindingManagementError("KnowledgeFS app binding was not found")
            self._revoke(session, binding, locked, actor_account_id)

    @staticmethod
    def _activate(
        session: Session,
        binding: AppKnowledgeFSSpaceJoin | None,
        locked: LockedAccess,
        tenant_id: str,
        control_space_id: str,
        actor_account_id: str,
        app_id: str,
        caller_kind: KnowledgeFSAppSpaceJoinType,
    ) -> AppKnowledgeFSSpaceJoin:
        _, authorization_revision = locked
        if binding is None:
            binding = AppKnowledgeFSSpaceJoin(
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                app_id=app_id,
                join_type=caller_kind,
                created_by_account_id=actor_account_id,
            )
            session.add(binding)
            authorization_revision.external_access_epoch += 1
        elif binding.status is KnowledgeFSAppSpaceJoinStatus.REVOKED:
            binding.status = KnowledgeFSAppSpaceJoinStatus.ACTIVE
            binding.revision += 1
            binding.revoked_at = None
            binding.revoked_by_account_id = None
            authorization_revision.external_access_epoch += 1
        return binding

    def _revoke(
        self, session: Session, binding: AppKnowledgeFSSpaceJoin, locked: LockedAccess, actor_account_id: str
    ) -> None:
        _, authorization_revision = locked
        if binding.status is KnowledgeFSAppSpaceJoinStatus.REVOKED:
            return
        binding.status = KnowledgeFSAppSpaceJoinStatus.REVOKED
        binding.revision += 1
        binding.revoked_at = naive_utc_now()
        binding.revoked_by_account_id = actor_account_id
        authorization_revision.external_access_epoch += 1
        self._revocations.enqueue_principal_grants(
            session=session,
            locked=locked,
            tenant_id=binding.tenant_id,
            control_space_id=binding.control_space_id,
            subject=f"dify-app:{binding.app_id}",
            reason_code="app_binding_revoked",
            caller_kinds=(binding.join_type.value,),
        )


def _lock_bindings(session: Session, tenant_id: str, space_ids: set[str]) -> dict[str, LockedAccess]:
    try:
        return lock_space_accesses(session, tenant_id=tenant_id, control_space_ids=space_ids)
    except KnowledgeFSControlPlaneInvariantError as exc:
        raise KnowledgeFSAppBindingManagementError(str(exc)) from exc


def _response(binding: AppKnowledgeFSSpaceJoin) -> KnowledgeFSAppBindingResponse:
    return KnowledgeFSAppBindingResponse(
        id=binding.id,
        app_id=binding.app_id,
        caller_kind=binding.join_type,
        status=binding.status,
        revision=binding.revision,
    )
