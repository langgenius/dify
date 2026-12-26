"""Transactional producers for monotonic KnowledgeFS grant revocation commands."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import TypedDict

import sqlalchemy as sa
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from models.knowledge_fs import (
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSLifecycleOperation,
    KnowledgeFSLifecycleOutbox,
    KnowledgeFSRevokeCommandPayload,
)
from repositories.knowledge_fs.access import LockedAccess, lock_space_access
from repositories.sqlalchemy_knowledge_fs_lifecycle_outbox_repository import (
    SQLAlchemyKnowledgeFSLifecycleOutboxRepository,
)
from services.knowledge_fs.errors import KnowledgeFSRevocationCommandError
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError

_REASON_CODE = re.compile(r"^[a-z0-9_.:-]{1,64}$")


class _GrantSummary(TypedDict, total=False):
    """Legacy audit rows can omit the namespace and caller fields."""

    subject: str
    grant_id: str
    caller_kind: str
    operation_id: str
    namespace_id: str
    control_space_id: str | None
    resource_type: str
    resource_id: str


_summary_adapter = TypeAdapter(_GrantSummary)


def _grant_summary(value: object, source: str) -> _GrantSummary:
    """Reject malformed persisted grants before staging any revocations."""
    try:
        return _summary_adapter.validate_python(value, strict=True)
    except ValidationError as exc:
        field = exc.errors()[0]["loc"]
        if field == ("grant_id",):
            raise KnowledgeFSRevocationCommandError(f"Capability {source} grant id is invalid") from exc
        if field == ("subject",):
            raise KnowledgeFSRevocationCommandError(f"Capability {source} subject binding is invalid") from exc
        raise KnowledgeFSRevocationCommandError(f"Capability {source} summary is invalid") from exc


class KnowledgeFSRevocationCommandProducer:
    """Lock one Space watermark and append exact grant revokes in the caller transaction."""

    def enqueue_principal_grants(
        self,
        *,
        session: Session,
        locked: LockedAccess | None = None,
        tenant_id: str,
        control_space_id: str,
        subject: str,
        reason_code: str,
        caller_kinds: Sequence[str] = (),
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]:
        """Append exact Space grant revokes in the caller's transaction.

        Preconditions: the tenant-scoped Space and revision exist, and matching
        audit and reservation bindings are intact. Invalid bindings raise.
        Postconditions: each distinct UUID grant from applicable records gets
        one ordered revoke command; namespace batch-summary audits produce none.
        No commit occurs.
        """
        normalized_subject = subject.strip()
        normalized_callers = tuple(dict.fromkeys(kind.strip() for kind in caller_kinds if kind.strip()))
        if not normalized_subject:
            raise KnowledgeFSRevocationCommandError("Revocation subject must not be blank")
        if not _REASON_CODE.fullmatch(reason_code):
            raise KnowledgeFSRevocationCommandError("Revocation reason code is invalid")

        return self._enqueue(
            session,
            tenant_id,
            control_space_id,
            reason_code,
            normalized_callers,
            locked=locked,
            subjects=frozenset((normalized_subject,)),
        )

    def enqueue_control_space_grants(
        self,
        *,
        session: Session,
        locked: LockedAccess | None = None,
        tenant_id: str,
        control_space_id: str,
        reason_code: str,
        caller_kinds: Sequence[str],
        included_subjects: Sequence[str] | None = None,
        excluded_subjects: Sequence[str] = (),
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]:
        normalized_callers = tuple(dict.fromkeys(kind.strip() for kind in caller_kinds if kind.strip()))
        excluded = frozenset(subject.strip() for subject in excluded_subjects if subject.strip())
        if not normalized_callers:
            raise KnowledgeFSRevocationCommandError("Control-space revocation requires a caller kind")
        if not _REASON_CODE.fullmatch(reason_code):
            raise KnowledgeFSRevocationCommandError("Revocation reason code is invalid")
        return self._enqueue(
            session,
            tenant_id,
            control_space_id,
            reason_code,
            normalized_callers,
            locked=locked,
            excluded=excluded,
            subjects=frozenset(included_subjects) if included_subjects is not None else None,
        )

    @staticmethod
    def _enqueue(
        session: Session,
        tenant_id: str,
        control_space_id: str,
        reason_code: str,
        callers: tuple[str, ...],
        *,
        locked: LockedAccess | None,
        subjects: frozenset[str] | None = None,
        excluded: frozenset[str] = frozenset(),
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]:
        try:
            control_space, revision = locked or lock_space_access(
                session, tenant_id=tenant_id, control_space_id=control_space_id
            )
        except KnowledgeFSControlPlaneInvariantError as error:
            raise KnowledgeFSRevocationCommandError(str(error)) from error
        return KnowledgeFSRevocationCommandProducer._enqueue_batch(
            session, tenant_id, {control_space_id: (control_space, revision)}, reason_code, callers, subjects, excluded
        )

    @staticmethod
    def enqueue_workspace_grants(
        *,
        session: Session,
        tenant_id: str,
        locked: dict[str, LockedAccess],
        reason_code: str,
        included_subjects: Sequence[str] | None = None,
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]:
        """Invalidate interactive grants under the caller's ordered workspace locks."""
        if not _REASON_CODE.fullmatch(reason_code):
            raise KnowledgeFSRevocationCommandError("Revocation reason code is invalid")
        return KnowledgeFSRevocationCommandProducer._enqueue_batch(
            session,
            tenant_id,
            locked,
            reason_code,
            ("interactive",),
            frozenset(included_subjects) if included_subjects is not None else None,
            frozenset(),
        )

    @staticmethod
    def _enqueue_batch(
        session: Session,
        tenant_id: str,
        locked: dict[str, LockedAccess],
        reason_code: str,
        callers: tuple[str, ...],
        subjects: frozenset[str] | None,
        excluded: frozenset[str],
    ) -> tuple[KnowledgeFSLifecycleOutbox, ...]:
        for key, (space, rev) in locked.items():
            if (space.tenant_id, space.id) != (tenant_id, key) or (rev.tenant_id, rev.control_space_id) != (
                tenant_id,
                key,
            ):
                raise KnowledgeFSRevocationCommandError("Revocation lock does not belong to the requested Space")
        audit = KnowledgeFSCapabilityIssuanceAudit
        reservation = KnowledgeFSCapabilityIssuanceReservation
        claims = audit.claims_summary
        audits = (
            sa.select(audit)
            .where(audit.tenant_id == tenant_id, audit.control_space_id.in_(tuple(locked)))
            .order_by(audit.created_at, audit.id)
        )
        reservations = (
            sa.select(reservation)
            .where(reservation.tenant_id == tenant_id, reservation.control_space_id.in_(tuple(locked)))
            .order_by(reservation.created_at, reservation.id)
        )
        if callers:
            audits = audits.where(claims["caller_kind"].as_string().in_(callers))
            reservations = reservations.where(reservation.caller_kind.in_(callers))
        if subjects is not None:
            audits = audits.where(claims["subject"].as_string().in_(subjects))
            reservations = reservations.where(reservation.subject.in_(subjects))

        by_space: dict[str, dict[str, str]] = {}

        def collect(space_id: str, principal: object, grant: object, source: str) -> None:
            if (
                not isinstance(principal, str)
                or not principal.strip()
                or (subjects is not None and principal not in subjects)
            ):
                raise KnowledgeFSRevocationCommandError(f"Capability {source} subject binding is invalid")
            if principal in excluded:
                return
            if not isinstance(grant, str):
                raise KnowledgeFSRevocationCommandError(f"Capability {source} grant id is invalid")
            try:
                grant_id = str(uuid.UUID(grant))
            except ValueError as exc:
                raise KnowledgeFSRevocationCommandError(f"Capability {source} grant id is not a UUID") from exc
            if by_space.setdefault(space_id, {}).setdefault(grant_id, principal) != principal:
                raise KnowledgeFSRevocationCommandError("Capability grant id is bound to multiple subjects")

        for entry in session.scalars(audits):
            if entry.control_space_id is None:
                raise KnowledgeFSRevocationCommandError("Capability audit has no control-space")
            summary = _grant_summary(entry.claims_summary, "audit")
            if callers and summary.get("caller_kind") not in callers:
                raise KnowledgeFSRevocationCommandError("Capability audit caller binding changed during revoke")
            # Namespace summaries are recorded against the first space for provenance only.
            if (
                summary.get("operation_id") == "batchKnowledgeSpaceProductSummaries"
                and summary.get("resource_type") == "namespace"
                and summary.get("resource_id") == tenant_id
                and summary.get("namespace_id") == tenant_id
                and summary.get("control_space_id") == entry.control_space_id
            ):
                continue
            collect(entry.control_space_id, summary.get("subject"), summary.get("grant_id"), "audit")
        for pending in session.scalars(reservations):
            if pending.subject in excluded:
                continue
            request = _grant_summary(pending.request_summary, "reservation")
            if request.get("subject") != pending.subject:
                raise KnowledgeFSRevocationCommandError("Capability reservation subject binding changed during revoke")
            if request.get("caller_kind") != pending.caller_kind or (callers and pending.caller_kind not in callers):
                raise KnowledgeFSRevocationCommandError("Capability reservation caller binding changed during revoke")
            if request.get("grant_id") != pending.grant_id:
                raise KnowledgeFSRevocationCommandError("Capability reservation grant binding changed during revoke")
            collect(pending.control_space_id, pending.subject, pending.grant_id, "reservation")

        commands: list[KnowledgeFSLifecycleOutbox] = []
        for control_space_id, (control_space, revision) in locked.items():
            if not (grant_ids := by_space.get(control_space_id)):
                continue
            if control_space.knowledge_space_id is None:
                raise KnowledgeFSRevocationCommandError("Revocation requires a registered KnowledgeFS Space")

            for grant_id in sorted(grant_ids, key=grant_ids.__getitem__):
                revision.revoke_sequence += 1
                sequence = revision.revoke_sequence
                event_id = str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"dify-kfs-revoke:{tenant_id}:{control_space_id}:{grant_id}:{sequence}",
                    )
                )
                idempotency_key = f"kfs-revoke:{control_space_id}:{sequence}:{grant_id}"
                payload = KnowledgeFSRevokeCommandPayload(
                    schema_version=1,
                    idempotency_key=idempotency_key,
                    expected_revision=control_space.knowledge_space_revision,
                    event_id=event_id,
                    grant_id=grant_id,
                    knowledge_space_id=control_space.knowledge_space_id,
                    principal=grant_ids[grant_id],
                    reason_code=reason_code,
                    revoke_sequence=sequence,
                )
                commands.append(
                    KnowledgeFSLifecycleOutbox(
                        tenant_id=tenant_id,
                        control_space_id=control_space_id,
                        operation_id=event_id,
                        idempotency_key=idempotency_key,
                        operation=KnowledgeFSLifecycleOperation.REVOKE,
                        command_payload=payload,
                        expected_control_space_version=control_space.resource_version,
                        expected_knowledge_space_revision=control_space.knowledge_space_revision,
                    )
                )
        if commands:
            SQLAlchemyKnowledgeFSLifecycleOutboxRepository(session).add_all(commands)
        return tuple(commands)
