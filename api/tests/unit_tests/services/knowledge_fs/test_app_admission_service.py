from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSLifecycleOutbox,
    KnowledgeFSUpgradeJob,
)
from repositories.knowledge_fs.authorization import SQLAlchemyKnowledgeFSAuthorization
from services.knowledge_fs.app_admission_service import (
    KnowledgeFSAppAdmissionError,
    KnowledgeFSAppAdmissionService,
    KnowledgeFSAppAuthorizationNotReadyError,
    KnowledgeFSAppBindingNotEnabledError,
    KnowledgeFSAppChannelDisabledError,
    KnowledgeFSAppSpaceUnavailableError,
)

_SQLITE_TABLES = (
    KnowledgeFSControlSpace,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSUpgradeJob,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSCapabilityIssuanceReservation,
    KnowledgeFSLifecycleOutbox,
    AppKnowledgeFSSpaceJoin,
)


@pytest.mark.parametrize(
    "sqlite_session",
    [_SQLITE_TABLES],
    indirect=True,
)
def test_agent_admission_requires_explicit_join_and_enabled_channel(sqlite_session: Session) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-1",
        knowledge_space_id="space-1",
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    policy = KnowledgeFSExternalAccessPolicy(
        tenant_id="tenant-1",
        control_space_id=space.id,
        agent_enabled=False,
    )
    sqlite_session.add_all(
        [
            space,
            policy,
            KnowledgeFSAuthorizationRevision(
                tenant_id="tenant-1",
                control_space_id=space.id,
                external_access_epoch=4,
            ),
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=space.id,
                app_id="app-1",
                join_type=KnowledgeFSAppSpaceJoinType.AGENT,
            ),
        ]
    )
    sqlite_session.commit()
    service = KnowledgeFSAppAdmissionService(
        SQLAlchemyKnowledgeFSAuthorization(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    )

    with pytest.raises(KnowledgeFSAppChannelDisabledError) as caught:
        service.admit(
            tenant_id="tenant-1",
            app_id="app-1",
            control_space_id=space.id,
            caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
            operation_id="createResearchTask",
        )
    assert isinstance(caught.value, KnowledgeFSAppAdmissionError)

    policy.agent_enabled = True
    sqlite_session.commit()
    profile = service.admit(
        tenant_id="tenant-1",
        app_id="app-1",
        control_space_id=space.id,
        caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
        operation_id="createResearchTask",
    )

    assert profile.action == "research_tasks.create"
    assert profile.knowledge_space_id == "space-1"
    assert profile.external_access_epoch == 4

    from enums.knowledge_fs import KnowledgeFSUpgradeJobStatus, KnowledgeFSUpgradeStage
    from tests.helpers.unit.services.knowledge_fs_services_a_fakes import upgrade_job

    job = upgrade_job(job_id="job", old_dataset_id="dataset")
    job.status = KnowledgeFSUpgradeJobStatus.FAILED
    job.stage = KnowledgeFSUpgradeStage.CREATING_SOURCES
    job.new_control_space_id = space.id
    sqlite_session.add(job)
    sqlite_session.commit()
    with pytest.raises(KnowledgeFSAppAuthorizationNotReadyError):
        service.admit(
            tenant_id=space.tenant_id,
            app_id="app-1",
            control_space_id=space.id,
            caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
            operation_id="createResearchTask",
        )


@pytest.mark.parametrize(
    ("join_status", "space_state", "include_policy", "workflow_enabled", "include_revision", "expected_error"),
    [
        (None, KnowledgeFSControlSpaceState.ACTIVE, True, True, True, KnowledgeFSAppBindingNotEnabledError),
        (
            KnowledgeFSAppSpaceJoinStatus.REVOKED,
            KnowledgeFSControlSpaceState.ACTIVE,
            True,
            True,
            True,
            KnowledgeFSAppBindingNotEnabledError,
        ),
        (
            KnowledgeFSAppSpaceJoinStatus.ACTIVE,
            KnowledgeFSControlSpaceState.ACTIVE,
            True,
            False,
            True,
            KnowledgeFSAppChannelDisabledError,
        ),
        (
            KnowledgeFSAppSpaceJoinStatus.ACTIVE,
            KnowledgeFSControlSpaceState.PROVISIONING,
            True,
            True,
            True,
            KnowledgeFSAppSpaceUnavailableError,
        ),
        (
            KnowledgeFSAppSpaceJoinStatus.ACTIVE,
            KnowledgeFSControlSpaceState.ACTIVE,
            False,
            True,
            True,
            KnowledgeFSAppAuthorizationNotReadyError,
        ),
        (
            KnowledgeFSAppSpaceJoinStatus.ACTIVE,
            KnowledgeFSControlSpaceState.ACTIVE,
            True,
            True,
            False,
            KnowledgeFSAppAuthorizationNotReadyError,
        ),
    ],
)
@pytest.mark.parametrize("sqlite_session", [_SQLITE_TABLES], indirect=True)
def test_workflow_admission_reports_actionable_local_rejection_reason(
    sqlite_session: Session,
    join_status: KnowledgeFSAppSpaceJoinStatus | None,
    space_state: KnowledgeFSControlSpaceState,
    include_policy: bool,
    workflow_enabled: bool,
    include_revision: bool,
    expected_error: type[KnowledgeFSAppAdmissionError],
) -> None:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-1",
        knowledge_space_id="space-1",
        state=space_state,
    )
    records: list[object] = [space]
    if include_policy:
        records.append(
            KnowledgeFSExternalAccessPolicy(
                tenant_id="tenant-1",
                control_space_id=space.id,
                workflow_enabled=workflow_enabled,
            )
        )
    if include_revision:
        records.append(
            KnowledgeFSAuthorizationRevision(
                tenant_id="tenant-1",
                control_space_id=space.id,
            )
        )
    if join_status is not None:
        records.append(
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=space.id,
                app_id="app-1",
                join_type=KnowledgeFSAppSpaceJoinType.WORKFLOW,
                status=join_status,
            )
        )
    sqlite_session.add_all(records)
    sqlite_session.commit()
    service = KnowledgeFSAppAdmissionService(
        SQLAlchemyKnowledgeFSAuthorization(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False))
    )

    with pytest.raises(expected_error) as caught:
        service.admit(
            tenant_id="tenant-1",
            app_id="app-1",
            control_space_id=space.id,
            caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
            operation_id="retrieveEvidence",
        )

    assert isinstance(caught.value, KnowledgeFSAppAdmissionError)
