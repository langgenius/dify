"""Durable product entrypoints for KnowledgeFS provision and deletion intent."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from domain.knowledge_fs.control_space import (
    ControlSpaceSnapshot,
    KnowledgeFSControlSpaceNotFoundError,
    KnowledgeFSControlSpaceVersionConflictError,
    KnowledgeFSWorkspaceDeletionBlockedError,
    validate_transition,
)
from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSApiCredential,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceState,
    KnowledgeFSDeleteCommandPayload,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSLifecycleOperation,
    KnowledgeFSLifecycleOutbox,
    KnowledgeFSLifecycleOutboxStatus,
    KnowledgeFSModelSelectionIntentPayload,
    KnowledgeFSProvisionCommandPayload,
    KnowledgeFSRetrievalProfileIntentPayload,
    KnowledgeFSUpgradeJob,
)
from repositories.knowledge.api_keys import dataset_api_key_bindings
from repositories.knowledge_fs.access import (
    KnowledgeFSRevocationCommandPort,
    KnowledgeFSWorkspaceMemberPort,
    set_external_access,
)
from repositories.knowledge_fs_control_space_repository import (
    KnowledgeFSControlSpaceCASUpdate,
    control_space_snapshot,
)
from repositories.sqlalchemy_knowledge_fs_control_space_repository import (
    SQLAlchemyKnowledgeFSControlSpaceRepository,
)
from repositories.sqlalchemy_knowledge_fs_lifecycle_outbox_repository import (
    SQLAlchemyKnowledgeFSLifecycleOutboxRepository,
)
from services.knowledge_fs.spaces.intents import (
    ControlSpaceStateChange,
    DeletionOutcome,
    KnowledgeFSControlSpaceIntentConflictError,
    KnowledgeFSControlSpaceRegistration,
    KnowledgeFSDeletionIntentResult,
    KnowledgeFSProvisionIntent,
    KnowledgeFSProvisionIntentResult,
)
from services.knowledge_fs.workspace_members import (
    KnowledgeFSControlPlaneInvariantError,
)


def _provision_payload_requires_model_setup(payload: KnowledgeFSProvisionCommandPayload) -> bool:
    profile_intent = payload.get("profile_intent")
    if profile_intent is None or payload.get("model_intent") is None:
        return True
    rerank = profile_intent["rerank"]
    return not rerank["enabled"] or rerank.get("model") is None


class SQLAlchemyControlSpaceCommands:
    """Write each lifecycle intent and all of its dependent rows in one transaction."""

    def __init__(
        self,
        session_maker: sessionmaker[Session],
        members: KnowledgeFSWorkspaceMemberPort,
        revocations: KnowledgeFSRevocationCommandPort,
        on_transition: Callable[[ControlSpaceStateChange], None] | None = None,
    ) -> None:
        self._session_maker = session_maker
        self._members = members
        self._revocations = revocations
        self._on_transition = on_transition

    def reconciliation_candidates(self, limit: int) -> tuple[tuple[ControlSpaceSnapshot, ...], set[tuple[str, str]]]:
        """Return a page of local spaces and all live keys for those tenants before remote lookup."""
        with self._session_maker() as session:
            spaces = SQLAlchemyKnowledgeFSControlSpaceRepository(session).list_for_reconciliation(limit=limit)
            tenants = {space.tenant_id for space in spaces}
            space = KnowledgeFSControlSpace
            keys = session.execute(
                sa.select(space.tenant_id, space.provisioning_key).where(
                    space.tenant_id.in_(tenants), space.state != KnowledgeFSControlSpaceState.DELETED
                )
            )
            return tuple(control_space_snapshot(row) for row in spaces), {(tenant, key) for tenant, key in keys}

    def inventory_counts(self, tenant_id: str | None) -> tuple[tuple[str, int, int], ...]:
        space = KnowledgeFSControlSpace
        statement = (
            sa.select(space.state, sa.func.count(), sa.func.count(space.deletion_irreversible_at))
            .group_by(space.state)
            .order_by(space.state)
        )
        if tenant_id is not None:
            statement = statement.where(space.tenant_id == tenant_id)
        with self._session_maker() as session:
            return tuple(
                (state.value, count, irreversible) for state, count, irreversible in session.execute(statement)
            )

    def register(
        self, registration: KnowledgeFSControlSpaceRegistration, operation_id: str
    ) -> tuple[ControlSpaceSnapshot, bool]:
        with self._session_maker.begin() as session:
            existing = self._registration_replay(session, registration)
            if existing is not None:
                return existing, True
            repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
            control_space = repository.add(
                KnowledgeFSControlSpace(
                    tenant_id=registration.tenant_id,
                    owner_account_id=registration.owner_account_id,
                    provisioning_key=registration.provisioning_key,
                    knowledge_space_id=registration.knowledge_space_id,
                    knowledge_space_revision=registration.knowledge_space_revision,
                    state=KnowledgeFSControlSpaceState.ACTIVE,
                    lifecycle_operation_id=operation_id,
                )
            )
            session.add(
                KnowledgeFSAuthorizationRevision(
                    tenant_id=registration.tenant_id,
                    control_space_id=control_space.id,
                )
            )
            self._ensure_owner_permission(session, control_space=control_space)
            return control_space_snapshot(control_space), False

    def _registration_replay(
        self, session: Session, registration: KnowledgeFSControlSpaceRegistration
    ) -> ControlSpaceSnapshot | None:
        repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
        existing = repository.find_by_provisioning_key(
            provisioning_key=registration.provisioning_key
        ) or repository.find_by_knowledge_space_id(
            tenant_id=registration.tenant_id, knowledge_space_id=registration.knowledge_space_id
        )
        if existing is None:
            return None
        if (
            existing.tenant_id != registration.tenant_id
            or existing.owner_account_id != registration.owner_account_id
            or existing.provisioning_key != registration.provisioning_key
            or existing.knowledge_space_id != registration.knowledge_space_id
            or existing.knowledge_space_revision != registration.knowledge_space_revision
        ):
            raise KnowledgeFSControlSpaceIntentConflictError(
                "KnowledgeFS registration conflicts with an existing local identity"
            )
        self._ensure_owner_permission(session, control_space=existing)
        return control_space_snapshot(existing)

    @staticmethod
    def _ensure_owner_permission(session: Session, *, control_space: KnowledgeFSControlSpace) -> None:
        permission = session.scalar(
            sa.select(KnowledgeFSControlSpacePermission).where(
                KnowledgeFSControlSpacePermission.tenant_id == control_space.tenant_id,
                KnowledgeFSControlSpacePermission.control_space_id == control_space.id,
                KnowledgeFSControlSpacePermission.account_id == control_space.owner_account_id,
            )
        )
        if permission is None:
            session.add(
                KnowledgeFSControlSpacePermission(
                    tenant_id=control_space.tenant_id,
                    control_space_id=control_space.id,
                    account_id=control_space.owner_account_id,
                    role=KnowledgeFSControlSpacePermissionRole.OWNER,
                    granted_by_account_id=control_space.owner_account_id,
                )
            )

    def activate_registration(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        expected_resource_version: int,
        knowledge_space_id: str,
        knowledge_space_revision: int,
        operation_id: str,
        expected_snapshot: ControlSpaceSnapshot | None = None,
    ) -> ControlSpaceSnapshot:
        """Activate a matching registration and report the successful state change."""
        with self._session_maker.begin() as session:
            repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
            current = repository.get(tenant_id=tenant_id, control_space_id=control_space_id)
            if current is None:
                raise KnowledgeFSControlSpaceNotFoundError("KnowledgeFS control-space was not found")
            if expected_snapshot is not None and control_space_snapshot(current) != expected_snapshot:
                raise KnowledgeFSControlSpaceVersionConflictError("Space changed during reconciliation")
            validate_transition(
                control_space_snapshot(current),
                expected_resource_version=expected_resource_version,
                new_state=KnowledgeFSControlSpaceState.ACTIVE,
                knowledge_space_id=knowledge_space_id,
                knowledge_space_revision=knowledge_space_revision,
            )
            previous, entered_at = current.state, current.updated_at
            transitioned = repository.compare_and_set_lifecycle(
                KnowledgeFSControlSpaceCASUpdate(
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    expected_resource_version=expected_resource_version,
                    expected_state=previous,
                    new_state=KnowledgeFSControlSpaceState.ACTIVE,
                    lifecycle_operation_id=operation_id,
                    knowledge_space_id=knowledge_space_id,
                    knowledge_space_revision=knowledge_space_revision,
                )
            )
            if transitioned is None:
                raise KnowledgeFSControlSpaceVersionConflictError("KnowledgeFS control-space changed during transition")
            change = ControlSpaceStateChange(previous, entered_at, transitioned.state, transitioned.updated_at)
            if self._on_transition is not None:
                self._on_transition(change)
            return control_space_snapshot(transitioned)

    def initial_source_space(
        self, tenant_id: str, control_space_id: str
    ) -> tuple[KnowledgeFSControlSpaceState, bool] | None:
        with self._session_maker() as session:
            space = SQLAlchemyKnowledgeFSControlSpaceRepository(session).get(
                tenant_id=tenant_id, control_space_id=control_space_id
            )
            if space is None:
                return None
            return space.state, space.knowledge_space_id is not None

    def create_provision_intent(self, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult:
        with self._session_maker.begin() as session:
            replay = self._replay(session, intent)
            if replay is not None:
                return replay
            return self._insert(session, intent)

    def _protect_upgrade_space(self, session: Session, intent: KnowledgeFSProvisionIntent, space_id: str) -> None:
        job = session.scalar(
            sa.select(KnowledgeFSUpgradeJob)
            .where(
                KnowledgeFSUpgradeJob.id == intent.upgrade_job_id,
                KnowledgeFSUpgradeJob.tenant_id == intent.tenant_id,
                KnowledgeFSUpgradeJob.owner_account_id == intent.owner_account_id,
            )
            .with_for_update()
        )
        if (
            job is None
            or intent.idempotency_key != f"upgrade:{job.id}:space"
            or job.new_control_space_id not in (None, space_id)
        ):
            raise KnowledgeFSControlSpaceIntentConflictError("Provisioning command does not match the upgrade")
        if job.status != KnowledgeFSUpgradeJobStatus.RUNNING or job.stage != KnowledgeFSUpgradeStage.VALIDATING:
            return
        set_external_access(
            session,
            tenant_id=intent.tenant_id,
            control_space_id=space_id,
            actor_account_id=intent.owner_account_id,
            service_api_enabled=False,
            agent_enabled=False,
            workflow_enabled=False,
            mcp_enabled=False,
            revocations=self._revocations,
        )

    def _replay(self, session: Session, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult | None:
        member_account_ids = sorted(intent.member_account_ids)
        control_repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
        outbox_repository = SQLAlchemyKnowledgeFSLifecycleOutboxRepository(session)
        existing = control_repository.find_by_provisioning_key(provisioning_key=intent.provisioning_key)
        if existing is not None:
            command = outbox_repository.get_by_operation_id(
                tenant_id=intent.tenant_id, operation_id=intent.operation_id
            )
            if (
                existing.tenant_id != intent.tenant_id
                or existing.owner_account_id != intent.owner_account_id
                or command is None
                or command.control_space_id != existing.id
                or command.operation != KnowledgeFSLifecycleOperation.PROVISION
                or command.idempotency_key != intent.idempotency_key
            ):
                raise KnowledgeFSControlSpaceIntentConflictError(
                    "KnowledgeFS provisioning key was reused for a different intent"
                )
            saved_visibility = command.command_payload.get("initial_visibility")
            saved_members = command.command_payload.get("initial_member_account_ids", [])
            # Old commands had no initial access snapshot. Preserve their empty-member
            # replay contract, without changing current visibility or regranting access.
            if (saved_visibility is None and member_account_ids) or (
                saved_visibility is not None
                and (saved_visibility != intent.visibility.value or saved_members != member_account_ids)
            ):
                raise KnowledgeFSControlSpaceIntentConflictError(
                    "KnowledgeFS provisioning key was reused for different initial access"
                )
            if intent.upgrade_job_id is not None:
                self._protect_upgrade_space(session, intent, existing.id)
            return KnowledgeFSProvisionIntentResult(
                existing.id,
                existing.state,
                command.id,
                _provision_payload_requires_model_setup(
                    cast(KnowledgeFSProvisionCommandPayload, command.command_payload)
                ),
            )

        return None

    def _insert(self, session: Session, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult:
        member_account_ids = sorted(intent.member_account_ids)
        control_repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
        outbox_repository = SQLAlchemyKnowledgeFSLifecycleOutboxRepository(session)
        if not self._members.are_active_members(
            session=session, tenant_id=intent.tenant_id, account_ids=member_account_ids
        ):
            raise KnowledgeFSControlPlaneInvariantError("Every KnowledgeFS member must belong to the workspace")
        control_space = control_repository.add(
            KnowledgeFSControlSpace(
                tenant_id=intent.tenant_id,
                owner_account_id=intent.owner_account_id,
                provisioning_key=intent.provisioning_key,
                lifecycle_operation_id=intent.operation_id,
                visibility=intent.visibility,
            )
        )
        session.add(
            KnowledgeFSAuthorizationRevision(
                tenant_id=intent.tenant_id,
                control_space_id=control_space.id,
            )
        )
        session.add(
            KnowledgeFSControlSpacePermission(
                tenant_id=intent.tenant_id,
                control_space_id=control_space.id,
                account_id=intent.owner_account_id,
                role=KnowledgeFSControlSpacePermissionRole.OWNER,
                granted_by_account_id=intent.owner_account_id,
            )
        )
        session.add(
            KnowledgeFSExternalAccessPolicy(
                tenant_id=intent.tenant_id,
                control_space_id=control_space.id,
                service_api_enabled=intent.upgrade_job_id is None,
                agent_enabled=intent.upgrade_job_id is None,
                workflow_enabled=intent.upgrade_job_id is None,
                mcp_enabled=False,
                updated_by_account_id=intent.owner_account_id,
            )
        )
        for account_id in member_account_ids:
            session.add(
                KnowledgeFSControlSpacePermission(
                    tenant_id=intent.tenant_id,
                    control_space_id=control_space.id,
                    account_id=account_id,
                    role=KnowledgeFSControlSpacePermissionRole.VIEWER,
                    granted_by_account_id=intent.owner_account_id,
                )
            )
        payload = KnowledgeFSProvisionCommandPayload(
            schema_version=1,
            idempotency_key=intent.idempotency_key,
            expected_revision=0,
            provisioning_key=intent.provisioning_key,
            name=intent.name,
            icon=intent.icon,
            description=intent.description,
            slug=intent.slug,
            initial_visibility=intent.visibility.value,
            initial_member_account_ids=member_account_ids,
        )
        if intent.model_intent is not None:
            payload["model_intent"] = KnowledgeFSModelSelectionIntentPayload(**intent.model_intent)
        if intent.profile_intent is not None:
            payload["profile_intent"] = KnowledgeFSRetrievalProfileIntentPayload(**intent.profile_intent)
        command = outbox_repository.add(
            KnowledgeFSLifecycleOutbox(
                tenant_id=intent.tenant_id,
                control_space_id=control_space.id,
                operation_id=intent.operation_id,
                idempotency_key=intent.idempotency_key,
                operation=KnowledgeFSLifecycleOperation.PROVISION,
                command_payload=payload,
                expected_control_space_version=control_space.resource_version,
                expected_knowledge_space_revision=0,
            )
        )
        return KnowledgeFSProvisionIntentResult(
            control_space.id,
            control_space.state,
            command.id,
            _provision_payload_requires_model_setup(payload),
        )

    def request_deletion(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        operation_id: str,
        idempotency_key: str,
    ) -> KnowledgeFSDeletionIntentResult:
        """Commit the guarded deletion and outbox together. Replays and failures publish no state change."""

        with self._session_maker.begin() as session:
            control_repository = SQLAlchemyKnowledgeFSControlSpaceRepository(session)
            outbox_repository = SQLAlchemyKnowledgeFSLifecycleOutboxRepository(session)
            control_space = control_repository.get(
                tenant_id=tenant_id, control_space_id=control_space_id, for_update=True
            )
            if control_space is None:
                raise KnowledgeFSControlSpaceNotFoundError("KnowledgeFS control-space was not found in this tenant")
            if control_space.state is KnowledgeFSControlSpaceState.DELETED:
                return KnowledgeFSDeletionIntentResult(control_space.id, None, None, DeletionOutcome.ALREADY_DELETED)

            replay = outbox_repository.get_by_operation_id(tenant_id=tenant_id, operation_id=operation_id)
            if replay is None:
                # A prior worker may have generated a version-dependent operation id for this same intent.
                replay = session.scalar(
                    sa.select(KnowledgeFSLifecycleOutbox).where(
                        KnowledgeFSLifecycleOutbox.tenant_id == tenant_id,
                        KnowledgeFSLifecycleOutbox.idempotency_key == idempotency_key,
                    )
                )
            if replay is not None:
                if (
                    replay.control_space_id != control_space_id
                    or replay.idempotency_key != idempotency_key
                    or replay.operation is not KnowledgeFSLifecycleOperation.DELETE
                ):
                    raise KnowledgeFSControlSpaceIntentConflictError(
                        "KnowledgeFS deletion operation was reused for a different intent"
                    )
                outcome = DeletionOutcome.REPLAYED
                if replay.status is KnowledgeFSLifecycleOutboxStatus.DEAD_LETTER:
                    if not outbox_repository.reactivate_dead_letter(outbox_id=replay.id):
                        raise KnowledgeFSControlSpaceVersionConflictError(
                            "KnowledgeFS permanent cleanup command changed before reactivation"
                        )
                    outcome = DeletionOutcome.REACTIVATED
                return KnowledgeFSDeletionIntentResult(control_space.id, replay.operation_id, replay.id, outcome)
            open_command = outbox_repository.find_open_for_control_space(
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                operation=KnowledgeFSLifecycleOperation.DELETE,
            )
            if open_command is not None:
                return KnowledgeFSDeletionIntentResult(
                    control_space.id, open_command.operation_id, open_command.id, DeletionOutcome.IN_PROGRESS
                )

            previous, entered_at = control_space.state, control_space.updated_at
            # Restoring a lost command keeps DELETING and is not a state transition.
            if previous is not KnowledgeFSControlSpaceState.DELETING:
                validate_transition(
                    control_space_snapshot(control_space),
                    expected_resource_version=control_space.resource_version,
                    new_state=KnowledgeFSControlSpaceState.DELETING,
                    knowledge_space_id=None,
                    knowledge_space_revision=None,
                )
            transitioned = control_repository.compare_and_set_lifecycle(
                KnowledgeFSControlSpaceCASUpdate(
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    expected_resource_version=control_space.resource_version,
                    expected_state=previous,
                    new_state=KnowledgeFSControlSpaceState.DELETING,
                    lifecycle_operation_id=operation_id,
                )
            )
            if transitioned is None:
                raise KnowledgeFSControlSpaceVersionConflictError("KnowledgeFS control-space changed during transition")
            change = ControlSpaceStateChange(previous, entered_at, transitioned.state, transitioned.updated_at)

            if self._on_transition is not None and previous != change.current:
                self._on_transition(change)

            # Dataset API keys scoped only to this space would otherwise keep a binding to a
            # space that is going away (control-space rows are soft-deleted, so nothing
            # cascades). Drop them now, mirroring legacy dataset deletion.
            dataset_api_key_bindings.delete_keys_scoped_only_to_knowledge_space(session, control_space_id)

            payload = KnowledgeFSDeleteCommandPayload(
                schema_version=1,
                idempotency_key=idempotency_key,
                expected_revision=transitioned.knowledge_space_revision,
                knowledge_space_id=transitioned.knowledge_space_id,
                provisioning_key=transitioned.provisioning_key,
            )
            command = outbox_repository.add(
                KnowledgeFSLifecycleOutbox(
                    tenant_id=tenant_id,
                    control_space_id=control_space_id,
                    operation_id=operation_id,
                    idempotency_key=idempotency_key,
                    operation=KnowledgeFSLifecycleOperation.DELETE,
                    command_payload=payload,
                    expected_control_space_version=transitioned.resource_version,
                    expected_knowledge_space_revision=transitioned.knowledge_space_revision,
                )
            )
            return KnowledgeFSDeletionIntentResult(
                transitioned.id, command.operation_id, command.id, DeletionOutcome.CREATED
            )

    def workspace_space_ids(self, tenant_id: str) -> tuple[str, ...]:
        with self._session_maker() as session:
            control_spaces = SQLAlchemyKnowledgeFSControlSpaceRepository(session).list_for_tenant(tenant_id=tenant_id)
            return tuple(
                control_space.id
                for control_space in control_spaces
                if control_space.state is not KnowledgeFSControlSpaceState.DELETED
            )

    @staticmethod
    def _deletion_targets(session: Session, tenant_id: str, *, lock: bool) -> int:
        space = KnowledgeFSControlSpace
        spaces = sa.select(space.id, space.state).where(space.tenant_id == tenant_id).order_by(space.id)
        targets = session.execute(spaces.with_for_update() if lock else spaces).all()
        blocking = tuple(key for key, state in targets if state != KnowledgeFSControlSpaceState.DELETED)
        if blocking:
            raise KnowledgeFSWorkspaceDeletionBlockedError(blocking)
        return len(targets)

    def assert_workspace_deletion_allowed(self, *, tenant_id: str) -> None:
        with self._session_maker() as session:
            self._deletion_targets(session, tenant_id, lock=False)

    def finalize_workspace_deletion(self, *, tenant_id: str) -> int:
        """Remove local control-plane rows only after every remote Space is durably deleted.

        The control-space Workspace FK remains ``RESTRICT`` until this explicit finalizer
        succeeds, so a caller cannot hard-delete the Workspace and strand remote resources.
        """

        with self._session_maker.begin() as session:
            count = self._deletion_targets(session, tenant_id, lock=True)
            for model in (
                KnowledgeFSLifecycleOutbox,
                KnowledgeFSCapabilityIssuanceAudit,
                KnowledgeFSCapabilityIssuanceReservation,
                KnowledgeFSAuthorizationRevision,
                AppKnowledgeFSSpaceJoin,
                KnowledgeFSApiCredential,
                KnowledgeFSExternalAccessPolicy,
                KnowledgeFSControlSpacePermission,
            ):
                session.execute(sa.delete(model).where(model.tenant_id == tenant_id))
            session.execute(sa.delete(KnowledgeFSControlSpace).where(KnowledgeFSControlSpace.tenant_id == tenant_id))
            return count
